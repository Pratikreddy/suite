import json

from backend.api_v2.read_cache import redis_first_read
from backend.search.cache import RedisUnavailable


class MemoryRedis:
    def __init__(self):
        self.value = None

    def get(self, key):
        return self.value

    def setex(self, key, ttl, value):
        self.value = value


class DeadRedis:
    def get(self, key):
        raise RedisUnavailable("down")

    def setex(self, key, ttl, value):
        raise RedisUnavailable("down")


def test_first_read_refills_then_second_read_skips_postgres() -> None:
    redis = MemoryRedis()
    calls = []
    first = redis_first_read(redis, key="k", loader=lambda: calls.append(1) or {"rows": [1]})
    second = redis_first_read(redis, key="k", loader=lambda: calls.append(2) or {"rows": [2]})
    assert calls == [1]
    assert first["cache"]["status"] == "postgres_fallback_miss"
    assert second["cache"]["status"] == "redis_hit"
    assert second["rows"] == [1]
    assert json.loads(redis.value)["payload"]["rows"] == [1]


def test_dead_redis_falls_back_to_postgres_without_hiding_data() -> None:
    result = redis_first_read(DeadRedis(), key="k", loader=lambda: {"rows": ["truth"]})
    assert result["rows"] == ["truth"]
    assert result["cache"]["status"] == "postgres_fallback_unavailable"
    assert result["cache"]["refill"] == "redis_unavailable"
