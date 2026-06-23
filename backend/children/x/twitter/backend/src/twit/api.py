from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException, Query

from .config import TwitConfig
from .db import TwitDB
from .reports import latest_report


def create_app(db_path: Path | None = None) -> FastAPI:
    config = TwitConfig()
    db = TwitDB(db_path or config.db_path)
    db.init()
    app = FastAPI(title="Twit", version="0.1.1")

    @app.get("/health")
    def health() -> dict[str, object]:
        return {"ok": True, "db_path": str(db.path)}

    @app.get("/runs/current")
    def current_run() -> dict[str, object]:
        return db.current_run() or {}

    @app.get("/status")
    def status() -> dict[str, object]:
        return {
            "current_run": db.current_run(),
            "stats": db.stats(),
            "latest_report": latest_report(config.runs_dir),
        }

    @app.get("/runs")
    def runs(limit: int = 20) -> list[dict[str, object]]:
        return db.list_runs(limit=limit)

    @app.get("/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, object]:
        run = db.get_run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="run not found")
        return run

    @app.get("/stats")
    def stats() -> dict[str, object]:
        return db.stats()

    @app.get("/search")
    def search(q: str = Query(..., min_length=1), limit: int = 20) -> list[dict[str, object]]:
        return db.search(q, limit=limit)

    @app.get("/posts/{post_id}/thread")
    def thread(post_id: int) -> dict[str, object]:
        result = db.get_thread(post_id)
        if result is None:
            raise HTTPException(status_code=404, detail="post not found")
        return result

    @app.get("/reports/latest")
    def report_latest() -> dict[str, object]:
        report = latest_report(config.runs_dir)
        if report is None:
            raise HTTPException(status_code=404, detail="report not found")
        return report

    return app


app = create_app()
