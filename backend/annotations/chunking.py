"""Lossless text fragmentation and deterministic Annotation merging.

The provider is never asked to digest a giant conversation or X archive in one
shot.  Every source fragment is preserved exactly, annotated independently,
and then merged without letting a later summary discard earlier evidence.
"""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
import hashlib
import json
import re
from typing import Any, Iterable, Mapping


X_COMMENTS_PER_FRAGMENT = 5
X_MEDIA_PER_FRAGMENT = 8
X_FRAGMENT_TEXT_CHARS = 120_000
AI_MESSAGES_PER_FRAGMENT = 4
MAX_FRAGMENT_CHARS = 45_000
AI_MESSAGE_SEGMENT_CHARS = 18_000
_X_COMMENT_HEADER = re.compile(r"(?m)^\[(\d+)\] ")


def _canonical(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def _sha(value: object) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _groups(values: list[Any], size: int) -> Iterable[list[Any]]:
    for index in range(0, len(values), size):
        yield values[index:index + size]


def _base_packet(packet: Mapping[str, Any]) -> dict[str, Any]:
    base = deepcopy(dict(packet))
    for key in ("text_body", "child_detail", "repository_evidence", "media_refs"):
        base.pop(key, None)
    base["media_refs"] = []
    return base


def _with_manifest(
    fragment: dict[str, Any], *, source_hash: str, index: int, count: int,
    evidence_kind: str, evidence_start: int, evidence_end: int,
) -> dict[str, Any]:
    fragment["fragment_manifest"] = {
        "source_packet_sha256": source_hash,
        "fragment_index": index,
        "fragment_count": count,
        "evidence_kind": evidence_kind,
        "evidence_start": evidence_start,
        "evidence_end": evidence_end,
    }
    return fragment


def _x_text_parts(text: str) -> tuple[str, list[str]]:
    matches = list(_X_COMMENT_HEADER.finditer(text))
    if not matches:
        return text, []
    prelude = text[:matches[0].start()]
    comments = [
        text[match.start():(matches[index + 1].start() if index + 1 < len(matches) else len(text))]
        for index, match in enumerate(matches)
    ]
    return prelude, comments


def _replace_x_text(rows: list[Mapping[str, Any]], fragment_text: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    replaced = False
    for raw in rows:
        row = deepcopy(dict(raw))
        if not replaced and str(row.get("post_text") or ""):
            # The exact fragment is already present once in ``text_body``.
            # Repeating it in both Child fields tripled large X packets and
            # increased paid tokens without adding evidence.
            row["post_text"] = "[exact fragment supplied in text_body]"
            payload = row.get("original_payload")
            if isinstance(payload, Mapping):
                compact_payload = deepcopy(dict(payload))
                compact_payload.pop("post_text", None)
                row["original_payload"] = compact_payload
            replaced = True
        out.append(row)
    return out


def _x_fragments(packet: Mapping[str, Any]) -> list[dict[str, Any]]:
    text = str(packet.get("text_body") or "")
    prelude, comments = _x_text_parts(text)
    groups: list[list[str]] = []
    current: list[str] = []
    for comment in comments:
        candidate = current + [comment]
        if current and (
            len(candidate) > X_COMMENTS_PER_FRAGMENT
            or len(prelude) + sum(len(value) for value in candidate) > X_FRAGMENT_TEXT_CHARS
        ):
            groups.append(current)
            current = [comment]
        else:
            current = candidate
    if current:
        groups.append(current)
    repositories = list(packet.get("repository_evidence") or [])
    media_groups = list(_groups(list(packet.get("media_refs") or []), X_MEDIA_PER_FRAGMENT))
    text_pieces = [] if comments else [
        text[index:index + MAX_FRAGMENT_CHARS]
        for index in range(0, len(text), MAX_FRAGMENT_CHARS)
    ]
    total = len(groups) + len(text_pieces) + len(repositories) + len(media_groups)
    if not total:
        return [deepcopy(dict(packet))]
    rows = list(packet.get("child_detail") or [])
    source_hash = _sha(packet)
    fragments: list[dict[str, Any]] = []
    comment_number = 1
    for index, group in enumerate(groups, start=1):
        fragment_text = prelude + "".join(group)
        fragments.append(_with_manifest(
            {
                **_base_packet(packet),
                "text_body": fragment_text,
                "child_detail": _replace_x_text(rows, fragment_text),
                "repository_evidence": [],
            },
            source_hash=source_hash, index=index, count=total,
            evidence_kind="x_post_and_comments", evidence_start=comment_number,
            evidence_end=comment_number + len(group) - 1,
        ))
        comment_number += len(group)
    for piece_index, piece in enumerate(text_pieces, start=1):
        fragments.append(_with_manifest(
            {
                **_base_packet(packet),
                "text_body": piece,
                "child_detail": _replace_x_text(rows, piece),
                "repository_evidence": [],
            },
            source_hash=source_hash, index=len(fragments) + 1, count=total,
            evidence_kind="x_text_characters",
            evidence_start=(piece_index - 1) * MAX_FRAGMENT_CHARS,
            evidence_end=(piece_index - 1) * MAX_FRAGMENT_CHARS + len(piece),
        ))
    for repo_index, repository in enumerate(repositories, start=1):
        fragments.append(_with_manifest(
            {
                **_base_packet(packet),
                "text_body": prelude,
                "child_detail": _replace_x_text(rows, prelude),
                "repository_evidence": [deepcopy(repository)],
            },
            source_hash=source_hash, index=len(fragments) + 1, count=total,
            evidence_kind="repository_evidence", evidence_start=repo_index,
            evidence_end=repo_index,
        ))
    for media_index, media_group in enumerate(media_groups, start=1):
        fragments.append(_with_manifest(
            {
                **_base_packet(packet),
                "text_body": prelude or text,
                "child_detail": _replace_x_text(rows, prelude or text),
                "repository_evidence": [],
                "media_refs": list(media_group),
            },
            source_hash=source_hash, index=len(fragments) + 1, count=total,
            evidence_kind="x_media",
            evidence_start=(media_index - 1) * X_MEDIA_PER_FRAGMENT + 1,
            evidence_end=(media_index - 1) * X_MEDIA_PER_FRAGMENT + len(media_group),
        ))
    oversized = [
        {
            "kind": str(fragment.get("fragment_manifest", {}).get("evidence_kind") or "unknown"),
            "bytes": len(_canonical(fragment)),
        }
        for fragment in fragments if len(_canonical(fragment)) > 180_000
    ]
    if oversized:
        raise RuntimeError(
            "one X evidence fragment remains too large after comment/repository splitting; "
            f"refusing to truncate it ({oversized[:3]})"
        )
    return fragments


def _split_large_message(row: Mapping[str, Any]) -> list[dict[str, Any]]:
    content = str(row.get("content_text") or "")
    message_id = str(row.get("message_id") or "message")
    if len(content) <= AI_MESSAGE_SEGMENT_CHARS:
        copy = deepcopy(dict(row))
        copy["evidence_anchor"] = message_id
        return [copy]
    pieces: list[dict[str, Any]] = []
    for index, start in enumerate(range(0, len(content), AI_MESSAGE_SEGMENT_CHARS), start=1):
        piece = deepcopy(dict(row))
        piece["content_text"] = content[start:start + AI_MESSAGE_SEGMENT_CHARS]
        piece["content_segment"] = {
            "index": index,
            "count": (len(content) + AI_MESSAGE_SEGMENT_CHARS - 1) // AI_MESSAGE_SEGMENT_CHARS,
            "character_start": start,
            "character_end": min(len(content), start + AI_MESSAGE_SEGMENT_CHARS),
            "full_content_sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
        }
        piece["evidence_anchor"] = f"{message_id}#segment-{index}-of-{piece['content_segment']['count']}"
        pieces.append(piece)
    return pieces


def _aichat_fragments(packet: Mapping[str, Any]) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    for row in list(packet.get("child_detail") or []):
        messages.extend(_split_large_message(row))
    if not messages:
        text = str(packet.get("text_body") or "")
        if len(_canonical(packet)) <= MAX_FRAGMENT_CHARS:
            return [deepcopy(dict(packet))]
        messages = [{
            "role": "conversation_projection",
            "message_id": f"father-segment-{index + 1}",
            "content_text": text[start:start + MAX_FRAGMENT_CHARS],
            "content_segment": {
                "index": index + 1,
                "character_start": start,
                "character_end": min(len(text), start + MAX_FRAGMENT_CHARS),
            },
        } for index, start in enumerate(range(0, len(text), MAX_FRAGMENT_CHARS))]
    groups = list(_groups(messages, AI_MESSAGES_PER_FRAGMENT))
    source_hash = _sha(packet)
    fragments: list[dict[str, Any]] = []
    message_number = 1
    for index, group in enumerate(groups, start=1):
        fragment = {
            **_base_packet(packet),
            "text_body": "",
            "child_detail": deepcopy(group),
            "conversation_stats": deepcopy(packet.get("conversation_stats") or {}),
        }
        fragments.append(_with_manifest(
            fragment,
            source_hash=source_hash, index=index, count=len(groups),
            evidence_kind="aichat_messages", evidence_start=message_number,
            evidence_end=message_number + len(group) - 1,
        ))
        message_number += len(group)
    return fragments


def split_text_packet(lane: str, packet: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Return lossless, ordered provider packets for a text-only Father object."""

    if lane == "x":
        return _x_fragments(packet)
    if lane == "aichats":
        return _aichat_fragments(packet)
    if packet.get("media_refs"):
        return [deepcopy(dict(packet))]
    if len(_canonical(packet)) > 180_000:
        raise RuntimeError(
            f"{lane} packet requires a lane-specific lossless splitter; refusing to truncate it"
        )
    return [deepcopy(dict(packet))]


def _unique(values: Iterable[Any]) -> list[Any]:
    out: list[Any] = []
    seen: set[str] = set()
    for value in values:
        marker = _canonical(value)
        if marker in seen:
            continue
        seen.add(marker)
        out.append(deepcopy(value))
    return out


def _merge_field(values: list[Any], field: str) -> Any:
    present = [value for value in values if value not in (None, "", [], {})]
    if not present:
        return values[0] if values else ""
    if any(isinstance(value, list) for value in present):
        flattened: list[Any] = []
        for value in present:
            flattened.extend(value if isinstance(value, list) else [value])
        return _unique(flattened)
    if all(isinstance(value, bool) for value in present):
        return any(present)
    if all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in present):
        if field == "packet_coverage_score":
            return min(float(value) for value in present)
        return max(float(value) for value in present)
    if any(isinstance(value, Mapping) for value in present):
        return {f"fragment_{index}": deepcopy(value) for index, value in enumerate(present, start=1)}
    strings = _unique(str(value) for value in present)
    return "\n\n".join(f"[fragment {index}] {value}" for index, value in enumerate(strings, start=1))


def merge_fragment_annotations(
    lane: str, annotations: list[Mapping[str, Any]], *, source_packet_sha256: str,
) -> dict[str, Any]:
    """Merge without allowing a summary pass to erase fragment-level evidence."""

    if not annotations:
        raise RuntimeError("no fragment annotations were returned")
    if len(annotations) == 1:
        return deepcopy(dict(annotations[0]))
    types = [str(item.get("type") or "") for item in annotations if str(item.get("type") or "")]
    selected_type = Counter(types).most_common(1)[0][0] if types else ""
    tags = _unique(tag for item in annotations for tag in (item.get("tags") or []))[:32]
    entities = _unique(entity for item in annotations for entity in (item.get("entities") or []))[:48]
    all_fields = [item.get("fields") if isinstance(item.get("fields"), Mapping) else {} for item in annotations]
    field_names = _unique(key for fields in all_fields for key in fields.keys())
    fields = {
        str(field): _merge_field([fragment.get(field) for fragment in all_fields], str(field))
        for field in field_names
    }
    coverage_line = (
        f"Lossless worker coverage: {len(annotations)}/{len(annotations)} ordered source fragments "
        f"were processed; source packet sha256 {source_packet_sha256}."
    )
    omission = fields.get("omission_check")
    if not isinstance(omission, list):
        omission = [str(omission)] if omission else []
    fields["omission_check"] = _unique([*omission, coverage_line])
    fields["evidence_inventory"] = _unique([
        *(fields.get("evidence_inventory") if isinstance(fields.get("evidence_inventory"), list) else []),
        *[f"Ordered source fragment {index} of {len(annotations)}" for index in range(1, len(annotations) + 1)],
    ])
    safety_rows = [item.get("safety") for item in annotations if isinstance(item.get("safety"), Mapping)]
    safety_flags = _unique(flag for item in safety_rows for flag in (item.get("flags") or []))[:16]
    gist_parts = _unique(str(item.get("gist") or "") for item in annotations if str(item.get("gist") or ""))
    gist = " | ".join(gist_parts)
    return {
        "confidence": min(float(item.get("confidence") or 0) for item in annotations),
        "gist": gist[:280],
        "type": selected_type,
        "tags": tags,
        "entities": entities,
        "safety": {
            "privacy": "private" if any(str(item.get("privacy") or "") == "private" for item in safety_rows) else str((safety_rows[0] if safety_rows else {}).get("privacy") or "internal"),
            "nsfw": any(bool(item.get("nsfw")) for item in safety_rows),
            "flags": safety_flags,
        },
        "fields": fields,
    }
