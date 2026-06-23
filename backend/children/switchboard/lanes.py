"""Switchboard child table lanes."""

from backend.children.shared import consumption_lane, source_lane

TABLE = "switchboard"

SPEC = {
    "table": TABLE,
    "label": "Switchboard",
    "parent_table": "palimpsest",
    "parent_kind": "task",
    "child_id_column": "switchboard_id",
    "default_row_type": "task",
    "row_types": ("task", "project", "service", "pull_bundle", "branch", "commit", "agent_assignment", "status_event"),
    "locks": ("task ledger source locked",),
    "source_lanes": [
        source_lane("switchboard_task_ledger", label="Task ledger", mechanism="simple_adapter", provider="tasks_completed_md", storage="tasks-completed.md sections -> switchboard rows", current_path="data/children/switchboard/source/local/tasks-completed.md", target_home="data/children/switchboard/source"),
    ],
    "consumption_lanes": [
        consumption_lane("task_ledger", label="Task ledger", consumer="tools_ui"),
        consumption_lane("status", label="Status", consumer="status_ui"),
        consumption_lane("palimpsest_timeline", label="Timeline", consumer="palimpsest"),
    ],
}
