#!/usr/bin/env python3
"""Facet builder — one MD dossier per name/place/org/thing, pulled from annotations.

CEO contract (2026-07-03, see documentation/2026-07-03-english-compression-facets-plan.md):
every recurring name/place/animal/thing/topic gets its own MD file under
`data/father/facets/`, and all related annotated items get pulled into that file.
Custom topics are user-defined in `runtime/facets/topics.json` and always get a file.

Sources per annotated palimpsest row (annotation_json):
  - entities[]                    {kind, value}            (v1+ annotations)
  - fields.facet_candidates[]     "kind :: Name"           (v2.1 annotations)
  - tags[]                        topic facets              (only above --min-count)
  - custom topics                 matched on tags + gist + search_phrases + entity values

Full regeneration each run; deletes only files it generated (frontmatter marker).
CLI:  runtime/venv/bin/python backend/father/facets.py --write [--min-count 2] [--max-facets 500]
Dry-run (no --write) prints the summary only. Read-only against the database.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FACETS_DIR = ROOT / "data" / "father" / "facets"
TOPICS_PATH = ROOT / "runtime" / "facets" / "topics.json"
GENERATED_MARKER = "generated_by: backend/father/facets.py"
SLUG_RE = re.compile(r"[^a-z0-9]+")
FACET_CANDIDATE_RE = re.compile(r"^\s*([a-z_ -]{2,24})\s*::\s*(.+?)\s*$", re.I)

# entity kinds that map to facet kinds; unknown kinds pass through lowercased
KIND_ALIASES = {
    "organization": "org", "organisation": "org", "company": "org",
    "github_repo": "repo", "technology": "tech", "location": "place",
}


def slugify(value: str) -> str:
    return SLUG_RE.sub("-", value.strip().lower()).strip("-")[:80]


def clean_facet_name(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip())


def facet_key_ok(name: str) -> bool:
    if len(name) < 3 or len(name) > 60:
        return False
    if re.fullmatch(r"[\d\s.,%$+-]+", name):
        return False
    return True


def load_rows(conn) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT palimpsest_id, kind, happened_at, annotation_json FROM palimpsest "
        "WHERE annotation_json IS NOT NULL AND annotation_json NOT IN ('', '{}')",
    ).fetchall()
    out = []
    for row in rows:
        if isinstance(row, dict):
            data = dict(row)
        else:
            data = {"palimpsest_id": row[0], "kind": row[1], "happened_at": row[2], "annotation_json": row[3]}
        try:
            ann = json.loads(str(data.get("annotation_json") or "{}"))
        except (TypeError, json.JSONDecodeError):
            continue
        if not isinstance(ann, dict) or not ann:
            continue
        fields_raw = ann.get("fields")
        fields: dict[str, Any] = fields_raw if isinstance(fields_raw, dict) else {}
        out.append({
            "palimpsest_id": str(data.get("palimpsest_id") or ""),
            "lane_kind": str(data.get("kind") or "unknown"),
            "happened_at": str(data.get("happened_at") or "")[:10],
            "gist": str(ann.get("gist") or "").strip(),
            "confidence": ann.get("confidence") if isinstance(ann.get("confidence"), (int, float)) else None,
            "tags": [str(t) for t in ann.get("tags") or [] if isinstance(t, str)],
            "entities": [e for e in ann.get("entities") or [] if isinstance(e, dict)],
            "facet_candidates": [str(c) for c in fields.get("facet_candidates") or [] if isinstance(c, str)],
            "search_phrases": [str(s) for s in fields.get("search_phrases") or [] if isinstance(s, str)],
        })
    return out


def load_topics() -> list[dict[str, Any]]:
    try:
        payload = json.loads(TOPICS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    topics = payload.get("topics") if isinstance(payload, dict) else None
    out = []
    for topic in topics or []:
        if not isinstance(topic, dict):
            continue
        name = clean_facet_name(str(topic.get("name") or ""))
        include = [str(t).lower().strip() for t in topic.get("include") or [] if str(t or "").strip()]
        if name and include:
            out.append({"name": name, "slug": slugify(str(topic.get("slug") or name)), "include": include})
    return out


def collect_facets(rows: list[dict[str, Any]], *, min_count: int, max_facets: int) -> dict[str, dict[str, Any]]:
    """Returns slug -> {name, kinds, items:set-index list, sources}."""
    facets: dict[str, dict[str, Any]] = {}

    def add(name: str, kind: str, row_index: int, source: str) -> None:
        name = clean_facet_name(name)
        if not facet_key_ok(name):
            return
        slug = slugify(name)
        if not slug:
            return
        facet = facets.setdefault(slug, {"name": name, "kinds": Counter(), "items": {}, "sources": Counter()})
        facet["kinds"][kind or "topic"] += 1
        facet["sources"][source] += 1
        facet["items"][row_index] = True  # dict keeps insertion order, dedupes

    for index, row in enumerate(rows):
        for entity in row["entities"]:
            kind = KIND_ALIASES.get(str(entity.get("kind") or "").lower(), str(entity.get("kind") or "").lower())
            add(str(entity.get("value") or ""), kind or "entity", index, "entities")
        for candidate in row["facet_candidates"]:
            match = FACET_CANDIDATE_RE.match(candidate)
            if match:
                add(match.group(2), KIND_ALIASES.get(match.group(1).lower(), match.group(1).lower()), index, "facet_candidates")
            else:
                add(candidate, "topic", index, "facet_candidates")
        for tag in row["tags"]:
            add(tag, "topic", index, "tags")

    # tag-only facets are noisy: apply min_count; entity/candidate facets use min_count too,
    # but a facet passing on any source keeps everything it collected.
    kept = {slug: f for slug, f in facets.items() if len(f["items"]) >= max(1, min_count)}
    ranked = sorted(kept.items(), key=lambda kv: len(kv[1]["items"]), reverse=True)[: max(1, max_facets)]
    return dict(ranked)


def collect_custom_topics(rows: list[dict[str, Any]], topics: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for topic in topics:
        items: dict[int, bool] = {}
        for index, row in enumerate(rows):
            haystack = " ".join([
                " ".join(row["tags"]), row["gist"], " ".join(row["search_phrases"]),
                " ".join(str(e.get("value") or "") for e in row["entities"]),
            ]).lower()
            if any(term in haystack for term in topic["include"]):
                items[index] = True
        out[topic["slug"]] = {"name": topic["name"], "kinds": Counter({"custom-topic": len(items)}),
                              "items": items, "sources": Counter({"custom_topic": len(items)}),
                              "include": topic["include"]}
    return out


def related_facets(slug: str, facets: dict[str, dict[str, Any]], limit: int = 10) -> list[tuple[str, int]]:
    mine = set(facets[slug]["items"].keys())
    scores = []
    for other_slug, other in facets.items():
        if other_slug == slug:
            continue
        overlap = len(mine & set(other["items"].keys()))
        if overlap:
            scores.append((other_slug, overlap))
    scores.sort(key=lambda kv: kv[1], reverse=True)
    return scores[:limit]


def render_facet_md(slug: str, facet: dict[str, Any], rows: list[dict[str, Any]],
                    facets_for_related: dict[str, dict[str, Any]], now: str) -> str:
    items = [rows[i] for i in facet["items"].keys()]
    items.sort(key=lambda r: r["happened_at"], reverse=True)
    by_lane: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        by_lane[item["lane_kind"]].append(item)
    kinds = [k for k, _ in facet["kinds"].most_common()]
    lines = [
        "---",
        f"facet: {facet['name']}",
        f"slug: {slug}",
        f"kinds: [{', '.join(kinds)}]",
        f"total_items: {len(items)}",
        f"lanes: {{{', '.join(f'{lane}: {len(lst)}' for lane, lst in sorted(by_lane.items()))}}}",
        f"updated_at: {now}",
        GENERATED_MARKER,
        "---",
        "",
        f"# {facet['name']}",
        "",
    ]
    if facet.get("include"):
        lines += [f"Custom topic. Match terms: {', '.join(facet['include'])}", ""]
    for lane, lst in sorted(by_lane.items(), key=lambda kv: len(kv[1]), reverse=True):
        lines.append(f"## {lane} ({len(lst)})")
        for item in lst[:200]:
            confidence = f" · conf {item['confidence']:.2f}" if isinstance(item["confidence"], (int, float)) else ""
            gist = item["gist"][:220] or "(no gist)"
            lines.append(f"- {item['happened_at'] or '????-??-??'} — {gist} — `{item['palimpsest_id']}`{confidence}")
        if len(lst) > 200:
            lines.append(f"- … {len(lst) - 200} more (query palimpsest for the rest)")
        lines.append("")
    related = related_facets(slug, facets_for_related)
    if related:
        lines.append("## Related facets")
        for other_slug, overlap in related:
            lines.append(f"- [[{other_slug}]] ({overlap} shared items)")
        lines.append("")
    return "\n".join(lines)


def write_output(facets: dict[str, dict[str, Any]], rows: list[dict[str, Any]], *, write: bool) -> dict[str, Any]:
    now = datetime.now(UTC).replace(microsecond=0).isoformat()
    index_entries = []
    for slug, facet in facets.items():
        index_entries.append({
            "slug": slug, "name": facet["name"],
            "kinds": [k for k, _ in facet["kinds"].most_common()],
            "total_items": len(facet["items"]),
            "sources": dict(facet["sources"]),
        })
    summary = {"facet_count": len(facets), "annotated_rows_scanned": len(rows),
               "output_dir": str(FACETS_DIR), "written": write}
    if not write:
        summary["top_20"] = [(e["slug"], e["total_items"]) for e in index_entries[:20]]
        return summary

    FACETS_DIR.mkdir(parents=True, exist_ok=True)
    # remove stale generated files
    removed = 0
    keep = {f"{slug}.md" for slug in facets} | {"INDEX.md"}
    for path in FACETS_DIR.glob("*.md"):
        if path.name not in keep and GENERATED_MARKER in path.read_text(encoding="utf-8", errors="replace"):
            path.unlink()
            removed += 1
    for slug, facet in facets.items():
        (FACETS_DIR / f"{slug}.md").write_text(render_facet_md(slug, facet, rows, facets, now), encoding="utf-8")
    index_lines = ["---", f"updated_at: {now}", f"facet_count: {len(facets)}", GENERATED_MARKER, "---", "",
                   "# Facet index", ""]
    for entry in index_entries:
        index_lines.append(f"- [[{entry['slug']}]] — {entry['name']} · {entry['total_items']} items · {', '.join(entry['kinds'][:3])}")
    (FACETS_DIR / "INDEX.md").write_text("\n".join(index_lines) + "\n", encoding="utf-8")
    (FACETS_DIR / "facets-index.json").write_text(
        json.dumps({"updated_at": now, "facets": index_entries}, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
    )
    summary["files_written"] = len(facets) + 2
    summary["stale_removed"] = removed
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Write MD files (default: dry-run summary).")
    parser.add_argument("--min-count", type=int, default=2, help="Minimum items for an automatic facet (custom topics always written).")
    parser.add_argument("--max-facets", type=int, default=500, help="Cap on automatic facets, by item count.")
    args = parser.parse_args(argv)

    from backend.api import db as suite_db
    if suite_db.is_postgres():
        conn = suite_db.connect_postgres()
    else:
        import sqlite3
        from backend.api.read_api import database_path
        conn = sqlite3.connect(database_path())
    try:
        rows = load_rows(conn)
    finally:
        try:
            conn.close()
        except Exception:
            pass

    facets = collect_facets(rows, min_count=args.min_count, max_facets=args.max_facets)
    for slug, topic_facet in collect_custom_topics(rows, load_topics()).items():
        facets[slug] = topic_facet  # custom topics always included, override collisions
    summary = write_output(facets, rows, write=args.write)
    print(json.dumps(summary, ensure_ascii=False, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
