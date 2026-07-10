from __future__ import annotations

import ast
import fnmatch
import hashlib
import json
from pathlib import Path

from backend.api_v2.app import build_canonical_route_registry


ROOT = Path(__file__).resolve().parents[2]
SYSTEM = ROOT / "tests" / "system"


def _json(name: str):
    return json.loads((SYSTEM / name).read_text(encoding="utf-8"))


def _production_manifest() -> dict:
    return dict(build_canonical_route_registry().document("suite-api-v2-1"))


def test_authoritative_manifest_and_frozen_hashes_match_code() -> None:
    manifest = _json("test-manifest.json")
    assert manifest["schema_version"] == "suite-system-test-manifest-v1"
    gates = manifest["gates"]
    assert gates and len({gate["id"] for gate in gates}) == len(gates)
    assert all(gate["required"] is True for gate in gates)
    assert all(isinstance(gate["command"], list) and gate["command"] for gate in gates)
    document = _production_manifest()
    canonical = json.dumps(
        document, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()
    assert len(document["routes"]) == manifest["api_route_count"]
    assert hashlib.sha256(canonical).hexdigest() == manifest["api_manifest_sha256"]
    migrations = sorted((ROOT / "backend" / "db" / "migrations").glob("*.sql"))
    assert migrations
    assert len({path.name.split("_", 1)[0] for path in migrations}) == len(migrations)
    assert "suite-action-consumer" in " ".join(manifest["forbidden"])
    assert any("ClickHouse" in item for item in manifest["forbidden"])
    assert any("SQLite" in item for item in manifest["forbidden"])


def test_only_authoritative_tests_remain_after_final_cutover() -> None:
    ledger = _json("legacy-tests.json")
    rules = ledger["rules"]
    assert {rule["classification"] for rule in rules} == {"keep", "replace", "delete"}
    discovered = sorted(
        {
            path.relative_to(ROOT).as_posix()
            for path in ROOT.glob("backend/**/test_*.py")
        }
        | {
            path.relative_to(ROOT).as_posix()
            for path in (ROOT / "frontend" / "app" / "tests").glob("*.test.mjs")
        }
    )
    assert discovered
    for path in discovered:
        matched = [
            rule for rule in rules
            if any(fnmatch.fnmatch(path, pattern) for pattern in rule["globs"])
        ]
        assert len(matched) == 1, (path, matched)
        assert matched[0]["classification"] == "keep", (path, matched[0])
    for rule in rules:
        if rule["classification"] in {"replace", "delete"}:
            for pattern in rule["globs"]:
                assert not list(ROOT.glob(pattern)), f"superseded test remains: {pattern}"
        else:
            assert any(list(ROOT.glob(pattern)) for pattern in rule["globs"])


def test_completion_matrix_has_exact_18_real_feature_mappings() -> None:
    matrix = _json("completion-matrix.json")
    features = matrix["features"]
    assert matrix["feature_count"] == len(features) == 18
    assert len({feature["id"] for feature in features}) == 18
    gate_ids = {gate["id"] for gate in _json("test-manifest.json")["gates"]}
    route_ids = {row["route_id"] for row in _production_manifest()["routes"]}
    for feature in features:
        assert feature["name"] and feature["automated_gates"] and feature["artifact_paths"]
        assert set(feature["automated_gates"]) <= gate_ids
        assert set(feature["api_routes"]) <= route_ids
        for value in feature["artifact_paths"]:
            path = Path(value)
            assert not path.is_absolute() and ".." not in path.parts


def test_production_modules_do_not_import_sqlite_or_clickhouse() -> None:
    roots = [
        "backend/api_v2", "backend/agentops", "backend/projection", "backend/collectors",
        "backend/children/repos", "backend/model_gate", "backend/jobs", "backend/search",
        "backend/runtime", "backend/db",
    ]
    forbidden = []
    sqlite_imports = []
    for relative in roots:
        for path in (ROOT / relative).rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [node.module or ""]
                for name in names:
                    if name == "sqlite3":
                        sqlite_imports.append((path.relative_to(ROOT).as_posix(), name))
                    elif name.startswith("clickhouse"):
                        forbidden.append((path.relative_to(ROOT).as_posix(), name))
    assert forbidden == []
    assert sqlite_imports in (
        [],
        [("backend/runtime/reset/inventory.py", "sqlite3")],
    )
    if sqlite_imports:
        reset_inventory = (
            ROOT / "backend" / "runtime" / "reset" / "inventory.py"
        ).read_text(encoding="utf-8")
        assert "mode=ro&immutable=1" in reset_inventory
        assert "sqlite3.connect" in reset_inventory
    compose = (ROOT / "backend" / "runtime" / "compose.infra.yml").read_text(encoding="utf-8").lower()
    assert "clickhouse" not in compose and "sqlite" not in compose
