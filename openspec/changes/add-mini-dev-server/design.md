## Context

- 운영 백엔드는 Railway 프로젝트 baseball-classic-staging이 `staging` 브랜치의 `backend/api`를 Railpack으로 빌드해 `uvicorn app.main:app --workers 1`로 실행한다.
- 2026-12-22에 Railway에서 확인한 운영 값: Railpack 0.44.0, Python 3.12.8(`backend/api/.python-version`), Redis 8.2.9, Postgres 17.6(aarch64, 최대 연결 60). DB 연결은 Supabase 풀러의 6543 포트(트랜잭션 모드)를 쓴다. `infra/staging/backend.env.example`에는 5432로 적혀 있어 실제와 다르다.
- 맥미니(M4, RAM 32GB, 디스크 여유 78GB, 상시 가동)에는 크롤러와 중계 브리지가 launchd로 돌고 있다. Docker, Postgres, Redis는 없다. 쓰는 포트는 8790(중계 브리지), 5000·7000(AirPlay) 등이고 8080은 비어 있다.
- `db/migrations/`는 Supabase 전용 요소(`auth.users` 참조, `auth.uid()`, `anon`·`authenticated` 역할)를 쓴다. 일반 Postgres에는 그대로 적용되지 않는다.
- 앱 로그인은 Supabase Auth의 카카오·Apple 로그인이다. 백엔드는 JWT 시크릿으로 토큰을 검증하고, 백엔드 테이블의 `user_id`는 `auth.users`에 대한 외래 키가 없다.
- Android Debug는 평문 HTTP를 허용하지만 iOS는 예외 설정이 없어 HTTPS가 필요하다.

## Goals / Non-Goals

**Goals:**
- 맥미니에 운영과 같은 구성 요소로 된 개발 서버를 상시 띄운다.
- 폰에서 Debug 빌드로 개발 서버에 붙어 API·웹소켓·푸시를 확인할 수 있다.
- 워치가 폰 없이 백엔드를 직접 부르는 경로(독립 폴링, 워치 직접 푸시 등록)까지 개발 서버에서 확인할 수 있다. 야구봄은 워치에서 쓰는 것이 핵심이라 이 경로를 범위에 넣는다.
- 브랜치 하나를 명령 한 번으로 개발 서버에 올린다.
- 개발 서버의 데이터와 푸시 대상이 운영과 섞이지 않는다.

**Non-Goals:**
- 부하 시험, Railway 자원 한도·프록시 동작, 도쿄 DB 왕복 지연 재현.
- 시즌 중 실제 중계 데이터를 개발 서버로 보내는 일. 크롤러가 두 백엔드로 보내게 하는 것은 별도 change로 한다.
- Railway 운영 빌드 방식을 바꾸는 일.
- 로컬 Supabase Auth 구성(카카오·Apple 제공자 설정이 필요해 얻는 것에 비해 번거롭다).

## Decisions

### 구성

```mermaid
flowchart LR
  subgraph mac["맥북"]
    dev["feature 브랜치 작업"]
  end
  subgraph gh["GitHub"]
    st["staging 브랜치"]
  end
  subgraph mini["맥미니 · Linux 컨테이너"]
    api["백엔드 컨테이너 :8080"]
    pl["풀러 :6543"]
    pg[("Postgres 17.6")]
    rd[("Redis 8.2.9")]
    api --> pl --> pg
    api --> rd
  end
  ts["맥미니 HTTPS 주소"]
  phone["폰 Debug 빌드"]
  watch["워치 Debug 빌드"]
  auth["Supabase Auth (기존 프로젝트)"]
  rw["Railway 운영"]

  dev -->|배포 스크립트가 코드 복사·빌드| api
  phone --> ts --> api
  watch -->|직접 호출| ts
  phone -->|로그인| auth
  dev -->|확인 후 머지·push| st
  st -->|자동 배포| rw
```

### 1. 컨테이너 실행 도구: colima

맥미니에 colima와 docker CLI, compose 플러그인을 brew로 설치하고 `brew services`로 부팅 때 자동 기동한다.

- Docker Desktop: 화면 로그인과 앱 실행이 필요해 무인 서버에 맞지 않는다.
- OrbStack: 가볍지만 앱 형태이고 라이선스 조건을 따져야 한다.
- 직접 실행(venv + brew Postgres): 운영과 OS·메모리 동작이 달라 이 change의 목적에 맞지 않는다.

### 2. 백엔드 이미지: 저장소의 Dockerfile

`backend/api/Dockerfile.dev`를 새로 두고 운영과 같은 Python 3.12.8, 가상환경 위치, 시작 명령, `MALLOC_ARENA_MAX=2`를 쓴다. Python 버전은 빌드 인자로 둔다.

- Railpack CLI로 같은 이미지를 빌드하는 방법: 가장 비슷하지만 맥미니에 도구를 하나 더 깔아야 한다. 운영 빌드 로그에서 확인한 값(Python 버전, venv, pip 설치)을 Dockerfile에 그대로 옮기는 쪽이 단순하다.
- 파일 이름을 `Dockerfile`로 두면 Railway가 Railpack 대신 그 파일로 운영을 빌드한다. 운영 빌드를 바꾸지 않으려고 `Dockerfile.dev`로 둔다. 운영도 이 파일로 빌드해 이미지를 완전히 같게 만드는 전환은 이 change에 넣지 않는다.

### 3. DB: Supabase가 쓰는 Postgres 이미지 + 트랜잭션 풀러

- DB는 Supabase가 배포하는 Postgres 이미지의 17.6 판을 쓴다. `anon`·`authenticated`·`service_role` 역할과 `auth` 스키마가 들어 있다. `auth.users`와 `auth.uid()`가 없으면 마이그레이션 스크립트가 최소한의 대체물을 만든다. 그 위에 `db/migrations/` 전체를 순서대로 적용한다.
- 백엔드는 운영처럼 6543 포트의 트랜잭션 모드 풀러를 거쳐 DB에 붙는다. 백엔드는 연결 주소에 6543이 있으면 prepared statement를 끄는데, 이 경로가 개발 서버에서도 똑같이 탄다.
- 풀 설정(`POOL_SIZE=2`, `MAX_OVERFLOW=14`)과 DB 최대 연결 수(60)를 운영과 같게 둔다.
- 일반 Postgres 이미지: 마이그레이션이 역할·`auth` 스키마에서 실패한다.
- Supabase CLI 로컬 스택 전체: Auth까지 얻지만 컨테이너가 10개 안팎이고, 카카오·Apple 로그인을 로컬 Auth에 다시 설정해야 한다.
- 운영 풀러는 Supavisor이고 개발 서버는 PgBouncer다. 트랜잭션 모드 동작은 같지만 구현체는 다르다.

### 4. 로그인: 기존 Supabase 프로젝트를 같이 쓴다

Debug 빌드는 지금처럼 기존 Supabase 프로젝트로 로그인하고, 개발 백엔드에 그 프로젝트의 JWT 시크릿을 넣는다. 경기·기기 토큰·구독 같은 백엔드 데이터는 개발 DB에만 쌓인다.

- 감수하는 점: 앱이 Supabase에 직접 쓰는 테이블(테마 구매·설정)은 실제 프로젝트에 기록된다. 지금 사용자가 없어 영향이 작다.
- service role 키는 개발 서버에 넣지 않는다. 넣으면 개발 서버의 회원 탈퇴가 실제 계정을 지운다. 그래서 회원 탈퇴는 개발 서버에서 확인할 수 없다.

### 5. Redis: 운영과 같은 버전의 컨테이너

Redis 8.2.9를 비밀번호와 함께 띄운다. 채널은 `basehaptic:dev:live_events`로 구분한다.

### 6. 접속: 맥미니 HTTPS 주소, 워치 시험 때는 인터넷에 연다

- 기본: `tailscale serve`로 맥미니 8080을 `https://macmini-1.tailc0b13f.ts.net`에 연결한다. Tailscale 안에서만 보인다. 웹소켓도 같은 주소의 `wss://`로 붙는다.
- 워치 직접 호출 시험: Apple Watch와 Wear OS는 Tailscale에 들어올 수 없으므로, 같은 주소를 Tailscale Funnel로 인터넷에 연다. 주소가 바뀌지 않아 빌드를 다시 할 필요가 없다. 시험이 끝나면 `serve`로 되돌린다.
- Funnel을 여는 동안 개발 서버는 운영 서버와 같은 수준으로 인터넷에 노출된다. 크롤러 수신 경로는 개발 서버 전용 임의 키로 막혀 있고, 사용자 경로는 JWT 검증을 거친다.
- Cloudflare 네임드 터널: 도메인이 필요하다. 퀵 터널: 주소가 매번 바뀌어 워치 빌드를 다시 해야 한다.

### 7. 배포: 맥북의 작업 폴더를 맥미니로 복사해 빌드

`infra/dev/deploy.sh`를 맥북에서 실행하면 `backend/api`, `db/migrations`, `infra/dev`를 맥미니 `~/yagubom-dev`로 복사하고, 이미지 빌드, 마이그레이션, 컨테이너 교체, `/health` 확인을 차례로 한다. 올린 브랜치·커밋·미커밋 변경 수를 `~/yagubom-dev/DEPLOYED`에 남긴다.

- 커밋·푸시 전의 코드도 바로 올려 볼 수 있다.
- 맥미니에 GitHub 자격 증명을 둘 필요가 없다(맥미니에는 git 인증도 `gh`도 없다).
- 맥미니에서 `git pull`하는 방식: 자격 증명을 맥미니에 둬야 하고 푸시한 코드만 올릴 수 있다.
- `~/baseball_crawler`(운영 크롤러 배포본)는 건드리지 않는다.

### 8. 비밀 값

`infra/dev/dev.env`는 맥미니에만 두고(권한 600) git에서 제외한다. 저장소에는 `dev.env.example`만 둔다.

- 2026-12-22 사용자 요청으로 Railway 운영 서비스 변수에서 JWT 시크릿, APNs 키, FCM 서비스 계정, 날씨 API 키, 빠따존 LLM 키를 복사해 넣었다. 사용자가 나중에 교체한다.
- DB·Redis 비밀번호와 크롤러 API 키는 개발 서버용으로 새로 만들었다. 운영 DB 연결 문자열·운영 Redis 주소·운영 크롤러 키는 넣지 않는다.

### 9. 푸시

APNs는 Debug 빌드에 맞춰 sandbox를 기본으로 한다. 기기 토큰은 개발 DB에만 등록되므로 개발 서버의 푸시는 개발 서버에 붙은 기기에만 간다.

### 플랫폼별 차이

| 플랫폼 | 개발 서버 접속 | 비고 |
|---|---|---|
| Android 폰 | Tailscale 앱을 켜거나, Funnel이 열려 있으면 그대로 | `stagingBackendBaseUrl` 속성으로 주소 지정 |
| iPhone | Tailscale 앱을 켜거나, Funnel이 열려 있으면 그대로 | `BASEHAPTIC_STAGING_BACKEND_BASE_URL`·`_WS_URL` 빌드 설정 |
| Wear OS | Funnel이 열려 있을 때 직접 호출 | `BASEHAPTIC_STAGING_BACKEND_BASE_URL` 환경 변수로 주소 지정 |
| Apple Watch | Funnel이 열려 있을 때 직접 호출 | iPhone과 같은 빌드 설정을 공유 |
| 웹 | 해당 없음 | |

워치 확인 항목: 폰을 거친 이벤트 수신, 폰 없이 하는 독립 경기 감지·폴링, 워치 직접 푸시 토큰 등록과 수신, 이벤트 햅틱·마스코트 애니메이션.

배터리 영향은 없다. 폰에서 Tailscale VPN을 켜 두는 동안의 소모는 시험 때만 생긴다.

### 10. (2단계, 선택) Grok Build 클라우드 VM 점검

같은 Dockerfile과 compose 정의로 클라우드 VM에서 빌드, 마이그레이션 적용, 테스트, fixture 주입을 돌린다. `grok env deploy`가 받는 환경 정의 형식은 공식 문서로 확인하지 못했으므로, 저장소를 xAI 계정에 연결한 뒤 형식을 확인하고 진행한다. 1단계와 독립이다.

## Risks / Trade-offs

- [CPU 구조] 맥미니는 ARM이다. 운영 DB도 aarch64이고, Railway 백엔드의 구조는 확인하지 않았다 → Python 백엔드라 동작 차이는 작을 것으로 본다.
- [풀러 구현체 차이] 운영 Supavisor, 개발 PgBouncer → 트랜잭션 모드에서 문제가 되는 동작(prepared statement, 세션 상태)은 같게 드러난다.
- [운영 비밀 값이 맥미니에 놓임] → 파일 권한 600, git 제외. 사용자가 교체할 때 Railway와 맥미니를 같이 바꾼다.
- [Funnel을 켠 동안 인터넷 노출] → 워치 시험 때만 켜고 끝나면 끈다. 크롤러 키는 임의 값이다.
- [개발 서버에서 실제 계정에 영향] 로그인 프로젝트를 같이 쓴다 → service role 키를 넣지 않아 계정 삭제 경로를 막는다.
- [빠따존 LLM 비용] 개발 서버가 운영과 같은 LLM 키를 쓴다 → fixture 시험에서 호출이 생기면 과금된다. 필요 없으면 `BASEHAPTIC_VENTING_LLM_ENABLED=false`로 끈다.
- [맥미니 재부팅 뒤 미기동] colima는 사용자 로그인 뒤에 뜬다 → `brew services`와 컨테이너 재시작 정책으로 복구하고, 재부팅 시험을 한 번 한다.
- [맥미니 자원 경쟁] 크롤러·Aside·에이전트 터미널과 같이 돈다 → 컨테이너 VM에 CPU 2개·메모리 4GB 상한을 둔다.
- [확인할 수 없는 것] Railway 자원 한도·프록시 동작, 도쿄 DB 왕복 지연, 실사용자 규모 부하.

## Migration Plan

1. 저장소에 이미지 정의·구성 파일·스크립트를 추가한다. 이미지 정의 파일 이름이 `Dockerfile.dev`라서 `staging`에 머지해도 Railway 빌드는 바뀌지 않는다.
2. 맥미니에 도구를 설치하고 비밀 값 입력, 기동, 마이그레이션 적용을 한다.
3. `tailscale serve`를 켜고 폰 Debug 빌드로 확인한다. 워치 시험 때 Funnel을 연다.
4. 되돌리기: `infra/dev/deploy.sh --down`, `tailscale serve --https=443 off`, `brew services stop colima`, `~/yagubom-dev` 삭제. 운영과 기존 크롤러에는 흔적이 남지 않는다.

## Open Questions

- `backend/api/.dockerignore`를 Railpack이 읽는지 확인하지 않았다. 제외 대상이 로컬 DB 파일·캐시뿐이라 운영 빌드에 영향이 없을 것으로 본다. `staging` 머지 뒤 첫 배포에서 확인한다.
- 시즌 중 실제 중계 데이터를 개발 서버로 보내는 방법(크롤러 이중 전송).
- 2단계를 할지와, Grok Build 환경 정의 형식.
