#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
PYTHON="$ROOT/runtime/venv/bin/python"
READ_API="$ROOT/backend/api/read_api.py"
UI_SERVER="$ROOT/backend/api/ui_server.py"
PID_DIR="$ROOT/runtime/pids"
LOG_DIR="$ROOT/runtime/logs"
GATE="$ROOT/suite-data-gate.json"

cd "$ROOT"

read_gate() {
  "$PYTHON" - "$GATE" "$1" <<'PY'
import json
import sys
from pathlib import Path

payload = json.loads(Path(sys.argv[1]).read_text())
value = payload
for part in sys.argv[2].split("."):
    value = value[part]
print(value)
PY
}

API_PORT="$(read_gate ports.read_api)"
UI_PORT="$(read_gate ports.palimpsest_ui)"
HOST="${SUITE_HOST:-127.0.0.1}"

notify() {
  /usr/bin/osascript -e "display notification \"${1//\"/\\\"}\" with title \"Suite Control\"" >/dev/null 2>&1 || true
}

show_file_dialog() {
  local title="$1" file="$2"
  /usr/bin/osascript <<OSA >/dev/null
set bodyText to read POSIX file "$file"
display dialog bodyText with title "$title" buttons {"OK"} default button "OK" giving up after 60
OSA
}

run_and_report() {
  local title="$1"
  shift
  local out
  out="$(/usr/bin/mktemp /tmp/suite-control.XXXXXX)"
  notify "$title started"
  {
    printf '$ '
    printf '%q ' "$@"
    printf '\n\n'
    "$@"
  } >"$out" 2>&1 || true
  /usr/bin/tail -n 80 "$out" >"$out.tail"
  show_file_dialog "$title" "$out.tail"
  rm -f "$out" "$out.tail"
}

pid_alive() {
  [[ -n "${1:-}" ]] && /bin/kill -0 "$1" 2>/dev/null
}

stop_pid_file() {
  local name="$1" pidfile="$2" pid=""
  if [[ -f "$pidfile" ]]; then
    pid="$(/bin/cat "$pidfile" | /usr/bin/tr -d '[:space:]')"
  fi
  if pid_alive "$pid"; then
    /bin/kill "$pid" 2>/dev/null || true
    for _ in 1 2 3 4 5 6 7 8 9 10; do
      pid_alive "$pid" || break
      /bin/sleep 0.3
    done
    pid_alive "$pid" && /bin/kill -KILL "$pid" 2>/dev/null || true
  fi
  rm -f "$pidfile"
  printf '%s stopped old PID %s\n' "$name" "${pid:-none}"
}

restart_read_api_only() {
  mkdir -p "$PID_DIR" "$LOG_DIR"
  stop_pid_file "read-api" "$PID_DIR/read-api.pid"
  : > "$LOG_DIR/read-api.log"
  /usr/bin/nohup "$PYTHON" "$READ_API" --host "$HOST" --port "$API_PORT" >>"$LOG_DIR/read-api.log" 2>&1 &
  local pid="$!"
  printf '%s\n' "$pid" > "$PID_DIR/read-api.pid"
  for _ in $(/usr/bin/seq 1 80); do
    if /usr/bin/curl -fsS "http://$HOST:$API_PORT/api/health" >/dev/null 2>&1; then
      printf 'read-api restarted: PID %s on %s\n' "$pid" "http://$HOST:$API_PORT/api/health"
      return 0
    fi
    pid_alive "$pid" || {
      printf 'read-api died during restart. Log follows:\n'
      /usr/bin/tail -n 60 "$LOG_DIR/read-api.log" || true
      return 1
    }
    /bin/sleep 0.5
  done
  printf 'read-api did not become healthy within timeout. Log follows:\n'
  /usr/bin/tail -n 60 "$LOG_DIR/read-api.log" || true
  return 1
}

restart_palimpsest_ui_only() {
  mkdir -p "$PID_DIR" "$LOG_DIR"
  stop_pid_file "palimpsest-ui" "$PID_DIR/palimpsest-ui.pid"
  : > "$LOG_DIR/palimpsest-ui.log"
  /usr/bin/nohup "$PYTHON" "$UI_SERVER" --host "$HOST" --port "$UI_PORT" >>"$LOG_DIR/palimpsest-ui.log" 2>&1 &
  local pid="$!"
  printf '%s\n' "$pid" > "$PID_DIR/palimpsest-ui.pid"
  for _ in $(/usr/bin/seq 1 80); do
    if /usr/bin/curl -fsS "http://$HOST:$UI_PORT" >/dev/null 2>&1; then
      printf 'palimpsest-ui restarted: PID %s on %s\n' "$pid" "http://$HOST:$UI_PORT"
      return 0
    fi
    pid_alive "$pid" || {
      printf 'palimpsest-ui died during restart. Log follows:\n'
      /usr/bin/tail -n 60 "$LOG_DIR/palimpsest-ui.log" || true
      return 1
    }
    /bin/sleep 0.5
  done
  printf 'palimpsest-ui did not become healthy within timeout. Log follows:\n'
  /usr/bin/tail -n 60 "$LOG_DIR/palimpsest-ui.log" || true
  return 1
}

show_status_menu() {
  local status_file
  status_file="$(/usr/bin/mktemp /tmp/suite-status.XXXXXX)"
  ./start.sh status >"$status_file" 2>&1 || true
  /usr/bin/osascript <<OSA
set statusText to read POSIX file "$status_file"
set actionList to {"Refresh status", "Start all", "Stop all", "Restart all", "Restart read-api only", "Restart Palimpsest UI only", "Open Palimpsest UI", "Open API health", "Open Switchboard", "Open logs folder", "Show recent logs", "Quit"}
set picked to choose from list actionList with title "Suite Control" with prompt statusText default items {"Refresh status"} OK button name "Run" cancel button name "Quit"
if picked is false then
  return "Quit"
else
  return item 1 of picked
end if
OSA
  rm -f "$status_file"
}

while true; do
  action="$(show_status_menu || printf 'Quit')"
  case "$action" in
    "Refresh status")
      continue
      ;;
    "Start all")
      run_and_report "Suite start all" ./start.sh start
      ;;
    "Stop all")
      run_and_report "Suite stop all" ./start.sh stop
      ;;
    "Restart all")
      run_and_report "Suite restart all" ./start.sh reload
      ;;
    "Restart read-api only")
      run_and_report "Restart read-api only" restart_read_api_only
      ;;
    "Restart Palimpsest UI only")
      run_and_report "Restart Palimpsest UI only" restart_palimpsest_ui_only
      ;;
    "Open Palimpsest UI")
      /usr/bin/open "http://$HOST:$UI_PORT"
      ;;
    "Open API health")
      /usr/bin/open "http://$HOST:$API_PORT/api/health"
      ;;
    "Open Switchboard")
      /usr/bin/open "http://$HOST:$API_PORT/switchboard"
      ;;
    "Open logs folder")
      /usr/bin/open "$LOG_DIR"
      ;;
    "Show recent logs")
      log_file="$(/usr/bin/mktemp /tmp/suite-logs.XXXXXX)"
      {
        printf '== read-api ==\n'
        /usr/bin/tail -n 35 "$LOG_DIR/read-api.log" 2>/dev/null || true
        printf '\n== palimpsest-ui ==\n'
        /usr/bin/tail -n 35 "$LOG_DIR/palimpsest-ui.log" 2>/dev/null || true
        printf '\n== matrix-collector ==\n'
        /usr/bin/tail -n 35 "$LOG_DIR/matrix-collector.log" 2>/dev/null || true
        printf '\n== portchecker ==\n'
        /usr/bin/tail -n 35 "$LOG_DIR/portchecker.log" 2>/dev/null || true
      } >"$log_file"
      /usr/bin/open -a TextEdit "$log_file"
      ;;
    "Quit"|*)
      exit 0
      ;;
  esac
done
