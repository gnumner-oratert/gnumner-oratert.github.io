-- v9v: supplier's name from the tax ID on contracts.html (Edge Function "tinname").
-- tin_cache: names already found (from our own checked accounts or the state register e-register.moj.am),
-- tin_lookups: one row per register lookup, for a daily limit per user. Service role only.

create table if not exists public.tin_cache (
  tin         text primary key check (tin ~ '^\d{8}$'),
  name        text not null default '',
  found       boolean not null default false,
  checked_at  timestamptz not null default now()
);
create table if not exists public.tin_lookups (
  id          bigint generated always as identity primary key,
  user_id     uuid not null,
  tin         text not null,
  created_at  timestamptz not null default now()
);
create index if not exists tin_lookups_user on public.tin_lookups (user_id, created_at);

alter table public.tin_cache enable row level security;
alter table public.tin_lookups enable row level security;
revoke all on public.tin_cache, public.tin_lookups from anon, authenticated;
grant select, insert, update, delete on public.tin_cache, public.tin_lookups to service_role;
