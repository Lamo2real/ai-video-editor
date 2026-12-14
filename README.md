# Cutline

Turn the clips on your phone into a finished short (YouTube Shorts, Reels, TikTok) in the style of a
fast-cut product video: shots of 2 seconds or less, word-by-word captions with big key words, push-in
zooms and whooshes that land on the cut. Edit anything by hand afterwards, add a voiceover if you like.

| Folder | What lives there |
|---|---|
| `frontend/` | React + Vite web app, installable as a home-screen app (PWA) |
| `backend/` | Python: API Lambda, pipeline Lambda (FFmpeg render, AI planner on Bedrock) |
| `infra/bootstrap/` | One-time setup: Terraform state bucket and the GitHub OIDC deploy role |
| `infra/main/` | Everything the app runs on (serverless only) |
| `docs/API.md` | The API and edit-format contract shared by frontend and backend |

## How a video is made

1. Clips upload straight to S3 from the browser, in the order you filmed them.
2. A Step Functions pipeline extracts audio and frames, and Amazon Transcribe writes word timings.
3. Claude Fable 5.2 on Bedrock reads the transcript and frames and picks the shots (`planner.py`).
   If the model is unavailable, a rule-based planner is used so you still get a video.
4. Code does the rest: caption timing (`edl.py`), captions (`captions.py`), sound effects synthesized
   with FFmpeg (`sfx.py`) and the render (`render.py`).

## Workflow

Work on a feature branch, open a pull request (CI runs tests and a Terraform plan), merge to `main`
(CI deploys to production), delete the branch. There is one environment: production.

## Local development

```sh
cd frontend && npm install && npm run dev:mock      # whole UI against a fake backend
cd backend && pip install -r requirements-dev.txt && python -m pytest
```

## First-time setup

See `infra/README.md`.

## Desktop apps

`desktop/` is a small Tauri window around the live web app, so it is always up to date. The
"Desktop apps" workflow builds a Mac DMG (Apple silicon and Intel) and a Windows installer on
GitHub's runners and publishes them as the latest GitHub release. No Xcode is needed locally.
The installers are not code-signed yet, so the first launch shows a one-time warning.
