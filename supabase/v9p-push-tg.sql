-- v9p: phone notifications (web push) and one-tap sign-in from Telegram.
-- Safe to run more than once.

-- Public settings the site may read (VAPID public key, Telegram bot id). Filled by scripts/tg_link.py.
create table if not exists public.app_config (
  key        text primary key,
  value      text not null,
  updated_at timestamptz not null default now()
);
alter table public.app_config enable row level security;
drop policy if exists app_config_read on public.app_config;
create policy app_config_read on public.app_config for select using (key in ('vapid_public', 'tg_bot_id'));
grant select on public.app_config to anon, authenticated;

-- Server-only values (the VAPID private key). No policies: only the service role can read or write.
create table if not exists public.app_secrets (
  key   text primary key,
  value text not null
);
alter table public.app_secrets enable row level security;
revoke all on public.app_secrets from anon, authenticated;

-- One row per phone/browser that allowed notifications.
create table if not exists public.push_subs (
  endpoint   text primary key,
  user_id    uuid not null references auth.users(id) on delete cascade,
  p256dh     text not null,
  auth       text not null,
  created_at timestamptz not null default now()
);
create index if not exists push_subs_user on public.push_subs(user_id);
alter table public.push_subs enable row level security;
drop policy if exists push_subs_own on public.push_subs;
create policy push_subs_own on public.push_subs for select using (user_id = auth.uid());
revoke insert, update, delete on public.push_subs from anon, authenticated;
grant select on public.push_subs to authenticated;

-- Save this browser's subscription for the signed-in user (a shared phone moves to whoever enabled it last).
create or replace function public.push_subscribe(p_endpoint text, p_p256dh text, p_auth text)
returns void language plpgsql security definer set search_path = public as $$
begin
  if auth.uid() is null then raise exception 'not signed in'; end if;
  if p_endpoint is null or p_endpoint !~ '^https://' or length(p_endpoint) > 1000 then raise exception 'bad endpoint'; end if;
  insert into public.push_subs(endpoint, user_id, p256dh, auth) values (p_endpoint, auth.uid(), p_p256dh, p_auth)
  on conflict (endpoint) do update set user_id = excluded.user_id, p256dh = excluded.p256dh, auth = excluded.auth, created_at = now();
end $$;

create or replace function public.push_unsubscribe(p_endpoint text)
returns void language sql security definer set search_path = public as $$
  delete from public.push_subs where endpoint = p_endpoint and user_id = auth.uid();
$$;

revoke all on function public.push_subscribe(text, text, text) from public, anon;
revoke all on function public.push_unsubscribe(text) from public, anon;
grant execute on function public.push_subscribe(text, text, text) to authenticated;
grant execute on function public.push_unsubscribe(text) to authenticated;

-- New tables here get no automatic grants: give the server (service role) access, nothing extra to visitors.
grant select, insert, update, delete on public.app_config, public.app_secrets, public.push_subs to service_role;
revoke truncate, trigger, references on public.app_config, public.app_secrets, public.push_subs from anon, authenticated;
notify pgrst, 'reload schema';
