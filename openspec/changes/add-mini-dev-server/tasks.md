## 1. 저장소: 컨테이너 정의 (맥북)

- [x] 1.1 `backend/api/Dockerfile.dev` 작성 (Python 3.12.8 빌드 인자, 운영과 같은 시작 명령·`MALLOC_ARENA_MAX=2`, `/health` 헬스 체크. Railway가 집어 쓰지 않도록 이름은 `Dockerfile`이 아님)
- [x] 1.2 `backend/api/.dockerignore` 작성 (`*.db`, `__pycache__`, `.env`, 테스트 산출물 제외)
- [x] 1.3 `infra/dev/compose.yml` 작성 (백엔드·트랜잭션 풀러 6543·Postgres 17.6·Redis 8.2.9, 재시작 정책, 127.0.0.1에만 포트 열기, DB 볼륨, DB 최대 연결 60)
- [x] 1.4 `infra/dev/dev.env.example` 작성 (`infra/staging/backend.env.example`과 같은 변수 이름, 채널 `basehaptic:dev:live_events`, APNs sandbox, service role 키 비움)
- [x] 1.5 `.gitignore`에 `infra/dev/dev.env` 제외 규칙 추가

## 2. 저장소: DB 초기화·마이그레이션 (별도 작업)

- [x] 2.1 `auth.users`·`auth.uid()`가 없을 때만 만드는 초기화를 `infra/dev/apply_migrations.sh` 앞부분에 작성 (관리자 역할로 실행)
- [x] 2.2 `infra/dev/apply_migrations.sh` 작성 (개발 DB 컨테이너에만 적용, 외부 DB 주소가 주어지면 거부, 적용한 파일은 `dev_schema_migrations`에 기록해 건너뜀)
- [x] 2.3 빈 개발 DB에서 마이그레이션 21개가 끝까지 적용되는지 확인 (공개 스키마 표 26개 = 운영 25개 + 기록 표)

## 3. 저장소: 배포 스크립트·문서

- [x] 3.1 `infra/dev/deploy.sh` 작성 (맥북 작업 폴더 복사, 이미지 빌드, 마이그레이션, 컨테이너 교체, `/health` 확인, `--status`·`--logs`·`--down`)
- [x] 3.2 `infra/dev/README.md` 작성 (구성, 운영과 맞춘 값, 배포·되돌리기, Debug 빌드 명령, 워치 시험 절차, 비밀 값, 확인할 수 없는 범위)
- [x] 3.4 `infra/dev/deploy.sh --reset-db` 추가 (개발 DB 볼륨을 지우고 마이그레이션 21개를 처음부터 적용, 헬스 체크 통과와 fixture 재주입 확인 2026-12-22)
- [x] 3.3 Linux 이미지 안에서 백엔드 테스트 실행 (`pytest` 143개 통과)

## 4. 맥미니 설치

- [x] 4.1 brew로 colima·docker·docker-compose 설치, colima VM 자원 상한(CPU 2, 메모리 4GB, 디스크 30GB) 설정, `brew services`로 자동 기동 등록
- [x] 4.2 `~/yagubom-dev` 생성 (배포 스크립트가 코드 복사. 기존 `~/baseball_crawler`는 건드리지 않음)
- [x] 4.3 `infra/dev/dev.env` 작성 (Railway 운영 변수에서 JWT 시크릿·APNs·FCM·날씨·LLM 키 복사, DB·Redis 비밀번호와 크롤러 키는 새로 생성, 권한 600)
- [x] 4.4 컨테이너 기동, 마이그레이션 적용, `/health` 확인
- [x] 4.5 `tailscale serve`로 8080을 `https://macmini-1.tailc0b13f.ts.net`에 연결, HTTPS 응답 확인
- [ ] 4.6 맥미니 재부팅 뒤 개발 서버가 다시 뜨는지 확인 (재부팅은 사용자와 시간 조율)
- [ ] 4.7 사용자가 비밀 값을 교체하면 Railway와 맥미니 `dev.env`를 같이 갱신

## 5. 확인: 서버

- [x] 5.1 `simulate_crawler.py`로 fixture 경기 주입 (이벤트 7건 저장), 이벤트 조회 API 응답 확인
- [x] 5.2 Redis 컨테이너 재시작 뒤 백엔드가 1초 만에 다시 구독하는지 확인 (2026-09-05 장애 재현)
- [ ] 5.3 개발 서버에 붙은 기기에만 푸시가 오는지 확인 (iOS sandbox, Android FCM)

## 6. 확인: 폰 (Android·iOS)

- [ ] 6.1 Android 폰 Debug 빌드를 개발 서버 주소로 빌드해 로그인·경기 목록·실시간 이벤트 확인
- [ ] 6.2 iPhone Debug 빌드를 개발 서버 주소(HTTPS·WSS)로 빌드해 로그인·경기 목록·실시간 이벤트·Live Activity 확인

## 7. 확인: 워치 직접 호출 (Wear OS·watchOS)

- [ ] 7.1 Tailscale Funnel로 개발 서버 주소를 인터넷에 열기 (승인 필요), 사설망 밖에서 `/health` 확인
- [ ] 7.2 Apple Watch Debug 빌드: 폰 없이 경기 감지·폴링, 워치 직접 푸시 토큰 등록과 수신(iPhone 잠금 상태)
- [ ] 7.3 Wear OS Debug 빌드: 폰 없이 경기 감지·폴링, 이벤트 수신
- [ ] 7.4 두 워치에서 폰 경유 이벤트의 햅틱·마스코트 애니메이션 확인
- [ ] 7.5 시험이 끝나면 Funnel을 닫고 `serve`(사설망 전용)로 되돌리기

## 8. 기록

- [x] 8.1 `~/claude-env/SERVICES.md`와 서비스 지도에 맥미니 개발 서버(주소·포트·폴더) 추가 (`claude-env-sync`는 다른 미커밋 변경이 있어 돌리지 않음)
- [ ] 8.2 `infra/staging/backend.env.example`의 DB 포트 표기(5432)를 실제 운영 값(6543)에 맞게 고칠지 결정
- [ ] 8.3 `openspec/specs/infra`, `openspec/specs/release`에 delta spec 반영 (archive 때)

## 10. 브랜치 구조

- [x] 10.1 브랜치 구조 결정: 오래 두는 브랜치는 `staging` 하나, 작업은 `feature/*`·`hotfix/*`, `develop`은 두지 않음, `main`은 그대로 둠 (2026-12-22 사용자와 합의)
- [x] 10.2 release delta spec의 브랜치 전략 요구사항을 실제 운영(`staging` 기준)에 맞게 수정
- [x] 10.3 `AGENTS.md` 배포 기준 브랜치 규칙에 작업 흐름 추가
- [x] 10.4 운영 배포 커밋 `417a0f6`에 `backend-v1.0.0` 태그(로컬), 릴리즈 이력에 기록. Railway 배포 커밋·맥미니 크롤러 배포본·개발 서버가 모두 `417a0f6`과 같은지 확인
- [x] 10.5 배포본 작업 폴더 `../baseball_classic-deployed` 생성 (`origin/staging`)
- [x] 10.6 `backend-v1.0.0` 태그 원격 푸시, 이 브랜치의 `staging` 머지·푸시 (2026-12-22 사용자 승인, 운영 재배포 뒤 `/health` 확인)
- [ ] 10.7 다음 스토어 제출부터 `ios-v…`·`android-v…` 태그 부착 (1.1.0 이후 제출분은 커밋 기록이 없어 소급하지 않음)
- [x] 10.8 Android/iOS, 모바일/워치 영향 확인: 앱 코드 변경 없음

## 9. (선택) Grok Build 클라우드 VM 점검

- [ ] 9.1 사용자가 xAI 계정에 저장소 연결, `grok env get`으로 환경 정의 형식 확인
- [ ] 9.2 같은 이미지 정의·compose로 빌드·마이그레이션·테스트·fixture 주입을 돌리는 환경 정의 작성과 `grok env deploy`
- [ ] 9.3 푸시 전 점검을 한 번 돌려 결과와 사용량 확인
