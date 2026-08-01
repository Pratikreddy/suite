"""Native librdkafka producer/admin contract for the managed runtime."""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from typing import Any, Mapping

from backend.jobs.models import canonical_json


class NativeBrokerError(RuntimeError):
    pass


@dataclass(frozen=True)
class GroupMember:
    client_id: str
    host: str
    group_instance_id: str


@dataclass(frozen=True)
class GroupSnapshot:
    group: str
    state: str
    members: tuple[GroupMember, ...]


def _admin(bootstrap: str, client_id: str):
    try:
        from confluent_kafka.admin import AdminClient
    except ImportError as exc:  # pragma: no cover - dependency gate catches this
        raise NativeBrokerError("confluent-kafka is required by the production runtime") from exc
    return AdminClient(
        {
            "bootstrap.servers": bootstrap,
            "client.id": client_id,
            "socket.timeout.ms": 3000,
        }
    )


def ensure_topic(
    bootstrap: str,
    topic: str,
    *,
    client_id: str,
    partitions: int = 1,
    timeout_seconds: float = 8.0,
) -> dict[str, Any]:
    try:
        from confluent_kafka import KafkaException
        from confluent_kafka.admin import NewTopic

        admin = _admin(bootstrap, client_id)
        metadata = admin.list_topics(timeout=timeout_seconds)
        existing = metadata.topics.get(topic)
        if existing is not None and existing.error is None:
            actual = len(existing.partitions)
            if actual != partitions:
                raise NativeBrokerError(
                    f"topic {topic} must have exactly {partitions} partition(s), found {actual}"
                )
            return {"status": "exists", "topic": topic, "partitions": actual}
        future = admin.create_topics(
            [NewTopic(topic, num_partitions=partitions, replication_factor=1)],
            request_timeout=timeout_seconds,
            operation_timeout=timeout_seconds,
        )[topic]
        future.result(timeout_seconds + 1)
        return {"status": "created", "topic": topic, "partitions": partitions}
    except NativeBrokerError:
        raise
    except (KafkaException, TimeoutError, RuntimeError) as exc:
        raise NativeBrokerError(f"ensuring broker topic failed: {exc}") from exc


def group_snapshot(
    bootstrap: str,
    group: str,
    *,
    client_id: str,
    timeout_seconds: float = 5.0,
) -> GroupSnapshot:
    try:
        admin = _admin(bootstrap, client_id)
        description = admin.describe_consumer_groups(
            [group], request_timeout=timeout_seconds
        )[group].result(timeout_seconds + 1)
        members = tuple(
            GroupMember(
                client_id=str(getattr(member, "client_id", "") or ""),
                host=str(getattr(member, "host", "") or ""),
                group_instance_id=str(getattr(member, "group_instance_id", "") or ""),
            )
            for member in description.members
        )
        return GroupSnapshot(
            group=group,
            state=str(getattr(description.state, "name", description.state)).lower(),
            members=members,
        )
    except Exception as exc:
        text = str(exc).lower()
        if "group id not found" in text or "unknown group" in text:
            return GroupSnapshot(group=group, state="empty", members=())
        raise NativeBrokerError(f"describing consumer group failed: {exc}") from exc


class NativeProducer:
    """Synchronous idempotent producer used by the transactional outbox dispatcher."""

    def __init__(self, bootstrap: str, *, client_id: str, timeout_seconds: float = 8.0) -> None:
        try:
            from confluent_kafka import Producer
        except ImportError as exc:  # pragma: no cover
            raise NativeBrokerError("confluent-kafka is required by the production runtime") from exc
        self.timeout_seconds = max(1.0, min(float(timeout_seconds), 60.0))
        self._producer = Producer(
            {
                "bootstrap.servers": bootstrap,
                "client.id": client_id,
                "enable.idempotence": True,
                "acks": "all",
                "max.in.flight.requests.per.connection": 5,
                "delivery.timeout.ms": int(self.timeout_seconds * 1000),
                "request.timeout.ms": min(30_000, int(self.timeout_seconds * 1000)),
            }
        )

    def publish(self, *, topic: str, key: str, envelope: Mapping[str, Any]) -> Mapping[str, Any]:
        if not isinstance(envelope, Mapping):
            raise NativeBrokerError("broker envelope must be an object")
        delivered = threading.Event()
        outcome: dict[str, Any] = {}

        def callback(error: Any, message: Any) -> None:
            if error is not None:
                outcome["error"] = str(error)
            else:
                outcome.update(
                    partition=message.partition(),
                    offset=message.offset(),
                    topic=message.topic(),
                )
            delivered.set()

        try:
            self._producer.produce(
                topic=topic,
                key=str(key).encode("utf-8"),
                value=canonical_json(dict(envelope)).encode("utf-8"),
                on_delivery=callback,
            )
            deadline = self.timeout_seconds
            while not delivered.wait(min(0.1, deadline)):
                self._producer.poll(0)
                deadline -= 0.1
                if deadline <= 0:
                    break
            self._producer.poll(0)
        except Exception as exc:
            raise NativeBrokerError(f"broker publish failed: {exc}") from exc
        if not delivered.is_set():
            raise NativeBrokerError("broker publish timed out without a delivery receipt")
        if outcome.get("error"):
            raise NativeBrokerError(f"broker rejected message: {outcome['error']}")
        return {
            "status": "acknowledged",
            "topic": outcome.get("topic", topic),
            "partition": outcome.get("partition"),
            "offset": outcome.get("offset"),
            "producer": "confluent-kafka-idempotent",
        }

    def close(self) -> None:
        remaining = self._producer.flush(timeout=self.timeout_seconds)
        if remaining:
            raise NativeBrokerError(f"producer closed with {remaining} undelivered message(s)")


def decode_message(value: bytes | None) -> dict[str, Any]:
    if value is None:
        raise NativeBrokerError("broker message has no value")
    try:
        payload = json.loads(value.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise NativeBrokerError("broker message is not a UTF-8 JSON object") from exc
    if not isinstance(payload, dict):
        raise NativeBrokerError("broker message must contain a JSON object")
    return payload
