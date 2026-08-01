"""Recover complete historical Annotation bodies from a proven RAG snapshot.

The snapshot is evidence, not runtime truth.  Recovery writes only exact,
fully parsed annotation objects to the append-only PostgreSQL servant tables.
Partial JSON prefixes remain evidence and are never presented as usable output.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

from psycopg2.extras import Json, RealDictCursor

from backend.db.ids import stable_uuid
from backend.runtime.config import load_runtime_config


ANNOTATION_MARKER = "ANNOTATION_JSON:\n"
SUPPORTED_COMPLETE_VERSION = "v1"


def _sha256(value: bytes | str) -> str:
    payload = value.encode("utf-8") if isinstance(value, str) else value
    return hashlib.sha256(payload).hexdigest()


def _canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _version_key(annotation: Mapping[str, Any]) -> str:
    named = str(annotation.get("annotation_version") or "").lower()
    if "v2" in named:
        return "v2"
    if "v1" in named or str(annotation.get("v") or "").strip() == "1":
        return "v1"
    return "unknown"


@dataclass(frozen=True)
class CompleteAnnotation:
    source_record_id: str
    original_palimpsest_id: str
    version_key: str
    annotation: dict[str, Any]
    source_json_sha256: str
    canonical_annotation_sha256: str


@dataclass(frozen=True)
class PartialAnnotation:
    source_record_id: str
    original_palimpsest_id: str
    version_key: str
    prefix_sha256: str
    prefix_chars: int


@dataclass(frozen=True)
class SnapshotScan:
    snapshot_sha256: str
    total_rows: int
    marked_rows: int
    complete: tuple[CompleteAnnotation, ...]
    partial: tuple[PartialAnnotation, ...]

    def counts(self) -> dict[str, object]:
        complete_versions: dict[str, int] = {}
        partial_versions: dict[str, int] = {}
        for row in self.complete:
            complete_versions[row.version_key] = complete_versions.get(row.version_key, 0) + 1
        for row in self.partial:
            partial_versions[row.version_key] = partial_versions.get(row.version_key, 0) + 1
        return {
            "snapshot_sha256": self.snapshot_sha256,
            "total_rows": self.total_rows,
            "marked_rows": self.marked_rows,
            "complete": len(self.complete),
            "partial": len(self.partial),
            "complete_by_version": complete_versions,
            "partial_by_version": partial_versions,
        }


def scan_snapshot(path: Path) -> SnapshotScan:
    """Parse exact JSON bodies and classify truncated prefixes without guessing."""

    payload = path.read_bytes()
    decoder = json.JSONDecoder()
    complete: list[CompleteAnnotation] = []
    partial: list[PartialAnnotation] = []
    total_rows = marked_rows = 0
    seen: dict[tuple[str, str], str] = {}
    for line_number, raw_line in enumerate(payload.splitlines(), start=1):
        if not raw_line.strip():
            continue
        total_rows += 1
        try:
            row = json.loads(raw_line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"snapshot line {line_number} is not JSON") from exc
        if not isinstance(row, dict):
            raise ValueError(f"snapshot line {line_number} is not an object")
        text = str(row.get("text") or "")
        source_record_id = str(row.get("source_record_id") or "").strip()
        original_id = str(row.get("palimpsest_id") or row.get("doc_id") or "").strip()
        if ANNOTATION_MARKER not in text:
            continue
        marked_rows += 1
        if not source_record_id:
            raise ValueError(f"annotated snapshot line {line_number} lacks source_record_id")
        annotation_text = text.split(ANNOTATION_MARKER, 1)[1].lstrip()
        try:
            decoded, end = decoder.raw_decode(annotation_text)
        except json.JSONDecodeError:
            guessed_version = "v2" if "x-v2-dense-relational" in annotation_text[:300] else "v1"
            partial.append(
                PartialAnnotation(
                    source_record_id=source_record_id,
                    original_palimpsest_id=original_id,
                    version_key=guessed_version,
                    prefix_sha256=_sha256(annotation_text),
                    prefix_chars=len(annotation_text),
                )
            )
            continue
        if not isinstance(decoded, dict):
            raise ValueError(f"annotation on snapshot line {line_number} is not an object")
        source_json = annotation_text[:end]
        version = _version_key(decoded)
        canonical_hash = _sha256(_canonical_json(decoded))
        identity = (source_record_id, version)
        if identity in seen and seen[identity] != canonical_hash:
            raise ValueError(f"conflicting recovered annotations for {source_record_id}/{version}")
        seen[identity] = canonical_hash
        complete.append(
            CompleteAnnotation(
                source_record_id=source_record_id,
                original_palimpsest_id=original_id,
                version_key=version,
                annotation=dict(decoded),
                source_json_sha256=_sha256(source_json),
                canonical_annotation_sha256=canonical_hash,
            )
        )
    return SnapshotScan(
        snapshot_sha256=_sha256(payload),
        total_rows=total_rows,
        marked_rows=marked_rows,
        complete=tuple(complete),
        partial=tuple(partial),
    )


def _chunks(values: list[str], size: int = 500) -> Iterable[list[str]]:
    for start in range(0, len(values), size):
        yield values[start : start + size]


def recover_complete_v1(
    connection: Any,
    scan: SnapshotScan,
    *,
    archive_reference: str,
    apply: bool,
) -> dict[str, object]:
    """Plan or append exact V1 bodies; never overwrite an existing version."""

    complete = [row for row in scan.complete if row.version_key == SUPPORTED_COMPLETE_VERSION]
    source_ids = sorted({row.source_record_id for row in complete})
    fathers: dict[str, list[dict[str, str]]] = {}
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        for chunk in _chunks(source_ids):
            cursor.execute(
                """
                SELECT palimpsest_id::text, source_record_id
                FROM palimpsest
                WHERE state='active' AND kind = ANY(%s) AND source_record_id = ANY(%s)
                ORDER BY source_record_id, palimpsest_id
                """,
                (["collector.x", "tweet"], chunk),
            )
            for father in cursor.fetchall():
                fathers.setdefault(str(father["source_record_id"]), []).append(dict(father))
        cursor.execute(
            """
            SELECT annotation_contract_id::text
            FROM suite_annotation_contract_versions
            WHERE lane_key='x' AND version_key='v1' AND contract_status='active'
            """
        )
        contract_rows = cursor.fetchall()
        if len(contract_rows) != 1:
            raise ValueError("exactly one active x/v1 annotation contract is required")
        contract_id = str(contract_rows[0]["annotation_contract_id"])

    missing = sorted(source_id for source_id in source_ids if source_id not in fathers)
    ambiguous = sorted(source_id for source_id, rows in fathers.items() if len(rows) != 1)
    if missing or ambiguous:
        connection.rollback()
        return {
            **scan.counts(),
            "apply_requested": apply,
            "matched": len(source_ids) - len(missing) - len(ambiguous),
            "missing": len(missing),
            "ambiguous": len(ambiguous),
            "conflicts": 0,
            "inserted": 0,
            "idempotent_existing": 0,
            "status": "identity_gate_failed",
        }

    inserted = idempotent_existing = conflicts = 0
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext('annotation-recovery:x:v1'))")
        for recovered in complete:
            father_id = fathers[recovered.source_record_id][0]["palimpsest_id"]
            idempotency_key = (
                f"annotation-recovery:x:v1:{recovered.source_record_id}:"
                f"{recovered.canonical_annotation_sha256[:24]}"
            )
            cursor.execute(
                """
                SELECT version.annotation_version_id::text, version.idempotency_key,
                       version.provenance->>'canonical_annotation_sha256' AS stored_hash
                FROM annotation_versions version
                JOIN suite_annotation_contract_versions contract
                  USING (annotation_contract_id)
                WHERE version.palimpsest_id=%s
                  AND contract.lane_key='x' AND contract.version_key='v1'
                ORDER BY version.revision DESC
                LIMIT 1
                """,
                (father_id,),
            )
            current = cursor.fetchone()
            if current is not None:
                if (
                    str(current.get("idempotency_key") or "") == idempotency_key
                    or str(current.get("stored_hash") or "")
                    == recovered.canonical_annotation_sha256
                ):
                    idempotent_existing += 1
                else:
                    conflicts += 1
                continue
            annotation_id = str(
                stable_uuid(
                    "servant.annotation.recovery",
                    father_id,
                    "x",
                    "v1",
                    recovered.canonical_annotation_sha256,
                )
            )
            annotation = recovered.annotation
            labels = {
                "type": annotation.get("type") or "",
                "confidence": annotation.get("confidence") or 0,
                "annotation_version": "v1",
                "original_annotation_version": annotation.get("annotation_version") or annotation.get("v") or "",
                "recovery_status": "complete",
            }
            tags = [str(value)[:80] for value in annotation.get("tags", []) if str(value)][:100]
            provenance = {
                "recovery_status": "complete",
                "archive_reference": archive_reference,
                "archive_sha256": scan.snapshot_sha256,
                "original_palimpsest_id": recovered.original_palimpsest_id,
                "source_record_id": recovered.source_record_id,
                "identity_match": "source_record_id",
                "source_json_sha256": recovered.source_json_sha256,
                "canonical_annotation_sha256": recovered.canonical_annotation_sha256,
                "original_model": annotation.get("model") or "",
                "original_written_at": annotation.get("at") or "",
                "original_writer": annotation.get("by") or "",
                "model_call_receipt_status": "not_recovered",
                "exact_body_recovered": True,
            }
            cursor.execute(
                """
                INSERT INTO annotation_versions(
                  annotation_version_id,palimpsest_id,annotation_contract_id,revision,
                  annotation,labels,tags,model_call_receipt_id,source_kind,
                  idempotency_key,provenance
                ) VALUES (%s,%s,%s,1,%s,%s,%s,NULL,'recovered',%s,%s)
                ON CONFLICT (idempotency_key) DO NOTHING
                """,
                (
                    annotation_id,
                    father_id,
                    contract_id,
                    Json(annotation),
                    Json(labels),
                    tags,
                    idempotency_key,
                    Json(provenance),
                ),
            )
            inserted += int(cursor.rowcount)
    result = {
        **scan.counts(),
        "apply_requested": apply,
        "matched": len(source_ids),
        "missing": 0,
        "ambiguous": 0,
        "conflicts": conflicts,
        "inserted": inserted,
        "idempotent_existing": idempotent_existing,
        "status": "applied" if apply and conflicts == 0 else ("ready" if conflicts == 0 else "conflict_gate_failed"),
    }
    if apply and conflicts == 0:
        connection.commit()
    else:
        connection.rollback()
        result["inserted"] = 0
    return result


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Recover exact Annotation bodies from one proven snapshot")
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--archive-reference", required=True)
    parser.add_argument("--expected-sha256", required=True)
    parser.add_argument("--expected-complete-v1", type=int, required=True)
    parser.add_argument("--apply", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    scan = scan_snapshot(args.snapshot)
    complete_v1 = sum(row.version_key == "v1" for row in scan.complete)
    if scan.snapshot_sha256 != args.expected_sha256:
        raise SystemExit("snapshot hash does not match the approved evidence")
    if complete_v1 != args.expected_complete_v1:
        raise SystemExit("complete V1 count does not match the approved evidence")
    config = load_runtime_config()
    import psycopg2

    connection = psycopg2.connect(config.postgres_dsn)
    try:
        result = recover_complete_v1(
            connection,
            scan,
            archive_reference=args.archive_reference,
            apply=args.apply,
        )
    finally:
        connection.close()
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))
    return 0 if result["status"] in {"ready", "applied"} else 2


if __name__ == "__main__":
    raise SystemExit(main())
