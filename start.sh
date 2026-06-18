#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="${PYTHON:-$ROOT/runtime/venv/bin/python}"
SWITCHBOARD_PY="${SWITCHBOARD_PY:-$ROOT/runtime/venv/bin/python}"
SERVICE_DIR="$ROOT/runtime/services"
PID_DIR="${SUITE_PID_DIR:-$ROOT/runtime/pids}"
LOG_DIR="${SUITE_LOG_DIR:-$ROOT/runtime/logs}"
SERVICES=(read-api switchboard-ui palimpsest-ui portchecker)

cd "$ROOT"

read_gate_value() {
  "$PYTHON" - "$ROOT/suite-data-gate.json" "$1" <<'PY'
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

API_PORT="$(read_gate_value ports.read_api)"
SWITCHBOARD_PORT="$(read_gate_value ports.switchboard_ui)"
PALIMPSEST_PORT="$(read_gate_value ports.palimpsest_ui)"
SUITE_VERSION="$(read_gate_value suite_version)"

resolve_host() {
  if [[ -n "${SUITE_HOST:-}" ]]; then
    printf '%s\n' "$SUITE_HOST"
    return
  fi
  printf '127.0.0.1\n'
}

SERVICE_HOST="$(resolve_host)"
TAILSCALE_HOST="$(tailscale ip -4 2>/dev/null | head -n 1 || true)"

require_runtimes() {
  if ! command -v "$PYTHON" >/dev/null 2>&1; then
    printf 'Missing Python runtime: %s\n' "$PYTHON" >&2
    exit 1
  fi
  for runtime in "$SWITCHBOARD_PY"; do
    if [[ ! -x "$runtime" ]]; then
      printf 'Missing executable runtime: %s\n' "$runtime" >&2
      exit 1
    fi
  done
}

service_port() {
  case "$1" in
    read-api) printf '%s\n' "$API_PORT" ;;
    switchboard-ui) printf '%s\n' "$SWITCHBOARD_PORT" ;;
    palimpsest-ui) printf '%s\n' "$PALIMPSEST_PORT" ;;
    portchecker) printf '%s\n' "-" ;;
    *) return 1 ;;
  esac
}

service_url() {
  case "$1" in
    read-api) printf 'http://%s:%s/api/health\n' "$SERVICE_HOST" "$API_PORT" ;;
    switchboard-ui) printf 'http://%s:%s\n' "$SERVICE_HOST" "$SWITCHBOARD_PORT" ;;
    palimpsest-ui) printf 'http://%s:%s\n' "$SERVICE_HOST" "$PALIMPSEST_PORT" ;;
    portchecker) printf '%s/runtime/portchecker.jsonl\n' "$ROOT" ;;
    *) return 1 ;;
  esac
}

pid_file() {
  printf '%s/%s.pid\n' "$PID_DIR" "$1"
}

log_file() {
  printf '%s/%s.log\n' "$LOG_DIR" "$1"
}

pid_alive() {
  [[ -n "${1:-}" ]] && kill -0 "$1" 2>/dev/null
}

pid_matches_service() {
  local service="$1" pid="$2" cmd
  cmd="$(ps -p "$pid" -o command= 2>/dev/null || true)"
  case "$service" in
    read-api)
      [[ "$cmd" == *"$SERVICE_DIR/suite_read_api.py"* && "$cmd" == *"--port $API_PORT"* ]]
      ;;
    switchboard-ui)
      [[ "$cmd" == *"streamlit run $ROOT/switchboard/ui/app.py"* && "$cmd" == *"--server.port $SWITCHBOARD_PORT"* ]]
      ;;
    palimpsest-ui)
      [[ "$cmd" == *"$SERVICE_DIR/suite_palimpsest_fast_server.py"* && "$cmd" == *"--port $PALIMPSEST_PORT"* ]]
      ;;
    portchecker)
      [[ "$cmd" == *"$SERVICE_DIR/suite_portchecker.py"* ]]
      ;;
    *)
      return 1
      ;;
  esac
}

tracked_pid() {
  local service="$1" file pid
  file="$(pid_file "$service")"
  [[ -f "$file" ]] || return 1
  pid="$(tr -d '[:space:]' < "$file")"
  if pid_alive "$pid" && pid_matches_service "$service" "$pid"; then
    printf '%s\n' "$pid"
    return 0
  fi
  rm -f "$file"
  return 1
}

listening_pids() {
  local port="$1"
  lsof -nP -tiTCP:"$port" -sTCP:LISTEN 2>/dev/null || true
}

is_port_listening() {
  [[ -n "$(listening_pids "$1")" ]]
}

preflight_start() {
  local service port pid listeners listener tracked
  require_runtimes
  mkdir -p "$PID_DIR" "$LOG_DIR"
  "$PYTHON" "$SERVICE_DIR/suite_bootstrap.py" ensure >/dev/null
  for service in "${SERVICES[@]}"; do
    port="$(service_port "$service")"
    if pid="$(tracked_pid "$service")"; then
      printf '%s already tracked and alive: PID %s on port %s. Use ./start.sh reload.\n' "$service" "$pid" "$port" >&2
      exit 1
    fi
  done
  for service in read-api switchboard-ui palimpsest-ui; do
    port="$(service_port "$service")"
    listeners="$(listening_pids "$port")"
    [[ -n "$listeners" ]] || continue
    tracked="$(tracked_pid "$service" || true)"
    for listener in $listeners; do
      if [[ -z "$tracked" || "$listener" != "$tracked" ]]; then
        printf 'Port %s for %s is already taken by untracked PID %s.\n' "$port" "$service" "$listener" >&2
        exit 1
      fi
    done
  done
}

start_service() {
  local service="$1" log pidfile
  log="$(log_file "$service")"
  pidfile="$(pid_file "$service")"
  : > "$log"
  case "$service" in
    read-api)
      nohup "$PYTHON" "$SERVICE_DIR/suite_read_api.py" --host "$SERVICE_HOST" --port "$API_PORT" >>"$log" 2>&1 &
      ;;
    switchboard-ui)
      nohup "$SWITCHBOARD_PY" -m streamlit run "$ROOT/switchboard/ui/app.py" --server.address "$SERVICE_HOST" --server.port "$SWITCHBOARD_PORT" --server.headless true >>"$log" 2>&1 &
      ;;
    palimpsest-ui)
      nohup "$PYTHON" "$SERVICE_DIR/suite_palimpsest_fast_server.py" --host "$SERVICE_HOST" --port "$PALIMPSEST_PORT" >>"$log" 2>&1 &
      ;;
    portchecker)
      nohup "$PYTHON" "$SERVICE_DIR/suite_portchecker.py" --host "$SERVICE_HOST" --interval 15 --timeout 30 --output "$ROOT/runtime/portchecker.jsonl" >>"$log" 2>&1 &
      ;;
    *)
      return 1
      ;;
  esac
  printf '%s\n' "$!" > "$pidfile"
}

wait_for_service() {
  local service="$1" port pid i
  port="$(service_port "$service")"
  # read-api can need a cold rebuild on first boot; wait up to 120s before failing.
  for i in {1..240}; do
    pid="$(tracked_pid "$service" || true)"
    if [[ "$service" == "portchecker" && -n "$pid" ]]; then
      return 0
    fi
    if [[ -n "$pid" ]] && is_port_listening "$port"; then
      return 0
    fi
    if [[ -z "$pid" ]]; then
      printf '%s failed before listening. Log: %s\n' "$service" "$(log_file "$service")" >&2
      tail -n 40 "$(log_file "$service")" >&2 || true
      return 1
    fi
    sleep 0.5
  done
  printf '%s did not listen on port %s within 120s. Log: %s\n' "$service" "$port" "$(log_file "$service")" >&2
  tail -n 40 "$(log_file "$service")" >&2 || true
  return 1
}

wait_for_all() {
  wait_for_service read-api
  wait_for_service switchboard-ui
  wait_for_service palimpsest-ui
  wait_for_service portchecker
}

start_tailscale_serve() {
  [[ "${SUITE_TAILSCALE_SERVE:-1}" == "1" ]] || return 0
  [[ -n "$TAILSCALE_HOST" ]] || return 0
  command -v tailscale >/dev/null 2>&1 || return 0
  tailscale serve --bg --tcp="$API_PORT" "127.0.0.1:$API_PORT" >/dev/null
  tailscale serve --bg --tcp="$SWITCHBOARD_PORT" "127.0.0.1:$SWITCHBOARD_PORT" >/dev/null
  tailscale serve --bg --tcp="$PALIMPSEST_PORT" "127.0.0.1:$PALIMPSEST_PORT" >/dev/null
}

cmd_start() {
  preflight_start
  start_service read-api
  start_service switchboard-ui
  start_service palimpsest-ui
  start_service portchecker
  wait_for_all
  start_tailscale_serve
  printf 'Suite v%s started under nohup/background.\n' "$SUITE_VERSION"
  cmd_status
  if [[ -n "$TAILSCALE_HOST" ]]; then
    printf '\nTailnet URLs:\n'
    printf '  read-api:       http://%s:%s/api/health\n' "$TAILSCALE_HOST" "$API_PORT"
    printf '  switchboard-ui: http://%s:%s\n' "$TAILSCALE_HOST" "$SWITCHBOARD_PORT"
    printf '  palimpsest-ui:  http://%s:%s\n' "$TAILSCALE_HOST" "$PALIMPSEST_PORT"
  fi
}

stop_service() {
  local service="$1" file pid i
  file="$(pid_file "$service")"
  if [[ ! -f "$file" ]]; then
    printf '%s: no PID file\n' "$service"
    return 0
  fi
  pid="$(tr -d '[:space:]' < "$file")"
  if ! pid_alive "$pid"; then
    rm -f "$file"
    printf '%s: stale PID file removed\n' "$service"
    return 0
  fi
  if ! pid_matches_service "$service" "$pid"; then
    rm -f "$file"
        printf '%s: PID %s no longer matches Suite v%s service; PID file removed without killing it\n' "$service" "$pid" "$SUITE_VERSION"
    return 0
  fi
  kill "$pid" 2>/dev/null || true
  for i in 1 2 3 4 5 6 7 8 9 10; do
    if ! pid_alive "$pid"; then
      rm -f "$file"
      printf '%s: stopped PID %s\n' "$service" "$pid"
      return 0
    fi
    sleep 0.5
  done
  kill -KILL "$pid" 2>/dev/null || true
  rm -f "$file"
  printf '%s: killed PID %s after timeout\n' "$service" "$pid"
}

cmd_stop() {
  mkdir -p "$PID_DIR"
  stop_service read-api
  stop_service switchboard-ui
  stop_service palimpsest-ui
  stop_service portchecker
}

cmd_reload() {
  cmd_stop
  cmd_start
}

status_row() {
  local service="$1" port pid alive listening url
  port="$(service_port "$service")"
  url="$(service_url "$service")"
  pid="$(tracked_pid "$service" || true)"
  if [[ -n "$pid" ]]; then
    alive="yes"
  else
    pid="-"
    alive="no"
  fi
  if [[ "$service" == "portchecker" ]]; then
    listening="n/a"
  elif is_port_listening "$port"; then
    listening="yes"
  else
    listening="no"
  fi
  printf '%-15s %-15s %-6s %-8s %-7s %-10s %s\n' "$service" "$SERVICE_HOST" "$port" "$pid" "$alive" "$listening" "$url"
}

cmd_status() {
  printf '%-15s %-15s %-6s %-8s %-7s %-10s %s\n' service host port pid alive listening url
  status_row read-api
  status_row switchboard-ui
  status_row palimpsest-ui
  status_row portchecker
}

cmd_logs() {
  local service log
  mkdir -p "$LOG_DIR"
  for service in "${SERVICES[@]}"; do
    log="$(log_file "$service")"
    touch "$log"
    printf '\n== %s ==\n%s\n' "$service" "$log"
    tail -n 40 "$log" || true
  done
}

cmd_tail() {
  mkdir -p "$LOG_DIR"
  touch "$(log_file read-api)" "$(log_file switchboard-ui)" "$(log_file palimpsest-ui)" "$(log_file portchecker)"
  tail -F "$(log_file read-api)" "$(log_file switchboard-ui)" "$(log_file palimpsest-ui)" "$(log_file portchecker)"
}

foreground() {
  require_runtimes
  printf 'No command supplied. Starting Suite v%s in foreground; Ctrl-C stops all three services.\n' "$SUITE_VERSION"
  printf 'For nohup/background control use: ./start.sh start|stop|reload|restart|status|logs|tail\n'
  pids=()
  cleanup() {
    for pid in "${pids[@]:-}"; do
      kill "$pid" 2>/dev/null || true
    done
  }
  trap cleanup EXIT INT TERM
  "$PYTHON" "$SERVICE_DIR/suite_read_api.py" --host "$SERVICE_HOST" --port "$API_PORT" &
  pids+=("$!")
  "$SWITCHBOARD_PY" -m streamlit run "$ROOT/switchboard/ui/app.py" --server.address "$SERVICE_HOST" --server.port "$SWITCHBOARD_PORT" --server.headless true &
  pids+=("$!")
  "$PYTHON" "$SERVICE_DIR/suite_palimpsest_fast_server.py" --host "$SERVICE_HOST" --port "$PALIMPSEST_PORT" &
  pids+=("$!")
  "$PYTHON" "$SERVICE_DIR/suite_portchecker.py" --host "$SERVICE_HOST" --interval 15 --timeout 30 --output "$ROOT/runtime/portchecker.jsonl" &
  pids+=("$!")
  printf 'Suite v%s foreground services requested:\n' "$SUITE_VERSION"
  printf '  read-api:       %s\n' "$(service_url read-api)"
  printf '  switchboard-ui: %s\n' "$(service_url switchboard-ui)"
  printf '  palimpsest-ui:  %s\n' "$(service_url palimpsest-ui)"
  printf '  portchecker:    %s\n' "$(service_url portchecker)"
  wait
}

usage() {
  printf 'Usage: ./start.sh {start|stop|reload|restart|status|logs|tail}\n'
  printf 'No argument starts all services in foreground for backward compatibility.\n'
}

case "${1:-}" in
  start) cmd_start ;;
  stop) cmd_stop ;;
  reload|restart) cmd_reload ;;
  status) cmd_status ;;
  logs) cmd_logs ;;
  tail) cmd_tail ;;
  "") foreground ;;
  -h|--help|help) usage ;;
  *)
    usage >&2
    exit 2
    ;;
esac
