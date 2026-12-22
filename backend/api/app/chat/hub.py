"""방별 연결 관리와 0.5초 묶음 전송(design D3, D4).

경기 스트림의 연결 관리(event_bus)와는 별개의 객체다. 채팅 쪽 전송이 밀려도
경기 스트림 전송을 기다리게 하지 않는다. 워커 1개 기준이라 방 안 전달은 프로세스 안에서 끝난다.

프레임은 전송량을 줄이려고 짧은 키를 쓴다.
  t  : "i" 첫 프레임 / "f" 묶음 / "x" 닫힘
  m  : 새 글 [{i 아이디, n 닉네임, k 팀, s 발신자 표식, x 본문, f 고정 닉네임, r 거친 말, q 빠른 문구}]
  c  : 이벤트 카드 [{i, x 문구, k 종류}]
  h  : 최근 60초 빠른 문구 횟수   u : 인원수
  g  : 점수 한 줄 {hs, as, in, st}
  st : 방 상태(open | readonly)   hd : 가려진 글 아이디   qp : 빠른 문구 목록
  w  : 이 연결이 쓸 수 있는지(첫 프레임만)   me : 내 발신자 표식(첫 프레임만, 내 글 구분용)
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket

logger = logging.getLogger(__name__)

MAX_MESSAGES_PER_FRAME = 8
SIGH_WINDOW_SEC = 60.0
SITUATION_PHRASES_SEC = 60.0
SEND_TIMEOUT_SEC = 2.0
AUTHOR_INDEX_MAX = 600

DEFAULT_QUICK_PHRASES = ("하…", "아오", "에휴", "ㅋㅋㅋㅋ", "집에 가자")
SITUATION_QUICK_PHRASES: dict[str, tuple[str, ...]] = {
    "error": ("아 실책…", "글러브 뭐하냐", "하…", "집에 가자"),
    "score": ("또 주네", "하…", "투수 바꿔", "에휴"),
    "homerun": ("넘어갔다…", "하…", "투수 내려", "에휴"),
    "dp": ("병살 ㅋㅋ", "찬물", "하…", "아오"),
    "reversal": ("이걸 뒤집히네", "역전 ㅋㅋ", "하…", "집에 가자"),
}
ALL_QUICK_PHRASES = frozenset(DEFAULT_QUICK_PHRASES) | {
    phrase for phrases in SITUATION_QUICK_PHRASES.values() for phrase in phrases
}


@dataclass
class Room:
    room_id: str
    game_id: str
    side: str  # H(홈) | A(원정) | ALL(양 팀 합침)
    team: str
    connections: set[WebSocket] = field(default_factory=set)
    pending_messages: deque[dict[str, Any]] = field(default_factory=deque)
    pending_cards: list[dict[str, Any]] = field(default_factory=list)
    pending_hidden: list[str] = field(default_factory=list)
    sighs: deque[float] = field(default_factory=deque)
    score: dict[str, Any] = field(default_factory=dict)
    status: str = "open"
    dirty: bool = False
    last_count_sent: int = -1
    last_sigh_sent: int = -1
    situation: str | None = None
    situation_until: float = 0.0
    authors: OrderedDict[str, tuple[str, str | None, str | None]] = field(default_factory=OrderedDict)
    dropped: int = 0

    def quick_phrases(self) -> tuple[str, ...]:
        if self.situation and time.monotonic() < self.situation_until:
            return SITUATION_QUICK_PHRASES.get(self.situation, DEFAULT_QUICK_PHRASES)
        return DEFAULT_QUICK_PHRASES

    def sigh_count(self) -> int:
        cutoff = time.monotonic() - SIGH_WINDOW_SEC
        while self.sighs and self.sighs[0] < cutoff:
            self.sighs.popleft()
        return len(self.sighs)


class ChatHub:
    def __init__(self, *, frame_interval_sec: float = 0.5, max_connections: int = 500, room_max_connections: int = 300) -> None:
        self.frame_interval_sec = frame_interval_sec
        self.max_connections = max_connections
        self.room_max_connections = room_max_connections
        self._rooms: dict[str, Room] = {}
        self._task: asyncio.Task[None] | None = None
        self._total = 0
        self.stats: dict[str, int] = {"frames": 0, "send_fail": 0, "dropped_messages": 0, "rejected_full": 0}

    # ---- 방과 연결 ----

    def room(self, room_id: str) -> Room | None:
        return self._rooms.get(room_id)

    def ensure_room(self, *, room_id: str, game_id: str, side: str, team: str) -> Room:
        room = self._rooms.get(room_id)
        if room is None:
            room = Room(room_id=room_id, game_id=game_id, side=side, team=team)
            self._rooms[room_id] = room
        return room

    def rooms_for_game(self, game_id: str) -> list[Room]:
        return [room for room in self._rooms.values() if room.game_id == game_id]

    def count(self, room_id: str) -> int:
        room = self._rooms.get(room_id)
        return len(room.connections) if room else 0

    @property
    def total_connections(self) -> int:
        return self._total

    def has_capacity(self, room: Room) -> bool:
        if self._total >= self.max_connections or len(room.connections) >= self.room_max_connections:
            self.stats["rejected_full"] += 1
            return False
        return True

    def add(self, room: Room, websocket: WebSocket) -> None:
        room.connections.add(websocket)
        self._total += 1
        room.dirty = True
        self._ensure_loop()

    def remove(self, room: Room, websocket: WebSocket) -> None:
        if websocket in room.connections:
            room.connections.discard(websocket)
            self._total -= 1
            room.dirty = True

    def drop_room(self, room_id: str) -> None:
        room = self._rooms.pop(room_id, None)
        if room is not None:
            self._total -= len(room.connections)
            room.connections.clear()

    # ---- 방에 넣기 ----

    def post_message(
        self, room: Room, message: dict[str, Any], *, device_hash: str, user_id: str | None, ip: str | None, quick: bool
    ) -> None:
        room.pending_messages.append(message)
        room.authors[message["i"]] = (device_hash, user_id, ip)
        while len(room.authors) > AUTHOR_INDEX_MAX:
            room.authors.popitem(last=False)
        if quick:
            room.sighs.append(time.monotonic())
        room.dirty = True

    def post_card(self, room: Room, card: dict[str, Any]) -> None:
        room.pending_cards.append(card)
        room.situation = card.get("k")
        room.situation_until = time.monotonic() + SITUATION_PHRASES_SEC
        room.dirty = True

    def hide_message(self, room: Room, message_id: str) -> None:
        room.pending_hidden.append(message_id)
        room.dirty = True

    def set_score(self, room: Room, score: dict[str, Any]) -> None:
        if score != room.score:
            room.score = score
            room.dirty = True

    def set_status(self, room: Room, status: str) -> None:
        if status != room.status:
            room.status = status
            room.dirty = True

    # ---- 프레임 ----

    def first_frame(
        self, room: Room, *, recent: list[dict[str, Any]], can_write: bool, hidden: list[str], me: str = ""
    ) -> dict[str, Any]:
        return {
            "me": me,
            "t": "i",
            "m": recent,
            "h": room.sigh_count(),
            "u": len(room.connections),
            "g": room.score,
            "st": room.status,
            "qp": list(room.quick_phrases()),
            "w": can_write,
            "hd": hidden,
        }

    def _build_frame(self, room: Room) -> dict[str, Any] | None:
        count = len(room.connections)
        sighs = room.sigh_count()
        if not room.dirty and count == room.last_count_sent and sighs == room.last_sigh_sent:
            return None
        frame: dict[str, Any] = {"t": "f", "u": count, "h": sighs, "st": room.status}
        if room.pending_messages:
            batch: list[dict[str, Any]] = []
            while room.pending_messages and len(batch) < MAX_MESSAGES_PER_FRAME:
                batch.append(room.pending_messages.popleft())
            overflow = len(room.pending_messages)
            if overflow:
                # 0.5초에 상한을 넘은 글은 전달하지 않는다(저장은 이미 큐에 들어가 있다).
                room.pending_messages.clear()
                room.dropped += overflow
                self.stats["dropped_messages"] += overflow
            frame["m"] = batch
        if room.pending_cards:
            frame["c"], room.pending_cards = room.pending_cards, []
            frame["qp"] = list(room.quick_phrases())
        elif room.situation and time.monotonic() >= room.situation_until:
            room.situation = None
            frame["qp"] = list(DEFAULT_QUICK_PHRASES)
        if room.pending_hidden:
            frame["hd"], room.pending_hidden = room.pending_hidden, []
        if room.score:
            frame["g"] = room.score
        room.dirty = False
        room.last_count_sent = count
        room.last_sigh_sent = sighs
        return frame

    async def _send(self, websocket: WebSocket, payload: dict[str, Any]) -> bool:
        try:
            await asyncio.wait_for(websocket.send_json(payload), timeout=SEND_TIMEOUT_SEC)
            return True
        except Exception:
            self.stats["send_fail"] += 1
            return False

    async def send_to(self, websocket: WebSocket, payload: dict[str, Any]) -> bool:
        return await self._send(websocket, payload)

    async def flush_room(self, room: Room) -> None:
        if not room.connections:
            # 보는 사람이 없으면 쌓인 것을 버린다(최근 글은 저장소 목록에 따로 남는다).
            room.pending_messages.clear()
            room.pending_cards.clear()
            room.pending_hidden.clear()
            room.dirty = False
            return
        frame = self._build_frame(room)
        if frame is None:
            return
        targets = list(room.connections)
        results = await asyncio.gather(*(self._send(ws, frame) for ws in targets))
        self.stats["frames"] += 1
        for ws, ok in zip(targets, results):
            if not ok:
                self.remove(room, ws)
                try:
                    await ws.close()
                except Exception:
                    pass

    async def close_room(self, room: Room, *, reason: str, extra: dict[str, Any] | None = None) -> None:
        payload = {"t": "x", "r": reason, **(extra or {})}
        targets = list(room.connections)
        await asyncio.gather(*(self._send(ws, payload) for ws in targets))
        for ws in targets:
            try:
                await ws.close(code=1000, reason=reason)
            except Exception:
                pass
        self.drop_room(room.room_id)

    # ---- 전송 루프: 연결이 하나라도 있을 때만 돈다 ----

    def _ensure_loop(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        idle_rounds = 0
        while True:
            await asyncio.sleep(self.frame_interval_sec)
            if self._total <= 0:
                idle_rounds += 1
                if idle_rounds * self.frame_interval_sec > 30:
                    for room_id in [rid for rid, room in self._rooms.items() if not room.connections]:
                        self._rooms.pop(room_id, None)
                    return
                continue
            idle_rounds = 0
            for room in list(self._rooms.values()):
                try:
                    await self.flush_room(room)
                except Exception:
                    logger.exception("chat frame flush failed: room=%s", room.room_id)

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass

    def snapshot_stats(self) -> dict[str, Any]:
        return {
            **self.stats,
            "rooms": len(self._rooms),
            "connections": self._total,
            "loop_running": bool(self._task and not self._task.done()),
        }
