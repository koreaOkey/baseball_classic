## Why

`origin/staging` 푸시가 곧 운영 배포라서, 백엔드 변경을 실기기와 붙여 볼 곳이 운영 서버밖에 없다. 운영과 같은 구성 요소(Linux 컨테이너, Postgres, Redis)로 된 개발 서버를 맥미니에 상시 띄워 두고, 거기서 확인한 변경만 `staging`에 올리는 흐름을 만든다. 비시즌인 지금이 구성하기에 부담이 없다.

## What Changes

- 백엔드를 운영과 같은 방식으로 실행하는 컨테이너 이미지 정의를 저장소에 추가한다.
- 백엔드, Postgres, Redis를 한 번에 띄우는 개발 서버 구성 파일과 환경 변수 예시를 `infra/dev/`에 추가한다.
- 개발 DB에 `db/migrations/`를 적용하는 스크립트를 추가한다. 운영 DB를 가리키면 거부한다.
- 맥북의 작업 폴더를 맥미니로 복사해 다시 빌드·기동하는 배포 스크립트를 추가한다.
- 맥미니 개발 서버를 Tailscale 안에서만 보이는 HTTPS 주소로 내놓는다.
- 워치가 백엔드를 직접 부르는 경로까지 개발 서버에서 확인한다. 워치는 Tailscale에 못 들어오므로 시험하는 동안만 같은 주소를 인터넷에 연다.
- Android·iOS Debug 빌드가 개발 서버를 바라보게 하는 빌드 방법을 문서로 정리한다. 앱 코드는 바꾸지 않는다.
- 배포 절차에 "개발 서버 확인 후 `staging` 푸시" 단계를 넣는다.
- (선택, 2단계) 같은 컨테이너 정의를 Grok Build 클라우드 VM에서 돌려 푸시 전 자동 점검을 한다.

## Capabilities

### New Capabilities

없음.

### Modified Capabilities

- `infra`: 맥미니 개발 서버 구성, 운영과의 격리, 개발 DB 마이그레이션, 실기기 접속 경로, 워치 직접 호출 확인 요구사항을 추가한다.
- `release`: `staging` 푸시 전에 개발 서버에서 확인하는 절차 요구사항을 추가한다.

## Impact

- 저장소: `backend/api/`에 컨테이너 이미지 정의, `infra/dev/` 신설, `.gitignore`에 개발 서버 비밀 파일 제외 규칙.
- 맥미니: 컨테이너 실행 도구 설치, 개발 서버 상시 실행, Tailscale HTTPS 노출. 기존 크롤러(`~/baseball_crawler`)와 중계 브리지는 건드리지 않는다.
- 운영(Railway, Supabase): 변경 없음. 로그인은 기존 Supabase 프로젝트를 같이 쓰므로 그 프로젝트의 JWT 시크릿과 푸시 키를 맥미니에 둔다.
- 앱: Android·iOS·워치 코드 변경 없음. Debug 빌드 때 주소만 바꿔 넣는다. Release 빌드는 영향 없음.
- 비용: 없음. 2단계는 Grok 주간 사용량을 쓴다.
