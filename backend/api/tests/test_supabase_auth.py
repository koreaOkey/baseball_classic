"""로그인 토큰 검증: ES256(공개키 목록) + HS256, 알고리즘 혼동 방지, 키 교체, 조회 실패."""

import base64
import hashlib
import hmac
import json
import os
import sys
import threading
import time
from pathlib import Path

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa

API_ROOT = Path(__file__).resolve().parents[1]
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

os.environ.setdefault("BASEHAPTIC_DATABASE_URL", f"sqlite+pysqlite:///{(Path(__file__).parent / 'test_supabase_auth.db').as_posix()}")
os.environ.setdefault("BASEHAPTIC_CRAWLER_API_KEY", "test-key")
os.environ.setdefault("BASEHAPTIC_SUPABASE_URL", "https://test-project.invalid")
os.environ.setdefault("BASEHAPTIC_SUPABASE_JWT_SECRET", "test-jwt-secret-0123456789abcdef0123456789abcdef")

from app import supabase_auth as auth  # noqa: E402

URL = "https://test-project.invalid"
ISS = f"{URL}/auth/v1"
SECRET = "test-jwt-secret-0123456789abcdef0123456789abcdef"
KEY_A, KEY_B = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def jwk(key, kid, **extra):
    n = key.public_key().public_numbers()
    return {"kty": "EC", "crv": "P-256", "alg": "ES256", "use": "sig", "kid": kid,
            "x": b64(n.x.to_bytes(32, "big")), "y": b64(n.y.to_bytes(32, "big")), **extra}


def claims(**changes):
    now = int(time.time())
    body = {"sub": "u-1", "aud": "authenticated", "iss": ISS, "iat": now, "exp": now + 3600, **changes}
    return {k: v for k, v in body.items() if v is not None}


def es(key=KEY_A, kid="a", headers=None, **changes):
    return jwt.encode(claims(**changes), key, algorithm="ES256", headers={**({"kid": kid} if kid else {}), **(headers or {})})


def hs(secret=SECRET, headers=None, **changes):
    return jwt.encode(claims(**changes), secret, algorithm="HS256", headers=headers)


def raw_token(header, body, sign):
    head = f"{b64(json.dumps(header).encode())}.{b64(json.dumps(body).encode())}"
    return f"{head}.{b64(sign(head.encode()))}"


class Source:
    """가짜 공개키 주소"""

    def __init__(self, *keys):
        self.document, self.urls, self.error = {"keys": list(keys)}, [], None

    def __call__(self, url):
        self.urls.append(url)
        if self.error:
            raise self.error
        return self.document


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


def loaded(*keys):
    source, clock = Source(*(keys or (jwk(KEY_A, "a"),))), Clock()
    store = auth.SigningKeys(lambda: auth.issuer_for(URL), fetch=source, clock=clock)
    store.refresh_soon().join()
    return store, source, clock


def verify(token, store=None, *, url=URL, secret=SECRET):
    return auth.verify_user_id(token, supabase_url=url, hs256_secret=secret, signing_keys=store or loaded()[0])


def wait_idle(store):
    for t in threading.enumerate():
        if t.name == "supabase-jwks":
            t.join()


def test_both_algorithms_are_accepted():
    store, source, _ = loaded()
    assert verify(es(), store) == "u-1"
    assert verify(hs(), store) == "u-1"
    assert source.urls == [f"{ISS}/.well-known/jwks.json"]
    # 옛 시크릿이 없어도 ES256 은 된다. 그때 HS256 은 거절한다.
    assert verify(es(), store, secret="") == "u-1"
    with pytest.raises(auth.InvalidToken):
        verify(hs(), store, secret="")


@pytest.mark.parametrize("change", [
    {"aud": "anon"}, {"aud": None}, {"iss": "https://other.supabase.co/auth/v1"}, {"iss": "supabase"}, {"iss": None},
    {"exp": int(time.time()) - 60}, {"exp": None}, {"sub": None}, {"sub": ""}, {"iat": None}, {"iat": int(time.time()) + 600},
])
@pytest.mark.parametrize("make", [es, hs])
def test_bad_claims_are_rejected(make, change):
    with pytest.raises(auth.InvalidToken):
        verify(make(**change))


def test_public_key_cannot_be_used_as_shared_secret():
    """알고리즘 혼동: 누구나 아는 공개키로 HS256 서명을 만들어도 통하지 않는다."""
    store, _, _ = loaded()
    public = KEY_A.public_key()
    forms = [
        public.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo),
        public.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo),
        json.dumps(jwk(KEY_A, "a")).encode(), b"",
    ]
    for secret in forms:
        for header in ({"alg": "HS256", "typ": "JWT"}, {"alg": "HS256", "typ": "JWT", "kid": "a"}):
            token = raw_token(header, claims(), lambda m: hmac.new(secret, m, hashlib.sha256).digest())
            for shared in (SECRET, ""):
                with pytest.raises(auth.InvalidToken):
                    verify(token, store, secret=shared)


def test_other_algorithms_and_header_keys_are_rejected():
    store, source, _ = loaded()
    rsa_key, p384 = rsa.generate_private_key(65537, 2048), ec.generate_private_key(ec.SECP384R1())
    tokens = [
        raw_token({"alg": "none", "typ": "JWT"}, claims(), lambda m: b""),
        raw_token({"alg": "es256", "kid": "a"}, claims(), lambda m: b"x" * 64),
        raw_token({"alg": ["ES256"], "kid": "a"}, claims(), lambda m: b"x" * 64),
        raw_token({"kid": "a"}, claims(), lambda m: b"x" * 64),
        jwt.encode(claims(), rsa_key, algorithm="RS256", headers={"kid": "a"}),
        jwt.encode(claims(), p384, algorithm="ES384", headers={"kid": "a"}),
        jwt.encode(claims(), SECRET * 2, algorithm="HS512"),
        es(KEY_B, "a"),  # 다른 키로 서명
        es(kid=None),
        es(KEY_B, "evil", headers={"jku": "https://evil.example/jwks.json", "jwk": jwk(KEY_B, "evil")}),
        "", "a.b", "a.b.c", es()[:-4] + "AAAA",
    ]
    for token in tokens:
        with pytest.raises(auth.InvalidToken):
            verify(token, store)
    wait_idle(store)
    assert set(source.urls) == {f"{ISS}/.well-known/jwks.json"}  # 토큰이 시키는 주소로 가지 않는다


def test_only_es256_public_keys_are_taken_from_the_list():
    shared = {"kty": "oct", "kid": "oct", "alg": "HS256", "k": b64(SECRET.encode())}
    store, _, _ = loaded(jwk(KEY_A, "a"), shared, jwk(KEY_B, "enc", use="enc"), jwk(KEY_B, "alg", alg="ES384"),
                         {**jwk(KEY_B, "broken"), "x": "AAAA"}, {"kty": "RSA", "kid": "rsa"}, "junk")
    assert set(store._keys) == {"a"}


def test_key_rotation_and_revocation():
    store, source, clock = loaded()
    source.document = {"keys": [jwk(KEY_A, "a"), jwk(KEY_B, "b")]}
    clock.now += auth.JWKS_RETRY_SEC + 1
    with pytest.raises(auth.InvalidToken):  # 처음 보는 키: 기다리지 않고 거절하면서 새로 받아 온다
        verify(es(KEY_B, "b"), store)
    wait_idle(store)
    assert verify(es(KEY_B, "b"), store) == verify(es(), store) == "u-1"
    source.document = {"keys": [jwk(KEY_B, "b")]}  # 옛 키 폐기
    store.refresh_soon(force=True).join()
    with pytest.raises(auth.InvalidToken):
        verify(es(), store)


def test_unknown_key_flood_does_not_flood_supabase():
    store, source, clock = loaded()
    clock.now += auth.JWKS_RETRY_SEC + 1
    for i in range(200):
        with pytest.raises(auth.InvalidToken):
            verify(es(KEY_B, f"x{i}"), store)
    wait_idle(store)
    assert len(source.urls) == 2


def test_fetch_failure_keeps_old_keys_for_a_limited_time():
    store, source, clock = loaded()
    for bad in (OSError("down"), None):
        source.error, source.document = bad, {"nope": 1}
        clock.now += auth.JWKS_REFRESH_SEC + 1
        assert verify(es(), store) == "u-1"
        wait_idle(store)
    clock.now += auth.JWKS_MAX_STALE_SEC
    with pytest.raises(auth.KeysUnavailable):
        verify(es(), store)
    assert verify(hs(), store) == "u-1"  # 공개키 조회와 무관
    wait_idle(store)
    source.error, source.document = None, {"keys": [jwk(KEY_A, "a")]}
    clock.now += auth.JWKS_RETRY_SEC + 1
    with pytest.raises(auth.KeysUnavailable):
        verify(es(), store)
    wait_idle(store)
    assert verify(es(), store) == "u-1"


def test_slow_fetch_does_not_block_requests():
    gate = threading.Event()
    store = auth.SigningKeys(lambda: ISS, fetch=lambda url: gate.wait(5) and {"keys": [jwk(KEY_A, "a")]})
    thread = store.refresh_soon()
    started = time.perf_counter()
    for _ in range(20):
        with pytest.raises(auth.KeysUnavailable):
            verify(es(), store)
        assert verify(hs(), store) == "u-1"
    assert time.perf_counter() - started < 1
    gate.set()
    thread.join()
    assert verify(es(), store) == "u-1"


@pytest.mark.parametrize("url", ["", "http://project.supabase.co", "ftp://x", "project.supabase.co"])
def test_unusable_supabase_url_rejects_everything(url):
    for token in (es(), hs()):
        with pytest.raises(auth.InvalidToken):
            verify(token, url=url)


def test_fetch_refuses_redirects_errors_and_large_bodies():
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = b'{"keys": []}' if self.path == "/ok" else b" " * (auth.JWKS_MAX_BYTES + 1)
            self.send_response({"/redirect": 302, "/error": 500}.get(self.path, 200))
            self.send_header("Location", "/ok")
            self.end_headers()
            try:
                self.wfile.write(body)
            except OSError:
                pass

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        assert auth._fetch_jwks(f"{base}/ok") == {"keys": []}
        for path in ("/redirect", "/error", "/large"):
            with pytest.raises(ValueError):
                auth._fetch_jwks(base + path)
    finally:
        server.shutdown()


def test_every_endpoint_that_reads_the_login_token(monkeypatch):
    """토큰을 읽는 경로 전부: ES256·HS256 은 받고 위조는 거절한다."""
    from fastapi.testclient import TestClient

    from app import main as main_module
    from app.db import SessionLocal, init_db
    from app.models import VentingEvent

    init_db()
    store, source, _ = loaded()
    monkeypatch.setattr(main_module, "supabase_signing_keys", store)
    monkeypatch.setattr(main_module.settings, "supabase_url", URL)
    monkeypatch.setattr(main_module.settings, "supabase_jwt_secret", SECRET)
    monkeypatch.setattr(main_module.settings, "supabase_service_role_key", "")
    monkeypatch.setattr(main_module.settings, "venting_backend_enabled", True)
    client = TestClient(main_module.app)
    cheer = {"team_code": "LG", "stadium_code": "JAMSIL"}

    def call(token):
        head = {"Authorization": f"Bearer {token}"}
        event = client.post("/venting/events", json={"event_type": "retry_prompt_shown", "team": "LG"}, headers=head)
        with SessionLocal() as db:
            linked = db.get(VentingEvent, event.json()["id"]).user_id
        return [
            client.get("/cheer-events/me", headers=head).status_code,
            client.post("/cheer-events", json=cheer, headers=head).status_code,
            client.post("/cheer-events/validate-pending", headers=head).status_code,
            client.delete("/account", headers=head).status_code,  # 관리자 키가 없어 토큰 확인 뒤 500 에서 멈춘다
            linked,
        ]

    assert call(es()) == call(hs()) == [200, 200, 200, 500, "u-1"]
    assert call(es(KEY_B, "a")) == [401, 401, 401, 401, None]
    store._loaded_at = None
    assert call(es()) == [503, 503, 503, 503, None]


def test_uuid_and_date_values_are_sent_to_postgres_without_a_type_cast():
    """uuid·date 칸에 ::VARCHAR 를 붙이면 Postgres 가 거절한다."""
    from sqlalchemy import delete, insert, update
    from sqlalchemy.dialects.postgresql import psycopg

    from app.models import CheerEvent, TeamCheckinDaily, VentingEvent

    for statement in (
        delete(CheerEvent).where(CheerEvent.user_id == "u"),
        insert(CheerEvent).values(user_id="u"),
        insert(TeamCheckinDaily).values(team_code="LG", date="2027-01-01"),
        update(VentingEvent).where(VentingEvent.user_id == "u").values(user_id=None),
    ):
        sql = str(statement.compile(dialect=psycopg.dialect()))
        assert "user_id_1)s::" not in sql and "user_id)s::" not in sql and "(date)s::" not in sql, sql
