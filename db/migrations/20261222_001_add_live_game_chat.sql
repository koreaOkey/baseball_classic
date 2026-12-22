-- 담타존(경기 중 실시간 채팅) 테이블 5개. openspec/changes/add-live-game-chat
-- 전부 CREATE TABLE IF NOT EXISTS — 기존 테이블 무변경(additive only).
-- 백엔드 startup(create_all)은 이 테이블들을 만들지 않는다. 이 파일이 유일한 정의다.
-- 다섯 테이블 모두 RLS 를 켜고 정책을 두지 않는다: anon/authenticated 직접 접근 불가, 백엔드만 접근.

-- 1. chat_messages: 글 기록 (신고·권리 침해 대응용, 30일 보관)
create table if not exists public.chat_messages (
  id text primary key,
  game_id text not null,
  room_id text not null,
  team text not null default '',
  device_hash text not null,
  ip text,
  user_id uuid,
  nickname text not null,
  body text not null,
  kind text not null default 'text',
  rough boolean not null default false,
  hidden boolean not null default false,
  created_at timestamptz not null default now(),
  constraint chat_messages_kind_chk check (kind in ('text', 'quick'))
);

create index if not exists idx_chat_messages_created_at
  on public.chat_messages(created_at);
create index if not exists idx_chat_messages_game_created
  on public.chat_messages(game_id, created_at);
create index if not exists idx_chat_messages_device
  on public.chat_messages(device_hash);

alter table public.chat_messages enable row level security;

-- 2. chat_reports: 신고 (같은 기기가 같은 글을 두 번 신고할 수 없다)
create table if not exists public.chat_reports (
  id bigint generated always as identity primary key,
  message_id text not null,
  game_id text not null default '',
  reporter_hash text not null,
  reason text not null,
  status text not null default 'pending',
  created_at timestamptz not null default now(),
  constraint chat_reports_reason_chk
    check (reason in ('abuse', 'hate', 'sexual', 'spam', 'privacy', 'other')),
  constraint chat_reports_status_chk
    check (status in ('pending', 'auto_hidden', 'resolved', 'dismissed')),
  constraint uq_chat_reports_message_reporter unique (message_id, reporter_hash)
);

create index if not exists idx_chat_reports_status_created
  on public.chat_reports(status, created_at);

alter table public.chat_reports enable row level security;

-- 3. chat_bans: 기기·접속 주소 정지 (scope: game = 그 경기 동안, global = 만료 시각까지 모든 방)
create table if not exists public.chat_bans (
  id bigint generated always as identity primary key,
  device_hash text,
  ip text,
  scope text not null default 'global',
  game_id text,
  reason text not null default '',
  expires_at timestamptz,
  created_at timestamptz not null default now(),
  constraint chat_bans_scope_chk check (scope in ('game', 'global')),
  constraint chat_bans_target_chk check (device_hash is not null or ip is not null)
);

create index if not exists idx_chat_bans_device on public.chat_bans(device_hash);
create index if not exists idx_chat_bans_expires on public.chat_bans(expires_at);

alter table public.chat_bans enable row level security;

-- 4. chat_nicknames: 로그인 사용자의 고정 닉네임 (대소문자·공백을 무시하고 겹칠 수 없다)
create table if not exists public.chat_nicknames (
  user_id uuid primary key,
  nickname text not null,
  nickname_key text not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint uq_chat_nicknames_key unique (nickname_key)
);

alter table public.chat_nicknames enable row level security;

-- 5. chat_block_patterns: 차단 패턴 (정규식). 서버가 60초마다 다시 읽는다.
--   block       : 협박·성적·혐오 등 올리지 않는 글
--   selfharm    : 올리지 않고 상담전화 109 안내
--   rough       : 올리되 '욕 가리기'를 켠 사람에게 가려 보이는 거친 말
--   impersonate : 고정 닉네임으로 쓸 수 없는 이름
create table if not exists public.chat_block_patterns (
  id bigint generated always as identity primary key,
  pattern text not null,
  category text not null,
  enabled boolean not null default true,
  note text not null default '',
  created_at timestamptz not null default now(),
  constraint chat_block_patterns_category_chk
    check (category in ('block', 'selfharm', 'rough', 'impersonate')),
  constraint uq_chat_block_patterns unique (category, pattern)
);

alter table public.chat_block_patterns enable row level security;

-- 초기 패턴. 공백을 지우고 소문자로 바꾼 글에 대해 검사한다.
-- 링크·전화번호·다른 채팅방 유도는 서버 코드에서 따로 검사한다.
insert into public.chat_block_patterns (pattern, category, note) values
  ('살해', 'block', '협박'),
  ('죽이러간', 'block', '협박'),
  ('죽여버린다', 'block', '협박'),
  ('칼로찌', 'block', '협박'),
  ('찔러죽', 'block', '협박'),
  ('테러', 'block', '협박'),
  ('폭파', 'block', '협박'),
  ('염산', 'block', '협박'),
  ('집주소', 'block', '협박·신상'),
  ('신상털', 'block', '협박·신상'),
  ('가족(을|도)?죽', 'block', '협박'),
  ('섹스', 'block', '성적'),
  ('sex', 'block', '성적'),
  ('porn', 'block', '성적'),
  ('강간', 'block', '성적'),
  ('성폭행', 'block', '성적'),
  ('따먹', 'block', '성적'),
  ('야동', 'block', '성적'),
  ('몰카', 'block', '성적'),
  ('딸치', 'block', '성적'),
  ('젖꼭지', 'block', '성적'),
  ('전라디언', 'block', '혐오'),
  ('홍어(새끼|족|들)', 'block', '혐오'),
  ('개쌍도', 'block', '혐오'),
  ('쪽바리', 'block', '혐오'),
  ('짱깨', 'block', '혐오'),
  ('깜둥이', 'block', '혐오'),
  ('한남충', 'block', '혐오'),
  ('김치녀', 'block', '혐오'),
  ('된장녀', 'block', '혐오'),
  ('맘충', 'block', '혐오'),
  ('틀딱', 'block', '혐오'),
  ('자살', 'selfharm', ''),
  ('자해', 'selfharm', ''),
  ('죽고싶', 'selfharm', ''),
  ('목매', 'selfharm', ''),
  ('투신', 'selfharm', ''),
  ('극단적선택', 'selfharm', ''),
  ('뛰어내리고싶', 'selfharm', ''),
  ('씨발', 'rough', ''),
  ('시발', 'rough', ''),
  ('ㅅㅂ', 'rough', ''),
  ('ㅆㅂ', 'rough', ''),
  ('병신', 'rough', ''),
  ('ㅂㅅ', 'rough', ''),
  ('좆', 'rough', ''),
  ('존나', 'rough', ''),
  ('ㅈㄴ', 'rough', ''),
  ('지랄', 'rough', ''),
  ('ㅈㄹ', 'rough', ''),
  ('새끼', 'rough', ''),
  ('개같', 'rough', ''),
  ('꺼져', 'rough', ''),
  ('닥쳐', 'rough', ''),
  ('미친놈', 'rough', ''),
  ('미친년', 'rough', ''),
  ('fuck', 'rough', ''),
  ('운영자', 'impersonate', ''),
  ('관리자', 'impersonate', ''),
  ('admin', 'impersonate', ''),
  ('야구봄', 'impersonate', ''),
  ('공식', 'impersonate', ''),
  ('kbo', 'impersonate', ''),
  ('구단', 'impersonate', ''),
  ('두산|베어스|doosan', 'impersonate', '구단'),
  ('lg|엘지|트윈스', 'impersonate', '구단'),
  ('키움|히어로즈|kiwoom', 'impersonate', '구단'),
  ('삼성|라이온즈|samsung', 'impersonate', '구단'),
  ('롯데|자이언츠|lotte', 'impersonate', '구단'),
  ('ssg|랜더스', 'impersonate', '구단'),
  ('kt|위즈', 'impersonate', '구단'),
  ('한화|이글스|hanwha', 'impersonate', '구단'),
  ('kia|기아|타이거즈', 'impersonate', '구단'),
  ('nc|다이노스', 'impersonate', '구단')
on conflict (category, pattern) do nothing;
