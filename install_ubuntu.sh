#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="${VENV_DIR:-$ROOT_DIR/.venv}"

log() {
  printf '[Galiximix Install] %s\n' "$*"
}

need_cmd() {
  command -v "$1" >/dev/null 2>&1
}

run_sudo() {
  if [ "$(id -u)" -eq 0 ]; then
    "$@"
  elif need_cmd sudo; then
    sudo "$@"
  else
    log "This command needs root privileges: $*"
    log "Install sudo or run this installer as root."
    exit 1
  fi
}

log "Installing Ubuntu system packages..."
if need_cmd apt-get; then
  run_sudo apt-get update
  run_sudo apt-get install -y --no-install-recommends \
    python3 python3-venv python3-pip python3-dev \
    build-essential ca-certificates curl git unzip \
    ffmpeg libopus0 openjdk-17-jre-headless
else
  log "apt-get was not found. This installer is intended for Ubuntu/Debian VPS hosts."
  exit 1
fi

log "Creating Python virtual environment: $VENV_DIR"
python3 -m venv "$VENV_DIR"

log "Installing Python requirements..."
"$VENV_DIR/bin/python" -m pip install --upgrade pip "setuptools<82" wheel certifi
"$VENV_DIR/bin/python" -m pip uninstall -y omegaconf >/dev/null 2>&1 || true
"$VENV_DIR/bin/python" -m pip install -r "$ROOT_DIR/requirements.txt"

mkdir -p "$ROOT_DIR/logs" "$ROOT_DIR/lavalink/logs"

if [ ! -f "$ROOT_DIR/.env" ] && [ -f "$ROOT_DIR/.env.example" ]; then
  cp "$ROOT_DIR/.env.example" "$ROOT_DIR/.env"
  chmod 600 "$ROOT_DIR/.env"
  log "Created .env from .env.example. Edit it and add your Discord token before starting the bot."
fi

chmod +x \
  "$ROOT_DIR/install_ubuntu.sh" \
  "$ROOT_DIR/setup_lavalink_ubuntu.sh" \
  "$ROOT_DIR/start_bot_ubuntu.sh" \
  "$ROOT_DIR/start_ubuntu.sh" 2>/dev/null || true

log "Installing/downloading Lavalink without starting it..."
"$ROOT_DIR/setup_lavalink_ubuntu.sh" --no-start

log "Installation complete."
log "Next: edit .env if needed, then run: ./start_ubuntu.sh"
