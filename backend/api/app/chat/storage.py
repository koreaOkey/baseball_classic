"""채팅 DB 저장. 본 연결 풀과 분리된 전용 연결 1개만 쓴다(design D7, D11).

- 글은 메모리 큐에 모았다가 5초마다 또는 100건이 차면 한 번에 저장한다.
- 큐 상한(2,000건)을 넘으면 오래된 것부터 버리고 수를 기록한다.
- 저장이 실패해도 보내기·전달은 막지 않는다. 실패한 묶음은 한 번 더 시도하고 버린다.
- 테이블은 db/migrations 로만 만든다. 서버 시작 시 create_all 대상이 아니다
  (아래 metadata 는 Base 와 별개이고 테스트에서만 create_all 한다).
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    text,
)
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import StaticPool

logger = logging.getLogger(__name__)

FLUSH_INTERVAL_SEC = 5.0
FLUSH_BATCH_SIZE = 100
QUEUE_MAX = 2000
POOL_TIMEOUT_SEC = 5

chat_metadata = MetaData()
_BIGINT = BigInteger().with_variant(Integer, "sqlite")

chat_messages = Table(
    "chat_messages",
    chat_metadata,
    Column("id", String(32), primary_key=True),
    Column("game_id", String(64), nullable=False),
    Column("room_id", String(80), nullable=False),
    Column("team", String(64), nullable=False, default=""),
    Column("device_hash", String(64), nullable=False),
    Column("ip", String(64)),
    Column("user_id", String(36)),
    Column("nickname", String(32), nullable=False),
    Column("body", Text, nullable=False),
    Column("kind", String(8), nullable=False, default="text"),
    Column("rough", Boolean, nullable=False, default=False),
    Column("hidden", Boolean, nullable=False, default=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)
chat_reports = Table(
    "chat_reports",
    chat_metadata,
    Column("id", _BIGINT, primary_key=True, autoincrement=True),
    Column("message_id", String(32), nullable=False),
    Column("game_id", String(64), nullable=False, default=""),
    Column("reporter_hash", String(64), nullable=False),
    Column("reason", String(16), nullable=False),
    Column("status", String(16), nullable=False, default="pending"),
    Column("created_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("message_id", "reporter_hash"),
)
chat_bans = Table(
    "chat_bans",
    chat_metadata,
    Column("id", _BIGINT, primary_key=True, autoincrement=True),
    Column("device_hash", String(64)),
    Column("ip", String(64)),
    Column("scope", String(8), nullable=False, default="global"),
    Column("game_id", String(64)),
    Column("reason", Text, nullable=False, default=""),
    Column("expires_at", DateTime(timezone=True)),
    Column("created_at", DateTime(timezone=True), nullable=False),
)
chat_nicknames = Table(
    "chat_nicknames",
    chat_metadata,
    Column("user_id", String(36), primary_key=True),
    Column("nickname", String(32), nullable=False),
    Column("nickname_key", String(32), nullable=False, unique=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)
chat_block_patterns = Table(
    "chat_block_patterns",
    chat_metadata,
    Column("id", _BIGINT, primary_key=True, autoincrement=True),
    Column("pattern", Text, nullable=False),
    Column("category", String(16), nullable=False),
    Column("enabled", Boolean, nullable=False, default=True),
    Column("note", Text, nullable=False, default=""),
    Column("created_at", DateTime(timezone=True)),
    UniqueConstraint("category", "pattern"),
)

_INSERT_MESSAGE = text(
    "insert into chat_messages "
    "(id, game_id, room_id, team, device_hash, ip, user_id, nickname, body, kind, rough, hidden, created_at) "
    "values (:id, :game_id, :room_id, :team, :device_hash, :ip, :user_id, :nickname, :body, :kind, :rough, "
    ":hidden, :created_at) on conflict (id) do nothing"
)
_INSERT_REPORT = text(
    "insert into chat_reports (message_id, game_id, reporter_hash, reason, status, created_at) "
    "values (:message_id, :game_id, :reporter_hash, :reason, 'pending', :created_at) "
    "on conflict (message_id, reporter_hash) do nothing"
)
_INSERT_BAN = text(
    "insert into chat_bans (device_hash, ip, scope, game_id, reason, expires_at, created_at) "
    "values (:device_hash, :ip, :scope, :game_id, :reason, :expires_at, :created_at)"
)


def utcnow() -> datetime:
    return datetime.now(UTC)


def create_chat_engine(database_url: str, *, connect_timeout_sec: int = 5) -> Engine:
    """전용 연결 1개짜리 엔진. 대기는 5초로 짧게 잡는다."""
    if database_url.startswith("sqlite"):
        kwargs: dict[str, Any] = {"connect_args": {"check_same_thread": False}}
        if ":memory:" in database_url:
            kwargs["poolclass"] = StaticPool
        return create_engine(database_url, future=True, **kwargs)
    connect_args: dict[str, Any] = {"connect_timeout": max(1, connect_timeout_sec)}
    if ":6543" in database_url:
        connect_args["prepare_threshold"] = None
    return create_engine(
        database_url,
        future=True,
        connect_args=connect_args,
        pool_size=1,
        max_overflow=0,
        pool_timeout=POOL_TIMEOUT_SEC,
        pool_pre_ping=True,
        pool_recycle=1800,
    )


class ChatStorage:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine
        self._messages: deque[dict[str, Any]] = deque()
        self._reports: list[dict[str, Any]] = []
        self._hidden_ids: list[str] = []
        self._bans: list[dict[str, Any]] = []
        self._wake = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._db_lock = asyncio.Lock()
        self.stats: dict[str, int] = {
            "queued": 0,
            "saved": 0,
            "dropped_overflow": 0,
            "dropped_failed": 0,
            "flush_ok": 0,
            "flush_fail": 0,
        }

    # ---- 큐에 넣기 (이벤트 루프에서만 호출, DB 를 기다리지 않는다) ----

    def enqueue_message(self, row: dict[str, Any]) -> None:
        if len(self._messages) >= QUEUE_MAX:
            self._messages.popleft()
            self.stats["dropped_overflow"] += 1
        self._messages.append(row)
        self.stats["queued"] += 1
        if len(self._messages) >= FLUSH_BATCH_SIZE:
            self._wake.set()

    def enqueue_report(self, row: dict[str, Any]) -> None:
        self._reports.append(row)
        self._wake.set()  # 신고는 건수가 적으므로 바로 저장한다

    def enqueue_hide(self, message_id: str) -> None:
        for row in self._messages:
            if row["id"] == message_id:
                row["hidden"] = True
        self._hidden_ids.append(message_id)
        self._wake.set()

    def enqueue_ban(self, row: dict[str, Any]) -> None:
        self._bans.append(row)
        self._wake.set()

    @property
    def pending(self) -> int:
        return len(self._messages) + len(self._reports) + len(self._hidden_ids) + len(self._bans)

    # ---- 저장 루프 ----

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        try:
            await asyncio.wait_for(self.flush(), timeout=POOL_TIMEOUT_SEC + 3)
        except Exception:
            logger.warning("chat storage final flush skipped: pending=%s", self.pending)

    async def _run(self) -> None:
        while True:
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=FLUSH_INTERVAL_SEC)
            except asyncio.TimeoutError:
                pass
            self._wake.clear()
            if self.pending:
                await self.flush()

    async def flush(self) -> None:
        if not self.pending:
            return
        async with self._db_lock:
            messages = [self._messages.popleft() for _ in range(len(self._messages))]
            reports, self._reports = self._reports, []
            hidden, self._hidden_ids = self._hidden_ids, []
            bans, self._bans = self._bans, []
            try:
                await asyncio.to_thread(self._write, messages, reports, hidden, bans)
                self.stats["saved"] += len(messages)
                self.stats["flush_ok"] += 1
            except Exception as exc:
                self.stats["flush_fail"] += 1
                retry = [row for row in messages if not row.get("_retried")]
                self.stats["dropped_failed"] += len(messages) - len(retry)
                for row in retry:
                    row["_retried"] = True
                # 다음 차례에 한 번만 더 시도한다. 새로 들어온 글보다 앞에 둔다.
                self._messages.extendleft(reversed(retry[-QUEUE_MAX:]))
                self._reports = reports + self._reports
                self._hidden_ids = hidden + self._hidden_ids
                self._bans = bans + self._bans
                logger.warning("chat storage flush failed: messages=%s err=%s", len(messages), exc)
                await asyncio.sleep(FLUSH_INTERVAL_SEC)

    def _write(
        self,
        messages: list[dict[str, Any]],
        reports: list[dict[str, Any]],
        hidden: list[str],
        bans: list[dict[str, Any]],
    ) -> None:
        with self._engine.begin() as conn:
            if messages:
                conn.execute(_INSERT_MESSAGE, [{k: v for k, v in row.items() if not k.startswith("_")} for row in messages])
            if reports:
                conn.execute(_INSERT_REPORT, reports)
            for message_id in hidden:
                conn.execute(text("update chat_messages set hidden = :hidden where id = :id"), {"hidden": True, "id": message_id})
                conn.execute(
                    text("update chat_reports set status = 'auto_hidden' where message_id = :id and status = 'pending'"),
                    {"id": message_id},
                )
            if bans:
                conn.execute(_INSERT_BAN, bans)

    # ---- 드물게 쓰는 직접 조회 (전용 연결을 잠깐 빌린다) ----

    async def _call(self, fn: Any, *args: Any) -> Any:
        async with self._db_lock:
            return await asyncio.to_thread(fn, *args)

    async def load_patterns(self) -> dict[str, list[str]]:
        def _load() -> dict[str, list[str]]:
            result: dict[str, list[str]] = {}
            with self._engine.connect() as conn:
                rows = conn.execute(
                    text("select category, pattern from chat_block_patterns where enabled = :enabled"), {"enabled": True}
                )
                for category, pattern in rows:
                    result.setdefault(category, []).append(pattern)
            return result

        return await self._call(_load)

    async def load_active_bans(self) -> list[dict[str, Any]]:
        def _load() -> list[dict[str, Any]]:
            with self._engine.connect() as conn:
                rows = conn.execute(
                    text(
                        "select device_hash, ip, scope, game_id, expires_at from chat_bans "
                        "where expires_at is null or expires_at > :now"
                    ),
                    {"now": utcnow()},
                )
                return [dict(row._mapping) for row in rows]

        return await self._call(_load)

    async def get_nickname(self, user_id: str) -> str | None:
        def _load() -> str | None:
            with self._engine.connect() as conn:
                return conn.execute(
                    text("select nickname from chat_nicknames where user_id = :user_id"), {"user_id": user_id}
                ).scalar()

        return await self._call(_load)

    async def is_player_name(self, name: str) -> bool:
        """선수 이름과 정확히 같은 닉네임인지 본다(기존 기록 테이블 조회)."""

        def _load() -> bool:
            with self._engine.connect() as conn:
                for table in ("game_batter_stats", "game_pitcher_stats"):
                    found = conn.execute(
                        text(f"select 1 from {table} where player_name = :name limit 1"), {"name": name}
                    ).first()
                    if found is not None:
                        return True
            return False

        try:
            return await self._call(_load)
        except SQLAlchemyError:
            return False

    async def set_nickname(self, user_id: str, nickname: str, key: str) -> bool:
        """등록 또는 변경. 다른 사용자가 쓰는 이름이면 False."""

        def _save() -> bool:
            now = utcnow()
            with self._engine.begin() as conn:
                owner = conn.execute(
                    text("select user_id from chat_nicknames where nickname_key = :key"), {"key": key}
                ).scalar()
                if owner is not None and str(owner) != user_id:
                    return False
                conn.execute(
                    text(
                        "insert into chat_nicknames (user_id, nickname, nickname_key, created_at, updated_at) "
                        "values (:user_id, :nickname, :key, :now, :now) "
                        "on conflict (user_id) do update set nickname = :nickname, nickname_key = :key, updated_at = :now"
                    ),
                    {"user_id": user_id, "nickname": nickname, "key": key, "now": now},
                )
            return True

        try:
            return await self._call(_save)
        except SQLAlchemyError as exc:
            # 동시에 같은 이름을 등록한 경우 unique 제약에 걸린다.
            logger.info("chat nickname save rejected: %s", exc.__class__.__name__)
            return False

    # ---- 운영자 조회·조치 ----

    async def list_reports(self, *, limit: int = 50, status: str | None = None) -> list[dict[str, Any]]:
        def _load() -> list[dict[str, Any]]:
            where = "where r.status = :status" if status else ""
            with self._engine.connect() as conn:
                rows = conn.execute(
                    text(
                        "select r.message_id, r.game_id, count(*) as reports, min(r.status) as status, "
                        "max(r.created_at) as last_reported_at, m.room_id, m.nickname, m.body, m.device_hash, m.ip, m.hidden "
                        "from chat_reports r left join chat_messages m on m.id = r.message_id "
                        f"{where} group by r.message_id, r.game_id, m.room_id, m.nickname, m.body, m.device_hash, m.ip, m.hidden "
                        "order by max(r.created_at) desc limit :limit"
                    ),
                    {"limit": limit, "status": status},
                )
                return [
                    {key: (value.isoformat() if isinstance(value, datetime) else value) for key, value in row._mapping.items()}
                    for row in rows
                ]

        return await self._call(_load)

    async def resolve_report(self, message_id: str, *, unhide: bool) -> int:
        """신고 처리 끝내기. unhide 면 가림을 풀고 신고를 기각한다."""

        def _save() -> int:
            with self._engine.begin() as conn:
                if unhide:
                    conn.execute(text("update chat_messages set hidden = :hidden where id = :id"), {"hidden": False, "id": message_id})
                result = conn.execute(
                    text("update chat_reports set status = :status where message_id = :id and status in ('pending', 'auto_hidden')"),
                    {"status": "dismissed" if unhide else "resolved", "id": message_id},
                )
                return int(result.rowcount or 0)

        return await self._call(_save)

    async def ban(self, *, device_hash: str | None, ip: str | None, days: int | None, reason: str) -> None:
        def _save() -> None:
            now = utcnow()
            with self._engine.begin() as conn:
                conn.execute(
                    _INSERT_BAN,
                    {
                        "device_hash": device_hash,
                        "ip": ip,
                        "scope": "global",
                        "game_id": None,
                        "reason": reason,
                        "expires_at": None if days is None else now + timedelta(days=days),
                        "created_at": now,
                    },
                )

        await self._call(_save)

    async def unban(self, *, device_hash: str | None, ip: str | None) -> int:
        def _save() -> int:
            with self._engine.begin() as conn:
                result = conn.execute(
                    text("delete from chat_bans where (device_hash = :device_hash) or (ip = :ip)"),
                    {"device_hash": device_hash, "ip": ip},
                )
                return int(result.rowcount or 0)

        return await self._call(_save)

    async def forget_user(self, user_id: str) -> tuple[int, int]:
        """계정 삭제: 고정 닉네임을 지우고, 남은 글 기록에서 계정 연결을 끊는다(글은 보관 기간까지 남는다)."""

        def _save() -> tuple[int, int]:
            with self._engine.begin() as conn:
                nicknames = conn.execute(text("delete from chat_nicknames where user_id = :user_id"), {"user_id": user_id})
                messages = conn.execute(
                    text("update chat_messages set user_id = null where user_id = :user_id"), {"user_id": user_id}
                )
                return int(nicknames.rowcount or 0), int(messages.rowcount or 0)

        return await self._call(_save)

    async def purge_expired(self, *, retention_days: int) -> int:
        """보관 기간이 지난 글을 지운다. 처리가 끝나지 않은 신고가 걸린 글은 남긴다."""

        def _purge() -> int:
            cutoff = utcnow() - timedelta(days=retention_days)
            with self._engine.begin() as conn:
                result = conn.execute(
                    text(
                        "delete from chat_messages where created_at < :cutoff and id not in "
                        "(select message_id from chat_reports where status in ('pending', 'auto_hidden'))"
                    ),
                    {"cutoff": cutoff},
                )
                conn.execute(text("delete from chat_bans where expires_at is not null and expires_at < :cutoff"), {"cutoff": cutoff})
                return int(result.rowcount or 0)

        return await self._call(_purge)

    def snapshot_stats(self) -> dict[str, int]:
        return {**self.stats, "pending": self.pending}


class Throttle:
    """같은 로그를 너무 자주 남기지 않기 위한 간단한 간격 제한."""

    def __init__(self, interval_sec: float) -> None:
        self._interval = interval_sec
        self._last = 0.0

    def ready(self) -> bool:
        now = time.monotonic()
        if now - self._last >= self._interval:
            self._last = now
            return True
        return False
