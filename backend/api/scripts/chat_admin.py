#!/usr/bin/env python3
"""담타존 운영자 도구. 백엔드의 /internal/chat/* 를 부른다(크롤러 API 키 필요).

  export CHAT_ADMIN_BASE_URL=https://...   CHAT_ADMIN_API_KEY=...
  python scripts/chat_admin.py status                       지금 상태와 통계
  python scripts/chat_admin.py switch open|readonly|off     전체 켜기·읽기 전용·끄기
  python scripts/chat_admin.py mode team|merged             팀별 방 / 경기당 한 방
  python scripts/chat_admin.py threshold 3                  신고 자동 가림 기준 수
  python scripts/chat_admin.py room <roomId> readonly|off|open   방 하나만 바꾸기
  python scripts/chat_admin.py reports [--status auto_hidden]    신고 목록
  python scripts/chat_admin.py unhide <messageId>           가림 해제(신고 기각)
  python scripts/chat_admin.py resolve <messageId>          신고 처리 완료(가림 유지)
  python scripts/chat_admin.py ban <deviceHash> [--days 7] [--reason ...]
  python scripts/chat_admin.py unban <deviceHash>
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request


def call(method: str, path: str, body: dict | None = None) -> dict:
    base = os.environ.get("CHAT_ADMIN_BASE_URL", "http://127.0.0.1:8080").rstrip("/")
    key = os.environ.get("CHAT_ADMIN_API_KEY", "")
    request = urllib.request.Request(
        f"{base}{path}",
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"X-API-Key": key, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        print(f"HTTP {exc.code}: {exc.read().decode(errors='replace')}", file=sys.stderr)
        sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description="담타존 운영자 도구")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status")
    sub.add_parser("switch").add_argument("value", choices=["open", "readonly", "off"])
    sub.add_parser("mode").add_argument("value", choices=["team", "merged"])
    sub.add_parser("threshold").add_argument("value", type=int)
    room = sub.add_parser("room")
    room.add_argument("room_id")
    room.add_argument("value", choices=["open", "readonly", "off"])
    reports = sub.add_parser("reports")
    reports.add_argument("--status", choices=["pending", "auto_hidden", "resolved", "dismissed"])
    reports.add_argument("--limit", type=int, default=50)
    sub.add_parser("unhide").add_argument("message_id")
    sub.add_parser("resolve").add_argument("message_id")
    ban = sub.add_parser("ban")
    ban.add_argument("device_hash")
    ban.add_argument("--days", type=int)
    ban.add_argument("--reason", default="")
    sub.add_parser("unban").add_argument("device_hash")
    args = parser.parse_args()

    if args.command == "status":
        result = call("GET", "/internal/chat/stats")
    elif args.command == "switch":
        result = call("POST", "/internal/chat/config", {"status": args.value})
    elif args.command == "mode":
        result = call("POST", "/internal/chat/config", {"mode": args.value})
    elif args.command == "threshold":
        result = call("POST", "/internal/chat/config", {"reportThreshold": args.value})
    elif args.command == "room":
        result = call("POST", "/internal/chat/config", {"roomId": args.room_id, "roomStatus": args.value})
    elif args.command == "reports":
        query = urllib.parse.urlencode({k: v for k, v in {"status": args.status, "limit": args.limit}.items() if v})
        result = call("GET", f"/internal/chat/reports?{query}")
    elif args.command in ("unhide", "resolve"):
        result = call("POST", "/internal/chat/moderate", {"action": args.command, "messageId": args.message_id})
    elif args.command == "ban":
        result = call("POST", "/internal/chat/moderate", {"action": "ban", "deviceHash": args.device_hash, "days": args.days, "reason": args.reason})
    else:
        result = call("POST", "/internal/chat/moderate", {"action": "unban", "deviceHash": args.device_hash})
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
