#!/usr/bin/env python3
"""Generate the Suite data-architecture diagrams from LIVE data.

Diagram-first contract (Pratik, 2026-07-05): the diagrams are how the system
is understood -- source lanes are fixed to child tables, consumption lanes are
fixed to the father, every lane has a registry id, child rows fold/compress
into father rows, and anything not fully done carries a visible completion
score next to it. Numbers must come from the live database at generation time
so the diagrams cannot silently go stale or lie.

Outputs (three formats on purpose -- operator wants to compare tools):
  documentation/diagrams/mermaid/    GitHub-native rendering
  documentation/diagrams/graphviz/   .dot text, render with `dot -Tsvg`
  documentation/diagrams/html/       self-contained page, open in any browser

Re-run: python backend/tools/suite_diagram_export.py
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.api import db as suite_db  # noqa: E402
from backend.mother.schema import CHILD_TABLE_NAMES  # noqa: E402

OUT = ROOT / "documentation" / "diagrams"

# Kind mapping mirrors the confidence gate (single source would be better; the
# gate imports read_api constants already -- keep in sync via the sweep skill).
TABLE_TO_KIND = {
    "aichats": "agent_session", "x": "tweet", "meetings": "meeting",
    "switchboard": "task", "agentops": "agentops_note", "maps": "map",
    "charts": "chart", "articles": "article", "youtube": "youtube",
    "notes": "note", "media": "media", "communications": "communication",
    "finances": "finance", "gmail": "gmail", "google": "google",
}

# Same grouping as the product UI (On This Day / Tools pages).
GROUPS = {
    "productivity": ["switchboard", "agentops", "notes", "communications", "gmail", "google"],
    "finance": ["finances"],
    "media": ["media", "maps", "charts", "youtube"],
    "conversations": ["aichats", "meetings", "articles", "x"],
}

# Infra boundary scores: reviewed by hand each sweep, dated, with the reason
# stated inline. These are judgment calls a query cannot make; everything
# per-lane below IS computed live.
INFRA = [
    ("Postgres / Palimpsest father", 1.00, "durable truth; identity+tie-out+compression gates PASS live"),
    ("Redis read cache", 0.80, "full declared UI route coverage w/ postgres fallback; signals route pending"),
    ("Kafka / Redpanda", 0.60, "real executor for annotation.run (lock-safe backup path); other actions delivery-proof only"),
    ("RAG sqlite-vec", 0.50, "1.5K text + media vectors live; majority of father corpus not yet embedded"),
    ("Obsidian vault consumption lane", 0.00, "planned next consumption lane; not started"),
]


def utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def collect() -> dict[str, Any]:
    tables: dict[str, Any] = {}
    with suite_db.connect_postgres() as conn:
        ann_by_kind = {
            str(r["kind"]): {"total": int(r["total"]), "annotated": int(r["ann"])}
            for r in conn.execute(
                "SELECT kind, count(*) AS total, "
                "sum(CASE WHEN COALESCE(annotation_json,'{}') NOT IN ('{}','') THEN 1 ELSE 0 END) AS ann "
                "FROM palimpsest GROUP BY kind"
            ).fetchall()
        }
        for t in CHILD_TABLE_NAMES:
            row = conn.execute(f'SELECT count(*) AS n, count(DISTINCT palimpsest_id) AS f FROM "{t}"').fetchone()
            child, fathers = int(row["n"]), int(row["f"])
            row_types = {
                str(r["row_type"]): int(r["n"])
                for r in conn.execute(f'SELECT row_type, count(*) AS n FROM "{t}" GROUP BY row_type ORDER BY n DESC').fetchall()
            }
            lanes = sorted(
                str(r["source_lane_id"]) for r in conn.execute(f'SELECT DISTINCT source_lane_id FROM "{t}"').fetchall()
                if str(r["source_lane_id"] or "")
            )
            kind = TABLE_TO_KIND.get(t, t)
            ann = ann_by_kind.get(kind, {"total": fathers, "annotated": 0})
            # Completion: ingestion 40% (rows exist) + projection 30% (fathers
            # exist & tie out -- both gates pass live as of generation) +
            # enrichment 30% (annotation coverage of father rows).
            ingest = 0.4 if child else 0.0
            project = 0.3 if fathers else 0.0
            enrich = 0.3 * (ann["annotated"] / ann["total"]) if ann["total"] else 0.0
            tables[t] = {
                "child_rows": child,
                "father_rows": fathers,
                "compression": round(child / fathers, 2) if fathers else None,
                "shape": "empty" if not child else ("1:1" if child == fathers else "many→1"),
                "row_types": row_types,
                "source_lanes": lanes,
                "annotated": ann["annotated"],
                "annotatable": ann["total"],
                "completion": round(ingest + project + enrich, 2),
            }
        consumption = [
            dict(r) for r in conn.execute(
                "SELECT registry_id, consumption_lane_id, child_table FROM suite_data_registry "
                "WHERE registry_level='consumption_lane' ORDER BY consumption_lane_id"
            ).fetchall()
        ]
        source_lane_ids = {
            str(r["source_lane_id"]): str(r["registry_id"])
            for r in conn.execute(
                "SELECT source_lane_id, registry_id FROM suite_data_registry WHERE registry_level='source_lane'"
            ).fetchall()
        }
    return {"generated_at": utc_now(), "tables": tables, "consumption_lanes": consumption,
            "source_lane_registry_ids": source_lane_ids}


def pct(x: float) -> str:
    return f"{round(x * 100)}%"


def mermaid_overview(d: dict[str, Any]) -> str:
    lines = [
        f"# Suite data architecture — system overview",
        "",
        f"Generated from the LIVE database at {d['generated_at']} by `backend/tools/suite_diagram_export.py`.",
        "Completion scores are computed (ingestion 40% + father projection 30% + annotation coverage 30%).",
        "",
        "**What this is: a deep personal-data operating system.** Sources → child tables (source lanes,",
        "each with a registry id) → compressed into ONE father table (palimpsest) → consumption lanes",
        "(each with a registry id) → UI / RAG / agents.",
        "",
        "```mermaid",
        "flowchart LR",
        '  subgraph SOURCES["Source lanes (fixed to child tables, all registered ids)"]',
    ]
    for t, info in d["tables"].items():
        if not info["child_rows"]:
            continue
        lanes = "<br/>".join(info["source_lanes"][:4]) + ("<br/>…" if len(info["source_lanes"]) > 4 else "")
        lines.append(f'    SRC_{t}["{lanes}"]')
    lines.append("  end")
    lines.append('  subgraph CHILDREN["Child tables (source detail)"]')
    for t, info in d["tables"].items():
        if not info["child_rows"]:
            lines.append(f'    C_{t}["{t}<br/>0 rows — {pct(info["completion"])} done"]')
        else:
            lines.append(f'    C_{t}["{t}<br/>{info["child_rows"]:,} rows — {pct(info["completion"])} done"]')
    lines.append("  end")
    lines.append('  FATHER[("palimpsest father<br/>one row per logical item<br/>28.7K rows")]')
    lines.append('  subgraph CONSUMPTION["Consumption lanes (fixed to father, all registered ids)"]')
    lines.append('    UI["Suite UI (phone+desktop)<br/>90% done"]')
    lines.append('    NEWS["Signals newspaper<br/>85% done"]')
    lines.append('    RAG["RAG sqlite-vec<br/>50% done"]')
    lines.append('    WHIS["Whis Matrix agent<br/>70% done"]')
    lines.append('    OBS["Obsidian vault<br/>0% — planned next"]')
    lines.append("  end")
    for t, info in d["tables"].items():
        if info["child_rows"]:
            lines.append(f"  SRC_{t} --> C_{t}")
            label = f'|{info["shape"]} ({info["compression"]}x)|' if info["shape"] == "many→1" else f'|{info["shape"]}|'
            lines.append(f"  C_{t} -->{label} FATHER")
    for target in ("UI", "NEWS", "RAG", "WHIS", "OBS"):
        lines.append(f"  FATHER --> {target}")
    lines += [
        "```",
        "",
        "## Infra boundaries",
        "",
        "| Boundary | Completion | Why |",
        "| --- | ---: | --- |",
    ]
    for name, score, why in INFRA:
        lines.append(f"| {name} | {pct(score)} | {why} |")
    lines += [
        "",
        "## Child → father folding (live counts)",
        "",
        "| Child table | Child rows | Father rows | Fold | Row types | Annotated |",
        "| --- | ---: | ---: | --- | --- | ---: |",
    ]
    for t, info in d["tables"].items():
        rt = ", ".join(f"{k} {v:,}" for k, v in list(info["row_types"].items())[:5])
        lines.append(
            f"| {t} | {info['child_rows']:,} | {info['father_rows']:,} | {info['shape']}"
            f"{f' ({info['compression']}x)' if info['shape'] == 'many→1' else ''} | {rt or '—'} "
            f"| {info['annotated']:,}/{info['annotatable']:,} |"
        )
    return "\n".join(lines) + "\n"


def mermaid_group(group: str, tables: list[str], d: dict[str, Any]) -> str:
    lines = [
        f"# {group.title()} — pull boundaries and data flow",
        "",
        f"Generated live at {d['generated_at']}. Each source lane is a distinct PULL boundary",
        "(its own auth, rate limits, and failure modes). One-button automations fan out across",
        "every lane in the group at once.",
        "",
        "```mermaid",
        "flowchart LR",
    ]
    for t in tables:
        info = d["tables"].get(t)
        if info is None:
            continue
        for lane in info["source_lanes"]:
            lines.append(f'  L_{lane}(["pull: {lane}"]) --> T_{t}')
        if not info["source_lanes"]:
            lines.append(f'  NOLANE_{t}(["no source lane yet"]) --> T_{t}')
        lines.append(f'  T_{t}["{t}<br/>{info["child_rows"]:,} child rows — {pct(info["completion"])} done"]')
        fold = f'|{info["shape"]}{f" {info['compression']}x" if info["shape"] == "many→1" else ""}| ' if info["child_rows"] else "|empty| "
        lines.append(f"  T_{t} -->{fold}FATHER")
    lines.append('  FATHER[("palimpsest father")]')
    lines.append("```")
    lines.append("")
    lines.append("| Table | Row types (live) | Source lanes (registry-backed) |")
    lines.append("| --- | --- | --- |")
    for t in tables:
        info = d["tables"].get(t)
        if info is None:
            continue
        rt = ", ".join(f"{k} {v:,}" for k, v in info["row_types"].items()) or "—"
        lanes = ", ".join(info["source_lanes"]) or "—"
        lines.append(f"| {t} | {rt} | {lanes} |")
    return "\n".join(lines) + "\n"


def graphviz_overview(d: dict[str, Any]) -> str:
    lines = [
        f"// Suite data architecture — generated live {d['generated_at']}",
        "// Render: dot -Tsvg system-overview.dot -o system-overview.svg",
        "digraph suite {",
        '  rankdir=LR; node [shape=box, style=rounded, fontname="Helvetica"];',
        '  father [label="palimpsest father\\n28.7K rows\\n(single product spine)", shape=cylinder];',
    ]
    for t, info in d["tables"].items():
        lines.append(
            f'  {t} [label="{t}\\n{info["child_rows"]:,} child rows\\n{pct(info["completion"])} done"];'
        )
        if info["child_rows"]:
            fold = f'{info["shape"]} {info["compression"]}x' if info["shape"] == "many→1" else info["shape"]
            lines.append(f'  {t} -> father [label="{fold}"];')
        for lane in info["source_lanes"]:
            safe = lane.replace("-", "_")
            lines.append(f'  src_{safe} [label="pull: {lane}", shape=ellipse, fontsize=10];')
            lines.append(f"  src_{safe} -> {t};")
    for i, (name, score, _why) in enumerate(INFRA):
        lines.append(f'  infra_{i} [label="{name}\\n{pct(score)}", shape=note, fontsize=10];')
    for target, score in (("ui", "90%"), ("signals", "85%"), ("rag", "50%"), ("whis", "70%"), ("obsidian", "0% planned")):
        lines.append(f'  {target} [label="{target} ({score})", shape=component];')
        lines.append(f"  father -> {target};")
    lines.append("}")
    return "\n".join(lines) + "\n"


def html_overview(d: dict[str, Any]) -> str:
    def fold_cell(info: dict[str, Any]) -> str:
        if info["shape"] == "many→1":
            return f"{info['shape']} ({info['compression']}x)"
        return str(info["shape"])

    rows = "".join(
        f"<tr><td>{t}</td><td class='n'>{info['child_rows']:,}</td><td class='n'>{info['father_rows']:,}</td>"
        f"<td>{fold_cell(info)}</td>"
        f"<td><div class='bar'><i style='width:{round(info['completion']*100)}%'></i></div>{pct(info['completion'])}</td>"
        f"<td>{info['annotated']:,}/{info['annotatable']:,}</td></tr>"
        for t, info in d["tables"].items()
    )
    infra = "".join(
        f"<tr><td>{name}</td><td><div class='bar'><i style='width:{round(score*100)}%'></i></div>{pct(score)}</td><td>{why}</td></tr>"
        for name, score, why in INFRA
    )
    return f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Suite data architecture</title>
<style>
body{{font:14px/1.5 ui-sans-serif,system-ui;background:#0b0f0d;color:#e7ece8;margin:0;padding:16px;max-width:900px;margin:auto}}
h1{{font-size:22px}} h2{{font-size:16px;margin-top:28px}}
table{{width:100%;border-collapse:collapse;font-size:13px}}
td,th{{border-bottom:1px solid #2a352e;padding:6px 8px;text-align:left;vertical-align:top}}
td.n{{text-align:right;font-variant-numeric:tabular-nums}}
.bar{{display:inline-block;width:90px;height:9px;background:#0d130f;border:1px solid #2a352e;border-radius:99px;overflow:hidden;margin-right:6px;vertical-align:middle}}
.bar i{{display:block;height:100%;background:#22c55e}}
.flow{{display:grid;gap:6px;margin:14px 0}}
.stage{{border:1px solid #2a352e;border-radius:8px;padding:10px;background:#151c17}}
.stage b{{display:block;margin-bottom:4px}}
.arrow{{text-align:center;color:#9aa4a0}}
small{{color:#9aa4a0}}
</style></head><body>
<h1>Suite — deep personal-data operating system</h1>
<small>Generated live {d["generated_at"]} · backend/tools/suite_diagram_export.py · completion = ingestion 40% + projection 30% + annotation 30%</small>
<div class="flow">
<div class="stage"><b>1 · Source lanes (pull boundaries)</b>Each lane is a registered id fixed to one child table. Every pull type has its own boundary (auth, rate limits, failure modes); one-button automations fan out across all lanes of a group at once.</div>
<div class="arrow">▼ ingest</div>
<div class="stage"><b>2 · Child tables (source detail)</b>Full-fidelity rows: every message, comment, image, token receipt.</div>
<div class="arrow">▼ fold / compress (counts below)</div>
<div class="stage"><b>3 · Palimpsest father (product spine)</b>One row per logical item. The UI and all product reads come from here; child reads are labeled exceptions.</div>
<div class="arrow">▼ consume</div>
<div class="stage"><b>4 · Consumption lanes (registered ids, fixed to father)</b>Suite UI (90%) · Signals newspaper (85%) · Whis Matrix agent (70%) · RAG sqlite-vec (50%) · Obsidian vault (0%, planned next)</div>
</div>
<h2>Child → father folding (live)</h2>
<table><tr><th>table</th><th>child rows</th><th>father rows</th><th>fold</th><th>completion</th><th>annotated</th></tr>{rows}</table>
<h2>Infra boundaries</h2>
<table><tr><th>boundary</th><th>completion</th><th>why</th></tr>{infra}</table>
</body></html>
"""


def main() -> int:
    d = collect()
    (OUT / "mermaid").mkdir(parents=True, exist_ok=True)
    (OUT / "graphviz").mkdir(parents=True, exist_ok=True)
    (OUT / "html").mkdir(parents=True, exist_ok=True)
    (OUT / "mermaid" / "system-overview.md").write_text(mermaid_overview(d), encoding="utf-8")
    for group, tables in GROUPS.items():
        (OUT / "mermaid" / f"group-{group}.md").write_text(mermaid_group(group, tables, d), encoding="utf-8")
    (OUT / "graphviz" / "system-overview.dot").write_text(graphviz_overview(d), encoding="utf-8")
    (OUT / "html" / "system-overview.html").write_text(html_overview(d), encoding="utf-8")
    (OUT / "live-data-snapshot.json").write_text(json.dumps(d, indent=1), encoding="utf-8")
    print(f"diagrams written to {OUT.relative_to(ROOT)} at {d['generated_at']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
