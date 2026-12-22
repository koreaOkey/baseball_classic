#!/bin/sh
# 맥미니나 맥북에서 실행: 지금 작업 폴더의 백엔드 코드를 맥미니 개발 서버에 올린다.
# 맥미니에서 돌리면 ssh 없이 그 자리에서 한다 (DEV_HOST=local 과 같음).
#   infra/dev/deploy.sh            코드 복사 → 이미지 빌드 → 마이그레이션 → 기동 → /health 확인
#   infra/dev/deploy.sh --status   개발 서버에 올라가 있는 코드와 컨테이너 상태
#   infra/dev/deploy.sh --logs     백엔드 로그 따라 보기
#   infra/dev/deploy.sh --down     개발 서버 내리기 (데이터는 남는다)
#   infra/dev/deploy.sh --reset-db 개발 DB를 비우고 지금 코드의 마이그레이션만 처음부터 적용해 올린다
#                                  (다른 브랜치가 남긴 표를 없앨 때, 배포본 상태로 맞출 때)
# 커밋하지 않은 변경도 그대로 올라간다. 운영 배포(origin/staging 푸시)와는 무관하다.
set -eu

DEV_HOST=${DEV_HOST:-mini}
DEV_DIR=${DEV_DIR:-yagubom-dev}          # 맥미니 홈 기준
DOCKER_PATH='export PATH=/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$PATH'

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/../.." && pwd)
cd "$ROOT"

case "$DEV_HOST:$(hostname -s)" in mini:*[Mm]acmini*) DEV_HOST=local ;; esac
if [ "$DEV_HOST" = local ]; then
  DEST=$HOME/$DEV_DIR
  on_host() { (cd "$HOME" && sh -c "$1"); }
else
  DEST=$DEV_HOST:$DEV_DIR
  on_host() { ssh "$DEV_HOST" "$1"; }
fi

remote() {
  on_host "$DOCKER_PATH; cd ~/$DEV_DIR/infra/dev && $1"
}
COMPOSE='docker compose --env-file dev.env -f compose.yml'

RESET_DB=0
case "${1:-}" in
  --status)
    remote "cat ../../DEPLOYED 2>/dev/null; $COMPOSE ps"
    exit 0 ;;
  --logs)
    remote "$COMPOSE logs -f --tail 100 api"
    exit 0 ;;
  --down)
    remote "$COMPOSE down"
    exit 0 ;;
  --reset-db) RESET_DB=1 ;;
  "") ;;
  *) echo "알 수 없는 옵션: $1" >&2; exit 1 ;;
esac

branch=$(git rev-parse --abbrev-ref HEAD)
commit=$(git rev-parse --short HEAD)
dirty=$(git status --porcelain -- backend/api db/migrations infra/dev | wc -l | tr -d ' ')

echo "==> 코드 복사 (${branch} @ ${commit}, 커밋 안 된 변경 ${dirty}개)"
on_host "mkdir -p ~/$DEV_DIR/backend/api ~/$DEV_DIR/db/migrations ~/$DEV_DIR/infra/dev"
RSYNC='rsync -az --delete --exclude .venv --exclude __pycache__ --exclude .pytest_cache --exclude *.db --exclude .env'
$RSYNC backend/api/ "$DEST/backend/api/"
$RSYNC db/migrations/ "$DEST/db/migrations/"
$RSYNC --exclude dev.env infra/dev/ "$DEST/infra/dev/"
on_host "printf '%s\n' 'branch: $branch' 'commit: $commit' 'uncommitted: $dirty' 'deployed_at: $(date '+%Y-%m-%d %H:%M:%S %Z')' > ~/$DEV_DIR/DEPLOYED"

if ! on_host "test -f ~/$DEV_DIR/infra/dev/dev.env"; then
  echo "맥미니에 ~/$DEV_DIR/infra/dev/dev.env 가 없습니다. dev.env.example 을 보고 먼저 만드세요." >&2
  exit 1
fi

echo "==> 이미지 빌드"
remote "$COMPOSE build api"
if [ "$RESET_DB" = 1 ]; then
  echo "==> 개발 DB 비우기 (볼륨 삭제)"
  remote "$COMPOSE rm -sf api pooler db && docker volume rm -f yagubom-dev_dbdata"
fi
echo "==> DB·Redis 기동"
remote "$COMPOSE up -d --wait db redis && $COMPOSE up -d pooler"
echo "==> 마이그레이션"
remote "sh ./apply_migrations.sh"
echo "==> 백엔드 교체"
remote "$COMPOSE up -d --wait api"

echo "==> /health"
if remote 'curl -fsS -m 10 http://127.0.0.1:$(grep -E "^DEV_API_PORT=" dev.env | cut -d= -f2 | grep . || echo 8080)/health'; then
  echo
  echo "개발 서버 배포 완료: $branch @ $commit"
else
  echo "헬스 체크 실패. infra/dev/deploy.sh --logs 로 확인하세요." >&2
  exit 1
fi
