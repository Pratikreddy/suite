"""Bounded Redpanda/rpk adapter for transactional-outbox delivery proof."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Mapping

from .models import PRODUCTION_CONSUMER_GROUP, canonical_json


_TOPIC_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,199}$")
_TEST_TOPIC_RE = re.compile(r"^suite[.]test[.][A-Za-z0-9._-]+$")
_TEST_GROUP_RE = re.compile(r"^suite-test-[A-Za-z0-9._-]+$")
_PARTITION_RE = re.compile(r"partition\s+(\d+)", re.IGNORECASE)
_OFFSET_RE = re.compile(r"offset\s+(\d+)", re.IGNORECASE)
_PROJECT_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{2,62}$")


class BrokerError(RuntimeError):
    pass


def default_redpanda_container() -> str:
    """Resolve the one configured Compose Redpanda container without secrets."""

    project = str(os.environ.get("SUITE_COMPOSE_PROJECT") or "").strip()
    if not project:
        root = str(os.environ.get("SUITE_ROOT") or "").strip()
        if root:
            try:
                from backend.runtime.config import read_env_file

                project = str(
                    read_env_file(Path(root).expanduser().resolve() / ".env").get(
                        "SUITE_COMPOSE_PROJECT",
                        "",
                    )
                ).strip()
            except (OSError, ValueError):
                project = ""
    project = project or "suite-runtime"
    if not _PROJECT_RE.fullmatch(project):
        raise BrokerError("SUITE_COMPOSE_PROJECT is invalid")
    return f"{project}-redpanda-1"


class RpkBroker:
    """Publish with rpk inside the existing Redpanda container.

    This class intentionally refuses to consume with the production group.
    The one tracked existing consumer remains its sole owner.
    """

    def __init__(
        self,
        *,
        container: str | None = None,
        brokers: str = "127.0.0.1:19092",
        timeout_seconds: int = 8,
    ) -> None:
        self.container = str(container or default_redpanda_container()).strip()
        self.brokers = str(brokers or "").strip()
        self.timeout_seconds = max(1, min(int(timeout_seconds), 60))
        if not self.container or not self.brokers:
            raise BrokerError("Redpanda container and brokers are required")
        self.docker = shutil.which("docker") or ""
        if not self.docker:
            raise BrokerError("docker is required for the local rpk adapter")

    def _run(
        self,
        arguments: list[str],
        *,
        input_text: str = "",
        timeout_seconds: int | None = None,
        check: bool = True,
    ) -> subprocess.CompletedProcess[str]:
        timeout = self.timeout_seconds if timeout_seconds is None else max(1, int(timeout_seconds))
        try:
            result = subprocess.run(
                [self.docker, "exec", "-i", self.container, "rpk", *arguments],
                input=input_text or None,
                stdin=None if input_text else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=timeout,
                check=False,
                env={**os.environ, "LC_ALL": "C"},
            )
        except subprocess.TimeoutExpired as exc:
            raise BrokerError(f"rpk command timed out after {timeout}s") from exc
        if check and result.returncode != 0:
            detail = " ".join((result.stderr or result.stdout).split())[:1500]
            raise BrokerError(f"rpk failed ({result.returncode}): {detail}")
        return result

    @staticmethod
    def _topic(topic: str) -> str:
        value = str(topic or "").strip()
        if not _TOPIC_RE.fullmatch(value):
            raise BrokerError(f"invalid topic: {topic!r}")
        return value

    def publish(self, *, topic: str, key: str, envelope: Mapping[str, Any]) -> Mapping[str, Any]:
        topic_name = self._topic(topic)
        message_key = str(key or "").strip()
        if not message_key:
            raise BrokerError("message key is required")
        if not isinstance(envelope, Mapping):
            raise BrokerError("broker envelope must be an object")
        result = self._run(
            [
                "topic",
                "produce",
                topic_name,
                "--brokers",
                self.brokers,
                "--key",
                message_key,
            ],
            input_text=canonical_json(dict(envelope)) + "\n",
        )
        output = f"{result.stdout}\n{result.stderr}"
        partition = _PARTITION_RE.search(output)
        offset = _OFFSET_RE.search(output)
        return {
            "status": "acknowledged",
            "topic": topic_name,
            "partition": int(partition.group(1)) if partition else None,
            "offset": int(offset.group(1)) if offset else None,
            "producer": "docker-exec-rpk",
        }

    def create_test_topic(self, topic: str) -> None:
        topic_name = self._topic(topic)
        if not _TEST_TOPIC_RE.fullmatch(topic_name):
            raise BrokerError("test topic must start with suite.test.")
        result = self._run(
            [
                "topic",
                "create",
                topic_name,
                "--partitions",
                "1",
                "--replicas",
                "1",
                "--brokers",
                self.brokers,
            ],
            check=False,
        )
        combined = f"{result.stdout}\n{result.stderr}".lower()
        if result.returncode != 0 and "already exists" not in combined:
            raise BrokerError("creating isolated test topic failed: " + " ".join(combined.split())[:1000])

    def consume_one_test(self, *, topic: str, group: str) -> dict[str, Any]:
        topic_name = self._topic(topic)
        group_name = str(group or "").strip()
        if group_name == PRODUCTION_CONSUMER_GROUP:
            raise BrokerError("Task 10 must never join the production suite-action-consumer group")
        if not _TEST_TOPIC_RE.fullmatch(topic_name) or not _TEST_GROUP_RE.fullmatch(group_name):
            raise BrokerError("isolated consume requires suite.test.* topic and suite-test-* group")
        result = self._run(
            [
                "topic",
                "consume",
                topic_name,
                "--brokers",
                self.brokers,
                "--group",
                group_name,
                "--num",
                "1",
                "--offset",
                "start",
                "--format",
                "json",
                "--pretty-print=false",
            ],
            timeout_seconds=max(10, self.timeout_seconds),
        )
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        if not lines:
            raise BrokerError("isolated consumer returned no message")
        try:
            record = json.loads(lines[-1])
            value = record.get("value")
            envelope = json.loads(value) if isinstance(value, str) else value
        except (json.JSONDecodeError, AttributeError) as exc:
            raise BrokerError("isolated consumer returned malformed JSON") from exc
        if not isinstance(envelope, dict):
            raise BrokerError("isolated consumer message value is not an object")
        return {
            "envelope": envelope,
            "topic": str(record.get("topic") or topic_name),
            "partition": record.get("partition"),
            "offset": record.get("offset"),
            "group": group_name,
        }

    def delete_test_topic(self, topic: str) -> None:
        topic_name = self._topic(topic)
        if not _TEST_TOPIC_RE.fullmatch(topic_name):
            raise BrokerError("refusing to delete a non-test topic")
        self._run(
            ["topic", "delete", topic_name, "--brokers", self.brokers],
            check=False,
        )

    def delete_test_group(self, group: str) -> None:
        group_name = str(group or "").strip()
        if group_name == PRODUCTION_CONSUMER_GROUP or not _TEST_GROUP_RE.fullmatch(group_name):
            raise BrokerError("refusing to delete a non-test consumer group")
        self._run(
            ["group", "delete", group_name, "--brokers", self.brokers],
            check=False,
        )
