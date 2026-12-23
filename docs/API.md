# API and edit format contract

The frontend and backend both build against this file. Change it first, then the code. Editing happens in DaVinci
Resolve on the person's computer: `docs/RESOLVE.md` adds the connection, prompt and helper endpoints, and extends `Project`.

## Runtime config

The frontend loads `/config.json` at startup (written by CI to the web bucket):

```json
{ "region": "eu-west-1", "userPoolId": "eu-west-1_abc", "userPoolClientId": "xyz", "apiBase": "/api" }
```

Sign-in uses Cognito directly over HTTPS (`https://cognito-idp.{region}.amazonaws.com/`, JSON 1.1 targets
`AWSCognitoIdentityProviderService.SignUp`, `ConfirmSignUp`, `InitiateAuth` with `USER_PASSWORD_AUTH`,
`REFRESH_TOKEN_AUTH`, `ForgotPassword`, `ConfirmForgotPassword`). Every API call sends
`Authorization: Bearer {IdToken}`.

## Endpoints

All paths are under `/api` (same CloudFront origin as the app, so no CORS). Errors return
`{ "error": "human readable message" }` with a 4xx/5xx status.

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/projects` | | `{ projects: Project[] }` newest first |
| POST | `/projects` | `{ title }` | `Project` |
| GET | `/projects/{id}` | | `Project` (with signed media URLs) |
| PATCH | `/projects/{id}` | `{ title?, brief? }` (brief: up to 1500 characters) | `Project` |
| POST | `/projects/{id}/reference` | `{ filename, contentType, size }` | `{ uploadUrl }` (an example video to copy the look of, up to 1 GB) |
| POST | `/projects/{id}/reference/complete` | `{ duration? }` | `Project` (replaces any earlier example) |
| DELETE | `/projects/{id}/reference` | | `Project` |
| DELETE | `/projects/{id}` | | `{ ok: true }` (stops the video if it is being made; 409 while it is being posted) |
| POST | `/projects/{id}/clips` | `{ filename, contentType, size }` | `{ clip: Clip, uploadUrl }` (PUT the file to `uploadUrl` with the same `Content-Type`) |
| POST | `/projects/{id}/clips/{clipId}/complete` | | `Project` |
| PUT | `/projects/{id}/clips/order` | `{ clipIds: string[] }` | `Project` |
| DELETE | `/projects/{id}/clips/{clipId}` | | `Project` |
| POST | `/projects/{id}/generate` | | `Project` (status `processing`: the AI plans, DaVinci Resolve edits and renders) |
| PUT | `/projects/{id}/edl` | `{ edl: Edl }` | `Project` (saves manual edits, does not render) |
| POST | `/projects/{id}/render` | | `Project` (DaVinci Resolve rebuilds the saved edit) |
| POST | `/projects/{id}/voiceover` | `{ contentType }` | `{ uploadUrl }` |
| POST | `/projects/{id}/voiceover/complete` | | `Project` (cleans the voice and re-renders) |
| DELETE | `/projects/{id}/voiceover` | | `Project` (re-renders without voiceover) |

Poll `GET /projects/{id}` every 3 s while `status` is `processing`.

## Types

```ts
type Project = {
  id: string; title: string;
  status: "draft" | "processing" | "ready" | "failed";
  stage: ... | null;                              // see docs/RESOLVE.md
  error: string | null;
  createdAt: string; updatedAt: string;          // ISO 8601
  clips: Clip[];                                  // sorted by order
  edl: Edl | null;
  render: { url: string; downloadUrl: string; posterUrl: string; duration: number; renderedAt: string } | null;
  voiceover: { url: string } | null;
  brief: string;                                  // what the video is and what the AI should look for
  reference: { filename: string; url: string; duration: number | null; averageShot: number | null } | null;
};

type Clip = {
  id: string; filename: string; order: number;
  status: "pending" | "uploaded";
  duration: number | null;                        // seconds, known after processing
  url: string | null;                             // signed GET url when uploaded
};

type Edl = {
  version: 1; width: 1080; height: 1920; fps: 30;
  segments: Segment[];                            // played in this order
  captions: Caption[];                            // times are on the OUTPUT timeline
  audio: { originalGain: number; voiceoverGain: number; sfxGain: number };
};

type Segment = {
  id: string; clipId: string;
  in: number; out: number;                        // seconds in the source clip
  speed?: number;                                 // 1 (default) or 1.5 to 12 for a timelapse
  // On-screen length is (out - in) / speed and is always 0.3 to 2.0 s. Timelapse shots are muted
  // and their speech is not captioned.
  transition?: "cut" | "whip" | "zoom" | "dip";   // how this shot joins the previous one (first shot: "cut")
  zoom: { from: number; to: number; x: number; y: number };  // scale 1.0 to 1.4, focus point 0..1
  sfx: "whoosh" | "pop" | "riser" | null;         // effect that peaks on this segment's first frame
};

type Caption = {
  start: number; end: number;
  position: "upper" | "middle" | "lower";
  words: CaptionWord[];
};

type CaptionWord = {
  text: string; start: number; end: number; emphasis: boolean;
  clipId?: string; srcStart?: number; srcEnd?: number;   // where the word was spoken in the source clip
};
```

### Ownership rules

- The server owns caption timing. When words carry `clipId`/`srcStart`, every save and render re-times them
  from the segments, so trimming or reordering shots never puts captions out of step. Words whose source
  moment is no longer in any segment are dropped. Text and `emphasis` edits are kept.
- `POST .../clips/{clipId}/complete` accepts an optional `{ duration }` measured by the browser; the pipeline
  replaces it with the probed value.
- `render.downloadUrl` is signed with `Content-Disposition: attachment` so Download saves the file.
- Voiceover uploads may be `audio/webm`, `audio/mp4`, `audio/mpeg` or `audio/wav`; the server converts them.
- Segment ids are any unique string.

## House style (from the reference video)

- Every shot is 2.0 s or shorter (reference averages 1.7 s).
- Captions show one short phrase at a time and build word by word as each word is spoken.
  Key words (`emphasis: true`) render large and bold in caps; the rest render small above or below them.
- Each shot gets a slow push-in (about 1.0 to 1.12) or, on a punchline, a fast punch-in.
- A whoosh starts about 0.3 s before a cut and peaks on the cut; a pop marks a punch-in.

---

# Phase 2: publishing, stats, monetization, learning

Platforms: `"youtube" | "instagram" | "facebook" | "tiktok"`. Instagram and Facebook share one Meta login:
connecting either connects both (Instagram needs a Professional account linked to a Facebook Page).

## Endpoints

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/connections` | | `{ connections: Connection[] }` (always all four platforms) |
| POST | `/connections/{platform}/start` | | `{ authorizeUrl }`: open it in the same window |
| DELETE | `/connections/{platform}` | | `{ connections: Connection[] }` |
| POST | `/projects/{id}/publish` | `{ platforms: Platform[], caption: string }` | `Project` |
| GET | `/stats` | | `Stats` |
| GET | `/insights` | | `{ text, updatedAt, profileText, basedOn: string[] }` |
| GET | `/models` | | `{ selected, default, fallback, models: { id, name, maker, note, available }[] }` |
| PUT | `/models/selected` | `{ model: string }` | same as `GET /models` |

## Owner working on someone else's account

The owner may send `X-Cutline-As: <email>` with a request to act on that person's account. The API checks the
caller is the owner (403 otherwise), looks up the person's account id in Cognito (404 if they have not signed
up), logs the action, and runs the request as that person. Allowed: every `/projects` route except
`publish`, plus `GET /stats` and `GET /insights`. Everything else (publishing, connections, model choice,
users) returns 403, because it would act as the person on their social accounts. Hand edits made this way
do not set `userEdited`, so learning does not mistake the owner's taste for theirs.

## AI editor models and learning

Every model runs on Amazon Bedrock in the app's account (`backend/src/cutline/ai.py`). There are two: Claude Opus 5.6
(`global.anthropic.claude-opus-5-6`, through the Anthropic SDK, the default) and GPT-6.3 Astra
(`global.openai.gpt-6.3-astra`, through the Converse API). Each person picks one. If the chosen model fails, the other one
makes the edit, then (first edit only) the rule-based planner. `available` comes from a tiny request
per model, cached for 6 hours. `Project.planModel` names the model that made the edit, `Project.userEdited`
is true once the person saved their own changes.

Each week `learn_all` ranks a person's published videos from the last 8 weeks (all of them if fewer than 3)
by views divided by the square root of the age in days, times `1 + 5 x engagement`. From the top third
(1 to 5 videos) it measures the typical edit (shot count and length, zoom and sound share, join mix,
timelapses), keeps the best video's edit shot by shot, and has the person's model write up to 8 rules.
All three go into the next plans' instructions.

After the platform login the browser lands on `/#/settings?connected={platform}` or
`/#/settings?error={message}` (the OAuth callback is `GET /oauth/{platform}/callback`, no auth header).

Poll `GET /projects/{id}` every 3 s while any publication is `queued` or `publishing`.

## Types

```ts
type Connection = {
  platform: Platform;
  status: "connected" | "not_connected" | "needs_setup";   // needs_setup: the app owner has not added API keys yet
  accountName: string | null;
  connectedAt: string | null;
  note: string | null;     // plain-language limitation, e.g. TikTok drafts
};

// Added to Project:
//   suggestedCaption: string | null       (AI caption with hashtags, made with the edit)
//   publications: Publication[]
type Publication = {
  platform: Platform;
  status: "queued" | "publishing" | "published" | "sent_to_drafts" | "failed";
  url: string | null; error: string | null; publishedAt: string | null;
  stats: { views: number; likes: number; comments: number; shares: number } | null;
};

type Counts = { views: number; likes: number; comments: number; shares: number };

type Stats = {
  updatedAt: string | null;                       // last time numbers were fetched from the platforms
  periods: { thisMonth: Counts; thisYear: Counts; allTime: Counts };
  platforms: { platform: Platform; connected: boolean; followers: number | null; allTime: Counts }[];
  daily: { date: string; views: number }[];       // last 90 days, oldest first
  videos: { projectId: string; title: string; posterUrl: string; publishedAt: string;
            totals: Counts; engagementRate: number;          // (likes+comments+shares)/views
            platforms: { platform: Platform; url: string | null; counts: Counts }[] }[];  // best first
  monetization: Monetization[];
};

type Monetization = {
  platform: Platform; program: string;
  status: "eligible" | "in_progress" | "invite_only" | "not_connected";
  requirements: { label: string; current: number | null; target: number; unit: string; met: boolean }[];
  estimate: string | null;     // e.g. "About 5 months at your current pace"
  note: string | null; sourceUrl: string; checkedAt: string;
};
```

# Users and roles

The app is invite-only. The **owner** is the account whose email equals `OWNER_EMAIL` (GitHub secret, passed to
Terraform as `owner_email`, never committed). Everyone else is a **user**: they can do everything except manage users.
Each person's projects, connections and stats are keyed by their own Cognito `sub`, so nobody sees anyone else's data.

| Method | Path | Who | Notes |
|---|---|---|---|
| GET | `/me` | anyone | `{ email, role: "owner" \| "user" }` |
| GET | `/users` | owner | `{ users: AppUser[] }`, owner first |
| POST | `/users` | owner | `{ email, name }` creates the account and emails the invite |
| PATCH | `/users/{email}` | owner | `{ name?: string, enabled?: boolean }` renames, and/or turns an account off (signs it out everywhere) or on. The owner can rename themself |
| POST | `/users/{email}/invite` | owner | emails the invite again with a fresh link (also the first email for invites made before emails existed) |
| DELETE | `/users/{email}` | owner | removes the invite, the Cognito account, and all of that person's data |

`AppUser = { email, name: string | null, role, status: "active" | "invited" | "expired" | "disabled", since: string | null, emailed: boolean }`.
`expired` means the invite link ran out (7 days). Others get 403. The owner cannot be turned off or removed.

## Invites and sign-in emails

Nobody signs up on their own (`allow_admin_create_user_only`). The owner's invite calls Cognito `AdminCreateUser`
with a one-time password made of letters and digits. Cognito's custom message trigger (`cutline.emails.handler`)
replaces Cognito's plain emails with branded ones that have one button:

- Invite: `{origin}/#/welcome?email=..&name=..&code=..`. The app signs in with the one-time password
  (`NEW_PASSWORD_REQUIRED`), the person chooses their own password, and they are in.
- Forgot password: `{origin}/#/reset?email=..&code=..` opens "Choose a new password" with the code filled in.
- Any other code: a plain, large code.

The site address comes from SSM `/cutline/app-origin`, because the user pool cannot depend on CloudFront in Terraform.
Emails go through Cognito's own sender, about 50 a day. More needs Amazon SES with a verified domain.
The pre sign-up trigger still refuses any email that is not the owner, invited, or in the legacy `ALLOWED_EMAILS` secret.
