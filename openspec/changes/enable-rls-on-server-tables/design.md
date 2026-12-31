## Context

```mermaid
flowchart LR
  apps["폰·워치 앱 4개"] -->|HTTPS| api["백엔드"]
  api -->|"표 소유자로 접속: RLS 영향 없음"| t["서버 전용 표 12개"]
  key["앱 안의 공개 키"] -->|"Supabase REST: RLS로 막힘"| t
  phones["폰 앱 2개"] -->|"로그인 토큰"| u["user_settings · user_theme_purchases (이미 RLS·정책 있음)"]
```

## Decisions

- **정책 없이 RLS만 켠다.** 앱이 이 표를 직접 쓰지 않으므로 허용할 대상이 없다.
- **FORCE는 쓰지 않는다.** 표 소유자인 백엔드가 그대로 동작해야 한다.
- **한 트랜잭션, 잠금 대기 3초.** 못 잡으면 12개 모두 취소된다.
- **권한(GRANT)은 회수하지 않는다.** 이번 범위가 아니다. anon의 TRUNCATE 권한은 RLS가 막지 못하지만 Supabase REST에는 TRUNCATE를 부르는 길이 없다.
- **빠따존 기록은 지우지 않고 계정 번호만 비운다.** 다른 삭제가 실패해도 돌도록 트랜잭션을 나눈다.

## Risks

- 서버가 새 표를 만들면 그 표는 다시 RLS 없이 생긴다. 이미 켠 표가 꺼지지는 않는다.
- 빈 DB에 마이그레이션을 먼저 돌리면 아직 없는 표 5개(`device_tokens`, `live_activity_tokens`, `team_subscription_tokens`, `user_checkin_daily`, `user_checkin_season`)는 건너뛴다. 서버를 한 번 띄운 뒤 이 파일을 다시 적용한다.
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

백엔드 배포와 순서는 상관없다.
