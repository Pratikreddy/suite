from __future__ import annotations

import os
from pathlib import Path

from backend.model_catalogue.service import DELISTED_OPENROUTER_IDS, parse_openrouter_report


REPORT = Path(
    os.environ.get(
        "SUITE_MODEL_REPORT",
        str(Path.home() / "Downloads" / "openrouter_models_cleaned_report.md"),
    )
)


def test_supplied_report_has_provider_neutral_identity_and_exact_availability() -> None:
    rows = parse_openrouter_report(REPORT.read_text(encoding="utf-8"))
    assert len(rows) == 341
    assert {row["api_provider"] for row in rows} == {"openrouter"}
    assert sum(row["availability"] == "available" for row in rows) == 334
    assert {
        row["provider_model_id"]
        for row in rows
        if row["availability"] != "available"
    } == DELISTED_OPENROUTER_IDS
    assert all("mother" not in row and "palimpsest" not in row for row in rows)


def test_model_maker_is_separate_from_api_provider() -> None:
    rows = parse_openrouter_report(REPORT.read_text(encoding="utf-8"))
    deepseek = next(row for row in rows if row["provider_model_id"] == "deepseek/deepseek-v4-pro")
    assert deepseek["api_provider"] == "openrouter"
    assert deepseek["model_maker"] == "deepseek"
