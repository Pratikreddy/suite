from pathlib import Path

from twit.browser import close_browser, open_browser
from twit.config import TwitConfig
from twit.db import TwitDB
from twit.legacy import import_legacy
from twit.reports import latest_report, write_run_report


FIXTURE = Path(__file__).parent / "fixtures" / "legacy"


def test_default_runtime_paths_are_under_runtime():
    config = TwitConfig()
    assert config.db_path.as_posix().endswith("runtime/db/twit.db")
    assert config.export_dir.as_posix().endswith("runtime/exports/palimpsest")
    assert config.runs_dir.as_posix().endswith("runtime/runs")


def test_runtime_env_rebases_default_child_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("TWIT_RUNTIME_DIR", str(tmp_path / "runtime"))
    config = TwitConfig()
    assert config.runtime_root == tmp_path / "runtime"
    assert config.db_path == tmp_path / "runtime" / "db" / "twit.db"
    assert config.export_dir == tmp_path / "runtime" / "exports" / "palimpsest"


def test_browser_commands_support_dry_run():
    config = TwitConfig()
    opened = open_browser(config, dry_run=True)
    closed = close_browser(config, dry_run=True)
    assert opened["dry_run"] is True
    assert "remote-debugging-port=9222" in " ".join(opened["command"])
    assert closed["dry_run"] is True


def test_report_latest_uses_runtime_report_files(tmp_path):
    db = TwitDB(tmp_path / "twit.db")
    result = import_legacy(db, FIXTURE)
    report = write_run_report(db, result["run_id"], tmp_path / "runs")
    latest = latest_report(tmp_path / "runs")
    assert Path(report["report_md"]).exists()
    assert latest is not None
    assert latest["run"]["id"] == result["run_id"]
