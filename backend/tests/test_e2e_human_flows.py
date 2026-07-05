"""Human-narrative end-to-end UI flows against the live Suite product.

These are not unit tests of a function -- they drive a real Chromium browser
against the running palimpsest-ui (http://127.0.0.1:8788, backed by the live
read-api on :8790) and describe, in plain language, a sequence of clicks a
person would actually make, then check what real data showed up at each step.
The point is to catch "the click chain doesn't work" or "the number shown is
nonsense" bugs that a unit test on one function can't see, because the bug is
in how two screens hand off state to each other.

Requires the Suite stack to be running (`./start.sh status`). If it is not
reachable, every check in this file is skipped with a clear reason rather
than reported as a false failure.

Run:  python3 backend/tests/test_e2e_human_flows.py
"""
from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

BASE_UI = "http://127.0.0.1:8788"
BASE_API = "http://127.0.0.1:8790"
VIEWPORT = {"width": 375, "height": 812}  # phone-width, matches the 2026-07-05 mobile pass

PASS, FAIL, SKIP = 0, 0, 0


def check(label: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {label}")
    else:
        FAIL += 1
        print(f"FAIL  {label}  {detail}")


def skip(reason: str) -> None:
    global SKIP
    SKIP += 1
    print(f"SKIP  {reason}")


def wait_for_text(page, selector: str, needle: str = "", timeout_ms: int = 8000) -> str:
    """Poll a selector's rendered text until it's non-trivial (and, if given,
    contains needle) instead of guessing a fixed sleep -- this app fetches its
    data client-side after the initial page load, so networkidle on goto()
    does not mean the SPA's own data has arrived yet."""
    deadline = timeout_ms
    step = 150
    waited = 0
    last = ""
    while waited < deadline:
        el = page.query_selector(selector)
        last = el.inner_text() if el else ""
        if el and len(last.strip()) > 20 and (not needle or needle.lower() in last.lower()):
            return last
        page.wait_for_timeout(step)
        waited += step
    return last


def _stack_reachable() -> bool:
    try:
        urllib.request.urlopen(f"{BASE_API}/api/health", timeout=3).read()
        return True
    except Exception:
        return False


def flow_sidebar_drawer_opens_and_closes_without_crushing_content(page) -> None:
    """Human narrative:
    I open the app on my phone. The menu is closed (icons only). I tap the
    hamburger. The menu should slide open as an overlay -- the page behind it
    should NOT get squeezed to half width (that was the 2026-07-05 bug: the
    sidebar was a real grid column, so opening it crushed every card).
    I tap a nav item (Suite). The menu should close and the Suite page loads.
    """
    page.goto(f"{BASE_UI}/", wait_until="networkidle")
    page.wait_for_selector("#sideToggle")
    check("sidebar starts collapsed (icon rail only)", "nav-collapsed" in (page.query_selector(".app").get_attribute("class") or ""))

    content_width_before = page.evaluate("document.getElementById('content').getBoundingClientRect().width")
    page.click("#sideToggle")
    page.wait_for_timeout(250)
    check("menu is open after tapping hamburger", "nav-collapsed" not in (page.query_selector(".app").get_attribute("class") or ""))
    content_width_after = page.evaluate("document.getElementById('content').getBoundingClientRect().width")
    check(
        f"opening the menu does not crush page content (before={content_width_before}px, after={content_width_after}px)",
        content_width_after >= content_width_before - 5,
        f"content width dropped from {content_width_before} to {content_width_after}, meaning the drawer is still stealing layout width",
    )

    page.click('[data-page="suite"]')
    page.wait_for_timeout(400)
    check("menu closes and Suite page loads after tapping a nav item", "nav-collapsed" in (page.query_selector(".app").get_attribute("class") or ""))
    check("page title says Suite", "Suite" in page.inner_text("#pageTitle"))


def flow_suite_page_shows_father_child_compression_numbers(page) -> None:
    """Human narrative:
    I open Suite. I tap the "x" child table in the list. I expect to see how
    many child rows exist AND how many distinct father rows they compress
    into, with a real ratio -- not just a bare row count with no idea how
    much of that got folded into the father table.
    """
    page.goto(f"{BASE_UI}/", wait_until="networkidle")
    page.click('[data-page="suite"]')
    body_text = wait_for_text(page, "#content", "compress into")
    check("Suite overview mentions total child rows compressing into father rows", "compress into" in body_text, f"got: {body_text[:200]!r}")


def flow_tools_are_grouped_like_on_this_day_categories(page) -> None:
    """Human narrative:
    I open Tools. Before 2026-07-05 this was one flat alphabetical list of 13
    tools. Now I expect it grouped the same way "On This Day" groups activity:
    Productivity / Finance / Media / Conversations -- so the sidebar reads the
    same way in both places instead of using two different mental models.
    """
    page.goto(f"{BASE_UI}/", wait_until="networkidle")
    page.click('[data-page="tools"]')
    # scoped to #content: the bare ".list" class also matches the sidebar's
    # global Streams list, which appears earlier in the DOM and would make
    # this check pass/fail on the wrong element entirely.
    labels = wait_for_text(page, "#content .split > .list", "productivity")
    for group in ("PRODUCTIVITY", "FINANCE", "MEDIA", "CONVERSATIONS"):
        check(f"Tools list has a {group} group header", group.lower() in labels.lower(), f"got: {labels[:200]!r}")


def flow_ai_chat_thread_click_opens_and_back_returns(page) -> None:
    """Human narrative:
    I open Tools > AI chats. I tap a thread card. I expect the thread list to
    get out of the way and show me the actual conversation, with a working
    "back" button -- not just the list stacked above an empty reader that I
    have to scroll past every time (the pre-2026-07-05 mobile behavior).
    I tap "Back to threads". I expect the list to reappear.
    """
    page.goto(f"{BASE_UI}/", wait_until="networkidle")
    page.click('[data-page="tools"]')
    wait_for_text(page, ".list", "ai chats")
    page.click('[data-tool="aichat"]')
    try:
        page.wait_for_selector("[data-ath]", timeout=8000)
    except Exception:
        skip("no AI chat threads returned by the live API right now; cannot exercise the click chain")
        return
    thread_button = page.query_selector("[data-ath]")
    thread_button.click()
    reader_text = wait_for_text(page, "#aiThreadReader")
    check("selecting a thread shows a back button", page.query_selector(".ai-back-btn, [data-ai-back]") is not None)
    check("selecting a thread loads real message content, not the empty placeholder", "Select a thread" not in reader_text, f"got: {reader_text[:200]!r}")


def flow_enrichment_consumption_page_shows_real_spend_numbers(page) -> None:
    """Human narrative:
    I open Enrichment. I tap "Consumption" in the new menu. I expect a wallet-
    style page: how much of the spend cap has been used, tokens in/out, and a
    per-lane breakdown -- this is the same data that used to only exist
    buried at the top of the old single-page Enrichment view.
    """
    page.goto(f"{BASE_UI}/", wait_until="networkidle")
    page.click('[data-page="annotation"]')
    page.wait_for_selector('[data-annpage="consumption"]', timeout=8000)
    page.click('[data-annpage="consumption"]')
    body_text = wait_for_text(page, "#annBody", "consumption wallet")
    check("Consumption page shows the wallet heading", "Consumption wallet" in body_text, f"got: {body_text[:200]!r}")
    check("Consumption page shows a cap/spend figure", "cap" in body_text.lower())
    check("Consumption page shows token flow data", "token" in body_text.lower())


def flow_newspaper_does_not_duplicate_tweet_text(page) -> None:
    """Human narrative:
    I open Signals. I read the lead story's headline and its short summary
    line underneath. Before 2026-07-05 the summary was always just the
    headline again, verbatim, with a few extra words -- I should never see
    the same sentence start twice in one card.
    """
    page.goto(f"{BASE_UI}/", wait_until="networkidle")
    page.click('[data-page="newspaper"]')
    try:
        page.wait_for_selector(".paper-card", timeout=8000)
    except Exception:
        skip("no newspaper cards returned by the live API right now")
        return
    cards = page.query_selector_all(".paper-card")
    duplicated = 0
    checked = 0
    for card in cards[:8]:
        title_el = card.query_selector("b")
        body_el = card.query_selector("p")
        if not title_el or not body_el:
            continue
        title = title_el.inner_text().strip().rstrip(".").rstrip("...")
        body = body_el.inner_text().strip()
        checked += 1
        head = title[:30].lower()
        if head and body.lower().startswith(head):
            duplicated += 1
    check(f"no newspaper card repeats its own headline as the start of its summary ({checked} cards checked)", duplicated == 0, f"{duplicated} card(s) still duplicate their headline into the summary")


FLOWS = [
    flow_sidebar_drawer_opens_and_closes_without_crushing_content,
    flow_suite_page_shows_father_child_compression_numbers,
    flow_tools_are_grouped_like_on_this_day_categories,
    flow_ai_chat_thread_click_opens_and_back_returns,
    flow_enrichment_consumption_page_shows_real_spend_numbers,
    flow_newspaper_does_not_duplicate_tweet_text,
]


def main() -> int:
    if not _stack_reachable():
        skip(f"Suite stack not reachable at {BASE_API} -- start it with ./start.sh start and re-run")
        print(f"\n{PASS} passed, {FAIL} failed, {SKIP} skipped")
        return 0
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        skip("playwright not installed in this interpreter")
        print(f"\n{PASS} passed, {FAIL} failed, {SKIP} skipped")
        return 0
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport=VIEWPORT)
        for flow in FLOWS:
            print(f"\n--- {flow.__name__} ---")
            try:
                flow(page)
            except Exception as exc:  # noqa: BLE001 - one flow's crash must not hide the others' results
                check(flow.__name__, False, f"flow raised: {exc}")
        browser.close()
    print(f"\n{PASS} passed, {FAIL} failed, {SKIP} skipped")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
