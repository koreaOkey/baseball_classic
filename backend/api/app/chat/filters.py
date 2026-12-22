"""보내기 전 검사. 전부 메모리 안에서 끝나고 외부 호출이 없다.

순서: 길이 → 링크·전화번호·다른 채팅방 유도 → 차단 패턴 → 자해 표현.
거친 말은 막지 않고 표시만 붙인다(보는 쪽 '욕 가리기' 용).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

MAX_LENGTH = 40

REJECT_EMPTY = "empty"
REJECT_TOO_LONG = "too_long"
REJECT_LINK = "link"
REJECT_PHONE = "phone"
REJECT_INVITE = "invite"
REJECT_BLOCKED = "blocked"
REJECT_SELFHARM = "selfharm"

REJECT_MESSAGES = {
    REJECT_EMPTY: "내용을 입력해 주세요",
    REJECT_TOO_LONG: "40자까지 보낼 수 있어요",
    REJECT_LINK: "링크는 보낼 수 없어요",
    REJECT_PHONE: "전화번호는 보낼 수 없어요",
    REJECT_INVITE: "다른 채팅방으로 부르는 말은 보낼 수 없어요",
    REJECT_BLOCKED: "보낼 수 없는 표현이 들어 있어요",
    REJECT_SELFHARM: "많이 힘드시다면 자살예방 상담전화 109(24시간)에 이야기해 보세요",
}

_CONTROL_RE = re.compile(r"[\u0000-\u001f\u007f\u200b-\u200f\u2028-\u202f\u2060\ufeff]")
_SPACE_RE = re.compile(r"\s+")
_LINK_RE = re.compile(
    r"(https?://|www\.|[a-z0-9-]{2,}\.(com|net|org|kr|io|me|gg|co|ly|to|xyz|app|site|link|shop|info|biz|tv|cc)(?![a-z]))",
    re.IGNORECASE,
)
# 공백을 지운 소문자 글에 대해 검사한다. "단톡방"은 탭 이름이라 막지 않는다.
_INVITE_RE = re.compile(
    r"(오픈채팅|오픈톡|오픈카톡|옾챗|옾톡|오카방|open\.?kakao|kakao\.com|카톡(아이디|id|방(들어|으로|링크|주소|와))"
    r"|텔레(그램)?(방|아이디|id|주소|@)|telegram|t\.me/|디스코드|discord|디코(방|서버|링크|주소)"
    r"|라인(아이디|id)|인스타(아이디|id|디엠)|dm주세요|디엠주세요)"
)
_HANGUL_DIGITS = str.maketrans(
    {"공": "0", "영": "0", "일": "1", "이": "2", "삼": "3", "사": "4", "오": "5",
     "육": "6", "륙": "6", "칠": "7", "팔": "8", "구": "9",
     "o": "0", "O": "0", "ㅇ": "0", "l": "1", "I": "1"}
)
_PHONE_SEPARATORS_RE = re.compile(r"[\s\-_.·,/()\[\]~*]+")
_MOBILE_RE = re.compile(r"01[016789]\d{7,8}")
_LANDLINE_RE = re.compile(r"(?<!\d)0(2|[3-6][1-5]|70)\d{7,8}(?!\d)")


def clean_text(raw: str) -> str:
    """제어 문자를 지우고 줄바꿈·연속 공백을 한 칸으로 줄인다."""
    text = unicodedata.normalize("NFC", raw or "")
    text = _CONTROL_RE.sub(" ", text)
    return _SPACE_RE.sub(" ", text).strip()


def compact(text: str) -> str:
    """패턴 검사용: 전각 문자를 반각으로, 소문자로, 공백 제거."""
    return _SPACE_RE.sub("", unicodedata.normalize("NFKC", text).lower())


def contains_phone(text: str) -> bool:
    plain = _PHONE_SEPARATORS_RE.sub("", unicodedata.normalize("NFKC", text))
    if _MOBILE_RE.search(plain) or _LANDLINE_RE.search(plain):
        return True
    # 한글로 풀어 쓴 숫자("공일공 일이삼사 ...")는 휴대전화 형태일 때만 잡는다.
    return bool(_MOBILE_RE.search(plain.translate(_HANGUL_DIGITS)))


def _compile(patterns: tuple[str, ...] | list[str]) -> re.Pattern[str] | None:
    parts: list[str] = []
    for raw in patterns:
        pattern = compact(raw)
        if not pattern:
            continue
        try:
            re.compile(pattern)
        except re.error:
            pattern = re.escape(pattern)
        parts.append(f"(?:{pattern})")
    if not parts:
        return None
    return re.compile("|".join(parts))


@dataclass(frozen=True)
class PatternSet:
    block: re.Pattern[str] | None = None
    selfharm: re.Pattern[str] | None = None
    rough: re.Pattern[str] | None = None
    impersonate: re.Pattern[str] | None = None
    counts: dict[str, int] = field(default_factory=dict)

    @classmethod
    def from_lists(cls, lists: dict[str, tuple[str, ...] | list[str]]) -> "PatternSet":
        return cls(
            block=_compile(lists.get("block", ())),
            selfharm=_compile(lists.get("selfharm", ())),
            rough=_compile(lists.get("rough", ())),
            impersonate=_compile(lists.get("impersonate", ())),
            counts={key: len(value) for key, value in lists.items()},
        )


@dataclass(frozen=True)
class CheckResult:
    ok: bool
    text: str = ""
    reason: str = ""
    rough: bool = False

    @property
    def message(self) -> str:
        return REJECT_MESSAGES.get(self.reason, "")


def check_message(raw: str, patterns: PatternSet) -> CheckResult:
    text = clean_text(raw)
    if not text:
        return CheckResult(False, reason=REJECT_EMPTY)
    if len(text) > MAX_LENGTH:
        return CheckResult(False, reason=REJECT_TOO_LONG)
    squeezed = compact(text)
    if _LINK_RE.search(text) or _LINK_RE.search(squeezed):
        return CheckResult(False, reason=REJECT_LINK)
    if contains_phone(text):
        return CheckResult(False, reason=REJECT_PHONE)
    if _INVITE_RE.search(squeezed):
        return CheckResult(False, reason=REJECT_INVITE)
    if patterns.block is not None and patterns.block.search(squeezed):
        return CheckResult(False, reason=REJECT_BLOCKED)
    if patterns.selfharm is not None and patterns.selfharm.search(squeezed):
        return CheckResult(False, reason=REJECT_SELFHARM)
    rough = bool(patterns.rough is not None and patterns.rough.search(squeezed))
    return CheckResult(True, text=text, rough=rough)


NICKNAME_MIN = 2
NICKNAME_MAX = 10
_NICKNAME_RE = re.compile(r"^[0-9A-Za-z가-힣_]+$")


def nickname_key(nickname: str) -> str:
    return compact(nickname)


def check_nickname(raw: str, patterns: PatternSet) -> tuple[bool, str, str]:
    """고정 닉네임 검사. (통과 여부, 정리된 이름, 거절 이유)"""
    name = clean_text(raw).replace(" ", "")
    if not (NICKNAME_MIN <= len(name) <= NICKNAME_MAX):
        return False, name, "length"
    if not _NICKNAME_RE.match(name):
        return False, name, "chars"
    key = nickname_key(name)
    if patterns.impersonate is not None and patterns.impersonate.search(key):
        return False, name, "impersonate"
    for pattern in (patterns.block, patterns.selfharm, patterns.rough):
        if pattern is not None and pattern.search(key):
            return False, name, "blocked"
    return True, name, ""
