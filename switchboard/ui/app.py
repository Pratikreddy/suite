"""Switchboard UI — single file.

Companies/projects/servers read from the Suite v1 redacted projection generated
from old Switchboard manifests. Bric Board reads only live Suite v1 brics.
Sync/Pull remain held until approved local runner lanes are live.

Run: /Users/p/Desktop/suite/runtime/venv/bin/python -m streamlit run switchboard/ui/app.py --server.port 8787
"""

import json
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
API_TIMEOUT_SEC = 2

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
          [data-testid="stVerticalBlockBorderWrapper"]{border-radius:12px;}
          .hm{display:flex;gap:3px;} .hm .wk{display:flex;flex-direction:column;gap:3px;}
          .hm .cell{width:13px;height:13px;border-radius:3px;}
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
            html.append(f'<div class="cell" title="{day.isoformat()}: {n} task(s)" '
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
        st.markdown("## 🔀 Switchboard " + gate_pills("switchboard"), unsafe_allow_html=True)
        if crumb:
            st.caption(crumb)
    with right:
        st.write("")
        if st.button("🧱 Bric Board", width="stretch"):
            goto("bric")


def ledger_and_heatmap(scope):
    st.divider()
    left, right = st.columns([0.4, 0.6])
    with left:
        st.markdown(f"#### {scope} task ledger " + pill("lineage-only", YELLOW), unsafe_allow_html=True)
        total = st.session_state.projection.get("task_activity", {}).get("global", {}).get("total", 0)
        st.caption(f"Old Switchboard task history is projected as {total} lineage-only row(s); "
                   "it does not enter Bric Board truth.")
    with right:
        st.markdown("#### Task activity · kit map " + pill("Bric Board", GREEN),
                    unsafe_allow_html=True)
        heatmap(bric_daily_counts())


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
    ledger_and_heatmap("Global")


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
    ledger_and_heatmap(c["name"])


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
    ledger_and_heatmap(s["name"])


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


# ============================ dispatch ============================
_v = st.query_params.get("view", "home")
if _v == "company":
    company_view(st.query_params.get("company"))
elif _v == "project":
    project_view(st.query_params.get("company"), st.query_params.get("project"))
elif _v == "bric":
    bric_board_view()
else:
    home_view()
