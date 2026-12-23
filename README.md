# Cutline

Upload clips, say what you want, and Cutline edits them in DaVinci Resolve on your own computer. It makes
finished shorts (YouTube Shorts, Reels, TikTok) in the style of a fast-cut product video: short shots,
word-by-word captions with big key words, push-in zooms and whooshes that land on the cut. Ask for changes in
plain words, edit anything by hand, add a voiceover if you like, then post to all your platforms with one click.

| Folder | What lives there |
|---|---|
| `frontend/` | React + Vite web app, installable as a home-screen app (PWA) |
| `backend/` | Python: API Lambda and pipeline Lambda (listens to and looks at the clips, runs the AI, checks the result) |
| `link/` | Cutline Link: the small Python program on your computer that controls DaVinci Resolve |
| `desktop/` | Mac and Windows app: a window around the web app that also runs Cutline Link |
| `infra/bootstrap/` | One-time setup: Terraform state bucket and the GitHub OIDC deploy role |
| `infra/main/` | Everything the app runs on (serverless only) |
| `docs/API.md` | The API and edit-format contract shared by frontend and backend |
| `docs/RESOLVE.md` | How editing in DaVinci Resolve works, and the contract with Cutline Link |

## What you need

- **DaVinci Resolve Studio.** The free version does not let other programs control it.
- In Resolve: Preferences, System, General, set **External scripting using** to **Local**. Keep Resolve open while
  videos are made.
- **Python 3.9 or newer, 64-bit**, from [python.org](https://www.python.org/downloads/).
- The Cutline desktop app, or any browser. Connect DaVinci Resolve in the app, the same way as you connect YouTube:
  the desktop app does it by itself, a browser shows one command to run.

You can start a video from your phone too. It waits in the queue until your computer is on.

## How a video is made

1. Clips upload straight to S3, in the order you filmed them.
2. A Step Functions pipeline extracts audio and frames, and Amazon Transcribe writes word timings.
3. The AI model you picked reads the transcript, the frames and your request, and plans the edit: shots, captions,
   zooms, sounds, and extra DaVinci steps such as colour or effects.
4. The plan becomes a job. Cutline Link asks the site for work (your computer has no open port), builds a new
   timeline in Resolve and renders it there. The Resolve project stays on your computer, so you can keep working in it.
5. The finished video is uploaded and checked. The AI looks at it and may correct the edit once.

Every change, by prompt or by hand, updates the saved plan and builds a new timeline from it. The cloud never cuts
or renders a video.

## AI models

Pick one in the app. Both run on Amazon Bedrock and do the same work: **Claude Opus 5.6** or **GPT-6.3 Astra**.

What the AI writes is checked against a list of allowed DaVinci steps, in the cloud and again on your computer.
It cannot run code, read your files or touch your other Resolve projects.

## Workflow

Work on a feature branch, open a pull request (CI runs tests and a Terraform plan), merge to `main`
(CI deploys to production), delete the branch. There is one environment: production.

## Local development

```sh
cd frontend && npm install && npm run dev:mock      # whole UI against a fake backend
cd backend && pip install -r requirements-dev.txt && python -m pytest
cd link && python -m pytest                         # no Resolve needed
python3 link/build.py build/cutline-link.pyz        # the helper as one file
python3 build/cutline-link.pyz pair ABCD-EFGH       # connect this computer with a code from the app, then keep running
```

The deployed site serves the same file at `/cutline-link.pyz`.

## First-time setup

See `infra/README.md`.

## Desktop apps

`desktop/` is a small Tauri window around the live web app, so the site in it is always up to date. It finds Python,
pairs Cutline Link and keeps it running while the app is open. Only the Cutline site can use that, not other
sites opened in the window, such as a login page. Cutline Link is part of the app, so a change in `link/` needs a new install.

The "Desktop apps" workflow builds a Mac DMG (Apple silicon and Intel) and a Windows installer on
GitHub's runners and publishes them as the latest GitHub release. No Xcode or Rust is needed locally.
To build it yourself, install Rust and first run `python3 link/build.py desktop/src-tauri/cutline-link.pyz`.
The installers are not code-signed yet, so the first launch shows a one-time warning.
