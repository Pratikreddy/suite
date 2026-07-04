#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="${PYTHON:-$ROOT/runtime/venv/bin/python}"
READ_API="$ROOT/backend/api/read_api.py"
UI_SERVER="$ROOT/backend/api/ui_server.py"
BOOTSTRAP="$ROOT/backend/api/bootstrap.py"
PORTCHECKER="$ROOT/backend/api/portchecker.py"
ACTION_CONSUMER="$ROOT/backend/sync/action_consumer.py"
PID_DIR="${SUITE_PID_DIR:-$ROOT/runtime/pids}"
LOG_DIR="${SUITE_LOG_DIR:-$ROOT/runtime/logs}"
# Switchboard is now served by the read-api at /switchboard (plain HTML, no Streamlit).
MATRIX_ENABLED="${SUITE_MATRIX_ENABLED:-1}"
MATRIX_WHIS_RAG_ENABLED="${SUITE_MATRIX_WHIS_RAG_ENABLED:-1}"
METABASE_ENABLED="${SUITE_METABASE_ENABLED:-0}"
ACTION_CONSUMER_ENABLED="${SUITE_ACTION_CONSUMER_ENABLED:-1}"
POSTGRES_MANAGED="${SUITE_POSTGRES_MANAGED:-1}"
MANAGED_SERVICES=(read-api palimpsest-ui portchecker)
STATUS_SERVICES=(read-api switchboard palimpsest-ui postgres redis redpanda portchecker)
if [[ "$ACTION_CONSUMER_ENABLED" == "1" ]]; then
  MANAGED_SERVICES+=(action-consumer)
  STATUS_SERVICES+=(action-consumer)
fi
if [[ "$MATRIX_ENABLED" == "1" ]]; then
  MANAGED_SERVICES+=(matrix-collector)
  STATUS_SERVICES+=(matrix-collector matrix-synapse)
  if [[ "$MATRIX_WHIS_RAG_ENABLED" == "1" ]]; then
    MANAGED_SERVICES+=(matrix-whis-rag)
    STATUS_SERVICES+=(matrix-whis-rag)
  fi
fi
if [[ "$METABASE_ENABLED" == "1" ]]; then
  MANAGED_SERVICES+=(metabase)
  STATUS_SERVICES+=(metabase)
fi
MATRIX_COLLECTOR="$ROOT/backend/children/communications/tools.py"
MATRIX_WHIS_RAG="$ROOT/backend/children/communications/matrix_rag_bot.py"
MATRIX_COMPOSE_DIR="$ROOT/data/children/communications/matrix"
MATRIX_COMPOSE="$MATRIX_COMPOSE_DIR/docker-compose.yml"
INFRA_COMPOSE="$ROOT/docker-compose.infra.yml"
METABASE_ROOT="$ROOT/runtime/metabase/metabase"
METABASE_JAR="$METABASE_ROOT/metabase.jar"
PORTCHECKER_OUTPUT="$ROOT/runtime/logs/portchecker.jsonl"
METABASE_PORT="${METABASE_PORT:-3030}"
POSTGRES_PORT="${SUITE_PG_PORT:-5433}"
MATRIX_PORT="${SUITE_MATRIX_PORT:-8008}"
REDIS_PORT="${SUITE_REDIS_PORT:-6379}"
REDPANDA_PORT="${SUITE_REDPANDA_PORT:-9092}"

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
MATRIX_HOST="${SUITE_MATRIX_HOST:-${TAILSCALE_HOST:-100.81.48.106}}"
JAVA_BIN="${JAVA:-/opt/homebrew/opt/openjdk/bin/java}"

require_runtimes() {
  if ! command -v "$PYTHON" >/dev/null 2>&1; then
    printf 'Missing Python runtime: %s\n' "$PYTHON" >&2
    exit 1
  fi
}

service_port() {
  case "$1" in
    read-api) printf '%s\n' "$API_PORT" ;;
    switchboard) printf '%s\n' "$API_PORT" ;;
    palimpsest-ui) printf '%s\n' "$PALIMPSEST_PORT" ;;
    matrix-collector) printf '%s\n' "-" ;;
    matrix-whis-rag) printf '%s\n' "-" ;;
    action-consumer) printf '%s\n' "-" ;;
    metabase) printf '%s\n' "$METABASE_PORT" ;;
    postgres) printf '%s\n' "$POSTGRES_PORT" ;;
    matrix-synapse) printf '%s\n' "$MATRIX_PORT" ;;
    redis) printf '%s\n' "$REDIS_PORT" ;;
    kafka|redpanda) printf '%s\n' "$REDPANDA_PORT" ;;
    portchecker) printf '%s\n' "-" ;;
    *) return 1 ;;
  esac
}

service_host() {
  case "$1" in
    matrix-synapse) printf '%s\n' "$MATRIX_HOST" ;;
    redis|kafka|redpanda) printf '127.0.0.1\n' ;;
    *) printf '%s\n' "$SERVICE_HOST" ;;
  esac
}

service_url() {
  case "$1" in
    read-api) printf 'http://%s:%s/api/health\n' "$SERVICE_HOST" "$API_PORT" ;;
    switchboard) printf 'http://%s:%s/switchboard\n' "$SERVICE_HOST" "$API_PORT" ;;
    palimpsest-ui) printf 'http://%s:%s\n' "$SERVICE_HOST" "$PALIMPSEST_PORT" ;;
    matrix-collector) printf '%s/runtime/logs/matrix-collector.log\n' "$ROOT" ;;
    matrix-whis-rag) printf '%s/runtime/logs/matrix-whis-rag.log\n' "$ROOT" ;;
    action-consumer) printf '%s/runtime/logs/action-consumer.log\n' "$ROOT" ;;
    metabase) printf 'http://%s:%s/api/health\n' "$SERVICE_HOST" "$METABASE_PORT" ;;
    postgres) printf 'postgresql://%s:%s/suite\n' "$SERVICE_HOST" "$POSTGRES_PORT" ;;
    matrix-synapse) printf 'http://%s:%s/health\n' "$MATRIX_HOST" "$MATRIX_PORT" ;;
    redis) printf 'redis://%s:%s\n' "127.0.0.1" "$REDIS_PORT" ;;
    kafka|redpanda) printf 'kafka://%s:%s\n' "127.0.0.1" "$REDPANDA_PORT" ;;
    portchecker) printf '%s\n' "$PORTCHECKER_OUTPUT" ;;
    *) return 1 ;;
  esac
}

pid_file() {
  if [[ "$1" == "switchboard" ]]; then
    printf '%s/read-api.pid\n' "$PID_DIR"
    return
  fi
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
  if [[ "$service" == "switchboard" ]]; then
    service="read-api"
  fi
  cmd="$(ps -p "$pid" -o command= 2>/dev/null || true)"
  case "$service" in
    read-api)
      [[ "$cmd" == *"$READ_API"* && "$cmd" == *"--port $API_PORT"* ]]
      ;;
    palimpsest-ui)
      [[ "$cmd" == *"$UI_SERVER"* && "$cmd" == *"--port $PALIMPSEST_PORT"* ]]
      ;;
    matrix-collector)
      [[ "$cmd" == *"$MATRIX_COLLECTOR"* && "$cmd" == *" watch "* ]]
      ;;
    matrix-whis-rag)
      [[ "$cmd" == *"$MATRIX_WHIS_RAG"* && "$cmd" == *" watch "* && "$cmd" == *"--send"* ]]
      ;;
    action-consumer)
      [[ "$cmd" == *"$ACTION_CONSUMER"* || "$cmd" == *"backend/sync/action_consumer.py"* ]]
      ;;
    metabase)
      [[ "$cmd" == *"metabase.jar"* ]]
      ;;
    portchecker)
      [[ "$cmd" == *"$PORTCHECKER"* ]]
      ;;
    *)
      return 1
      ;;
  esac
}

stop_orphan_matrix_collectors() {
  local keep="${1:-}" pid
  for pid in $(pgrep -f "$MATRIX_COLLECTOR watch --materialize --transcribe" 2>/dev/null || true); do
    [[ -z "$pid" || "$pid" == "$$" || "$pid" == "$keep" ]] && continue
    if pid_matches_service matrix-collector "$pid"; then
      kill "$pid" 2>/dev/null || true
      sleep 0.2
      if pid_alive "$pid"; then
        kill -KILL "$pid" 2>/dev/null || true
      fi
      printf 'matrix-collector: stopped orphan PID %s\n' "$pid"
    fi
  done
}

tracked_pid() {
  local service="$1" file pid listener
  file="$(pid_file "$service")"
  if [[ -f "$file" ]]; then
    pid="$(tr -d '[:space:]' < "$file")"
    if pid_alive "$pid" && pid_matches_service "$service" "$pid"; then
      printf '%s\n' "$pid"
      return 0
    fi
    rm -f "$file"
  fi
  case "$service" in
    read-api|switchboard|palimpsest-ui|metabase)
      for listener in $(listening_pids "$(service_port "$service")"); do
        if pid_alive "$listener" && pid_matches_service "$service" "$listener"; then
          printf '%s\n' "$listener" > "$file"
          printf '%s\n' "$listener"
          return 0
        fi
      done
      ;;
    action-consumer)
      for listener in $(pgrep -f "$ACTION_CONSUMER" 2>/dev/null || true); do
        if [[ -n "$listener" && "$listener" != "$$" ]] && pid_alive "$listener" && pid_matches_service "$service" "$listener"; then
          printf '%s\n' "$listener" > "$file"
          printf '%s\n' "$listener"
          return 0
        fi
      done
      ;;
    matrix-whis-rag)
      for listener in $(pgrep -f "$MATRIX_WHIS_RAG watch" 2>/dev/null || true); do
        if [[ -n "$listener" && "$listener" != "$$" ]] && pid_alive "$listener" && pid_matches_service "$service" "$listener"; then
          printf '%s\n' "$listener" > "$file"
          printf '%s\n' "$listener"
          return 0
        fi
      done
      ;;
    *)
      ;;
  esac
  if [[ "$service" == "metabase" ]]; then
    for listener in $(listening_pids "$METABASE_PORT"); do
      if pid_alive "$listener" && pid_matches_service "$service" "$listener"; then
        printf '%s\n' "$listener" > "$file"
        printf '%s\n' "$listener"
        return 0
      fi
    done
  fi
  return 1
}

listening_pids() {
  local port="$1"
  lsof -nP -tiTCP:"$port" -sTCP:LISTEN 2>/dev/null || true
}

is_port_listening() {
  [[ -n "$(listening_pids "$1")" ]]
}

tcp_listening() {
  local host="$1" port="$2"
  "$PYTHON" - "$host" "$port" <<'PY'
import socket
import sys

host = sys.argv[1]
port = int(sys.argv[2])
try:
    with socket.create_connection((host, port), timeout=1.0):
        pass
except OSError:
    raise SystemExit(1)
PY
}

preflight_start() {
  local service port pid listeners listener tracked
  require_runtimes
  mkdir -p "$PID_DIR" "$LOG_DIR"
  "$PYTHON" "$BOOTSTRAP" ensure >/dev/null
  for service in "${MANAGED_SERVICES[@]}"; do
    port="$(service_port "$service")"
    if pid="$(tracked_pid "$service")"; then
      printf '%s already tracked and alive: PID %s on port %s. Use ./start.sh reload.\n' "$service" "$pid" "$port" >&2
      exit 1
    fi
  done
  for service in read-api palimpsest-ui metabase; do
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
      nohup "$PYTHON" "$READ_API" --host "$SERVICE_HOST" --port "$API_PORT" >>"$log" 2>&1 &
      ;;
    palimpsest-ui)
      nohup "$PYTHON" "$UI_SERVER" --host "$SERVICE_HOST" --port "$PALIMPSEST_PORT" >>"$log" 2>&1 &
      ;;
    matrix-collector)
      stop_orphan_matrix_collectors
      nohup "$PYTHON" "$MATRIX_COLLECTOR" watch --materialize --transcribe --interval "${MATRIX_COLLECT_INTERVAL:-10}" >>"$log" 2>&1 &
      ;;
    matrix-whis-rag)
      local whis_args=(
        "$MATRIX_WHIS_RAG"
        watch
        --kind "${MATRIX_WHIS_RAG_KIND:-tweet}"
        --reply-mode "${MATRIX_WHIS_RAG_REPLY_MODE:-plain}"
        --send
        --start-from-now
        --interval "${MATRIX_WHIS_RAG_INTERVAL:-8}"
        --limit "${MATRIX_WHIS_RAG_LIMIT:-20}"
      )
      if [[ -n "${MATRIX_WHIS_RAG_ROOM_IDS:-}" ]]; then
        whis_args+=(--room-id "$MATRIX_WHIS_RAG_ROOM_IDS")
      fi
      nohup "$PYTHON" "${whis_args[@]}" >>"$log" 2>&1 &
      ;;
    action-consumer)
      if ! tcp_listening "127.0.0.1" "$REDPANDA_PORT"; then
        printf 'action-consumer skipped; Redpanda is not listening on 127.0.0.1:%s\n' "$REDPANDA_PORT" >&2
        rm -f "$pidfile"
        return 0
      fi
      nohup "$PYTHON" "$ACTION_CONSUMER" --group "${SUITE_ACTION_CONSUMER_GROUP:-suite-action-consumer}" >>"$log" 2>&1 &
      ;;
    metabase)
      if [[ ! -f "$METABASE_JAR" ]]; then
        printf 'Metabase optional service skipped; missing jar: %s\n' "$METABASE_JAR" >&2
        rm -f "$pidfile"
        return 0
      fi
      if [[ ! -x "$JAVA_BIN" ]] && ! command -v "$JAVA_BIN" >/dev/null 2>&1; then
        printf 'Metabase optional service skipped; missing Java runtime: %s\n' "$JAVA_BIN" >&2
        rm -f "$pidfile"
        return 0
      fi
      (cd "$METABASE_ROOT" && MB_JETTY_PORT="$METABASE_PORT" exec "$JAVA_BIN" --add-modules jdk.zipfs -jar "$METABASE_JAR") >>"$log" 2>&1 &
      ;;
    portchecker)
      local portchecker_args=("$PORTCHECKER" --host "$SERVICE_HOST" --interval 15 --timeout 30 --output "$PORTCHECKER_OUTPUT")
      if [[ "$MATRIX_ENABLED" == "1" ]]; then
        portchecker_args+=(--matrix-host "$MATRIX_HOST")
      fi
      nohup "$PYTHON" "${portchecker_args[@]}" >>"$log" 2>&1 &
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
    if [[ "$service" == "action-consumer" && -n "$pid" ]]; then
      return 0
    fi
    if [[ "$service" == "matrix-collector" && -n "$pid" ]]; then
      return 0
    fi
    if [[ "$service" == "matrix-whis-rag" && -n "$pid" ]]; then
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
  wait_for_service palimpsest-ui
  if [[ "$MATRIX_ENABLED" == "1" ]]; then
    wait_for_service matrix-collector
    if [[ "$MATRIX_WHIS_RAG_ENABLED" == "1" ]]; then
      wait_for_service matrix-whis-rag
    fi
  fi
  if [[ "$METABASE_ENABLED" == "1" && -f "$METABASE_JAR" ]]; then
    wait_for_service metabase
  elif [[ "$METABASE_ENABLED" == "1" ]]; then
    printf 'metabase skipped: missing %s\n' "$METABASE_JAR" >&2
  fi
  wait_for_service portchecker
}

start_tailscale_serve() {
  [[ "${SUITE_TAILSCALE_SERVE:-1}" == "1" ]] || return 0
  [[ -n "$TAILSCALE_HOST" ]] || return 0
  command -v tailscale >/dev/null 2>&1 || return 0
  tailscale serve --bg --tcp="$API_PORT" "127.0.0.1:$API_PORT" >/dev/null 2>&1 || {
    printf 'tailscale serve skipped: Tailscale is unavailable or stopped.\n' >&2
    return 0
  }
  tailscale serve --bg --tcp="$PALIMPSEST_PORT" "127.0.0.1:$PALIMPSEST_PORT" >/dev/null 2>&1 || {
    printf 'tailscale serve skipped for palimpsest UI: Tailscale is unavailable or stopped.\n' >&2
    return 0
  }
}

start_matrix_stack() {
  [[ -f "$MATRIX_COMPOSE" ]] || return 0
  command -v docker >/dev/null 2>&1 || {
    printf 'Docker not found; Matrix/Synapse stack not started.\n' >&2
    return 0
  }
  (cd "$MATRIX_COMPOSE_DIR" && docker compose up -d)
}

stop_matrix_stack() {
  [[ -f "$MATRIX_COMPOSE" ]] || return 0
  command -v docker >/dev/null 2>&1 || return 0
  (cd "$MATRIX_COMPOSE_DIR" && docker compose down)
}

require_docker_for_infra() {
  if [[ ! -f "$INFRA_COMPOSE" ]]; then
    printf 'Missing Suite infra compose file: %s\n' "$INFRA_COMPOSE" >&2
    exit 1
  fi
  if ! command -v docker >/dev/null 2>&1; then
    printf 'Docker not found; cannot manage Redis/Redpanda infra.\n' >&2
    exit 1
  fi
}

wait_for_infra_service() {
  local service="$1" port i
  port="$(service_port "$service")"
  for i in {1..120}; do
    if is_port_listening "$port"; then
      return 0
    fi
    sleep 0.5
  done
  printf '%s did not listen on port %s within 60s.\n' "$service" "$port" >&2
  docker compose -p suite-infra -f "$INFRA_COMPOSE" logs --tail 40 "$service" >&2 || true
  return 1
}

wait_for_infra_all() {
  wait_for_infra_service redis
  wait_for_infra_service redpanda
}

wait_for_postgres() {
  local i
  for i in {1..120}; do
    if is_port_listening "$POSTGRES_PORT"; then
      return 0
    fi
    sleep 0.5
  done
  printf 'postgres did not listen on port %s within 60s.\n' "$POSTGRES_PORT" >&2
  return 1
}

start_postgres_stack() {
  if is_port_listening "$POSTGRES_PORT"; then
    return 0
  fi
  if [[ "$POSTGRES_MANAGED" != "1" ]]; then
    printf 'postgres is not listening on %s and SUITE_POSTGRES_MANAGED=0.\n' "$POSTGRES_PORT" >&2
    return 1
  fi
  if ! command -v brew >/dev/null 2>&1; then
    printf 'postgres is not listening on %s and Homebrew is unavailable.\n' "$POSTGRES_PORT" >&2
    return 1
  fi
  brew services start postgresql@16 >/dev/null
  wait_for_postgres
}

start_docker_infra() {
  require_docker_for_infra
  docker compose -p suite-infra -f "$INFRA_COMPOSE" up -d redis redpanda
  wait_for_infra_all
}

start_suite_infra() {
  start_postgres_stack
  start_docker_infra
}

cmd_infra_start() {
  start_suite_infra
  cmd_infra_status
}

cmd_infra_stop() {
  require_docker_for_infra
  docker compose -p suite-infra -f "$INFRA_COMPOSE" down
}

cmd_infra_reload() {
  require_docker_for_infra
  docker compose -p suite-infra -f "$INFRA_COMPOSE" down
  docker compose -p suite-infra -f "$INFRA_COMPOSE" up -d redis redpanda
  wait_for_infra_all
  cmd_infra_status
}

cmd_infra_status() {
  if [[ -f "$INFRA_COMPOSE" ]] && command -v docker >/dev/null 2>&1; then
    docker compose -p suite-infra -f "$INFRA_COMPOSE" ps
  else
    printf 'Suite infra compose unavailable or Docker missing.\n'
  fi
  printf '\nSuite listener status:\n'
  printf '%-17s %-15s %-6s %-8s %-7s %-10s %s\n' service host port pid alive listening url
  status_row postgres
  status_row redis
  status_row redpanda
}

cmd_infra_logs() {
  require_docker_for_infra
  docker compose -p suite-infra -f "$INFRA_COMPOSE" logs --tail 120 "$@"
}

cmd_start() {
  start_suite_infra
  preflight_start
  if [[ "$MATRIX_ENABLED" == "1" ]]; then
    start_matrix_stack
  fi
  start_service read-api
  start_service palimpsest-ui
  if [[ "$MATRIX_ENABLED" == "1" ]]; then
    start_service matrix-collector
    if [[ "$MATRIX_WHIS_RAG_ENABLED" == "1" ]]; then
      start_service matrix-whis-rag
    fi
  fi
  if [[ "$METABASE_ENABLED" == "1" ]]; then
    start_service metabase
  fi
  if [[ "$ACTION_CONSUMER_ENABLED" == "1" ]]; then
    # was missing: stop/reload killed the consumer and start never revived it,
    # leaving the Kafka group empty until someone noticed the gate flip DENIED
    start_service action-consumer
  fi
  start_service portchecker
  wait_for_all
  start_tailscale_serve
  printf 'Suite v%s started under nohup/background.\n' "$SUITE_VERSION"
  cmd_status
  printf '  switchboard:    http://%s:%s/switchboard\n' "$SERVICE_HOST" "$API_PORT"
  if [[ -n "$TAILSCALE_HOST" ]]; then
    printf '\nTailnet URLs:\n'
    printf '  read-api:       http://%s:%s/api/health\n' "$TAILSCALE_HOST" "$API_PORT"
    printf '  switchboard:    http://%s:%s/switchboard\n' "$TAILSCALE_HOST" "$API_PORT"
    printf '  palimpsest-ui:  http://%s:%s\n' "$TAILSCALE_HOST" "$PALIMPSEST_PORT"
  fi
}

stop_service() {
  local service="$1" file pid i
  file="$(pid_file "$service")"
  if [[ ! -f "$file" ]]; then
    if ! pid="$(tracked_pid "$service" || true)"; then
      printf '%s: no PID file\n' "$service"
      return 0
    fi
  else
    pid="$(tr -d '[:space:]' < "$file")"
  fi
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
  stop_service palimpsest-ui
  stop_service action-consumer
  stop_service matrix-whis-rag
  stop_service matrix-collector
  stop_service metabase
  stop_service portchecker
  stop_matrix_stack
}

cmd_reload() {
  cmd_stop
  cmd_start
}

cmd_restart_service() {
  local service="${1:-}"
  case "$service" in
    matrix-collector|matrix-whis-rag)
      if [[ "$MATRIX_ENABLED" != "1" ]]; then
        printf '%s is optional and disabled. Set SUITE_MATRIX_ENABLED=1 to restart it.\n' "$service" >&2
        return 2
      fi
      if [[ "$service" == "matrix-whis-rag" && "$MATRIX_WHIS_RAG_ENABLED" != "1" ]]; then
        printf 'matrix-whis-rag is optional and disabled. Set SUITE_MATRIX_WHIS_RAG_ENABLED=1 to restart it.\n' >&2
        return 2
      fi
      stop_service "$service"
      start_service "$service"
      wait_for_service "$service"
      printf '%-17s %-15s %-6s %-8s %-7s %-10s %s\n' service host port pid alive listening url
      status_row "$service"
      ;;
    metabase)
      if [[ "$METABASE_ENABLED" != "1" ]]; then
        printf 'metabase is optional and disabled. Set SUITE_METABASE_ENABLED=1 to restart it.\n' >&2
        return 2
      fi
      stop_service "$service"
      start_service "$service"
      wait_for_service "$service"
      printf '%-17s %-15s %-6s %-8s %-7s %-10s %s\n' service host port pid alive listening url
      status_row "$service"
      ;;
    read-api|palimpsest-ui|portchecker|action-consumer)
      stop_service "$service"
      start_service "$service"
      wait_for_service "$service"
      printf '%-17s %-15s %-6s %-8s %-7s %-10s %s\n' service host port pid alive listening url
      status_row "$service"
      ;;
    "")
      cmd_reload
      ;;
    *)
      printf 'Unknown managed service for restart: %s\n' "$service" >&2
      return 2
      ;;
  esac
}

status_row() {
  local service="$1" host port pid alive listening url
  port="$(service_port "$service")"
  host="$(service_host "$service")"
  url="$(service_url "$service")"
  pid="$(tracked_pid "$service" || true)"
  if [[ -n "$pid" ]]; then
    alive="yes"
  else
    pid="-"
    alive="no"
  fi
  if [[ "$service" == "portchecker" || "$service" == "matrix-collector" || "$service" == "matrix-whis-rag" || "$service" == "action-consumer" ]]; then
    listening="n/a"
  elif [[ "$service" == "matrix-synapse" ]] && tcp_listening "$host" "$port"; then
    listening="yes"
  elif [[ "$service" == "redis" || "$service" == "kafka" || "$service" == "redpanda" ]] && tcp_listening "$host" "$port"; then
    listening="yes"
  elif is_port_listening "$port"; then
    listening="yes"
  else
    listening="no"
  fi
  if [[ "$service" == "postgres" || "$service" == "matrix-synapse" || "$service" == "redis" || "$service" == "kafka" || "$service" == "redpanda" ]]; then
    if [[ "$listening" == "yes" ]]; then alive="yes"; else alive="no"; fi
  fi
  printf '%-17s %-15s %-6s %-8s %-7s %-10s %s\n' "$service" "$host" "$port" "$pid" "$alive" "$listening" "$url"
}

cmd_status() {
  printf '%-17s %-15s %-6s %-8s %-7s %-10s %s\n' service host port pid alive listening url
  for service in "${STATUS_SERVICES[@]}"; do
    status_row "$service"
  done
}

cmd_logs() {
  local service log
  mkdir -p "$LOG_DIR"
  for service in "${MANAGED_SERVICES[@]}"; do
    log="$(log_file "$service")"
    touch "$log"
    printf '\n== %s ==\n%s\n' "$service" "$log"
    tail -n 40 "$log" || true
  done
}

cmd_tail() {
  local log_files=()
  mkdir -p "$LOG_DIR"
  for service in "${MANAGED_SERVICES[@]}"; do
    touch "$(log_file "$service")"
    log_files+=("$(log_file "$service")")
  done
  tail -F "${log_files[@]}"
}

foreground() {
  require_runtimes
  start_suite_infra
  printf 'No command supplied. Starting Suite v%s in foreground; Ctrl-C stops managed app services.\n' "$SUITE_VERSION"
  printf 'For nohup/background control use: ./start.sh start|stop|reload|restart|status|logs|tail|infra-start|infra-stop|infra-reload|infra-status|infra-logs\n'
  pids=()
  cleanup() {
    for pid in "${pids[@]:-}"; do
      kill "$pid" 2>/dev/null || true
    done
  }
  trap cleanup EXIT INT TERM
  if [[ "$MATRIX_ENABLED" == "1" ]]; then
    start_matrix_stack
    stop_orphan_matrix_collectors
  fi
  "$PYTHON" "$READ_API" --host "$SERVICE_HOST" --port "$API_PORT" &
  pids+=("$!")
  "$PYTHON" "$UI_SERVER" --host "$SERVICE_HOST" --port "$PALIMPSEST_PORT" &
  pids+=("$!")
  if [[ "$MATRIX_ENABLED" == "1" ]]; then
    "$PYTHON" "$MATRIX_COLLECTOR" watch --materialize --transcribe --interval "${MATRIX_COLLECT_INTERVAL:-10}" &
    pids+=("$!")
  fi
  if [[ "$ACTION_CONSUMER_ENABLED" == "1" ]] && tcp_listening "127.0.0.1" "$REDPANDA_PORT"; then
    "$PYTHON" "$ACTION_CONSUMER" --group "${SUITE_ACTION_CONSUMER_GROUP:-suite-action-consumer}" &
    pids+=("$!")
  fi
  portchecker_args=("$PORTCHECKER" --host "$SERVICE_HOST" --interval 15 --timeout 30 --output "$PORTCHECKER_OUTPUT")
  if [[ "$MATRIX_ENABLED" == "1" ]]; then
    portchecker_args+=(--matrix-host "$MATRIX_HOST")
  fi
  "$PYTHON" "${portchecker_args[@]}" &
  pids+=("$!")
  printf 'Suite v%s foreground services requested:\n' "$SUITE_VERSION"
  printf '  read-api:       %s\n' "$(service_url read-api)"
  printf '  switchboard:    http://%s:%s/switchboard\n' "$SERVICE_HOST" "$API_PORT"
  printf '  palimpsest-ui:  %s\n' "$(service_url palimpsest-ui)"
  if [[ "$MATRIX_ENABLED" == "1" ]]; then
    printf '  matrix-collector: %s\n' "$(service_url matrix-collector)"
  fi
  if [[ "$ACTION_CONSUMER_ENABLED" == "1" ]]; then
    printf '  action-consumer: %s\n' "$(service_url action-consumer)"
  fi
  printf '  portchecker:    %s\n' "$(service_url portchecker)"
  wait
}

usage() {
  printf 'Usage: ./start.sh {start|stop|reload|restart|status|logs|tail|infra-start|infra-stop|infra-reload|infra-status|infra-logs}\n'
  printf 'No argument starts all services in foreground for backward compatibility.\n'
}

case "${1:-}" in
  start) cmd_start ;;
  stop) cmd_stop ;;
  reload) cmd_reload ;;
  restart) cmd_restart_service "${2:-}" ;;
  status) cmd_status ;;
  logs) cmd_logs ;;
  tail) cmd_tail ;;
  infra-start) cmd_infra_start ;;
  infra-stop) cmd_infra_stop ;;
  infra-reload) cmd_infra_reload ;;
  infra-status) cmd_infra_status ;;
  infra-logs) shift; cmd_infra_logs "$@" ;;
  "") foreground ;;
  -h|--help|help) usage ;;
  *)
    usage >&2
    exit 2
    ;;
esac
