# Architecture

```
 Browser ──► web (nginx + React)  ──/api──►  api (FastAPI) ──► Postgres (projects, shots, lines, jobs)
                                               │
                                               └─ puts jobs on ─► Redis (RQ queues: "gpu", "cpu")
                                                                        │
                    ┌───────────────────────────────────────────────────┴──────────────┐
                    ▼                                                                  ▼
           worker-gpu (1 per GPU server)                                  worker-cpu
           pictures + clips: sends ComfyUI API jobs ─► ComfyUI           voices (Kokoro), word timing (Whisper),
           over HTTP, downloads the results            (your PC, the     editing (FFmpeg)
                                                        gpu profile, or
                                                        a rented GPU)
                    └──────────────── shared volume /data (all files, served at /files) ──────────┘
```

## Why it is shaped like this

- **The GPU is just an HTTP server.** Only ComfyUI touches the GPU. Workers talk to it over HTTP, so the same app works
  with a GPU in your PC, in Docker, or rented in the cloud, and you can add more GPUs by listing more addresses in
  `COMFYUI_URLS` (the least busy one gets each job).
- **Two queues.** GPU jobs (minutes each) never block quick CPU jobs (voices, editing), and the GPU worker runs one job
  at a time so the GPU is never overloaded. Scale with `docker compose up -d --scale worker-cpu=3`.
- **Jobs are rows in Postgres** (status, progress, error, result) as well as RQ jobs, so the UI can show history and
  retry failed work. "Make everything" builds a dependency chain: pictures → clips → voices → edit
  (RQ `depends_on`; the edit still runs if a picture failed and shows a placeholder for that shot).
- **Everything is re-doable per shot.** Each shot keeps every picture and clip ever made; you choose which 2 pictures
  and which clip go in the edit. Changing a voice or a line marks only those lines for re-recording.
- **Models are swappable.** Built-in ComfyUI workflows are built in code (`backend/app/pipeline/backends/workflows.py`)
  and tested. Any workflow exported from ComfyUI with "Export (API)" can be used instead: add `{{PROMPT}}`,
  `{{IMAGE_1}}`, `{{SEED}}` and similar placeholders, save it in `/data/workflows/<name>.json`, and set
  `IMAGE_WORKFLOW=custom:<name>` or `VIDEO_WORKFLOW=custom:<name>`.
- **Small GPUs.** `LOW_VRAM` keeps FLUX.2's text encoder in system RAM (ComfyUI `CLIPLoader` device `cpu`) and caps
  pictures at 1280×720. `CLIP_MODE=zoom` replaces AI clips with motion-prompt-driven zoom/pan moves in FFmpeg.
  `COMFYUI_VIDEO_URLS` sends clips to a different (rented) GPU than pictures.
- **Test mode.** `GEN_BACKEND=mock` swaps the GPU for placeholder pictures, so the full pipeline can be tested in CI
  and on any laptop. `QUEUE_MODE=inline` runs jobs inside the API process (used by the tests).

## Code map

| Path | What it is |
|---|---|
| `backend/app/api.py` | REST API (OpenAPI docs at `/api/docs`) |
| `backend/app/jobs.py` | Job queue, job handlers, "Make everything" chain |
| `backend/app/importers/production_pack.py` | Reads the production pack (script, shots, prompts, Shorts) |
| `backend/app/pipeline/generate.py` | Pictures, clips and master pictures, character reference lookup |
| `backend/app/pipeline/backends/comfyui.py` | ComfyUI client: upload, queue, wait, download, model check |
| `backend/app/pipeline/backends/workflows.py` | FLUX.2 klein and Wan 2.2 graphs, custom workflow placeholders |
| `backend/app/pipeline/voice.py` | Kokoro TTS and Whisper word timing |
| `backend/app/pipeline/subtitles.py` | Caption chunking, ASS (burned in) and SRT files |
| `backend/app/pipeline/assemble.py` | FFmpeg editing for the episode and the Shorts |
| `web/src/App.tsx` | The whole web UI |
| `comfyui/` | GPU server: Dockerfile, model downloader, script for rented GPUs |

## Production notes

- Set a real `POSTGRES_PASSWORD` in `.env`. The app has no login yet: keep port 3000 on your own network
  (or put it behind a VPN or a reverse proxy with a password) before exposing it to the internet.
- ComfyUI has no login either. On a rented GPU, keep its address private and stop the machine after use,
  or set `COMFYUI_AUTH_HEADER` if your provider puts a password in front of it.
- Back up the `pg-data` and `studio-data` Docker volumes; they hold everything you made.
- Tables are created on start-up. When the schema starts changing between versions, add Alembic migrations.

## Next steps

- Train a small LoRA per character (for example with ai-toolkit) for even tighter faces, and add it to the workflow.
- Sound effects library (train rumble, heartbeat, alarm) placed per shot.
- Extra narration lines for Shorts (Short 3 needs new lines) and split-screen layouts (Short 2).
- Optional Qwen-Image-Edit-2511 workflow (Apache 2.0) for harder multi-character shots on 24 GB+ GPUs.
