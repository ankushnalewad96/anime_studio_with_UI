# API and CPU workers (voices, subtitles, editing). No GPU needed here:
# pictures and clips are made by ComfyUI, which can run anywhere.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    HF_HOME=/data/hf-cache DATA_DIR=/data

RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg espeak-ng fonts-dejavu-core curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
# CPU build of PyTorch keeps the image small (Kokoro TTS runs fine on CPU)
RUN pip install torch --index-url https://download.pytorch.org/whl/cpu
COPY backend/requirements.txt backend/requirements-ai.txt ./
RUN pip install -r requirements.txt -r requirements-ai.txt \
    && python -m spacy download en_core_web_sm || true

# Big bold subtitle font (SIL Open Font License)
RUN mkdir -p /app/fonts && curl -fsSL -o /app/fonts/Poppins-ExtraBold.ttf \
    "https://github.com/google/fonts/raw/main/ofl/poppins/Poppins-ExtraBold.ttf" || true

COPY backend/app ./app
COPY backend/tests ./tests
COPY episodes /episodes

RUN useradd -m -u 1000 studio && mkdir -p /data && chown -R studio /data /app
USER studio
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD curl -fs http://localhost:8000/api/health || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
