from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from .browser import close_browser, open_browser
from .config import TwitConfig, resolve_path
from .db import TwitDB
from .export import export_palimpsest
from .legacy import import_legacy
from .reports import latest_report, write_run_report
from .scraper import TwitCollector, cdp_reachable


def print_json(payload: object) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def build_parser() -> argparse.ArgumentParser:
    defaults = TwitConfig()
    parser = argparse.ArgumentParser(description="Twit local-private X archive tool.")
    parser.add_argument("--db-path", default=str(defaults.db_path))
    sub = parser.add_subparsers(dest="command", required=True)

    setup = sub.add_parser("setup", help="Create runtime folders, initialize DB, and optionally import legacy data.")
    setup.add_argument("--no-import", action="store_true")
    setup.add_argument("--legacy-source-dir", default=str(defaults.legacy_source_dir))

    doctor = sub.add_parser("doctor", help="Check local Twit environment.")
    doctor.add_argument("--json", action="store_true")
    doctor.add_argument("--cdp-url", default=defaults.cdp_url)

    browser = sub.add_parser("browser", help="Dedicated CDP Chrome commands.")
    browser_sub = browser.add_subparsers(dest="browser_command", required=True)
    browser_open = browser_sub.add_parser("open", help="Open dedicated CDP Chrome.")
    browser_open.add_argument("--dry-run", action="store_true")
    browser_open.add_argument("--headless", action="store_true", help="Same saved profile, no visible window.")
    browser_close = browser_sub.add_parser("close", help="Close dedicated CDP Chrome.")
    browser_close.add_argument("--dry-run", action="store_true")

    db_cmd = sub.add_parser("db", help="Database commands.")
    db_sub = db_cmd.add_subparsers(dest="db_command", required=True)
    db_sub.add_parser("init", help="Create or update schema.")

    import_cmd = sub.add_parser("import", help="Import commands.")
    import_sub = import_cmd.add_subparsers(dest="import_command", required=True)
    legacy = import_sub.add_parser("legacy", help="Import legacy xscrapin JSONL.")
    legacy.add_argument("--source-dir", default=str(defaults.legacy_source_dir))
    legacy.add_argument("--archive", action="store_true")
    legacy.add_argument("--archive-dir", default=str(defaults.archive_dir))

    official = sub.add_parser("import-archive", help="One-time import of the official X data-export archive (zip or extracted dir): full text, exact timestamps, stats, and original-quality media.")
    official.add_argument("archive_path")
    official.add_argument("--media-root", default=None, help="Where to place original-quality media files (defaults to the suite X media root).")
    official.add_argument("--no-media-copy", action="store_true", help="Import posts only; skip placing archive media files.")

    collect = sub.add_parser("collect", help="Collection commands.")
    collect_sub = collect.add_subparsers(dest="collect_command", required=True)
    incremental = collect_sub.add_parser("incremental", help="Collect new posts and comments in one pass.")
    incremental.add_argument("--cdp-url", default=defaults.cdp_url)
    incremental.add_argument("--profile-url", default=defaults.profile_url)
    incremental.add_argument("--max-posts", type=int, default=100)
    incremental.add_argument("--cutoff-hits-to-stop", type=int, default=5)
    incremental.add_argument("--overlap-scrolls-to-stop", type=int, default=3)
    incremental.add_argument("--max-reply-scrolls", type=int, default=8)
    incremental.add_argument("--max-replies-per-post", type=int, default=50)
    incremental.add_argument("--cutoff-timestamp")
    incremental.add_argument("--export", action="store_true", help="Export Palimpsest artifacts after collection.")
    incremental.add_argument("--close-browser", action="store_true", help="Close the dedicated CDP Chrome after collection.")
    fresh = collect_sub.add_parser("fresh", help="One-button open, collect, export, report, and close.")
    fresh.add_argument("--cdp-url", default=defaults.cdp_url)
    fresh.add_argument("--profile-url", default=defaults.profile_url)
    fresh.add_argument("--max-posts", type=int, default=100)
    fresh.add_argument("--cutoff-hits-to-stop", type=int, default=5)
    fresh.add_argument("--overlap-scrolls-to-stop", type=int, default=15)
    fresh.add_argument("--max-reply-scrolls", type=int, default=6)
    fresh.add_argument("--max-replies-per-post", type=int, default=80)
    fresh.add_argument("--cutoff-timestamp")
    fresh.add_argument("--no-export", action="store_true", help="Skip Palimpsest export after collection.")
    fresh.add_argument("--skip-screenshots", action="store_true", help="Skip cropped screenshot capture after collection.")
    fresh.add_argument("--keep-browser-open", action="store_true", help="Leave dedicated CDP Chrome open after collection.")
    screenshots = collect_sub.add_parser("screenshots", help="Backfill cropped tweet screenshots for existing posts.")
    screenshots.add_argument("--cdp-url", default=defaults.cdp_url)
    screenshots.add_argument("--profile-url", default=defaults.profile_url)
    screenshots.add_argument("--max-posts", type=int, default=100)
    screenshots.add_argument("--screenshots-dir", default=str(defaults.screenshots_dir))
    media = collect_sub.add_parser("media", help="Backfill DOM links/images/videos for existing posts.")
    media.add_argument("--cdp-url", default=defaults.cdp_url)
    media.add_argument("--profile-url", default=defaults.profile_url)
    media.add_argument("--max-posts", type=int, default=100)
    media.add_argument("--source", choices=("browser", "vxtwitter"), default="browser")
    recapture = collect_sub.add_parser("recapture", help="One-time equalizer: re-visit every stored post with the richest extractor (stats, repost/quote structure, media, replies). Keeps old versions.")
    recapture.add_argument("--cdp-url", default=defaults.cdp_url)
    recapture.add_argument("--profile-url", default=defaults.profile_url)
    recapture.add_argument("--max-posts", type=int, default=0, help="0 = every stored post")
    recapture.add_argument("--max-reply-scrolls", type=int, default=6)
    recapture.add_argument("--max-replies-per-post", type=int, default=80)
    recapture.add_argument("--oldest-first", action="store_true")
    recapture.add_argument("--workers", type=int, default=2,
                            help="Parallel pages against the same headless browser (1-8). "
                                 "Default lowered from 4 to 2 after the 2026-07-04 incident: "
                                 "an 8GB laptop under 4 workers hit heavy Chrome renderer churn "
                                 "and browser/context death mid-run.")
    recapture.add_argument("--headless", action="store_true", help="Open the dedicated Chrome headless if not already running.")
    recapture.add_argument("--keep-browser-open", action="store_true")
    recapture.add_argument("--force-full", action="store_true",
                            help="Re-queue every stored post regardless of when it was last recaptured. "
                                 "Without this, only posts never recaptured (or last recaptured more than "
                                 "--resume-max-age-hours ago) are queued, so a stopped/restarted run does not "
                                 "redo already-completed posts.")
    recapture.add_argument("--resume-max-age-hours", type=float, default=12.0,
                            help="With resume (default), skip posts recaptured within this many hours.")
    recapture.add_argument("--max-consecutive-failures", type=int, default=8,
                            help="Abort the run if this many post attempts fail in a row without a success "
                                 "in between -- treats systemic breakage (e.g. browser/context closed) as a "
                                 "run-level stop instead of silently counting thousands of per-post failures.")

    status = sub.add_parser("status", help="Show current run and database status.")
    status.add_argument("--json", action="store_true")

    watch = sub.add_parser("watch", help="Poll current run status.")
    watch.add_argument("--interval", type=float, default=5.0)
    watch.add_argument("--json", action="store_true")

    runs = sub.add_parser("runs", help="List or show runs.")
    runs.add_argument("--run-id")
    runs.add_argument("--limit", type=int, default=20)
    runs.add_argument("--json", action="store_true")

    report = sub.add_parser("report", help="Run report commands.")
    report_sub = report.add_subparsers(dest="report_command", required=True)
    latest = report_sub.add_parser("latest", help="Show latest report.")
    latest.add_argument("--json", action="store_true")

    export_cmd = sub.add_parser("export", help="Export commands.")
    export_sub = export_cmd.add_subparsers(dest="export_command", required=True)
    pal = export_sub.add_parser("palimpsest", help="Export Palimpsest artifacts.")
    pal.add_argument("--export-dir", default=str(defaults.export_dir))

    api_cmd = sub.add_parser("api", help="Start read-only API.")
    api_cmd.add_argument("--host", default="127.0.0.1")
    api_cmd.add_argument("--port", type=int, default=8765)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = TwitConfig()
    db = TwitDB(resolve_path(args.db_path, config.db_path))

    if args.command == "setup":
        ensure_runtime_dirs(config)
        db.init()
        result = {"ok": True, "db_path": str(db.path), "runtime_root": str(config.runtime_root)}
        if not args.no_import:
            result["legacy_import"] = import_legacy(
                db,
                Path(args.legacy_source_dir),
                config.archive_dir,
            )
            write_run_report(
                db,
                result["legacy_import"]["run_id"],
                config.runs_dir,
                extra={"command": "setup"},
            )
        print_json(result)
        return 0

    if args.command == "doctor":
        payload = {
            "ok": True,
            "db_path": str(db.path),
            "db_exists": db.path.exists(),
            "runtime_root": str(config.runtime_root),
            "runtime_dirs": runtime_dir_status(config),
            "cdp_url": args.cdp_url,
            "cdp_reachable": cdp_reachable(args.cdp_url),
            "python": sys.version.split()[0],
        }
        if args.json:
            print_json(payload)
        else:
            print(f"DB: {payload['db_path']} exists={payload['db_exists']}")
            print(f"CDP: {payload['cdp_url']} reachable={payload['cdp_reachable']}")
            print(f"Python: {payload['python']}")
        return 0

    if args.command == "browser":
        result = (
            open_browser(config, dry_run=args.dry_run, headless=getattr(args, "headless", False))
            if args.browser_command == "open"
            else close_browser(config, dry_run=args.dry_run)
        )
        print_json(result)
        return 0

    if args.command == "db" and args.db_command == "init":
        db.init()
        print_json({"ok": True, "db_path": str(db.path)})
        return 0

    if args.command == "import-archive":
        from .archive_import import import_archive

        result = import_archive(
            db,
            Path(args.archive_path).expanduser(),
            media_root=Path(args.media_root).expanduser() if args.media_root else None,
            copy_media=not args.no_media_copy,
        )
        write_run_report(db, str(result["run_id"]), config.runs_dir, extra={"command": "import-archive"})
        print_json(result)
        return 0 if result.get("status") in {"completed", "completed_with_errors"} else 1

    if args.command == "import" and args.import_command == "legacy":
        archive_dir = Path(args.archive_dir) if args.archive else None
        result = import_legacy(db, Path(args.source_dir), archive_dir)
        write_run_report(db, result["run_id"], config.runs_dir, extra={"command": "import legacy"})
        print_json(result)
        return 0

    if args.command == "collect" and args.collect_command in {"incremental", "fresh"}:
        collector = TwitCollector(db, cdp_url=args.cdp_url, profile_url=args.profile_url)
        result: dict[str, object] = {}
        close_after = args.close_browser if args.collect_command == "incremental" else not args.keep_browser_open
        try:
            if args.collect_command == "fresh":
                ensure_runtime_dirs(config)
                result["browser_open"] = open_browser(config)
                if not cdp_reachable(args.cdp_url):
                    result["status"] = "failed"
                    result["error"] = "CDP did not become reachable after opening dedicated Chrome"
                    print_json(result)
                    return 1
            result = collector.collect_incremental(
                max_posts=args.max_posts,
                cutoff_hits_to_stop=args.cutoff_hits_to_stop,
                overlap_scrolls_to_stop=args.overlap_scrolls_to_stop,
                max_reply_scrolls=args.max_reply_scrolls,
                max_replies_per_post=args.max_replies_per_post,
                cutoff_timestamp=args.cutoff_timestamp,
            ) | result
            new_posts = int(result.get("posts_saved") or 0)
            if args.collect_command == "fresh" and not args.skip_screenshots and result.get("status") == "completed" and new_posts:
                try:
                    result["screenshots"] = collector.backfill_post_screenshots(
                        screenshots_dir=config.screenshots_dir,
                        max_posts=new_posts,
                    )
                except Exception as error:
                    result["screenshots"] = {"status": "failed", "error": str(error)}
            report_extra = {"command": "collect incremental"}
            if args.collect_command == "fresh":
                report_extra["command"] = "collect fresh"
            should_export = (
                (args.collect_command == "incremental" and args.export)
                or (args.collect_command == "fresh" and not args.no_export)
            )
            if should_export:
                report_extra["export"] = export_palimpsest(db, config.export_dir)
            result["report"] = write_run_report(
                db,
                str(result["run_id"]),
                config.runs_dir,
                extra=report_extra,
            )
        finally:
            if close_after:
                result["browser_close"] = close_browser(config)
        print_json(result)
        return 0 if result.get("status") == "completed" else 1

    if args.command == "collect" and args.collect_command == "screenshots":
        ensure_runtime_dirs(config)
        collector = TwitCollector(db, cdp_url=args.cdp_url, profile_url=args.profile_url)
        result = collector.backfill_post_screenshots(
            screenshots_dir=Path(args.screenshots_dir),
            max_posts=args.max_posts,
        )
        print_json(result)
        return 0 if result.get("failed") == 0 else 1

    if args.command == "collect" and args.collect_command == "media":
        ensure_runtime_dirs(config)
        collector = TwitCollector(db, cdp_url=args.cdp_url, profile_url=args.profile_url)
        result = collector.backfill_post_media_metadata(max_posts=args.max_posts, source=args.source)
        print_json(result)
        return 0 if result.get("failed") == 0 else 1

    if args.command == "collect" and args.collect_command == "recapture":
        ensure_runtime_dirs(config)
        result = {}
        # Always start from a FRESH Chrome: killed CDP clients leave the old
        # instance wedged, and every later connect times out at 180s.
        result["browser_restart"] = close_browser(config)
        time.sleep(1.5)
        result["browser_open"] = open_browser(config, headless=args.headless)
        opened_here = True
        if not cdp_reachable(args.cdp_url):
            result["status"] = "failed"
            result["error"] = "CDP did not become reachable"
            print_json(result)
            return 1
        collector = TwitCollector(db, cdp_url=args.cdp_url, profile_url=args.profile_url)
        try:
            result = collector.recapture_posts(
                max_posts=args.max_posts,
                max_reply_scrolls=args.max_reply_scrolls,
                max_replies_per_post=args.max_replies_per_post,
                newest_first=not args.oldest_first,
                workers=args.workers,
                resume=not args.force_full,
                resume_max_age_hours=args.resume_max_age_hours,
                max_consecutive_failures=args.max_consecutive_failures,
            ) | result
            result["report"] = write_run_report(db, str(result["run_id"]), config.runs_dir, extra={"command": "collect recapture"})
        finally:
            if opened_here and not args.keep_browser_open:
                result["browser_close"] = close_browser(config)
        print_json(result)
        return 0 if result.get("status") == "completed" else 1

    if args.command == "status":
        db.init()
        payload = {"current_run": db.current_run(), "stats": db.stats(), "latest_report": latest_report(config.runs_dir)}
        if args.json:
            print_json(payload)
        else:
            run = payload["current_run"] or {}
            print(f"Run: {run.get('id', 'none')} status={run.get('status', 'none')} stage={run.get('stage', 'none')} percent={run.get('percent', 0)}")
            stats = payload["stats"]
            print(f"Posts={stats['posts']} comments={stats['comments']} chunks={stats['thread_chunks']} latest={stats.get('latest_post_timestamp')}")
        return 0

    if args.command == "watch":
        db.init()
        try:
            while True:
                payload = {"current_run": db.current_run(), "stats": db.stats()}
                if args.json:
                    print_json(payload)
                else:
                    run = payload["current_run"] or {}
                    print(f"{time.strftime('%H:%M:%S')} run={run.get('id', 'none')} status={run.get('status', 'none')} stage={run.get('stage', 'none')} percent={run.get('percent', 0)} current={run.get('current_item')}")
                time.sleep(args.interval)
        except KeyboardInterrupt:
            return 0

    if args.command == "runs":
        db.init()
        payload = db.get_run(args.run_id) if args.run_id else db.list_runs(limit=args.limit)
        if args.json:
            print_json(payload)
        else:
            if isinstance(payload, list):
                for run in payload:
                    print(f"{run['id']} {run['status']} {run['stage']} {run['percent']}% {run['started_at']}")
            elif payload:
                print_json(payload)
            else:
                print("run not found")
                return 1
        return 0

    if args.command == "report" and args.report_command == "latest":
        payload = latest_report(config.runs_dir)
        if payload is None:
            print("no reports found")
            return 1
        if args.json:
            print_json(payload)
        else:
            print(Path(payload["report_md"]).read_text(encoding="utf-8"))
        return 0

    if args.command == "export" and args.export_command == "palimpsest":
        result = export_palimpsest(db, Path(args.export_dir))
        print_json(result)
        return 0

    if args.command == "api":
        import uvicorn
        from .api import create_app

        uvicorn.run(create_app(db.path), host=args.host, port=args.port)
        return 0

    raise RuntimeError("unhandled command")


def ensure_runtime_dirs(config: TwitConfig) -> None:
    for path in (
        config.runtime_root,
        config.db_path.parent,
        config.logs_dir,
        config.archive_dir,
        config.runs_dir,
        config.screenshots_dir,
        config.export_dir,
    ):
        path.mkdir(parents=True, exist_ok=True)


def runtime_dir_status(config: TwitConfig) -> dict[str, bool]:
    return {
        "runtime": config.runtime_root.exists(),
        "db": config.db_path.parent.exists(),
        "logs": config.logs_dir.exists(),
        "archive": config.archive_dir.exists(),
        "runs": config.runs_dir.exists(),
        "screenshots": config.screenshots_dir.exists(),
        "exports": config.export_dir.exists(),
    }


if __name__ == "__main__":
    raise SystemExit(main())
