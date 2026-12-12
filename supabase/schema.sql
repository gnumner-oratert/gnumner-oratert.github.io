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
  trial_until  date not null default (current_date + 7),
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


-- =====================================================================
-- v4: tax ID check against e-register.moj.am, one trial per ՀՎՀՀ / phone / e-mail,
--     launch price for the first subscribers, consultant: client e-mail copies and partners
-- =====================================================================
alter table public.subscribers add column if not exists tin_status text not null default 'pending';   -- pending|ok|mismatch|notfound|manual
alter table public.subscribers add column if not exists registry_name text not null default '';       -- name in the state register
alter table public.subscribers add column if not exists tin_checked_at timestamptz;
alter table public.subscribers add column if not exists dup_of text not null default '';              -- why no trial: tin|phone|email
alter table public.subscribers add column if not exists launch boolean not null default false;        -- launch price for 12 months
alter table public.subscribers add column if not exists launch_until date;
alter table public.clients add column if not exists email text not null default '';
alter table public.clients add column if not exists send_copy boolean not null default false;         -- send the client their own alert
alter table public.clients add column if not exists partners text[] not null default '{}';

create or replace function public.norm_phone(p text) returns text language sql immutable as $$
  select right(regexp_replace(coalesce(p, ''), '\D', '', 'g'), 8)
$$;
create or replace function public.norm_email(p text) returns text language sql immutable as $$
  select case when split_part(lower(p), '@', 2) in ('gmail.com', 'googlemail.com')
              then replace(split_part(split_part(lower(p), '@', 1), '+', 1), '.', '') || '@gmail.com'
              else split_part(lower(p), '+', 1) || case when position('+' in lower(p)) > 0 then '@' || split_part(lower(p), '@', 2) else '' end
         end
$$;

create or replace function public.launch_seats_left() returns integer
language sql stable security definer set search_path = public as $$
  select greatest(0, 50 - (select count(*) from public.subscribers where launch))::int
$$;
grant execute on function public.launch_seats_left() to anon, authenticated;

create or replace function public.handle_new_user() returns trigger
language plpgsql security definer set search_path = public as $$
declare
  m jsonb := coalesce(new.raw_user_meta_data, '{}'::jsonb);
  v_tin text := left(regexp_replace(coalesce(m->>'tin', ''), '\D', '', 'g'), 20);
  v_phone text := left(coalesce(m->>'phone', ''), 40);
  v_dup text := '';
  v_launch boolean;
begin
  if v_tin <> '' and exists (select 1 from public.subscribers where tin = v_tin) then v_dup := 'tin';
  elsif length(public.norm_phone(v_phone)) = 8 and exists (select 1 from public.subscribers where public.norm_phone(phone) = public.norm_phone(v_phone)) then v_dup := 'phone';
  elsif exists (select 1 from public.subscribers where public.norm_email(email) = public.norm_email(new.email)) then v_dup := 'email';
  end if;
  v_launch := v_dup = '' and (select count(*) from public.subscribers where launch) < 50;
  insert into public.subscribers (id, email, company, tin, phone, categories, kinds, plan, lang, dup_of, trial_until, launch, launch_until)
  values (
    new.id, new.email,
    left(coalesce(m->>'company', ''), 200), v_tin, v_phone,
    coalesce(array(select jsonb_array_elements_text(m->'categories')), '{}'),
    coalesce(nullif(array(select jsonb_array_elements_text(m->'kinds')), '{}'), '{gnanshum,bac,achurd}'),
    case when m->>'plan' in ('year', 'consult') then m->>'plan' else 'month' end,
    case when m->>'lang' in ('ru', 'en') then m->>'lang' else 'hy' end,
    v_dup,
    case when v_dup = '' then current_date + 7 else current_date - 1 end,   -- a repeat sign-up gets no free trial
    v_launch,
    case when v_launch then current_date + 365 end
  ) on conflict (id) do nothing;
  return new;
end $$;

-- a changed ՀՎՀՀ is checked again
create or replace function public.update_my_prefs(
  p_company text, p_tin text, p_phone text, p_categories text[], p_kinds text[], p_only_flagged boolean)
returns void language plpgsql security definer set search_path = public as $$
declare v_tin text := left(regexp_replace(coalesce(p_tin, ''), '\D', '', 'g'), 20);
begin
  if auth.uid() is null then raise exception 'not signed in'; end if;
  if length(public.norm_phone(p_phone)) < 8 then raise exception 'phone required'; end if;
  update public.subscribers set
    company = left(coalesce(p_company, ''), 200),
    tin_status = case when tin <> v_tin then 'pending' else tin_status end,
    tin = v_tin,
    phone = left(coalesce(p_phone, ''), 40),
    categories = coalesce(p_categories, '{}'),
    kinds = coalesce(nullif(p_kinds, '{}'), '{gnanshum,bac,achurd}'),
    only_flagged = coalesce(p_only_flagged, false)
  where id = auth.uid();
end $$;

create or replace function public.admin_set_tin_status(p_subscriber uuid, p_status text)
returns void language plpgsql security definer set search_path = public as $$
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  if p_status not in ('pending','ok','mismatch','notfound','manual') then raise exception 'bad status'; end if;
  update public.subscribers set tin_status = p_status, tin_checked_at = now() where id = p_subscriber;
end $$;

-- admin can grant a trial to a repeat sign-up (e.g. a new branch of the same group)
create or replace function public.admin_grant_trial(p_subscriber uuid, p_days integer)
returns void language plpgsql security definer set search_path = public as $$
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  update public.subscribers set trial_until = current_date + greatest(1, least(p_days, 60)), dup_of = '', status = 'trial'
  where id = p_subscriber;
end $$;

drop function if exists public.upsert_client(bigint, text, text, text[], text[]);
create or replace function public.upsert_client(p_id bigint, p_company text, p_tin text, p_categories text[], p_kinds text[],
                                                p_email text default '', p_send_copy boolean default false, p_partners text[] default '{}')
returns bigint language plpgsql security definer set search_path = public as $$
declare v_id bigint;
begin
  if (select plan from public.subscribers where id = auth.uid()) <> 'consult' then raise exception 'consultant plan only'; end if;
  if coalesce(p_send_copy, false) and coalesce(p_email, '') !~ '^[^@\s]+@[^@\s]+\.[^@\s]+$' then raise exception 'client email required'; end if;
  if p_id is null then
    if (select count(*) from public.clients where owner = auth.uid()) >= 15 then raise exception 'client limit reached'; end if;
    insert into public.clients (owner, company, tin, categories, kinds, email, send_copy, partners)
    values (auth.uid(), left(p_company,200), left(coalesce(p_tin,''),20), coalesce(p_categories,'{}'),
            coalesce(nullif(p_kinds,'{}'),'{gnanshum,bac,achurd}'), left(lower(coalesce(p_email,'')),200), coalesce(p_send_copy,false),
            coalesce((select array_agg(x) from unnest(p_partners) x where x ~ '^\d{8}$'), '{}'))
    returning id into v_id;
  else
    update public.clients set company = left(p_company,200), tin = left(coalesce(p_tin,''),20),
      categories = coalesce(p_categories,'{}'), kinds = coalesce(nullif(p_kinds,'{}'),'{gnanshum,bac,achurd}'),
      email = left(lower(coalesce(p_email,'')),200), send_copy = coalesce(p_send_copy,false),
      partners = coalesce((select array_agg(x) from unnest(p_partners) x where x ~ '^\d{8}$'), '{}')
    where id = p_id and owner = auth.uid() returning id into v_id;
  end if;
  return v_id;
end $$;

revoke all on function public.admin_set_tin_status(uuid, text) from anon;
revoke all on function public.admin_grant_trial(uuid, integer) from anon;
revoke all on function public.upsert_client(bigint, text, text, text[], text[], text, boolean, text[]) from anon;

-- =====================================================================
-- v5: weekly recap, admin notice on new sign-ups, "Monitoring" plans (flagged notices only)

alter table public.subscribers add column if not exists weekly_on boolean not null default true;   -- Sunday recap
alter table public.subscribers add column if not exists weekly_sent date;
alter table public.subscribers add column if not exists cc text[] not null default '{}';            -- watch_org: extra recipients
-- existing rows count as already announced to the admin; new sign-ups start as false
alter table public.subscribers add column if not exists admin_notified boolean not null default true;
alter table public.subscribers alter column admin_notified set default false;

-- plans: month | year | consult | watch (person) | watch_org (organisation, up to 5 e-mails)
create or replace function public.is_watch(p_plan text) returns boolean language sql immutable as $$
  select coalesce(p_plan, '') in ('watch', 'watch_org') $$;

-- flagged notices archive (written by notify.py with the service key, read by active subscribers)
create table if not exists public.flagged (
  key      text primary key,              -- kind:code
  day      date not null,
  kind     text not null default '',
  code     text not null default '',
  subj     text not null default '',
  subj_ru  text not null default '',
  subj_en  text not null default '',
  cust     text not null default '',
  dl       text not null default '',
  url      text not null default '',
  v        text not null default '',      -- risk | warn
  note     text not null default '',
  note_ru  text not null default '',
  note_en  text not null default '',
  cats     text[] not null default '{}',
  created_at timestamptz not null default now()
);
create index if not exists flagged_day on public.flagged (day desc);
alter table public.flagged enable row level security;

create or replace function public.is_active_subscriber() returns boolean
language sql stable security definer set search_path = public as $$
  select public.is_admin() or exists (select 1 from public.subscribers s where s.id = auth.uid()
    and (s.paid_until >= current_date or (s.paid_until is null and s.trial_until >= current_date and s.tin_status <> 'notfound')))
$$;
drop policy if exists "active subscribers read flagged" on public.flagged;
create policy "active subscribers read flagged" on public.flagged for select using (public.is_active_subscriber());
grant select on public.flagged to authenticated;
grant all on public.flagged to service_role;

-- launch seats: 50 for the main plans and 50 more for the Monitoring plans
create or replace function public.launch_seats_left() returns integer
language sql stable security definer set search_path = public as $$
  select greatest(0, 50 - (select count(*) from public.subscribers where launch and not public.is_watch(plan)))::int $$;
create or replace function public.launch_seats_left_watch() returns integer
language sql stable security definer set search_path = public as $$
  select greatest(0, 50 - (select count(*) from public.subscribers where launch and public.is_watch(plan)))::int $$;
grant execute on function public.launch_seats_left() to anon, authenticated;
grant execute on function public.launch_seats_left_watch() to anon, authenticated;

create or replace function public.handle_new_user() returns trigger
language plpgsql security definer set search_path = public as $$
declare
  m jsonb := coalesce(new.raw_user_meta_data, '{}'::jsonb);
  v_tin text := left(regexp_replace(coalesce(m->>'tin', ''), '\D', '', 'g'), 20);
  v_phone text := left(coalesce(m->>'phone', ''), 40);
  v_plan text := case when m->>'plan' in ('year', 'consult', 'watch', 'watch_org') then m->>'plan' else 'month' end;
  v_dup text := '';
  v_launch boolean;
begin
  if v_tin <> '' and exists (select 1 from public.subscribers where tin = v_tin) then v_dup := 'tin';
  elsif length(public.norm_phone(v_phone)) = 8 and exists (select 1 from public.subscribers where public.norm_phone(phone) = public.norm_phone(v_phone)) then v_dup := 'phone';
  elsif exists (select 1 from public.subscribers where public.norm_email(email) = public.norm_email(new.email)) then v_dup := 'email';
  end if;
  v_launch := v_dup = '' and (select count(*) from public.subscribers where launch and public.is_watch(plan) = public.is_watch(v_plan)) < 50;
  insert into public.subscribers (id, email, company, tin, tin_status, phone, categories, kinds, plan, lang, dup_of, trial_until, launch, launch_until)
  values (
    new.id, new.email,
    left(coalesce(m->>'company', ''), 200), v_tin,
    case when v_tin = '' then 'none' else 'pending' end,       -- Monitoring plans may sign up without a ՀՎՀՀ
    v_phone,
    coalesce(array(select jsonb_array_elements_text(m->'categories')), '{}'),
    coalesce(nullif(array(select jsonb_array_elements_text(m->'kinds')), '{}'), '{gnanshum,bac,achurd}'),
    v_plan,
    case when m->>'lang' in ('ru', 'en') then m->>'lang' else 'hy' end,
    v_dup,
    case when v_dup = '' then current_date + 7 else current_date - 1 end,   -- a repeat sign-up gets no free trial
    v_launch,
    case when v_launch then current_date + 365 end
  ) on conflict (id) do nothing;
  return new;
end $$;

create or replace function public.update_my_prefs(
  p_company text, p_tin text, p_phone text, p_categories text[], p_kinds text[], p_only_flagged boolean)
returns void language plpgsql security definer set search_path = public as $$
declare v_tin text := left(regexp_replace(coalesce(p_tin, ''), '\D', '', 'g'), 20);
begin
  if auth.uid() is null then raise exception 'not signed in'; end if;
  if length(public.norm_phone(p_phone)) < 8 then raise exception 'phone required'; end if;
  update public.subscribers set
    company = left(coalesce(p_company, ''), 200),
    tin_status = case when v_tin = '' then 'none' when tin <> v_tin then 'pending' else tin_status end,
    tin = v_tin,
    phone = left(coalesce(p_phone, ''), 40),
    categories = coalesce(p_categories, '{}'),
    kinds = coalesce(nullif(p_kinds, '{}'), '{gnanshum,bac,achurd}'),
    only_flagged = coalesce(p_only_flagged, false)
  where id = auth.uid();
end $$;

create or replace function public.admin_set_plan(p_subscriber uuid, p_plan text)
returns void language plpgsql security definer set search_path = public as $$
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  if p_plan not in ('month','year','consult','watch','watch_org') then raise exception 'bad plan'; end if;
  update public.subscribers set plan = p_plan where id = p_subscriber;
end $$;

create or replace function public.admin_set_tin_status(p_subscriber uuid, p_status text)
returns void language plpgsql security definer set search_path = public as $$
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  if p_status not in ('pending','ok','mismatch','notfound','manual','none') then raise exception 'bad status'; end if;
  update public.subscribers set tin_status = p_status, tin_checked_at = now() where id = p_subscriber;
end $$;

create or replace function public.set_weekly(p_on boolean)
returns void language sql security definer set search_path = public as $$
  update public.subscribers set weekly_on = coalesce(p_on, true) where id = auth.uid() $$;

-- organisation Monitoring plan: up to 5 more e-mail addresses
create or replace function public.set_cc(p_emails text[])
returns integer language plpgsql security definer set search_path = public as $$
declare v text[];
begin
  if (select plan from public.subscribers where id = auth.uid()) <> 'watch_org' then raise exception 'organisation plan only'; end if;
  v := coalesce((select array_agg(distinct lower(trim(x))) from unnest(p_emails) x where trim(x) ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$'), '{}');
  if cardinality(v) > 5 then raise exception 'limit 5 addresses'; end if;
  update public.subscribers set cc = v where id = auth.uid();
  return cardinality(v);
end $$;

revoke all on function public.set_weekly(boolean) from anon;
revoke all on function public.set_cc(text[]) from anon;
revoke all on function public.admin_set_plan(uuid, text) from anon;
revoke all on function public.admin_set_tin_status(uuid, text) from anon;

-- ---------- table privileges (needed when "Grant API access to new tables automatically" is off) ----------
grant usage on schema public to anon, authenticated, service_role;
grant select on public.subscribers, public.payments, public.sends, public.tracked, public.clients, public.contact_messages, public.admins, public.flagged to authenticated;
grant all on all tables in schema public to service_role;
grant usage, select on all sequences in schema public to service_role;

-- ---------- make yourself admin (after you sign up on the site) ----------
-- insert into public.admins (user_id) select id from auth.users where email = 'YOUR@EMAIL';
-- =====================================================================
-- v6: notice details page + "ask the notice" (AI answers from the notice text)
create table if not exists public.notices (
  key        text primary key,            -- kind:code (or kind:url)
  day        date not null,
  kind       text not null default '',
  code       text not null default '',
  subj       text not null default '',
  cust       text not null default '',
  dl         text not null default '',
  url        text not null default '',
  price      bigint,
  v          text not null default '',
  note       text not null default '',
  sum        text not null default '',
  req        text[] not null default '{}',
  docs       text[] not null default '{}',
  traps      text[] not null default '{}',
  tr         jsonb not null default '{}',
  hint       jsonb,
  body       text not null default '',    -- invitation/specification text the assistant answers from
  created_at timestamptz not null default now()
);
create index if not exists notices_day on public.notices (day desc);
alter table public.notices enable row level security;
drop policy if exists "active subscribers read notices" on public.notices;
create policy "active subscribers read notices" on public.notices for select using (public.is_active_subscriber());
grant select on public.notices to authenticated;
grant all on public.notices to service_role;

create table if not exists public.ask_log (
  id         bigserial primary key,
  user_id    uuid not null,
  key        text not null default '',
  q          text not null default '',
  a          text not null default '',
  tokens     integer not null default 0,
  created_at timestamptz not null default now()
);
create index if not exists ask_log_user on public.ask_log (user_id, created_at desc);
alter table public.ask_log enable row level security;
drop policy if exists "own questions" on public.ask_log;
create policy "own questions" on public.ask_log for select using (user_id = auth.uid() or public.is_admin());
grant select on public.ask_log to authenticated;
grant all on public.ask_log to service_role;
grant usage, select on sequence public.ask_log_id_seq to service_role;

-- v7: one reminder per access end date (scripts/expiry.py, the day before the trial or paid period ends)
alter table public.subscribers add column if not exists expiry_notified date;


-- v8: yearly Monitoring plans (watch_y, watch_org_y)
create or replace function public.is_watch(p_plan text) returns boolean language sql immutable as $$
  select coalesce(p_plan, '') in ('watch', 'watch_org', 'watch_y', 'watch_org_y') $$;

create or replace function public.handle_new_user() returns trigger
language plpgsql security definer set search_path = public as $$
declare
  m jsonb := coalesce(new.raw_user_meta_data, '{}'::jsonb);
  v_tin text := left(regexp_replace(coalesce(m->>'tin', ''), '\D', '', 'g'), 20);
  v_phone text := left(coalesce(m->>'phone', ''), 40);
  v_plan text := case when m->>'plan' in ('year', 'consult', 'watch', 'watch_org', 'watch_y', 'watch_org_y') then m->>'plan' else 'month' end;
  v_dup text := '';
  v_launch boolean;
begin
  if v_tin <> '' and exists (select 1 from public.subscribers where tin = v_tin) then v_dup := 'tin';
  elsif length(public.norm_phone(v_phone)) = 8 and exists (select 1 from public.subscribers where public.norm_phone(phone) = public.norm_phone(v_phone)) then v_dup := 'phone';
  elsif exists (select 1 from public.subscribers where public.norm_email(email) = public.norm_email(new.email)) then v_dup := 'email';
  end if;
  v_launch := v_dup = '' and (select count(*) from public.subscribers where launch and public.is_watch(plan) = public.is_watch(v_plan)) < 50;
  insert into public.subscribers (id, email, company, tin, tin_status, phone, categories, kinds, plan, lang, dup_of, trial_until, launch, launch_until)
  values (
    new.id, new.email,
    left(coalesce(m->>'company', ''), 200), v_tin,
    case when v_tin = '' then 'none' else 'pending' end,       -- Monitoring plans may sign up without a ՀՎՀՀ
    v_phone,
    coalesce(array(select jsonb_array_elements_text(m->'categories')), '{}'),
    coalesce(nullif(array(select jsonb_array_elements_text(m->'kinds')), '{}'), '{gnanshum,bac,achurd}'),
    v_plan,
    case when m->>'lang' in ('ru', 'en') then m->>'lang' else 'hy' end,
    v_dup,
    case when v_dup = '' then current_date + 7 else current_date - 1 end,   -- a repeat sign-up gets no free trial
    v_launch,
    case when v_launch then current_date + 365 end
  ) on conflict (id) do nothing;
  return new;
end $$;

create or replace function public.admin_set_plan(p_subscriber uuid, p_plan text)
returns void language plpgsql security definer set search_path = public as $$
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  if p_plan not in ('month','year','consult','watch','watch_org','watch_y','watch_org_y') then raise exception 'bad plan'; end if;
  update public.subscribers set plan = p_plan where id = p_subscriber;
end $$;

create or replace function public.set_cc(p_emails text[])
returns integer language plpgsql security definer set search_path = public as $$
declare v text[];
begin
  if (select plan from public.subscribers where id = auth.uid()) not in ('watch_org', 'watch_org_y') then raise exception 'organisation plan only'; end if;
  v := coalesce((select array_agg(distinct lower(trim(x))) from unnest(p_emails) x where trim(x) ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$'), '{}');
  if cardinality(v) > 5 then raise exception 'limit 5 addresses'; end if;
  update public.subscribers set cc = v where id = auth.uid();
  return cardinality(v);
end $$;
revoke all on function public.admin_set_plan(uuid, text) from anon;
revoke all on function public.set_cc(text[]) from anon;

-- v9: yearly consultant plan (consult_y); patches the live functions in place
do $do$
declare d text;
begin
  d := pg_get_functiondef('public.upsert_client(bigint,text,text,text[],text[],text,boolean,text[])'::regprocedure);
  if position('consult_y' in d) = 0 then execute replace(d, $q$<> 'consult'$q$, $q$not in ('consult', 'consult_y')$q$); end if;
  d := pg_get_functiondef('public.handle_new_user()'::regprocedure);
  if position('consult_y' in d) = 0 then execute replace(d, $q$'watch_org_y')$q$, $q$'watch_org_y', 'consult_y')$q$); end if;
  d := pg_get_functiondef('public.admin_set_plan(uuid,text)'::regprocedure);
  if position('consult_y' in d) = 0 then execute replace(d, $q$'watch_org_y')$q$, $q$'watch_org_y','consult_y')$q$); end if;
end $do$;

-- v10: which notices each subscriber already got that day, so a later run sends only new ones
alter table public.sends add column if not exists keys text[] not null default '{}';

-- v11: site assistant chat log (Edge Function "chat"); admins can read it
create table if not exists public.chat_log (
  id         bigint generated always as identity primary key,
  created_at timestamptz not null default now(),
  who        text not null,          -- hashed visitor IP, for the daily limit
  lang       text not null default 'hy',
  page       text not null default '',
  q          text not null,
  a          text not null default '',
  contact    boolean not null default false,   -- the assistant did not know and showed the e-mail
  tokens     integer not null default 0
);
create index if not exists chat_log_who_idx on public.chat_log (who, created_at);
alter table public.chat_log enable row level security;
drop policy if exists "admins read chat" on public.chat_log;
create policy "admins read chat" on public.chat_log for select to authenticated using (public.is_admin());
grant select on public.chat_log to authenticated;
grant select, insert on public.chat_log to service_role;

-- v12: admins get an e-mail/Telegram note for each Contact page message (scripts/contact_notify.py)
alter table public.contact_messages add column if not exists notified boolean not null default false;
grant select, update on public.contact_messages to service_role;

-- v13: one account per phone number and ՀՎՀՀ; individuals may sign up without a ՀՎՀՀ
create or replace function public.signup_taken(p_phone text, p_tin text) returns text
language sql stable security definer set search_path = public as $$
  select case
    when length(regexp_replace(coalesce(p_tin, ''), '\D', '', 'g')) = 8
         and exists (select 1 from public.subscribers where tin = regexp_replace(p_tin, '\D', '', 'g')) then 'tin'
    when length(public.norm_phone(coalesce(p_phone, ''))) = 8
         and exists (select 1 from public.subscribers where public.norm_phone(phone) = public.norm_phone(p_phone)) then 'phone'
    else '' end
$$;
grant execute on function public.signup_taken(text, text) to anon, authenticated;
do $$
declare d text;
begin
  d := pg_get_functiondef('public.handle_new_user()'::regprocedure);
  if position('already used' in d) = 0 then
    d := replace(d, '  v_launch := v_dup = ''''',
      '  if v_dup in (''tin'', ''phone'') then raise exception ''phone or tax id already used''; end if;' || chr(10) || '  v_launch := v_dup = ''''');
    execute d;
  end if;
end $$;
select position('already used' in pg_get_functiondef('public.handle_new_user()'::regprocedure)) > 0 as patched,
       public.signup_taken('', '') as empty_check;

-- =====================================================================
-- v14: full name is mandatory at sign-up (contact person for a company)
-- =====================================================================
alter table public.subscribers add column if not exists full_name text not null default '';
create or replace function public.set_subscriber_name() returns trigger
language plpgsql security definer set search_path = public as $$
declare v text := left(regexp_replace(trim(coalesce(new.raw_user_meta_data->>'full_name', '')), '\s+', ' ', 'g'), 120);
begin
  if v <> '' then   -- runs after on_auth_user_created (trigger names fire in alphabetical order)
    update public.subscribers
       set full_name = v, company = case when coalesce(company, '') = '' then v else company end
     where id = new.id;
  end if;
  return new;
end $$;
drop trigger if exists on_auth_user_created_name on auth.users;
create trigger on_auth_user_created_name after insert on auth.users
  for each row execute function public.set_subscriber_name();

-- =====================================================================
-- v15: hardening. Anonymous visitors may call only the public functions
-- (sign-up check, contact form, unsubscribe, seat counters, is_admin/is_active_subscriber which return false for them).
-- =====================================================================
do $$ declare r record; begin
  for r in select p.oid::regprocedure as sig from pg_proc p join pg_namespace n on n.oid = p.pronamespace
           where n.nspname = 'public' and p.proname in (
             'admin_contact_done','admin_grant_trial','admin_mark_paid','admin_set_plan','admin_set_status','admin_set_tin_status',
             'set_my_paused','set_channels','unlink_telegram','set_weekly','set_lang','set_partners','track_notice','untrack_notice',
             'delete_client','update_my_prefs','set_cc','upsert_client')
  loop
    execute format('revoke execute on function %s from public, anon', r.sig);
    execute format('grant execute on function %s to authenticated, service_role', r.sig);
  end loop;
end $$;
alter function public.norm_phone(text) set search_path = public;
alter function public.norm_email(text) set search_path = public;
alter function public.is_watch(text) set search_path = public;

-- ========== v16: instant admin alert on a new sign-up ==========
-- A new subscribers row asks GitHub to run telegram.yml right away (new_signups.py sends the e-mail/Telegram
-- message), instead of waiting for the next scheduled run (GitHub runs it roughly hourly).
-- The GitHub token lives in Supabase Vault under the name 'github_dispatch_token' (fine-grained token,
-- this repository only, Actions: read and write). Without the secret the trigger does nothing.
-- pg_net sends the request after the transaction commits and never blocks or fails a sign-up.
create extension if not exists pg_net with schema extensions;

create or replace function public.dispatch_signup_alert() returns trigger
language plpgsql security definer set search_path = public, extensions as $$
declare tok text;
begin
  select decrypted_secret into tok from vault.decrypted_secrets where name = 'github_dispatch_token' limit 1;
  if coalesce(tok, '') <> '' then
    perform net.http_post(
      url := 'https://api.github.com/repos/gnumner-oratert/gnumner-oratert.github.io/actions/workflows/telegram.yml/dispatches',
      body := jsonb_build_object('ref', 'main'),
      headers := jsonb_build_object('Authorization', 'Bearer ' || tok, 'Accept', 'application/vnd.github+json',
                                    'X-GitHub-Api-Version', '2022-11-28', 'User-Agent', 'gnumnerai-supabase',
                                    'Content-Type', 'application/json'),
      timeout_milliseconds := 5000);
  end if;
  return new;
exception when others then
  return new;   -- an alert problem must never stop a sign-up
end $$;
revoke all on function public.dispatch_signup_alert() from public, anon, authenticated;

drop trigger if exists on_subscriber_created_alert on public.subscribers;
create trigger on_subscriber_created_alert after insert on public.subscribers
  for each row execute function public.dispatch_signup_alert();

-- ========== v17: «Խորհրդատու» up to 6 clients, new «Խորհրդատու PRO» (consult_pro / consult_pro_y) up to 15 ==========
-- subscribers.client_limit overrides the plan's limit for one account (e.g. accounts that signed up when the limit was 15).
alter table public.subscribers add column if not exists client_limit integer;

create or replace function public.client_limit(p_id uuid) returns integer
language sql stable security definer set search_path = public as $$
  select coalesce(client_limit, case when plan in ('consult_pro', 'consult_pro_y') then 15
                                     when plan in ('consult', 'consult_y') then 6 else 0 end)
  from public.subscribers where id = p_id
$$;
revoke all on function public.client_limit(uuid) from public, anon;
grant execute on function public.client_limit(uuid) to authenticated, service_role;

do $do$
declare d text;
begin
  d := pg_get_functiondef('public.upsert_client(bigint,text,text,text[],text[],text,boolean,text[])'::regprocedure);
  if position('consult_pro' in d) = 0 then
    d := replace(d, $q$not in ('consult', 'consult_y')$q$, $q$not in ('consult', 'consult_y', 'consult_pro', 'consult_pro_y')$q$);
    d := replace(d, $q$>= 15 then raise exception 'client limit reached'$q$, $q$>= public.client_limit(auth.uid()) then raise exception 'client limit reached'$q$);
    execute d;
  end if;
  d := pg_get_functiondef('public.handle_new_user()'::regprocedure);
  if position('consult_pro' in d) = 0 then execute replace(d, $q$'watch_org_y', 'consult_y')$q$, $q$'watch_org_y', 'consult_y', 'consult_pro', 'consult_pro_y')$q$); end if;
  d := pg_get_functiondef('public.admin_set_plan(uuid,text)'::regprocedure);
  if position('consult_pro' in d) = 0 then execute replace(d, $q$'watch_org_y','consult_y')$q$, $q$'watch_org_y','consult_y','consult_pro','consult_pro_y')$q$); end if;
end $do$;

-- the owner's test consultant account keeps the old 15-client limit
update public.subscribers set client_limit = 15 where email = 'smbatyan.gevorg15@gmail.com' and client_limit is null;

-- =====================================================================
-- v9k: follow a competitor (alerts when a followed bidder takes part in an e-auction)
create table if not exists public.follows (
  subscriber_id uuid not null references public.subscribers(id) on delete cascade,
  sid           text not null check (sid ~ '^[0-9a-f]{10}$'),   -- competitor id from the competitor history page
  name          text not null default '',
  seen          text[] not null default '{}',                     -- lot keys already reported (last 30 days)
  created_at    timestamptz not null default now(),
  primary key (subscriber_id, sid)
);
alter table public.follows enable row level security;
drop policy if exists "own follows or admin" on public.follows;
create policy "own follows or admin" on public.follows for select using (subscriber_id = auth.uid() or public.is_admin());
grant select on public.follows to authenticated;
grant select, insert, update, delete on public.follows to service_role;   -- the daily job reads follows and stores reported lots

create or replace function public.follow_sup(p_sid text, p_name text)
returns void language plpgsql security definer set search_path = public as $$
begin
  if auth.uid() is null then raise exception 'not signed in'; end if;
  if not exists (select 1 from public.subscribers where id = auth.uid()) then raise exception 'no subscription'; end if;
  if (select count(*) from public.follows where subscriber_id = auth.uid()) >= 30 then raise exception 'too many follows'; end if;
  insert into public.follows (subscriber_id, sid, name) values (auth.uid(), p_sid, left(coalesce(p_name, ''), 120))
  on conflict (subscriber_id, sid) do nothing;
end $$;

create or replace function public.unfollow_sup(p_sid text)
returns void language plpgsql security definer set search_path = public as $$
begin
  delete from public.follows where subscriber_id = auth.uid() and sid = p_sid;
end $$;

revoke all on function public.follow_sup(text, text), public.unfollow_sup(text) from public, anon;
grant execute on function public.follow_sup(text, text), public.unfollow_sup(text) to authenticated;

-- =====================================================================
-- v9l: National Assembly drafts (parliament.am) and following a draft through its stages
alter table public.legal_items add column if not exists stage  text  not null default '';   -- current stage (parliament.am status)
alter table public.legal_items add column if not exists stages jsonb not null default '[]'; -- history: [{"s": stage, "d": "YYYY-MM-DD", "u": url, "f": entry into force}]
alter table public.legal_items add column if not exists links  jsonb not null default '{}'; -- related items: {"parl": id, "arlis": id, "pstage": last propagated parliament stage}

create table if not exists public.legal_follows (
  subscriber_id uuid   not null references public.subscribers(id) on delete cascade,
  item_id       bigint not null references public.legal_items(id) on delete cascade,
  seen          int    not null default 0,          -- stage entries already reported
  created_at    timestamptz not null default now(),
  primary key (subscriber_id, item_id)
);
alter table public.legal_follows enable row level security;
drop policy if exists "own legal follows or admin" on public.legal_follows;
create policy "own legal follows or admin" on public.legal_follows for select using (subscriber_id = auth.uid() or public.is_admin());
grant select on public.legal_follows to authenticated;
grant select, insert, update, delete on public.legal_follows to service_role;

create or replace function public.follow_legal(p_item bigint)
returns text language plpgsql security definer set search_path = public as $$
declare t text; n int;
begin
  if auth.uid() is null then raise exception 'not signed in'; end if;
  if not exists (select 1 from public.subscribers where id = auth.uid()) then raise exception 'no subscription'; end if;
  select title, jsonb_array_length(stages) into t, n from public.legal_items where id = p_item and source in ('edraft', 'parl');
  if t is null then raise exception 'not found'; end if;
  if (select count(*) from public.legal_follows where subscriber_id = auth.uid()) >= 50 then raise exception 'too many follows'; end if;
  insert into public.legal_follows (subscriber_id, item_id, seen) values (auth.uid(), p_item, n) on conflict do nothing;
  return t;
end $$;

create or replace function public.unfollow_legal(p_item bigint)
returns void language plpgsql security definer set search_path = public as $$
begin
  delete from public.legal_follows where subscriber_id = auth.uid() and item_id = p_item;
end $$;

create or replace function public.my_legal_follows()
returns table (item_id bigint, title text, url text, source text, stage text, changed text, since timestamptz)
language sql stable security definer set search_path = public as $$
  select i.id, i.title, i.url, i.source,
         coalesce(nullif(i.stages -> -1 ->> 's', ''), nullif(i.stage, ''), 'Հանրային քննարկում'),
         coalesce(i.stages -> -1 ->> 'd', ''), f.created_at
  from public.legal_follows f join public.legal_items i on i.id = f.item_id
  where f.subscriber_id = auth.uid() order by f.created_at;
$$;

revoke all on function public.follow_legal(bigint), public.unfollow_legal(bigint), public.my_legal_follows() from public, anon;
grant execute on function public.follow_legal(bigint), public.unfollow_legal(bigint), public.my_legal_follows() to authenticated;

-- =====================================================================
-- v9m: legal-change topics chosen at sign-up (Accountant and Consultant plans).
-- signup.html sends raw_user_meta_data.legal_topics; without it the column default (all topics) stays.
-- Runs after on_auth_user_created (triggers fire in name order), so the subscriber row already exists.
create or replace function public.apply_signup_legal_topics() returns trigger
language plpgsql security definer set search_path = public as $$
declare t text[];
begin
  if jsonb_typeof(new.raw_user_meta_data -> 'legal_topics') = 'array' then
    select array_agg(distinct x) into t
    from jsonb_array_elements_text(new.raw_user_meta_data -> 'legal_topics') as x
    where x in ('tax', 'labor', 'accounting', 'customs', 'procurement', 'social', 'business');
    if t is not null and cardinality(t) > 0 then
      update public.subscribers set legal_topics = t where id = new.id;
    end if;
  end if;
  return new;
end $$;
revoke all on function public.apply_signup_legal_topics() from public, anon, authenticated;

drop trigger if exists on_auth_user_topics on auth.users;
create trigger on_auth_user_topics after insert on auth.users
  for each row execute function public.apply_signup_legal_topics();

-- =====================================================================
-- v9n: new legal-change topic "socexp" (Սոցիալական ծախսերի փոխհատուցում: refunds of social expenses
-- through the income-tax declaration, Government decision N 1067-Ն of 29.06.2023).
create or replace function public.clean_legal_topics(p text[]) returns text[]
language sql immutable as $$
  select coalesce(array_agg(distinct x order by x), '{}') from unnest(coalesce(p, '{}')) x
  where x in ('tax', 'labor', 'accounting', 'customs', 'procurement', 'social', 'socexp', 'business')
$$;

create or replace function public.apply_signup_legal_topics() returns trigger
language plpgsql security definer set search_path = public as $$
declare t text[];
begin
  if jsonb_typeof(new.raw_user_meta_data -> 'legal_topics') = 'array' then
    select array_agg(distinct x) into t
    from jsonb_array_elements_text(new.raw_user_meta_data -> 'legal_topics') as x
    where x in ('tax', 'labor', 'accounting', 'customs', 'procurement', 'social', 'socexp', 'business');
    if t is not null and cardinality(t) > 0 then
      update public.subscribers set legal_topics = t where id = new.id;
    end if;
  end if;
  return new;
end $$;
revoke all on function public.apply_signup_legal_topics() from public, anon, authenticated;

-- "all topics" stays all topics: the default and the subscribers who still have the full old list get the new one
alter table public.subscribers alter column legal_topics
  set default '{tax,labor,accounting,customs,procurement,social,socexp,business}'::text[];
update public.subscribers set legal_topics = legal_topics || '{socexp}'::text[]
  where legal_topics @> '{tax,labor,accounting,customs,procurement,social,business}'::text[]
    and not ('socexp' = any(legal_topics));

-- =====================================================================
-- v9o: new legal-change topic "edu" (Կրթական հաստատություններ: financing of schools, kindergartens and colleges,
-- Government decision N 850-Ն of 26.06.2025, and public-sector accounting rules for them). Not in the default set.
create or replace function public.clean_legal_topics(p text[]) returns text[]
language sql immutable as $$
  select coalesce(array_agg(distinct x order by x), '{}') from unnest(coalesce(p, '{}')) x
  where x in ('tax', 'labor', 'accounting', 'customs', 'procurement', 'social', 'socexp', 'edu', 'business')
$$;

create or replace function public.apply_signup_legal_topics() returns trigger
language plpgsql security definer set search_path = public as $$
declare t text[];
begin
  if jsonb_typeof(new.raw_user_meta_data -> 'legal_topics') = 'array' then
    select array_agg(distinct x) into t
    from jsonb_array_elements_text(new.raw_user_meta_data -> 'legal_topics') as x
    where x in ('tax', 'labor', 'accounting', 'customs', 'procurement', 'social', 'socexp', 'edu', 'business');
    if t is not null and cardinality(t) > 0 then
      update public.subscribers set legal_topics = t where id = new.id;
    end if;
  end if;
  return new;
end $$;
revoke all on function public.apply_signup_legal_topics() from public, anon, authenticated;
