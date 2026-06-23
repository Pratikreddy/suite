from twit.utils import canonical_status_url, progress_percent


def test_canonical_status_url_strips_query():
    assert canonical_status_url("https://x.com/user/status/123?s=20") == "https://x.com/user/status/123"


def test_progress_percent_bounds():
    assert progress_percent(5, 10) == 50.0
    assert progress_percent(11, 10) == 100.0
    assert progress_percent(0, 0) == 0.0

