# 맥미니 개발 서버

`origin/staging` 푸시가 곧 운영 배포다. 그 전에 변경을 확인하는 서버를 맥미니(`ssh mini`)에 컨테이너로 띄워 둔다.

- 주소: `https://macmini-1.tailc0b13f.ts.net` (평소에는 Tailscale 안에서만 보인다)
- 맥미니 폴더: `~/yagubom-dev` (운영 크롤러 `~/baseball_crawler`와 별개)
- 맥미니 안 포트: `127.0.0.1:8080`

## 구성

| 컨테이너 | 내용 | 운영에서 대응하는 것 (2026-12-22 확인) |
|---|---|---|
| `api` | `backend/api`, Python 3.12.8, `uvicorn --workers 1`, `MALLOC_ARENA_MAX=2` | Railway `baseball_classic` (Railpack 0.44.0, Python 3.12.8) |
| `pooler` | PgBouncer 트랜잭션 모드, 6543 | Supabase 풀러 6543 (Supavisor) |
| `db` | `supabase/postgres` 17.6, 최대 연결 60 | Supabase Postgres 17.6 |
| `redis` | Redis 8.2.9 | Railway Redis 8.2.9 |

운영 버전이 바뀌면 맥미니 `dev.env`의 `DEV_PYTHON_VERSION`, `DEV_PG_IMAGE_TAG`, `DEV_REDIS_TAG`를 같이 바꾼다.

운영과 다른 점: 맥미니는 ARM이다. 풀러 구현체가 다르다. Railway의 자원 한도·프록시, 도쿄 DB까지의 왕복 지연, 실사용자 부하는 재현되지 않는다.

## 쓰는 법 (맥미니나 맥북에서)

```bash
infra/dev/deploy.sh            # 지금 작업 폴더의 코드를 올린다 (커밋 안 한 변경 포함)
infra/dev/deploy.sh --status   # 올라가 있는 브랜치·커밋과 컨테이너 상태
infra/dev/deploy.sh --logs     # 백엔드 로그
infra/dev/deploy.sh --down     # 내리기 (DB 데이터는 남는다)
infra/dev/deploy.sh --reset-db # 개발 DB를 비우고 지금 코드의 마이그레이션만 처음부터 적용해 올린다
```

배포는 코드 복사 → 이미지 빌드 → 마이그레이션 → 백엔드 교체 → `/health` 확인 순서다. 새 마이그레이션 파일은 이때 개발 DB에 먼저 적용된다.

흐름: `feature/*` 작업 → `infra/dev/deploy.sh` → 확인 → `staging` 머지·푸시(운영 배포) → 태그.

## 브랜치와 개발 서버

- 오래 두는 브랜치는 `staging` 하나다. `staging`에는 직접 커밋하지 않고 `feature/*`·`hotfix/*`를 머지만 한다.
- 개발 서버와 개발 DB는 하나다. 다른 브랜치를 올리면 앞 브랜치가 만든 표가 개발 DB에 남는다. 깨끗하게 맞추려면 `--reset-db`로 올린다. 테스트 경기와 개발 서버에 등록한 기기는 지워지니 다시 넣는다.
- 운영에 배포된 코드는 옆 폴더에 꺼내 둔다: `git worktree add ../baseball_classic-deployed origin/staging` (한 번만). 그 폴더에서 `git fetch && git checkout --detach origin/staging`으로 최신 배포본에 맞추고, 거기서 `infra/dev/deploy.sh --reset-db`를 실행하면 개발 서버가 배포본으로 바뀐다. 개발 폴더에서 다시 실행하면 개발본으로 돌아온다.
- 지금 무엇이 올라가 있는지는 `--status`가 보여 준다.

## 테스트 경기 넣기

```bash
ssh -f -N -L 18080:127.0.0.1:8080 mini
KEY=$(ssh mini 'grep "^BASEHAPTIC_CRAWLER_API_KEY=" ~/yagubom-dev/infra/dev/dev.env | cut -d= -f2')
python backend/api/scripts/simulate_crawler.py --base-url http://127.0.0.1:18080 --api-key "$KEY" \
  --naver-pitch-detail-once --game-id 20260607KTSK02026
```

Linux 이미지 안에서 테스트를 돌리려면 맥미니에서 `docker run --rm yagubom-dev-api python -m pytest -q`. 실행 중인 `api` 컨테이너 안에서 돌리면 실제 환경 변수가 섞여 4개가 실패한다.

## Debug 빌드를 개발 서버에 붙이기

앱 코드는 바꾸지 않는다. Release 빌드는 영향이 없다.

```bash
# Android 폰·Wear OS
BASEHAPTIC_STAGING_BACKEND_BASE_URL=https://macmini-1.tailc0b13f.ts.net ./gradlew :mobile:assembleDebug :watch:assembleDebug

# iOS·watchOS
xcodebuild -project ios/BaseHaptic.xcodeproj -scheme BaseHaptic -configuration Debug \
  BASEHAPTIC_STAGING_BACKEND_BASE_URL=https://macmini-1.tailc0b13f.ts.net \
  BASEHAPTIC_STAGING_BACKEND_WS_URL=wss://macmini-1.tailc0b13f.ts.net
```

폰은 Tailscale 앱을 켜야 붙는다. 로그인은 기존 Supabase 프로젝트 계정을 그대로 쓴다.

## 워치 직접 호출 시험

워치가 폰 없이 백엔드를 부르는 경로(독립 경기 감지·폴링, 워치 직접 푸시 등록)는 반드시 확인한다. Apple Watch와 Wear OS는 Tailscale에 들어올 수 없어서, 시험하는 동안만 같은 주소를 인터넷에 연다.

```bash
# 열기 (맥미니에서). 주소는 그대로라 빌드를 다시 하지 않는다.
/Applications/Tailscale.app/Contents/MacOS/Tailscale funnel --bg --https=443 http://127.0.0.1:8080
# 닫고 사설망 전용으로 되돌리기
/Applications/Tailscale.app/Contents/MacOS/Tailscale funnel --https=443 off
/Applications/Tailscale.app/Contents/MacOS/Tailscale serve --bg --https=443 http://127.0.0.1:8080
```

확인 항목:
- 폰을 끄거나 멀리 둔 상태에서 워치가 테스트 경기를 감지하고 점수·이벤트를 받는가
- 워치가 자기 푸시 토큰을 개발 서버에 등록하고, iPhone이 잠긴 상태에서 알림·햅틱을 받는가
- 폰 경유 이벤트에서 햅틱과 마스코트 애니메이션이 재생되는가

## 비밀 값

맥미니 `~/yagubom-dev/infra/dev/dev.env`에만 있다(권한 600, git 제외). 형식은 `dev.env.example`.

- JWT 시크릿, APNs 키, FCM 서비스 계정, 날씨 키, 빠따존 LLM 키는 Railway 운영 변수와 같은 값이다(2026-12-22 복사). 교체할 때 두 곳을 같이 바꾼다.
- DB·Redis 비밀번호와 크롤러 API 키는 개발 서버 전용이다.
- service role 키는 비워 둔다. 넣으면 개발 서버의 회원 탈퇴가 실제 계정을 지운다.

## 지킬 것

- 운영 DB 연결 문자열, 운영 Redis 주소, 운영 크롤러 키를 `dev.env`에 넣지 않는다.
- 운영 DB의 기기 토큰을 개발 DB로 복사하지 않는다. 개발 서버의 푸시는 개발 서버에 등록한 기기에만 가야 한다.
- 개발 서버는 운영과 같은 LLM 키를 쓴다. 과금을 피하려면 `BASEHAPTIC_VENTING_LLM_ENABLED=false`.

## 없애기

```bash
infra/dev/deploy.sh --down
ssh mini '/Applications/Tailscale.app/Contents/MacOS/Tailscale serve --https=443 off'
ssh mini 'export PATH=/opt/homebrew/bin:$PATH; brew services stop colima'
# 데이터까지 지우려면: ssh mini 'cd ~/yagubom-dev/infra/dev && docker compose --env-file dev.env -f compose.yml down -v'
```
