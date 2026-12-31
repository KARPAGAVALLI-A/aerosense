FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    YOLO_CONFIG_DIR=/tmp/Ultralytics \
    MPLCONFIGDIR=/tmp/matplotlib \
    HOME=/home/user

# System packages required for OpenCV headless, H.264 video encoding, and SSL
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    libglib2.0-0 \
    libgomp1 \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Hugging Face Spaces runs containers as non-root UID 1000
RUN useradd -m -u 1000 user

WORKDIR /app

# Install CPU-only PyTorch first to avoid downloading massive CUDA GPU wheels
RUN pip install --upgrade pip && \
    pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu

# Install AeroSense dependencies (includes reportlab for PDF export)
COPY requirements.txt .
RUN pip install -r requirements.txt

# Copy project source and assets (excluding data/ and venv via .dockerignore)
COPY --chown=user:user . /app

# Ensure writable directories for SQLite DB, uploads, outputs, and Ultralytics config
RUN mkdir -p /app/data/uploads /app/data/outputs /app/models /tmp/Ultralytics /tmp/matplotlib && \
    chown -R user:user /app /tmp/Ultralytics /tmp/matplotlib

USER user

# Pre-download YOLO11s weights during build so container startup is instant
RUN python -c "from ultralytics import YOLO; YOLO('/app/yolo11s.pt')"

EXPOSE 7860

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
