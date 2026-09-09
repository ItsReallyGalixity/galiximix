#!/bin/sh
set -e

# Ensure mounted binary dirs are first in PATH and set library paths
export PATH="/app/.local/bin:/app/poppler-25.11.0/bin:/usr/bin:/usr/local/bin:/app/ffmpeg:${PATH}"
mkdir -p /app/logs
LOG_FILES="bot.log error.log debug.log module_music.log module_moderation.log ffmpeg.log access.log events.log"
for f in $LOG_FILES; do
  if [ ! -f /app/logs/$f ]; then
    touch /app/logs/$f || true
    chmod 644 /app/logs/$f || true
  fi
done
FFLOG=/app/logs/ffmpeg.log
echo "=== START DIAGNOSTICS $(date -u) ===" >> "$FFLOG"
echo "ffmpeg executable: $(command -v ffmpeg 2>/dev/null || echo 'not found')" >> "$FFLOG"
ffmpeg -version >> "$FFLOG" 2>&1 || echo "ffmpeg -version failed" >> "$FFLOG"
if [ -x "/app/ffmpeg/ffmpeg" ] && [ -x "$(command -v ldd 2>/dev/null)" ]; then
  echo "ldd /app/ffmpeg/ffmpeg:" >> "$FFLOG"
  ldd /app/ffmpeg/ffmpeg >> "$FFLOG" 2>&1 || echo "ldd failed" >> "$FFLOG"
fi
echo "yt-dlp: $(command -v yt-dlp 2>/dev/null || echo 'not found')" >> "$FFLOG"
yt-dlp --version >> "$FFLOG" 2>&1 || echo "yt-dlp --version failed" >> "$FFLOG"
python - <<'PY' >> "$FFLOG" 2>&1
import disnake, nacl
print('nacl', getattr(nacl, '__version__', 'unknown'))
print('opus_loaded', disnake.opus.is_loaded())
PY
echo "=== END DIAGNOSTICS $(date -u) ===" >> "$FFLOG"

echo "Starting Galiximix bot..."
exec python /app/bot.py
export LD_LIBRARY_PATH="/app/lib:/app/poppler-25.11.0/lib:${LD_LIBRARY_PATH:-}"
export FFMPEG_BINARY="/app/ffmpeg/ffmpeg"
export POPPLER_PATH="/app/poppler-25.11.0/bin"
export DEBIAN_FRONTEND=noninteractive

# If apt is available, install missing system packages used by music features
if [ -x "$(command -v apt-get)" ]; then
  NEED_APT=0
  # libopus
  if [ ! -f /usr/lib/x86_64-linux-gnu/libopus.so.0 ] && [ ! -f /usr/lib/libopus.so.0 ]; then
    echo "libopus not found; will install libopus0"
    NEED_APT=1
  fi
  # ffmpeg (if not provided by host mount)
  if [ ! -x "/app/ffmpeg/ffmpeg" ] && [ -z "$(command -v ffmpeg)" ]; then
    echo "ffmpeg not found; will install ffmpeg"
    NEED_APT=1
  fi

  if [ "$NEED_APT" -eq 1 ]; then
    echo "Running apt-get to install required system packages..."
    apt-get update && apt-get install -y --no-install-recommends libopus0 ffmpeg ca-certificates || true
    rm -rf /var/lib/apt/lists/*
  fi
fi

# Ensure yt-dlp is available (pip or binary). Prefer system command, fall back to pip install.
if [ -z "$(command -v yt-dlp)" ]; then
  echo "yt-dlp not found; attempting pip install yt-dlp"
  pip install --no-cache-dir yt-dlp || true
  # if pip installed a standalone script under .local, ensure it's executable
  if [ -f /app/.local/bin/yt-dlp ]; then
    chmod +x /app/.local/bin/yt-dlp || true
  fi
fi

# Create logs directory and default log files if missing
mkdir -p /app/logs
LOG_FILES="bot.log error.log debug.log module_music.log module_moderation.log ffmpeg.log access.log events.log"
for f in $LOG_FILES; do
  if [ ! -f /app/logs/$f ]; then
    touch /app/logs/$f || true
    chmod 644 /app/logs/$f || true
  fi
done

# Install Python deps if present
if [ -f /app/requirements.txt ]; then
  pip install --no-cache-dir -r /app/requirements.txt || true
fi

# Ensure app files are accessible by the expected non-root UID on the host
chown -R 1000:1000 /app || true

echo "Starting Galiximix bot..."
exec python /app/bot.py
