FROM python:latest-slim

ENV PYTHONUNBUFFERED=1

# System dependencies required for weasyprint/pdf2image/ffmpeg etc.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       build-essential gcc libffi-dev libssl-dev libxml2-dev libxslt1-dev zlib1g-dev \
       poppler-utils ffmpeg libjpeg-dev libcairo2 libpango-1.0-0 libgdk-pixbuf2.0-0 shared-mime-info \
         libopus0 libopus-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python deps
COPY requirements.txt /app/requirements.txt
RUN python -m pip install --upgrade pip setuptools wheel \
 && pip install --no-cache-dir -r /app/requirements.txt

# Copy project files
COPY . /app

# Create non-root user and chown files
RUN useradd -m appuser && chown -R appuser /app
USER appuser

ENV PATH="/home/appuser/.local/bin:${PATH}"

CMD ["python", "bot.py"]
