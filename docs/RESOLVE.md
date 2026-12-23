# Editing in DaVinci Resolve

Every video is edited and rendered in DaVinci Resolve Studio on the person's own computer. The cloud listens to
and looks at the clips, runs the AI, stores files and posts to the platforms. It never cuts or renders a video.

```
browser / desktop app / phone          cloud (Lambda, DynamoDB, S3, Bedrock)          the person's computer
  prompt, hand edits, posting   --->   plan the edit, queue a job            <---   Cutline Link asks for work
  watch the result              <---   check the render, store it            --->   drives DaVinci Resolve Studio
```

**Cutline Link** (`link/`) is a small Python program (standard library only, Python 3.9+) that runs next to
Resolve. It only makes outgoing HTTPS requests to the Cutline site, so there is no open port on the computer, and
the app works the same from the desktop app, a browser or a phone. The desktop app ships it and starts it.

## An edit is data: `edl` + `ops`

A job always builds a new timeline from the saved edit, so the result is repeatable and nothing is lost when the
person changes something by hand:

- `edl`: shots, captions, zooms, joins, sounds (docs/API.md, unchanged).
- `ops`: extra DaVinci steps the AI added for the person's prompts (colour, effects, stabilizing, anything else the
  scripting API can do). They are saved on the project and run again on every rebuild.

### Op format

`shot` is a segment id, or `"all"`. An op whose shot no longer exists is skipped, without an error.

```ts
type Op =
  | { do: "item";     shot: string; call: string; args: Json[] }   // TimelineItem method, e.g. SetProperty, SetCDL, Stabilize
  | { do: "graph";    shot: string; call: string; args: Json[] }   // the shot's node graph (TimelineItem.GetNodeGraph())
  | { do: "timeline"; call: string; args: Json[] }                 // Timeline method
  | { do: "project";  call: string; args: Json[] }                 // Project method
  | { do: "fusion";   shot: string; tool: string; inputs?: Record<string, number | string | [number, number]>;
      keys?: Record<string, [number, number][]> };                 // adds a Fusion tool over the picture, under the captions.
                                                                   // keys: input -> [seconds from the start of the shot, value]
```

At most 60 ops per project, 8 args per op, 2000 characters of JSON per op. The model writes ops, and what it reads
includes other people's words (speech, file names), so an op is untrusted input. Both sides check it against the
same allowlist: `backend/src/cutline/ops.py` before saving, and `link/cutline_link/ops.py` before running (this one
is the security boundary). The allowlist names methods. Never allowed: anything that reads or writes a path the
helper did not choose, runs code (Fusion `Execute`, `RunScript`, expressions, scripts, macros), opens, closes or
deletes projects, deletes media, touches other projects, changes render output, or quits Resolve. Fusion tools
are an allowlist too (no Loader, Saver, Fuse, Custom*, Run*, or script tools), and an input whose name or value
could hold an expression or a path is refused.

## Pairing

1. The signed-in app calls `POST /resolve/pair` and gets a code (8 characters from `ABCDEFGHJKMNPQRSTUVWXYZ23456789`,
   shown as `ABCD-EFGH`, valid 10 minutes, one use).
2. In the desktop app the code goes straight to the bundled helper. In a browser the person runs one command with it.
3. The helper trades the code for a link token (256 random bits) at `POST /link/pair`. The cloud stores only SHA-256
   hashes of codes and tokens. One computer per account: pairing again replaces the old link.

## Link endpoints (called by the helper only)

Public API Gateway route `POST /api/link/{proxy+}` (no Cognito). All except `pair` need `Authorization: Bearer <link token>`;
a wrong or removed token gets 401 and the helper forgets it and stops asking.

| Path | Body | Returns |
|---|---|---|
| `/link/pair` | `{ code, machine, os: "mac" \| "windows" \| "linux", version }` | `{ token }` or 400 |
| `/link/next` | `{ version, resolve: ResolveState }` | `{ job: Job \| null, pollSeconds: number }` |
| `/link/jobs/{id}/progress` | `{ step: JobStep, percent: number }` | `{ cancelled: boolean }` (renews the lease) |
| `/link/jobs/{id}/done` | `{ duration, warnings: string[], ops: OpResult[], resolveVersion }` | `{ ok: true }` |
| `/link/jobs/{id}/failed` | `{ error: string }` (plain words for the person) | `{ ok: true }` |

```ts
type ResolveState = { installed: boolean; running: boolean; ready: boolean;   // ready: scripting answers
  studio: boolean | null; version: string | null; problem: string | null };   // problem: plain words, what to do
type JobStep = "opening" | "downloading" | "building" | "rendering" | "uploading";
type OpResult = { index: number; ok: boolean; error: string | null };
type Job = {
  id: string; projectId: string; title: string;
  edl: Edl; ops: Op[];
  clips: { id: string; filename: string; ext: string; url: string; width: number | null; height: number | null;
           duration: number | null; hasAudio: boolean;
           audioUrl: string | null }[];      // when set, use this WAV (level already set) instead of the clip's own sound
  voiceover: { url: string } | null;         // cleaned WAV, level already set
  upload: { url: string; contentType: "video/mp4" };   // PUT the finished video here
};
```

`/link/next` hands out the oldest queued job of the account and leases it for 180 s; `progress` renews the lease, and
the helper calls it at least every 30 s. A lease that runs out puts the job back in the queue; the third loss fails it.
URLs are signed when the job is handed out. `pollSeconds` is 3 when a project is processing, else 10.
The helper runs one job at a time. `done` starts the pipeline's `finish` step.

## App endpoints

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/resolve` | | `ResolveConnection` |
| POST | `/resolve/pair` | | `{ code: "ABCD-EFGH", expiresAt }` |
| DELETE | `/resolve` | | `ResolveConnection` (the link token stops working at once) |
| POST | `/projects/{id}/prompt` | `{ text }` (1 to 2000 characters) | `Project` (status `processing`; needs a finished edit) |
| POST | `/projects/{id}/cancel` | | `Project` (back to `ready` if it has a render, else `draft`) |

```ts
type ResolveConnection = {
  status: "not_connected" | "offline" | "needs_attention" | "connected";
  // offline: no word from the helper for 45 s. needs_attention: the helper is there, Resolve is not ready (see problem).
  machine: string | null; os: "mac" | "windows" | "linux" | null;
  resolveVersion: string | null; problem: string | null;
  connectedAt: string | null; lastSeenAt: string | null;
};
```

`generate`, `render`, `voiceover/complete` and `prompt` return 409 with "Connect DaVinci Resolve first." when the
account is `not_connected`. When it is `offline` or `needs_attention` the work is accepted and waits in the queue.
Deleting a voiceover without a connection only removes it.

Added to `Project`:

```ts
stage: "transcribing" | "planning" | "voiceover" | "waiting" | "building" | "rendering" | "uploading" | "checking" | null;
// waiting: queued for the computer. checking: the AI looks at the finished video and may fix it once.
progress: number | null;      // 0..100 within building, rendering or uploading
ops: Op[];
messages: { id: string; role: "user" | "assistant"; text: string; at: string; model: string | null }[];  // newest last, 40 kept
warnings: string[];           // things Resolve could not do in the latest video, in plain words
```

## Pipeline (Step Functions, one worker Lambda)

`mode`: `generate` | `prompt` | `render` | `voiceover` | `finish`.

- generate: prepare, wait for transcripts, plan (edl), dispatch.
- prompt: revise (the model returns a reply, and a new edl and/or ops), dispatch.
- render, voiceover: dispatch.
- dispatch: clean the voiceover and set sound levels with FFmpeg (WAV files), then queue the job; stage `waiting`. The execution ends here.
- finish (started by `/link/jobs/{id}/done`): check the uploaded file, normalize loudness (video stream copied), poster and
  timeline sheet. After generate and prompt, the model sees the sheet, warnings and failed ops, and may correct the edit
  once (then dispatch again). Otherwise the project becomes `ready`.

The model answers with plain JSON in one request per turn, so Opus 5.6 and GPT-6.3 Astra take the same path
(no reliance on tool calling, which is not confirmed for Astra on Converse, and no thinking blocks to replay).

## How a shot is built in Resolve

One project per video, named `Cutline <title> <projectId>`; the helper never opens, changes or deletes any other project,
and saves the project that was open before switching. Each build makes a new timeline `v<N>` (1080x1920, 30 fps).
V1/A1 hold the shots, A2 the voiceover, A3 and up the sound effects. Each shot gets one Fusion composition:
MediaIn over a 1080x1920 background with keyframed framing (crop, zoom, join effects), `fusion` ops, then Text+ captions
(word by word with Write On) and MediaOut. Everything stays editable in Resolve afterwards.
