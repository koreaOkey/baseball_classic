import logging
import threading
import time
from contextlib import contextmanager
from collections.abc import Generator
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from sqlalchemy import Table, create_engine, event, inspect, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import NullPool

from .config import get_settings


settings = get_settings()
logger = logging.getLogger(__name__)
DB_UNAVAILABLE_BACKOFF_SEC = float(max(1, settings.db_unavailable_backoff_sec))
DB_UNAVAILABLE_STATE_FILE = Path("/tmp/basehaptic_db_unavailable_until")
_db_unavailable_until = 0.0
_db_unavailable_lock = threading.Lock()

GAME_EVENT_TYPE_VALUES = (
    "BALL",
    "STRIKE",
    "WALK",
    "OUT",
    "DOUBLE_PLAY",
    "TRIPLE_PLAY",
    "HALF_INNING_CHANGE",
    "HIT",
    "HOMERUN",
    "SCORE",
    "SAC_FLY_SCORE",
    "TAG_UP_ADVANCE",
    "STEAL",
    "PITCHER_CHANGE",
    "OTHER",
)

is_sqlite = settings.database_url.startswith("sqlite")
# Supavisor Transaction 모드 풀러(6543)는 prepared statement 캐시와 충돌하므로
# psycopg prepared statement 를 비활성화한다. 서버 측이 트랜잭션 단위로 연결을
# 다중화하므로 클라이언트 커넥션 풀은 유지해도 안전하며, 매 요청 재접속 비용
# (원거리 DB 기준 TLS+인증 ~600ms)을 피하기 위해 기본 QueuePool 을 사용한다.
# 풀 유지가 문제를 일으키면 BASEHAPTIC_DB_FORCE_NULL_POOL=true 로 이전 동작
# (요청마다 새 연결)으로 되돌릴 수 있다.
is_transaction_pooler = (not is_sqlite) and (":6543" in settings.database_url)

if is_sqlite:
    connect_args: dict[str, Any] = {"check_same_thread": False}
else:
    connect_args = {"connect_timeout": max(1, settings.db_connect_timeout_sec)}
    if is_transaction_pooler:
        connect_args["prepare_threshold"] = None

engine_kwargs: dict[str, Any] = {
    "future": True,
    "echo": False,
    "connect_args": connect_args,
    "pool_pre_ping": True,
    "pool_recycle": max(60, settings.db_pool_recycle_sec),
}

if (not is_sqlite) and settings.db_force_null_pool:
    engine_kwargs["poolclass"] = NullPool
elif not is_sqlite:
    engine_kwargs.update(
        {
            "pool_size": max(1, settings.db_pool_size),
            "max_overflow": max(0, settings.db_max_overflow),
            "pool_timeout": max(1, settings.db_pool_timeout_sec),
            "pool_use_lifo": True,
        }
    )

engine = create_engine(settings.database_url, **engine_kwargs)
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def _enable_rls_on_created_table(target: Table, connection: Connection, **_: Any) -> None:
    """서버가 새로 만든 표에 행 단위 접근 제한을 켠다. 앱의 공개 키로 읽고 쓰지 못하게 하기 위해서다.

    표를 실제로 만든 때에만 돈다. 이미 있는 표는 마이그레이션으로 켠다.
    """
    if connection.dialect.name != "postgresql":
        return
    name = connection.dialect.identifier_preparer.format_table(target)
    connection.exec_driver_sql(f"ALTER TABLE {name} ENABLE ROW LEVEL SECURITY")


event.listen(Table, "after_create", _enable_rls_on_created_table)


def mark_db_unavailable(backoff_sec: float = DB_UNAVAILABLE_BACKOFF_SEC) -> None:
    if is_sqlite:
        return
    until = time.monotonic() + max(1.0, backoff_sec)
    with _db_unavailable_lock:
        global _db_unavailable_until
        _db_unavailable_until = max(_db_unavailable_until, until)
    try:
        DB_UNAVAILABLE_STATE_FILE.write_text(str(until), encoding="utf-8")
    except OSError:
        logger.exception("failed to persist db unavailable marker")


def clear_db_unavailable() -> None:
    with _db_unavailable_lock:
        global _db_unavailable_until
        _db_unavailable_until = 0.0
    try:
        DB_UNAVAILABLE_STATE_FILE.unlink(missing_ok=True)
    except OSError:
        logger.exception("failed to clear db unavailable marker")


def db_unavailable_remaining_sec() -> float:
    with _db_unavailable_lock:
        until = _db_unavailable_until
    try:
        raw_until = DB_UNAVAILABLE_STATE_FILE.read_text(encoding="utf-8").strip()
        until = max(until, float(raw_until))
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        logger.exception("failed to read db unavailable marker")
    return max(0.0, until - time.monotonic())


def db_unavailable_marker_exists() -> bool:
    return db_unavailable_remaining_sec() > 0


def assert_db_available() -> None:
    remaining = db_unavailable_remaining_sec()
    if remaining > 0:
        raise HTTPException(
            status_code=503,
            detail=f"database temporarily unavailable; retry in {int(remaining) + 1}s",
        )
    if db_unavailable_marker_exists():
        raise HTTPException(
            status_code=503,
            detail="database temporarily unavailable; retry in 1s",
        )


def init_db() -> None:
    from . import models  # noqa: F401

    # Reason: uvicorn --workers N 으로 다중 워커가 동시에 startup 하면 SQLAlchemy 의
    # create_all(checkfirst=True) 가 race 를 일으켜 일부 워커가 pg_type/pg_class
    # UniqueViolation 으로 실패한다. 첫 새 테이블 추가 시 startup 이 길어지거나
    # 영구 실패할 수 있으므로 PostgreSQL advisory lock 으로 init 을 직렬화한다.
    # The lock must be bounded: if another stale deployment holds or waits on it,
    # serving /health is safer than blocking Railway startup indefinitely.
    if engine.dialect.name == "postgresql":
        try:
            with engine.connect() as lock_conn:
                deadline = time.monotonic() + max(0.0, float(settings.db_init_lock_timeout_sec))
                while True:
                    lock_acquired = bool(
                        lock_conn.execute(text("SELECT pg_try_advisory_lock(hashtext('basehaptic_init_db'))")).scalar()
                    )
                    lock_conn.commit()
                    if lock_acquired:
                        break
                    if time.monotonic() >= deadline:
                        logger.warning(
                            "startup schema init skipped: advisory lock busy timeout_sec=%s",
                            settings.db_init_lock_timeout_sec,
                        )
                        return
                    time.sleep(0.2)

                try:
                    schema_conn = lock_conn.execution_options(isolation_level="AUTOCOMMIT")
                    _run_schema_init(schema_conn)
                finally:
                    lock_conn.execute(text("SELECT pg_advisory_unlock(hashtext('basehaptic_init_db'))"))
                    lock_conn.commit()
        except SQLAlchemyError as exc:
            logger.warning("startup schema init skipped: database unavailable err=%s", exc)
            return
    else:
        _run_schema_init(engine)


SchemaBind = Engine | Connection


def _run_schema_init(bind: SchemaBind = engine) -> None:
    Base.metadata.create_all(bind=bind)
    _ensure_game_columns(bind)
    _ensure_game_event_columns(bind)
    _ensure_boxscore_context_columns(bind)
    _ensure_game_event_type_check_constraint(bind)
    _ensure_device_token_columns(bind)
    _ensure_cheer_events_user_id_index(bind)
    _ensure_user_checkin_backfill(bind)
    _warn_tables_without_rls(bind)


def _warn_tables_without_rls(bind: SchemaBind = engine) -> None:
    """RLS 가 꺼진 표를 로그로 알리기만 한다. 켜는 것은 사람이 마이그레이션으로 한다."""
    if engine.dialect.name != "postgresql":
        return
    try:
        with _with_connection(bind) as conn:
            names = conn.execute(
                text(
                    "select relname from pg_class where relnamespace = 'public'::regnamespace "
                    "and relkind in ('r', 'p') and not relrowsecurity order by relname"
                )
            ).scalars().all()
    except SQLAlchemyError as exc:
        logger.warning("row level security check failed err=%s", exc)
        return
    if names:
        logger.warning("tables without row level security: %s", ", ".join(names))


@contextmanager
def _with_connection(bind: SchemaBind) -> Generator[Connection, None, None]:
    if isinstance(bind, Connection):
        yield bind
        return

    with bind.connect() as conn:
        yield conn


def _execute_ddl_statements(bind: SchemaBind, ddl_statements: list[str]) -> None:
    if not ddl_statements:
        return

    if isinstance(bind, Connection):
        for ddl in ddl_statements:
            _execute_ddl_best_effort(bind, ddl)
        return

    with bind.begin() as conn:
        for ddl in ddl_statements:
            _execute_ddl_best_effort(conn, ddl)


def _ensure_game_columns(bind: SchemaBind = engine) -> None:
    inspector = inspect(bind)
    table_names = set(inspector.get_table_names())
    if "games" not in table_names:
        return

    columns = {column["name"] for column in inspector.get_columns("games")}
    ddl_statements: list[str] = []
    nullable_columns = {
        "start_time": "VARCHAR(5)",
        "game_date": "VARCHAR(10)",
        "live_started_at": "TIMESTAMPTZ",
        "base_first_runner": "VARCHAR(128)",
        "base_second_runner": "VARCHAR(128)",
        "base_third_runner": "VARCHAR(128)",
        "last_event_type": "VARCHAR(32)",
        "last_event_desc": "TEXT",
        "last_event_at": "TIMESTAMPTZ",
        # 이닝별 라인스코어/실책 (배포된 prod Postgres 에 startup 시 자동 추가)
        "line_score_json": "JSON",
        "home_errors": "INTEGER",
        "away_errors": "INTEGER",
    }
    for column_name, column_type in nullable_columns.items():
        if column_name not in columns:
            ddl_statements.append(f"ALTER TABLE games ADD COLUMN {column_name} {column_type}")

    summary_columns = {
        "home_hits": "INTEGER NOT NULL DEFAULT 0",
        "away_hits": "INTEGER NOT NULL DEFAULT 0",
        "home_home_runs": "INTEGER NOT NULL DEFAULT 0",
        "away_home_runs": "INTEGER NOT NULL DEFAULT 0",
        "home_outs_total": "INTEGER NOT NULL DEFAULT 0",
        "away_outs_total": "INTEGER NOT NULL DEFAULT 0",
    }
    for column_name, column_type in summary_columns.items():
        if column_name not in columns:
            ddl_statements.append(f"ALTER TABLE games ADD COLUMN {column_name} {column_type}")

    _execute_ddl_statements(bind, ddl_statements)


def _ensure_game_event_columns(bind: SchemaBind = engine) -> None:
    inspector = inspect(bind)
    table_names = set(inspector.get_table_names())
    if "game_events" not in table_names:
        return

    columns = {column["name"] for column in inspector.get_columns("game_events")}
    ddl_statements: list[str] = []
    if "pitcher" not in columns:
        ddl_statements.append("ALTER TABLE game_events ADD COLUMN pitcher VARCHAR(128)")
    if "batter" not in columns:
        ddl_statements.append("ALTER TABLE game_events ADD COLUMN batter VARCHAR(128)")
    if "inning" not in columns:
        ddl_statements.append("ALTER TABLE game_events ADD COLUMN inning VARCHAR(32)")

    _execute_ddl_statements(bind, ddl_statements)


def _ensure_boxscore_context_columns(bind: SchemaBind = engine) -> None:
    inspector = inspect(bind)
    table_names = set(inspector.get_table_names())
    target_tables = ("game_lineup_slots", "game_batter_stats", "game_pitcher_stats")
    for table_name in target_tables:
        if table_name not in table_names:
            continue

        columns = {column["name"] for column in inspector.get_columns(table_name)}
        ddl_statements: list[str] = []
        if "player_team" not in columns:
            ddl_statements.append(f"ALTER TABLE {table_name} ADD COLUMN player_team VARCHAR(64)")
        if "game_date" not in columns:
            ddl_statements.append(f"ALTER TABLE {table_name} ADD COLUMN game_date VARCHAR(10)")
        if "home_team" not in columns:
            ddl_statements.append(f"ALTER TABLE {table_name} ADD COLUMN home_team VARCHAR(64)")
        if "away_team" not in columns:
            ddl_statements.append(f"ALTER TABLE {table_name} ADD COLUMN away_team VARCHAR(64)")

        _execute_ddl_statements(bind, ddl_statements)


def _ensure_game_event_type_check_constraint(bind: SchemaBind = engine) -> None:
    if engine.dialect.name != "postgresql":
        return

    inspector = inspect(bind)
    table_names = set(inspector.get_table_names())
    if "game_events" not in table_names:
        return

    with _with_connection(bind) as conn:
        row = conn.execute(
            text(
                """
                select pg_get_constraintdef(c.oid) as condef
                from pg_constraint c
                join pg_class t on t.oid = c.conrelid
                join pg_namespace n on n.oid = t.relnamespace
                where n.nspname = 'public'
                  and t.relname = 'game_events'
                  and c.conname = 'game_events_event_type_check'
                """
            )
        ).mappings().first()

    condef = str((row or {}).get("condef") or "")
    expected_tokens = [f"'{event_type}'::text" for event_type in GAME_EVENT_TYPE_VALUES]
    if condef and all(token in condef for token in expected_tokens):
        return

    values = ", ".join(f"'{event_type}'" for event_type in GAME_EVENT_TYPE_VALUES)
    _execute_ddl_statements(
        bind,
        [
            "alter table public.game_events drop constraint if exists game_events_event_type_check",
            f"""
            alter table public.game_events
            add constraint game_events_event_type_check
            check (event_type in ({values}))
            """,
        ],
    )


def _ensure_device_token_columns(bind: SchemaBind = engine) -> None:
    inspector = inspect(bind)
    table_names = set(inspector.get_table_names())
    statements: list[str] = []
    if "device_tokens" in table_names:
        columns = {column["name"] for column in inspector.get_columns("device_tokens")}
        if "is_sandbox" not in columns:
            statements.append("ALTER TABLE device_tokens ADD COLUMN is_sandbox BOOLEAN NOT NULL DEFAULT FALSE")
        if "display_name_style" not in columns:
            statements.append("ALTER TABLE device_tokens ADD COLUMN display_name_style VARCHAR(16) NOT NULL DEFAULT 'TEAM'")

    if "team_subscription_tokens" in table_names:
        columns = {column["name"] for column in inspector.get_columns("team_subscription_tokens")}
        if "display_name_style" not in columns:
            statements.append(
                "ALTER TABLE team_subscription_tokens ADD COLUMN display_name_style VARCHAR(16) NOT NULL DEFAULT 'TEAM'"
            )

    if statements:
        _execute_ddl_statements(bind, statements)


def _ensure_cheer_events_user_id_index(bind: SchemaBind = engine) -> None:
    # 기존 cheer_events 테이블에 user_id 인덱스가 없을 수 있다(모델에 추가되기 전 배포된 인스턴스).
    # CREATE INDEX IF NOT EXISTS 로 멱등 보강.
    inspector = inspect(bind)
    if "cheer_events" not in set(inspector.get_table_names()):
        return
    _execute_ddl_statements(
        bind,
        ["CREATE INDEX IF NOT EXISTS idx_cheer_events_user_id ON cheer_events (user_id)"],
    )


def _ensure_user_checkin_backfill(bind: SchemaBind = engine) -> None:
    # user_checkin_season 행이 0건일 때만 기존 valid cheer_events 를 user 단위 집계 테이블에 채운다.
    # 한 번 채워지면 이후 startup 에서는 스킵. 검증 워커가 신규 valid 이벤트로 이후를 증가시킨다.
    inspector = inspect(bind)
    tables = set(inspector.get_table_names())
    if not {"cheer_events", "user_checkin_daily", "user_checkin_season"}.issubset(tables):
        return

    try:
        with _with_connection(bind) as conn:
            existing = conn.execute(text("SELECT 1 FROM user_checkin_season LIMIT 1")).first()
            if existing is not None:
                return
            has_valid = conn.execute(
                text("SELECT 1 FROM cheer_events WHERE validity_status = 'valid' LIMIT 1")
            ).first()
            if has_valid is None:
                return
    except SQLAlchemyError as exc:
        logger.warning("user_checkin backfill probe failed err=%s", exc)
        return

    if engine.dialect.name == "postgresql":
        daily_sql = """
            INSERT INTO user_checkin_daily (user_id, date, count, updated_at)
            SELECT
                user_id,
                to_char(client_ts AT TIME ZONE 'Asia/Seoul', 'YYYY-MM-DD'),
                COUNT(*),
                now()
            FROM cheer_events
            WHERE validity_status = 'valid'
            GROUP BY 1, 2
            ON CONFLICT (user_id, date) DO NOTHING
        """
        season_sql = """
            INSERT INTO user_checkin_season (user_id, season, count, updated_at)
            SELECT
                user_id,
                to_char(client_ts AT TIME ZONE 'Asia/Seoul', 'YYYY'),
                COUNT(*),
                now()
            FROM cheer_events
            WHERE validity_status = 'valid'
            GROUP BY 1, 2
            ON CONFLICT (user_id, season) DO NOTHING
        """
    else:
        # SQLite: client_ts 는 UTC 저장이므로 +9h 시프트 후 strftime.
        daily_sql = """
            INSERT OR IGNORE INTO user_checkin_daily (user_id, date, count, updated_at)
            SELECT
                user_id,
                strftime('%Y-%m-%d', client_ts, '+9 hours'),
                COUNT(*),
                CURRENT_TIMESTAMP
            FROM cheer_events
            WHERE validity_status = 'valid'
            GROUP BY 1, 2
        """
        season_sql = """
            INSERT OR IGNORE INTO user_checkin_season (user_id, season, count, updated_at)
            SELECT
                user_id,
                strftime('%Y', client_ts, '+9 hours'),
                COUNT(*),
                CURRENT_TIMESTAMP
            FROM cheer_events
            WHERE validity_status = 'valid'
            GROUP BY 1, 2
        """

    try:
        if isinstance(bind, Connection):
            conn = bind
            conn.execute(text(daily_sql))
            conn.execute(text(season_sql))
        else:
            with bind.begin() as conn:
                conn.execute(text(daily_sql))
                conn.execute(text(season_sql))
    except SQLAlchemyError as exc:
        # 백필 실패해도 startup 은 계속 — 검증 워커가 신규 이벤트로 자기 치유한다.
        logger.warning("user_checkin backfill failed err=%s", exc)


def _execute_ddl_best_effort(conn: Connection, ddl: str) -> None:
    try:
        conn.execute(text(ddl))
    except SQLAlchemyError as exc:
        logger.warning("ddl skipped during startup sql=%s error=%s", ddl, exc)


def get_db() -> Generator[Session, None, None]:
    assert_db_available()
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
