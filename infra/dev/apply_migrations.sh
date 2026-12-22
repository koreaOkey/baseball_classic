#!/bin/sh
# 개발 DB(맥미니 컨테이너)에 db/migrations/ 를 순서대로 적용한다. 맥미니의 ~/yagubom-dev 에서 돈다.
# 이미 적용한 파일은 dev_schema_migrations 표를 보고 건너뛴다.
# 대상은 compose 의 db 컨테이너로 고정이라 운영 DB 에는 닿지 않는다.
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/../.." && pwd)
cd "$SCRIPT_DIR"

if [ -n "${DATABASE_URL:-}${STAGING_POSTGRES_URL:-}${BASEHAPTIC_DATABASE_URL:-}" ]; then
  echo "이 스크립트는 외부 DB 주소를 받지 않습니다. 개발 DB 컨테이너에만 적용합니다." >&2
  exit 1
fi

psql_as() {
  role=$1
  shift
  docker compose --env-file dev.env -f compose.yml exec -T db \
    psql -U "$role" -h 127.0.0.1 -d postgres -v ON_ERROR_STOP=1 -q "$@"
}
psql_db() {
  psql_as postgres "$@"
}

# Supabase 에만 있는 auth 스키마 요소가 없으면 최소한으로 만든다 (있으면 그대로 둔다).
# auth 스키마는 postgres 역할 소유가 아니라서 이 부분만 관리자 역할로 실행한다.
psql_as supabase_admin <<'SQL'
set client_min_messages = warning;
create schema if not exists auth;
create table if not exists auth.users (id uuid primary key);
do $$
begin
  if not exists (
    select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
    where n.nspname = 'auth' and p.proname = 'uid'
  ) then
    create function auth.uid() returns uuid language sql stable
      as $f$ select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $f$;
  end if;
end $$;
grant usage on schema auth to postgres, anon, authenticated, service_role;
grant select, references on auth.users to postgres;
SQL

psql_db <<'SQL'
set client_min_messages = warning;
create table if not exists public.dev_schema_migrations (
  filename text primary key,
  applied_at timestamptz not null default now()
);
SQL

applied=0
skipped=0
for migration in "$ROOT"/db/migrations/*.sql; do
  name=$(basename "$migration")
  done_already=$(psql_db -At -c "select 1 from public.dev_schema_migrations where filename = '$name'")
  if [ "$done_already" = "1" ]; then
    skipped=$((skipped + 1))
    continue
  fi
  echo "Applying $name"
  psql_db < "$migration"
  psql_db -c "insert into public.dev_schema_migrations (filename) values ('$name')"
  applied=$((applied + 1))
done

echo "개발 DB 마이그레이션: 새로 적용 $applied, 건너뜀 $skipped"
