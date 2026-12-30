-- v10h: card payments through Ameriabank vPOS (Edge Function "vpos", account.html «💳 Վճարել քարտով», admin.html refunds).
-- The function holds the bank credentials (its secrets) and writes here with the service role. A payment becomes "paid"
-- only after the function asked the bank (GetPaymentDetails); the return to the site is not signed.
-- env "test" = the bank's test environment: admins only, 10 AMD, OrderID from the range the bank gave, nothing is extended.
-- env "prod": vpos_mark_paid extends the subscription the same way as admin_payment_decide (1 month, or 12 for yearly plans)
-- and records the payment.

create table if not exists public.vpos_payments (
  id bigint generated always as identity primary key,
  subscriber_id uuid references public.subscribers(id) on delete set null,
  env text not null check (env in ('test', 'prod')),
  order_id bigint not null,
  amount numeric(12, 2) not null check (amount > 0),
  plan text,
  months int not null default 1,
  status text not null default 'created' check (status in ('created', 'paid', 'failed', 'refunded', 'cancelled')),
  payment_id text,                -- the bank's PaymentID
  reason text,                    -- the bank's message when it failed
  refunded_amount numeric(12, 2),
  details jsonb,                  -- the bank's answers (card number comes masked)
  created_by uuid,
  created_at timestamptz not null default now(),
  paid_at timestamptz,
  updated_at timestamptz not null default now(),
  unique (env, order_id)
);
create index if not exists vpos_payments_sub on public.vpos_payments (subscriber_id, created_at desc);
alter table public.vpos_payments enable row level security;
drop policy if exists vpos_payments_read on public.vpos_payments;
create policy vpos_payments_read on public.vpos_payments for select to authenticated using (public.is_admin());
revoke all on public.vpos_payments from anon;
revoke insert, update, delete, truncate on public.vpos_payments from authenticated;
grant select on public.vpos_payments to authenticated;
grant select, insert, update on public.vpos_payments to service_role;

-- a new payment row with the next order number: test numbers from the bank's range, production numbers from 100001
create or replace function public.vpos_new_payment(p_sub uuid, p_env text, p_amount numeric, p_plan text, p_months int, p_by uuid)
returns table (id bigint, order_id bigint) language plpgsql security definer set search_path = public as $$
#variable_conflict use_column
declare v bigint; nid bigint;
begin
  if p_env not in ('test', 'prod') then raise exception 'bad_env'; end if;
  perform pg_advisory_xact_lock(hashtext('vpos_order_' || p_env));
  if p_env = 'test' then
    select coalesce(max(vp.order_id), 4929000) + 1 into v from public.vpos_payments vp where vp.env = 'test';
    if v > 4930000 then raise exception 'test_range_used'; end if;
  else
    select coalesce(max(vp.order_id), 100000) + 1 into v from public.vpos_payments vp where vp.env = 'prod';
  end if;
  insert into public.vpos_payments as vp (subscriber_id, env, order_id, amount, plan, months, created_by)
    values (p_sub, p_env, v, p_amount, p_plan, greatest(coalesce(p_months, 1), 1), p_by) returning vp.id into nid;
  return query select nid, v;
end $$;

-- paid (the bank confirmed): in production extend the subscription and record the payment; safe to call twice
create or replace function public.vpos_mark_paid(p_id bigint, p_details jsonb) returns date
language plpgsql security definer set search_path = public as $$
declare r record; v_until date;
begin
  select * into r from public.vpos_payments where id = p_id for update;
  if r.id is null then raise exception 'not found'; end if;
  if r.status = 'paid' then
    return (select paid_until from public.subscribers where id = r.subscriber_id);
  end if;
  if r.status not in ('created', 'failed') then raise exception 'bad_state %', r.status; end if;
  update public.vpos_payments set status = 'paid', paid_at = now(), reason = null, details = p_details, updated_at = now() where id = p_id;
  if r.env = 'prod' and r.subscriber_id is not null then
    update public.subscribers set
      paid_until = greatest(coalesce(paid_until, current_date), current_date) + make_interval(months => r.months),
      status = 'active'
    where id = r.subscriber_id
    returning paid_until into v_until;
    insert into public.payments (subscriber_id, amount, months, note)
      values (r.subscriber_id, round(r.amount)::int, r.months, 'Քարտով (Ամերիաբանկ vPOS), պատվեր ' || r.order_id);
  end if;
  return v_until;
end $$;

revoke all on function public.vpos_new_payment(uuid, text, numeric, text, int, uuid) from public, anon, authenticated;
revoke all on function public.vpos_mark_paid(bigint, jsonb) from public, anon, authenticated;
grant execute on function public.vpos_new_payment(uuid, text, numeric, text, int, uuid) to service_role;
grant execute on function public.vpos_mark_paid(bigint, jsonb) to service_role;
