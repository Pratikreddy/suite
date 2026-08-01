"""Fail-closed UI contract validation and active registry reads."""

from __future__ import annotations

from typing import Any, Iterable


REQUIRED_ACTIVE_UI_KEYS = frozenset(
    {
        "nav.today",
        "nav.tools",
        "nav.signals",
        "nav.suite",
        "nav.enrichment",
        "nav.rag",
        "nav.live-map",
        "page.today",
        "panel.calendar-day",
        "page.tools",
        "page.signals",
        "page.suite",
        "page.enrichment",
        "page.rag",
        "page.live-map",
        "control.refresh",
        "control.api-health",
    }
)


class UiRegistryError(RuntimeError):
    pass


def _dict_cursor():
    try:
        from psycopg2.extras import RealDictCursor
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("psycopg2 is required for the UI registry") from exc
    return RealDictCursor


def active_ui_registry(connection: Any) -> dict[str, Any]:
    RealDictCursor = _dict_cursor()
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT logical_key, version, item_kind::text AS item_kind,
                   surface_key, parent_logical_key, label, route_id,
                   route_method, ui_path, sort_order, metadata
            FROM suite_ui_registry_current
            WHERE is_active
            ORDER BY sort_order, logical_key
            """
        )
        rows = [dict(row) for row in cursor.fetchall()]
        cursor.execute(
            """
            SELECT metadata ->> 'legacy_path' AS legacy_path
            FROM suite_ui_registry_current
            WHERE NOT is_active AND metadata ? 'legacy_path'
            ORDER BY logical_key
            """
        )
        denied_legacy_paths = [str(row["legacy_path"]) for row in cursor.fetchall()]
    connection.rollback()
    return {
        "schema_version": "suite-ui-registry-v1",
        "source": "servant:suite_ui_registry_versions",
        "rows": rows,
        "total": len(rows),
        "denied_legacy_paths": denied_legacy_paths,
    }


def validate_ui_registry(connection: Any, routes: Iterable[Any]) -> dict[str, int]:
    payload = active_ui_registry(connection)
    rows = payload["rows"]
    by_key = {str(row["logical_key"]): row for row in rows}
    missing = sorted(REQUIRED_ACTIVE_UI_KEYS - set(by_key))
    if missing:
        raise UiRegistryError(f"required active UI registry entries are missing: {', '.join(missing)}")
    route_contract = {
        (str(route.route_id), str(route.method)): str(route.path)
        for route in routes
    }
    for row in rows:
        route_id = str(row.get("route_id") or "")
        method = str(row.get("route_method") or "")
        if route_id and (route_id, method) not in route_contract:
            raise UiRegistryError(
                f"active UI entry {row['logical_key']} refers to an unregistered route"
            )
        if row["item_kind"] == "page" and not route_id:
            raise UiRegistryError(f"active page {row['logical_key']} has no registered route")
        if row["item_kind"] == "control" and not route_id:
            metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
            if metadata.get("local_only") is not True:
                raise UiRegistryError(
                    f"active control {row['logical_key']} has no registered route or local-only contract"
                )
    return {"active": len(rows), "required": len(REQUIRED_ACTIVE_UI_KEYS)}
