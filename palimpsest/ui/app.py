"""Palimpsest UI — single file.

Four pages: Sources, On This Day (timeline), Calendar (month grid), Tools.
Minimal black / green / yellow board, same language as the Switchboard UI.

WHAT YOU ARE LOOKING AT (plain words):
  Palimpsest tracks several streams of your life/work. Right now the local evidence
  has REAL COUNTS for all of them, but only MEETINGS carry per-item dates, so only
  meetings can sit on the calendar/timeline. Other streams show as counts
  until the backend emits dated rows for them. See:
  sysdocs/documentation/2026-06-03-palimpsest-ui-backend-notes.md

Data sources (suite-v1 local evidence, sysdocs/documentation):
  - meeting library full sweep  -> dated meeting activities
  - local source-ref index      -> per-stream counts + tool sources
Backend actions (scan/record/scrape/sync/pull) are held until their lanes are live.

Run: /Users/p/Desktop/suite/runtime/venv/bin/streamlit run app.py --server.port 8788
"""

import calendar as cal
import json
import re
from collections import Counter
from datetime import date
from pathlib import Path
from urllib.request import urlopen

import streamlit as st

# ============================ ONE control block ============================
SUITE_ROOT = Path(__file__).resolve().parents[2]
DOC_DIR = SUITE_ROOT / "sysdocs" / "documentation"
DATA_GATE = SUITE_ROOT / "suite-data-gate.json"
MEETINGS = DOC_DIR / "2026-06-01-suite-v1-meeting-library-full-sweep.json"
REFS = DOC_DIR / "2026-06-01-suite-v1-local-source-ref-index.json"
GREEN, YELLOW, INK = "#22c55e", "#eab308", "#9aa4b2"
API_TIMEOUT_SEC = 2

st.set_page_config(page_title="Palimpsest", page_icon="📜", layout="wide",
                   initial_sidebar_state="collapsed")


# ============================ data ============================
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
        "root_items": {"palimpsest": {"gate": "hold", "lanes": {}}},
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


def tool_actions_enabled():
    return lane_is_live("palimpsest", "tool_actions")


def _clean(text):
    text = re.sub(r"[-_]+", " ", text).strip()
    return (text[:48] + "…") if len(text) > 49 else (text or "untitled")


def _human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def scan_desktop_videos():
    """Real, read-only scan of ~/Desktop (top level) for recording files."""
    exts = {".mov", ".mp4", ".mkv", ".m4v", ".webm"}
    out = []
    try:
        for p in sorted(Path.home().joinpath("Desktop").iterdir()):
            if p.is_file() and p.suffix.lower() in exts:
                stt = p.stat()
                out.append({"name": p.name, "size": _human_size(stt.st_size),
                            "modified": date.fromtimestamp(stt.st_mtime).isoformat()})
    except OSError:
        pass
    return out


@st.cache_data
def load_activities():
    payload = api_get("/api/palimpsest/activities", None)
    if payload and "activities" in payload:
        return [
            {
                "date": date.fromisoformat(item["date"]),
                "title": item.get("title", "untitled"),
                "status": item.get("status", ""),
                "detail": item.get("detail", ""),
            }
            for item in payload["activities"]
        ]

    acts = []
    for r in _load(MEETINGS, {"records": []}).get("records", []):
        mid = r.get("meeting_id", "")
        try:
            d = date.fromisoformat(mid[:10])
        except ValueError:
            continue
        art = r.get("artifact_summary", {})
        acts.append({"date": d, "title": _clean(mid[11:]),
                     "status": r.get("status", "").replace("_", " "),
                     "detail": f"{art.get('artifact_count', 0)} artifacts"})
    return sorted(acts, key=lambda a: a["date"])


@st.cache_data
def load_streams_payload():
    return api_get("/api/palimpsest/streams", {"streams": []})


@st.cache_data
def load_source_refs_payload():
    return api_get("/api/palimpsest/source-refs", {"refs": [], "summary": {}})


@st.cache_data
def load_refs():
    return _load(REFS, {"refs": []})


def ref_num(category):
    for r in load_refs().get("refs", []):
        if r.get("category") == category:
            sh = r.get("shape", {})
            for k in ("jsonl_rows", "sources_count", "item_count", "tasks_count"):
                if k in sh:
                    return sh[k]
            return r.get("line_count")
    return None


def streams():
    """Plain-language list of everything Palimpsest tracks + real counts."""
    payload = load_streams_payload()
    if payload.get("streams"):
        icons = {"meeting": "🎬", "x": "𝕏", "reservoir": "🧠", "timeline": "🗓️", "rag": "🔎"}
        return [
            (icons.get(item["key"], "•"), item["plain_name"], item["count"], item["dated"])
            for item in payload["streams"]
        ]
    return [
        ("🎬", "Meetings", len(load_activities()), True),
        ("𝕏", "Posts (X)", ref_num("x-archive") or 0, False),
        ("🧠", "Reservoir", ref_num("personal-reservoir") or 0, False),
        ("🗓️", "Timeline rows", ref_num("timeline-records") or 0, False),
        ("🔎", "RAG sources", ref_num("rag-source-manifest") or 0, False),
    ]


# ============================ render helpers ============================
def css():
    st.markdown(
        f"""
        <style>
          .pill{{display:inline-block;padding:1px 9px;border-radius:999px;font-size:11px;
                 font-weight:600;vertical-align:middle;margin-left:4px;}}
          .calhdr{{color:{INK};font-size:12px;font-weight:600;text-align:center;padding-bottom:4px;}}
          [data-testid="stVerticalBlockBorderWrapper"]{{border-radius:12px;}}
        </style>
        """,
        unsafe_allow_html=True,
    )


def pill(text, color):
    return (f'<span class="pill" style="background:{color}22;color:{color};'
            f'border:1px solid {color}55;">{text}</span>')


def gate_pills(item_id):
    mode = data_gate().get("privacy_default", "private").replace("_", " ").title()
    state = gate_item(item_id).get("gate", "hold").replace("_", " ").title()
    state_color = GREEN if state == "Live" else YELLOW
    return pill(mode, GREEN) + pill(state, state_color)


def streams_strip():
    cols = st.columns(len(streams()))
    for c, (icon, name, count, dated) in zip(cols, streams()):
        c.metric(f"{icon} {name}", f"{count:,}" if isinstance(count, int) else "—",
                 help=("date-stamped: shows on the calendar" if dated
                       else "counted, not yet dated"))
    st.caption("Dated stream: **Meetings**. Count-only streams stay out of the calendar "
               "until their rows include dates.")


def page_sources():
    streams_strip()
    st.divider()
    st.markdown("### Source inventory")
    payload = load_source_refs_payload()
    rows = []
    for ref in payload.get("refs", []):
        shape = ref.get("shape", {}) or {}
        count = (
            shape.get("jsonl_rows")
            or shape.get("sources_count")
            or shape.get("item_count")
            or shape.get("tasks_count")
            or ref.get("line_count")
            or 0
        )
        rows.append({
            "Source": ref.get("category", ""),
            "System": ref.get("system", ""),
            "Count": count,
            "Status": ref.get("transfer_status", ""),
            "Privacy": ref.get("privacy", ""),
            "Raw committed": "yes" if ref.get("raw_content_committed") else "no",
            "Next bric": ref.get("next_bric", ""),
            "Notes": ref.get("notes", ""),
        })
    if not rows:
        st.info("No source refs returned by the backend.")
        return
    st.table(rows)


def event_row(a, featured=False):
    if featured:
        with st.container(border=True):
            st.markdown(f"### 🎬 {a['title']} {pill('meeting', GREEN)}", unsafe_allow_html=True)
            st.caption(f"{a['date']:%B %d, %Y}  ·  {a['detail']}  ·  {a['status']}")
    else:
        st.markdown(f"**{a['date']:%b %d, %Y}** — 🎬 {a['title']} {pill('meeting', GREEN)}",
                    unsafe_allow_html=True)
        st.caption(f"{a['detail']}  ·  {a['status']}")


# ============================ page 1: On This Day ============================
def page_on_this_day():
    acts = load_activities()
    streams_strip()
    st.divider()
    st.markdown("### 🕰️ On this day")
    if not acts:
        st.info("No dated activities found.")
        return
    lo, hi = acts[0]["date"], acts[-1]["date"]
    grain = st.segmented_control("grain", ["Day", "Month", "Year", "Custom"],
                                 default="Day", key="grain",
                                 label_visibility="collapsed") or "Day"

    if grain == "Day":
        pick = st.date_input("Pick a day", value=hi, min_value=lo, max_value=hi)
        sel = [a for a in acts if (a["date"].month, a["date"].day) == (pick.month, pick.day)]
        label = f"{pick:%B %d}"
    elif grain == "Month":
        months = sorted({(a["date"].year, a["date"].month) for a in acts})
        ym = st.selectbox("Pick a month", months, index=len(months) - 1,
                          format_func=lambda x: f"{cal.month_name[x[1]]} {x[0]}")
        sel = [a for a in acts if (a["date"].year, a["date"].month) == ym]
        label = f"{cal.month_name[ym[1]]} {ym[0]}"
    elif grain == "Year":
        years = sorted({a["date"].year for a in acts})
        y = st.selectbox("Pick a year", years, index=len(years) - 1)
        sel = [a for a in acts if a["date"].year == y]
        label = str(y)
    else:
        c1, c2 = st.columns(2)
        f = c1.date_input("From", value=lo, min_value=lo, max_value=hi)
        t = c2.date_input("To", value=hi, min_value=lo, max_value=hi)
        sel = [a for a in acts if f <= a["date"] <= t]
        label = f"{f:%b %d} – {t:%b %d, %Y}"

    st.markdown(f"#### {label} " + pill(f"{len(sel)} event(s)", GREEN if sel else YELLOW),
                unsafe_allow_html=True)
    if not sel:
        st.caption("Nothing tracked in this period.")
        return
    featured = max(sel, key=lambda a: int(a["detail"].split()[0]) if a["detail"][:1].isdigit() else 0)
    event_row(featured, featured=True)
    if len(sel) > 1:
        st.markdown("##### More in this period")
        for a in [x for x in sel if x is not featured]:
            event_row(a)


# ============================ page 2: Calendar ============================
def page_calendar():
    acts = load_activities()
    counts = Counter(a["date"] for a in acts)
    by_day = {}
    for a in acts:
        by_day.setdefault(a["date"], []).append(a)
    months = sorted({(a["date"].year, a["date"].month) for a in acts}) or \
        [(date.today().year, date.today().month)]
    st.session_state.setdefault("cal_idx", len(months) - 1)
    st.session_state.cal_idx = max(0, min(st.session_state.cal_idx, len(months) - 1))
    year, month = months[st.session_state.cal_idx]

    st.caption("Boxes count **meetings** per day. Count-only streams stay out of the "
               "calendar until their rows include dates.")
    nav = st.columns([0.12, 0.5, 0.12, 0.26])
    if nav[0].button("◀", key="cal_prev", disabled=st.session_state.cal_idx == 0, width="stretch"):
        st.session_state.cal_idx -= 1
        st.rerun()
    nav[1].markdown(f"### {cal.month_name[month]} {year}")
    if nav[2].button("▶", key="cal_next", disabled=st.session_state.cal_idx >= len(months) - 1,
                     width="stretch"):
        st.session_state.cal_idx += 1
        st.rerun()

    rules = []
    for d, n in counts.items():
        if d.year == year and d.month == month:
            color = GREEN if n >= 2 else YELLOW
            rules.append(f'.st-key-cd_{d.isoformat()} button{{border-color:{color}!important;'
                         f'color:{color}!important;background:{color}1a!important;}}')
    st.markdown("<style>" + "".join(rules) + "</style>", unsafe_allow_html=True)

    head = st.columns(7)
    for i, dn in enumerate(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]):
        head[i].markdown(f"<div class='calhdr'>{dn}</div>", unsafe_allow_html=True)
    for week in cal.Calendar().monthdayscalendar(year, month):
        row = st.columns(7)
        for i, day in enumerate(week):
            if day == 0:
                row[i].write("")
                continue
            d = date(year, month, day)
            n = counts.get(d, 0)
            if row[i].button(f"{day}  ·{n}" if n else f"{day}", key=f"cd_{d.isoformat()}",
                             width="stretch"):
                st.session_state.sel_day = d.isoformat()
                st.rerun()

    sel = st.session_state.get("sel_day")
    if sel:
        d = date.fromisoformat(sel)
        st.divider()
        st.markdown(f"#### {d:%A, %B %d, %Y} " + pill(f"{len(by_day.get(d, []))} activity", GREEN),
                    unsafe_allow_html=True)
        for a in by_day.get(d, []):
            event_row(a)
        if not by_day.get(d):
            st.caption("No tracked activity this day.")


# ============================ page 3: Tools ============================
TOOLS = [("meeting", "🎬", "Meeting Extractor"), ("x", "𝕏", "X Scraper"),
         ("switchboard", "🔀", "Switchboard Sync"), ("agentops", "🛠️", "Agent Ops Sync"),
         ("aichat", "💬", "AI Chat Sync")]


def what(text):
    st.markdown(f"**What this is:** {text}")


def metrics(pairs):
    cols = st.columns(len(pairs))
    for c, (label, val) in zip(cols, pairs):
        c.metric(label, val)


def tool_payload(tool):
    return api_get(f"/api/palimpsest/tool/{tool}", {"metrics": []})


def tool_metric(tool, label, fallback=0):
    for item in tool_payload(tool).get("metrics", []):
        if item.get("label") == label:
            return item.get("value", fallback)
    return fallback


def fmt_num(value):
    return f"{int(value):,}" if isinstance(value, int) or str(value).isdigit() else value


def tool_meeting():
    st.markdown("## 🎬 Meeting Extractor")
    what("Your screen-recorded meetings, turned into audio, transcript and screenshots.")
    metrics([("Recordings", len(load_activities())), ("Each", "audio · transcript · shots")])
    if st.button("🔍 Scan Desktop for recordings", width="stretch"):
        st.session_state.desktop_scan = scan_desktop_videos()
    found = st.session_state.get("desktop_scan")
    if found is not None:
        st.markdown("##### Found on Desktop " + pill(f"{len(found)} file(s)",
                    GREEN if found else YELLOW), unsafe_allow_html=True)
        for f in found:
            st.markdown(f"🎥 **{f['name']}**  ·  {f['size']}  ·  {f['modified']}")
        if not found:
            st.caption("No .mov/.mp4/.mkv/.m4v files on the Desktop right now.")
    path = st.text_input("…or add a file/folder path directly",
                         placeholder="/Users/p/Desktop/screen-recording-….mov")
    if st.button("➕ Add path", type="primary") and path.strip():
        st.toast(f"Queued: {path.strip()}")
    st.markdown("##### Library (already extracted)")
    for a in load_activities()[::-1]:
        st.markdown(f"🎬 **{a['date']:%b %d}** — {a['title']}  ·  {a['detail']}")


def tool_x():
    st.markdown("## 𝕏 X Scraper")
    what("Your X / Twitter posts and your private 'reservoir' notes, saved locally. "
         "Text stays private — only counts are shown here.")
    metrics([("Posts", fmt_num(tool_metric("x", "Posts", ref_num("x-archive") or 0))),
             ("Reservoir notes", fmt_num(tool_metric("x", "Reservoir notes", ref_num("personal-reservoir") or 0))),
             ("RAG sources", fmt_num(tool_metric("x", "RAG sources", ref_num("rag-source-manifest") or 0)))])
    if st.button("⤓ Scrape / sync X", width="stretch", disabled=not tool_actions_enabled()):
        st.toast("X scrape queued.")


def tool_switchboard():
    st.markdown("## 🔀 Switchboard Sync")
    what("Pulls your Switchboard work into Palimpsest — your companies, projects and "
         "finished tasks become timeline material.")
    metrics([("Workspaces", tool_metric("switchboard", "Workspaces", ref_num("workspaces-manifest") or 0)),
             ("Projects", tool_metric("switchboard", "Projects", ref_num("projects-manifest") or 0)),
             ("Services", tool_metric("switchboard", "Services", ref_num("services-manifest") or 0)),
             ("Done tasks", tool_metric("switchboard", "Done tasks", ref_num("old-switchboard-completed-tasks") or 0))])
    if st.button("🔀 Sync Switchboard", width="stretch", disabled=not tool_actions_enabled()):
        st.toast("Switchboard sync queued.")


def tool_agentops():
    st.markdown("## 🛠️ Agent Ops Sync " + pill("not built", YELLOW), unsafe_allow_html=True)
    what("Agent Ops isn't built yet — this is a placeholder so the slot exists.")
    st.button("🛠️ Sync Agent Ops", width="stretch", disabled=True)


def tool_aichat():
    st.markdown("## 💬 AI Chat Sync")
    what("Your ChatGPT / Claude conversations (kept private). Pull order: local first, "
         "then .47, then web exports.")
    st.caption("Not in the current local index yet — counts pending backend.")
    s = st.columns(2)
    enabled = tool_actions_enabled()
    if s[0].button("1 · Local pull", width="stretch", disabled=not enabled):
        st.toast("Local pull queued.")
    if s[1].button("2 · .47 pull 🔒", width="stretch", disabled=not enabled):
        st.toast(".47 pull is gated.")
    st.markdown("**3 · Web chats**")
    root = st.text_input("Claude export folder root", placeholder="/Users/p/Downloads/claude-export")
    if st.button("➕ Add export root", type="primary", disabled=not enabled) and root.strip():
        st.toast(f"Queued: {root.strip()}")


TOOL_FN = {"meeting": tool_meeting, "x": tool_x, "switchboard": tool_switchboard,
           "agentops": tool_agentops, "aichat": tool_aichat}


def page_tools():
    st.session_state.setdefault("tool", "meeting")
    st.markdown(f"<style>.st-key-tl_{st.session_state.tool} button{{border-color:{GREEN}!important;"
                f"background:{GREEN}1a!important;}}</style>", unsafe_allow_html=True)
    strip, main = st.columns([0.1, 0.9])
    with strip:
        for tid, icon, name in TOOLS:
            if st.button(icon, key=f"tl_{tid}", help=name, width="stretch"):
                st.session_state.tool = tid
                st.rerun()
    with main:
        TOOL_FN[st.session_state.tool]()


# ============================ shell ============================
PAGES = ["📚 Sources", "🕰️ On This Day", "🗓️ Calendar", "🧰 Tools"]
if "data_gate" not in st.session_state:
    st.session_state.data_gate = load_data_gate()
css()
st.markdown("## 📜 Palimpsest " + gate_pills("palimpsest"), unsafe_allow_html=True)
page = st.segmented_control("nav", PAGES, default=PAGES[0], key="page",
                            label_visibility="collapsed") or PAGES[0]
st.divider()
if page == PAGES[0]:
    page_sources()
elif page == PAGES[2]:
    page_calendar()
elif page == PAGES[3]:
    page_tools()
else:
    page_on_this_day()
