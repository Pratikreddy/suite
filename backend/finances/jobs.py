"""Kafka-run Finance document extraction."""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path
from typing import Any, Mapping

from backend.children.finances.tools import extract_payload
from backend.path_policy import FINANCE_PROVIDER_ROOT


def _configured_passwords() -> list[str]:
    env_path = FINANCE_PROVIDER_ROOT / ".env"
    values: dict[str, str] = {}
    if env_path.is_file():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            if line and not line.lstrip().startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip("\"'")
    passwords = [values.get("DEFAULT_ACCOUNT_NUMBER", "")]
    raw = values.get("DEFAULT_EXTRA_PASSWORDS", "")
    if raw:
        try:
            extra = json.loads(raw)
        except json.JSONDecodeError:
            try:
                extra = ast.literal_eval(raw)
            except (ValueError, SyntaxError):
                extra = raw.split(",")
        passwords.extend(extra if isinstance(extra, (list, tuple)) else [extra])
    return list(dict.fromkeys(str(value).strip() for value in passwords if str(value).strip()))


def extract_document(payload: Mapping[str, Any], context: Any) -> Mapping[str, Any]:
    relative = str(payload.get("relative_path") or "").strip()
    if not relative or relative.startswith(("/", "~", "\\")) or ".." in relative.split("/"):
        raise ValueError("Finance statement path must be relative to the approved input folder")
    input_root = (FINANCE_PROVIDER_ROOT / "input").resolve()
    document = (input_root / relative).resolve()
    if not document.is_relative_to(input_root) or not document.is_file() or document.suffix.lower() != ".pdf":
        raise ValueError("Finance statement was not found in the approved input folder")
    passwords = _configured_passwords()
    if not passwords:
        raise RuntimeError("Finance PDF passwords are not configured")
    prior = os.environ.get("FINANCE_PDF_PASSWORDS_JSON")
    try:
        os.environ["FINANCE_PDF_PASSWORDS_JSON"] = json.dumps([
            {"source": f"configured_{index}", "password": password}
            for index, password in enumerate(passwords, start=1)
        ])
        context.raise_if_cancelled()
        result = extract_payload([str(document)], account_hint="default", group_id="suite-finance")
    finally:
        if prior is None:
            os.environ.pop("FINANCE_PDF_PASSWORDS_JSON", None)
        else:
            os.environ["FINANCE_PDF_PASSWORDS_JSON"] = prior
    if result.get("status") != "ok":
        raise RuntimeError("Finance document extraction failed")
    return {
        "ok": True,
        "password_stored": False,
        "password_candidate_count": result.get("password_candidate_count", 0),
        "password_source_used": result.get("password_source_used", ""),
        "cache_namespace": "finances",
        "father_ids": [],
    }
