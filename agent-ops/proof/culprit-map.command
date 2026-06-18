#!/usr/bin/env bash
set -euo pipefail

SUITE_ROOT="${1:-/Users/p/Desktop/suite}"
CLAUDE_PROJECT_ROOT="${2:-/Users/p/.claude/projects/-Users-p-Users-p}"

printf 'Culprit Map Run\n'
printf 'Time: %s\n' "$(date -Is)"
printf 'Suite root: %s\n' "$SUITE_ROOT"
printf 'Claude logs: %s\n\n' "$CLAUDE_PROJECT_ROOT"

printf '1) What code changed on data-layer startup path (latest commits)\n'
git -C "$SUITE_ROOT" log --oneline --date=iso --max-count 25 --no-patch -- \
  runtime/services/suite_read_api.py \
  runtime/services/suite_palimpsest_schema.py \
  start.sh suite-data-gate.json suite_bootstrap.py 2>/dev/null || true

echo
printf '2) Evidence: clauses that force DB rebuild/replace in suite_read_api.py\n'
if [[ -f "$SUITE_ROOT/runtime/services/suite_read_api.py" ]]; then
  rg -n "def ensure_database|_create_schema\(|reset_palimpsest|_clear_rows\(|_sync_child_tables_from_palimpsest|_drop_legacy_projection_tables" "$SUITE_ROOT/runtime/services/suite_read_api.py"
else
  printf 'suite_read_api.py missing at %s\n' "$SUITE_ROOT/runtime/services/suite_read_api.py"
fi

echo
printf '3) Claude chat sessions mentioning the v1.5 SQLite rebuild path\n'
PATTERN='runtime/suite-v1\\.5\\.sqlite3|suite 1\\.5|amended into|_create_schema|_clear_rows|_drop_legacy_projection_tables|rebuild and'
for session in "$CLAUDE_PROJECT_ROOT"/*.jsonl; do
  [[ -e "$session" ]] || continue
  if rg -q "$PATTERN" "$session"; then
    printf '%s\n' "--- $(basename "$session")"
    rg -n "$PATTERN" "$session" | sed -n '1,12p'
    echo
  fi
done

echo
printf '4) start.sh behavior check\n'
if [[ -f "$SUITE_ROOT/start.sh" ]]; then
  rg -n "^\s*(start_service|read-api|nohup.*suite_read_api\.py|nohup.*streamlit|nohup.*suite_palimpsest_fast_server\.py|cmd_start|cmd_reload)" "$SUITE_ROOT/start.sh"
else
  printf 'start.sh missing at %s\n' "$SUITE_ROOT/start.sh"
fi

echo
printf '5) Repo ownership / commit identity for last suite change\n'
git -C "$SUITE_ROOT" log --format='%%h %%an %%ae %%ad %%s' -n 1

printf '\nRun complete. Save this output as proof.\n'
