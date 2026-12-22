"""담타존(경기 중 실시간 채팅) 테스트. openspec/changes/add-live-game-chat"""
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

API_ROOT = Path(__file__).resolve().parents[1]
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

DB_FILE = Path(__file__).parent / "test_backend.db"
JWT_SECRET = "test-jwt-secret-0123456789abcdef0123456789abcdef"
os.environ.setdefault("BASEHAPTIC_DATABASE_URL", f"sqlite+pysqlite:///{DB_FILE.as_posix()}")
os.environ.setdefault("BASEHAPTIC_CRAWLER_API_KEY", "test-key")
os.environ.setdefault("BASEHAPTIC_CORS_ALLOW_ORIGINS", "*")
os.environ.setdefault("BASEHAPTIC_SUPABASE_JWT_SECRET", JWT_SECRET)

from app.main import app  # noqa: E402
from app import main as main_module  # noqa: E402
from app.chat import filters  # noqa: E402
from app.chat import service as service_module  # noqa: E402
from app.chat.hub import MAX_MESSAGES_PER_FRAME, ChatHub  # noqa: E402
from app.chat.seed import DEFAULT_PATTERNS  # noqa: E402
from app.chat.storage import chat_metadata  # noqa: E402
from app.chat.store import MemoryChatStore, StoreUnavailable  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.models import Game  # noqa: E402

KST = timezone(timedelta(hours=9))
ADMIN = {"X-API-Key": "test-key"}
svc = main_module.chat_service
PATTERNS = filters.PatternSet.from_lists(DEFAULT_PATTERNS)


def today_prefix() -> str:
    return datetime.now(KST).strftime("%Y%m%d")


def put_game(game_id: str, *, status: str = "LIVE", home: str = "LG", away: str = "KT", updated_at: datetime | None = None, inning: str = "5회초") -> None:
    with SessionLocal() as db:
        game = db.get(Game, game_id) or Game(id=game_id, home_team=home, away_team=away)
        game.game_date = datetime.now(KST).date().isoformat()
        game.home_team, game.away_team = home, away
        game.status = status
        game.inning = inning
        game.home_score, game.away_score = 2, 1
        game.start_time = "18:30"
        db.add(game)
        db.commit()
        if updated_at is not None:
            db.execute(text("update games set updated_at = :ts where id = :id"), {"ts": updated_at, "id": game_id})
            db.commit()


@pytest.fixture(scope="module")
def client():
    init_db()
    chat_metadata.create_all(svc.storage._engine)
    with svc.storage._engine.begin() as conn:
        for table in ("chat_messages", "chat_reports", "chat_bans", "chat_nicknames", "chat_block_patterns"):
            conn.execute(text(f"delete from {table}"))
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def fresh_chat(client):
    """테스트마다 저장소·방·경기를 새로 만든다."""
    svc.store = MemoryChatStore()
    svc._config_memo = None
    svc._games_memo.clear()
    svc._scores.clear()
    svc._seen_events.clear()
    for room_id in list(svc.hub._rooms):
        svc.hub.drop_room(room_id)
    with SessionLocal() as db:
        db.execute(text("delete from games where id like :p"), {"p": f"{today_prefix()}CHAT%"})
        db.commit()
    yield


def open_chat(client, **config) -> None:
    response = client.post("/internal/chat/config", json={"status": "open", **config}, headers=ADMIN)
    assert response.status_code == 200, response.text


def session(client, device: str, *, team: str = "LG", **extra) -> dict:
    response = client.post("/chat/session", json={"deviceId": f"device-{device}-0001", "team": team, **extra}, headers=extra.pop("headers", None))
    assert response.status_code == 200, response.text
    return response.json()


def send(client, token: str, room: str, body: str, quick: bool = False):
    return client.post(f"/chat/rooms/{room}/messages", json={"text": body, "quick": quick}, headers={"X-Chat-Token": token})


def game_id(suffix: str = "1") -> str:
    return f"{today_prefix()}CHAT{suffix}"


# ---- 끄기 스위치와 방 목록 ----

def test_chat_is_off_by_default(client):
    put_game(game_id())
    assert client.get("/chat/rooms").json() == {"enabled": False}
    assert client.post("/chat/session", json={"deviceId": "device-off-0001"}).status_code == 403


def test_room_list_team_mode_and_title(client):
    put_game(game_id())
    put_game(game_id("2"), home="두산", away="SSG", status="CANCELED")
    open_chat(client)
    body = client.get("/chat/rooms", params={"team": "LG"}).json()
    assert body["enabled"] is True and body["mode"] == "team"
    assert body["title"] == "LG 단톡방"
    assert body["ws"].endswith("/ws/chat") and body["frameMs"] == 500
    games = {item["gameId"]: item for item in body["games"]}
    assert game_id("2") not in games  # 취소 경기는 방을 열지 않는다
    rooms = games[game_id()]["rooms"]
    assert [room["id"] for room in rooms] == [f"{game_id()}:H", f"{game_id()}:A"]
    assert [room["name"] for room in rooms] == ["LG", "KT"]
    assert all(room["state"] == "open" for room in rooms)
    assert games[game_id()]["mine"] is True


def test_room_list_merged_mode(client):
    put_game(game_id())
    open_chat(client, mode="merged")
    body = client.get("/chat/rooms").json()
    assert body["mode"] == "merged" and body["title"] == "단톡방"
    assert [room["id"] for room in body["games"][0]["rooms"]] == [f"{game_id()}:ALL"]
    token = session(client, "merged")["token"]
    assert send(client, token, f"{game_id()}:ALL", "하…").status_code == 200  # 합친 방은 누구나 쓴다
    assert send(client, token, f"{game_id()}:H", "하…").status_code == 404


def test_finished_game_closes_after_ten_minutes(client):
    put_game(game_id("F1"), status="FINISHED", updated_at=datetime.now(timezone.utc) - timedelta(minutes=3))
    put_game(game_id("F2"), status="FINISHED", updated_at=datetime.now(timezone.utc) - timedelta(minutes=30))
    open_chat(client)
    games = {item["gameId"]: item for item in client.get("/chat/rooms").json()["games"]}
    assert games[game_id("F1")]["state"] == "open"
    assert games[game_id("F2")]["state"] == "closed"
    token = session(client, "late")["token"]
    with client.websocket_connect(f"/ws/chat/{game_id('F2')}:H?t={token}&seat=1") as ws:
        assert ws.receive_json()["r"] == "closed"


def test_no_live_game_shows_next_game(client):
    put_game(game_id("S"), status="SCHEDULED")
    open_chat(client)
    body = client.get("/chat/rooms").json()
    assert body["next"]["gameId"] == game_id("S") and body["next"]["startTime"] == "18:30"


# ---- 입장과 닉네임 ----

def test_nickname_is_stable_and_reroll_is_limited(client):
    open_chat(client)
    first = session(client, "nick")
    assert session(client, "nick")["nickname"] == first["nickname"]
    assert first["fixed"] is False
    names = {first["nickname"]}
    for _ in range(3):
        names.add(session(client, "nick", reroll=True)["nickname"])
    assert len(names) >= 2
    limited = client.post("/chat/session", json={"deviceId": "device-nick-0001", "reroll": True})
    assert limited.status_code == 429 and limited.json()["code"] == "reroll_limit"


def test_tampered_token_is_rejected(client):
    put_game(game_id())
    open_chat(client)
    token = session(client, "tamper")["token"]
    assert send(client, token[:-2] + "xx", f"{game_id()}:H", "하…").status_code == 401
    assert client.post(f"/chat/rooms/{game_id()}:H/messages", json={"text": "하…"}).status_code == 401


def test_fixed_nickname_register_duplicate_and_impersonation(client):
    open_chat(client)
    user_a = jwt.encode({"sub": "11111111-1111-1111-1111-111111111111", "aud": "authenticated"}, JWT_SECRET, algorithm="HS256")
    user_b = jwt.encode({"sub": "22222222-2222-2222-2222-222222222222", "aud": "authenticated"}, JWT_SECRET, algorithm="HS256")
    ok = client.put("/chat/nickname", json={"nickname": "불꽃직구"}, headers={"Authorization": f"Bearer {user_a}"})
    assert ok.status_code == 200 and ok.json()["nickname"] == "불꽃직구"
    taken = client.put("/chat/nickname", json={"nickname": "불꽃 직구"}, headers={"Authorization": f"Bearer {user_b}"})
    assert taken.status_code == 409
    fake = client.put("/chat/nickname", json={"nickname": "LG운영자"}, headers={"Authorization": f"Bearer {user_b}"})
    assert fake.status_code == 422 and fake.json()["code"] == "nickname_impersonate"
    assert client.put("/chat/nickname", json={"nickname": "아무개"}).status_code in (401, 422)
    logged_in = client.post("/chat/session", json={"deviceId": "device-fixed-0001"}, headers={"Authorization": f"Bearer {user_a}"}).json()
    assert logged_in["fixed"] is True and logged_in["nickname"] == "불꽃직구"
    assert session(client, "fixed")["fixed"] is False  # 로그아웃하면 무작위 닉네임


# ---- 방, 쓰기 고정, 전달 ----

def read_until(ws, key: str, timeout: float = 3.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        frame = ws.receive_json()
        if key in frame:
            return frame
    raise AssertionError(f"no frame with {key}")


def test_send_reaches_room_and_other_room_is_read_only(client):
    put_game(game_id())
    open_chat(client)
    home, away = f"{game_id()}:H", f"{game_id()}:A"
    writer = session(client, "writer")
    reader = session(client, "reader", team="KT")
    with client.websocket_connect(f"/ws/chat/{home}?t={writer['token']}&seat=1") as ws:
        first = ws.receive_json()
        assert first["t"] == "i" and first["w"] is True and first["g"] == {"hs": 2, "as": 1, "in": "5회초", "st": "LIVE"}
        assert first["qp"]
        started = time.time()
        assert send(client, writer["token"], home, "아 씨발 또 실책이네").status_code == 200
        frame = read_until(ws, "m")
        assert time.time() - started < 1.0  # 1초 안에 전달
        message = frame["m"][0]
        assert first["me"] == message["s"]  # 내 글을 구분할 표식
        assert message["x"] == "아 씨발 또 실책이네" and message["r"] == 1  # 거친 말은 통과하고 표시만 붙는다
        assert message["n"] == writer["nickname"] and message["k"] == "LG"
        assert set(message) <= {"i", "n", "k", "s", "x", "r", "f", "q"}  # 기기·접속 정보는 나가지 않는다
        # 상대 팀 방에서는 구경만 한다
        with client.websocket_connect(f"/ws/chat/{away}?t={writer['token']}&seat=1") as other:
            assert other.receive_json()["w"] is False
        blocked = send(client, writer["token"], away, "하…")
        assert blocked.status_code == 403 and blocked.json()["code"] == "readonly_room"
        # 앉을 방을 정하지 않은 기기는 쓸 수 없다
        assert send(client, reader["token"], home, "하…").json()["code"] == "readonly_room"
    # 뒤늦게 들어오면 최근 글만 받는다
    with client.websocket_connect(f"/ws/chat/{home}?t={reader['token']}") as ws:
        first = ws.receive_json()
        assert first["w"] is False and [m["x"] for m in first["m"]] == ["아 씨발 또 실책이네"]


def test_quick_phrase_counts_sighs(client):
    put_game(game_id())
    open_chat(client)
    room = f"{game_id()}:H"
    token = session(client, "sigh")["token"]
    with client.websocket_connect(f"/ws/chat/{room}?t={token}&seat=1") as ws:
        ws.receive_json()
        assert send(client, token, room, "하…", quick=True).status_code == 200
        frame = read_until(ws, "m")
        assert frame["m"][0]["q"] == 1 and frame["h"] == 1 and frame["u"] == 1


@pytest.mark.parametrize(
    "body,code",
    [
        ("www.naver.com 와라", "link"),
        ("오픈채팅 들어와", "invite"),
        ("010-1234-5678 연락줘", "phone"),
        ("공일공 일이삼사 오육칠팔", "phone"),
        ("0 1 0 1 2 3 4 5 6 7 8", "phone"),
        ("칼로 찌른다", "blocked"),
        ("죽고 싶다 진짜", "selfharm"),
        ("가" * 41, "too_long"),
    ],
)
def test_send_rejections(client, body, code):
    put_game(game_id())
    open_chat(client)
    room = f"{game_id()}:H"
    token = session(client, f"rej{abs(hash(body)) % 9999}")["token"]
    with client.websocket_connect(f"/ws/chat/{room}?t={token}&seat=1") as ws:
        ws.receive_json()
        response = send(client, token, room, body)
    assert response.status_code == 422 and response.json()["code"] == code
    if code == "selfharm":
        assert "109" in response.json()["message"]
    if code == "link":
        assert response.json()["message"] == "링크는 보낼 수 없어요"


@pytest.mark.parametrize("body", ["단톡방 분위기 뭐냐", "3대2로 지고 있네 9회말 2아웃", "투수 0.1이닝 5실점", "감독 나가라 병신아", "하… 이게 야구냐"])
def test_rough_or_ordinary_text_passes(body):
    assert filters.check_message(body, PATTERNS).ok


def test_spam_warns_then_mutes(client):
    put_game(game_id())
    open_chat(client)
    room = f"{game_id()}:H"
    token = session(client, "spam")["token"]
    with client.websocket_connect(f"/ws/chat/{room}?t={token}&seat=1") as ws:
        ws.receive_json()
        codes = [send(client, token, room, f"글 {i}").json().get("code") for i in range(9)]
    assert codes[:6] == [None] * 6
    assert codes[6] == "slow_down" and codes[7] == "muted" and codes[8] == "muted"


def test_same_text_three_times_warns(client):
    put_game(game_id())
    open_chat(client)
    room = f"{game_id()}:H"
    token = session(client, "dup")["token"]
    with client.websocket_connect(f"/ws/chat/{room}?t={token}&seat=1") as ws:
        ws.receive_json()
        codes = [send(client, token, room, "나가라").json().get("code") for _ in range(3)]
    assert codes == [None, None, "slow_down"]


def test_reports_hide_message_and_ban_author(client):
    put_game(game_id())
    open_chat(client)
    room = f"{game_id()}:H"
    author = session(client, "author")["token"]
    reporters = [session(client, f"rep{i}")["token"] for i in range(3)]
    with client.websocket_connect(f"/ws/chat/{room}?t={author}&seat=1") as ws:
        ws.receive_json()
        message_id = send(client, author, room, "신고당할 글").json()["id"]
        read_until(ws, "m")
        report = lambda token, reason="abuse": client.post(  # noqa: E731
            "/chat/reports", json={"roomId": room, "messageId": message_id, "reason": reason}, headers={"X-Chat-Token": token}
        )
        assert report(reporters[0]).json() == {"ok": True, "accepted": True}
        assert report(reporters[0]).json()["accepted"] is False  # 같은 기기 중복 신고
        assert report(author).json()["accepted"] is False  # 자기 글 신고는 세지 않는다
        assert report(reporters[1], "hate").json()["accepted"] is True
        assert report(reporters[0], "nope").status_code == 422
        assert send(client, author, room, "아직 보낼 수 있다").status_code == 200
        assert report(reporters[2], "spam").json()["accepted"] is True  # 3건째에 가려진다
        assert read_until(ws, "hd")["hd"] == [message_id]
        banned = send(client, author, room, "더 못 보낸다")
        assert banned.status_code == 403 and banned.json()["code"] == "banned"
    with client.websocket_connect(f"/ws/chat/{room}?t={reporters[0]}") as ws:
        first = ws.receive_json()
        assert message_id in first["hd"] and message_id not in [m["i"] for m in first["m"]]
    client.portal.call(svc.storage.flush)
    with svc.storage._engine.connect() as conn:
        row = conn.execute(text("select hidden, device_hash, ip, nickname from chat_messages where id = :id"), {"id": message_id}).one()
        assert bool(row.hidden) is True and row.device_hash and row.ip
        statuses = [r[0] for r in conn.execute(text("select status from chat_reports where message_id = :id"), {"id": message_id})]
        assert statuses == ["auto_hidden"] * 3
        assert conn.execute(text("select count(*) from chat_bans where scope = 'game' and game_id = :g"), {"g": game_id()}).scalar() == 1


def test_operator_global_ban_blocks_send(client):
    put_game(game_id())
    open_chat(client)
    room = f"{game_id()}:H"
    info = session(client, "opban")
    device_hash = svc.device_hash("device-opban-0001")
    with svc.storage._engine.begin() as conn:
        conn.execute(
            text("insert into chat_bans (device_hash, scope, reason, created_at) values (:d, 'global', 'test', :now)"),
            {"d": device_hash, "now": datetime.now(timezone.utc)},
        )
    client.portal.call(svc.refresh_rules)
    with client.websocket_connect(f"/ws/chat/{room}?t={info['token']}&seat=1") as ws:
        ws.receive_json()
        assert send(client, info["token"], room, "하…").json()["code"] == "banned"
    with svc.storage._engine.begin() as conn:
        conn.execute(text("delete from chat_bans"))
    client.portal.call(svc.refresh_rules)


def test_new_block_pattern_applies_without_redeploy(client):
    put_game(game_id())
    open_chat(client)
    room = f"{game_id()}:H"
    token = session(client, "pattern")["token"]
    with svc.storage._engine.begin() as conn:
        for category, patterns in DEFAULT_PATTERNS.items():
            for pattern in patterns:
                conn.execute(
                    text("insert into chat_block_patterns (pattern, category, enabled, note) values (:p, :c, :e, '')"),
                    {"p": pattern, "c": category, "e": True},
                )
        conn.execute(text("insert into chat_block_patterns (pattern, category, enabled, note) values ('새금칙어', 'block', :e, '')"), {"e": True})
    with client.websocket_connect(f"/ws/chat/{room}?t={token}&seat=1") as ws:
        ws.receive_json()
        assert send(client, token, room, "새 금칙어 테스트").status_code == 200
        client.portal.call(svc.refresh_rules)
        assert send(client, token, room, "새 금칙어 다시").json()["code"] == "blocked"
    with svc.storage._engine.begin() as conn:
        conn.execute(text("delete from chat_block_patterns"))
    svc.patterns = PATTERNS


def test_readonly_and_off_switch(client):
    put_game(game_id())
    open_chat(client)
    room = f"{game_id()}:H"
    token = session(client, "switch")["token"]
    with client.websocket_connect(f"/ws/chat/{room}?t={token}&seat=1") as ws:
        ws.receive_json()
        client.post("/internal/chat/config", json={"roomId": room, "roomStatus": "readonly"}, headers=ADMIN)
        assert send(client, token, room, "하…").json()["code"] == "readonly"
        assert send(client, token, f"{game_id()}:A", "하…").json()["code"] != "readonly"
    client.post("/internal/chat/config", json={"status": "off"}, headers=ADMIN)
    assert client.get("/chat/rooms").json() == {"enabled": False}
    assert send(client, token, room, "하…").json()["code"] == "closed"
    with client.websocket_connect(f"/ws/chat/{room}?t={token}") as ws:
        assert ws.receive_json()["t"] == "x"
    assert client.post("/internal/chat/config", json={"status": "open"}).status_code == 401


def test_store_outage_turns_chat_off_but_game_api_works(client):
    put_game(game_id())
    open_chat(client)
    token = session(client, "outage")["token"]

    class BrokenStore(MemoryChatStore):
        kind = "broken"

        async def get(self, key):
            raise StoreUnavailable("down")

        async def set(self, *args, **kwargs):
            raise StoreUnavailable("down")

        async def incr(self, *args, **kwargs):
            raise StoreUnavailable("down")

    svc.store = BrokenStore()
    svc._config_memo = None
    assert client.get("/chat/rooms").json() == {"enabled": False}
    assert send(client, token, f"{game_id()}:H", "하…").json()["code"] == "closed"
    assert client.get("/games", params={"date": datetime.now(KST).date().isoformat()}).status_code == 200
    assert client.get(f"/games/{game_id()}/state").status_code == 200


# ---- 묶음 전송과 이벤트 카드 ----

def test_frame_caps_messages_and_skips_when_unchanged():
    hub = ChatHub(frame_interval_sec=0.5)
    room = hub.ensure_room(room_id="G:H", game_id="G", side="H", team="LG")
    for i in range(20):
        hub.post_message(room, {"i": f"m{i}", "x": str(i)}, device_hash="d", user_id=None, ip=None, quick=False)
    frame = hub._build_frame(room)
    assert len(frame["m"]) == MAX_MESSAGES_PER_FRAME and room.dropped == 12
    assert hub._build_frame(room) is None  # 변화가 없으면 보내지 않는다


def test_event_cards_go_to_disadvantaged_team_without_player_names(client):
    put_game(game_id())
    open_chat(client)
    home, away = f"{game_id()}:H", f"{game_id()}:A"
    home_token = session(client, "cardh")["token"]
    away_token = session(client, "carda", team="KT")["token"]
    with client.websocket_connect(f"/ws/chat/{home}?t={home_token}&seat=1") as ws_home, client.websocket_connect(
        f"/ws/chat/{away}?t={away_token}&seat=1"
    ) as ws_away:
        ws_home.receive_json()
        ws_away.receive_json()
        # 5회초(원정 KT 공격): 홈 LG 가 실책으로 실점
        events = {"type": "events", "payload": {"items": [
            {"id": "e1", "type": "SCORE", "inning": "5회초", "description": "유격수 오지환 실책으로 3루주자 홈인"},
            {"id": "e2", "type": "DOUBLE_PLAY", "inning": "5회초", "description": "강백호 병살타"},
        ]}}
        client.portal.call(lambda: _hook(game_id(), events))
        card = read_until(ws_home, "c")
        assert card["c"] == [{"i": card["c"][0]["i"], "x": "5회초 실책으로 실점", "k": "error"}]
        assert "오지환" not in card["c"][0]["x"] and card["qp"] == ["아 실책…", "글러브 뭐하냐", "하…", "집에 가자"]
        away_card = read_until(ws_away, "c")
        assert [c["x"] for c in away_card["c"]] == ["5회초 병살"]  # 공격 팀 방에는 병살만
        # 점수가 뒤집히면 역전 허용 카드와 점수 한 줄 갱신
        state = {"type": "state", "payload": {"homeScore": 2, "awayScore": 3, "inning": "5회초", "status": "LIVE"}}
        client.portal.call(lambda: _hook(game_id(), state))
        reversal = read_until(ws_home, "c")
        assert reversal["c"][0]["x"] == "5회초 역전 허용" and reversal["g"]["as"] == 3


async def _hook(game: str, message: dict) -> None:
    svc.on_game_message(game, message)


def test_connection_limit_rejects_with_full(client):
    put_game(game_id())
    open_chat(client)
    room = f"{game_id()}:H"
    token = session(client, "full")["token"]
    original = svc.hub.max_connections
    svc.hub.max_connections = 1
    try:
        with client.websocket_connect(f"/ws/chat/{room}?t={token}&seat=1") as ws:
            assert ws.receive_json()["t"] == "i"
            with client.websocket_connect(f"/ws/chat/{room}?t={token}") as second:
                assert second.receive_json()["r"] == "full"
            with client.websocket_connect(f"/ws/games/{game_id()}") as game_ws:  # 경기 스트림은 영향 없다
                assert game_ws.receive_json()["type"] == "state"
    finally:
        svc.hub.max_connections = original


# ---- 저장과 보관 ----

def test_retention_keeps_messages_with_open_reports(client):
    old = datetime.now(timezone.utc) - timedelta(days=31)
    with svc.storage._engine.begin() as conn:
        for message_id, created in (("old-plain", old), ("old-reported", old), ("fresh", datetime.now(timezone.utc))):
            conn.execute(
                text(
                    "insert into chat_messages (id, game_id, room_id, team, device_hash, nickname, body, kind, rough, hidden, created_at) "
                    "values (:id, 'g', 'g:H', 'LG', 'd', 'n', 'b', 'text', :f, :f, :created)"
                ),
                {"id": message_id, "created": created, "f": False},
            )
        conn.execute(
            text("insert into chat_reports (message_id, game_id, reporter_hash, reason, status, created_at) values ('old-reported', 'g', 'r', 'abuse', 'pending', :now)"),
            {"now": old},
        )
    assert client.portal.call(lambda: svc.storage.purge_expired(retention_days=30)) == 1
    with svc.storage._engine.connect() as conn:
        remaining = {row[0] for row in conn.execute(text("select id from chat_messages where id in ('old-plain', 'old-reported', 'fresh')"))}
    assert remaining == {"old-reported", "fresh"}


def test_storage_queue_drops_oldest_over_limit():
    from app.chat import storage as storage_module

    queue = storage_module.ChatStorage(svc.storage._engine)
    for i in range(storage_module.QUEUE_MAX + 5):
        queue.enqueue_message({"id": str(i)})
    assert len(queue._messages) == storage_module.QUEUE_MAX and queue.stats["dropped_overflow"] == 5
    assert queue._messages[0]["id"] == "5"


def test_seed_patterns_match_migration():
    sql = (API_ROOT.parents[1] / "db" / "migrations" / "20261222_001_add_live_game_chat.sql").read_text(encoding="utf-8")
    rows = re.findall(r"\('((?:[^']|'')*)', '(block|selfharm|rough|impersonate)', '[^']*'\)", sql)
    from_sql: dict[str, list[str]] = {}
    for pattern, category in rows:
        from_sql.setdefault(category, []).append(pattern)
    assert {key: tuple(value) for key, value in from_sql.items()} == DEFAULT_PATTERNS


def test_operator_reports_unhide_and_ban_endpoints(client):
    put_game(game_id())
    open_chat(client, reportThreshold=1)
    room = f"{game_id()}:H"
    author = session(client, "opauthor")["token"]
    reporter = session(client, "opreporter")["token"]
    with client.websocket_connect(f"/ws/chat/{room}?t={author}&seat=1") as ws:
        ws.receive_json()
        message_id = send(client, author, room, "운영자가 볼 글").json()["id"]
        client.post("/chat/reports", json={"roomId": room, "messageId": message_id, "reason": "privacy"}, headers={"X-Chat-Token": reporter})
    client.portal.call(svc.storage.flush)
    assert client.get("/internal/chat/reports").status_code == 401
    items = client.get("/internal/chat/reports", params={"status": "auto_hidden"}, headers=ADMIN).json()["items"]
    mine = next(item for item in items if item["message_id"] == message_id)
    assert mine["body"] == "운영자가 볼 글" and bool(mine["hidden"]) is True and mine["device_hash"]
    unhide = client.post("/internal/chat/moderate", json={"action": "unhide", "messageId": message_id}, headers=ADMIN)
    assert unhide.json() == {"ok": True, "changed": 1}
    with svc.storage._engine.connect() as conn:
        assert bool(conn.execute(text("select hidden from chat_messages where id = :id"), {"id": message_id}).scalar()) is False
    device_hash = svc.device_hash("device-opreporter-0001")
    assert client.post("/internal/chat/moderate", json={"action": "ban", "deviceHash": device_hash, "days": 7, "reason": "t"}, headers=ADMIN).json()["ok"]
    with client.websocket_connect(f"/ws/chat/{room}?t={reporter}&seat=1") as ws:
        ws.receive_json()
        assert send(client, reporter, room, "하…").json()["code"] == "banned"
        assert client.post("/internal/chat/moderate", json={"action": "unban", "deviceHash": device_hash}, headers=ADMIN).json()["changed"] == 1
        assert send(client, reporter, room, "하…").status_code == 200


def test_account_deletion_forgets_nickname_and_unlinks_messages(client):
    open_chat(client)
    user_id = "33333333-3333-3333-3333-333333333333"
    token = jwt.encode({"sub": user_id, "aud": "authenticated"}, JWT_SECRET, algorithm="HS256")
    assert client.put("/chat/nickname", json={"nickname": "곧떠날사람"}, headers={"Authorization": f"Bearer {token}"}).status_code == 200
    with svc.storage._engine.begin() as conn:
        conn.execute(
            text(
                "insert into chat_messages (id, game_id, room_id, team, device_hash, user_id, nickname, body, kind, rough, hidden, created_at) "
                "values ('leaver-msg', 'g', 'g:H', 'LG', 'd', :u, '곧떠날사람', 'b', 'text', :f, :f, :now)"
            ),
            {"u": user_id, "f": False, "now": datetime.now(timezone.utc)},
        )
    client.portal.call(lambda: svc.forget_user(user_id))
    with svc.storage._engine.connect() as conn:
        assert conn.execute(text("select count(*) from chat_nicknames where user_id = :u"), {"u": user_id}).scalar() == 0
        assert conn.execute(text("select user_id from chat_messages where id = 'leaver-msg'")).scalar() is None
    again = client.post("/chat/session", json={"deviceId": "device-leaver-0001"}, headers={"Authorization": f"Bearer {token}"}).json()
    assert again["fixed"] is False
