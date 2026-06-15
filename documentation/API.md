# Suite v1.5 HTTP API

Base URL: `http://127.0.0.1:8790`

All endpoints are read-only `GET` endpoints served by `runtime/services/runtime/services/suite_read_api.py`.

Suite v1.5 bootstraps `agent-ops/` and `documentation/` as install-time folders.
Agent Ops content files are created lazily by canonical editor writes, so read
endpoints must not require `agent-ops/AGENT_OPS.md` or sibling files to exist.
Requests use no body. `/` and `/status` return the HTML Suite Status page.
`/api/*` endpoints return JSON with `Content-Type:
application/json; charset=utf-8`. `OPTIONS` returns `204` for CORS preflight.
There are no write, sync, mutate, login, deploy, runner, or private-data upload
endpoints in this API.

The Suite status page is served by the read API at `http://127.0.0.1:8790/`.
Switchboard and Palimpsest product UIs do not own the full Suite lane table.

The backing store path is resolved from `suite-data-gate.json`
`storage.path_template`; the current configured path is
`runtime/suite-v1.5.sqlite3`. JSON files are bootstrap/import source material.
The API rebuilds SQLite when the database is missing or stale.

## Common Fields

- `node_type`: node role, currently `manager`.
- `node_id`: local node id, for example `suite-v1.5-local-manager`.
- `privacy_default`: default exposure, currently `private`.
- `storage`: SQLite storage metadata, including the resolved `path`,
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
the Switchboard UI and contains:

- service uptime/status rows for read API, Switchboard UI, and Palimpsest UI.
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
      "engine": "sqlite",
      "path": "runtime/suite-v1.5.sqlite3"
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
      "make_running_action": "Keep serving redacted project tree projection from SQLite."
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
    "engine": "sqlite",
    "path": "runtime/suite-v1.5.sqlite3"
  }
}
```

## GET /api/code-lines

Body: none.

Returns active code-line counts from the same SQLite backend used by the status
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
    "engine": "sqlite",
    "path": "runtime/suite-v1.5.sqlite3"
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
      "path": "runtime/suite-v1.5.sqlite3",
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
    "switchboard_ui": 8787,
    "palimpsest_ui": 8788,
    "read_api": 8790
  },
  "enabled_surfaces": ["switchboard", "palimpsest", "agent_ops"],
  "privacy_default": "private",
  "storage": {
    "engine": "sqlite",
    "path": "runtime/suite-v1.5.sqlite3"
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
    "engine": "sqlite",
    "path": "runtime/suite-v1.5.sqlite3"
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
          "make_running_action": "Keep serving redacted project tree projection from SQLite.",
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
    "engine": "sqlite",
    "path": "runtime/suite-v1.5.sqlite3"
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
    "make_running_action": "Keep serving redacted project tree projection from SQLite.",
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
    "engine": "sqlite",
    "path": "runtime/suite-v1.5.sqlite3"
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

- `schema_version`: `switchboard-ui-project-projection-v1`
- `mode`: `old_switchboard_redacted_projection`

Example:

```json
{
  "node_type": "manager",
  "node_id": "suite-v1.5-local-manager",
  "privacy_default": "private",
  "storage": {
    "engine": "sqlite",
    "path": "runtime/suite-v1.5.sqlite3"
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

## GET /api/switchboard/bric-board

Body: none.

Returns the Switchboard Bric Board registry projection with node metadata and
freshness.

Core fields: common fields plus registry fields such as `schema_version`,
`summary`, `bricks`, `candidates`, `authority_contract`, `privacy`, `source`,
and `freshness`.

Current response constants:

- `schema_version`: `switchboard-brick-registry-v0`
- `source`: `switchboard/local/tasks-completed.md + git metadata`

Example:

```json
{
  "node_type": "manager",
  "node_id": "suite-v1.5-local-manager",
  "privacy_default": "private",
  "storage": {
    "engine": "sqlite",
    "path": "runtime/suite-v1.5.sqlite3"
  },
  "generated_at": "2026-06-01T19:00:34Z",
  "schema_version": "switchboard-brick-registry-v0",
  "summary": {
    "accepted_brick_count": 3,
    "candidate_count": 1
  },
  "bricks": [
    {
      "brick_id": "switchboard.sample",
      "family": "switchboard",
      "status": "accepted",
      "version": 1
    }
  ],
  "candidates": [],
  "privacy": {
    "raw_private_data": "omitted"
  },
  "freshness": {
    "status": "fresh",
    "path": "switchboard/switchboard/evidence/brick-registry.json",
    "exists": true
  }
}
```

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
    "engine": "sqlite",
    "path": "runtime/suite-v1.5.sqlite3"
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
    "engine": "sqlite",
    "path": "runtime/suite-v1.5.sqlite3"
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
    "engine": "sqlite",
    "path": "runtime/suite-v1.5.sqlite3"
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
    "engine": "sqlite",
    "path": "runtime/suite-v1.5.sqlite3"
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
    "engine": "sqlite",
    "path": "runtime/suite-v1.5.sqlite3"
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

## Unknown Path

Status code: `404`.

Example:

```json
{
  "error": "not found",
  "path": "/api/missing"
}
```
