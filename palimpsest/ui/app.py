"""Palimpsest UI — single file.

Three pages: On This Day, Tools, Sources. Calendar is an On This Day subview.
Minimal black / green / yellow board, same language as the Switchboard UI.

WHAT YOU ARE LOOKING AT (plain words):
  Palimpsest tracks several streams of your life/work. Right now the local evidence
  has live counts for timestamped meetings, X posts, and AI chats. Palimpsest LOC
  is shown as a live Suite Status metric.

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
from urllib.parse import urlencode
from urllib.request import Request
from urllib.request import urlopen

import streamlit as st
import streamlit.components.v1 as components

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


def api_post(path, payload):
    port = load_data_gate().get("ports", {}).get("read_api")
    if not port:
        return {"error": "read API port missing"}
    try:
        request = Request(
            f"http://127.0.0.1:{port}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request, timeout=API_TIMEOUT_SEC) as response:
            return json.load(response)
    except Exception as exc:
        return {"error": str(exc)}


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
                out.append({"name": p.name, "path": str(p), "size": _human_size(stt.st_size),
                            "modified": date.fromtimestamp(stt.st_mtime).isoformat()})
    except OSError:
        pass
    return out


@st.cache_data(ttl=10)
def load_activities(query=None):
    suffix = f"?{urlencode(query)}" if query else ""
    payload = api_get(f"/api/palimpsest/activities{suffix}", None)
    if payload and "activities" in payload:
        return [
            {
                "date": date.fromisoformat(item["date"]),
                "stream": item.get("stream", "meeting"),
                "title": item.get("title", "untitled"),
                "event_at": item.get("event_at", ""),
                "status": item.get("status", ""),
                "detail": item.get("detail", ""),
                "tags": item.get("tags", []),
                "token_count": item.get("token_count", 0),
                "input_token_count": item.get("input_token_count", 0),
                "output_token_count": item.get("output_token_count", 0),
                "tool_token_count": item.get("tool_token_count", 0),
                "thinking_token_count": item.get("thinking_token_count", 0),
                "other_token_count": item.get("other_token_count", 0),
                "word_count": item.get("word_count", 0),
                "source_path": item.get("source_path", ""),
                "source_record_id": item.get("source_record_id", ""),
                "open_target": item.get("open_target", ""),
                "external_url": item.get("external_url", ""),
                "collected_at": item.get("collected_at", ""),
                "model": item.get("model", ""),
                "message_count": item.get("message_count", 0),
                "is_archived": item.get("is_archived", False),
                "token_source": item.get("token_source", ""),
                "source_type": item.get("source_type", ""),
                "record_kind": item.get("record_kind", ""),
                "role": item.get("role", ""),
                "model_source": item.get("model_source", ""),
                "component_token_count": item.get("component_token_count", 0),
                "token_balance": item.get("token_balance", 0),
                "token_sanity": item.get("token_sanity", ""),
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


@st.cache_data(ttl=10)
def load_activity_index():
    return api_get("/api/palimpsest/activity-index", {"count": 0, "min_date": "", "max_date": "", "months": [], "years": [], "source_counts": {}})


@st.cache_data(ttl=10)
def load_token_stats():
    return api_get("/api/palimpsest/token-stats", {"daily": [], "monthly": [], "yearly": []})


@st.cache_data(ttl=10)
def load_ai_usage(query=None):
    suffix = f"?{urlencode(query)}" if query else ""
    return api_get(
        f"/api/palimpsest/ai-usage{suffix}",
        {"totals": {}, "sources": [], "models": []},
    )


@st.cache_data(ttl=10)
def load_meeting_detail(meeting_id):
    return api_get(f"/api/palimpsest/meeting/{meeting_id}", {})


@st.cache_data(ttl=10)
def load_meeting_activities():
    return load_activities({"stream": "meeting"})


@st.cache_data(ttl=10)
def load_streams_payload():
    return api_get("/api/palimpsest/streams", {"streams": []})


@st.cache_data(ttl=10)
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
        icons = {"meeting": "🎬", "x": "𝕏", "ai_chat": "💬", "code": "#"}
        return [
            (
                icons.get(item["key"], "•"),
                item["plain_name"],
                item["count"],
                item.get("mode") or ("dated" if item.get("dated") else "metric"),
            )
            for item in payload["streams"]
        ]
    return [
        ("🎬", "Meetings", len(load_activities()), "dated"),
        ("𝕏", "X posts", ref_num("x-archive") or 0, "dated"),
    ]


# ============================ render helpers ============================
def css():
    st.markdown(
        f"""
        <style>
          /* pull the page content to the absolute top-left corner */
          [data-testid="stHeader"]{{height:0;background:transparent;}}
          [data-testid="stToolbar"]{{right:0.5rem;top:0.25rem;}}
          .block-container{{padding-top:0.8rem;padding-left:1.2rem;padding-right:1.2rem;}}
          .block-container h2:first-of-type{{margin-top:0;}}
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
    for c, (icon, name, count, mode) in zip(cols, streams()):
        c.metric(f"{icon} {name}", f"{count:,}" if isinstance(count, int) else "—")
    dated_names = [name for _icon, name, _count, mode in streams() if mode == "dated"]
    metric_names = [name for _icon, name, _count, mode in streams() if mode == "metric"]
    caption = "On This Day is backed by timestamped rows from: **" + ", ".join(dated_names) + "**."
    if metric_names:
        caption += " Live Suite metrics: **" + ", ".join(metric_names) + "**."
    st.caption(caption)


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


def ai_source_group(row):
    source_type = row.get("source_type") or ""
    if source_type in {"codex_usage_event", "codex_session_jsonl", "codex_app_support"}:
        return "Codex local"
    if source_type in {"claude_code_jsonl", "claude_desktop_app_support"}:
        return "Claude local"
    if source_type == "chatgpt_web_export":
        return "ChatGPT web export"
    if source_type == "claude_web_export":
        return "Claude web export"
    return "Unmapped assistant source"


def grouped_activity_rows(rows, stream):
    if stream != "ai_chat":
        return [(None, rows)]
    grouped = {}
    for row in rows:
        grouped.setdefault(ai_source_group(row), []).append(row)
    order = ["Codex local", "Claude local", "ChatGPT web export", "Claude web export", "Unmapped assistant source"]
    return [(name, grouped[name]) for name in order if name in grouped]


def ai_record_kind(row):
    source_type = row.get("source_type") or ""
    if source_type in {"codex_usage_event"}:
        return "token receipt"
    if source_type in {"codex_session_jsonl", "claude_code_jsonl", "claude_desktop_app_support", "chatgpt_web_export", "claude_web_export"}:
        return "message/event"
    if int(row.get("message_count") or 0):
        return "message/event"
    if int(row.get("token_count") or 0):
        return "token receipt"
    return "metadata record"


def ai_record_kind_counts(rows):
    counts = Counter(ai_record_kind(row) for row in rows)
    order = ["message/event", "token receipt", "metadata record"]
    return " · ".join(f"{counts[name]:,} {name}{'' if counts[name] == 1 else 's'}" for name in order if counts.get(name))


def ai_plain_breakdown(rows):
    source_counts = Counter(ai_source_group(row) for row in rows)
    labels = ["Codex local", "Claude local", "ChatGPT web export", "Claude web export"]
    parts = [f"{source_counts[label]:,} {label}" for label in labels if source_counts.get(label)]
    if not parts:
        return f"{len(rows):,} assistant log rows. These are not conversations."
    return f"{len(rows):,} assistant log rows, not {len(rows):,} chats: " + ", ".join(parts) + "."


def ai_source_structure_rows(rows):
    grouped = dict(grouped_activity_rows(rows, "ai_chat"))
    source_notes = {
        "Codex local": "Pulled from ~/.codex/sessions/**/*.jsonl. Rows are assistant/user message events plus provider token receipts from token_count events.",
        "Claude local": "Pulled from ~/.claude/projects/**/*.jsonl and Claude Application Support session files. Rows are local Claude Code/app message or session records.",
        "ChatGPT web export": "Pulled from downloaded ChatGPT export JSON files in Downloads, typically conversations*.json from the export zip.",
        "Claude web export": "Pulled from downloaded Claude export JSON files in Downloads, typically conversations.json from the export zip.",
    }
    rows_out = []
    for label, note in source_notes.items():
        group_rows = grouped.get(label, [])
        kind_counts = ai_record_kind_counts(group_rows) if group_rows else "0 rows"
        rows_out.append({"Source": label, "Rows": len(group_rows), "What the files look like": note, "Inside those rows": kind_counts})
    return rows_out


AI_SOURCE_NOTES = [
    ("Codex local", "~/.codex/sessions/**/*.jsonl", "local Codex message/events plus token receipts"),
    ("Claude local", "~/.claude/projects/**/*.jsonl and Claude Application Support", "local Claude Code/app message or session records"),
    ("ChatGPT web export", "Downloads/**/conversations*.json", "downloaded ChatGPT export conversations"),
    ("Claude web export", "Downloads/**/conversations.json", "downloaded Claude export conversations"),
]


def ai_source_summary_rows(rows):
    grouped = dict(grouped_activity_rows(rows, "ai_chat"))
    out = []
    for label, source_path, note in AI_SOURCE_NOTES:
        group_rows = grouped.get(label, [])
        kinds = Counter(ai_record_kind(row) for row in group_rows)
        out.append({
            "Source": label,
            "Message/events": kinds.get("message/event", 0),
            "Token receipts": kinds.get("token receipt", 0),
            "Metadata": kinds.get("metadata record", 0),
            "Pulled from": source_path,
            "Meaning": note,
        })
    return out


def ai_model_usage_rows(rows):
    grouped: dict[tuple[str, str], dict[str, int]] = {}
    for row in rows:
        if not any(
            int(row.get(key) or 0)
            for key in ("input_token_count", "output_token_count", "token_count")
        ):
            continue
        source = ai_source_group(row)
        model = str(row.get("model") or "model not recorded in source")
        key = (source, model)
        stats = grouped.setdefault(key, {"input": 0, "output": 0, "total": 0, "receipts": 0, "events": 0})
        stats["input"] += int(row.get("input_token_count") or 0)
        stats["output"] += int(row.get("output_token_count") or 0)
        stats["total"] += int(row.get("token_count") or 0)
        if ai_record_kind(row) == "token receipt":
            stats["receipts"] += 1
        else:
            stats["events"] += 1
    out = []
    for (source, model), stats in sorted(grouped.items()):
        if not any((stats["input"], stats["output"], stats["total"], stats["receipts"], stats["events"])):
            continue
        out.append({
            "Source": source,
            "Model": model,
            "Input tokens": stats["input"],
            "Output tokens": stats["output"],
            "Provider total": stats["total"],
            "Token receipts": stats["receipts"],
            "Message/events": stats["events"],
        })
    return out


def _usage_cols(row):
    return {
        "source": row.get("source", ""),
        "model": row.get("model", ""),
        "input messages": int(row.get("input_messages") or 0),
        "output messages": int(row.get("output_messages") or 0),
        "threads": int(row.get("threads") or 0),
        "input tokens": int(row.get("input_tokens") or 0),
        "output tokens": int(row.get("output_tokens") or 0),
        "thinking tokens": int(row.get("thinking_tokens") or 0),
    }


def ai_chat_expander(payload):
    totals = payload.get("totals") or {}
    breakdown = payload.get("models") or []
    with st.expander("AI chats · token usage", expanded=False):
        st.caption("Per selected Wiki period. Tokens are local-source only (Codex/Claude local); web exports report messages and threads.")
        st.markdown(
            "**Input tokens:** {it:,}  ·  **Output tokens:** {ot:,}  ·  **Thinking tokens:** {tt:,}".format(
                it=int(totals.get("input_tokens") or 0),
                ot=int(totals.get("output_tokens") or 0),
                tt=int(totals.get("thinking_tokens") or 0),
            )
        )
        st.markdown(
            "**Input messages:** {im:,}  ·  **Output messages:** {om:,}  ·  **Threads:** {th:,}".format(
                im=int(totals.get("input_messages") or 0),
                om=int(totals.get("output_messages") or 0),
                th=int(totals.get("threads") or 0),
            )
        )
        st.markdown("**By source · model**")
        if breakdown:
            st.dataframe([_usage_cols(row) for row in breakdown], width="stretch", hide_index=True)
        else:
            st.caption("No assistant usage for this selection.")


def source_group_label(name, rows):
    tokens = sum(int(row.get("token_count") or 0) for row in rows)
    input_tokens = sum(int(row.get("input_token_count") or 0) for row in rows)
    output_tokens = sum(int(row.get("output_token_count") or 0) for row in rows)
    thinking_tokens = sum(int(row.get("thinking_token_count") or 0) for row in rows)
    balance = sum(int(row.get("token_balance") or 0) for row in rows)
    unavailable = sum(1 for row in rows if row.get("token_source") == "unavailable")
    bits = [f"{name} · {len(rows):,} log rows"]
    kinds = ai_record_kind_counts(rows)
    if kinds:
        bits.append(kinds)
    if tokens:
        bits.extend([f"{tokens:,} provider tokens", f"in {input_tokens:,}", f"out {output_tokens:,}"])
        if thinking_tokens:
            bits.append(f"thinking {thinking_tokens:,}")
        if balance:
            bits.append(f"balance {balance:,}")
    if unavailable:
        bits.append(f"{unavailable:,} usage unavailable")
    return " · ".join(bits)


def event_row(a, featured=False):
    icons = {"meeting": "🎬", "x": "𝕏", "ai_chat": "💬"}
    labels = {"meeting": "meeting", "x": "x", "ai_chat": "ai chat"}
    stream = a.get("stream", "meeting")
    icon = icons.get(stream, "•")
    color = GREEN if stream != "ai_chat" else YELLOW
    if featured:
        with st.container(border=True):
            st.markdown(f"### {icon} {a['title']} {pill(labels.get(stream, stream), color)}", unsafe_allow_html=True)
            st.caption(f"{a['date']:%B %d, %Y}  ·  {a['detail']}  ·  {a['status']}")
    else:
        st.markdown(f"**{a['date']:%b %d, %Y}** — {icon} {a['title']} {pill(labels.get(stream, stream), color)}",
                    unsafe_allow_html=True)
        st.caption(f"{a['detail']}  ·  {a['status']}")


def activity_card(a, idx=0):
    stream = a.get("stream", "")
    icons = {"meeting": "🎬", "x": "𝕏", "ai_chat": "💬"}
    title = a.get("title") or "Activity"
    tags = a.get("tags") or []
    with st.container(border=True):
        st.markdown(f"**{icons.get(stream, '•')} {title}**")
        cols = st.columns([0.34, 0.22, 0.22, 0.22])
        cols[0].caption(a.get("detail") or "")
        if stream == "ai_chat":
            cols[1].caption(f"Provider tokens: {int(a.get('token_count') or 0):,}")
            cols[2].caption(f"Message/events: {int(a.get('message_count') or 0):,}")
        else:
            cols[1].caption("")
            cols[2].caption("")
        cols[3].caption(a.get("status") or "")
        if stream == "ai_chat":
            kind = ai_record_kind(a)
            if kind == "token receipt":
                st.caption("Unit: one token receipt from a local assistant session. It is token accounting, not a chat message.")
            elif kind == "message/event":
                st.caption("Unit: one private message/event from an assistant export or local session log. Text stays private.")
            else:
                st.caption("Unit: one private metadata record from an assistant source.")
            meta = []
            meta.append(f"source: {ai_source_group(a)}")
            if a.get("record_kind"):
                meta.append(f"kind: {a['record_kind']}")
            if a.get("role"):
                meta.append(f"role: {a['role']}")
            if a.get("model"):
                meta.append(f"model: {a['model']}")
            if a.get("model_source"):
                meta.append(f"model source: {a['model_source']}")
            if a.get("message_count"):
                meta.append(f"messages: {a['message_count']}")
            if a.get("is_archived"):
                meta.append("archived")
            if a.get("token_source"):
                meta.append(f"usage: {a['token_source']}")
            if a.get("token_sanity"):
                meta.append(f"token sanity: {a['token_sanity']}")
            if meta:
                st.caption(" · ".join(meta))
            st.caption(
                "provider total {total:,} · components {components:,} · balance {balance:,}".format(
                    total=int(a.get("token_count") or 0),
                    components=int(a.get("component_token_count") or 0),
                    balance=int(a.get("token_balance") or 0),
                )
            )
            st.caption(
                "input {input:,} · output {output:,} · tool {tool:,} · thinking {thinking:,} · unclassified {other:,}".format(
                    input=int(a.get("input_token_count") or 0),
                    output=int(a.get("output_token_count") or 0),
                    tool=int(a.get("tool_token_count") or 0),
                    thinking=int(a.get("thinking_token_count") or 0),
                    other=int(a.get("other_token_count") or 0),
                )
            )
        if tags:
            st.markdown(" ".join(pill(tag, YELLOW if tag == "nsfw" else GREEN) for tag in tags), unsafe_allow_html=True)
        if stream == "x":
            st.caption(f"Tweeted: {a.get('event_at') or 'unknown'} · Scraped: {a.get('collected_at') or 'unknown'}")
        if stream == "meeting" and a.get("source_record_id"):
            detail = load_meeting_detail(a["source_record_id"])
            if detail.get("transcript"):
                with st.expander("Transcript", expanded=True):
                    st.text_area("Transcript text", value=detail["transcript"], height=240, label_visibility="collapsed")
            meta = detail.get("metadata") or {}
            source = meta.get("source_path") or a.get("source_path") or ""
            archive = meta.get("archive_path") or ""
            artifact_summary = detail.get("artifact_summary") or {}
            c1, c2, c3 = st.columns(3)
            c1.caption(f"Source: {source or 'unknown'}")
            c2.caption(f"Archived: {archive or 'not archived'}")
            c3.caption(f"Extracted: {meta.get('updated_at') or a.get('collected_at') or 'unknown'}")
            st.caption(
                "video {video} · audio {audio} · frames {frames:,} · screenshots {screenshots:,} · transcript {transcript:,} chars".format(
                    video=_human_size(int(artifact_summary.get("compressed_proxy_size_bytes") or 0)),
                    audio=_human_size(int(artifact_summary.get("audio_size_bytes") or 0)),
                    frames=int(artifact_summary.get("frame_count") or 0),
                    screenshots=int(artifact_summary.get("selected_screenshots") or 0),
                    transcript=int(artifact_summary.get("transcript_chars") or 0),
                )
            )
            targets = [item for item in detail.get("output_targets", []) if item.get("exists")]
            if targets:
                cols = st.columns(min(3, len(targets)))
                for i, target_item in enumerate(targets[:3]):
                    label = target_item.get("label") or "Open artifact"
                    if cols[i % len(cols)].button(label, key=f"artifact_{idx}_{target_item.get('key')}"):
                        show_action_result(api_post("/api/palimpsest/actions/open-target", {"target": target_item.get("path")}))
            if detail.get("breakdown"):
                with st.expander("Timeline breakdown", expanded=False):
                    st.markdown(detail["breakdown"][:12000])
        target = a.get("open_target") or a.get("external_url") or a.get("source_path")
        if target:
            c1, c2 = st.columns([0.18, 0.82])
            key = f"open_{stream}_{idx}_{abs(hash((a.get('source_record_id'), target, a.get('event_at'))))}"
            if c1.button("Open source", key=key):
                show_action_result(api_post("/api/palimpsest/actions/open-target", {"target": target}))
            if stream == "meeting":
                c2.caption(target)
            elif stream == "x":
                c2.caption("X source link available.")
            elif stream == "ai_chat":
                c2.caption("Private assistant source available.")
            else:
                c2.caption(target)


def stream_day_summary(rows):
    counts = Counter(item.get("stream", "") for item in rows)
    tokens = Counter()
    input_tokens = Counter()
    output_tokens = Counter()
    tool_tokens = Counter()
    thinking_tokens = Counter()
    other_tokens = Counter()
    words = Counter()
    tagged = Counter()
    for item in rows:
        stream = item.get("stream", "")
        tokens[stream] += int(item.get("token_count") or 0)
        input_tokens[stream] += int(item.get("input_token_count") or 0)
        output_tokens[stream] += int(item.get("output_token_count") or 0)
        tool_tokens[stream] += int(item.get("tool_token_count") or 0)
        thinking_tokens[stream] += int(item.get("thinking_token_count") or 0)
        other_tokens[stream] += int(item.get("other_token_count") or 0)
        words[stream] += int(item.get("word_count") or 0)
        if item.get("tags"):
            tagged[stream] += 1
    labels = {"meeting": "Meetings", "x": "X posts", "ai_chat": "AI chat records"}
    order = ["ai_chat", "x", "meeting"]
    summary = []
    for stream in order + sorted(set(counts) - set(order)):
        if counts.get(stream):
            summary.append({
                "stream": stream,
                "label": labels.get(stream, stream),
                "count": counts[stream],
                "tokens": tokens[stream],
                "input_tokens": input_tokens[stream],
                "output_tokens": output_tokens[stream],
                "tool_tokens": tool_tokens[stream],
                "thinking_tokens": thinking_tokens[stream],
                "other_tokens": other_tokens[stream],
                "words": words[stream],
                "tagged": tagged[stream],
            })
    return summary


def summary_card(col, item, rows):
    if item["stream"] == "ai_chat":
        col.markdown("**Assistant activity**")
        col.markdown(f"### {item['count']:,} log rows")
        col.caption(ai_plain_breakdown(rows))
        return
    col.metric(item["label"], f"{item['count']:,}")


def ai_structure_panel(rows):
    if not rows:
        return
    st.caption(ai_plain_breakdown(rows))
    st.caption(
        "There are four visible sources: Codex local, Claude local, ChatGPT web export, and Claude web export. Internal parser types are only used to count message/events versus token receipts."
    )
    st.dataframe(ai_source_structure_rows(rows), width="stretch", hide_index=True)


def ai_home_card(rows):
    if not rows:
        return
    grouped = dict(grouped_activity_rows(rows, "ai_chat"))
    with st.container(border=True):
        st.markdown("**💬 AI chats**")
        st.caption("Four sources feed this: Codex local, Claude local, ChatGPT web export, and Claude web export.")
        source_notes = [
            ("Codex local", "~/.codex/sessions/**/*.jsonl", "local Codex message/events plus token receipts"),
            ("Claude local", "~/.claude/projects/**/*.jsonl and Claude Application Support", "local Claude Code/app message or session records"),
            ("ChatGPT web export", "Downloads/**/conversations*.json", "downloaded ChatGPT export conversations"),
            ("Claude web export", "Downloads/**/conversations.json", "downloaded Claude export conversations"),
        ]
        for label, source_path, note in source_notes:
            group_rows = grouped.get(label, [])
            detail = ai_record_kind_counts(group_rows) if group_rows else "no rows for this day"
            st.caption(f"{label}: {source_path} · {note} · {detail}")


def token_stats_panel():
    stats = load_token_stats()
    with st.expander("Provider token usage", expanded=False):
        view = st.segmented_control("Token grain", ["Daily", "Monthly", "Yearly"], default="Monthly", key="token_grain")
        key = (view or "Monthly").lower()
        rows = stats.get(key, [])
        if not rows:
            st.caption("No provider usage rows yet.")
            return
        st.dataframe(rows[-90:], width="stretch", hide_index=True)


# ============================ page 1: On This Day ============================
def page_on_this_day():
    idx = load_activity_index()
    view = st.segmented_control("On This Day view", ["Wiki view", "Calendar view"],
                                default="Wiki view", key="on_this_day_view")
    if view == "Calendar view":
        page_calendar()
        return
    st.markdown("### 🕰️ Wiki view")
    if not idx.get("count"):
        st.info("No dated activities found.")
        return
    lo, data_hi = date.fromisoformat(idx["min_date"]), date.fromisoformat(idx["max_date"])
    hi = max(data_hi, date.today())
    grain_col, pick_col = st.columns([2, 3])
    grain = grain_col.segmented_control("grain", ["Day", "Month", "Year", "Custom"],
                                        default="Day", key="grain",
                                        label_visibility="collapsed") or "Day"

    if grain == "Day":
        pick = pick_col.date_input("Pick a day", value=hi, min_value=lo, max_value=hi,
                                   label_visibility="collapsed")
        activity_query = {"date": pick.isoformat()}
        sel = load_activities(activity_query)
        label = f"{pick:%B %d, %Y}"
    elif grain == "Month":
        months = [(int(item[:4]), int(item[5:7])) for item in idx.get("months", [])]
        ym = pick_col.selectbox("Pick a month", months, index=len(months) - 1,
                                format_func=lambda x: f"{cal.month_name[x[1]]} {x[0]}",
                                label_visibility="collapsed")
        activity_query = {"year": ym[0], "month": ym[1]}
        sel = load_activities(activity_query)
        label = f"{cal.month_name[ym[1]]} {ym[0]}"
    elif grain == "Year":
        years = idx.get("years", [])
        y = pick_col.selectbox("Pick a year", years, index=len(years) - 1,
                               label_visibility="collapsed")
        activity_query = {"year": y}
        sel = load_activities(activity_query)
        label = str(y)
    else:
        c1, c2 = pick_col.columns(2)
        f = c1.date_input("From", value=lo, min_value=lo, max_value=hi,
                          label_visibility="collapsed")
        t = c2.date_input("To", value=hi, min_value=lo, max_value=hi,
                          label_visibility="collapsed")
        activity_query = {"from": f.isoformat(), "to": t.isoformat()}
        sel = load_activities(activity_query)
        label = f"{f:%b %d} – {t:%b %d, %Y}"

    if not sel:
        st.markdown(f"#### {label} " + pill("0 timeline item(s)", YELLOW), unsafe_allow_html=True)
        st.caption("Nothing tracked in this period.")
        return
    visible_sel = [row for row in sel if row.get("stream") != "ai_chat"]
    st.markdown(f"#### {label} " + pill(f"{len(visible_sel)} timeline item(s)", GREEN if visible_sel else YELLOW),
                unsafe_allow_html=True)
    summary = stream_day_summary(visible_sel)
    for item in summary:
        rows = [row for row in visible_sel if row.get("stream") == item["stream"]]
        label_text = f"{item['label']} · {item['count']:,} rows"
        with st.expander(label_text, expanded=False):
            for group_name, group_rows in grouped_activity_rows(rows, item["stream"]):
                if group_name:
                    with st.expander(source_group_label(group_name, group_rows), expanded=False):
                        for idx, row in enumerate(group_rows[:200]):
                            activity_card(row, idx=idx)
                        if len(group_rows) > 200:
                            st.caption(f"Showing first 200 of {len(group_rows):,} rows.")
                else:
                    for idx, row in enumerate(group_rows[:200]):
                        activity_card(row, idx=idx)
                    if len(group_rows) > 200:
                        st.caption(f"Showing first 200 of {len(group_rows):,} rows.")
    ai_chat_expander(load_ai_usage(activity_query))


# ============================ On This Day subview: Calendar ============================
def page_calendar():
    idx = load_activity_index()
    months = [(int(item[:4]), int(item[5:7])) for item in idx.get("months", [])] or \
        [(date.today().year, date.today().month)]
    st.session_state.setdefault("cal_idx", len(months) - 1)
    st.session_state.cal_idx = max(0, min(st.session_state.cal_idx, len(months) - 1))
    year, month = months[st.session_state.cal_idx]
    cal_payload = api_get(f"/api/palimpsest/calendar?{urlencode({'year': year, 'month': month})}", {"day_counts": {}})
    counts = {
        date.fromisoformat(day): sum(count for stream, count in streams.items() if stream != "ai_chat")
        for day, streams in cal_payload.get("day_counts", {}).items()
    }

    st.caption("Boxes count visible timeline items. AI chat token usage stays inside the selected-period dropdown.")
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
        day_rows = load_activities({"date": d.isoformat()})
        visible_day_rows = [row for row in day_rows if row.get("stream") != "ai_chat"]
        st.divider()
        st.markdown(f"#### {d:%A, %B %d, %Y} " + pill(f"{len(visible_day_rows)} activity", GREEN),
                    unsafe_allow_html=True)
        for item in stream_day_summary(visible_day_rows):
            rows = [row for row in visible_day_rows if row.get("stream") == item["stream"]]
            label_text = f"{item['label']} · {item['count']:,} rows"
            with st.expander(label_text, expanded=True):
                for group_name, group_rows in grouped_activity_rows(rows, item["stream"]):
                    if group_name:
                        with st.expander(source_group_label(group_name, group_rows), expanded=False):
                            for idx, row in enumerate(group_rows[:200]):
                                activity_card(row, idx=idx)
                            if len(group_rows) > 200:
                                st.caption(f"Showing first 200 of {len(group_rows):,} rows.")
                    else:
                        for idx, row in enumerate(group_rows[:200]):
                            activity_card(row, idx=idx)
                        if len(group_rows) > 200:
                            st.caption(f"Showing first 200 of {len(group_rows):,} rows.")
        ai_chat_expander(load_ai_usage({"date": d.isoformat()}))
        if not visible_day_rows:
            st.caption("No tracked activity this day.")


# ============================ page 2: Tools ============================
TOOLS = [("aichat", "💬", "AI Chat Sync"), ("meeting", "🎬", "Meeting Extractor"),
         ("x", "𝕏", "X Scraper"),
         ("switchboard", "🔀", "Switchboard Sync"), ("agentops", "🛠️", "Agent Ops Sync"),
         ]


def what(text):
    st.markdown(f"**What this is:** {text}")


def metrics(pairs):
    if not pairs:
        st.caption("No metrics available yet.")
        return
    cols = st.columns(len(pairs))
    for c, (label, val) in zip(cols, pairs):
        c.metric(label, val)


def tool_payload(tool):
    return api_get(f"/api/palimpsest/tool/{tool}", {"metrics": []})


def actions_payload():
    return api_get("/api/palimpsest/actions", {"actions": []})


def tool_metric(tool, label, fallback=0):
    for item in tool_payload(tool).get("metrics", []):
        if item.get("label") == label:
            return item.get("value", fallback)
    return fallback


def fmt_num(value):
    return f"{int(value):,}" if isinstance(value, int) or str(value).isdigit() else value


def show_action_result(result):
    if result.get("error"):
        st.error(result["error"])
    elif result.get("status") == "blocked":
        st.warning(result.get("reason", "Blocked."))
    elif result.get("status") == "opened":
        st.success("Opened source.")
    else:
        st.success(f"Started: {result.get('action_id', 'action')}")


def action_history(filter_text=""):
    payload = actions_payload()
    actions = payload.get("actions", [])
    if filter_text:
        filters = filter_text if isinstance(filter_text, (list, tuple, set)) else [filter_text]
        actions = [
            item for item in actions
            if any(text in item.get("action_type", "") or text in item.get("action_id", "") for text in filters)
        ]
    st.markdown("##### Action status")
    if not actions:
        st.caption("No actions recorded yet.")
        return
    running = any(item.get("status") == "running" for item in actions)
    rows = []
    for item in actions[:8]:
        rows.append({
            "Action": item.get("display_name") or item.get("action_type"),
            "ID": item.get("action_id"),
            "Status": item.get("status"),
            "Started": item.get("created_at"),
            "Updated": item.get("updated_at"),
            "PID": item.get("pid") or "",
            "Output video": item.get("output_video") or "",
            "Output exists": "yes" if item.get("output_video_exists") else "",
        })
    st.dataframe(rows, width="stretch", hide_index=True)
    with st.expander("Raw action logs", expanded=False):
        chosen = st.selectbox("Action log", actions[:8], format_func=lambda item: f"{item.get('status')} · {item.get('display_name')} · {item.get('action_id')}")
        if chosen:
            if chosen.get("output_targets"):
                st.markdown("##### Outputs")
                for target in chosen["output_targets"]:
                    cols = st.columns([0.22, 0.58, 0.2])
                    cols[0].caption(target.get("label") or target.get("key"))
                    cols[1].caption(target.get("path") or "")
                    if cols[2].button("Open", key=f"action_output_{chosen.get('action_id')}_{target.get('key')}", disabled=not target.get("exists")):
                        show_action_result(api_post("/api/palimpsest/actions/open-target", {"target": target.get("path")}))
            if chosen.get("stdout_tail"):
                st.code(chosen["stdout_tail"][-1200:], language="text")
            if chosen.get("stderr_tail"):
                st.code(chosen["stderr_tail"][-1200:], language="text")
    if running:
        components.html("<script>setTimeout(() => window.parent.location.reload(), 5000)</script>", height=0)


def tool_meeting():
    st.markdown("## 🎬 Meeting Extractor")
    what("Your screen-recorded meetings, turned into audio, transcript and screenshots.")
    meetings = load_meeting_activities()
    metrics([("Extracted meetings", len(meetings)), ("New Desktop files", len(st.session_state.get("desktop_scan", [])))])
    st.markdown("##### Library (already extracted)")
    if meetings:
        for a in meetings[::-1]:
            st.markdown(f"🎬 **{a['date']:%b %d}** — {a['title']}  ·  {a['detail']}  ·  {a.get('status', '')}")
            target = a.get("open_target") or a.get("source_path")
            if target:
                st.caption(target)
    else:
        st.warning("No extracted meetings returned by the live Palimpsest API.")

    st.markdown("##### New files to import")
    if st.button("🔍 Scan Desktop for recordings", width="stretch"):
        st.session_state.desktop_scan = scan_desktop_videos()
    found = st.session_state.get("desktop_scan")
    if found is not None:
        st.markdown("##### Found on Desktop " + pill(f"{len(found)} file(s)",
                    GREEN if found else YELLOW), unsafe_allow_html=True)
        for f in found:
            st.markdown(f"🎥 **{f['name']}**  ·  {f['size']}  ·  {f['modified']}")
        if found:
            choice = st.selectbox("Recording", found, format_func=lambda item: f"{item['name']} · {item['size']}")
            if st.button("▶ Start extraction", type="primary", width="stretch"):
                show_action_result(api_post("/api/palimpsest/actions/meeting/start", {"path": choice["path"]}))
        if not found:
            st.caption("No .mov/.mp4/.mkv/.m4v files on the Desktop right now.")
    path = st.text_input("…or add a file/folder path directly",
                         placeholder="/Users/p/Desktop/screen-recording-….mov")
    if st.button("▶ Start from path", type="primary") and path.strip():
        show_action_result(api_post("/api/palimpsest/actions/meeting/start", {"path": path.strip()}))
    action_history("meeting")


def tool_x():
    st.markdown("## X Scraper")
    what("One local X/Twit collector: fresh posts, comments, Palimpsest export and dated timeline rows.")
    metrics([("Posts", fmt_num(tool_metric("x", "Posts", 0))),
             ("Comments", fmt_num(tool_metric("x", "Comments", 0))),
             ("Thread chunks", fmt_num(tool_metric("x", "Thread chunks", 0))),
             ("Latest", tool_metric("x", "Latest", "none"))])
    if st.button("⤓ Collect fresh X", type="primary", width="stretch"):
        show_action_result(api_post("/api/palimpsest/actions/x/sync", {}))
    action_history(["x", "twitter"])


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
    payload = tool_payload("aichat")
    metrics([(item.get("label", ""), item.get("value", "")) for item in payload.get("metrics", [])])
    s = st.columns(2)
    if s[0].button("1 · Local pull", type="primary", width="stretch"):
        show_action_result(api_post("/api/palimpsest/actions/aichat/local-pull", {}))
    if s[1].button("2 · .47 pull 🔒", width="stretch", disabled=True):
        show_action_result(api_post("/api/palimpsest/actions/aichat/dot47-pull", {}))
    st.markdown("**3 · Web chats**")
    root = st.text_input("OpenAI/Claude export folder or ZIP root",
                         value="/Users/p/Downloads",
                         placeholder="/Users/p/Downloads/claude-export")
    if st.button("➕ Pull export root", type="primary") and root.strip():
        show_action_result(api_post("/api/palimpsest/actions/aichat/add-export-root", {"path": root.strip()}))
    action_history("aichat")


TOOL_FN = {"meeting": tool_meeting, "x": tool_x, "switchboard": tool_switchboard,
           "agentops": tool_agentops, "aichat": tool_aichat}


def page_tools():
    st.session_state.setdefault("tool", "aichat")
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
PAGES = ["🕰️ On This Day", "🧰 Tools", "📚 Sources"]
if "data_gate" not in st.session_state:
    st.session_state.data_gate = load_data_gate()
css()
st.markdown("## 📜 Palimpsest " + gate_pills("palimpsest"), unsafe_allow_html=True)
page = st.segmented_control("nav", PAGES, default=PAGES[0], key="page",
                            label_visibility="collapsed") or PAGES[0]
st.divider()
if page == PAGES[0]:
    page_on_this_day()
elif page == PAGES[1]:
    page_tools()
else:
    page_sources()
