"""No-provider preparation for one complete X Annotation quote."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Mapping


def run(connection: Any, payload: Mapping[str, Any], context: Any) -> dict[str, Any]:
    if (
        str(payload.get("type") or "") != "x"
        or str(payload.get("target_version") or "") != "v3"
        or str(payload.get("scope") or "") != "all_pending"
    ):
        raise RuntimeError("Only the complete approved X V3 quote may be prepared")
    root_value = os.environ.get("SUITE_ROOT", "").strip()
    if not root_value:
        raise RuntimeError("SUITE_ROOT is required")
    context.raise_if_cancelled()
    # Runtime import avoids putting API boot inside the orchestrator import graph.
    from backend.api_v2.routes.annotations import _estimate_from_postgres

    quote = _estimate_from_postgres(
        None,
        "x",
        max(1, min(int(payload.get("max_rows") or 100_000), 100_000)),
        allow_total_over_5=True,
        connection_override=connection,
        suite_root=Path(root_value),
        x_packet_options=payload.get("x_packet_options"),
        wallet_limit_usd=max(0.0, float(payload.get("wallet_limit_usd") or 0)),
    )
    context.raise_if_cancelled()
    quote["provider_call_made"] = False
    return quote
