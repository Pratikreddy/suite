from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path

from backend.model_catalogue.service import (
    DELISTED_OPENROUTER_IDS,
    parse_openrouter_live_vlms,
    parse_openrouter_report,
)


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


def test_live_vlm_filter_keeps_image_input_text_output_and_sdk_capabilities() -> None:
    rows = parse_openrouter_live_vlms({"data": [
        {
            "id": "qwen/vision-model",
            "name": "Qwen Vision",
            "architecture": {
                "input_modalities": ["text", "image"],
                "output_modalities": ["text"],
            },
            "pricing": {"prompt": "0.0000001", "completion": "0.0000003"},
            "supported_parameters": ["response_format", "structured_outputs", "tools"],
            "context_length": 1000000,
            "top_provider": {"max_completion_tokens": 65536},
        },
        {
            "id": "openai/image-generator",
            "name": "Generator",
            "architecture": {"input_modalities": ["image"], "output_modalities": ["image"]},
            "pricing": {"prompt": "0.000001", "completion": "0.000001"},
        },
    ]})
    assert len(rows) == 1
    row = rows[0]
    assert row["provider_model_id"] == "qwen/vision-model"
    assert row["api_provider"] == "openrouter"
    assert row["model_maker"] == "qwen"
    assert row["input_price_per_million"] == Decimal("0.1")
    assert row["output_price_per_million"] == Decimal("0.3")
    assert row["capabilities"]["structured_output"] is True
    assert "mother_registry_id" not in row
