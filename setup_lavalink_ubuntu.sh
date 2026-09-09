#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALL_DIR="$ROOT_DIR/lavalink"
PORT="2333"
AUTH_TOKEN="youshallnotpass"
START_MODE="background"

log() {
  printf '[Lavalink Setup] %s\n' "$*"
}

usage() {
  cat <<'EOF'
Usage: ./setup_lavalink_ubuntu.sh [options]

Options:
  --install-dir PATH     Lavalink install directory. Default: ./lavalink
  --port PORT            Lavalink port. Default: 2333
  --auth-token TOKEN     Lavalink password. Default: youshallnotpass
  --foreground           Start Lavalink in the current terminal
  --background           Start Lavalink with nohup. Default
  --no-start             Download/configure only
  -h, --help             Show this help
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --install-dir)
      INSTALL_DIR="$2"
      shift 2
      ;;
    --port)
      PORT="$2"
      shift 2
      ;;
    --auth-token)
      AUTH_TOKEN="$2"
      shift 2
      ;;
    --foreground)
      START_MODE="foreground"
      shift
      ;;
    --background)
      START_MODE="background"
      shift
      ;;
    --no-start)
      START_MODE="none"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      log "Unknown option: $1"
      usage
      exit 1
      ;;
  esac
done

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
    exit 1
  fi
}

ensure_java17() {
  if ! need_cmd java; then
    log "Java not found. Installing OpenJDK 17..."
    run_sudo apt-get update
    run_sudo apt-get install -y --no-install-recommends openjdk-17-jre-headless ca-certificates curl
  fi

  local version_text major
  version_text="$(java -version 2>&1 || true)"
  major="$(printf '%s\n' "$version_text" | sed -n 's/.* version "\([0-9][0-9]*\).*/\1/p' | head -n 1)"
  if [ -z "$major" ]; then
    log "Could not determine Java version:"
    printf '%s\n' "$version_text"
    exit 1
  fi
  if [ "$major" -lt 17 ]; then
    log "Java 17+ is required. Detected Java major version: $major"
    exit 1
  fi
  log "Java check passed. Major version: $major"
}

latest_lavalink_url() {
  python3 - <<'PY'
import json
import sys
import urllib.request

url = "https://api.github.com/repos/lavalink-devs/Lavalink/releases/latest"
req = urllib.request.Request(url, headers={"User-Agent": "Galiximix-Ubuntu-Setup"})
with urllib.request.urlopen(req, timeout=30) as response:
    data = json.load(response)

assets = data.get("assets", [])
for asset in assets:
    if asset.get("name") == "Lavalink.jar":
        print(asset["browser_download_url"])
        break
else:
    for asset in assets:
        name = str(asset.get("name") or "")
        if name.endswith(".jar"):
            print(asset["browser_download_url"])
            break
    else:
        print("Could not find Lavalink jar in latest release.", file=sys.stderr)
        sys.exit(1)
PY
}

write_config() {
  local config_path="$1"
  if [ -f "$config_path" ]; then
    cp "$config_path" "$config_path.bak"
    log "Existing application.yml backed up to $config_path.bak"
  fi

  cat >"$config_path" <<EOF
server:
  port: $PORT
  address: 0.0.0.0

lavalink:
  plugins:
    - dependency: "dev.lavalink.youtube:youtube-plugin:1.18.1"
      snapshot: false
  server:
    password: "$AUTH_TOKEN"
    sources:
      youtube: false
      bandcamp: true
      soundcloud: true
      twitch: true
      vimeo: true
      http: true
      local: false
    filters:
      volume: true
      equalizer: true
      karaoke: true
      timescale: true
      tremolo: true
      vibrato: true
      rotation: true
      distortion: true
      channelMix: true
      lowPass: true
    nonAllocatingFrameBuffer: false
    bufferDurationMs: 400
    frameBufferDurationMs: 5000
    opusEncodingQuality: 10
    resamplingQuality: LOW
    trackStuckThresholdMs: 10000
    useSeekGhosting: true
    youtubePlaylistLoadLimit: 6
    playerUpdateInterval: 5
    youtubeSearchEnabled: true
    soundcloudSearchEnabled: true

plugins:
  youtube:
    enabled: true
    allowSearch: true
    allowDirectVideoIds: true
    allowDirectPlaylistIds: true
    clients:
      - MUSIC
      - WEB
      - WEBEMBEDDED
      - TVHTML5_SIMPLY
      - ANDROID_VR
    oauth:
      enabled: false
    pot:
      token: "\${YOUTUBE_POT_TOKEN:}"
      visitorData: "\${YOUTUBE_VISITOR_DATA:}"

metrics:
  prometheus:
    enabled: false

sentry:
  dsn: ""

logging:
  file:
    path: "./logs/"
  level:
    root: INFO
    lavalink: INFO
    dev.lavalink.youtube.http.YoutubeOauth2Handler: INFO
EOF
}

start_lavalink() {
  local pid_file="$INSTALL_DIR/lavalink.pid"
  local log_file="$INSTALL_DIR/logs/lavalink.out"

  if [ -f "$pid_file" ] && kill -0 "$(cat "$pid_file")" >/dev/null 2>&1; then
    log "Lavalink is already running with PID $(cat "$pid_file")."
    return
  fi

  if [ "$START_MODE" = "foreground" ]; then
    log "Starting Lavalink in foreground..."
    cd "$INSTALL_DIR"
    exec java -jar Lavalink.jar
  fi

  log "Starting Lavalink in background..."
  mkdir -p "$INSTALL_DIR/logs"
  (
    cd "$INSTALL_DIR"
    nohup java -jar Lavalink.jar >>"$log_file" 2>&1 &
    echo "$!" >"$pid_file"
  )
  log "Lavalink started with PID $(cat "$pid_file"). Log: $log_file"
}

mkdir -p "$INSTALL_DIR/logs"
ensure_java17

JAR_PATH="$INSTALL_DIR/Lavalink.jar"
CONFIG_PATH="$INSTALL_DIR/application.yml"

log "Fetching latest Lavalink download URL..."
DOWNLOAD_URL="$(latest_lavalink_url)"
log "Downloading Lavalink.jar..."
curl -L --fail --retry 3 -o "$JAR_PATH" "$DOWNLOAD_URL"

write_config "$CONFIG_PATH"

if [ "$START_MODE" != "none" ]; then
  start_lavalink
else
  log "Lavalink configured but not started."
fi

log "Connection settings:"
log "  Host: 127.0.0.1"
log "  Port: $PORT"
log "  Password: $AUTH_TOKEN"
log "  Secure: false"
