"""Agent Ops child table lanes."""

from backend.children.shared import consumption_lane, source_lane

TABLE = "agentops"

SPEC = {
    "table": TABLE,
    "label": "Agent Ops",
    "parent_table": "palimpsest",
    "parent_kind": "agentops_note",
    "child_id_column": "agentops_id",
    "default_row_type": "note",
    "row_types": ("note", "mistake", "research", "instruction", "decision", "evidence", "approval", "timestamp"),
    "locks": ("Agent Ops chat/evidence history locked", "no deletion or relocation without explicit approval"),
    "source_lanes": [
        source_lane("canonical_editor", label="Canonical edits", mechanism="simple_adapter", provider="agent_ops", storage="canonical edit JSONL/markdown -> agentops rows", current_path="agent-ops/canonical-edits", target_home="data/children/agentops/canonical"),
        source_lane("reports", label="Reports", mechanism="simple_adapter", provider="agent_ops", storage="reports markdown -> agentops rows", current_path="agent-ops/reports", target_home="data/children/agentops/reports"),
        source_lane("proof", label="Proof logs", mechanism="simple_adapter", provider="agent_ops", storage="proof JSONL/markdown -> agentops rows", current_path="agent-ops/proof", target_home="data/children/agentops/proof"),
    ],
    "consumption_lanes": [
        consumption_lane("manager", label="Manager", consumer="agent_ops"),
        consumption_lane("evidence", label="Evidence", consumer="agent_ops"),
        consumption_lane("palimpsest_timeline", label="Timeline", consumer="palimpsest"),
    ],
}
