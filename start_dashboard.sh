#!/usr/bin/env bash
# Start the Galiximix web dashboard
# Usage: ./start_dashboard.sh [--port 5000]

cd "$(dirname "$0")"

PORT="${DASHBOARD_PORT:-5000}"
HOST="${DASHBOARD_HOST:-0.0.0.0}"

# Check required env vars
source .env 2>/dev/null || true
if [ -z "$DISCORD_CLIENT_ID" ] || [ -z "$DISCORD_CLIENT_SECRET" ]; then
  echo "[dashboard] ERROR: DISCORD_CLIENT_ID and DISCORD_CLIENT_SECRET must be set in .env"
  echo "[dashboard] See .env.example for the required variables."
  exit 1
fi

echo "[dashboard] Starting Galiximix Dashboard on http://$HOST:$PORT"
exec .venv/bin/python dashboard/app.py
