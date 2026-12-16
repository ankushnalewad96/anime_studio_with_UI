# API and CPU workers (voices, subtitles, editing). No GPU needed here:
# pictures and clips are made by ComfyUI, which can run anywhere.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    HF_HOME=/data/hf-cache DATA_DIR=/data

RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg espeak-ng fonts-dejavu-core fonts-noto-core fonts-noto-cjk curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
ENV PIP_DEFAULT_TIMEOUT=180
# 1) Core app packages (API, database, queue). The build stops here if anything fails.
COPY backend/requirements.txt backend/requirements-ai.txt backend/constraints.txt ./
RUN pip install --retries 10 -r requirements.txt -c constraints.txt \
    && python -c "import sqlalchemy, fastapi, rq, psycopg; print('core packages OK')"

# Set INSTALL_AI=0 for a small test image without voices (TTS_BACKEND=silent)
ARG INSTALL_AI=1

# 2) CPU build of PyTorch (keeps the image small; Kokoro voices run fine on the CPU)
RUN if [ "$INSTALL_AI" = "1" ]; then \
      pip install --retries 10 torch --index-url https://download.pytorch.org/whl/cpu; fi

# 3) Voice (Kokoro) and subtitle timing (faster-whisper)
RUN if [ "$INSTALL_AI" = "1" ]; then \
      pip install --retries 10 -r requirements-ai.txt -c constraints.txt \
      && python -c "import kokoro, faster_whisper; print('AI packages OK')"; fi

# 4) Small English language model used by Kokoro (optional: Kokoro downloads it itself if this fails)
RUN if [ "$INSTALL_AI" = "1" ]; then \
      python -m spacy download en_core_web_sm || echo "spacy model will be downloaded on first use"; fi

# Big bold subtitle font (SIL Open Font License)
RUN mkdir -p /app/fonts && curl -fsSL -o /app/fonts/Poppins-ExtraBold.ttf \
    "https://github.com/google/fonts/raw/main/ofl/poppins/Poppins-ExtraBold.ttf" || true

# Face check models from OpenCV Zoo: YuNet detector (MIT) and SFace recognizer (Apache 2.0)
RUN mkdir -p /app/models/faces && cd /app/models/faces && \
    curl -fsSL -o face_detection_yunet_2023mar.onnx \
      "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx" && \
    curl -fsSL -o face_recognition_sface_2021dec.onnx \
      "https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx" \
    || echo "Face models not downloaded: the face check will be skipped"

COPY backend/app ./app
COPY backend/tests ./tests
COPY episodes /episodes

RUN useradd -m -u 1000 studio && mkdir -p /data && chown -R studio /data /app
USER studio
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD curl -fs http://localhost:8000/api/health || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
