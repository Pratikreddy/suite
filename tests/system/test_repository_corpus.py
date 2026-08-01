from __future__ import annotations

import json
import os
from pathlib import Path

from tests.system.inventory import discover_git_markers, scan_repository_corpus


def _observed_files(root: Path, markers: list[Path]) -> dict[str, tuple[int, int]]:
    observed: dict[str, tuple[int, int]] = {}
    for marker in markers:
        candidates = [marker]
        if marker.is_dir():
            candidates.extend((marker / "config", marker / "HEAD"))
        for candidate in candidates:
            if candidate.exists():
                stat = candidate.stat()
                observed[str(candidate.relative_to(root))] = (stat.st_size, stat.st_mtime_ns)
    return observed


def test_full_local_repository_corpus_inventory_is_read_only() -> None:
    root_text = os.environ.get("SUITE_REPO_CORPUS_ROOT", "").strip()
    assert root_text, "SUITE_REPO_CORPUS_ROOT is required"
    root = Path(root_text).expanduser().resolve()
    assert root.name == "twitter-x-repos-all" and root.is_dir()
    markers = discover_git_markers(root)
    before = _observed_files(root, markers)
    inventory = scan_repository_corpus(root, markers=markers)
    after = _observed_files(root, markers)
    assert before == after, "corpus inventory must not alter repository metadata"
    assert inventory["repository_count"] > 0
    assert inventory["owner_count"] > 0
    assert inventory["error_count"] == 0, inventory["errors"]
    encoded = json.dumps(inventory, sort_keys=True)
    assert str(root) not in encoded
    assert "/Users/" not in encoded and "file:" not in encoded.lower()
    artifact_root = Path(os.environ.get("SUITE_TEST_ARTIFACT_DIR", "runtime/test-artifacts/latest"))
    artifact_root.mkdir(parents=True, exist_ok=True)
    (artifact_root / "repository-corpus.json").write_text(
        json.dumps(inventory, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
