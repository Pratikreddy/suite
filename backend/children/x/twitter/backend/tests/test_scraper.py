from twit.scraper import TwitCollector


class _FakeSeeNewPosts:
    def __init__(self, events):
        self.events = events

    def click(self, **_kwargs):
        self.events.append("click-see-new-posts")


class _FakePage:
    def __init__(self, url):
        self.url = url
        self.events = []

    def bring_to_front(self):
        self.events.append("bring-to-front")

    def goto(self, url, **_kwargs):
        self.events.append(("goto", url))
        self.url = url

    def evaluate(self, script):
        self.events.append(("evaluate", script))

    def get_by_text(self, text, exact=False):
        self.events.append(("get-by-text", text, exact))
        return _FakeSeeNewPosts(self.events)


class _FakeContext:
    def __init__(self, pages):
        self.pages = pages

    def new_page(self):
        page = _FakePage("about:blank")
        self.pages.append(page)
        return page


def test_find_or_open_profile_reloads_existing_profile_at_top():
    page = _FakePage("https://x.com/pratikredy")
    context = _FakeContext([page])
    collector = TwitCollector(db=None, cdp_url="http://127.0.0.1:9222", profile_url="https://x.com/pratikredy")

    found = collector._find_or_open_profile(context)

    assert found is page
    assert page.events[0] == "bring-to-front"
    assert ("goto", "https://x.com/pratikredy") in page.events
    assert ("evaluate", "window.scrollTo(0, 0)") in page.events
    assert "click-see-new-posts" in page.events


class _FakeDB:
    def __init__(self, runs, stats):
        self.runs = runs
        self._stats = stats

    def list_runs(self, limit=20):
        return self.runs[:limit]

    def stats(self):
        return self._stats


def test_resolve_cutoff_reuses_latest_unfinished_run_before_completed_run():
    db = _FakeDB(
        [
            {
                "kind": "twit-incremental",
                "status": "stopped",
                "metadata_json": '{"cutoff":"2026-05-14T14:35:15+00:00"}',
            },
            {
                "kind": "twit-incremental",
                "status": "completed",
                "metadata_json": '{"cutoff":"2026-05-28T00:15:03+00:00"}',
            },
        ],
        {"latest_post_timestamp": "2026-05-28T00:15:03.000Z"},
    )
    collector = TwitCollector(db=db, cdp_url="http://127.0.0.1:9222", profile_url="https://x.com/pratikredy")

    assert collector._resolve_cutoff().isoformat() == "2026-05-14T14:35:15+00:00"


def test_resolve_cutoff_ignores_old_unfinished_runs_after_completed_run():
    db = _FakeDB(
        [
            {
                "kind": "twit-incremental",
                "status": "completed",
                "metadata_json": '{"cutoff":"2026-05-28T00:15:03+00:00"}',
            },
            {
                "kind": "twit-incremental",
                "status": "stopped",
                "metadata_json": '{"cutoff":"2026-05-14T14:35:15+00:00"}',
            },
        ],
        {"latest_post_timestamp": "2026-05-28T00:15:03.000Z"},
    )
    collector = TwitCollector(db=db, cdp_url="http://127.0.0.1:9222", profile_url="https://x.com/pratikredy")

    assert collector._resolve_cutoff().isoformat() == "2026-05-28T00:15:03+00:00"
