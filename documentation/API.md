# Suite v1.5 HTTP API

Base URL: `http://127.0.0.1:8790`

Most documented product/data endpoints are read-only `GET` endpoints served by
`runtime/services/suite_read_api.py`.

Suite v1.5 bootstraps `agent-ops/` and `documentation/` as install-time folders.
Agent Ops content files are created lazily by canonical editor writes, so read
endpoints must not require `agent-ops/AGENT_OPS.md` or sibling files to exist.
Requests use no body. `/` and `/status` return the HTML Suite Status page.
`/api/*` endpoints return JSON with `Content-Type:
application/json; charset=utf-8`. `OPTIONS` returns `204` for CORS preflight.
There are no sync, login, deploy, runner, or private-data upload endpoints in
this API. Current POST helpers are explicit local actions only, including
Annotation run/cancel and small local-open/config helpers listed below.

The Suite status page is served by the read API at `http://127.0.0.1:8790/`.
Switchboard is served by the read API at `/switchboard`; Palimpsest UI is served separately on port 8788. Product UIs do not own the full Suite lane table.

Live storage is selected by `runtime/suite-db.json`. The current live path is
`postgres://suite`. `suite-data-gate.json` remains the lane/port/control file.
JSON files are source/control material; read routes do not run source syncs or
database rebuilds.

## Annotation Surfaces

Annotation has two surfaces:

- JSON API under `/api/annotation/*` for controllers and tests.
- Backend-rendered HTML under `/annotation/*` for lightweight live monitoring
  and review without a custom JavaScript polling viewer.

Current rule: one model call annotates one canonical logical item. Evidence
such as comments, links, media, metrics, OCR, transcripts, and page snapshots
is nested/referenced in the packet; children are provenance/assets, not product
rows to annotate one by one.

HTML pages:

| Path | Method | Purpose |
|---|---|---|
| `/annotation/live?run_id=<run_id>` | GET | Live/stopped run summary, current/latest row, recent events, plain HTML refresh while active |
| `/annotation/review?type=<lane>&run_id=<run_id>&limit=200` | GET | Run-specific annotated rows, ordered by the run ledger row order |
| `/annotation/packet?run_id=<run_id>` | GET | Current/latest compact model packet for the run |
| `/annotation/failures?run_id=<run_id>` | GET | Row-level model/JSON failures for the run |
| `/annotation/cancel` | POST form | Plain HTML form cancel; requests stop after current item |

JSON endpoints:

| Path | Method | Purpose |
|---|---|---|
| `/api/annotation/overview` | GET | Lane counts, readiness, spend cap, wallet state |
| `/api/annotation/preview?type=<lane>` | GET | Prompt, input format, output envelope, sample output |
| `/api/annotation/packet-preview?type=<lane>` | GET | Real next packet preview plus preflight checks |
| `/api/annotation/rows?type=<lane>&run_id=<run_id>&limit=2000` | GET | Annotated row data; run-specific calls may return up to 2000 rows |
| `/api/annotation/run-status?run_id=<run_id>` | GET | Run ledger status, row ids, spend, failures, active/latest row |
| `/api/annotation/diagnostics` | GET | Storage/canonical diagnostics for logical rows and child evidence counts |
| `/api/annotation/run` | POST JSON | Start real-only annotation run; mock/dry-run writes are rejected |
| `/api/annotation/cancel` | POST JSON | Stop after current item |

Known current run proof:

| Run | Current truth |
|---|---|
| `ann-x-mqwyvll0-6d593a` | stopped by operator after current item |
| Written rows | 140 |
| Failed rows | 22 |
| Review endpoint | `/annotation/review?type=x&run_id=ann-x-mqwyvll0-6d593a&limit=200` |

Model response contract:

```json
{
  "confidence": 0.0,
  "gist": "",
  "type": "",
  "tags": [],
  "entities": [{"kind": "", "value": ""}],
  "safety": {"privacy": "", "nsfw": false, "flags": []},
  "fields": {}
}
```

The model request uses OpenRouter JSON object response format and the backend
also runs a small JSON repair/salvage pass before marking a row failed. Visual
lanes must extract visible text/OCR and structured chart/map/image details, not
only a generic gist.

## Common Fields

- `node_type`: node role, currently `manager`.
- `node_id`: local node id, for example `suite-v1.5-local-manager`.
- `privacy_default`: default exposure, currently `private`.
- `storage`: storage metadata, including the resolved `path`,
  `path_template`, and `suite_version`.
- `generated_at`: source generation timestamp when available.
- `freshness`: source/database freshness metadata.

Lane fields:

- `root_key`: root item key such as `switchboard`, `palimpsest`, or
  `agent_ops`.
- `lane_key`: lane key under the root.
- `state`: `live`, `partial`, or `hold`.
- `running`: `true` only when `state` is `live`.
- `exposure_state`: privacy/exposure state for the lane.
- `ui_visible`: whether the lane should be shown in Suite UI.
- `api_path`: lane detail path.
- `blocker`: text explaining why a non-live lane is blocked or partial.
- `make_running_action`: next documented action to make the lane live.
- `materialized_files`: source files used for the lane.
- `actions`: action ids with `live` or `hold` state.

Lane state semantics:

- `live` means status-visible and backed by the current read API path.
- `partial` means status-visible but not end-to-end live.
- `hold` means visible as held or blocked work.

Do not claim `partial` or `hold` lanes are end-to-end live.

## Status Codes

- `200`: success.
- `204`: `OPTIONS` preflight success.
- `404`: unknown path, unknown root, or unknown lane.

Invalid optional date/integer query values are ignored or defaulted by the
server rather than returned as `400`.

## GET / And /status

Body: none.

Returns the Suite Status HTML page. This page is intentionally separate from
the Switchboard page and contains:

- service uptime/status rows for read API, Switchboard route, and Palimpsest UI.
- code-line totals by product/layer; `sysdocs` is support documentation, not a
  fourth product.
- aggregate live/partial/hold lane counts.
- the full Suite lane table for all 23 root rows.
- links to JSON endpoints under `/api/*`.

Status codes: `200`.

Content type: `text/html; charset=utf-8`.

## GET /api/status

Body: none.

Returns the JSON form of the Suite Status page.

Core fields: `schema_version`, `generated_at`, `health`, `services`,
`uptime_window`, `code_lines`, `lane_totals`, `lane_summary`, `lanes`,
`bric_summary`, and `storage`.

Example:

```json
{
  "schema_version": "suite-status-v1",
  "generated_at": "2026-06-04T05:39:53.541147+00:00",
  "health": {
    "ok": true,
    "schema_version": "suite-node-read-api-v1",
    "node_type": "manager",
    "node_id": "suite-v1.5-local-manager",
    "privacy_default": "private",
    "storage": {
      "engine": "postgres",
      "path": "postgres://suite"
    }
  },
  "services": [
    {
      "service": "read-api",
      "port": 8790,
      "pid": 644,
      "alive": true,
      "listening": true,
      "uptime_seconds": 120,
      "uptime": "2m",
      "url": "http://127.0.0.1:8790/api/health"
    }
  ],
  "lane_totals": {
    "live": 2,
    "partial": 9,
    "hold": 12,
    "total": 23
  },
  "lane_summary": {
    "switchboard": {
      "live": 2,
      "partial": 2,
      "hold": 3,
      "total": 7
    }
  },
  "lanes": [
    {
      "root_label": "Switchboard",
      "root_key": "switchboard",
      "lane_key": "project_trees",
      "label": "Switchboard Project Trees",
      "state": "live",
      "running": true,
      "exposure_state": "private",
      "api_path": "/api/lanes/switchboard/project_trees",
      "blocker": "",
      "make_running_action": "Keep serving redacted project tree projection from Postgres."
    }
  ],
  "bric_summary": {
    "brick_count": 62,
    "registered_bric_count": 61,
    "branch_event_count": 1,
    "code_backed_bric_count": 61,
    "stale_count": 0
  },
  "code_lines": {
    "schema_version": "suite-code-lines-v1",
    "products": {
      "switchboard": {
        "backend": 5748,
        "frontend": 332,
        "total": 6080
      }
    }
  },
  "storage": {
    "engine": "postgres",
    "path": "postgres://suite"
  }
}
```

## GET /api/code-lines

Body: none.

Returns active code-line counts from the same Postgres backend used by the status
page. Counts exclude `archive/`, `runtime/`, `logs/`, `sysdocs/`, and
`documentation/`. `sysdocs` remains support documentation, not a product.

The response includes product totals and finer `lanes_by_product` buckets for
Switchboard, Palimpsest, Agent Ops, and Suite core runtime.

## GET /api/health

Body: none.

Returns node health, schema, privacy default, storage, and aggregate freshness.

Example:

```json
{
  "ok": true,
  "schema_version": "suite-node-read-api-v1",
  "node_type": "manager",
  "node_id": "suite-v1.5-local-manager",
  "privacy_default": "private",
  "storage": {
    "engine": "postgres",
    "path": "postgres://suite"
  },
  "freshness": {
    "status": "fresh",
    "data_gate": {
      "status": "fresh",
      "path": "suite-data-gate.json",
      "exists": true
    },
    "database": {
      "status": "fresh",
      "path": "postgres://suite",
      "exists": true
    }
  }
}
```

## GET /api/node

Body: none.

Returns node metadata, enabled surfaces, root item configuration from the data
gate, lane summary, storage, and freshness.

Core fields: `schema_version`, `node_type`, `node_id`, `mode`, `ports`,
`enabled_surfaces`, `privacy_default`, `storage`, `root_items`, `generated_at`,
`freshness`, `lane_summary`.

Example:

```json
{
  "schema_version": "suite-node-read-api-v1",
  "node_type": "manager",
  "node_id": "suite-v1.5-local-manager",
  "mode": "read_api",
  "ports": {
    "switchboard": 8790,
    "palimpsest_ui": 8788,
    "read_api": 8790
  },
  "enabled_surfaces": ["switchboard", "palimpsest", "agent_ops"],
  "privacy_default": "private",
  "storage": {
    "engine": "postgres",
    "path": "postgres://suite"
  },
  "root_items": {
    "switchboard": {
      "label": "Switchboard",
      "gate": "partial",
      "exposure_state": "private",
      "lanes": {
        "project_trees": {
          "label": "Switchboard Project Trees",
          "gate": "live",
          "materialized_files": ["switchboard/switchboard/evidence/project-tree-projection.json"]
        }
      }
    }
  },
  "lane_summary": {
    "switchboard": {
      "live": 2,
      "partial": 2,
      "hold": 3,
      "total": 7
    }
  }
}
```

## GET /api/suite-data-gate

Body: none.

Returns the same payload as `/api/node`. This route exists as a stable alias for
consumers that ask for the node data gate over HTTP.

Status codes: `200`.

## GET /api/lanes

Body: none.

Returns all lane rows grouped by root.

Core fields: `schema_version`, `node_type`, `node_id`, `privacy_default`,
`storage`, `roots`, `lane_summary`, `freshness`.

Example:

```json
{
  "schema_version": "suite-lane-status-v1",
  "node_type": "manager",
  "node_id": "suite-v1.5-local-manager",
  "privacy_default": "private",
  "storage": {
    "engine": "postgres",
    "path": "postgres://suite"
  },
  "roots": [
    {
      "root_key": "switchboard",
      "label": "Switchboard",
      "lanes": [
        {
          "root_key": "switchboard",
          "lane_key": "project_trees",
          "label": "Switchboard Project Trees",
          "state": "live",
          "running": true,
          "exposure_state": "private",
          "ui_visible": true,
          "api_path": "/api/lanes/switchboard/project_trees",
          "blocker": "",
          "make_running_action": "Keep serving redacted project tree projection from Postgres.",
          "materialized_files": ["switchboard/switchboard/evidence/project-tree-projection.json"],
          "actions": [
            {
              "action_id": "view_project_trees",
              "state": "live"
            }
          ],
          "freshness": {
            "status": "fresh",
            "path": "switchboard/switchboard/evidence/project-tree-projection.json",
            "exists": true
          }
        }
      ]
    }
  ],
  "lane_summary": {
    "switchboard": {
      "live": 2,
      "partial": 2,
      "hold": 3,
      "total": 7
    }
  }
}
```

## GET /api/lanes/{root_key}

Body: none.

Returns all lane rows for one root.

Path parameters:

- `root_key`: `switchboard`, `palimpsest`, or `agent_ops` in the current data
  gate.

Status codes:

- `200`: root found.
- `404`: unknown root.

Example:

```json
{
  "schema_version": "suite-lane-status-v1",
  "root_key": "switchboard",
  "lanes": [
    {
      "root_key": "switchboard",
      "lane_key": "brickboard",
      "label": "Switchboard Brickboard",
      "state": "live",
      "running": true,
      "api_path": "/api/lanes/switchboard/brickboard"
    }
  ],
  "summary": {
    "live": 2,
    "partial": 2,
    "hold": 3,
    "total": 7
  },
  "storage": {
    "engine": "postgres",
    "path": "postgres://suite"
  }
}
```

404 example:

```json
{
  "error": "unknown root",
  "root_key": "missing"
}
```

## GET /api/lanes/{root_key}/{lane_key}

Body: none.

Returns one lane row.

Path parameters:

- `root_key`: root item key.
- `lane_key`: lane key under that root.

Status codes:

- `200`: lane found.
- `404`: unknown lane.

Example:

```json
{
  "schema_version": "suite-lane-status-v1",
  "lane": {
    "root_key": "switchboard",
    "lane_key": "project_trees",
    "label": "Switchboard Project Trees",
    "original_row": "Switchboard Project Trees",
    "state": "live",
    "running": true,
    "exposure_state": "private",
    "ui_visible": true,
    "api_path": "/api/lanes/switchboard/project_trees",
    "blocker": "",
    "make_running_action": "Keep serving redacted project tree projection from Postgres.",
    "materialized_files": [
      "switchboard/switchboard/evidence/project-tree-projection.json",
      "documentation/imports/sample-switchboard-project-trees-import.json"
    ],
    "actions": [
      {
        "action_id": "view_project_trees",
        "state": "live"
      }
    ],
    "freshness": {
      "status": "fresh",
      "path": "switchboard/switchboard/evidence/project-tree-projection.json",
      "exists": true
    }
  },
  "storage": {
    "engine": "postgres",
    "path": "postgres://suite"
  }
}
```

404 example:

```json
{
  "error": "unknown lane",
  "root_key": "switchboard",
  "lane_key": "missing"
}
```

## GET /api/switchboard/companies

Body: none.

Returns the Switchboard project/company projection with node metadata and
freshness.

Core fields: common fields plus `schema_version`, `mode`, `policy`, `summary`,
`companies`, `task_activity`, `source_refs`, `freshness`.

Current response constants:

- `schema_version`: `switchboard-ui-project-projection-v1` retained as the
  legacy projection schema name even though Switchboard is now served at
  `/switchboard` on the read API.
- `mode`: `old_switchboard_redacted_projection`

Example:

```json
{
  "node_type": "manager",
  "node_id": "suite-v1.5-local-manager",
  "privacy_default": "private",
  "storage": {
    "engine": "postgres",
    "path": "postgres://suite"
  },
  "generated_at": "2026-06-03T20:52:00+05:30",
  "schema_version": "switchboard-ui-project-projection-v1",
  "mode": "old_switchboard_redacted_projection",
  "policy": {
    "raw_private_notes": "omitted"
  },
  "summary": {
    "company_count": 2,
    "project_count": 3
  },
  "companies": [
    {
      "company_id": "company:sample",
      "name": "sample-company",
      "favorite_tier": "primary",
      "counts": {
        "project_count": 2,
        "service_ref_count": 1
      },
      "projects": [
        {
          "project_id": "project:sample:demo",
          "name": "demo-project",
          "tags": ["sample"]
        }
      ]
    }
  ],
  "task_activity": {
    "recent_done_count": 4
  },
  "freshness": {
    "status": "fresh",
    "path": "switchboard/switchboard/evidence/project-tree-projection.json",
    "exists": true
  }
}
```

## GET /api/switchboard/task-ledger

Body: none.

Returns the Switchboard task ledger projection with node metadata and
row counts.

Core fields: common fields plus `schema_version`, `mode`, `row_count`, `rows`,
`sources`, `source_count`, and `unique_count`.

Current response constants:

- `schema_version`: `switchboard-task-ledger-projection-v1`
- `mode`: `read_only`

Example:

```json
{
  "node_type": "manager",
  "node_id": "suite-v1.5-local-manager",
  "privacy_default": "private",
  "storage": {
    "engine": "postgres",
    "path": "postgres://suite"
  },
  "schema_version": "switchboard-task-ledger-projection-v1",
  "mode": "read_only",
  "row_count": 101,
  "rows": [
    {
      "task_row_id": "switchboard_task_ledger:example",
      "title": "Example task",
      "source_path": "switchboard/switchboard/local/tasks-completed.md"
    }
  ]
}
```

`/api/switchboard/bric-board` is retired and returns `410` with replacement
`/api/switchboard/task-ledger`.

## POST /api/switchboard/company/add

Body: JSON object with `name` and optional `tier`.

Adds a user-created company row to
`switchboard/switchboard/evidence/project-tree-projection.json`. It does not
write Postgres product tables directly.

Status codes: `200`, `400`, or `409`.

## POST /api/switchboard/project/add

Body: JSON object with `company_id` and `name`.

Adds a user-created project under an existing company in
`switchboard/switchboard/evidence/project-tree-projection.json`. It does not
write Postgres product tables directly.

Status codes: `200`, `400`, `404`, or `409`.

## POST /api/palimpsest/actions/open-target

Body: JSON object with `target`.

Opens an HTTP(S) URL or local path with the host OS. This is a local operator
convenience action, not a data sync.

Status codes: `200` or `400`.

## GET /api/palimpsest/streams

Body: none.

Returns Palimpsest stream counts and whether a stream is date-addressable.

Core fields: common fields plus `streams` and `freshness`.

Example:

```json
{
  "node_type": "manager",
  "node_id": "suite-v1.5-local-manager",
  "privacy_default": "private",
  "storage": {
    "engine": "postgres",
    "path": "postgres://suite"
  },
  "generated_at": "2026-06-01T12:26:36+05:30",
  "streams": [
    {
      "key": "meeting",
      "plain_name": "Meetings",
      "count": 8,
      "dated": true
    },
    {
      "key": "x",
      "plain_name": "Posts (X)",
      "count": 7574,
      "dated": false
    },
    {
      "key": "rag",
      "plain_name": "RAG sources",
      "count": 12,
      "dated": false
    }
  ],
  "freshness": {
    "meetings": {
      "status": "fresh",
      "path": "documentation/sample-meetings.json",
      "exists": true
    },
    "source_refs": {
      "status": "fresh",
      "path": "documentation/sample-source-ref-index.json",
      "exists": true
    }
  }
}
```

## GET /api/palimpsest/source-refs

Body: none.

Returns the redacted Palimpsest source inventory. This is where non-dated
streams are visible: X archive counts, reservoir counts, RAG source counts,
timeline-record counts, Agent Ops refs, and Switchboard old-ledger refs.

The response intentionally does not return full local paths or raw row content.
It returns file names, counts, shape metadata, hashes, privacy state, transfer
status, notes, and next bric ids.

Core fields: common fields plus `summary`, `refs`, and `freshness`.

Example:

```json
{
  "node_type": "manager",
  "node_id": "suite-v1.5-local-manager",
  "privacy_default": "private",
  "storage": {
    "engine": "postgres",
    "path": "postgres://suite"
  },
  "generated_at": "2026-06-01T12:26:36+05:30",
  "summary": {
    "ref_count": 23,
    "by_system": {
      "palimpsest": 8,
      "switchboard": 9,
      "agent-ops": 6
    }
  },
  "refs": [
    {
      "category": "x-archive",
      "system": "palimpsest",
      "exists": true,
      "privacy": "private_default",
      "transfer_status": "safe-ref-indexed",
      "prompt_use_policy": "private_no_prompt",
      "raw_content_committed": false,
      "notes": "X/Twit archive JSONL; row-level raw payload not committed.",
      "next_bric": "suite-v1-p3-b11-x-twit-redacted-manifest-import",
      "line_count": 7574,
      "size_bytes": 7132019,
      "sha256": "sha256:c35bbbd15a4cfaaae801aaad6ed0812e6137570f12620163a45e53d25f3967ef",
      "shape": {
        "jsonl_rows": 7574
      },
      "local_ref_name": "intelligence_records.jsonl"
    }
  ],
  "freshness": {
    "status": "stale",
    "path": "documentation/2026-06-01-suite-v1-local-source-ref-index.json",
    "exists": true
  }
}
```

## GET /api/palimpsest/activities?from=YYYY-MM-DD&to=YYYY-MM-DD

Body: none.

Returns dated Palimpsest activities. Query parameters are optional.

Query parameters:

- `from`: inclusive ISO date filter.
- `to`: inclusive ISO date filter.

Core fields: common fields plus `activities` and `freshness`.

Example:

```json
{
  "node_type": "manager",
  "node_id": "suite-v1.5-local-manager",
  "privacy_default": "private",
  "storage": {
    "engine": "postgres",
    "path": "postgres://suite"
  },
  "generated_at": "2026-06-01T13:10:00+05:30",
  "activities": [
    {
      "date": "2026-05-25",
      "stream": "meeting",
      "title": "sample meeting title",
      "detail": "23 artifacts",
      "status": "transcript complete"
    }
  ],
  "freshness": {
    "status": "fresh",
    "path": "documentation/sample-meetings.json",
    "exists": true
  }
}
```

## GET /api/palimpsest/calendar?year=YYYY&month=M

Body: none.

Returns meeting counts by day for one calendar month. Query parameters are
optional; omitted or invalid values default to the server's current year/month.

Query parameters:

- `year`: integer year.
- `month`: integer month, 1 through 12.

Core fields: common fields plus `year`, `month`, `day_counts`, and
`freshness`.

Example:

```json
{
  "node_type": "manager",
  "node_id": "suite-v1.5-local-manager",
  "privacy_default": "private",
  "storage": {
    "engine": "postgres",
    "path": "postgres://suite"
  },
  "generated_at": "2026-06-01T13:10:00+05:30",
  "year": 2026,
  "month": 6,
  "day_counts": {
    "2026-06-01": {
      "meeting": 1
    }
  },
  "freshness": {
    "status": "fresh",
    "path": "documentation/sample-meetings.json",
    "exists": true
  }
}
```

## GET /api/palimpsest/tool/{meeting|x|switchboard|agentops|aichat}

Body: none.

Returns one Palimpsest tool summary. Valid tool keys are `meeting`, `x`,
`switchboard`, `agentops`, and `aichat`.

Path parameters:

- `tool`: one of `meeting`, `x`, `switchboard`, `agentops`, `aichat`.

Core fields: common fields plus `tool`, `plain_what`, `metrics`, `actions`, and
`freshness`.

Status codes:

- `200`: valid tool. The current implementation also returns `200` with
  `{ "error": "unknown tool" }` for an unknown tool key.

Example:

```json
{
  "node_type": "manager",
  "node_id": "suite-v1.5-local-manager",
  "privacy_default": "private",
  "storage": {
    "engine": "postgres",
    "path": "postgres://suite"
  },
  "generated_at": "2026-06-01T12:26:36+05:30",
  "tool": "meeting",
  "plain_what": "Screen-recorded meetings converted into redacted metadata, transcript refs, and artifact counts.",
  "metrics": [
    {
      "label": "Recordings",
      "value": 8
    },
    {
      "label": "Each",
      "value": "audio / transcript / shots"
    }
  ],
  "actions": [
    {
      "action_id": "scan_desktop",
      "state": "hold"
    },
    {
      "action_id": "record",
      "state": "hold"
    }
  ],
  "freshness": {
    "status": "fresh",
    "path": "documentation/sample-source-ref-index.json",
    "exists": true
  }
}
```

Unknown tool example:

```json
{
  "error": "unknown tool",
  "tool": "missing"
}
```

## GET /api/data/tables

Body: none.

Returns the product-table list from live storage. Current live storage is
Postgres and exposes 15 product tables: `suite_data_registry`, `palimpsest`,
and the 13 child tables.

Core fields: `schema_version`, `db`, `db_label`, `path`, `tables`, and
`relationship_hints`.

Status codes: `200`.

## GET /api/data/table?table=<table>&limit=N

Body: none.

Returns read-only rows for one allowed product table. This is a data browser
projection, not a write/sync route.

Allowed product tables:

- `suite_data_registry`
- `palimpsest`
- `aichats`
- `x`
- `meetings`
- `switchboard`
- `agentops`
- `maps`
- `charts`
- `articles`
- `youtube`
- `notes`
- `media`
- `communications`
- `finances`

Core fields: `schema_version`, `db`, `table`, `row_count`, `columns`, and
`rows`.

Status codes:

- `200`: table found.
- `404`: table is not part of the allowed data browser surface.

## GET /api/search/newspaper?limit=N

Body: none.

Returns the read-only newspaper/search projection from Palimpsest-backed data.
It reads from JSON/text columns on the live tables and does not depend on legacy
compatibility views.

Status codes: `200`.

## GET /api/palimpsest/observability

Body: none.

Returns read-only Palimpsest observability plus the latest source-lane health
snapshot when `runtime/observability/source_lanes.jsonl` exists.

Current source-lane field: `source_lane_health`.

Status codes: `200`.

## Unknown Path

Status code: `404`.

Example:

```json
{
  "error": "not found",
  "path": "/api/missing"
}
```
