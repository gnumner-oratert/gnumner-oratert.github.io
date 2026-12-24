-- v9u: «Պայմանագրեր» for buyers (contracts.html): the person responsible for a public buyer's contracts
-- (e.g. a kindergarten director) enters contracts and delivery dates; the daily job (scripts/contracts.py)
-- reminds the supplier 7, 3 and 1 day before a delivery that is not marked delivered yet, and tells the buyer
-- on the due day and the day after. 7-day trial, then paid (paid_until set by an admin after a bank transfer).
-- Tables are reached only through the functions below (and by the service role): no direct access for visitors.

alter table public.buyers add column if not exists ctr_trial_until date;
alter table public.buyers add column if not exists ctr_paid_until date;
alter table public.buyers add column if not exists ctr_notified text[] not null default '{}';   -- trial/payment notices already sent

create table if not exists public.buyer_contracts (
  id               uuid primary key default gen_random_uuid(),
  buyer_id         uuid not null references public.buyers(id) on delete cascade,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  title            text not null,                       -- what is bought
  proc_code        text not null default '',            -- procedure code (ծածկագիր)
  contract_no      text not null default '',
  signed_on        date,
  amount           numeric,                             -- contract price, AMD
  supplier_name    text not null,
  supplier_tin     text not null default '',
  supplier_email   text not null default '',
  supplier_phone   text not null default '',
  mode             text not null default 'dates' check (mode in ('dates', 'orders')),   -- fixed dates / on request
  order_days       int check (order_days between 1 and 90),                             -- on request: days to deliver
  penalty_pct      numeric check (penalty_pct >= 0 and penalty_pct <= 5),               -- % per day, from the contract
  remind_supplier  boolean not null default true,
  note             text not null default '',
  status           text not null default 'active' check (status in ('active', 'done'))
);
create index if not exists buyer_contracts_buyer on public.buyer_contracts (buyer_id);

create table if not exists public.contract_deliveries (
  id            uuid primary key default gen_random_uuid(),
  contract_id   uuid not null references public.buyer_contracts(id) on delete cascade,
  buyer_id      uuid not null references public.buyers(id) on delete cascade,
  created_at    timestamptz not null default now(),
  what          text not null default '',               -- items of this delivery
  amount        numeric,                                -- value of this delivery (for the penalty)
  ordered_on    date,                                   -- on request: the day of the order
  due_on        date not null,
  delivered_on  date,
  reminded      text[] not null default '{}'            -- d7, d3, d1 (supplier), due, late (buyer)
);
create index if not exists contract_deliveries_contract on public.contract_deliveries (contract_id);
create index if not exists contract_deliveries_open on public.contract_deliveries (due_on) where delivered_on is null;

-- AI check of a buyer's invitation / contract draft (Edge Function "doccheck"): one row per check, for the daily limit
create table if not exists public.doccheck_log (
  id          bigint generated always as identity primary key,
  buyer_id    uuid not null references public.buyers(id) on delete cascade,
  created_at  timestamptz not null default now(),
  kind        text not null default '',
  chars       int not null default 0,
  tokens      int not null default 0
);
create index if not exists doccheck_log_buyer on public.doccheck_log (buyer_id, created_at);
alter table public.doccheck_log enable row level security;
revoke all on public.doccheck_log from anon, authenticated;
grant select, insert on public.doccheck_log to service_role;

alter table public.buyer_contracts enable row level security;
alter table public.contract_deliveries enable row level security;
revoke all on public.buyer_contracts, public.contract_deliveries from anon, authenticated;
grant select, insert, update, delete on public.buyer_contracts, public.contract_deliveries to service_role;

-- the signed-in buyer; p_active: the trial or a payment must be running (writes), not needed for reading
create or replace function public.ctr_me(p_active boolean)
returns public.buyers language plpgsql stable security definer set search_path = public, auth as $$
declare b public.buyers; t date := (now() at time zone 'Asia/Yerevan')::date;
begin
  select * into b from public.buyers where id = auth.uid();
  if not found then raise exception 'not a buyer'; end if;
  if b.blocked then raise exception 'blocked'; end if;
  if not exists (select 1 from auth.users u where u.id = b.id and u.email_confirmed_at is not null) then raise exception 'email not confirmed'; end if;
  if p_active and not (coalesce(b.ctr_trial_until, date '1900-01-01') >= t or coalesce(b.ctr_paid_until, date '1900-01-01') >= t) then
    raise exception 'inactive';
  end if;
  return b;
end $$;
revoke all on function public.ctr_me(boolean) from public, anon, authenticated;

create or replace function public.buyer_ctr_state()
returns jsonb language plpgsql stable security definer set search_path = public as $$
declare b public.buyers := public.ctr_me(false); t date := (now() at time zone 'Asia/Yerevan')::date;
begin
  return jsonb_build_object(
    'today', t, 'trial_until', b.ctr_trial_until, 'paid_until', b.ctr_paid_until,
    'active', coalesce(b.ctr_trial_until, date '1900-01-01') >= t or coalesce(b.ctr_paid_until, date '1900-01-01') >= t,
    'can_trial', b.ctr_trial_until is null and not exists (
      select 1 from public.buyers o where o.id <> b.id and o.tin = b.tin and o.ctr_trial_until is not null),
    'contracts', (select count(*) from public.buyer_contracts c where c.buyer_id = b.id));
end $$;

create or replace function public.buyer_ctr_start_trial()
returns jsonb language plpgsql security definer set search_path = public as $$
declare b public.buyers := public.ctr_me(false); t date := (now() at time zone 'Asia/Yerevan')::date;
begin
  if b.ctr_trial_until is null then
    if exists (select 1 from public.buyers o where o.id <> b.id and o.tin = b.tin and o.ctr_trial_until is not null) then
      raise exception 'trial used';
    end if;
    update public.buyers set ctr_trial_until = t + 7 where id = b.id;
  end if;
  return public.buyer_ctr_state();
end $$;

create or replace function public.buyer_ctr_list()
returns jsonb language plpgsql stable security definer set search_path = public as $$
declare b public.buyers := public.ctr_me(false);
begin
  return coalesce((select jsonb_agg((to_jsonb(c) - 'buyer_id') || jsonb_build_object('deliveries', coalesce((
      select jsonb_agg(to_jsonb(d) - 'buyer_id' order by d.due_on, d.created_at)
      from public.contract_deliveries d where d.contract_id = c.id), '[]'::jsonb))
    order by (c.status = 'done'), c.created_at desc)
    from public.buyer_contracts c where c.buyer_id = b.id), '[]'::jsonb);
end $$;

create or replace function public.buyer_ctr_save(p jsonb)
returns uuid language plpgsql security definer set search_path = public as $$
declare b public.buyers := public.ctr_me(true); v_id uuid := nullif(p->>'id', '')::uuid;
  v_mode text := coalesce(nullif(p->>'mode', ''), 'dates');
  v_tin text := trim(coalesce(p->>'supplier_tin', '')); v_mail text := lower(trim(coalesce(p->>'supplier_email', '')));
begin
  if length(trim(coalesce(p->>'title', ''))) < 2 or length(trim(coalesce(p->>'supplier_name', ''))) < 2 then raise exception 'invalid'; end if;
  if v_tin <> '' and v_tin !~ '^\d{8}$' then raise exception 'bad tin'; end if;
  if v_mail <> '' and v_mail !~ '^[^@\s]+@[^@\s]+\.[^@\s]{2,}$' then raise exception 'bad email'; end if;
  if v_mode not in ('dates', 'orders') then raise exception 'invalid'; end if;
  if v_mode = 'orders' and coalesce((p->>'order_days')::int, 0) not between 1 and 90 then raise exception 'bad order days'; end if;
  if v_id is null then
    if (select count(*) from public.buyer_contracts c where c.buyer_id = b.id) >= 300 then raise exception 'too many'; end if;
    insert into public.buyer_contracts (buyer_id, title, proc_code, contract_no, signed_on, amount, supplier_name, supplier_tin,
      supplier_email, supplier_phone, mode, order_days, penalty_pct, remind_supplier, note)
    values (b.id, left(trim(p->>'title'), 300), left(upper(trim(coalesce(p->>'proc_code', ''))), 80), left(trim(coalesce(p->>'contract_no', '')), 80),
      nullif(p->>'signed_on', '')::date, nullif(p->>'amount', '')::numeric, left(trim(p->>'supplier_name'), 200), v_tin, left(v_mail, 200),
      left(trim(coalesce(p->>'supplier_phone', '')), 40), v_mode, case when v_mode = 'orders' then (p->>'order_days')::int end,
      nullif(p->>'penalty_pct', '')::numeric, coalesce((p->>'remind_supplier')::boolean, true), left(trim(coalesce(p->>'note', '')), 1000))
    returning id into v_id;
  else
    update public.buyer_contracts set title = left(trim(p->>'title'), 300), proc_code = left(upper(trim(coalesce(p->>'proc_code', ''))), 80),
      contract_no = left(trim(coalesce(p->>'contract_no', '')), 80), signed_on = nullif(p->>'signed_on', '')::date,
      amount = nullif(p->>'amount', '')::numeric, supplier_name = left(trim(p->>'supplier_name'), 200), supplier_tin = v_tin,
      supplier_email = left(v_mail, 200), supplier_phone = left(trim(coalesce(p->>'supplier_phone', '')), 40), mode = v_mode,
      order_days = case when v_mode = 'orders' then (p->>'order_days')::int end, penalty_pct = nullif(p->>'penalty_pct', '')::numeric,
      remind_supplier = coalesce((p->>'remind_supplier')::boolean, true), note = left(trim(coalesce(p->>'note', '')), 1000), updated_at = now()
    where id = v_id and buyer_id = b.id;
    if not found then raise exception 'not found'; end if;
  end if;
  return v_id;
end $$;

create or replace function public.buyer_ctr_set_status(p_id uuid, p_status text)
returns void language plpgsql security definer set search_path = public as $$
declare b public.buyers := public.ctr_me(false);
begin
  if p_status not in ('active', 'done') then raise exception 'invalid'; end if;
  update public.buyer_contracts set status = p_status, updated_at = now() where id = p_id and buyer_id = b.id;
  if not found then raise exception 'not found'; end if;
end $$;

create or replace function public.buyer_ctr_delete(p_id uuid)
returns void language plpgsql security definer set search_path = public as $$
declare b public.buyers := public.ctr_me(false);
begin
  delete from public.buyer_contracts where id = p_id and buyer_id = b.id;
  if not found then raise exception 'not found'; end if;
end $$;

create or replace function public.buyer_dlv_save(p jsonb)
returns uuid language plpgsql security definer set search_path = public as $$
declare b public.buyers := public.ctr_me(true); t date := (now() at time zone 'Asia/Yerevan')::date;
  v_id uuid := nullif(p->>'id', '')::uuid; v_ctr uuid := nullif(p->>'contract_id', '')::uuid; v_due date := nullif(p->>'due_on', '')::date;
begin
  if v_due is null or v_due < t - 366 or v_due > t + 731 then raise exception 'bad date'; end if;
  if v_id is null then
    if not exists (select 1 from public.buyer_contracts c where c.id = v_ctr and c.buyer_id = b.id) then raise exception 'not found'; end if;
    if (select count(*) from public.contract_deliveries d where d.contract_id = v_ctr) >= 500 then raise exception 'too many'; end if;
    insert into public.contract_deliveries (contract_id, buyer_id, what, amount, ordered_on, due_on)
    values (v_ctr, b.id, left(trim(coalesce(p->>'what', '')), 300), nullif(p->>'amount', '')::numeric, nullif(p->>'ordered_on', '')::date, v_due)
    returning id into v_id;
  else
    update public.contract_deliveries set what = left(trim(coalesce(p->>'what', '')), 300), amount = nullif(p->>'amount', '')::numeric,
      ordered_on = nullif(p->>'ordered_on', '')::date,
      reminded = case when due_on is distinct from v_due then '{}' else reminded end,   -- a new date: reminders start again
      due_on = v_due
    where id = v_id and buyer_id = b.id;
    if not found then raise exception 'not found'; end if;
  end if;
  return v_id;
end $$;

create or replace function public.buyer_dlv_mark(p_id uuid, p_on date)
returns void language plpgsql security definer set search_path = public as $$
declare b public.buyers := public.ctr_me(false); t date := (now() at time zone 'Asia/Yerevan')::date;
begin
  if p_on is not null and (p_on > t or p_on < t - 400) then raise exception 'bad date'; end if;
  update public.contract_deliveries set delivered_on = p_on where id = p_id and buyer_id = b.id;
  if not found then raise exception 'not found'; end if;
end $$;

create or replace function public.buyer_dlv_delete(p_id uuid)
returns void language plpgsql security definer set search_path = public as $$
declare b public.buyers := public.ctr_me(false);
begin
  delete from public.contract_deliveries where id = p_id and buyer_id = b.id;
  if not found then raise exception 'not found'; end if;
end $$;

-- how many GnumnerAI subscribers got the alert with this procedure code (and on which day first)
create or replace function public.buyer_reach(p_code text)
returns jsonb language plpgsql stable security definer set search_path = public as $$
declare b public.buyers := public.ctr_me(true); c text := upper(regexp_replace(trim(coalesce(p_code, '')), '[\s–—]+', '', 'g'));
begin
  if length(c) < 4 then return jsonb_build_object('subs', 0); end if;
  return (select jsonb_build_object('subs', count(distinct s.subscriber_id), 'first_day', min(s.day))
          from public.sends s where s.keys && array['gnanshum:' || c, 'bac:' || c, 'achurd:' || c]);
end $$;

-- admin: payment for the Contracts tool, and usage per buyer
create or replace function public.admin_buyer_ctr_paid(p_buyer uuid, p_until date)
returns void language plpgsql security definer set search_path = public as $$
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  update public.buyers set ctr_paid_until = p_until,
    ctr_notified = array(select x from unnest(ctr_notified) x where x not like 'paid%')   -- a new period: notices start again
  where id = p_buyer;
  if not found then raise exception 'not found'; end if;
end $$;

create or replace function public.admin_buyers_ctr_stats()
returns table (buyer_id uuid, contracts int, deliveries int, late int)
language plpgsql stable security definer set search_path = public as $$
declare t date := (now() at time zone 'Asia/Yerevan')::date;
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  return query select c.buyer_id, count(distinct c.id)::int, count(d.id)::int,
      count(d.id) filter (where d.delivered_on is null and d.due_on < t)::int
    from public.buyer_contracts c left join public.contract_deliveries d on d.contract_id = c.id group by c.buyer_id;
end $$;

do $$ declare f text; begin
  foreach f in array array['buyer_ctr_state()', 'buyer_ctr_start_trial()', 'buyer_ctr_list()', 'buyer_ctr_save(jsonb)',
    'buyer_ctr_set_status(uuid, text)', 'buyer_ctr_delete(uuid)', 'buyer_dlv_save(jsonb)', 'buyer_dlv_mark(uuid, date)',
    'buyer_dlv_delete(uuid)', 'buyer_reach(text)', 'admin_buyer_ctr_paid(uuid, date)', 'admin_buyers_ctr_stats()'] loop
    execute format('revoke all on function public.%s from public, anon', f);
    execute format('grant execute on function public.%s to authenticated', f);
  end loop;
end $$;
