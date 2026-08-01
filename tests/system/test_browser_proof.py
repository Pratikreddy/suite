"""Validate the connected-Chrome proof packet and every shipped UI surface."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PROOF_DIR = ROOT / "proof" / "final"
PROOF = PROOF_DIR / "manifest.json"
EXPECTED_SURFACES = {
    "on-this-day", "tools", "signals", "suite", "enrichment", "rag", "live-map",
}
SECRET = re.compile(
    r"(?:Bearer\s+\S+|(?<![A-Za-z0-9])(?:sk-|ghp_|github_pat_|AIza)[-_A-Za-z0-9]{10,})",
    re.I,
)


def test_connected_chrome_proves_every_surface_state_and_viewport() -> None:
    assert PROOF.is_file(), "connected-Chrome browser proof has not been captured"
    payload = json.loads(PROOF.read_text(encoding="utf-8"))
    test_manifest = json.loads(
        (ROOT / "tests" / "system" / "test-manifest.json").read_text(encoding="utf-8")
    )
    encoded = json.dumps(payload, sort_keys=True)
    assert payload["schema_version"] == "suite-browser-proof-v1"
    assert payload["browser"] == "connected-in-app-browser"
    assert payload["session_name"] == "🧪 Suite production proof"
    assert payload["api_manifest"] == {
        "route_count": test_manifest["api_route_count"],
        "sha256": test_manifest["api_manifest_sha256"],
    }
    assert payload["database"] == "suite"
    assert payload["read_only"] is True
    assert payload["external_network_used"] is False
    assert payload["paid_provider_used"] is False
    assert payload["clickhouse_probed"] is False
    assert payload["sqlite_used"] is False
    assert "/Users/" not in encoded and "file://" not in encoded.lower()
    assert SECRET.search(encoded) is None

    assert payload["console"]["error_count"] == 0
    assert payload["console"]["errors"] == []
    assert payload["accessibility"]["landmarks_passed"] is True

    surfaces = payload["surfaces"]
    assert {row["id"] for row in surfaces} == EXPECTED_SURFACES
    assert len(surfaces) == len(EXPECTED_SURFACES) == 7
    for surface in surfaces:
        assert surface["registered"] is True, surface["id"]
    assert payload["calendar"]["displayed_2026_07_10"] == 706
    assert payload["calendar"]["direct_father_sql_2026_07_10"] == 706
    assert payload["calendar"]["unknown_dates_in_2026"] == 0
    assert payload["website_events"]["legacy_pull_button_exists"] is True
    assert payload["website_events"]["legacy_pull_button_visible"] is False

    desktop = payload["viewports"]["desktop"]
    mobile = payload["viewports"]["mobile"]
    tablet = payload["viewports"]["tablet"]
    assert desktop["width"] >= 1200 and desktop["horizontal_overflow_px"] == 0
    assert mobile["width"] == 390 and mobile["horizontal_overflow_px"] == 0
    assert tablet["width"] == 820 and tablet["horizontal_overflow_px"] == 0
    assert desktop["tested"] is True and mobile["tested"] is True and tablet["tested"] is True

    screenshots = payload["screenshots"]
    assert screenshots
    known_paths = {row["path"] for row in screenshots}
    for row in screenshots:
        relative = Path(row["path"])
        assert not relative.is_absolute() and ".." not in relative.parts
        target = ROOT / relative
        assert target.is_file(), row["path"]
        assert target.suffix.lower() == ".png"
        assert hashlib.sha256(target.read_bytes()).hexdigest() == row["sha256"]
        assert row["surface"] in EXPECTED_SURFACES
        assert row["viewport"] in {"desktop", "mobile", "tablet"}
