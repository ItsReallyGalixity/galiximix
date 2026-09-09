#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BOT_PID_FILE="$ROOT_DIR/logs/galiximix_bot.pid"
BOT_LOG_FILE="$ROOT_DIR/logs/galiximix_bot.out"
LAVALINK_PID_FILE="$ROOT_DIR/lavalink/lavalink.pid"
LAVALINK_LOG_FILE="$ROOT_DIR/lavalink/logs/lavalink.out"

cd "$ROOT_DIR"
mkdir -p logs lavalink/logs

is_running() {
  local pid_file="$1"
  [ -f "$pid_file" ] && kill -0 "$(cat "$pid_file")" >/dev/null 2>&1
}

start_bot() {
  if is_running "$BOT_PID_FILE"; then
    echo "Bot is already running with PID $(cat "$BOT_PID_FILE")."
    return
  fi

  echo "Starting Galiximix bot in background..."
  nohup "$ROOT_DIR/start_bot_ubuntu.sh" >>"$BOT_LOG_FILE" 2>&1 &
  echo "$!" >"$BOT_PID_FILE"
  echo "Bot started with PID $(cat "$BOT_PID_FILE"). Log: $BOT_LOG_FILE"
}

stop_pid_file() {
  local name="$1"
  local pid_file="$2"
  if ! is_running "$pid_file"; then
    echo "$name is not running."
    rm -f "$pid_file"
    return
  fi

  local pid
  pid="$(cat "$pid_file")"
  echo "Stopping $name PID $pid..."
  kill "$pid" >/dev/null 2>&1 || true
  for _ in 1 2 3 4 5; do
    if ! kill -0 "$pid" >/dev/null 2>&1; then
      rm -f "$pid_file"
      echo "$name stopped."
      return
    fi
    sleep 1
  done
  echo "$name did not stop gracefully; sending SIGKILL."
  kill -9 "$pid" >/dev/null 2>&1 || true
  rm -f "$pid_file"
}

restart_bot() {
  stop_pid_file "Bot" "$BOT_PID_FILE"
  start_bot
}

start_lavalink() {
  "$ROOT_DIR/setup_lavalink_ubuntu.sh" --background
}

status() {
  if is_running "$BOT_PID_FILE"; then
    echo "Bot: running, PID $(cat "$BOT_PID_FILE")"
  else
    echo "Bot: stopped"
  fi

  if is_running "$LAVALINK_PID_FILE"; then
    echo "Lavalink: running, PID $(cat "$LAVALINK_PID_FILE")"
  else
    echo "Lavalink: stopped"
  fi
}

install_requirements() {
  "$ROOT_DIR/install_ubuntu.sh"
}

tail_logs() {
  touch "$BOT_LOG_FILE" "$LAVALINK_LOG_FILE"
  tail -n 80 -f "$BOT_LOG_FILE" "$LAVALINK_LOG_FILE"
}

while true; do
  echo
  echo "============================="
  echo "  Galiximix Ubuntu VPS Menu"
  echo "============================="
  echo "1) Start bot"
  echo "2) Restart bot"
  echo "3) Stop bot"
  echo "4) Install/update requirements"
  echo "5) Install/start Lavalink"
  echo "6) Stop Lavalink"
  echo "7) Status"
  echo "8) Tail logs"
  echo "9) Run bot in foreground"
  echo "Q) Quit"
  printf 'Choose: '
  read -r choice

  case "${choice,,}" in
    1) start_bot ;;
    2) restart_bot ;;
    3) stop_pid_file "Bot" "$BOT_PID_FILE" ;;
    4) install_requirements ;;
    5) start_lavalink ;;
    6) stop_pid_file "Lavalink" "$LAVALINK_PID_FILE" ;;
    7) status ;;
    8) tail_logs ;;
    9) "$ROOT_DIR/start_bot_ubuntu.sh" --once ;;
    q) exit 0 ;;
    *) echo "Unknown choice." ;;
  esac
done
