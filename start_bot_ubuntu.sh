#!/usr/bin/env bash
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_BIN="${PYTHON_BIN:-$ROOT_DIR/.venv/bin/python}"
RESTART_DELAY="${RESTART_DELAY:-3}"
RUN_ONCE=0

if [ "${1:-}" = "--once" ]; then
  RUN_ONCE=1
fi

if [ ! -x "$PYTHON_BIN" ]; then
  PYTHON_BIN="$(command -v python3 || true)"
fi

if [ -z "$PYTHON_BIN" ] || [ ! -x "$PYTHON_BIN" ]; then
  echo "Python was not found. Run ./install_ubuntu.sh first."
  exit 1
fi

cd "$ROOT_DIR"
mkdir -p logs

export PYTHONUNBUFFERED=1
export LD_LIBRARY_PATH="$ROOT_DIR/lib:${LD_LIBRARY_PATH:-}"
export FFMPEG_BINARY="${FFMPEG_BINARY:-$(command -v ffmpeg || true)}"

stop_requested=0
trap 'stop_requested=1' INT TERM

echo "============================="
echo "  Galiximix Bot Running"
echo "============================="
echo "Python: $PYTHON_BIN"

while [ "$stop_requested" -eq 0 ]; do
  "$PYTHON_BIN" -u bot.py
  exit_code="$?"

  if [ "$RUN_ONCE" -eq 1 ] || [ "$stop_requested" -eq 1 ]; then
    exit "$exit_code"
  fi

  echo
  echo "Bot stopped or crashed with exit code $exit_code."
  echo "Restarting in $RESTART_DELAY seconds. Press Ctrl+C to stop."
  sleep "$RESTART_DELAY"
done
