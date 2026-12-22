"""채팅이 쓰는 짧은 수명 상태 저장소(스위치, 도배 카운터, 최근 글, 쓰기 방 고정, 신고 수).

Redis 가 설정되어 있으면 Redis 를, 없으면(개발·테스트) 메모리를 쓴다.
Redis 가 설정되어 있는데 응답하지 않으면 StoreUnavailable 을 던지고, 호출 쪽은
채팅을 꺼진 것으로 취급한다. 경기 스트림이 쓰는 Redis 연결과는 별개의 연결이다.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)

OP_TIMEOUT_SEC = 0.8


class StoreUnavailable(Exception):
    pass


class MemoryChatStore:
    """프로세스 메모리 구현. 만료 시각을 같이 들고 있다가 읽을 때 지운다."""

    kind = "memory"

    def __init__(self) -> None:
        self._values: dict[str, tuple[Any, float | None]] = {}

    def _alive(self, key: str) -> Any | None:
        entry = self._values.get(key)
        if entry is None:
            return None
        value, expires_at = entry
        if expires_at is not None and expires_at <= time.monotonic():
            self._values.pop(key, None)
            return None
        return value

    def _expiry(self, ttl_sec: int | None) -> float | None:
        return None if ttl_sec is None else time.monotonic() + ttl_sec

    async def get(self, key: str) -> str | None:
        value = self._alive(key)
        return value if isinstance(value, str) else None

    async def set(self, key: str, value: str, *, ttl_sec: int | None = None, nx: bool = False) -> bool:
        if nx and self._alive(key) is not None:
            return False
        self._values[key] = (value, self._expiry(ttl_sec))
        return True

    async def delete(self, key: str) -> None:
        self._values.pop(key, None)

    async def incr(self, key: str, *, ttl_sec: int) -> int:
        current = self._alive(key)
        if isinstance(current, int):
            _, expires_at = self._values[key]
            self._values[key] = (current + 1, expires_at)
            return current + 1
        self._values[key] = (1, self._expiry(ttl_sec))
        return 1

    async def push_recent(self, key: str, value: str, *, maxlen: int, ttl_sec: int) -> None:
        current = self._alive(key)
        items = list(current) if isinstance(current, list) else []
        items.append(value)
        self._values[key] = (items[-maxlen:], self._expiry(ttl_sec))

    async def recent(self, key: str) -> list[str]:
        current = self._alive(key)
        return list(current) if isinstance(current, list) else []

    async def add_member(self, key: str, member: str, *, ttl_sec: int) -> tuple[bool, int]:
        current = self._alive(key)
        members = set(current) if isinstance(current, set) else set()
        added = member not in members
        members.add(member)
        self._values[key] = (members, self._expiry(ttl_sec))
        return added, len(members)

    async def ping(self) -> bool:
        return True

    async def close(self) -> None:
        self._values.clear()


class RedisChatStore:
    kind = "redis"

    def __init__(self, redis_url: str) -> None:
        self._client = Redis.from_url(
            redis_url,
            decode_responses=True,
            socket_timeout=OP_TIMEOUT_SEC,
            socket_connect_timeout=OP_TIMEOUT_SEC,
            health_check_interval=30,
        )
        self._last_failure_log_at = 0.0

    async def _run(self, op: Any) -> Any:
        try:
            return await asyncio.wait_for(op, timeout=OP_TIMEOUT_SEC + 0.4)
        except (RedisError, OSError, asyncio.TimeoutError) as exc:
            now = time.monotonic()
            if now - self._last_failure_log_at > 30:
                self._last_failure_log_at = now
                logger.warning("chat store unavailable: %s", exc)
            raise StoreUnavailable(str(exc)) from exc

    async def get(self, key: str) -> str | None:
        return await self._run(self._client.get(key))

    async def set(self, key: str, value: str, *, ttl_sec: int | None = None, nx: bool = False) -> bool:
        return bool(await self._run(self._client.set(key, value, ex=ttl_sec, nx=nx)))

    async def delete(self, key: str) -> None:
        await self._run(self._client.delete(key))

    async def incr(self, key: str, *, ttl_sec: int) -> int:
        pipe = self._client.pipeline(transaction=True)
        pipe.incr(key)
        pipe.expire(key, ttl_sec, nx=True)
        result = await self._run(pipe.execute())
        return int(result[0])

    async def push_recent(self, key: str, value: str, *, maxlen: int, ttl_sec: int) -> None:
        pipe = self._client.pipeline(transaction=False)
        pipe.rpush(key, value)
        pipe.ltrim(key, -maxlen, -1)
        pipe.expire(key, ttl_sec)
        await self._run(pipe.execute())

    async def recent(self, key: str) -> list[str]:
        return list(await self._run(self._client.lrange(key, 0, -1)))

    async def add_member(self, key: str, member: str, *, ttl_sec: int) -> tuple[bool, int]:
        pipe = self._client.pipeline(transaction=True)
        pipe.sadd(key, member)
        pipe.scard(key)
        pipe.expire(key, ttl_sec)
        result = await self._run(pipe.execute())
        return bool(result[0]), int(result[1])

    async def ping(self) -> bool:
        try:
            return bool(await self._run(self._client.ping()))
        except StoreUnavailable:
            return False

    async def close(self) -> None:
        try:
            await self._client.aclose()
        except Exception:
            pass


def create_store(redis_url: str | None) -> MemoryChatStore | RedisChatStore:
    url = (redis_url or "").strip()
    if not url:
        return MemoryChatStore()
    return RedisChatStore(url)
