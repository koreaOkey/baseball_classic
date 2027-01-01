## Context

```mermaid
flowchart LR
  apps["폰·워치 앱 4개"] -->|HTTPS| api["백엔드"]
  api -->|"표 소유자로 접속: RLS 영향 없음"| t["서버 전용 표 12개"]
  key["앱 안의 공개 키"] -->|"Supabase REST: RLS로 막힘"| t
  phones["폰 앱 2개"] -->|"로그인 토큰: 본인 것만"| u["user_theme_purchases · user_settings(초안, 운영에 아직 없음)"]
  jwks["Supabase 공개키 목록"] -->|"뒤에서 9분마다"| api
```

## Decisions

- **정책 없이 RLS만 켠다.** 앱이 이 표를 직접 쓰지 않으므로 허용할 대상이 없다.
- **FORCE는 쓰지 않는다.** 표 소유자인 백엔드가 그대로 동작해야 한다.
- **한 트랜잭션, 잠금 대기 3초.** 못 잡으면 12개 모두 취소된다.
- **권한(GRANT)은 회수하지 않는다.** 이번 범위가 아니다. anon의 TRUNCATE 권한은 RLS가 막지 못하지만 Supabase REST에는 TRUNCATE를 부르는 길이 없다.
- **빠따존 기록은 지우지 않고 계정 번호만 비운다.** 다른 삭제가 실패해도 돌도록 트랜잭션을 나눈다.

### 로그인 토큰

- **알고리즘마다 키를 고정한다.** HS256은 공유 시크릿만, ES256은 목록의 P-256 공개키만 쓴다. 그 밖의 알고리즘은 거절한다. 공개키를 시크릿으로 쓴 위조가 통하지 않는다.
- **주소를 고정한다.** 공개키 주소는 `BASEHAPTIC_SUPABASE_URL`로만 만든다. 토큰 안의 주소와 키(`jku`, `jwk`)는 보지 않고, 다른 곳으로 넘기는 응답도 따라가지 않는다.
- **요청은 조회를 기다리지 않는다.** 서버 시작 때와 9분마다 뒤쪽 스레드가 받는다(Supabase 안내는 10분 이하). 모르는 키가 오면 거절하면서 새로 받고, 이 조회는 15초에 한 번으로 제한한다.
- **조회 실패.** 마지막으로 받은 키를 1시간까지 쓰고 그 뒤에는 503으로 거절한다. HS256은 영향이 없다. 폐기한 키는 Supabase 10분 + 서버 9분, 약 20분 안에 막힌다. 조회가 계속 실패하는 중이면 최대 1시간이다.
- **키 교체.** Supabase는 새 키를 쓰기 전에 목록에 먼저 올린다. 대기 키를 만들고 20분 뒤에 바꾸면 거절되는 요청이 없다.

### 계정 삭제 정리

로그인 계정은 이미 지워진 뒤라 정리가 실패해도 200으로 답한다. 같은 토큰으로 다시 부르면 정리만 다시 한다. 앱은 다시 부르지 않으므로 오류 로그 `account data purge incomplete`를 보고 사람이 처리한다. 이 로그에는 처리에 필요한 계정 번호가 남는다.

### user_settings

- 앱은 열을 하나씩 따로 저장한다. 저장하지 않은 열은 null이어야 하므로 기본값을 두지 않는다. 표시 방식에 기본값 `TEAM`을 두면 응원팀만 저장한 사용자의 `MASCOT`이 덮인다. `20260616_004`는 열과 제약이 이미 있으면 아무것도 바꾸지 않으므로 다시 돌려도 된다.
- `active_theme_id`는 `themes`를 참조하지 않는다. 앱의 테마 이름이 그 표에 없으면 저장이 거절되기 때문이다.
- **지금**: 두 앱은 404를 잡아 로그만 남기고 폰의 값으로 동작한다. 사용자에게 오류가 보이지 않는다.
- **적용 뒤**: 행이 없으면 아무것도 덮지 않는다. iOS는 폰의 응원팀·표시·테마를 올리고, Android는 다음에 바꿀 때 저장한다. 값이 있는 열만 폰에 반영하므로 빈 값으로 덮이지 않는다.
- **남는 위험**: 두 앱은 로그인 상태로 켤 때마다 서버 값을 폰에 반영한다. 저장이 실패했거나 로그아웃 중에 바꾼 응원팀은 다음 실행 때 서버의 옛 값으로 돌아간다. 폰 두 대의 응원팀이 다르면 먼저 저장된 쪽으로 맞춰진다.

## Risks

- 서버를 먼저 배포해도 이미 있는 표 12개의 RLS는 켜지지 않는다. 시작 로그의 경고가 없어지려면 마이그레이션을 적용해야 한다.
- 빈 DB에 마이그레이션을 먼저 돌리면 아직 없는 표 5개(`device_tokens`, `live_activity_tokens`, `team_subscription_tokens`, `user_checkin_daily`, `user_checkin_season`)는 건너뛴다. 이 표들은 서버가 만들면서 RLS를 켠다.
- `infra/staging/apply_migrations.sh`는 적용 기록 없이 모든 파일을 처음부터 돌린다. 운영에는 쓰지 않고 이 파일 하나만 적용한다.

## 운영 적용

연결 주소는 화면에 남기지 않고 `PROD_DB_URL`에 넣는다(`postgresql://`, 세션 풀러 5432).

1. 적용 전 확인. 12개 표의 `owner`가 백엔드 접속 역할과 같은지, `policies`가 0인지 본다.
   ```sql
   select c.relname, pg_get_userbyid(c.relowner) as owner, c.relrowsecurity as rls,
          c.relforcerowsecurity as forced,
          (select count(*) from pg_policy p where p.polrelid = c.oid) as policies
   from pg_class c
   where c.relnamespace = 'public'::regnamespace and c.relkind = 'r'
   order by c.relrowsecurity, c.relname;
   ```
2. 적용: `psql "$PROD_DB_URL" -v ON_ERROR_STOP=1 -f db/migrations/20270101_001_enable_rls_on_server_tables.sql`
3. 같은 조회로 12개 모두 `rls = t`인지 보고, 앱에서 경기 알림을 켜고 끄며 백엔드 로그에 `row-level security` 오류가 없는지 본다.
4. 되돌리기: `psql "$PROD_DB_URL" -v ON_ERROR_STOP=1 -f db/rollback/20270101_001_enable_rls_on_server_tables.sql`

`user_settings`는 따로 적용한다: `20270101_002_create_user_settings.sql`. 되돌리는 SQL은 표를 지우지 않고 이름만 바꿔 사용자 데이터를 남긴다.

백엔드 배포와 순서는 상관없다.
