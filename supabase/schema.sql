-- Գնումների օրաթերթ — բաժանորդագրություն
-- Run once in Supabase: Dashboard -> SQL Editor -> New query -> paste -> Run.

create extension if not exists pgcrypto;

-- ---------- tables ----------
create table if not exists public.subscribers (
  id           uuid primary key references auth.users(id) on delete cascade,
  email        text not null,
  company      text not null default '',
  tin          text not null default '',          -- ՀՎՀՀ
  phone        text not null default '',
  categories   text[] not null default '{}',      -- ids from scripts/categories.py
  kinds        text[] not null default '{gnanshum,bac,achurd}',
  only_flagged boolean not null default false,    -- only notices with a discriminatory-spec flag
  plan         text not null default 'month',     -- month | year | consult
  status       text not null default 'trial',     -- trial | active | paused | expired
  trial_until  date not null default (current_date + 14),
  paid_until   date,
  unsub_token  uuid not null default gen_random_uuid(),
  created_at   timestamptz not null default now()
);

create table if not exists public.payments (
  id            bigint generated always as identity primary key,
  subscriber_id uuid not null references public.subscribers(id) on delete cascade,
  amount        integer not null,                 -- AMD
  months        integer not null,
  note          text not null default '',
  paid_at       timestamptz not null default now(),
  created_by    uuid default auth.uid()
);

create table if not exists public.sends (
  subscriber_id uuid not null references public.subscribers(id) on delete cascade,
  day           date not null,
  n             integer not null,
  sent_at       timestamptz not null default now(),
  primary key (subscriber_id, day)
);

create table if not exists public.admins (
  user_id uuid primary key references auth.users(id) on delete cascade
);

-- ---------- helpers ----------
create or replace function public.is_admin() returns boolean
language sql stable security definer set search_path = public as $$
  select exists (select 1 from public.admins where user_id = auth.uid());
$$;

-- new auth user -> subscriber row (fields come from signUp options.data)
create or replace function public.handle_new_user() returns trigger
language plpgsql security definer set search_path = public as $$
declare m jsonb := coalesce(new.raw_user_meta_data, '{}'::jsonb);
begin
  insert into public.subscribers (id, email, company, tin, phone, categories, kinds, plan)
  values (
    new.id, new.email,
    left(coalesce(m->>'company', ''), 200),
    left(coalesce(m->>'tin', ''), 20),
    left(coalesce(m->>'phone', ''), 40),
    coalesce(array(select jsonb_array_elements_text(m->'categories')), '{}'),
    coalesce(nullif(array(select jsonb_array_elements_text(m->'kinds')), '{}'), '{gnanshum,bac,achurd}'),
    case when m->>'plan' in ('year', 'consult') then m->>'plan' else 'month' end
  ) on conflict (id) do nothing;
  return new;
end $$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created after insert on auth.users
  for each row execute function public.handle_new_user();

-- ---------- row level security ----------
alter table public.subscribers enable row level security;
alter table public.payments    enable row level security;
alter table public.sends       enable row level security;
alter table public.admins      enable row level security;

drop policy if exists "own row or admin" on public.subscribers;
create policy "own row or admin" on public.subscribers
  for select using (id = auth.uid() or public.is_admin());

drop policy if exists "own payments or admin" on public.payments;
create policy "own payments or admin" on public.payments
  for select using (subscriber_id = auth.uid() or public.is_admin());

drop policy if exists "own sends or admin" on public.sends;
create policy "own sends or admin" on public.sends
  for select using (subscriber_id = auth.uid() or public.is_admin());

drop policy if exists "admins see admins" on public.admins;
create policy "admins see admins" on public.admins
  for select using (public.is_admin());

-- No direct insert/update/delete from the browser: changes go through the functions below.

-- ---------- functions the pages call ----------
-- subscriber edits own preferences
create or replace function public.update_my_prefs(
  p_company text, p_tin text, p_phone text, p_categories text[], p_kinds text[], p_only_flagged boolean)
returns void language plpgsql security definer set search_path = public as $$
begin
  if auth.uid() is null then raise exception 'not signed in'; end if;
  update public.subscribers set
    company = left(coalesce(p_company, ''), 200),
    tin = left(coalesce(p_tin, ''), 20),
    phone = left(coalesce(p_phone, ''), 40),
    categories = coalesce(p_categories, '{}'),
    kinds = coalesce(nullif(p_kinds, '{}'), '{gnanshum,bac,achurd}'),
    only_flagged = coalesce(p_only_flagged, false)
  where id = auth.uid();
end $$;

-- subscriber pauses / resumes e-mails
create or replace function public.set_my_paused(p_paused boolean)
returns void language plpgsql security definer set search_path = public as $$
begin
  update public.subscribers set status =
    case when p_paused then 'paused'
         when paid_until >= current_date then 'active'
         when trial_until >= current_date then 'trial'
         else 'expired' end
  where id = auth.uid();
end $$;

-- one-click unsubscribe from an e-mail link (no sign-in needed)
create or replace function public.unsubscribe(p_token uuid)
returns boolean language plpgsql security definer set search_path = public as $$
begin
  update public.subscribers set status = 'paused' where unsub_token = p_token;
  return found;
end $$;

-- admin confirms a bank transfer: extends paid_until by p_months
create or replace function public.admin_mark_paid(p_subscriber uuid, p_months integer, p_amount integer, p_note text)
returns date language plpgsql security definer set search_path = public as $$
declare new_until date;
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  update public.subscribers set
    paid_until = greatest(coalesce(paid_until, current_date), current_date) + make_interval(months => p_months),
    status = 'active'
  where id = p_subscriber
  returning paid_until into new_until;
  insert into public.payments (subscriber_id, amount, months, note) values (p_subscriber, p_amount, p_months, coalesce(p_note, ''));
  return new_until;
end $$;

-- admin changes status (e.g. extend trial, pause)
create or replace function public.admin_set_status(p_subscriber uuid, p_status text, p_trial_until date)
returns void language plpgsql security definer set search_path = public as $$
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  update public.subscribers set
    status = p_status,
    trial_until = coalesce(p_trial_until, trial_until)
  where id = p_subscriber;
end $$;

revoke all on function public.admin_mark_paid(uuid, integer, integer, text) from anon;
revoke all on function public.admin_set_status(uuid, text, date) from anon;
revoke all on function public.update_my_prefs(text, text, text, text[], text[], boolean) from anon;
revoke all on function public.set_my_paused(boolean) from anon;
grant execute on function public.unsubscribe(uuid) to anon, authenticated;


-- =====================================================================
-- v2: Telegram, partner watchlist, tracked notices, consultant clients
-- (safe to run again on an existing database)
-- =====================================================================
alter table public.subscribers add column if not exists telegram_chat_id bigint;
alter table public.subscribers add column if not exists tg_token uuid not null default gen_random_uuid();
alter table public.subscribers add column if not exists email_on boolean not null default true;
alter table public.subscribers add column if not exists partners text[] not null default '{}';   -- ՀՎՀՀ to watch in the blacklist

create table if not exists public.tracked (
  id            bigint generated always as identity primary key,
  subscriber_id uuid not null references public.subscribers(id) on delete cascade,
  code          text not null default '',
  subj          text not null default '',
  cust          text not null default '',
  dl            text not null default '',        -- 'YYYY-MM-DD HH:MM'
  url           text not null default '',
  reminded      boolean not null default false,
  created_at    timestamptz not null default now(),
  unique (subscriber_id, url)
);

create table if not exists public.clients (      -- consultant plan: client companies with their own categories
  id            bigint generated always as identity primary key,
  owner         uuid not null references public.subscribers(id) on delete cascade,
  company       text not null,
  tin           text not null default '',
  categories    text[] not null default '{}',
  kinds         text[] not null default '{gnanshum,bac,achurd}',
  created_at    timestamptz not null default now()
);

alter table public.tracked enable row level security;
alter table public.clients enable row level security;
drop policy if exists "own tracked or admin" on public.tracked;
create policy "own tracked or admin" on public.tracked for select using (subscriber_id = auth.uid() or public.is_admin());
drop policy if exists "own clients or admin" on public.clients;
create policy "own clients or admin" on public.clients for select using (owner = auth.uid() or public.is_admin());

create or replace function public.set_channels(p_email boolean)
returns void language plpgsql security definer set search_path = public as $$
begin
  update public.subscribers set email_on = coalesce(p_email, true) where id = auth.uid();
end $$;

create or replace function public.unlink_telegram()
returns void language plpgsql security definer set search_path = public as $$
begin
  update public.subscribers set telegram_chat_id = null, tg_token = gen_random_uuid() where id = auth.uid();
end $$;

create or replace function public.set_partners(p_tins text[])
returns void language plpgsql security definer set search_path = public as $$
begin
  update public.subscribers
     set partners = (select coalesce(array_agg(distinct t), '{}') from unnest(coalesce(p_tins, '{}')) t where t ~ '^\d{8}$')
   where id = auth.uid();
end $$;

create or replace function public.track_notice(p_code text, p_subj text, p_cust text, p_dl text, p_url text)
returns void language plpgsql security definer set search_path = public as $$
begin
  if auth.uid() is null then raise exception 'not signed in'; end if;
  if (select count(*) from public.tracked where subscriber_id = auth.uid()) >= 200 then raise exception 'too many tracked notices'; end if;
  insert into public.tracked (subscriber_id, code, subj, cust, dl, url)
  values (auth.uid(), left(coalesce(p_code,''),80), left(coalesce(p_subj,''),200), left(coalesce(p_cust,''),200), left(coalesce(p_dl,''),16), left(coalesce(p_url,''),500))
  on conflict (subscriber_id, url) do nothing;
end $$;

create or replace function public.untrack_notice(p_id bigint)
returns void language plpgsql security definer set search_path = public as $$
begin
  delete from public.tracked where id = p_id and subscriber_id = auth.uid();
end $$;

create or replace function public.upsert_client(p_id bigint, p_company text, p_tin text, p_categories text[], p_kinds text[])
returns bigint language plpgsql security definer set search_path = public as $$
declare v_id bigint;
begin
  if (select plan from public.subscribers where id = auth.uid()) <> 'consult' then raise exception 'consultant plan only'; end if;
  if p_id is null then
    if (select count(*) from public.clients where owner = auth.uid()) >= 15 then raise exception 'client limit reached'; end if;
    insert into public.clients (owner, company, tin, categories, kinds)
    values (auth.uid(), left(p_company,200), left(coalesce(p_tin,''),20), coalesce(p_categories,'{}'), coalesce(nullif(p_kinds,'{}'),'{gnanshum,bac,achurd}'))
    returning id into v_id;
  else
    update public.clients set company = left(p_company,200), tin = left(coalesce(p_tin,''),20),
      categories = coalesce(p_categories,'{}'), kinds = coalesce(nullif(p_kinds,'{}'),'{gnanshum,bac,achurd}')
    where id = p_id and owner = auth.uid() returning id into v_id;
  end if;
  return v_id;
end $$;

create or replace function public.delete_client(p_id bigint)
returns void language plpgsql security definer set search_path = public as $$
begin
  delete from public.clients where id = p_id and owner = auth.uid();
end $$;

-- admin can change a plan (e.g. move a subscriber to the consultant plan)
create or replace function public.admin_set_plan(p_subscriber uuid, p_plan text)
returns void language plpgsql security definer set search_path = public as $$
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  if p_plan not in ('month','year','consult') then raise exception 'bad plan'; end if;
  update public.subscribers set plan = p_plan where id = p_subscriber;
end $$;

revoke all on function public.set_channels(boolean) from anon;
revoke all on function public.unlink_telegram() from anon;
revoke all on function public.set_partners(text[]) from anon;
revoke all on function public.track_notice(text, text, text, text, text) from anon;
revoke all on function public.untrack_notice(bigint) from anon;
revoke all on function public.upsert_client(bigint, text, text, text[], text[]) from anon;
revoke all on function public.delete_client(bigint) from anon;
revoke all on function public.admin_set_plan(uuid, text) from anon;


-- =====================================================================
-- v3: notification language, contact form
-- =====================================================================
alter table public.subscribers add column if not exists lang text not null default 'hy';
do $$ begin
  alter table public.subscribers add constraint subscribers_lang_chk check (lang in ('hy','ru','en'));
exception when duplicate_object then null; end $$;

-- signUp now also passes the notification language
create or replace function public.handle_new_user() returns trigger
language plpgsql security definer set search_path = public as $$
declare m jsonb := coalesce(new.raw_user_meta_data, '{}'::jsonb);
begin
  insert into public.subscribers (id, email, company, tin, phone, categories, kinds, plan, lang)
  values (
    new.id, new.email,
    left(coalesce(m->>'company', ''), 200),
    left(coalesce(m->>'tin', ''), 20),
    left(coalesce(m->>'phone', ''), 40),
    coalesce(array(select jsonb_array_elements_text(m->'categories')), '{}'),
    coalesce(nullif(array(select jsonb_array_elements_text(m->'kinds')), '{}'), '{gnanshum,bac,achurd}'),
    case when m->>'plan' in ('year', 'consult') then m->>'plan' else 'month' end,
    case when m->>'lang' in ('ru', 'en') then m->>'lang' else 'hy' end
  ) on conflict (id) do nothing;
  return new;
end $$;

create or replace function public.set_lang(p_lang text)
returns void language plpgsql security definer set search_path = public as $$
begin
  if p_lang not in ('hy','ru','en') then raise exception 'bad lang'; end if;
  update public.subscribers set lang = p_lang where id = auth.uid();
end $$;
revoke all on function public.set_lang(text) from anon;

-- contact form (anyone can send; only admins can read)
create table if not exists public.contact_messages (
  id         bigserial primary key,
  created_at timestamptz not null default now(),
  name       text not null,
  email      text not null,
  company    text not null default '',
  topic      text not null default '',
  body       text not null,
  lang       text not null default 'hy',
  done       boolean not null default false
);
alter table public.contact_messages enable row level security;
drop policy if exists "admins read contact" on public.contact_messages;
create policy "admins read contact" on public.contact_messages for select using (public.is_admin());

create or replace function public.send_contact(p_name text, p_email text, p_company text, p_topic text, p_body text, p_lang text)
returns void language plpgsql security definer set search_path = public as $$
begin
  if length(trim(coalesce(p_name,''))) < 2 or p_email !~ '^[^@\s]+@[^@\s]+\.[^@\s]+$' or length(trim(coalesce(p_body,''))) < 5 then
    raise exception 'invalid';
  end if;
  -- simple flood guard: at most 5 messages per address per day, 200 overall per hour
  if (select count(*) from public.contact_messages where email = lower(trim(p_email)) and created_at > now() - interval '1 day') >= 5
     or (select count(*) from public.contact_messages where created_at > now() - interval '1 hour') >= 200 then
    raise exception 'too many';
  end if;
  insert into public.contact_messages (name, email, company, topic, body, lang)
  values (left(trim(p_name),120), lower(trim(p_email)), left(trim(coalesce(p_company,'')),200), left(coalesce(p_topic,''),40),
          left(trim(p_body),4000), case when p_lang in ('ru','en') then p_lang else 'hy' end);
end $$;
grant execute on function public.send_contact(text, text, text, text, text, text) to anon, authenticated;

create or replace function public.admin_contact_done(p_id bigint, p_done boolean)
returns void language plpgsql security definer set search_path = public as $$
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  update public.contact_messages set done = p_done where id = p_id;
end $$;
revoke all on function public.admin_contact_done(bigint, boolean) from anon;

-- ---------- make yourself admin (after you sign up on the site) ----------
-- insert into public.admins (user_id) select id from auth.users where email = 'YOUR@EMAIL';
