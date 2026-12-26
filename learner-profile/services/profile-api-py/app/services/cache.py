import json
import time
from typing import Any
from app.config import settings


class ContextCache:
    """Redis 7 cache with automatic in-memory TTL fallback for zero-dependency local execution."""

    def __init__(self) -> None:
        self._mem: dict[str, tuple[float, str]] = {}
        self._redis = None
        self._redis_checked = False

    async def _get_redis(self):
        if self._redis_checked:
            return self._redis
        self._redis_checked = True
        try:
            import redis.asyncio as aioredis
            client = aioredis.from_url(settings.redis_url, socket_connect_timeout=0.3, decode_responses=True)
            await client.ping()
            self._redis = client
        except Exception:
            self._redis = None
        return self._redis

    async def get_json(self, key: str) -> dict[str, Any] | None:
        r = await self._get_redis()
        if r is not None:
            try:
                raw = await r.get(key)
                return json.loads(raw) if raw else None
            except Exception:
                pass
        entry = self._mem.get(key)
        if not entry:
            return None
        expires_at, raw = entry
        if time.monotonic() > expires_at:
            self._mem.pop(key, None)
            return None
        return json.loads(raw)

    async def set_json(self, key: str, value: dict[str, Any], ttl_sec: int = 60) -> None:
        raw = json.dumps(value)
        r = await self._get_redis()
        if r is not None:
            try:
                await r.setex(key, ttl_sec, raw)
                return
            except Exception:
                pass
        self._mem[key] = (time.monotonic() + ttl_sec, raw)

    async def invalidate_student_course(self, student_id: str, course_id: str) -> None:
        keys = [f"ctx:v1:{student_id}:{course_id}:{v}" for v in ("tutor", "diagnostic", "all")]
        r = await self._get_redis()
        if r is not None:
            try:
                await r.delete(*keys)
            except Exception:
                pass
        for k in keys:
            self._mem.pop(k, None)

    async def clear(self) -> None:
        self._mem.clear()
        r = await self._get_redis()
        if r is not None:
            try:
                await r.flushdb()
            except Exception:
                pass


cache = ContextCache()
