from pathlib import Path

import twit.cli as cli
from twit.cli import main


FIXTURE = Path(__file__).parent / "fixtures" / "legacy"


def test_cli_init_import_status_export(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("TWIT_RUNTIME_DIR", str(tmp_path / "runtime"))
    db_path = tmp_path / "twit.db"
    assert main(["--db-path", str(db_path), "db", "init"]) == 0
    assert main(["--db-path", str(db_path), "import", "legacy", "--source-dir", str(FIXTURE)]) == 0
    assert main(["--db-path", str(db_path), "status", "--json"]) == 0
    assert main(["--db-path", str(db_path), "export", "palimpsest", "--export-dir", str(tmp_path / "export")]) == 0
    output = capsys.readouterr().out
    assert "threads_written" in output


def test_collect_close_browser_runs_after_failed_collect(tmp_path, monkeypatch):
    monkeypatch.setenv("TWIT_RUNTIME_DIR", str(tmp_path / "runtime"))
    db_path = tmp_path / "twit.db"
    closed = {}

    class FailingCollector:
        def __init__(self, *_args, **_kwargs):
            pass

        def collect_incremental(self, **_kwargs):
            raise RuntimeError("boom")

    def fake_close_browser(_config):
        closed["called"] = True
        return {"ok": True}

    monkeypatch.setattr(cli, "TwitCollector", FailingCollector)
    monkeypatch.setattr(cli, "close_browser", fake_close_browser)

    try:
        main([
            "--db-path",
            str(db_path),
            "collect",
            "incremental",
            "--close-browser",
        ])
    except RuntimeError:
        pass

    assert closed["called"] is True


def test_collect_fresh_opens_exports_reports_and_closes(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("TWIT_RUNTIME_DIR", str(tmp_path / "runtime"))
    db_path = tmp_path / "twit.db"
    calls = []

    class PassingCollector:
        def __init__(self, *_args, **_kwargs):
            pass

        def collect_incremental(self, **_kwargs):
            calls.append(("collect", _kwargs))
            return {
                "run_id": "fresh-run",
                "status": "completed",
                "posts_saved": 1,
                "duplicates": 0,
                "failures": 0,
                "cutoff_hits": 0,
                "overlap_scrolls": 0,
                "replies_saved": 0,
                "error": None,
            }

    def fake_open_browser(_config):
        calls.append(("open", None))
        return {"ok": True, "pid": 123}

    def fake_close_browser(_config):
        calls.append(("close", None))
        return {"ok": True, "closed_pids": [123]}

    def fake_cdp_reachable(_url):
        return True

    def fake_export(_db, export_dir):
        calls.append(("export", str(export_dir)))
        return {"threads_written": 1}

    def fake_write_report(_db, run_id, runs_dir, extra=None):
        calls.append(("report", extra))
        return {"run_id": run_id, "report_md": str(runs_dir / run_id / "report.md")}

    monkeypatch.setattr(cli, "TwitCollector", PassingCollector)
    monkeypatch.setattr(cli, "open_browser", fake_open_browser)
    monkeypatch.setattr(cli, "close_browser", fake_close_browser)
    monkeypatch.setattr(cli, "cdp_reachable", fake_cdp_reachable)
    monkeypatch.setattr(cli, "export_palimpsest", fake_export)
    monkeypatch.setattr(cli, "write_run_report", fake_write_report)

    assert main(["--db-path", str(db_path), "collect", "fresh"]) == 0
    output = capsys.readouterr().out

    assert [call[0] for call in calls] == ["open", "collect", "export", "report", "close"]
    assert '"browser_open"' in output
    assert '"browser_close"' in output
    assert calls[3][1]["command"] == "collect fresh"
    assert calls[1][1]["overlap_scrolls_to_stop"] == 15
    assert calls[1][1]["max_reply_scrolls"] == 6
    assert calls[1][1]["max_replies_per_post"] == 80
