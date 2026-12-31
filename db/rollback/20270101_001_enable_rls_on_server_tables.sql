-- 20270101_001_enable_rls_on_server_tables.sql 되돌리기.
-- 주의: 되돌리면 앱의 공개 키로 이 표들을 다시 읽고 쓸 수 있게 된다. 서버 장애의 원인으로 확인됐을 때만 쓴다.
-- 이 폴더는 apply_migrations.sh 가 읽지 않는다. 손으로만 돌린다.
-- 마이그레이션이 지운 정책(20260810_001 의 5개)은 되살리지 않는다. RLS 가 꺼지면 정책은 쓰이지 않는다.

begin;

set local lock_timeout = '3s';

alter table if exists public.app_config disable row level security;
alter table if exists public.device_tokens disable row level security;
alter table if exists public.live_activity_tokens disable row level security;
alter table if exists public.live_view_sessions disable row level security;
alter table if exists public.team_manager disable row level security;
alter table if exists public.team_subscription_tokens disable row level security;
alter table if exists public.user_checkin_daily disable row level security;
alter table if exists public.user_checkin_season disable row level security;
alter table if exists public.venting_event disable row level security;
alter table if exists public.venting_regret_cache disable row level security;
alter table if exists public.venting_team_daily disable row level security;
alter table if exists public.venting_team_season disable row level security;

commit;
