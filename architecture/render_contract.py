#!/usr/bin/env python3
"""Render the human Suite architecture reference from the JSON authority."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONTRACT = ROOT / "architecture" / "suite-architecture.v1.json"
DEFAULT_OUTPUT = ROOT / "architecture" / "SUITE-ARCHITECTURE.md"


def _csv(values: list[str]) -> str:
    return ", ".join(f"`{value}`" for value in values)


def _yes_no(value: bool) -> str:
    return "yes" if value else "no"


def render_contract(contract: dict[str, Any]) -> str:
    authority = contract["authority"]
    stores = contract["stores"]
    lanes = contract["lanes"]["classes"]
    agent_ops = contract["agent_ops"]
    whis = contract["whis"]
    model_gate = contract["model_gate"]
    infra = contract["infrastructure"]
    consumers = contract["consumers"]

    lines = [
        "# Suite Architecture Contract",
        "",
        f"Contract: `{contract['contract_id']}` · `{contract['schema_version']}` · effective {contract['effective_date']}",
        "",
        "> This file is generated from `architecture/suite-architecture.v1.json`. It is a readable reference, not an independent authority. Do not edit it by hand.",
        "",
        "## The whole system in one line",
        "",
        "```text",
        "source lane -> typed Child detail -> Mother identity/rules -> Palimpsest Father -> consumption lane",
        "```",
        "",
        "A relationship lane links separate records without pretending they are the same record.",
        "",
        "## Authority and design evidence",
        "",
        "The current JSON contract is the executable encoding of the user-approved handwritten design. A newer explicit user correction wins over every file or implementation.",
        "",
        "| Evidence | Path | SHA-256 | Role |",
        "|---|---|---|---|",
    ]
    for source in authority["design_sources"]:
        lines.append(
            f"| `{source['id']}` | `{source['path']}` | `{source['sha256']}` | {source['role']} |"
        )

    lines.extend(
        [
            "",
            "## Permanent data roles",
            "",
            f"- **Postgres:** the only durable runtime truth (`{stores['durable_truth']['database']}`).",
            f"- **Mother:** `{stores['mother']['table']}` controls {_csv(stores['mother']['controls'])}.",
            f"- **Children:** `{stores['children']['kind']}` retain source-specific detail and admin evidence. They are not the normal product surface.",
            f"- **Father:** `{stores['father']['table']}` is the product, timeline, and search spine used by normal UI and consumption lanes.",
            "- **Child exception:** a direct Child read is allowed only when it is visibly labelled as admin or source detail.",
            "",
            "## Three different lane jobs",
            "",
            f"- **Source lanes** answer “{lanes['source']['question']}?” and bind to `{lanes['source']['binds_to']}`. Examples: {_csv(lanes['source']['examples'])}.",
            f"- **Consumption lanes** answer “{lanes['consumption']['question']}?” and read `{lanes['consumption']['reads_from']}`. Examples: {_csv(lanes['consumption']['examples'])}.",
            f"- **Relationship lanes** answer “{lanes['relationship']['question']}?” and connect records without identity merge. Examples: {_csv(lanes['relationship']['examples'])}.",
            "",
            "A source lane never turns into a consumption lane merely because the same feature has both an importer and a UI.",
            "",
            "## Agent Ops",
            "",
            f"Agent Ops is one Postgres table: `{agent_ops['table']}`. A permanent Agent Ops source folder is **{'allowed' if agent_ops['permanent_source_folder_allowed'] else 'not allowed'}**.",
            f"Any required files flow `{agent_ops['files']['direction']}` into `{agent_ops['files']['generated_root']}`. They are untracked, disposable, rebuildable, and never truth.",
            "",
            "## Whis",
            "",
            f"Whis is the assistant interface/persona, not a data table. The durable source/domain lane is `{whis['durable_source_lane']}`. Whis operates through {_csv(whis['capabilities'])}, reads Father-backed product truth, and writes only through controlled actions and the model gate.",
            "",
            "## Model output gate",
            "",
            "Model output is only a candidate until accepted. Normal product surfaces may use only the `accepted` state.",
            "",
            f"Every receipt requires: {_csv(model_gate['required_receipt_fields'])}.",
            "",
            "## Infrastructure boundaries",
            "",
            f"- **Redis:** `{infra['redis']['role']}`; rebuildable from Postgres/Palimpsest; direct Postgres fallback is mandatory.",
            f"- **Redpanda:** `{infra['redpanda']['role']}` on `{infra['redpanda']['topic']}`; it orders work but stores no product truth.",
            f"- **ClickHouse:** enabled: **{_yes_no(infra['clickhouse']['enabled'])}**. It may only become an analytical mirror after explicit user approval.",
            "",
            "## Approved generated consumption",
            "",
            f"- **pratikr.com public export:** reads `{consumers['pratikr_public_export']['reads_from']}` only, requires public approval and accepted trust, and permits raw Child export: **{_yes_no(consumers['pratikr_public_export']['raw_child_export_allowed'])}**.",
            f"- **Obsidian:** a generated read/export view using {_csv(consumers['obsidian']['reads_from'])}. Its generated vault is disposable and rebuildable from Postgres; user-authored notes must never be overwritten.",
            "",
            "## Forbidden shortcuts",
            "",
            "- A filesystem folder cannot replace the Agent Ops table.",
            "- Source, consumption, and relationship lanes cannot be collapsed into one direction.",
            "- Redis, Redpanda, ClickHouse, Whis, generated public files, and Obsidian cannot become durable product truth.",
            "- pratikr.com public output cannot read raw Child rows.",
            "- Unaccepted or unreceipted model output cannot become Father product text.",
            "",
            "Run `python3 architecture/validate_contract.py` to validate this reference and the machine contract.",
        ]
    )
    return "\n".join(lines) + "\n"


def load_contract(path: Path = DEFAULT_CONTRACT) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contract", type=Path, default=DEFAULT_CONTRACT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="write the generated Markdown reference")
    mode.add_argument("--check", action="store_true", help="fail if the generated reference is stale")
    args = parser.parse_args()

    rendered = render_contract(load_contract(args.contract))
    if args.check:
        if not args.output.exists() or args.output.read_text(encoding="utf-8") != rendered:
            print(f"STALE: {args.output}")
            return 1
        print(f"OK: {args.output}")
        return 0
    if args.write:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
        print(f"WROTE: {args.output}")
        return 0
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
