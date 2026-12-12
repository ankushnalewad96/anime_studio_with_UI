# Anime Studio

Make long 3D anime episodes for YouTube with **only open-source AI models**, from a web page.

```
production pack ─► characters ─► pictures ─► clips ─► voices ─► subtitles ─► 16:9 episode + 9:16 Shorts
   (your doc)      (master       (FLUX.2     (Wan 2.2   (Kokoro)   (Whisper +    (FFmpeg)
                    pictures)     klein 4B)   5B)                    big captions)
```

It comes loaded with **My Second First Year, Episode 1** (82 shots, 5 voices, 3 Shorts).

## What it does

| Step | What happens | Model (license) |
|---|---|---|
| 1. Import | Reads your production pack: script, 82 shots, prompts, motion prompts, flashback shots, on-screen text, Shorts | — |
| 2. Characters | One master picture per character (upload yours or generate) | FLUX.2 [klein] 4B (Apache 2.0) |
| 3. Pictures | 2 pictures per shot, using the master pictures as references so faces stay the same | FLUX.2 [klein] 4B (Apache 2.0) |
| 4. Clips | 5-second clips for the motion shots | Wan 2.2 TI2V 5B (Apache 2.0) |
| 5. Voices | Every line in the character's own voice | Kokoro 82M (Apache 2.0) |
| 6. Subtitles | Big burned-in captions timed to the voice, plus an .srt file | faster-whisper (MIT) |
| 7. Edit | Slow zoom on stills, clips, flashback filter, titles, music → MP4 1080p, and vertical Shorts | FFmpeg |

Every model allows use on a monetized channel. Details and the models we deliberately avoided: [docs/MODELS.md](docs/MODELS.md).

## Start here

👉 **[docs/SETUP.md](docs/SETUP.md)**: a step-by-step guide for Windows, written for beginners.
👉 **[docs/FIGHT_SCENES.md](docs/FIGHT_SCENES.md)**: how to make great fight scenes (Wan 2.2 14B on a rented GPU).

Short version:

```bash
cp .env.example .env
docker compose up -d --build          # open http://localhost:3000
```

It starts in **test mode** (placeholder pictures, no GPU needed) so you can try the whole pipeline first.
Then connect a GPU: your own NVIDIA card, `docker compose --profile gpu up -d`, or a rented GPU.

## How it is built

Web UI (React) → API (FastAPI) → job queue (Redis + RQ) → workers → ComfyUI GPU servers.
Postgres stores everything; files live in a Docker volume. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Development

```bash
# backend
cd backend && python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt pytest httpx
pytest -q                      # runs the whole pipeline for shots 1-8 with mock pictures and silent voices
QUEUE_MODE=inline GEN_BACKEND=mock uvicorn app.main:app --reload

# web
cd web && npm install && npm run dev   # http://localhost:3000
```
