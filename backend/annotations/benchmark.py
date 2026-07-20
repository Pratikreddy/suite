"""Model-only Annotation comparisons that never write product annotations."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

import psycopg2
from jsonschema import Draft202012Validator
from psycopg2.extras import RealDictCursor, register_uuid

from backend.annotations.jobs import (
    _actual_cost,
    _fragment_coverage_directive,
    _fragment_coverage_failure,
    _openrouter_api_key,
    _projected_fragment_usage,
    _record_model_call,
)
from backend.annotations.packets import build_packet
from backend.annotations.prompts import prompt_parts
from backend.children._shared.annotation import (
    OpenRouterAnnotationResponseError,
    _annotation_response_format,
    _call_openrouter_annotation,
)


class AnnotationBenchmarkError(RuntimeError):
    pass


# Suite's long-running runtime registers this during startup.  The standalone
# benchmark CLI must do it explicitly before inserting servant receipts.
register_uuid()


_STOPWORDS = {
    "about", "all", "also", "and", "any", "are", "but", "can", "could",
    "each", "for", "from", "has", "have", "image", "into", "its", "like",
    "may", "more", "most", "not", "one", "only", "our", "out", "over",
    "post", "repo", "repository", "should", "some", "such", "than", "that",
    "the", "their", "them", "then", "there", "they", "this", "two", "under",
    "use", "used", "using", "video", "was", "were", "what", "when", "where",
    "which", "while", "will", "with", "would", "you", "your",
}


def _tokens(value: Any) -> set[str]:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    tokens: set[str] = set()
    for raw in re.findall(r"[a-z0-9][a-z0-9_.:/+-]{2,}", text.lower()):
        token = raw.strip("_.:/+-")
        if token and token not in _STOPWORDS and not token.isdigit():
            tokens.add(token)
    return tokens


def _json_sha256(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    ).hexdigest()


def _packet_input_proof(packet: Mapping[str, Any]) -> dict[str, Any]:
    """Return a sanitized, content-addressed manifest of one combined input.

    Absolute paths and source bodies stay private.  File bytes, structured lanes,
    and the Father identity are nevertheless independently checkable by hash.
    """

    media_assets: list[dict[str, Any]] = []
    for raw_path in packet.get("media_refs") or []:
        path = Path(str(raw_path)).expanduser()
        try:
            resolved = path.resolve()
            size = resolved.stat().st_size
            digest = hashlib.sha256(resolved.read_bytes()).hexdigest()
        except OSError:
            media_assets.append({
                "name": path.name,
                "available": False,
                "sha256": "",
                "bytes": 0,
            })
            continue
        media_assets.append({
            "name": resolved.name,
            "available": True,
            "sha256": digest,
            "bytes": size,
            "suffix": resolved.suffix.lower(),
        })
    proof = {
        "father_id": str(packet.get("father_id") or packet.get("row_id") or ""),
        "data_id": str(packet.get("data_id") or ""),
        "schema_version": str(packet.get("schema_version") or ""),
        "text_sha256": _json_sha256(packet.get("text_body") or ""),
        "child_detail_sha256": _json_sha256(packet.get("child_detail") or []),
        "father_metadata_sha256": _json_sha256(packet.get("father_metadata") or {}),
        "repository_evidence_sha256": _json_sha256(packet.get("repository_evidence") or []),
        "external_refs_sha256": _json_sha256(packet.get("external_refs") or []),
        "evidence_counts": dict(packet.get("evidence_counts") or {}),
        "media_assets": media_assets,
    }
    proof["manifest_sha256"] = _json_sha256(proof)
    return proof


def _item_recall(reference: Any, candidate: Any, threshold: float) -> tuple[float, int, list[dict[str, Any]]]:
    values = [str(value) for value in reference] if isinstance(reference, list) else []
    candidate_tokens = _tokens(candidate)
    total = recovered = 0
    missing: list[dict[str, Any]] = []
    for value in values:
        expected = _tokens(value)
        if not expected:
            continue
        total += 1
        overlap = len(expected & candidate_tokens) / len(expected)
        if overlap >= threshold:
            recovered += 1
        elif len(missing) < 5:
            missing.append({"text": value[:180], "token_overlap": round(overlap, 3)})
    return (1.0 if total == 0 else recovered / total), total, missing


def _token_recall(reference: Any, candidate: Any) -> float:
    expected = _tokens(reference)
    return 1.0 if not expected else len(expected & _tokens(candidate)) / len(expected)


def _score(packet: Mapping[str, Any], reference: Mapping[str, Any], envelope: Mapping[str, Any]) -> dict[str, Any]:
    reference_fields = reference.get("fields") if isinstance(reference.get("fields"), Mapping) else {}
    fields = envelope.get("fields") if isinstance(envelope.get("fields"), Mapping) else {}
    schema = _annotation_response_format("x")["json_schema"]["schema"]
    top_required = schema["required"]
    field_required = schema["properties"]["fields"]["required"]
    required = (
        sum(key in envelope for key in top_required) + sum(key in fields for key in field_required)
    ) / (len(top_required) + len(field_required))

    fact_recall, fact_count, missing = _item_recall(
        reference_fields.get("atomic_facts", []), fields, 0.52,
    )
    exact_recall, exact_count, _ = _item_recall(
        reference_fields.get("exact_values", []), fields, 0.60,
    )
    visual_reference = {
        key: reference_fields.get(key)
        for key in ("media_descriptions", "media_ocr", "visual_data", "extracted_text")
    }
    visual_recall = _token_recall(visual_reference, fields) if packet.get("media_refs") else None
    repo_recall = (
        _token_recall(reference_fields.get("repos", []), fields)
        if packet.get("repository_evidence") else None
    )
    coverage_failure = _fragment_coverage_failure("x", packet, envelope)

    media_present = bool(fields.get("media_descriptions") or fields.get("media_ocr") or fields.get("visual_data"))
    repo_present = bool(fields.get("repos"))
    relationships_present = bool(fields.get("relationship_hints"))
    if packet.get("repository_evidence") and packet.get("media_refs"):
        cross_modal = (int(media_present) + int(repo_present) + int(relationships_present)) / 3
    elif packet.get("media_refs"):
        cross_modal = (
            int(media_present)
            + int(bool(fields.get("evidence_summary") or fields.get("reconstruction_record")))
        ) / 2
    else:
        cross_modal = None

    source_and_reference = _tokens(packet) | _tokens(reference)
    unsupported: list[str] = []
    atomic_facts = fields.get("atomic_facts") if isinstance(fields.get("atomic_facts"), list) else []
    for fact in atomic_facts:
        fact_tokens = _tokens(fact)
        if len(fact_tokens) >= 3 and len(fact_tokens & source_and_reference) / len(fact_tokens) < 0.30:
            unsupported.append(str(fact)[:180])

    components = [
        (20, required),
        (40, fact_recall),
        (10, exact_recall),
        (15, 1.0 if not coverage_failure else 0.0),
    ]
    if visual_recall is not None:
        components.append((10, visual_recall))
    if repo_recall is not None:
        components.append((10, repo_recall))
    if cross_modal is not None:
        components.append((5, cross_modal))
    quality = 100 * sum(weight * value for weight, value in components) / sum(weight for weight, _ in components)
    return {
        "quality_score": round(quality, 1),
        "required_schema_pct": round(required * 100, 1),
        "reference_atomic_fact_recall_pct": round(fact_recall * 100, 1),
        "reference_atomic_facts": fact_count,
        "reference_exact_value_recall_pct": round(exact_recall * 100, 1),
        "reference_exact_values": exact_count,
        "visual_reference_token_recall_pct": None if visual_recall is None else round(visual_recall * 100, 1),
        "repo_reference_token_recall_pct": None if repo_recall is None else round(repo_recall * 100, 1),
        "cross_modal_pct": None if cross_modal is None else round(cross_modal * 100, 1),
        "source_anchor_gate": "pass" if not coverage_failure else coverage_failure,
        # These are candidates for human review, not automatically proven hallucinations.
        "unsupported_atomic_fact_candidates": len(unsupported),
        "unsupported_examples": unsupported[:3],
        "missing_reference_fact_examples": missing,
        "gist": str(envelope.get("gist") or "")[:240],
    }


def _strict_envelope_failure(envelope: Mapping[str, Any], usage: Mapping[str, Any]) -> str:
    """Return why a benchmark response is not a complete strict JSON result."""

    schema = _annotation_response_format("x")["json_schema"]["schema"]
    errors = sorted(Draft202012Validator(schema).iter_errors(dict(envelope)), key=lambda e: list(e.path))
    if errors:
        first = errors[0]
        location = ".".join(str(value) for value in first.path) or "envelope"
        return f"schema_invalid:{location}:{first.message}"[:240]
    finish_reason = str(usage.get("finish_reason") or "").strip().lower()
    if finish_reason in {"length", "max_tokens", "max_output_tokens"}:
        return "output_truncated"
    fields = envelope.get("fields") if isinstance(envelope.get("fields"), Mapping) else {}
    for key, value in fields.items():
        if not isinstance(value, list):
            continue
        if len(value) > 1000:
            return f"pathological_list:{key}:{len(value)}"
        if value and sum(not str(item).strip() for item in value) / len(value) > 0.20:
            return f"mostly_empty_list:{key}"
    return ""


def _quality_gate(result: Mapping[str, Any]) -> tuple[bool, list[str]]:
    failures: list[str] = []
    if float(result.get("required_schema_pct") or 0) < 100:
        failures.append("schema<100")
    if float(result.get("reference_atomic_fact_recall_pct") or 0) < 90:
        failures.append("fact_recall<90")
    if int(result.get("reference_exact_values") or 0) and float(result.get("reference_exact_value_recall_pct") or 0) < 80:
        failures.append("exact_value_recall<80")
    visual = result.get("visual_reference_token_recall_pct")
    if visual is not None and float(visual) < 75:
        failures.append("visual_recall<75")
    repository = result.get("repo_reference_token_recall_pct")
    if repository is not None and float(repository) < 75:
        failures.append("repository_recall<75")
    if int(result.get("unsupported_atomic_fact_candidates") or 0):
        failures.append("unsupported_claims")
    if str(result.get("source_anchor_gate") or "") != "pass":
        failures.append("source_anchor_gate")
    return not failures, failures


def run_x_benchmark(
    connection: Any,
    *,
    samples: Sequence[tuple[str, str]],
    model_ids: Sequence[str],
    suite_root: Path,
    budget_usd: float,
    max_workers: int = 2,
    include_envelopes: bool = False,
) -> dict[str, Any]:
    """Run identical current-V3 X packets without inserting annotation_versions."""

    parts = prompt_parts(connection, "x", "v3")
    if not parts.get("configured"):
        raise AnnotationBenchmarkError("the approved X V3 prompt is not configured")
    prompt_version = int(parts.get("prompt_version") or 0)
    system_prompt = str(parts["system_prompt"])
    combined_prompt = "\n\n".join((str(parts["general_prompt"]), str(parts["lane_prompt"])))

    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute("SELECT * FROM suite_models WHERE provider_model_id=ANY(%s)", (list(model_ids),))
        models = {str(row["provider_model_id"]): dict(row) for row in cursor.fetchall()}
        missing_models = sorted(set(model_ids) - set(models))
        if missing_models:
            raise AnnotationBenchmarkError("models missing from servant catalogue: " + ", ".join(missing_models))
        cursor.execute(
            """
            SELECT p.palimpsest_id,p.kind,p.title,p.summary,p.body_text,p.source_system,
                   p.source_record_id,p.event_at,p.captured_at,p.tags,p.links,p.metadata,
                   av.annotation,av.provenance,receipt.provider_model_id AS reference_receipt_model,
                   receipt.cost_amount AS reference_cost,receipt.latency_ms AS reference_latency
            FROM palimpsest p
            JOIN annotation_versions av USING(palimpsest_id)
            JOIN suite_annotation_contract_versions contract USING(annotation_contract_id)
            LEFT JOIN model_call_receipts receipt
              ON receipt.model_call_receipt_id=av.model_call_receipt_id
            WHERE p.palimpsest_id=ANY(%s::uuid[])
              AND contract.lane_key='x' AND contract.version_key='v3'
            ORDER BY av.created_at DESC
            """,
            ([father_id for _, father_id in samples],),
        )
        rows: dict[str, dict[str, Any]] = {}
        for raw in cursor.fetchall():
            rows.setdefault(str(raw["palimpsest_id"]), dict(raw))

    prepared: list[dict[str, Any]] = []
    for sample_type, father_id in samples:
        if father_id not in rows:
            raise AnnotationBenchmarkError(f"no current X V3 reference for {father_id}")
        father = rows[father_id]
        reference = father.pop("annotation")
        provenance = father.pop("provenance") or {}
        reference_receipt = {
            "model": father.pop("reference_receipt_model"),
            "cost": father.pop("reference_cost"),
            "latency_ms": father.pop("reference_latency"),
        }
        packet = build_packet(connection, "x", father, suite_root)
        packet_hash = hashlib.sha256(
            json.dumps(packet, sort_keys=True, default=str).encode()
        ).hexdigest()
        input_proof = _packet_input_proof(packet)
        if int(provenance.get("prompt_version") or 0) != prompt_version:
            raise AnnotationBenchmarkError(f"reference prompt mismatch for {father_id}")
        if packet_hash != str(provenance.get("source_packet_hash") or ""):
            raise AnnotationBenchmarkError(f"reference packet mismatch for {father_id}")
        coverage = _fragment_coverage_directive("x", packet)
        prepared.append({
            "sample_type": sample_type,
            "father_id": father_id,
            "title": str(father.get("title") or ""),
            "packet": packet,
            "packet_hash": packet_hash,
            "input_proof": input_proof,
            "reference": reference,
            "reference_receipt": reference_receipt,
            "prompt": "\n\n".join(value for value in (combined_prompt, coverage) if value),
        })
    connection.rollback()

    common_max_tokens = min(
        24_000,
        *[
            int((models[model_id].get("capabilities") or {}).get("max_completion_tokens") or 24_000)
            for model_id in model_ids
        ],
    )
    projected_cost = 0.0
    for item in prepared:
        for model_id in model_ids:
            model = models[model_id]
            usage = _projected_fragment_usage(
                lane="x", fragment=item["packet"], system_prompt=system_prompt,
                combined_prompt=item["prompt"], output_tokens=common_max_tokens,
            )
            if usage["input_tokens"] + usage["output_tokens"] > int(model.get("context_size") or 0):
                raise AnnotationBenchmarkError(f"single-call context exceeded for {item['father_id']} on {model_id}")
            projected_cost += (
                usage["input_tokens"] * float(model.get("input_price_per_million") or 0)
                + usage["output_tokens"] * float(model.get("output_price_per_million") or 0)
            ) / 1_000_000
    if projected_cost > budget_usd:
        raise AnnotationBenchmarkError(
            f"projected ${projected_cost:.6f} exceeds ${budget_usd:.6f} benchmark cap"
        )
    api_key = _openrouter_api_key()
    if not api_key:
        raise AnnotationBenchmarkError("OpenRouter Wallet key is not configured")

    benchmark_id = "annotation-benchmark-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    results: list[dict[str, Any]] = []
    print(json.dumps({
        "event": "benchmark_started",
        "benchmark_id": benchmark_id,
        "calls": len(prepared) * len(model_ids),
        "projected_cost_usd": round(projected_cost, 8),
        "hard_cap_usd": round(budget_usd, 8),
    }), flush=True)

    def call(item: Mapping[str, Any], model_id: str) -> dict[str, Any]:
        model = dict(models[model_id])
        # psycopg2 in this runtime does not globally register uuid.UUID.
        model["suite_model_id"] = str(model["suite_model_id"])
        started = datetime.now(UTC)
        tick = time.monotonic()
        usage: Mapping[str, Any] = {}
        status = "failed"
        failure = ""
        envelope: Mapping[str, Any] | None = None
        try:
            envelope, usage, _ = _call_openrouter_annotation(
                api_key=api_key, model=model_id, type_key="x",
                packet=dict(item["packet"]), prompt=str(item["prompt"]),
                system_prompt=system_prompt, max_tokens=common_max_tokens,
                require_json_schema=True,
            )
            strict_failure = _strict_envelope_failure(envelope, usage)
            if strict_failure:
                raise AnnotationBenchmarkError(strict_failure)
            failure = _fragment_coverage_failure("x", item["packet"], envelope)
            if failure:
                raise AnnotationBenchmarkError("coverage_incomplete:" + failure)
            status = "succeeded"
        except Exception as exc:  # provider failures are benchmark results
            failure = f"{type(exc).__name__}: {exc}"[:240]
            if isinstance(exc, OpenRouterAnnotationResponseError):
                usage = exc.usage
        completed_at = datetime.now(UTC)
        latency_ms = int((time.monotonic() - tick) * 1000)
        receipt_connection = psycopg2.connect(os.environ["SUITE_POSTGRES_DSN"])
        receipt_id = ""
        receipt_error = ""
        try:
            try:
                receipt_id = _record_model_call(
                    receipt_connection,
                    job_id=benchmark_id,
                    model=model,
                    lane="x",
                    slot="benchmark",
                    gate="annotation_visual",
                    request_hash=hashlib.sha256(
                        (str(item["packet_hash"]) + "|" + model_id).encode()
                    ).hexdigest(),
                    source_packet_hash=str(item["packet_hash"]),
                    fragment_index=1,
                    fragment_count=1,
                    started=started,
                    completed_at=completed_at,
                    latency_ms=latency_ms,
                    usage=usage,
                    status=status,
                    failure_code=failure,
                )
            except Exception as exc:
                receipt_connection.rollback()
                receipt_error = f"{type(exc).__name__}: {exc}"[:240]
        finally:
            receipt_connection.close()
        cost, _ = _actual_cost(model, usage) if usage else (0.0, "no usage")
        reference_receipt = item["reference_receipt"]
        result = {
            "packet_type": item["sample_type"],
            "father_id": item["father_id"],
            "title": item["title"],
            "candidate_model": model_id,
            "reference_model": item["reference"].get("model") or reference_receipt.get("model"),
            "reference_cost_usd": float(reference_receipt.get("cost") or 0),
            "reference_latency_ms": int(reference_receipt.get("latency_ms") or 0),
            "status": status,
            "failure": failure,
            "input_tokens": int(usage.get("input_tokens") or 0),
            "output_tokens": int(usage.get("output_tokens") or 0),
            "total_tokens": int(usage.get("total_tokens") or 0),
            "latency_ms": latency_ms,
            "cost_usd": round(cost, 8),
            "receipt_id": receipt_id,
            "receipt_error": receipt_error,
            "packet_sha256": item["packet_hash"],
            "input_proof_sha256": item["input_proof"]["manifest_sha256"],
        }
        if envelope is not None:
            result.update(_score(item["packet"], item["reference"], envelope))
            quality_pass, quality_failures = _quality_gate(result)
            result["quality_gate_pass"] = quality_pass
            result["quality_gate_failures"] = quality_failures
            result["quality_per_dollar"] = (
                round(float(result["quality_score"]) / cost, 1) if cost > 0 else None
            )
            if include_envelopes:
                result["envelope"] = dict(envelope)
        return result

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = [
            pool.submit(call, item, model_id)
            for item in prepared
            for model_id in model_ids
        ]
        for future in as_completed(futures):
            result = future.result()
            results.append(result)
            print(json.dumps({
                "event": "benchmark_call_finished",
                "packet_type": result["packet_type"],
                "model": result["candidate_model"],
                "status": result["status"],
                "cost_usd": result["cost_usd"],
                "quality_score": result.get("quality_score"),
            }), flush=True)
    results.sort(key=lambda row: (str(row["packet_type"]), str(row["candidate_model"])))
    return {
        "benchmark_id": benchmark_id,
        "prompt_version": prompt_version,
        "temperature": 0.1,
        "same_schema": True,
        "same_packets": True,
        "common_max_output_tokens": common_max_tokens,
        "annotation_rows_written": 0,
        "projected_cost_usd": round(projected_cost, 8),
        "actual_cost_usd": round(sum(float(row["cost_usd"]) for row in results), 8),
        "input_proofs": [dict(item["input_proof"]) for item in prepared],
        "results": results,
    }


def _parse_sample(value: str) -> tuple[str, str]:
    label, separator, father_id = value.partition("=")
    if not separator or not label.strip() or not father_id.strip():
        raise argparse.ArgumentTypeError("sample must be LABEL=FATHER_UUID")
    return label.strip(), father_id.strip()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", action="append", required=True)
    parser.add_argument("--sample", action="append", type=_parse_sample, required=True)
    parser.add_argument("--budget-usd", type=float, default=0.05)
    parser.add_argument("--max-workers", type=int, default=2)
    parser.add_argument(
        "--raw-output",
        help="temporary full-result JSON; allowed only under /private/tmp or runtime/benchmarks",
    )
    args = parser.parse_args(argv)
    connection = psycopg2.connect(os.environ["SUITE_POSTGRES_DSN"])
    try:
        result = run_x_benchmark(
            connection,
            samples=args.sample,
            model_ids=args.model,
            suite_root=Path(os.environ.get("SUITE_ROOT") or ".").resolve(),
            budget_usd=max(0.0, args.budget_usd),
            max_workers=max(1, min(args.max_workers, len(args.model) * len(args.sample))),
            include_envelopes=bool(args.raw_output),
        )
    finally:
        connection.rollback()
        connection.close()
    if args.raw_output:
        raw_output = Path(args.raw_output).expanduser().resolve()
        runtime_root = (Path(os.environ.get("SUITE_ROOT") or ".").resolve() / "runtime" / "benchmarks")
        private_tmp = Path("/private/tmp").resolve()
        if not (raw_output.is_relative_to(runtime_root) or raw_output.is_relative_to(private_tmp)):
            raise AnnotationBenchmarkError("raw output must be under /private/tmp or runtime/benchmarks")
        raw_output.parent.mkdir(parents=True, exist_ok=True)
        temporary = raw_output.with_suffix(raw_output.suffix + ".tmp")
        temporary.write_text(json.dumps(result, ensure_ascii=False, default=str), encoding="utf-8")
        temporary.replace(raw_output)
    summary = {
        **result,
        "raw_output_written": bool(args.raw_output),
        "results": [
            {key: value for key, value in row.items() if key != "envelope"}
            for row in result["results"]
        ],
    }
    print(json.dumps(summary, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
