"""Owned process groups with PID-reuse and unrelated-process protection."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import signal
import subprocess
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

from .probes import atomic_json, read_json


METADATA_SCHEMA = "suite-managed-process-v1"


class ProcessOwnershipError(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _fingerprint(argv: Sequence[str]) -> str:
    encoded = json.dumps(list(argv), separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _run(command: list[str]) -> str:
    result = subprocess.run(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=2,
        check=False,
    )
    return result.stdout.strip() if result.returncode == 0 else ""


def _alive(pid: int) -> bool:
    if pid <= 1:
        return False
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    state = _run(["ps", "-p", str(pid), "-o", "state="])
    return bool(state) and not state.startswith("Z")


def _start_identity(pid: int) -> str:
    proc_stat = Path(f"/proc/{pid}/stat")
    if proc_stat.is_file():
        try:
            fields = proc_stat.read_text(encoding="utf-8").split()
            return f"linux-start-ticks:{fields[21]}"
        except (OSError, IndexError):
            return ""
    value = _run(["ps", "-p", str(pid), "-o", "lstart="])
    return f"ps-lstart:{' '.join(value.split())}" if value else ""


def _command(pid: int) -> str:
    proc_cmdline = Path(f"/proc/{pid}/cmdline")
    if proc_cmdline.is_file():
        try:
            return " ".join(
                item.decode("utf-8", "replace")
                for item in proc_cmdline.read_bytes().split(b"\x00")
                if item
            )
        except OSError:
            return ""
    return " ".join(_run(["ps", "-ww", "-p", str(pid), "-o", "command="]).split())


def _cwd(pid: int) -> str:
    proc_cwd = Path(f"/proc/{pid}/cwd")
    if proc_cwd.exists():
        try:
            return str(proc_cwd.resolve())
        except OSError:
            return ""
    output = _run(["lsof", "-a", "-p", str(pid), "-d", "cwd", "-Fn"])
    for line in output.splitlines():
        if line.startswith("n"):
            return str(Path(line[1:]).resolve())
    return ""


@dataclass(frozen=True)
class ProcessMetadata:
    schema_version: str
    service: str
    pid: int
    pgid: int
    argv: tuple[str, ...]
    argv_fingerprint: str
    os_command: str
    os_start_identity: str
    cwd: str
    started_at: str
    log_path: str
    health_kind: str
    health_target: str

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "ProcessMetadata":
        try:
            metadata = cls(
                schema_version=str(value["schema_version"]),
                service=str(value["service"]),
                pid=int(value["pid"]),
                pgid=int(value["pgid"]),
                argv=tuple(str(item) for item in value["argv"]),
                argv_fingerprint=str(value["argv_fingerprint"]),
                os_command=str(value["os_command"]),
                os_start_identity=str(value["os_start_identity"]),
                cwd=str(value["cwd"]),
                started_at=str(value["started_at"]),
                log_path=str(value["log_path"]),
                health_kind=str(value["health_kind"]),
                health_target=str(value["health_target"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ProcessOwnershipError("managed process metadata is malformed") from exc
        if metadata.schema_version != METADATA_SCHEMA:
            raise ProcessOwnershipError("managed process metadata schema is unsupported")
        if metadata.argv_fingerprint != _fingerprint(metadata.argv):
            raise ProcessOwnershipError("managed process argv fingerprint is invalid")
        return metadata


@dataclass(frozen=True)
class ProcessInspection:
    status: str
    reason: str
    metadata: ProcessMetadata | None
    actual_cwd: str = ""
    actual_command: str = ""


def metadata_path(state_dir: Path, service: str) -> Path:
    return state_dir / "processes" / f"{service}.json"


def load_metadata(state_dir: Path, service: str) -> ProcessMetadata | None:
    raw = read_json(metadata_path(state_dir, service))
    if raw is None:
        return None
    return ProcessMetadata.from_mapping(raw)


def inspect_process(state_dir: Path, service: str) -> ProcessInspection:
    path = metadata_path(state_dir, service)
    try:
        metadata = load_metadata(state_dir, service)
    except ProcessOwnershipError as exc:
        return ProcessInspection("stale", str(exc), None)
    if metadata is None:
        return ProcessInspection("missing", "no metadata", None)
    if metadata.service != service:
        return ProcessInspection("stale", "service identity differs", metadata)
    if not _alive(metadata.pid):
        return ProcessInspection("dead", "tracked PID is not alive", metadata)
    try:
        actual_pgid = os.getpgid(metadata.pid)
    except ProcessLookupError:
        return ProcessInspection("dead", "tracked PID disappeared", metadata)
    actual_start = _start_identity(metadata.pid)
    actual_command = _command(metadata.pid)
    actual_cwd = _cwd(metadata.pid)
    checks = (
        (actual_pgid == metadata.pgid == metadata.pid, "process group ownership differs"),
        (bool(actual_start) and actual_start == metadata.os_start_identity, "OS start identity differs"),
        (bool(actual_command) and actual_command == metadata.os_command, "OS command differs"),
        (bool(actual_cwd) and actual_cwd == metadata.cwd, "process cwd differs"),
        (metadata.cwd == str(Path(metadata.cwd).resolve()), "stored cwd is not canonical"),
        (path.is_file(), "metadata file disappeared"),
    )
    for valid, reason in checks:
        if not valid:
            return ProcessInspection("stale", reason, metadata, actual_cwd, actual_command)
    return ProcessInspection("running", "owned process identity matches", metadata, actual_cwd, actual_command)


def archive_stale(state_dir: Path, service: str, inspection: ProcessInspection) -> Path | None:
    source = metadata_path(state_dir, service)
    if not source.exists():
        return None
    destination_dir = state_dir / "stale"
    destination_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    destination = destination_dir / f"{service}.{stamp}.json"
    source.replace(destination)
    atomic_json(
        destination.with_suffix(".reason.json"),
        {
            "schema_version": "suite-stale-process-v1",
            "service": service,
            "status": inspection.status,
            "reason": inspection.reason,
            "archived_at": _now(),
        },
    )
    return destination


def start_process(
    *,
    state_dir: Path,
    service: str,
    argv: Sequence[str],
    cwd: Path,
    environment: Mapping[str, str],
    log_path: Path,
    health_kind: str,
    health_target: str,
) -> tuple[ProcessMetadata, bool]:
    inspection = inspect_process(state_dir, service)
    if inspection.status == "running" and inspection.metadata is not None:
        if inspection.metadata.argv != tuple(argv):
            raise ProcessOwnershipError(
                f"{service} is already owned with a different command; stop it before changing config"
            )
        return inspection.metadata, False
    if inspection.status in {"stale", "dead"}:
        archive_stale(state_dir, service, inspection)
    if not cwd.is_dir():
        raise ProcessOwnershipError(f"managed cwd is missing: {cwd}")
    log_path.parent.mkdir(parents=True, exist_ok=True)
    metadata_path(state_dir, service).parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("ab", buffering=0) as log_handle:
        process = subprocess.Popen(
            list(argv),
            cwd=cwd,
            env=dict(environment),
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
        )
    deadline = time.monotonic() + 3
    start_identity = ""
    os_command = ""
    actual_cwd = ""
    stable_command = ""
    stable_observations = 0
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise ProcessOwnershipError(
                f"{service} exited during startup with code {process.returncode}; inspect {log_path}"
            )
        start_identity = _start_identity(process.pid)
        os_command = _command(process.pid)
        actual_cwd = _cwd(process.pid)
        if os_command and os_command == stable_command:
            stable_observations += 1
        else:
            stable_command = os_command
            stable_observations = 1 if os_command else 0
        # macOS may briefly report the venv symlink and then the Python.app
        # launcher for the same process. Persist only a settled command so the
        # later ownership check does not reject the process we just launched.
        if start_identity and os_command and actual_cwd and stable_observations >= 2:
            break
        time.sleep(0.1)
    if not start_identity or not os_command or actual_cwd != str(cwd.resolve()):
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        raise ProcessOwnershipError(f"could not prove {service} process identity/cwd after launch")
    metadata = ProcessMetadata(
        schema_version=METADATA_SCHEMA,
        service=service,
        pid=process.pid,
        pgid=os.getpgid(process.pid),
        argv=tuple(argv),
        argv_fingerprint=_fingerprint(argv),
        os_command=os_command,
        os_start_identity=start_identity,
        cwd=actual_cwd,
        started_at=_now(),
        log_path=str(log_path.resolve()),
        health_kind=health_kind,
        health_target=health_target,
    )
    if metadata.pgid != metadata.pid:
        try:
            os.killpg(metadata.pgid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        raise ProcessOwnershipError(f"{service} did not become its own process-group owner")
    atomic_json(metadata_path(state_dir, service), asdict(metadata))
    return metadata, True


def stop_process(state_dir: Path, service: str, timeout_seconds: int) -> dict[str, Any]:
    inspection = inspect_process(state_dir, service)
    if inspection.status == "missing":
        return {"service": service, "status": "not_running", "signalled": False}
    if inspection.status in {"stale", "dead"}:
        archived = archive_stale(state_dir, service, inspection)
        return {
            "service": service,
            "status": "stale_metadata_archived",
            "reason": inspection.reason,
            "archive": str(archived or ""),
            "signalled": False,
        }
    metadata = inspection.metadata
    if metadata is None:
        raise ProcessOwnershipError(f"{service} metadata disappeared")
    os.killpg(metadata.pgid, signal.SIGTERM)
    deadline = time.monotonic() + max(1, int(timeout_seconds))
    while time.monotonic() < deadline:
        if not _alive(metadata.pid):
            metadata_path(state_dir, service).unlink(missing_ok=True)
            return {"service": service, "status": "stopped", "signal": "SIGTERM", "signalled": True}
        current = inspect_process(state_dir, service)
        # A process that is shutting down can temporarily lose its cwd/command
        # visibility before the PID disappears. Keep waiting, but never send a
        # second signal while ownership is unproven.
        if current.status != "running":
            time.sleep(0.1)
            continue
        time.sleep(0.1)
    current = inspect_process(state_dir, service)
    if current.status != "running" or current.metadata != metadata:
        raise ProcessOwnershipError(
            f"{service} identity changed before bounded kill; refusing SIGKILL"
        )
    os.killpg(metadata.pgid, signal.SIGKILL)
    kill_deadline = time.monotonic() + 2
    while time.monotonic() < kill_deadline and _alive(metadata.pid):
        time.sleep(0.05)
    if _alive(metadata.pid):
        raise ProcessOwnershipError(f"{service} remained alive after verified SIGKILL")
    metadata_path(state_dir, service).unlink(missing_ok=True)
    return {"service": service, "status": "killed_after_timeout", "signal": "SIGKILL", "signalled": True}


@contextmanager
def supervisor_lock(state_dir: Path) -> Iterator[None]:
    state_dir.mkdir(parents=True, exist_ok=True)
    path = state_dir / "supervisor.lock"
    with path.open("a+", encoding="utf-8") as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ProcessOwnershipError("another Suite runtime command is already changing state") from exc
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
