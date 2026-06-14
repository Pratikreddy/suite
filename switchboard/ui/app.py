"""Switchboard UI — single file.

Companies/projects/servers read from the Suite v1 redacted projection generated
from old Switchboard manifests. Bric Board reads only live Suite v1 brics.
Sync/Pull remain held until approved local runner lanes are live.

Run: /Users/p/Desktop/suite/runtime/venv/bin/python -m streamlit run switchboard/ui/app.py --server.port 8787
"""

import json
from html import escape
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.request import urlopen

import streamlit as st

# ============================ ONE control block ============================
DATA_MODE = "suite-v1-projection"
SUITE_ROOT = Path(__file__).resolve().parents[2]
SWITCHBOARD_ROOT = Path(__file__).resolve().parents[1]
DATA_GATE = SUITE_ROOT / "suite-data-gate.json"
PROJECTION = SWITCHBOARD_ROOT / "switchboard" / "evidence" / "project-tree-projection.json"
BRIC_REGISTRY = SWITCHBOARD_ROOT / "switchboard" / "evidence" / "brick-registry.json"
GREEN, YELLOW = "#22c55e", "#eab308"
CARD_H = 184
API_TIMEOUT_SEC = 8

st.set_page_config(page_title="Switchboard", page_icon="🔀", layout="wide",
                   initial_sidebar_state="collapsed")


# ============================ data: suite v1 projection ============================
def _load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


def load_data_gate():
    return _load(DATA_GATE, {
        "privacy_default": "private",
        "rules": {"ui_mutations_allowed": False, "remote_runner_actions_allowed": False},
        "root_items": {"switchboard": {"gate": "hold", "lanes": {}}},
    })


def api_get(path, default):
    port = load_data_gate().get("ports", {}).get("read_api")
    if not port:
        return default
    try:
        with urlopen(f"http://127.0.0.1:{port}{path}", timeout=API_TIMEOUT_SEC) as response:
            return json.load(response)
    except Exception:
        return default


def data_gate():
    return st.session_state.get("data_gate") or load_data_gate()


def gate_item(item_id):
    return data_gate().get("root_items", {}).get(item_id, {})


def gate_lane(item_id, lane_id):
    return gate_item(item_id).get("lanes", {}).get(lane_id, {})


def lane_is_live(item_id, lane_id):
    return gate_lane(item_id, lane_id).get("gate") == "live"


def ui_mutations_enabled():
    return bool(data_gate().get("rules", {}).get("ui_mutations_allowed"))


def server_dot(srv):
    """(.NN label, vpn?) for a server, never exposing the host."""
    return srv.get("display_label", "?"), bool(srv.get("vpn_required"))


def load_projection_data():
    payload = api_get(
        "/api/switchboard/companies",
        _load(PROJECTION, {"companies": [], "task_activity": {"global": {"total": 0}}}),
    )
    companies = []
    servers = {}
    for w in payload.get("companies", []):
        for srv in w.get("server_refs", []):
            servers[srv["server_id"]] = srv
        companies.append({
            "id": w["company_id"], "name": w["name"], "tier": w.get("favorite_tier", "none"),
            "status": w.get("status", "active"),
            "server_ids": [s["server_id"] for s in w.get("server_refs", [])],
            "services": [
                {"id": p["project_id"], "name": p["name"], "tier": "none",
                 "source_kind": p.get("source_kind"), "service_ids": p.get("service_ids", [])}
                for p in w.get("projects", [])
            ] + [
                {"id": p["project_id"], "name": p["name"], "tier": "none",
                 "source_kind": p.get("source_kind"), "service_ids": [p.get("service_id")]}
                for p in w.get("service_only_refs", [])
            ],
        })
    return companies, servers, payload


def primary_remote(company, servers):
    for sid in company["server_ids"]:
        s = servers.get(sid, {})
        if s.get("display_label") != "local":
            return s
    return servers.get(company["server_ids"][0]) if company["server_ids"] else {}


# ============================ data: live bric registry ============================
def registry():
    return api_get("/api/switchboard/bric-board", _load(BRIC_REGISTRY, {"summary": {}, "bricks": []}))


def code_lines():
    return api_get("/api/code-lines", {"lanes_by_product": {"switchboard": {}}})


def task_ledger():
    return api_get("/api/switchboard/task-ledger", {"row_count": 0, "unique_count": 0, "source_count": 0, "sources": [], "rows": []})


def _lane_plain_english(lane_key):
    return {
        "pull_bundles": "Tracks imported/pulled bundles; mutation stays gated.",
        "project_trees": "Shows companies, projects, services, and safe server labels.",
        "brickboard": "Shows implementation bricks, statuses, and next actions.",
        "hooks_record": "Stores safe hook metadata and references.",
        "hooks_ingest": "Future hook ingest path; raw prompts stay held.",
        "canonical_editor": "Shared canonical edit/status surface.",
        "git_backbone": "Git contracts and preflight status; real mutation is human-gated.",
    }.get(lane_key, "Switchboard feature row.")


def bric_daily_counts():
    c = Counter()
    for b in registry().get("bricks", []):
        ts = b.get("source_task_timestamp") or b.get("date_created")
        try:
            c[datetime.fromisoformat(ts).date()] += 1
        except (TypeError, ValueError):
            pass
    return dict(c)


# ============================ render helpers ============================
def css():
    st.markdown(
        """
        <style>
          .pill{display:inline-block;padding:1px 9px;border-radius:999px;font-size:11px;
                font-weight:600;vertical-align:middle;margin-left:4px;}
          .chip{display:inline-block;padding:1px 8px;border-radius:6px;font-size:11px;
                border:1px solid #2a2f3a;margin-right:5px;color:#cbd5e1;}
          .chip.dot{font-family:ui-monospace,monospace;color:#9aa4b2;}
          .switchboard-title a{color:inherit;text-decoration:none;}
          .switchboard-title a:hover{text-decoration:underline;text-decoration-thickness:1px;}
          [data-testid="stVerticalBlockBorderWrapper"]{border-radius:12px;}
          .hm{display:flex;gap:3px;} .hm .wk{display:flex;flex-direction:column;gap:3px;}
          .hm .cell{width:13px;height:13px;border-radius:3px;}
          .ledger-list{display:grid;gap:10px;margin-top:10px;}
          .ledger-card{border:1px solid #2a2f3a;border-radius:8px;background:#0f1117;}
          .ledger-card summary{list-style:none;cursor:pointer;padding:12px 14px;display:flex;
                gap:10px;align-items:flex-start;justify-content:space-between;}
          .ledger-card summary::-webkit-details-marker{display:none;}
          .ledger-card .ledger-main{min-width:0;}
          .ledger-card .ledger-title{font-weight:700;color:#f8fafc;line-height:1.25;}
          .ledger-card .ledger-meta{color:#9aa4b2;font-size:12px;margin-top:6px;display:flex;
                flex-wrap:wrap;gap:6px;}
          .ledger-badge{display:inline-flex;align-items:center;height:23px;border-radius:7px;
                border:1px solid #344050;padding:0 8px;font-size:11px;font-weight:750;}
          .ledger-badge.service{color:#22c55e;border-color:#15803d;background:rgba(34,197,94,.12);}
          .ledger-badge.agent{color:#38bdf8;border-color:#0369a1;background:rgba(56,189,248,.12);}
          .ledger-badge.tool{color:#a78bfa;border-color:#6d28d9;background:rgba(167,139,250,.12);}
          .ledger-badge.task{color:#fbbf24;border-color:#b45309;background:rgba(251,191,36,.12);}
          .ledger-badge.tag{color:#f472b6;border-color:#be185d;background:rgba(244,114,182,.12);}
          .ledger-badge.time{color:#cbd5e1;border-color:#475569;background:rgba(148,163,184,.10);}
          .ledger-card .ledger-open{color:#9aa4b2;font-size:18px;line-height:1;}
          .ledger-card[open] .ledger-open{transform:rotate(90deg);}
          .ledger-body{border-top:1px solid #202633;padding:12px 14px 14px;color:#d8dee9;}
          .ledger-label{font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:#9aa4b2;
                font-weight:700;margin-top:8px;margin-bottom:4px;}
          .ledger-body p{margin:0 0 8px 0;line-height:1.45;}
          .ledger-paths{font-family:ui-monospace,Menlo,monospace;font-size:12px;white-space:pre-wrap;
                color:#cbd5e1;background:#090b10;border:1px solid #202633;border-radius:6px;padding:8px;}
        </style>
        """,
        unsafe_allow_html=True,
    )


def pill(text, color):
    return (f'<span class="pill" style="background:{color}22;color:{color};'
            f'border:1px solid {color}55;">{text}</span>')


def tier_pill(tier):
    return pill("Primary", GREEN) if tier == "primary" else pill("Secondary", YELLOW)


def chip(text, color=None, mono=False):
    style = f"border-color:{color}77;color:{color};" if color else ""
    cls = "chip dot" if mono else "chip"
    return f'<span class="{cls}" style="{style}">{text}</span>'


def human_datetime(value):
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        if len(text) == 10 and text[4] == "-" and text[7] == "-":
            return datetime.fromisoformat(text).strftime("%d/%m/%y")
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text
    if parsed.tzinfo:
        parsed = parsed.astimezone()
    return parsed.strftime("%d/%m/%y %I:%M %p")


def ledger_badge(text, kind):
    return f'<span class="ledger-badge {kind}">{escape(str(text))}</span>'


def heatmap(counts, weeks=18):
    today = date.today()
    start = today - timedelta(days=today.weekday()) - timedelta(weeks=weeks - 1)
    mx = max(counts.values(), default=0)

    def col(n):
        if n <= 0:
            return "#1b1f27"
        if mx <= 1 or n / mx > 0.66:
            return GREEN
        return YELLOW if n / mx > 0.33 else "#0e4429"

    html = ['<div class="hm">']
    for w in range(weeks):
        html.append('<div class="wk">')
        for d in range(7):
            day = start + timedelta(weeks=w, days=d)
            n = counts.get(day, 0)
            html.append(f'<div class="cell" title="{human_datetime(day.isoformat())}: {n} task(s)" '
                        f'style="background:{col(n)};"></div>')
        html.append("</div>")
    html.append("</div>")
    st.markdown("".join(html), unsafe_allow_html=True)


# ============================ session + routing ============================
if "companies" not in st.session_state:
    comps, servers, projection = load_projection_data()
    st.session_state.data_gate = load_data_gate()
    st.session_state.companies = comps
    st.session_state.servers = servers
    st.session_state.projection = projection
st.session_state.setdefault("synced", set())
css()


def find_company(cid):
    return next((c for c in st.session_state.companies if c["id"] == cid), None)


def goto(view, company=None, project=None):
    p = {"view": view}
    if company:
        p["company"] = company
    if project:
        p["project"] = project
    st.query_params.from_dict(p)
    st.rerun()


def gate_pills(item_id):
    mode = data_gate().get("privacy_default", "private").replace("_", " ").title()
    state = gate_item(item_id).get("gate", "hold").replace("_", " ").title()
    state_color = GREEN if state == "Live" else YELLOW
    return pill(mode, GREEN) + pill(state, state_color)


def top_bar(crumb=None):
    left, right = st.columns([0.74, 0.26])
    with left:
        st.markdown(
            '<div class="switchboard-title"><h2><a href="?view=explain">🔀 Switchboard</a> '
            + gate_pills("switchboard")
            + "</h2></div>",
            unsafe_allow_html=True,
        )
        if crumb:
            st.caption(crumb)
    with right:
        st.write("")
        if st.button("🧱 Bric Board", width="stretch"):
            goto("bric")


def _task_text(row):
    parts = [
        row.get("service_id", ""),
        row.get("project_root", ""),
        row.get("source_path", ""),
        row.get("title", ""),
        row.get("summary", ""),
        " ".join(row.get("changed_paths", []) or []),
    ]
    return " ".join(str(part).lower() for part in parts if part)


def _match_task(row, needles):
    text = _task_text(row)
    return any(needle and needle.lower() in text for needle in needles)


def _ledger_rows_for(scope_item=None, project_item=None):
    rows = task_ledger().get("rows", [])
    if project_item:
        needles = [project_item.get("id", ""), project_item.get("name", "")]
        return [row for row in rows if _match_task(row, needles)]
    if scope_item:
        needles = [scope_item.get("id", ""), scope_item.get("name", "")]
        for service in scope_item.get("services", []):
            needles.extend([service.get("id", ""), service.get("name", "")])
        return [row for row in rows if _match_task(row, needles)]
    return rows


def task_ledger_rows(rows):
    cards = []
    for idx, row in enumerate(rows[:25]):
        title = row.get("title") or "Untitled task"
        timestamp = row.get("timestamp") or ""
        tags = row.get("tags") or []
        agent = row.get("agent") or ""
        tool = row.get("tool") or ""
        task_id = row.get("task_id") or ""
        meta = []
        if timestamp:
            meta.append(ledger_badge(human_datetime(timestamp), "time"))
        if row.get("service_id"):
            meta.append(ledger_badge(row["service_id"], "service"))
        if agent:
            meta.append(ledger_badge(agent, "agent"))
        if tool:
            meta.append(ledger_badge(tool, "tool"))
        if task_id:
            meta.append(ledger_badge(task_id, "task"))
        meta.extend(ledger_badge(f"#{tag}", "tag") for tag in tags[:6])
        changed = row.get("changed_paths") or []
        source = row.get("source_path") or ""
        body = []
        if row.get("summary"):
            body.append(f"<div class='ledger-label'>Summary</div><p>{escape(str(row['summary']))}</p>")
        if changed:
            visible_paths = "\n".join(str(path) for path in changed[:24])
            more = f"\n... {len(changed) - 24} more path(s)" if len(changed) > 24 else ""
            body.append(
                "<div class='ledger-label'>Changed paths</div>"
                f"<div class='ledger-paths'>{escape(visible_paths + more)}</div>"
            )
        for label, key in (
            ("Runtime services", "runtime_services"),
            ("Dependencies", "dependencies"),
            ("Cross dependencies", "cross_dependencies"),
        ):
            items = row.get(key) or []
            if items:
                lines = [json.dumps(item, sort_keys=True) for item in items[:12]]
                if len(items) > 12:
                    lines.append(f"... {len(items) - 12} more")
                body.append(
                    f"<div class='ledger-label'>{label}</div>"
                    f"<div class='ledger-paths'>{escape(chr(10).join(lines))}</div>"
                )
        if source:
            body.append(
                "<div class='ledger-label'>Source</div>"
                f"<div class='ledger-paths'>{escape(source)}#{escape(str(row.get('source_index', idx)))}</div>"
            )
        open_attr = " open" if idx == 0 else ""
        cards.append(
            f"<details class='ledger-card'{open_attr}>"
            "<summary>"
            "<div class='ledger-main'>"
            f"<div class='ledger-title'>{escape(str(title))}</div>"
            f"<div class='ledger-meta'>{''.join(meta)}</div>"
            "</div><div class='ledger-open'>›</div>"
            "</summary>"
            f"<div class='ledger-body'>{''.join(body) or '<p>No detail fields in this source row.</p>'}</div>"
            "</details>"
        )
    st.markdown("<div class='ledger-list'>" + "".join(cards) + "</div>", unsafe_allow_html=True)
    if len(rows) > 25:
        st.caption(f"Showing 25 of {len(rows)} matching task row(s).")


def task_ledger_section(scope, scope_item=None, project_item=None):
    st.divider()
    ledger = task_ledger()
    rows = _ledger_rows_for(scope_item, project_item)
    st.markdown(f"#### {scope} task ledger " + pill("lineage-only", YELLOW), unsafe_allow_html=True)
    st.caption(
        f"{len(rows)} matching old task row(s) here. "
        f"{ledger.get('row_count', 0)} total source row(s), {ledger.get('unique_count', 0)} unique. "
        "This does not enter Bric Board truth."
    )
    if rows:
        task_ledger_rows(rows)
    else:
        st.caption("No matching old task rows for this scope.")


def bric_board_git_ledger(rows):
    st.markdown("#### Bric Board git ledger " + pill("inside Bric Board", GREEN), unsafe_allow_html=True)
    st.caption("This is Bric Board lineage only. It does not appear in company or project task ledgers.")
    cards = []
    for idx, row in enumerate(rows[:25]):
        title = row.get("source_task_title") or row.get("brick_id") or "Bric lineage row"
        meta = [
            human_datetime(row.get("source_task_timestamp")),
            row.get("source_kind"),
            row.get("source_record"),
            row.get("status"),
            row.get("family"),
        ]
        body = [
            f"<div class='ledger-label'>Brick</div><p>{escape(str(row.get('brick_id') or ''))}</p>",
            f"<div class='ledger-label'>Next action</div><p>{escape(str(row.get('next_action') or ''))}</p>",
        ]
        for label, key in (
            ("Depends on", "depends_on"),
            ("Used by", "used_by"),
            ("Member paths", "member_paths"),
        ):
            items = row.get(key) or []
            if items:
                body.append(
                    f"<div class='ledger-label'>{label}</div>"
                    f"<div class='ledger-paths'>{escape(chr(10).join(str(item) for item in items[:24]))}</div>"
                )
        open_attr = " open" if idx == 0 else ""
        cards.append(
            f"<details class='ledger-card'{open_attr}>"
            "<summary><div class='ledger-main'>"
            f"<div class='ledger-title'>{escape(str(title))}</div>"
            f"<div class='ledger-meta'>{''.join(chip(escape(str(item))) for item in meta if item)}</div>"
            "</div><div class='ledger-open'>›</div></summary>"
            f"<div class='ledger-body'>{''.join(body)}</div>"
            "</details>"
        )
    if cards:
        st.markdown("<div class='ledger-list'>" + "".join(cards) + "</div>", unsafe_allow_html=True)
    else:
        st.caption("No Bric Board lineage rows.")


# ============================ views ============================
def home_view():
    top_bar()
    st.divider()
    st.markdown("### Companies")
    comps = st.session_state.companies
    cols = st.columns(3)
    for i, c in enumerate(comps):
        with cols[i % 3]:
            with st.container(border=True, height=CARD_H):
                accent = GREEN if c["tier"] == "primary" else YELLOW
                st.markdown(f"#### {c['name']} {tier_pill(c['tier'])}", unsafe_allow_html=True)
                st.markdown(chip(f"{len(c['services'])} projects", accent)
                            + chip(f"{len(c['server_ids'])} servers"), unsafe_allow_html=True)
                if st.button("Open →", key=f"oc_{c['id']}", width="stretch"):
                    goto("company", company=c["id"])
    with st.popover("＋ Add company"):
        st.caption("Name only — IDs handled by backend. UI-only.")
        name = st.text_input("Company name", key="ac_name")
        if st.button("Add", key="ac_add", type="primary",
                     disabled=not ui_mutations_enabled()) and name.strip():
            st.session_state.companies.append({
                "id": name.strip().lower().replace(" ", "-"), "name": name.strip(),
                "tier": "none", "server_ids": ["local_mac"], "services": []})
            goto("company", company=name.strip().lower().replace(" ", "-"))
    task_ledger_section("Global")


def switchboard_explain_view():
    top_bar(crumb="Home / Switchboard explanation")
    if st.button("← Home", key="bexh"):
        goto("home")

    companies, _, projection = load_projection_data()
    reg = registry()
    code = code_lines()
    ledger = task_ledger()
    gate = data_gate()
    switchboard_gate = gate.get("root_items", {}).get("switchboard", {})
    lanes = switchboard_gate.get("lanes", {})
    live_lanes = sum(1 for lane in lanes.values() if lane.get("state") == "live")
    held_lanes = sum(1 for lane in lanes.values() if lane.get("state") == "hold")

    st.markdown("# What Switchboard Is")
    st.write(
        "Switchboard is the Suite control surface for project trees, brics, pull/git lanes, "
        "and agent-facing coordination. The UI is read-only by default: it shows the current "
        "manager node state, but it does not mutate canonical files or remote systems from this page."
    )

    m = st.columns(4)
    m[0].metric("Companies", len(companies))
    m[1].metric("Projects", sum(len(company.get("services", [])) for company in companies))
    m[2].metric("Live lanes", live_lanes)
    m[3].metric("Held lanes", held_lanes)

    st.markdown("### Feature Table Files")
    file_rows = []
    lane_metrics = code.get("lanes_by_product", {}).get("switchboard", {})
    for lane_key, lane in lanes.items():
        metric = lane_metrics.get(lane_key, {})
        file_rows.append({
            "table item": lane.get("label") or lane_key,
            "state": lane.get("state") or lane.get("gate"),
            "files": metric.get("files", 0),
            "code lines": metric.get("total", 0),
            "what it does": _lane_plain_english(lane_key),
        })
    file_rows.append({
        "table item": "Switchboard Task Ledger",
        "state": "read-only lineage",
        "files": ledger.get("source_count", 0),
        "code lines": 0,
        "what it does": f"Old completed-task history: {ledger.get('row_count', 0)} source rows, {ledger.get('unique_count', 0)} unique task rows.",
    })
    st.dataframe(file_rows, width="stretch", hide_index=True)

    st.markdown("### How The Page Gets Its Data")
    st.write(
        "The Streamlit app first asks the local read API on port 8790. If that request fails, "
        "it falls back to the local JSON projection files. The read API itself treats JSON files "
        "as import sources, materializes them into the local SQLite store, then serves stable JSON "
        "endpoints back to the UI."
    )
    st.markdown(
        "- Read API port: `suite-data-gate.json:42-46`.\n"
        "- Switchboard source files and lane contracts: `suite-data-gate.json:76-175`.\n"
        "- UI API helper and fallback path: `switchboard/ui/app.py:50-58` and `switchboard/ui/app.py:86-123`.\n"
        "- SQLite lane materialization: `suite_read_api.py:529-565`.\n"
        "- Project tree and Bric Board payloads: `suite_read_api.py:1422-1433`.\n"
        "- Route dispatch for `/api/switchboard/companies` and `/api/switchboard/bric-board`: `suite_read_api.py:3724-3755`."
    )

    st.markdown("### What The Main Table Means")
    st.write(
        "The Companies view is a redacted project-tree projection. Each company card groups project "
        "or service references with server labels, but the UI intentionally shows display labels instead "
        "of raw hosts. Opening a company drills into its projects. Opening a project shows held or live "
        "actions for sync and pull without running remote work unless the matching lane is live."
    )

    st.markdown("### What Bric Board Means")
    st.write(
        "Bric Board is the implementation ledger view. It reads the generated bric registry and shows "
        "brick IDs, families, status, and next action. Old Switchboard task history is shown only as "
        "lineage context; it does not become Bric Board truth."
    )
    st.markdown(
        f"- Current brics: `{reg.get('summary', {}).get('brick_count', 0)}`.\n"
        f"- Current done brics: `{reg.get('summary', {}).get('done_count', 0)}`.\n"
        f"- Project tree generated at: `{projection.get('generated_at', 'unknown')}`."
    )

    st.markdown("### What Task Ledger Means")
    st.write(
        "Task Ledger is separate from Project Trees and Bric Board. Project Trees answer "
        "'what projects exist?' Bric Board answers 'what implementation bricks exist?' "
        "Task Ledger answers 'what old completed task rows did the old Switchboard record?'"
    )
    st.markdown(
        f"- Source files imported: `{ledger.get('source_count', 0)}`.\n"
        f"- Source rows imported: `{ledger.get('row_count', 0)}`.\n"
        f"- Unique task rows: `{ledger.get('unique_count', 0)}`.\n"
        "- API: `/api/switchboard/task-ledger`."
    )
    st.dataframe(
        [
            {
                "time": row.get("timestamp"),
                "title": row.get("title"),
                "service": row.get("service_id"),
                "source": row.get("source_path"),
            }
            for row in ledger.get("rows", [])[:20]
        ],
        width="stretch",
        hide_index=True,
    )

    st.markdown("### Current Safety Boundary")
    st.write(
        "This page is explanatory. It reads the same API and fallback files as the rest of the UI. "
        "It does not write canonical edits, regenerate projections, change lane gates, run pull bundles, "
        "or touch GitHub account routing."
    )


def company_view(cid):
    c = find_company(cid)
    if not c:
        goto("home")
    servers = st.session_state.servers
    top_bar(crumb=f"Home / {c['name']}")
    if st.button("← Home", key="bh"):
        goto("home")
    st.markdown(f"# {c['name']} {tier_pill(c['tier'])}", unsafe_allow_html=True)
    chips = ""
    for sid in c["server_ids"]:
        dot, vpn = server_dot(servers.get(sid, {}))
        chips += chip(dot, mono=True) + (chip("VPN", YELLOW) if vpn else "")
    st.markdown("Servers &nbsp; " + chips, unsafe_allow_html=True)
    st.divider()

    st.markdown("### Projects")
    srv = primary_remote(c, servers)
    dot, vpn = server_dot(srv) if srv else ("?", False)
    if c["services"]:
        cols = st.columns(3)
        for i, s in enumerate(c["services"]):
            with cols[i % 3]:
                with st.container(border=True, height=CARD_H):
                    accent = GREEN if s["tier"] == "primary" else YELLOW
                    st.markdown(f"#### {s['name']}")
                    st.markdown(chip(dot, mono=True) + (chip("VPN", YELLOW) if vpn else "")
                                + tier_pill(s["tier"])
                                + (chip("service-only", YELLOW) if s.get("source_kind") == "old_switchboard_service_only_ref" else ""),
                                unsafe_allow_html=True)
                    if st.button("Open →", key=f"op_{s['id']}", width="stretch"):
                        goto("project", company=cid, project=s["id"])
    else:
        st.caption("No projects yet.")
    with st.popover("＋ Add project"):
        st.caption("Pick a node-registered project or type your own. Server gated by company. UI-only.")
        name = st.text_input("Project name", key=f"ap_{cid}")
        st.selectbox("Server", c["server_ids"] or ["local_mac"], key=f"as_{cid}")
        if st.button("Add", key=f"apb_{cid}", type="primary",
                     disabled=not ui_mutations_enabled()) and name.strip():
            c["services"].append({"id": name.strip().lower().replace(" ", "-"),
                                  "name": name.strip(), "tier": "none"})
            goto("company", company=cid)
    task_ledger_section(c["name"], scope_item=c)


def action_with_note(label, source, holds, key, disabled=False):
    a, n = st.columns([0.72, 0.28])
    clicked = a.button(label, key=key, width="stretch", disabled=disabled)
    with n:
        with st.popover("📝 note", width="stretch"):
            status = "held" if disabled else "local"
            st.markdown(f"**{label}** {pill(status, YELLOW)}", unsafe_allow_html=True)
            st.caption(source)
            if holds:
                st.write("Holds: " + ", ".join(holds))
    return clicked


def project_view(cid, pid):
    c = find_company(cid)
    s = next((x for x in c["services"] if x["id"] == pid), None) if c else None
    if not c or not s:
        goto("home")
    servers = st.session_state.servers
    dot, vpn = server_dot(primary_remote(c, servers) or {})
    top_bar(crumb=f"Home / {c['name']} / {s['name']}")
    if st.button("← Back", key="bc"):
        goto("company", company=cid)
    st.markdown(f"# {s['name']} &nbsp; " + chip(dot, mono=True)
                + (chip("VPN", YELLOW) if vpn else ""), unsafe_allow_html=True)
    st.divider()

    c1, c2, _ = st.columns([0.3, 0.3, 0.4])
    with c1:
        if action_with_note("⟳ Sync project", "Syncs the project tree when the Git backbone lane is live.",
                            ["git_backbone live", ".47"], f"sy_{pid}",
                            disabled=not lane_is_live("switchboard", "git_backbone")):
            st.session_state.synced.add(pid)
            st.rerun()
    with c2:
        if action_with_note("⤓ Pull", "Local pull/import is held until the Pull Bundles lane is live. Secret findings remain review metadata; GitHub push stays gated.",
                            ["pull_bundles live"], f"pl_{pid}",
                            disabled=not lane_is_live("switchboard", "pull_bundles")):
            st.toast("Pull recorded locally.")

    st.divider()
    st.markdown("#### Project tree")
    if pid in st.session_state.synced:
        st.success("Sync recorded locally.")
    else:
        st.caption("Sync is held until the Git backbone lane is live.")
    task_ledger_section(s["name"], scope_item=c, project_item=s)


def bric_board_view():
    top_bar(crumb="Home / Bric Board")
    if st.button("← Home", key="bhb"):
        goto("home")
    reg = registry()
    summ = reg.get("summary", {})
    st.markdown("# 🧱 Bric Board " + pill("Live", GREEN), unsafe_allow_html=True)
    m = st.columns(4)
    m[0].metric("Bricks", summ.get("brick_count", 0))
    m[1].metric("Done", summ.get("done_count", 0))
    m[2].metric("Code-backed", summ.get("code_backed_bric_count", 0))
    m[3].metric("Stale", summ.get("stale_count", 0))
    rows = reg.get("bricks", [])
    fams = sorted({b.get("family", "?") for b in rows})
    fam = st.selectbox("Family", ["all"] + fams, key="fam")
    if fam != "all":
        rows = [b for b in rows if b.get("family") == fam]
    st.dataframe(
        [{"#": b.get("serial_number"), "brick": b.get("brick_id"), "family": b.get("family"),
          "status": b.get("status"), "next action": b.get("next_action")} for b in rows],
        width="stretch", hide_index=True,
    )
    st.divider()
    st.markdown("#### Task activity · kit map " + pill("Bric Board", GREEN), unsafe_allow_html=True)
    heatmap(bric_daily_counts())
    bric_board_git_ledger(rows)


# ============================ dispatch ============================
_v = st.query_params.get("view", "home")
if _v == "company":
    company_view(st.query_params.get("company"))
elif _v == "project":
    project_view(st.query_params.get("company"), st.query_params.get("project"))
elif _v == "bric":
    bric_board_view()
elif _v == "explain":
    switchboard_explain_view()
else:
    home_view()
