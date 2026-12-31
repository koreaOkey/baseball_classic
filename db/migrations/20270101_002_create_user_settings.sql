-- 초안: 운영에 없는 user_settings 표를 만든다. 운영 적용은 승인을 받고 한다.
-- 출시된 폰 앱 두 개가 로그인 사용자의 응원팀·워치 테마·팀 이름 표시를 이 표에 저장하고 읽는다.
--
-- 앱은 열을 하나씩 따로 저장한다(예: 응원팀만 담아 upsert). 그래서 저장하지 않은 열은 반드시 null 이어야 한다.
-- 기본값을 두면 앱이 그 값을 사용자의 선택으로 알고 폰 설정을 덮어쓴다.
-- 특히 team_display_name_style 에 기본값 'TEAM' 을 두지 않는다.
-- active_theme_id 는 앱 안의 테마 목록을 따르므로 themes 표를 참조하지 않는다(없는 테마여도 저장이 실패하지 않게).
-- 되돌리기: db/rollback/20270101_002_create_user_settings.sql

begin;

create table if not exists public.user_settings (
  user_id uuid primary key references auth.users(id) on delete cascade,
  active_theme_id text,
  selected_team text,
  team_display_name_style text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint user_settings_active_theme_id_chk check (char_length(active_theme_id) between 1 and 64),
  constraint user_settings_selected_team_chk check (
    selected_team in ('DOOSAN', 'LG', 'KIWOOM', 'SAMSUNG', 'LOTTE', 'SSG', 'KT', 'HANWHA', 'KIA', 'NC', 'NONE')
  ),
  constraint user_settings_team_display_name_style_chk check (team_display_name_style in ('TEAM', 'MASCOT'))
);

alter table public.user_settings enable row level security;

-- 로그인한 사용자만, 앱이 실제로 하는 읽기·추가·수정만 허용한다.
revoke all on public.user_settings from anon, authenticated;
grant select, insert, update on public.user_settings to authenticated;

drop policy if exists "user_read_own_settings" on public.user_settings;
create policy "user_read_own_settings" on public.user_settings
  for select to authenticated
  using ((select auth.uid()) = user_id);

drop policy if exists "user_insert_own_settings" on public.user_settings;
create policy "user_insert_own_settings" on public.user_settings
  for insert to authenticated
  with check ((select auth.uid()) = user_id);

drop policy if exists "user_update_own_settings" on public.user_settings;
create policy "user_update_own_settings" on public.user_settings
  for update to authenticated
  using ((select auth.uid()) = user_id)
  with check ((select auth.uid()) = user_id);

drop trigger if exists trg_user_settings_set_updated_at on public.user_settings;
create trigger trg_user_settings_set_updated_at
  before update on public.user_settings
  for each row execute function public.set_updated_at();

notify pgrst, 'reload schema';

commit;
