"""Google child table lanes."""

from backend.children.google.contract import CONTRACT, TABLE

SPEC = {
    "table": TABLE,
    "label": CONTRACT["label"],
    "parent_table": CONTRACT["father"]["table"],
    "parent_kind": CONTRACT["father"]["kind"],
    "child_id_column": CONTRACT["child"]["id_column"],
    "default_row_type": CONTRACT["mother"]["default_row_type"],
    "row_types": tuple(CONTRACT["mother"]["row_type_order"]),
    "locks": tuple(CONTRACT["locks"]),
    "source_lanes": CONTRACT["mother"]["source_lanes"],
    "consumption_lanes": CONTRACT["mother"]["consumption_lanes"],
}
