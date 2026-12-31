"""분풀이(venting) 백엔드 Phase 2 단위 테스트.

- regret 산정: 패배팀 후보 선별 / 무승부·플래그OFF 스킵 / 재산정 방지 / 실명 미저장 / LLM 폴백
- 지표 수집 + 팀 랭킹 집계
"""

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

API_ROOT = Path(__file__).resolve().parents[1]
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

DB_FILE = Path(__file__).parent / "test_venting.db"
if DB_FILE.exists():
    DB_FILE.unlink()

os.environ.setdefault("BASEHAPTIC_DATABASE_URL", f"sqlite+pysqlite:///{DB_FILE.as_posix()}")
os.environ.setdefault("BASEHAPTIC_CRAWLER_API_KEY", "test-key")
os.environ.setdefault("BASEHAPTIC_SUPABASE_URL", "https://test-project.invalid")
os.environ.setdefault("BASEHAPTIC_SUPABASE_JWT_SECRET", "test-jwt-secret-0123456789abcdef0123456789abcdef")

from app import venting as venting_module  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    Game,
    GameBatterStat,
    GameEvent,
    GameLineupSlot,
    GamePitcherStat,
    TeamManager,
    VentingEvent,
    VentingRegretCache,
)

Base.metadata.create_all(bind=engine)
client = TestClient(app)
_settings = get_settings()


def _login_token(user_id: str) -> str:
    import jwt

    now = int(datetime.now(timezone.utc).timestamp())
    return jwt.encode(
        {"sub": user_id, "aud": "authenticated", "iss": "https://test-project.invalid/auth/v1", "iat": now, "exp": now + 3600},
        "test-jwt-secret-0123456789abcdef0123456789abcdef",
        algorithm="HS256",
    )


def _enable(*, llm: bool = False) -> None:
    _settings.venting_backend_enabled = True
    _settings.venting_llm_enabled = llm


def _disable() -> None:
    _settings.venting_backend_enabled = False
    _settings.venting_llm_enabled = False


def _seed_finished_game(game_id: str, *, home_score: int, away_score: int) -> None:
    """away 팀이 지는(기본) FINISHED 경기 + 이벤트/박스스코어 시드."""
    with SessionLocal() as db:
        db.add(
            Game(
                id=game_id,
                home_team="Doosan",
                away_team="LG",
                status="FINISHED",
                inning="경기 종료",
                home_score=home_score,
                away_score=away_score,
            )
        )
        # away 공격(7회초) 병살, away 수비(7회말) 실점
        db.add_all(
            [
                GameEvent(
                    game_id=game_id, source_event_id="e1", event_type="DOUBLE_PLAY",
                    description="병살타", event_time=datetime.now(timezone.utc),
                    batter="홍길동", inning="7회초",
                    payload_json={"wpaByPlate": -0.12, "outAfter": 3},
                ),
                GameEvent(
                    game_id=game_id, source_event_id="e2", event_type="SCORE",
                    description="적시타 실점", event_time=datetime.now(timezone.utc),
                    pitcher="김투수", inning="7회말",
                    payload_json={"wpaByPlate": -0.20},
                ),
                GameEvent(
                    game_id=game_id, source_event_id="e3", event_type="OUT",
                    description="삼진", event_time=datetime.now(timezone.utc),
                    batter="이타자", inning="9회초",
                    payload_json={"wpaByPlate": -0.08},
                ),
            ]
        )
        db.add_all(
            [
                GameBatterStat(game_id=game_id, team_side="away", player_name="홍길동", batting_order=5),
                GameBatterStat(game_id=game_id, team_side="away", player_name="이타자", batting_order=3),
                GamePitcherStat(game_id=game_id, team_side="away", player_name="김투수", appearance_order=1, is_starter=True),
            ]
        )
        db.commit()


def _cache_for(game_id: str) -> VentingRegretCache | None:
    with SessionLocal() as db:
        return db.query(VentingRegretCache).filter_by(game_id=game_id).first()


def test_regret_endpoint_returns_empty_when_disabled():
    _disable()
    resp = client.get("/games/none/venting/regret-top5")
    assert resp.status_code == 200
    assert resp.json()["items"] == []


def test_compute_regret_rule_fallback_no_real_names():
    _enable(llm=False)
    gid = "20260810DoosanLG0"
    _seed_finished_game(gid, home_score=7, away_score=2)
    venting_module.compute_regret_for_game(gid)

    cache = _cache_for(gid)
    assert cache is not None
    assert cache.team_code == "LG"  # 패배팀
    assert cache.source == "rule_fallback"
    labels = {item["role_label"] for item in cache.items}
    assert "5번 타자" in labels  # 병살 타자
    assert "선발 투수" in labels  # 실점 투수
    # 실명은 캐시에 절대 저장되지 않는다
    dumped = json.dumps(cache.items, ensure_ascii=False)
    for name in ("홍길동", "김투수", "이타자"):
        assert name not in dumped

    # 엔드포인트가 캐시를 그대로 반환 + 감독 6번째
    resp = client.get(f"/games/{gid}/venting/regret-top5")
    assert resp.status_code == 200
    body = resp.json()
    assert body["teamCode"] == "LG"
    assert len(body["items"]) >= 2


def test_compute_regret_skips_draw():
    _enable()
    gid = "20260810DrawGame0"
    _seed_finished_game(gid, home_score=3, away_score=3)
    venting_module.compute_regret_for_game(gid)
    assert _cache_for(gid) is None


def test_compute_regret_skips_when_disabled():
    _disable()
    gid = "20260810DisabledGame0"
    _seed_finished_game(gid, home_score=5, away_score=1)
    venting_module.compute_regret_for_game(gid)
    assert _cache_for(gid) is None


def test_compute_regret_not_recomputed():
    _enable()
    gid = "20260810RecomputeGame0"
    _seed_finished_game(gid, home_score=6, away_score=0)
    venting_module.compute_regret_for_game(gid)
    first = _cache_for(gid)
    assert first is not None
    first_computed = first.computed_at
    venting_module.compute_regret_for_game(gid)  # 2회차
    second = _cache_for(gid)
    assert second.computed_at == first_computed  # 재산정 안 됨


def test_manager_attached_as_sixth():
    _enable()
    gid = "20260810ManagerGame0"
    _seed_finished_game(gid, home_score=8, away_score=2)
    with SessionLocal() as db:
        db.add(TeamManager(team_code="LG", manager_name="염경엽", season="2026"))
        db.commit()
    venting_module.compute_regret_for_game(gid)
    resp = client.get(f"/games/{gid}/venting/regret-top5")
    assert resp.json()["manager"] == "염경엽"


def test_llm_ranking_falls_back_on_failure():
    _enable(llm=True)
    _settings.venting_llm_api_key = "sk-bad"
    _settings.venting_llm_model = "gpt-5.6-luna"
    _settings.venting_llm_base_url = "http://127.0.0.1:9/v1"  # 연결 실패 유도
    gid = "20260810LlmFailGame0"
    _seed_finished_game(gid, home_score=9, away_score=1)
    venting_module.compute_regret_for_game(gid)
    cache = _cache_for(gid)
    assert cache is not None
    assert cache.source == "rule_fallback"  # LLM 실패 → 규칙 폴백
    _settings.venting_llm_enabled = False


def test_venting_event_and_team_ranking():
    _enable()
    payload = {"event_type": "room_enter", "team": "LG", "entry_source": "home_card", "platform": "ios"}
    resp = client.post("/venting/events", json=payload)
    assert resp.status_code == 200
    assert resp.json()["ok"] is True
    client.post("/venting/events", json={"event_type": "room_enter", "team": "LG"})
    client.post("/venting/events", json={"event_type": "room_enter", "team": "Doosan"})

    season = str(datetime.now(venting_module.KST).year)
    rank = client.get(f"/venting/team-ranking?season={season}").json()["ranking"]
    counts = {row["team"]: row["count"] for row in rank}
    assert counts.get("LG") == 2
    assert counts.get("DOOSAN") == 1  # "Doosan" 입력이 표준(대문자)으로 정규화


def test_venting_team_ranking_canonicalizes_cross_platform():
    """iOS(kboTeamId 코드 'HH')와 Android(enum명 'HANWHA')가 같은 한화 팬으로 집계돼야 한다."""
    _enable()
    client.post("/venting/events", json={"event_type": "room_enter", "team": "HH", "platform": "ios"})
    client.post("/venting/events", json={"event_type": "room_enter", "team": "HANWHA", "platform": "android"})
    season = str(datetime.now(venting_module.KST).year)
    rank = client.get(f"/venting/team-ranking?season={season}").json()["ranking"]
    counts = {row["team"]: row["count"] for row in rank}
    assert counts.get("HANWHA") == 2  # 두 표기가 하나로 합산
    assert "HH" not in counts


def test_venting_event_rejects_invalid_type():
    _enable()
    resp = client.post("/venting/events", json={"event_type": "bogus", "team": "LG"})
    assert resp.status_code == 400


def test_venting_event_accepts_watch_enter_and_client_entry_sources():
    """워치 진입 타입 + 클라이언트가 실제로 보내는 entry_source 가 유실 없이 저장돼야 한다."""
    _enable()
    for etype, source in [
        ("watch_room_enter", "live"),
        ("room_enter", "loss_push"),
        ("room_enter", "whats_new"),
    ]:
        resp = client.post(
            "/venting/events",
            json={"event_type": etype, "team": "LG", "entry_source": source},
        )
        assert resp.status_code == 200, (etype, source)
        event_id = resp.json()["id"]
        with SessionLocal() as db:
            row = db.get(VentingEvent, event_id)
            assert row is not None
            assert row.event_type == etype
            assert row.entry_source == source  # 허용 목록 밖이면 None 으로 유실됐을 값


def test_venting_event_extracts_user_id_from_bearer_token():
    """리포터가 토큰을 첨부하면 서버가 user_id(sub)를 저장 — 순 사용자 집계 기반."""
    _enable()
    token = _login_token("user-venting-1")
    resp = client.post(
        "/venting/events",
        json={"event_type": "room_enter", "team": "LG"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    with SessionLocal() as db:
        row = db.get(VentingEvent, resp.json()["id"])
        assert row is not None
        assert row.user_id == "user-venting-1"


def _seed_error_game(game_id: str) -> None:
    """away(LG)가 지는 FINISHED 경기 + away 수비 유격수 실책(실점) + 라인업/박스스코어."""
    with SessionLocal() as db:
        db.add(
            Game(
                id=game_id, home_team="Doosan", away_team="LG", status="FINISHED",
                inning="경기 종료", home_score=5, away_score=1,
            )
        )
        # 8회말 = home 공격 / away 수비. away 유격수 실책으로 실점(SCORE 로 분류됐어도 실책 우선).
        db.add(
            GameEvent(
                game_id=game_id, source_event_id="err1", event_type="SCORE",
                description="유격수 실책으로 주자 홈인, 실점", event_time=datetime.now(timezone.utc),
                pitcher="김투수", inning="8회말",
                payload_json={"wpaByPlate": -0.25, "isError": True, "errorPosition": "유격수", "errorPositionCode": "SS"},
            )
        )
        # 라인업: away 유격수 = 타순 6 (포지션→타순 해소 근거)
        db.add(
            GameLineupSlot(
                game_id=game_id, team_side="away", batting_order=6,
                player_name="문상철", position_name="유격수", position_code="SS", is_starter=True,
            )
        )
        # 박스스코어: away 타순 6 = 문상철 (클라 실명 조인 키)
        db.add(GameBatterStat(game_id=game_id, team_side="away", player_name="문상철", batting_order=6))
        db.commit()


def test_compute_regret_attributes_fielding_error_to_fielder():
    """수비 실책 metadata → fielder 후보(포지션 역할 레이블 + 타순 해소, 실명 미저장)."""
    _enable(llm=False)
    gid = "20260817ErrorGame0"
    _seed_error_game(gid)
    venting_module.compute_regret_for_game(gid)

    cache = _cache_for(gid)
    assert cache is not None
    assert cache.team_code == "LG"
    fielder = next((it for it in cache.items if it.get("kind") == "fielder"), None)
    assert fielder is not None
    assert fielder["role_label"] == "유격수"     # 포지션 = 역할 레이블(익명)
    assert fielder["event_type"] == "ERROR"
    assert fielder["batting_order"] == 6         # 라인업 포지션→타순(클라가 이 값으로 실명 조인)
    assert "실책" in (fielder["reason"] or "")
    # 실책 이벤트는 fielder 로만 귀속 — 같은 SCORE 이벤트가 투수 후보로 중복 생성되지 않는다
    assert not any(it.get("kind") == "pitcher" for it in cache.items)
    # 실명은 캐시에 절대 저장되지 않는다
    assert "문상철" not in json.dumps(cache.items, ensure_ascii=False)


def test_fielder_position_unknown_stays_anonymous():
    """포지션 미상 실책은 '수비수' 레이블 + 타순 없음(익명 유지)."""
    _enable(llm=False)
    gid = "20260817ErrorNoPos0"
    with SessionLocal() as db:
        db.add(
            Game(
                id=gid, home_team="Doosan", away_team="LG", status="FINISHED",
                inning="경기 종료", home_score=4, away_score=0,
            )
        )
        db.add(
            GameEvent(
                game_id=gid, source_event_id="err1", event_type="OTHER",
                description="실책으로 출루", event_time=datetime.now(timezone.utc),
                inning="7회말", payload_json={"isError": True, "wpaByPlate": -0.1},
            )
        )
        db.commit()
    venting_module.compute_regret_for_game(gid)
    cache = _cache_for(gid)
    assert cache is not None
    fielder = next((it for it in cache.items if it.get("kind") == "fielder"), None)
    assert fielder is not None
    assert fielder["role_label"] == "수비수"
    assert fielder["batting_order"] is None


def _delete_account(user_id: str, monkeypatch):
    """Supabase 계정 삭제만 흉내 내고 나머지는 실제 탈퇴 경로를 탄다."""
    from app import main as main_module

    class _FakeSupabase:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def delete(self, *_, **__):
            return type("Resp", (), {"status_code": 200, "text": ""})()

    monkeypatch.setattr(main_module.settings, "supabase_service_role_key", "service-key")
    monkeypatch.setattr(main_module.httpx, "AsyncClient", _FakeSupabase)
    token = _login_token(user_id)
    return client.delete("/account", headers={"Authorization": f"Bearer {token}"})


def _venting_rows(game_id: str) -> list[tuple[str | None, str]]:
    with SessionLocal() as db:
        rows = db.query(VentingEvent).filter(VentingEvent.game_id == game_id).order_by(VentingEvent.id).all()
        return [(row.user_id, row.event_type) for row in rows]


def _record(user_id: str | None, game_id: str, event_type: str = "room_enter") -> None:
    with SessionLocal() as db:
        venting_module.record_venting_event(
            db, event_type=event_type, team="KT", game_id=game_id, user_id=user_id, platform="ios"
        )
        db.commit()


def test_account_deletion_unlinks_venting_events_and_keeps_aggregates(monkeypatch):
    _enable()
    game_id = "unlink-1"
    _record("leaver-1", game_id)
    _record("leaver-1", game_id, "destroy_complete")
    _record("stayer-1", game_id)
    _record(None, game_id)
    season = str(datetime.now(venting_module.KST).year)
    before = client.get(f"/venting/team-ranking?season={season}").json()

    assert _delete_account("leaver-1", monkeypatch).status_code == 200

    # 행은 그대로, 탈퇴한 사람의 연결만 끊긴다.
    assert _venting_rows(game_id) == [
        (None, "room_enter"),
        (None, "destroy_complete"),
        ("stayer-1", "room_enter"),
        (None, "room_enter"),
    ]
    assert client.get(f"/venting/team-ranking?season={season}").json() == before
    # 다시 불러도 같은 결과
    assert _delete_account("leaver-1", monkeypatch).status_code == 200
    assert [u for u, _ in _venting_rows(game_id)] == [None, None, "stayer-1", None]


def test_account_purge_failure_is_reported_and_does_not_stop_other_items(monkeypatch, caplog):
    """한 항목이 실패해도 나머지는 지워지고, 실패는 응답과 오류 로그에 남는다. 다시 부르면 이어서 지운다."""
    from sqlalchemy import column, table

    from app import main as main_module
    from app.models import LiveViewSession, UserCheckinSeason

    _enable()
    game_id = "unlink-2"
    _record("leaver-2", game_id)
    with SessionLocal() as db:
        db.add(UserCheckinSeason(user_id="leaver-2", season="2027", count=1))
        db.add(LiveViewSession(game_id=game_id, user_key="leaver-2", surface="ios", active=True))
        db.commit()
    real_delete = main_module.delete

    def _broken_delete(model):
        return real_delete(table("no_such_table", column("user_id"))) if model is main_module.CheerEvent else real_delete(model)

    with monkeypatch.context() as patched:
        patched.setattr(main_module, "delete", _broken_delete)
        response = _delete_account("leaver-2", patched)
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "purgeFailed": ["cheer_events"]}
    assert _venting_rows(game_id) == [(None, "room_enter")]
    with SessionLocal() as db:
        assert db.get(UserCheckinSeason, {"user_id": "leaver-2", "season": "2027"}) is None
        assert db.query(LiveViewSession).filter(LiveViewSession.user_key == "leaver-2").count() == 0
    assert any(r.levelname == "ERROR" and "purge incomplete" in r.getMessage() and "cheer_events" in r.getMessage() for r in caplog.records)

    assert _delete_account("leaver-2", monkeypatch).json() == {"status": "ok"}
