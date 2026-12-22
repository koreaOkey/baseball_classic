"""담타존 서비스: 방 상태, 입장 토큰, 보내기 검사, 신고, 이벤트 카드.

보내기·신고·방 목록 경로는 DB 를 기다리지 않는다. 필요한 값은 메모리와 저장소(Redis)에서 읽고,
DB 쓰기는 storage 의 묶음 저장 큐로 넘긴다.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from . import filters
from .hub import ALL_QUICK_PHRASES, ChatHub, Room
from .seed import DEFAULT_PATTERNS
from .storage import ChatStorage, Throttle, create_chat_engine, utcnow
from .store import StoreUnavailable, create_store

logger = logging.getLogger(__name__)

KST = timezone(timedelta(hours=9))

STATUS_OPEN = "open"
STATUS_READONLY = "readonly"
STATUS_OFF = "off"
VALID_STATUSES = (STATUS_OPEN, STATUS_READONLY, STATUS_OFF)
MODE_TEAM = "team"
MODE_MERGED = "merged"
VALID_MODES = (MODE_TEAM, MODE_MERGED)
REPORT_REASONS = ("abuse", "hate", "sexual", "spam", "privacy", "other")

KEY_STATUS = "chat:status"
KEY_MODE = "chat:mode"
KEY_REPORT_THRESHOLD = "chat:report_threshold"

CLOSE_AFTER_FINISH_SEC = 600
GAME_KEY_TTL_SEC = 8 * 3600  # 경기 단위 키는 경기 종료 뒤 스스로 사라진다
RECENT_MAX = 30
TOKEN_TTL_SEC = 12 * 3600
NICK_SEQ_TTL_SEC = 90 * 86400
NICK_CACHE_TTL_SEC = 3600
RATE_WINDOW_SEC = 4
RATE_LIMIT = 6
DUPLICATE_LIMIT = 3
WARN_TTL_SEC = 600
MUTE_SEC = 180
REROLL_WINDOW_SEC = 600
REROLL_LIMIT = 3
CONFIG_MEMO_SEC = 3.0
GAMES_MEMO_SEC = 5.0
REFRESH_INTERVAL_SEC = 60.0
WATCH_INTERVAL_SEC = 5.0
RETENTION_INTERVAL_SEC = 24 * 3600

_NICK_ADJECTIVES = (
    "지친", "화난", "조용한", "배고픈", "졸린", "억울한", "해탈한", "체념한", "한숨쉬는", "뒷목잡은",
    "침착한", "목쉰", "초조한", "의연한", "투덜대는", "기도하는",
)
_NICK_NOUNS = (
    "직관러", "불펜", "외야석", "내야석", "응원봉", "치킨", "맥주", "대타", "볼넷", "삼진",
    "우산", "막대풍선", "유니폼", "전광판", "응원가", "매표소",
)

GamesProvider = Callable[[date, date], Awaitable[list[dict[str, Any]]]]


class ChatError(Exception):
    def __init__(self, status_code: int, code: str, message: str = "", **extra: Any) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.extra = extra

    def payload(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "message": self.message, **self.extra}


@dataclass(frozen=True)
class Session:
    device_hash: str
    nickname: str
    fixed: bool
    user_id: str | None
    team: str


@dataclass(frozen=True)
class RoomInfo:
    room_id: str
    game_id: str
    side: str
    team: str
    state: str  # open | scheduled | closed
    game: dict[str, Any]


def parse_half(inning: Any) -> str | None:
    text = str(inning or "").strip().upper()
    if not text:
        return None
    if "초" in text or "TOP" in text or text.endswith("T"):
        return "top"
    if "말" in text or "BOT" in text or text.endswith("B"):
        return "bottom"
    return None


def inning_label(inning: Any) -> str:
    text = str(inning or "").strip()
    digits = "".join(ch for ch in text if ch.isdigit())
    half = parse_half(text)
    if not digits or half is None:
        return text
    return f"{int(digits)}회{'초' if half == 'top' else '말'}"


def random_nickname(device_hash: str, seq: int) -> str:
    digest = hashlib.sha256(f"{device_hash}:{seq}".encode()).digest()
    adjective = _NICK_ADJECTIVES[digest[0] % len(_NICK_ADJECTIVES)]
    noun = _NICK_NOUNS[digest[1] % len(_NICK_NOUNS)]
    return f"{adjective}{noun}{digest[2] % 90 + 10}"


class ChatService:
    def __init__(
        self,
        *,
        settings: Any,
        games_provider: GamesProvider,
        team_display: Callable[[str | None], str],
        team_codes: Callable[[str | None], set[str]],
    ) -> None:
        self.settings = settings
        self._games_provider = games_provider
        self._team_display = team_display
        self._team_codes = team_codes
        secret_source = settings.chat_token_secret or settings.supabase_jwt_secret or settings.crawler_api_key
        self._secret = hashlib.sha256(f"basehaptic-chat:{secret_source}".encode()).digest()
        self.store = create_store(settings.redis_url)
        self.hub = ChatHub(
            frame_interval_sec=max(0.2, settings.chat_frame_interval_ms / 1000),
            max_connections=settings.chat_max_connections,
            room_max_connections=settings.chat_room_max_connections,
        )
        self.storage = ChatStorage(
            create_chat_engine(settings.chat_database_url or settings.database_url, connect_timeout_sec=settings.db_connect_timeout_sec)
        )
        self.patterns = filters.PatternSet.from_lists(DEFAULT_PATTERNS)
        self._patterns_loaded = False
        self._banned_devices: dict[str, datetime | None] = {}
        self._banned_ips: dict[str, datetime | None] = {}
        self._config_memo: tuple[float, dict[str, str]] | None = None
        self._games_memo: dict[tuple[date, date], tuple[float, list[dict[str, Any]]]] = {}
        self._scores: dict[str, tuple[int, int]] = {}
        self._team_names: dict[str, tuple[str, str]] = {}
        self._seen_events: dict[str, float] = {}
        self._tasks: list[asyncio.Task[None]] = []
        self._watch_task: asyncio.Task[None] | None = None
        self._refresh_log = Throttle(600)
        self.stats: dict[str, int] = {
            "sent": 0, "rejected": 0, "spam_warn": 0, "spam_mute": 0, "reports": 0, "auto_hidden": 0, "cards": 0,
        }

    # ---- 수명 ----

    def start(self) -> None:
        self.storage.start()
        self._tasks = [asyncio.create_task(self._refresh_loop()), asyncio.create_task(self._retention_loop())]

    async def stop(self) -> None:
        for task in [*self._tasks, self._watch_task]:
            if task is not None:
                task.cancel()
        for task in [*self._tasks, self._watch_task]:
            if task is not None:
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass
        self._tasks = []
        self._watch_task = None
        await self.hub.stop()
        await self.storage.stop()
        await self.store.close()

    # ---- 스위치(저장소 값) ----

    async def config(self) -> dict[str, str]:
        """전체 상태·방 구성·신고 기준. 저장소가 응답하지 않으면 꺼진 것으로 본다."""
        now = time.monotonic()
        if self._config_memo is not None and now - self._config_memo[0] < CONFIG_MEMO_SEC:
            return self._config_memo[1]
        try:
            status, mode, threshold = await asyncio.gather(
                self.store.get(KEY_STATUS), self.store.get(KEY_MODE), self.store.get(KEY_REPORT_THRESHOLD)
            )
            config = {
                "status": status if status in VALID_STATUSES else self.settings.chat_default_status,
                "mode": mode if mode in VALID_MODES else self.settings.chat_room_mode,
                "threshold": threshold if (threshold or "").isdigit() else str(self.settings.chat_report_hide_threshold),
            }
        except StoreUnavailable:
            config = {"status": STATUS_OFF, "mode": self.settings.chat_room_mode, "threshold": "3"}
        if config["status"] not in VALID_STATUSES:
            config["status"] = STATUS_OFF
        self._config_memo = (now, config)
        return config

    async def set_config(self, *, status: str | None = None, mode: str | None = None, threshold: int | None = None) -> dict[str, str]:
        if status is not None:
            if status not in VALID_STATUSES:
                raise ChatError(400, "bad_status")
            await self.store.set(KEY_STATUS, status)
        if mode is not None:
            if mode not in VALID_MODES:
                raise ChatError(400, "bad_mode")
            await self.store.set(KEY_MODE, mode)
        if threshold is not None:
            await self.store.set(KEY_REPORT_THRESHOLD, str(max(1, threshold)))
        self._config_memo = None
        config = await self.config()
        if status is not None and config["status"] != STATUS_OFF:
            # 켜는 순간 차단 패턴과 정지 목록을 바로 읽는다(다음 60초 주기를 기다리지 않는다).
            try:
                await asyncio.wait_for(self.refresh_rules(), timeout=10)
            except Exception as exc:
                logger.warning("chat rules refresh on switch failed: %s", exc.__class__.__name__)
        return config

    async def set_room_status(self, room_id: str, status: str | None) -> None:
        key = f"chat:room_status:{room_id}"
        if status in (STATUS_READONLY, STATUS_OFF):
            await self.store.set(key, status, ttl_sec=GAME_KEY_TTL_SEC)
        else:
            await self.store.delete(key)

    # ---- 입장 토큰 ----

    def device_hash(self, device_id: str) -> str:
        return hmac.new(self._secret, f"device:{device_id}".encode(), hashlib.sha256).hexdigest()[:32]

    def sender_mark(self, device_hash: str, game_id: str) -> str:
        return hmac.new(self._secret, f"mark:{device_hash}:{game_id}".encode(), hashlib.sha256).hexdigest()[:8]

    def _sign(self, body: bytes) -> str:
        return base64.urlsafe_b64encode(hmac.new(self._secret, body, hashlib.sha256).digest()[:18]).decode()

    def issue_token(self, session: Session) -> str:
        body = base64.urlsafe_b64encode(
            json.dumps(
                {
                    "d": session.device_hash,
                    "n": session.nickname,
                    "f": 1 if session.fixed else 0,
                    "u": session.user_id,
                    "k": session.team,
                    "e": int(time.time()) + TOKEN_TTL_SEC,
                },
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode()
        )
        return f"{body.decode()}.{self._sign(body)}"

    def read_token(self, token: str | None) -> Session:
        try:
            body, signature = (token or "").split(".", 1)
            if not hmac.compare_digest(self._sign(body.encode()), signature):
                raise ValueError("signature")
            data = json.loads(base64.urlsafe_b64decode(body.encode()))
            if int(data["e"]) < time.time():
                raise ValueError("expired")
            return Session(
                device_hash=str(data["d"]),
                nickname=str(data["n"]),
                fixed=bool(data.get("f")),
                user_id=data.get("u") or None,
                team=str(data.get("k") or ""),
            )
        except Exception:
            raise ChatError(401, "session", "다시 들어와 주세요") from None

    async def open_session(self, *, device_id: str, team: str, user_id: str | None, reroll: bool) -> dict[str, Any]:
        config = await self.config()
        if config["status"] == STATUS_OFF:
            raise ChatError(403, "closed", "지금은 닫혀 있어요")
        device_hash = self.device_hash(device_id)
        try:
            seq_key = f"chat:nickseq:{device_hash}"
            seq = int(await self.store.get(seq_key) or 0)
            if reroll:
                used = await self.store.incr(f"chat:reroll:{device_hash}", ttl_sec=REROLL_WINDOW_SEC)
                if used > REROLL_LIMIT:
                    raise ChatError(429, "reroll_limit", "닉네임은 10분에 3번까지 다시 뽑을 수 있어요")
                seq += 1
            await self.store.set(seq_key, str(seq), ttl_sec=NICK_SEQ_TTL_SEC)
            fixed_nickname = await self._fixed_nickname(user_id) if user_id else None
        except StoreUnavailable:
            raise ChatError(503, "closed", "지금은 닫혀 있어요") from None
        nickname = fixed_nickname or random_nickname(device_hash, seq)
        session = Session(
            device_hash=device_hash,
            nickname=nickname,
            fixed=bool(fixed_nickname),
            user_id=user_id,
            team=filters.clean_text(team)[:16],
        )
        return {
            "ok": True,
            "token": self.issue_token(session),
            "nickname": nickname,
            "fixed": session.fixed,
            "loggedIn": bool(user_id),
            "expiresIn": TOKEN_TTL_SEC,
        }

    async def _fixed_nickname(self, user_id: str) -> str | None:
        key = f"chat:nick:{user_id}"
        cached = await self.store.get(key)
        if cached is not None:
            return cached or None
        try:
            nickname = await asyncio.wait_for(self.storage.get_nickname(user_id), timeout=6)
        except Exception as exc:
            logger.info("chat nickname lookup skipped: %s", exc.__class__.__name__)
            return None
        await self.store.set(key, nickname or "", ttl_sec=NICK_CACHE_TTL_SEC)
        return nickname

    async def register_nickname(self, *, user_id: str, raw: str) -> dict[str, Any]:
        ok, name, reason = filters.check_nickname(raw, self.patterns)
        if not ok:
            messages = {
                "length": "닉네임은 2~10자로 정해 주세요",
                "chars": "한글, 영문, 숫자, 밑줄만 쓸 수 있어요",
                "impersonate": "선수·구단·운영자로 보일 수 있는 이름은 쓸 수 없어요",
                "blocked": "쓸 수 없는 표현이 들어 있어요",
            }
            raise ChatError(422, f"nickname_{reason}", messages.get(reason, "쓸 수 없는 이름이에요"))
        if await self.storage.is_player_name(name):
            raise ChatError(422, "nickname_impersonate", "선수·구단·운영자로 보일 수 있는 이름은 쓸 수 없어요")
        try:
            saved = await asyncio.wait_for(self.storage.set_nickname(user_id, name, filters.nickname_key(name)), timeout=8)
        except asyncio.TimeoutError:
            raise ChatError(503, "busy", "잠시 뒤에 다시 시도해 주세요") from None
        if not saved:
            raise ChatError(409, "nickname_taken", "이미 쓰는 이름이에요. 다른 이름을 골라 주세요")
        try:
            await self.store.set(f"chat:nick:{user_id}", name, ttl_sec=NICK_CACHE_TTL_SEC)
        except StoreUnavailable:
            pass
        return {"ok": True, "nickname": name}

    async def forget_user(self, user_id: str) -> None:
        """계정 삭제 뒤 정리. 실패해도 탈퇴는 막지 않는다."""
        try:
            nicknames, messages = await asyncio.wait_for(self.storage.forget_user(user_id), timeout=8)
            logger.info("chat account data purged: user_id=%s nicknames=%d messages_unlinked=%d", user_id, nicknames, messages)
        except Exception as exc:
            logger.warning("chat account data purge failed: user_id=%s err=%s", user_id, exc.__class__.__name__)
        try:
            await self.store.delete(f"chat:nick:{user_id}")
        except StoreUnavailable:
            pass

    # ---- 방 ----

    async def _games(self, start: date, end: date) -> list[dict[str, Any]]:
        key = (start, end)
        now = time.monotonic()
        memo = self._games_memo.get(key)
        if memo is not None and now - memo[0] < GAMES_MEMO_SEC:
            return memo[1]
        games = [_normalize_game(game) for game in await self._games_provider(start, end)]
        if len(self._games_memo) > 8:
            self._games_memo.clear()
        self._games_memo[key] = (now, games)
        return games

    @staticmethod
    def today() -> date:
        return datetime.now(KST).date()

    async def _game_state(self, game: dict[str, Any]) -> str | None:
        status = str(game.get("status") or "")
        if status == "LIVE":
            return "open"
        if status == "SCHEDULED":
            return "scheduled"
        if status != "FINISHED":
            return None  # 취소·연기 경기는 방을 열지 않는다
        key = f"chat:fin:{game['id']}"
        raw = await self.store.get(key)
        if raw is None:
            finished_at = _parse_ts(game.get("updatedAt")) or time.time()
            await self.store.set(key, f"{finished_at:.0f}", ttl_sec=GAME_KEY_TTL_SEC, nx=True)
        else:
            finished_at = float(raw)
        return "open" if time.time() - finished_at < CLOSE_AFTER_FINISH_SEC else "closed"

    def _room_specs(self, game: dict[str, Any], mode: str) -> list[tuple[str, str, str]]:
        game_id = str(game["id"])
        if mode == MODE_MERGED:
            return [(f"{game_id}:ALL", "ALL", "")]
        return [(f"{game_id}:H", "H", str(game.get("homeTeam") or "")), (f"{game_id}:A", "A", str(game.get("awayTeam") or ""))]

    async def list_rooms(self, *, team: str | None, ws_base: str) -> dict[str, Any]:
        config = await self.config()
        if config["status"] == STATUS_OFF:
            return {"enabled": False}
        today = self.today()
        try:
            games = await self._games(today, today)
            my_codes = self._team_codes(team) if team else set()
            items: list[dict[str, Any]] = []
            any_open = False
            for game in games:
                state = await self._game_state(game)
                if state is None:
                    continue
                any_open = any_open or state == "open"
                rooms = []
                for room_id, side, room_team in self._room_specs(game, config["mode"]):
                    room_state = state
                    if state == "open":
                        override = await self.store.get(f"chat:room_status:{room_id}")
                        if override == STATUS_OFF:
                            room_state = "closed"
                        elif override == STATUS_READONLY or config["status"] == STATUS_READONLY:
                            room_state = "readonly"
                    rooms.append(
                        {
                            "id": room_id,
                            "side": side,
                            "team": room_team,
                            "name": self._team_display(room_team) if room_team else "",
                            "count": self.hub.count(room_id),
                            "state": room_state,
                        }
                    )
                mine = bool(my_codes) and bool(
                    (self._team_codes(game.get("homeTeam")) | self._team_codes(game.get("awayTeam"))) & my_codes
                )
                items.append(
                    {
                        "gameId": game["id"],
                        "homeTeam": game.get("homeTeam"),
                        "awayTeam": game.get("awayTeam"),
                        "homeName": self._team_display(game.get("homeTeam")),
                        "awayName": self._team_display(game.get("awayTeam")),
                        "homeScore": game.get("homeScore"),
                        "awayScore": game.get("awayScore"),
                        "inning": game.get("inning"),
                        "status": game.get("status"),
                        "startTime": game.get("startTime"),
                        "state": state,
                        "mine": mine,
                        "rooms": rooms,
                    }
                )
            order = {"open": 0, "scheduled": 1, "closed": 2}
            items.sort(key=lambda item: (not item["mine"], order.get(item["state"], 3), item.get("startTime") or ""))
            next_game = None if any_open else await self._next_game(today, games)
        except StoreUnavailable:
            return {"enabled": False}
        title_team = self._team_display(team) if team else ""
        return {
            "enabled": True,
            "status": config["status"],
            "mode": config["mode"],
            "title": f"{title_team} 단톡방" if title_team else "단톡방",
            "ws": f"{ws_base.rstrip('/')}/ws/chat",
            "frameMs": int(self.hub.frame_interval_sec * 1000),
            "maxLength": filters.MAX_LENGTH,
            "games": items,
            "next": next_game,
        }

    async def _next_game(self, today: date, todays: list[dict[str, Any]]) -> dict[str, Any] | None:
        candidates = [(today.isoformat(), game) for game in todays if game.get("status") == "SCHEDULED"]
        if not candidates:
            upcoming = await self._games(today + timedelta(days=1), today + timedelta(days=14))
            candidates = [
                (str(game.get("gameDate") or _date_from_game_id(str(game["id"])) or ""), game)
                for game in upcoming
                if game.get("status") == "SCHEDULED"
            ]
        if not candidates:
            return None
        game_date, game = min(candidates, key=lambda item: (item[0], item[1].get("startTime") or "99:99"))
        return {
            "gameId": game["id"],
            "date": game_date,
            "startTime": game.get("startTime"),
            "homeName": self._team_display(game.get("homeTeam")),
            "awayName": self._team_display(game.get("awayTeam")),
        }

    async def resolve_room(self, room_id: str) -> RoomInfo:
        """방 아이디로 오늘 경기의 방을 찾고 열려 있는지 본다."""
        config = await self.config()
        if config["status"] == STATUS_OFF:
            raise ChatError(403, "closed", "지금은 닫혀 있어요")
        game_id, _, side = room_id.rpartition(":")
        valid_sides = ("ALL",) if config["mode"] == MODE_MERGED else ("H", "A")
        if not game_id or side not in valid_sides:
            raise ChatError(404, "closed", "닫힌 방이에요")
        today = self.today()
        try:
            games = await self._games(today, today)
            game = next((item for item in games if str(item.get("id")) == game_id), None)
            if game is None:
                raise ChatError(404, "closed", "닫힌 방이에요")
            state = await self._game_state(game)
            override = await self.store.get(f"chat:room_status:{room_id}") if state == "open" else None
        except StoreUnavailable:
            raise ChatError(503, "closed", "지금은 닫혀 있어요") from None
        if state != "open" or override == STATUS_OFF:
            raise ChatError(403, "closed", "닫힌 방이에요")
        team = "" if side == "ALL" else str(game.get("homeTeam") if side == "H" else game.get("awayTeam") or "")
        effective = STATUS_READONLY if (override == STATUS_READONLY or config["status"] == STATUS_READONLY) else "open"
        return RoomInfo(room_id=room_id, game_id=game_id, side=side, team=team, state=effective, game=game)

    def hub_room(self, info: RoomInfo) -> Room:
        room = self.hub.ensure_room(room_id=info.room_id, game_id=info.game_id, side=info.side, team=info.team)
        self.hub.set_status(room, info.state)
        self._team_names[info.game_id] = (self._team_display(info.game.get("homeTeam")), self._team_display(info.game.get("awayTeam")))
        if not room.score:
            self.hub.set_score(room, _score_line(info.game))
            self._scores.setdefault(info.game_id, (int(info.game.get("homeScore") or 0), int(info.game.get("awayScore") or 0)))
        return room

    async def seat(self, *, session: Session, info: RoomInfo, claim: bool) -> bool:
        """이 기기가 이 방에 쓸 수 있는지. claim 이면 아직 고정된 방이 없을 때 이 방으로 고정한다."""
        if info.side == "ALL":
            return True
        key = f"chat:seat:{info.game_id}:{session.device_hash}"
        current = await self.store.get(key)
        if current is None and claim:
            await self.store.set(key, info.side, ttl_sec=GAME_KEY_TTL_SEC, nx=True)
            current = await self.store.get(key)
        return current == info.side

    async def recent(self, room_id: str) -> tuple[list[dict[str, Any]], list[str]]:
        raw, hidden = await asyncio.gather(self.store.recent(f"chat:recent:{room_id}"), self.store.recent(f"chat:hidden:{room_id}"))
        hidden_set = set(hidden)
        messages = []
        for item in raw:
            try:
                message = json.loads(item)
            except ValueError:
                continue
            if message.get("i") not in hidden_set:
                messages.append(message)
        return messages, hidden

    # ---- 보내기 ----

    async def send(self, *, session: Session, room_id: str, text: str, quick: bool, ip: str | None) -> dict[str, Any]:
        info = await self.resolve_room(room_id)
        if info.state == STATUS_READONLY:
            raise ChatError(403, "readonly", "잠시 멈췄어요")
        device = session.device_hash
        try:
            can_write, game_ban, mute_ttl, ip_ban = await asyncio.gather(
                self.seat(session=session, info=info, claim=False),
                self.store.get(f"chat:ban:{info.game_id}:{device}"),
                self.store.get(f"chat:mute:{device}"),
                self.store.get(f"chat:ipban:{info.game_id}:{ip}") if ip else _none(),
            )
            if not can_write:
                raise ChatError(403, "readonly_room", "이 방은 읽기만 할 수 있어요")
            if self._is_banned(device, ip) or game_ban is not None or ip_ban is not None:
                raise ChatError(403, "banned", "이 경기에서는 글을 보낼 수 없어요")
            if mute_ttl is not None:
                remaining = max(1, int(float(mute_ttl) - time.time()))
                raise ChatError(429, "muted", f"{remaining}초 뒤에 다시 보낼 수 있어요", retryAfter=remaining)

            quick = bool(quick) and filters.clean_text(text) in ALL_QUICK_PHRASES
            result = filters.check_message(text, self.patterns)
            if not result.ok:
                self.stats["rejected"] += 1
                raise ChatError(422, result.reason, result.message)

            await self._check_spam(device, result.text)

            message_id = secrets.token_hex(8)
            message: dict[str, Any] = {
                "i": message_id,
                "n": session.nickname,
                "k": session.team or info.team,
                "s": self.sender_mark(device, info.game_id),
                "x": result.text,
            }
            if session.fixed:
                message["f"] = 1
            if result.rough:
                message["r"] = 1
            if quick:
                message["q"] = 1
            room = self.hub_room(info)
            self.hub.post_message(room, message, device_hash=device, user_id=session.user_id, ip=ip, quick=quick)
            await self.store.push_recent(
                f"chat:recent:{room_id}", json.dumps(message, ensure_ascii=False, separators=(",", ":")),
                maxlen=RECENT_MAX, ttl_sec=GAME_KEY_TTL_SEC,
            )
        except StoreUnavailable:
            raise ChatError(503, "closed", "지금은 닫혀 있어요") from None
        self.storage.enqueue_message(
            {
                "id": message_id,
                "game_id": info.game_id,
                "room_id": room_id,
                "team": info.team,
                "device_hash": device,
                "ip": ip,
                "user_id": session.user_id,
                "nickname": session.nickname,
                "body": result.text,
                "kind": "quick" if quick else "text",
                "rough": result.rough,
                "hidden": False,
                "created_at": utcnow(),
            }
        )
        self.stats["sent"] += 1
        return {"ok": True, "id": message_id}

    async def _check_spam(self, device: str, text: str) -> None:
        count = await self.store.incr(f"chat:rate:{device}", ttl_sec=RATE_WINDOW_SEC)
        text_hash = hashlib.sha1(filters.compact(text).encode()).hexdigest()[:12]
        dup_key = f"chat:dup:{device}"
        previous = await self.store.get(dup_key) or ""
        prev_hash, _, prev_count = previous.partition("|")
        repeats = int(prev_count or 0) + 1 if prev_hash == text_hash else 1
        await self.store.set(dup_key, f"{text_hash}|{repeats}", ttl_sec=120)
        if count <= RATE_LIMIT and repeats < DUPLICATE_LIMIT:
            return
        warned = await self.store.get(f"chat:warn:{device}")
        if warned is None:
            await self.store.set(f"chat:warn:{device}", "1", ttl_sec=WARN_TTL_SEC)
            await self.store.delete(dup_key)
            self.stats["spam_warn"] += 1
            raise ChatError(429, "slow_down", "너무 빨라요. 한 번 더 그러면 3분 동안 쉬어야 해요")
        await self.store.set(f"chat:mute:{device}", f"{time.time() + MUTE_SEC:.0f}", ttl_sec=MUTE_SEC)
        await self.store.delete(dup_key)
        self.stats["spam_mute"] += 1
        raise ChatError(429, "muted", "3분 뒤에 다시 보낼 수 있어요", retryAfter=MUTE_SEC)

    def _is_banned(self, device: str, ip: str | None) -> bool:
        now = utcnow()
        for table, key in ((self._banned_devices, device), (self._banned_ips, ip)):
            if key and key in table:
                expires_at = table[key]
                if expires_at is None or expires_at > now:
                    return True
        return False

    # ---- 신고 ----

    async def report(self, *, session: Session, room_id: str, message_id: str, reason: str, ip: str | None) -> dict[str, Any]:
        if reason not in REPORT_REASONS:
            raise ChatError(422, "bad_reason", "신고 사유를 골라 주세요")
        config = await self.config()
        if config["status"] == STATUS_OFF:
            raise ChatError(403, "closed", "지금은 닫혀 있어요")
        game_id = room_id.rpartition(":")[0]
        room = self.hub.room(room_id)
        author = room.authors.get(message_id) if room is not None else None
        if author is not None and author[0] == session.device_hash:
            return {"ok": True, "accepted": False}
        try:
            added, count = await self.store.add_member(f"chat:rep:{message_id}", session.device_hash, ttl_sec=GAME_KEY_TTL_SEC)
            if not added:
                return {"ok": True, "accepted": False}
            self.storage.enqueue_report(
                {
                    "message_id": message_id,
                    "game_id": game_id,
                    "reporter_hash": session.device_hash,
                    "reason": reason,
                    "created_at": utcnow(),
                }
            )
            self.stats["reports"] += 1
            if count >= int(config["threshold"]) and room is not None and author is not None:
                first = await self.store.set(f"chat:hid:{message_id}", "1", ttl_sec=GAME_KEY_TTL_SEC, nx=True)
                if first:
                    await self._auto_hide(room, message_id, author_hash=author[0], author_ip=author[2], count=count)
        except StoreUnavailable:
            raise ChatError(503, "closed", "지금은 닫혀 있어요") from None
        return {"ok": True, "accepted": True}

    async def _auto_hide(
        self, room: Room, message_id: str, *, author_hash: str, author_ip: str | None, count: int
    ) -> None:
        self.hub.hide_message(room, message_id)
        await self.store.push_recent(f"chat:hidden:{room.room_id}", message_id, maxlen=200, ttl_sec=GAME_KEY_TTL_SEC)
        await self.store.set(f"chat:ban:{room.game_id}:{author_hash}", "report", ttl_sec=GAME_KEY_TTL_SEC)
        self.storage.enqueue_hide(message_id)
        if author_ip:
            # 같은 접속 주소에서 자동 정지가 반복되면 그 경기 동안 주소도 막는다(앱 재설치 우회 대응).
            strikes = await self.store.incr(f"chat:ipstrike:{room.game_id}:{author_ip}", ttl_sec=GAME_KEY_TTL_SEC)
            if strikes >= 2:
                await self.store.set(f"chat:ipban:{room.game_id}:{author_ip}", "1", ttl_sec=GAME_KEY_TTL_SEC)
        self.storage.enqueue_ban(
            {
                "device_hash": author_hash,
                "ip": None,
                "scope": "game",
                "game_id": room.game_id,
                "reason": f"auto: {count} reports on {message_id}",
                "expires_at": utcnow() + timedelta(seconds=GAME_KEY_TTL_SEC),
                "created_at": utcnow(),
            }
        )
        self.stats["auto_hidden"] += 1
        # 운영자 알림 통로는 아직 정하지 않았다(tasks 1.4). 기록과 로그만 남긴다.
        logger.warning("chat auto-hide: room=%s message=%s reports=%s device=%s", room.room_id, message_id, count, author_hash[:8])

    # ---- 경기 이벤트 → 점수 한 줄·카드 (경기 스트림은 건드리지 않고 읽기만 한다) ----

    def on_game_message(self, game_id: str, message: dict[str, Any]) -> None:
        try:
            rooms = self.hub.rooms_for_game(game_id)
            if not rooms:
                return
            kind = message.get("type")
            payload = message.get("payload") or {}
            if kind == "state":
                self._on_state(game_id, rooms, payload)
            elif kind == "events":
                for event in payload.get("items") or []:
                    self._on_event(rooms, event)
        except Exception:
            logger.exception("chat game message hook failed: game_id=%s", game_id)

    def _on_state(self, game_id: str, rooms: list[Room], state: dict[str, Any]) -> None:
        home, away = int(state.get("homeScore") or 0), int(state.get("awayScore") or 0)
        previous = self._scores.get(game_id)
        self._scores[game_id] = (home, away)
        line = _score_line(state)
        for room in rooms:
            self.hub.set_score(room, line)
        if previous is None:
            return
        before, after = previous[0] - previous[1], home - away
        loser_side = "H" if (before > 0 > after) else "A" if (before < 0 < after) else None
        if loser_side is None:
            return
        label = inning_label(state.get("inning"))
        for room in rooms:
            self._post_card(room, side=loser_side, kind="reversal", text=f"{label} 역전 허용".strip(), event_id=f"rev:{home}:{away}")

    def _on_event(self, rooms: list[Room], event: dict[str, Any]) -> None:
        event_type = str(event.get("type") or "")
        half = parse_half(event.get("inning")) or parse_half(rooms[0].score.get("in"))
        if half is None:
            return
        batting, fielding = ("A", "H") if half == "top" else ("H", "A")
        label = inning_label(event.get("inning")) or inning_label(rooms[0].score.get("in"))
        description = str(event.get("description") or "")
        has_error = "실책" in description
        if event_type in ("SCORE", "SAC_FLY_SCORE"):
            side, kind, text = fielding, ("error" if has_error else "score"), ("실책으로 실점" if has_error else "실점")
        elif event_type == "HOMERUN":
            side, kind, text = fielding, "homerun", "홈런 허용"
        elif event_type == "DOUBLE_PLAY":
            side, kind, text = batting, "dp", "병살"
        elif event_type == "TRIPLE_PLAY":
            side, kind, text = batting, "dp", "삼중살"
        elif has_error:
            side, kind, text = fielding, "error", "실책"
        else:
            return
        for room in rooms:
            self._post_card(room, side=side, kind=kind, text=f"{label} {text}".strip(), event_id=str(event.get("id") or event.get("cursor") or ""))

    def _post_card(self, room: Room, *, side: str, kind: str, text: str, event_id: str) -> None:
        """방의 팀에 불리한 이벤트만 카드로 만든다. 선수 이름은 넣지 않는다."""
        if room.side not in (side, "ALL"):
            return
        now = time.monotonic()
        seen_key = f"{room.room_id}:{event_id}:{kind}"
        if seen_key in self._seen_events:
            return
        # 홈런과 득점처럼 한 플레이에서 이어 나오는 이벤트는 카드 하나로 줄인다.
        last_key = f"{room.room_id}:last"
        if kind == "score" and now - self._seen_events.get(last_key, 0.0) < 3.0:
            return
        if len(self._seen_events) > 4000:
            self._seen_events.clear()
        self._seen_events[seen_key] = now
        self._seen_events[last_key] = now
        if room.side == "ALL":
            names = self._team_names.get(room.game_id, ("", ""))
            text = f"{names[0] if side == 'H' else names[1]} {text}".strip()
        self.hub.post_card(room, {"i": secrets.token_hex(4), "x": text, "k": kind})
        self.stats["cards"] += 1

    # ---- 연결 감시: 방이 닫히거나 꺼지면 보고 있는 사람에게 알리고 끊는다 ----

    def ensure_watch(self) -> None:
        if self._watch_task is None or self._watch_task.done():
            self._watch_task = asyncio.create_task(self._watch_loop())

    async def _watch_loop(self) -> None:
        while self.hub.total_connections > 0:
            await asyncio.sleep(WATCH_INTERVAL_SEC)
            for room in [room for room in list(self.hub._rooms.values()) if room.connections]:
                try:
                    info = await self.resolve_room(room.room_id)
                    self.hub.set_status(room, info.state)
                except ChatError as exc:
                    extra = {}
                    if exc.code == "closed":
                        extra["lost"] = self._team_lost(room)
                    await self.hub.close_room(room, reason="off" if (await self.config())["status"] == STATUS_OFF else "closed", extra=extra)
                except Exception:
                    logger.exception("chat watch failed: room=%s", room.room_id)

    def _team_lost(self, room: Room) -> bool:
        score = self._scores.get(room.game_id)
        if score is None or room.side == "ALL" or room.score.get("st") != "FINISHED":
            return False
        diff = score[0] - score[1]
        return diff < 0 if room.side == "H" else diff > 0

    # ---- 주기 작업 ----

    async def refresh_rules(self) -> None:
        """차단 패턴과 운영자 정지 목록을 DB 에서 다시 읽는다. 실패하면 이전 값을 유지한다."""
        lists = await self.storage.load_patterns()
        if lists:
            self.patterns = filters.PatternSet.from_lists(lists)
            self._patterns_loaded = True
        devices: dict[str, datetime | None] = {}
        ips: dict[str, datetime | None] = {}
        for ban in await self.storage.load_active_bans():
            if ban.get("scope") != "global":
                continue
            expires_at = ban.get("expires_at")
            if isinstance(expires_at, str):
                expires_at = datetime.fromisoformat(expires_at)
            if isinstance(expires_at, datetime) and expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=UTC)
            if ban.get("device_hash"):
                devices[ban["device_hash"]] = expires_at
            if ban.get("ip"):
                ips[ban["ip"]] = expires_at
        self._banned_devices, self._banned_ips = devices, ips

    async def _refresh_loop(self) -> None:
        while True:
            try:
                if (await self.config())["status"] != STATUS_OFF or self.hub.total_connections > 0:
                    await asyncio.wait_for(self.refresh_rules(), timeout=10)
            except Exception as exc:
                if self._refresh_log.ready():
                    logger.warning("chat rules refresh skipped: %s", exc.__class__.__name__)
            await asyncio.sleep(REFRESH_INTERVAL_SEC)

    async def _retention_loop(self) -> None:
        await asyncio.sleep(300)
        while True:
            try:
                deleted = await asyncio.wait_for(
                    self.storage.purge_expired(retention_days=self.settings.chat_retention_days), timeout=60
                )
                if deleted:
                    logger.warning("chat retention purge: deleted=%s", deleted)
            except Exception as exc:
                logger.info("chat retention purge skipped: %s", exc.__class__.__name__)
            await asyncio.sleep(RETENTION_INTERVAL_SEC)

    def snapshot_stats(self) -> dict[str, Any]:
        return {
            **self.stats,
            "store": self.store.kind,
            "patterns_from_db": self._patterns_loaded,
            "pattern_counts": self.patterns.counts,
            "hub": self.hub.snapshot_stats(),
            "storage": self.storage.snapshot_stats(),
        }


def _normalize_game(game: dict[str, Any]) -> dict[str, Any]:
    """캐시를 거치지 않은 값에는 enum·datetime 이 섞여 있어 문자열로 맞춘다."""
    status = game.get("status")
    return {**game, "id": str(game.get("id")), "status": str(getattr(status, "value", status) or "")}


async def _none() -> None:
    return None


def _parse_ts(value: Any) -> float | None:
    if isinstance(value, datetime):
        return value.timestamp()
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


def _date_from_game_id(game_id: str) -> str | None:
    digits = game_id[:8]
    if len(digits) == 8 and digits.isdigit():
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:]}"
    return None


def _score_line(game: dict[str, Any]) -> dict[str, Any]:
    return {
        "hs": int(game.get("homeScore") or 0),
        "as": int(game.get("awayScore") or 0),
        "in": str(game.get("inning") or ""),
        "st": str(getattr(game.get("status"), "value", game.get("status")) or ""),
    }
