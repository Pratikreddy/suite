#!/usr/bin/env python3
"""Finance child tools."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.children.shared import tool
from backend.path_policy import FINANCE_PROVIDER_ROOT

FINANCE_PROVIDER_DB = FINANCE_PROVIDER_ROOT / "data" / "app.db"
FINANCE_PROVIDER_PYTHON = FINANCE_PROVIDER_ROOT / ".venv311" / "bin" / "python"

TOOLS = [
    tool(
        "finance_sync",
        label="Finance sync",
        table="finances",
        mechanism="simple_adapter",
        status="active",
        action_path="/api/palimpsest/actions/finance/sync",
        entrypoint="backend/sync/manager.py sync --table finances",
        notes="Syncs stored LiteParse finance rows into Suite once the finances child table is inserted.",
    ),
    tool(
        "finance_liteparse_validate",
        label="LiteParse validation",
        table="finances",
        mechanism="full_tool",
        status="active",
        action_path="/api/palimpsest/actions/finance/validate-liteparse",
        entrypoint="backend/children/finances/tools.py validate-liteparse",
        notes="Runs local LiteParse validation and emits compact counts. Validation is a quality signal, not an import blocker.",
    ),
    tool(
        "finance_extract",
        label="Finance extractor",
        table="finances",
        mechanism="full_tool",
        status="active",
        action_path="/api/palimpsest/actions/finance/extract",
        entrypoint="backend/children/finances/tools.py extract",
        notes="Run-scoped LiteParse extraction. Passwords must never be stored in Suite rows or action logs.",
    ),
]


def status_payload() -> dict:
    return {
        "schema_version": "suite-finance-tool-status-v1",
        "provider_root": str(FINANCE_PROVIDER_ROOT),
        "provider_db": str(FINANCE_PROVIDER_DB),
        "provider_root_exists": FINANCE_PROVIDER_ROOT.exists(),
        "provider_db_exists": FINANCE_PROVIDER_DB.exists(),
        "active_extractor": "liteparse_v2",
        "openai_extraction_enabled": False,
        "tools": TOOLS,
    }


def _provider_python() -> str:
    return str(FINANCE_PROVIDER_PYTHON if FINANCE_PROVIDER_PYTHON.exists() else sys.executable)


def _run_provider(cmd: list[str], *, env: dict[str, str] | None = None, timeout: int | None = None) -> dict:
    if not FINANCE_PROVIDER_ROOT.exists():
        return {"status": "error", "error": "provider root missing", "provider_root": str(FINANCE_PROVIDER_ROOT)}
    proc = subprocess.run(
        cmd,
        cwd=str(FINANCE_PROVIDER_ROOT),
        env={**os.environ, **(env or {})},
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    parsed = None
    stdout = proc.stdout.strip()
    if stdout:
        json_start = min([idx for idx in (stdout.find("{"), stdout.find("[")) if idx >= 0], default=-1)
        try:
            parsed = json.loads(stdout[json_start:] if json_start >= 0 else stdout)
        except (json.JSONDecodeError, ValueError):
            parsed = None
    return {
        "status": "ok" if proc.returncode == 0 else "error",
        "returncode": proc.returncode,
        "stdout_tail": proc.stdout[-4000:],
        "stderr_tail": proc.stderr[-4000:],
        "json": parsed,
    }


def _password_candidates() -> list[dict[str, str]]:
    candidates: list[dict[str, str]] = []
    single = os.environ.get("FINANCE_PDF_PASSWORD", "")
    if single:
        candidates.append({"source": "typed", "password": single})
    raw = os.environ.get("FINANCE_PDF_PASSWORDS_JSON", "")
    if raw:
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = []
        if isinstance(parsed, list):
            for idx, item in enumerate(parsed, start=1):
                if not isinstance(item, dict):
                    continue
                value = str(item.get("password") or "").strip()
                source = str(item.get("source") or f"default_{idx}").strip()
                if value and value not in {candidate["password"] for candidate in candidates}:
                    candidates.append({"source": source, "password": value})
    return candidates


def validate_liteparse_payload() -> dict:
    cmd = [
        _provider_python(),
        "tools/validate_unionbank_liteparse.py",
        "--source-kind",
        "unionbank",
        "--sample-limit",
        "0",
        "--json",
    ]
    result = _run_provider(cmd, timeout=600)
    rows = result.pop("json", None)
    if isinstance(rows, list):
        validated = [row for row in rows if isinstance(row, dict) and row.get("status") == "validated"]
        result["summary"] = {
            "targets": len(rows),
            "validated": len(validated),
            "missing_source_pdf": sum(1 for row in rows if isinstance(row, dict) and row.get("status") == "missing_source_pdf"),
            "row_count_match": sum(1 for row in validated if row.get("row_count_match")),
            "migration_ready": sum(1 for row in validated if row.get("migration_ready")),
            "trusted_rows": sum(int(row.get("trusted_row_count") or 0) for row in validated),
            "liteparse_rows": sum(int(row.get("liteparse_row_count") or 0) for row in validated),
            "core_missing_count": sum(int(row.get("core_missing_count") or 0) for row in validated),
            "core_extra_count": sum(int(row.get("core_extra_count") or 0) for row in validated),
        }
    return {
        "command": "validate-liteparse",
        "active_extractor": "liteparse_v2",
        "openai_extraction_enabled": False,
        **result,
    }


def extract_payload(paths: list[str], *, account_hint: str, group_id: str) -> dict:
    clean_paths = [str(Path(path).expanduser()) for path in paths if str(path or "").strip()]
    if not clean_paths:
        return {"status": "error", "error": "at least one --path is required"}
    candidates = _password_candidates()
    if not candidates:
        return {"status": "error", "error": "FINANCE_PDF_PASSWORD or FINANCE_PDF_PASSWORDS_JSON is required for run-scoped PDF import"}
    attempts: list[dict[str, object]] = []
    result: dict = {"status": "error", "error": "all password candidates failed"}
    for idx, candidate in enumerate(candidates, start=1):
        cmd = [
            _provider_python(),
            "tools/import_unionbank_liteparse.py",
            *clean_paths,
            "--password",
            candidate["password"],
            "--account-hint",
            account_hint or "default",
            "--group-id",
            group_id or "suite-finance",
        ]
        attempt = _run_provider(cmd, timeout=900)
        attempts.append({
            "attempt": idx,
            "password_source": candidate["source"],
            "status": attempt.get("status"),
            "returncode": attempt.get("returncode"),
        })
        result = attempt
        if attempt.get("status") != "error":
            result["password_source_used"] = candidate["source"]
            break
        if "password required" not in f"{attempt.get('stderr_tail')}\n{attempt.get('stdout_tail')}".lower():
            break
    result["command"] = "extract"
    result["paths"] = clean_paths
    result["active_extractor"] = "liteparse_v2"
    result["openai_extraction_enabled"] = False
    result["password_stored"] = False
    result["password_attempts"] = attempts
    result["password_candidate_count"] = len(candidates)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="?", default="status", choices=("status", "validate-liteparse", "extract"))
    parser.add_argument("--path", action="append", default=[])
    parser.add_argument("--account-hint", default="default")
    parser.add_argument("--group-id", default="suite-finance")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    if args.command == "status":
        payload = status_payload()
    elif args.command == "validate-liteparse":
        payload = validate_liteparse_payload()
    else:
        payload = extract_payload(args.path, account_hint=args.account_hint, group_id=args.group_id)

    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0 if payload.get("status") != "error" else 1


if __name__ == "__main__":
    raise SystemExit(main())
