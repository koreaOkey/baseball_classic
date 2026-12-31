"""Supabase 로그인 토큰 검증.

- 받는 알고리즘은 HS256(옛 공유 시크릿)과 ES256(공개키 목록) 둘뿐이다.
- 알고리즘마다 쓰는 키의 종류를 고정한다. 공개키는 HS256 비밀값으로, 공유 시크릿은 ES256 키로 쓰이지 않는다.
- 공개키 주소는 서버 설정의 Supabase 주소로만 만든다. 토큰 머리말의 jku·jwk·x5u 는 보지 않는다.
- 검증은 메모리에 있는 키로만 한다. 공개키 조회는 뒤쪽 스레드가 하므로 요청을 막지 않는다.
"""

import logging
import threading
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

import httpx
import jwt
from jwt.algorithms import ECAlgorithm

logger = logging.getLogger(__name__)

AUDIENCE = "authenticated"
CLOCK_SKEW_SEC = 10
REQUIRED_CLAIMS = ["exp", "iat", "sub", "aud", "iss"]

JWKS_REFRESH_SEC = 9 * 60  # Supabase 는 10분보다 오래 들고 있지 말라고 안내한다
JWKS_RETRY_SEC = 15  # 조회 실패 뒤, 또는 모르는 키가 왔을 때 다시 조회하기까지의 최소 간격
JWKS_MAX_STALE_SEC = 60 * 60  # 조회가 계속 실패해도 옛 키는 이 시간까지만 믿는다
JWKS_TIMEOUT_SEC = 5.0
JWKS_MAX_BYTES = 64 * 1024


class InvalidToken(Exception):
    """토큰을 받아들일 수 없다."""


class KeysUnavailable(Exception):
    """공개키를 아직 받지 못했다. 토큰이 틀렸는지 알 수 없으므로 거절하되 구분해서 알린다."""


def issuer_for(supabase_url: str) -> str:
    """설정된 Supabase 주소의 iss 값. https 가 아니면(로컬 제외) 쓰지 않는다."""
    base = supabase_url.strip().rstrip("/")
    parts = urlsplit(base)
    if not parts.hostname or not (parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost"))):
        return ""
    return f"{base}/auth/v1"


def _fetch_jwks(url: str) -> Any:
    with httpx.Client(timeout=JWKS_TIMEOUT_SEC, follow_redirects=False) as client:
        with client.stream("GET", url, headers={"Accept": "application/json"}) as response:
            if response.status_code != 200:
                raise ValueError(f"unexpected status {response.status_code}")
            body = bytearray()
            for chunk in response.iter_bytes():
                body += chunk
                if len(body) > JWKS_MAX_BYTES:
                    raise ValueError("response too large")
    return httpx.Response(200, content=bytes(body)).json()


def _es256_keys(document: Any) -> dict[str, Any]:
    """목록에서 ES256 서명 확인에 쓸 수 있는 공개키만 고른다."""
    if not isinstance(document, dict) or not isinstance(document.get("keys"), list):
        raise ValueError("malformed key set")
    keys: dict[str, Any] = {}
    for item in document["keys"]:
        if not isinstance(item, dict):
            continue
        kid = item.get("kid")
        if (
            not isinstance(kid, str)
            or not kid
            or item.get("kty") != "EC"
            or item.get("crv") != "P-256"
            or item.get("alg", "ES256") != "ES256"
            or item.get("use", "sig") != "sig"
        ):
            continue
        try:
            keys[kid] = ECAlgorithm.from_jwk({k: item[k] for k in ("kty", "crv", "x", "y")})
        except Exception:
            logger.warning("supabase signing key ignored: kid=%s", kid)
    return keys


class SigningKeys:
    """공개키 목록 캐시. 읽기는 기다리지 않고, 조회는 한 번에 하나만 뒤에서 돈다."""

    def __init__(self, issuer: Callable[[], str], fetch: Callable[[str], Any] = _fetch_jwks, clock: Callable[[], float] = time.monotonic) -> None:
        self._issuer = issuer
        self._fetch = fetch
        self._clock = clock
        self._lock = threading.Lock()
        self._keys: dict[str, Any] = {}
        self._loaded_issuer = ""
        self._loaded_at: float | None = None
        self._tried_at: float | None = None
        self._running = False

    def get(self, kid: str) -> Any:
        issuer = self._issuer()
        with self._lock:
            age = None if self._loaded_at is None or self._loaded_issuer != issuer else self._clock() - self._loaded_at
            key = self._keys.get(kid)
        if age is None or age > JWKS_MAX_STALE_SEC:
            self.refresh_soon()
            raise KeysUnavailable("signing keys not loaded")
        if key is None or age > JWKS_REFRESH_SEC:
            self.refresh_soon()  # 새 키로 바뀌었을 수 있다. 이번 요청은 기다리지 않는다
        if key is None:
            raise InvalidToken("unknown signing key")
        return key

    def is_fresh(self) -> bool:
        with self._lock:
            return self._loaded_at is not None and self._clock() - self._loaded_at < JWKS_REFRESH_SEC

    def refresh_soon(self, *, force: bool = False) -> threading.Thread | None:
        """뒤에서 한 번 조회한다. 이미 조회 중이거나 방금 조회했으면 아무것도 하지 않는다."""
        if not self._issuer():
            return None
        with self._lock:
            now = self._clock()
            if self._running or (not force and self._tried_at is not None and now - self._tried_at < JWKS_RETRY_SEC):
                return None
            self._running = True
            self._tried_at = now
        thread = threading.Thread(target=self._refresh, name="supabase-jwks", daemon=True)
        try:
            thread.start()
        except RuntimeError:
            with self._lock:
                self._running = False
            logger.exception("supabase signing key refresh could not start")
            return None
        return thread

    def _refresh(self) -> None:
        issuer = self._issuer()
        try:
            keys = _es256_keys(self._fetch(f"{issuer}/.well-known/jwks.json"))
            with self._lock:
                changed = set(keys) != set(self._keys)
                # 목록을 통째로 바꾼다. 목록에서 빠진 키는 더 받지 않는다.
                self._keys, self._loaded_issuer, self._loaded_at = keys, issuer, self._clock()
            if changed:
                logger.info("supabase signing keys loaded: count=%d", len(keys))
        except Exception as exc:
            logger.warning("supabase signing key fetch failed; keeping previous keys: %s: %s", exc.__class__.__name__, exc)
        finally:
            with self._lock:
                self._running = False


def verify_user_id(token: str, *, supabase_url: str, hs256_secret: str, signing_keys: SigningKeys) -> str:
    """서명, aud, iss, 만료를 확인하고 계정 번호(sub)를 돌려준다."""
    issuer = issuer_for(supabase_url)
    if not issuer:
        raise InvalidToken("issuer not configured")
    try:
        header = jwt.get_unverified_header(token)
        algorithm = header.get("alg")
        if algorithm == "HS256":
            if not hs256_secret:
                raise InvalidToken("shared secret not configured")
            key: Any = hs256_secret
        elif algorithm == "ES256":
            kid = header.get("kid")
            if not isinstance(kid, str) or not kid:
                raise InvalidToken("missing key id")
            key = signing_keys.get(kid)
        else:
            raise InvalidToken("algorithm not allowed")
        payload = jwt.decode(
            token,
            key=key,
            algorithms=[algorithm],
            audience=AUDIENCE,
            issuer=issuer,
            leeway=CLOCK_SKEW_SEC,
            options={"require": REQUIRED_CLAIMS},
        )
    except (jwt.InvalidTokenError, jwt.InvalidKeyError) as exc:
        raise InvalidToken(exc.__class__.__name__) from exc
    user_id = payload.get("sub")
    if not isinstance(user_id, str) or not user_id:
        raise InvalidToken("missing sub")
    return user_id
