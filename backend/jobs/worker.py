"""In-process allowlisted job runner holding a PostgreSQL session lock."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from .models import DEFAULT_TOPIC, validate_worker_id
from .repository import (
    claim_next_job,
    finish_job_failure,
    finish_job_success,
    heartbeat_job,
    append_worker_progress,
    release_job_lock,
)


JobHandler = Callable[[Mapping[str, Any], "JobContext"], Mapping[str, Any] | None]


@dataclass
class JobContext:
    connection: Any
    job_id: str
    lease_token: str
    worker_id: str
    lease_seconds: int
    deadline_monotonic: float
    cancel_requested: bool = False

    def heartbeat(self) -> bool:
        if time.monotonic() > self.deadline_monotonic:
            raise TimeoutError("job handler exceeded its configured timeout")
        row = heartbeat_job(
            self.connection,
            job_id_value=self.job_id,
            lease_token_value=self.lease_token,
            worker_id=self.worker_id,
            lease_seconds=self.lease_seconds,
        )
        self.cancel_requested = row["status"] == "cancel_requested"
        return not self.cancel_requested

    def raise_if_cancelled(self) -> None:
        if not self.heartbeat():
            raise JobCancelled("job cancellation was requested")

    def progress(self, event_type: str, payload: Mapping[str, Any]) -> None:
        append_worker_progress(
            self.connection,
            job_id_value=self.job_id,
            lease_token_value=self.lease_token,
            worker_id=self.worker_id,
            event_type=event_type,
            payload=payload,
        )


class JobCancelled(RuntimeError):
    pass


def noop_handler(payload: Mapping[str, Any], context: JobContext) -> Mapping[str, Any]:
    """Built-in proof handler; it performs no external action."""

    context.raise_if_cancelled()
    return {"ok": True, "echo": dict(payload), "handler": "system.noop"}


BUILTIN_HANDLERS: dict[str, JobHandler] = {"system.noop": noop_handler}


def run_one(
    connection: Any,
    *,
    handlers: Mapping[str, JobHandler],
    worker_id: str,
    lease_seconds: int = 30,
    topic: str = DEFAULT_TOPIC,
    require_broker_receipt: bool = False,
) -> dict[str, Any]:
    """Claim and execute at most one job from an explicit handler allowlist."""

    worker = validate_worker_id(worker_id)
    allowlist = dict(handlers)
    if not allowlist or any(not callable(handler) for handler in allowlist.values()):
        raise ValueError("handlers must be a non-empty callable allowlist")
    claimed = claim_next_job(
        connection,
        worker_id=worker,
        lease_seconds=lease_seconds,
        topic=topic,
        require_broker_receipt=require_broker_receipt,
    )
    if claimed is None:
        return {"status": "idle", "worker_id": worker}
    lock_scope = str(claimed.pop("_advisory_lock_scope"))
    job_id = str(claimed["job_id"])
    lease_token = str(claimed["lease_token"])
    handler = allowlist.get(str(claimed["job_type"]))
    context = JobContext(
        connection=connection,
        job_id=job_id,
        lease_token=lease_token,
        worker_id=worker,
        lease_seconds=max(1, min(int(lease_seconds), 3600)),
        deadline_monotonic=time.monotonic() + int(claimed["timeout_seconds"]),
    )
    try:
        if handler is None:
            finished = finish_job_failure(
                connection,
                job_id_value=job_id,
                lease_token_value=lease_token,
                worker_id=worker,
                error_text=f"no allowlisted handler for job_type {claimed['job_type']}",
                topic=topic,
            )
            return {"status": str(finished["status"]), "job": finished, "handled": False}
        context.raise_if_cancelled()
        result = handler(dict(claimed["payload"]), context)
        if result is not None and not isinstance(result, Mapping):
            raise TypeError("job handler result must be an object or None")
        context.raise_if_cancelled()
        finished = finish_job_success(
            connection,
            job_id_value=job_id,
            lease_token_value=lease_token,
            worker_id=worker,
            result=dict(result or {}),
            topic=topic,
        )
        return {"status": str(finished["status"]), "job": finished, "handled": True}
    except JobCancelled:
        finished = finish_job_success(
            connection,
            job_id_value=job_id,
            lease_token_value=lease_token,
            worker_id=worker,
            result={},
            topic=topic,
        )
        return {"status": str(finished["status"]), "job": finished, "handled": True}
    except Exception as exc:
        # A handler may fail while PostgreSQL has an aborted transaction.  Clear
        # it before recording the attempt failure; otherwise the bookkeeping
        # also fails and leaves a ghost job marked running with no worker.
        connection.rollback()
        finished = finish_job_failure(
            connection,
            job_id_value=job_id,
            lease_token_value=lease_token,
            worker_id=worker,
            error_text=f"{type(exc).__name__}: {exc}"[:4000],
            topic=topic,
        )
        return {
            "status": str(finished["status"]),
            "job": finished,
            "handled": True,
            "error": str(exc),
        }
    finally:
        release_job_lock(connection, lock_scope)
