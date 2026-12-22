"""담타존 HTTP·실시간 통로. 경기 스트림(/ws/games)과 분리된 주소를 쓴다."""
from __future__ import annotations

import logging
import secrets
from typing import Any, Callable

from fastapi import APIRouter, Header, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .service import STATUS_OFF, ChatError, ChatService
from .store import StoreUnavailable

logger = logging.getLogger(__name__)


class SessionRequest(BaseModel):
    deviceId: str = Field(min_length=8, max_length=128)
    team: str = Field(default="", max_length=32)
    reroll: bool = False


class NicknameRequest(BaseModel):
    nickname: str = Field(min_length=1, max_length=32)


class SendRequest(BaseModel):
    text: str = Field(min_length=1, max_length=200)
    quick: bool = False


class ReportRequest(BaseModel):
    roomId: str = Field(min_length=3, max_length=80)
    messageId: str = Field(min_length=4, max_length=32)
    reason: str = Field(min_length=1, max_length=16)


class AdminModerateRequest(BaseModel):
    action: str = Field(pattern="^(unhide|resolve|ban|unban)$")
    messageId: str | None = Field(default=None, max_length=32)
    deviceHash: str | None = Field(default=None, max_length=64)
    ip: str | None = Field(default=None, max_length=64)
    days: int | None = Field(default=None, ge=1, le=3650)
    reason: str = Field(default="", max_length=200)


class AdminConfigRequest(BaseModel):
    status: str | None = None
    mode: str | None = None
    reportThreshold: int | None = Field(default=None, ge=1, le=50)
    roomId: str | None = Field(default=None, max_length=80)
    roomStatus: str | None = None


def _error(exc: ChatError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.payload())


def client_ip(request: Request | WebSocket) -> str | None:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64] or None
    return request.client.host[:64] if request.client else None


def ws_base_url(request: Request, configured: str) -> str:
    if configured:
        return configured
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{'wss' if proto == 'https' else 'ws'}://{host}"


def build_router(
    service: ChatService,
    *,
    user_id_from_authorization: Callable[[str], str],
    crawler_api_key: str,
) -> APIRouter:
    router = APIRouter()

    @router.get("/chat/rooms")
    async def list_rooms(request: Request, team: str | None = Query(default=None, max_length=32)) -> dict[str, Any]:
        return await service.list_rooms(team=team, ws_base=ws_base_url(request, service.settings.chat_ws_base_url))

    @router.post("/chat/session")
    async def open_session(payload: SessionRequest, authorization: str | None = Header(default=None)) -> Any:
        user_id = None
        if authorization:
            try:
                user_id = user_id_from_authorization(authorization)
            except Exception:
                user_id = None  # 로그인 토큰이 낡았으면 무작위 닉네임으로 들어온다
        try:
            return await service.open_session(
                device_id=payload.deviceId, team=payload.team, user_id=user_id, reroll=payload.reroll
            )
        except ChatError as exc:
            return _error(exc)

    @router.put("/chat/nickname")
    async def register_nickname(payload: NicknameRequest, authorization: str = Header()) -> Any:
        user_id = user_id_from_authorization(authorization)
        try:
            return await service.register_nickname(user_id=user_id, raw=payload.nickname)
        except ChatError as exc:
            return _error(exc)

    @router.post("/chat/rooms/{room_id}/messages")
    async def send_message(
        room_id: str, payload: SendRequest, request: Request, x_chat_token: str | None = Header(default=None)
    ) -> Any:
        try:
            session = service.read_token(x_chat_token)
            return await service.send(
                session=session, room_id=room_id, text=payload.text, quick=payload.quick, ip=client_ip(request)
            )
        except ChatError as exc:
            return _error(exc)

    @router.post("/chat/reports")
    async def report_message(payload: ReportRequest, request: Request, x_chat_token: str | None = Header(default=None)) -> Any:
        try:
            session = service.read_token(x_chat_token)
            return await service.report(
                session=session, room_id=payload.roomId, message_id=payload.messageId, reason=payload.reason,
                ip=client_ip(request),
            )
        except ChatError as exc:
            return _error(exc)

    @router.get("/internal/chat/stats")
    async def chat_stats(x_api_key: str | None = Header(default=None)) -> Any:
        if x_api_key is None or not secrets.compare_digest(x_api_key, crawler_api_key):
            return JSONResponse(status_code=401, content={"detail": "unauthorized"})
        return {"config": await service.config(), **service.snapshot_stats()}

    @router.post("/internal/chat/config")
    async def chat_config(payload: AdminConfigRequest, x_api_key: str | None = Header(default=None)) -> Any:
        """운영자 스위치: 전체 상태, 방 구성, 신고 기준 수, 방 하나의 상태."""
        if x_api_key is None or not secrets.compare_digest(x_api_key, crawler_api_key):
            return JSONResponse(status_code=401, content={"detail": "unauthorized"})
        try:
            if payload.roomId:
                await service.set_room_status(payload.roomId, payload.roomStatus)
            config = await service.set_config(status=payload.status, mode=payload.mode, threshold=payload.reportThreshold)
            return {"ok": True, "config": config}
        except ChatError as exc:
            return _error(exc)
        except StoreUnavailable:
            return JSONResponse(status_code=503, content={"ok": False, "code": "store_unavailable"})

    @router.get("/internal/chat/reports")
    async def chat_reports(
        x_api_key: str | None = Header(default=None),
        status: str | None = Query(default=None, max_length=16),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> Any:
        if x_api_key is None or not secrets.compare_digest(x_api_key, crawler_api_key):
            return JSONResponse(status_code=401, content={"detail": "unauthorized"})
        return {"items": await service.storage.list_reports(limit=limit, status=status)}

    @router.post("/internal/chat/moderate")
    async def chat_moderate(payload: AdminModerateRequest, x_api_key: str | None = Header(default=None)) -> Any:
        """운영자 조치: 가림 해제(unhide), 신고 처리 완료(resolve), 기기·접속 주소 정지(ban)와 해제(unban)."""
        if x_api_key is None or not secrets.compare_digest(x_api_key, crawler_api_key):
            return JSONResponse(status_code=401, content={"detail": "unauthorized"})
        if payload.action in ("unhide", "resolve"):
            if not payload.messageId:
                return JSONResponse(status_code=422, content={"ok": False, "code": "message_required"})
            changed = await service.storage.resolve_report(payload.messageId, unhide=payload.action == "unhide")
            return {"ok": True, "changed": changed}
        if not (payload.deviceHash or payload.ip):
            return JSONResponse(status_code=422, content={"ok": False, "code": "target_required"})
        if payload.action == "ban":
            await service.storage.ban(device_hash=payload.deviceHash, ip=payload.ip, days=payload.days, reason=payload.reason)
            changed = 1
        else:
            changed = await service.storage.unban(device_hash=payload.deviceHash, ip=payload.ip)
        await service.refresh_rules()
        return {"ok": True, "changed": changed}

    @router.websocket("/ws/chat/{room_id}")
    async def chat_stream(websocket: WebSocket, room_id: str, t: str = "", seat: int = 0) -> None:
        try:
            await websocket.accept()
        except Exception:
            return
        room = None
        try:
            try:
                session = service.read_token(t)
                info = await service.resolve_room(room_id)
                room = service.hub_room(info)
                if not service.hub.has_capacity(room):
                    raise ChatError(503, "full", "지금은 자리가 찼어요")
                can_write = await service.seat(session=session, info=info, claim=bool(seat))
                recent, hidden = await service.recent(room_id)
            except ChatError as exc:
                await service.hub.send_to(websocket, {"t": "x", "r": exc.code, "msg": exc.message})
                await websocket.close(code=1008, reason=exc.code)
                room = None
                return
            except StoreUnavailable:
                await service.hub.send_to(websocket, {"t": "x", "r": STATUS_OFF})
                await websocket.close(code=1013, reason=STATUS_OFF)
                room = None
                return
            service.hub.add(room, websocket)
            service.ensure_watch()
            await service.hub.send_to(
                websocket,
                service.hub.first_frame(
                    room, recent=recent, can_write=can_write and info.state == "open", hidden=hidden,
                    me=service.sender_mark(session.device_hash, info.game_id),
                ),
            )
            while True:
                await websocket.receive_text()  # 클라이언트는 보내지 않는다. 연결 유지 신호만 받는다.
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            logger.debug("chat stream closed: %s", exc)
        finally:
            if room is not None:
                service.hub.remove(room, websocket)

    return router
