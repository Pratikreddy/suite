"""Father/palimpsest read contract.

The father does not own child-specific parsing. It asks the mother registry
which children exist, then joins children through palimpsest_id.
"""

from __future__ import annotations

from backend.children.shared import all_child_specs

PARENT_TABLE = "palimpsest"
PARENT_ID = "palimpsest_id"


def father_contract() -> dict:
    return {
        "parent_table": PARENT_TABLE,
        "parent_id": PARENT_ID,
        "rule": "Every child row joins through palimpsest_id; children do not invent parent IDs outside the sync manager.",
        "children": [
            {
                "table": spec["table"],
                "child_id_column": spec["child_id_column"],
                "parent_kind": spec["parent_kind"],
                "default_row_type": spec["default_row_type"],
            }
            for spec in all_child_specs()
        ],
    }
