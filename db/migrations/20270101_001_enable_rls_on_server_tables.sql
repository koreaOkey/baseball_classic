-- 서버만 쓰는 표 12개에 행 단위 접근 제한(RLS)을 켠다.
-- 이 표들은 서버 시작 때 create_all 이 만들었고, create_all 은 RLS 를 켜지 않는다.
-- 그래서 앱에 들어 있는 공개 키(anon)로 읽고 쓸 수 있는 상태였다.
--
-- 정책은 만들지 않는다. 정책이 없으면 anon·authenticated 는 한 줄도 읽거나 쓰지 못한다.
-- 백엔드는 표 소유자로 접속하므로 영향이 없다 (FORCE 는 쓰지 않는다).
-- 표 내용은 바꾸지 않는다. 여러 번 돌려도 결과가 같다.
-- 표가 없으면 그 표는 건너뛰고 NOTICE 를 남긴다. 나중에 create_all 이 만들면 RLS 가 꺼진 채이므로 다시 돌린다.
-- 되돌리기: db/rollback/20270101_001_enable_rls_on_server_tables.sql

begin;

-- 사용 중인 표를 오래 기다리며 막지 않는다. 3초 안에 못 잡으면 전부 취소되니 다시 돌리면 된다.
set local lock_timeout = '3s';

alter table if exists public.app_config enable row level security;
alter table if exists public.device_tokens enable row level security;
alter table if exists public.live_activity_tokens enable row level security;
alter table if exists public.live_view_sessions enable row level security;
alter table if exists public.team_manager enable row level security;
alter table if exists public.team_subscription_tokens enable row level security;
alter table if exists public.user_checkin_daily enable row level security;
alter table if exists public.user_checkin_season enable row level security;
alter table if exists public.venting_event enable row level security;
alter table if exists public.venting_regret_cache enable row level security;
alter table if exists public.venting_team_daily enable row level security;
alter table if exists public.venting_team_season enable row level security;

-- 20260810_001 을 적용한 DB(개발 DB)에만 있는 정책. 이 정책으로 직접 읽거나 쓰는 앱·도구가 없어 지운다.
do $$
declare
  item record;
begin
  for item in
    select * from (values
      ('team_manager', 'public_read_team_manager'),
      ('venting_regret_cache', 'public_read_venting_regret_cache'),
      ('venting_event', 'user_insert_own_venting_event'),
      ('venting_team_daily', 'public_read_venting_team_daily'),
      ('venting_team_season', 'public_read_venting_team_season')
    ) as v(table_name, policy_name)
  loop
    if to_regclass('public.' || item.table_name) is not null then
      execute format('drop policy if exists %I on public.%I', item.policy_name, item.table_name);
    end if;
  end loop;
end $$;

commit;
