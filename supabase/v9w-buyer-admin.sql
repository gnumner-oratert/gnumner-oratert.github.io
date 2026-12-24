-- v9w: the admin «Պատվիրատուներ» tab gets the tools of «Հաճախորդներ»: record a payment, +7 days of trial, gift,
-- payment history, notes with the conversation state, "the tax ID is correct". Re-runnable.

-- payments for «Պայմանագրերի վերահսկում» (amount 0 = gift); written only by admin_buyer_ctr_pay
create table if not exists public.buyer_payments (
  id        bigint generated always as identity primary key,
  buyer_id  uuid not null references public.buyers(id) on delete cascade,
  months    int not null check (months between 1 and 24),
  amount    int not null check (amount >= 0),
  note      text not null default '' check (char_length(note) <= 300),
  until     date not null,
  author    uuid default auth.uid(),
  paid_at   timestamptz not null default now()
);
create index if not exists buyer_payments_buyer on public.buyer_payments (buyer_id, paid_at desc);
alter table public.buyer_payments enable row level security;
revoke all on public.buyer_payments from anon, authenticated;
grant select, insert, delete on public.buyer_payments to service_role;

-- admin notes about a buyer: what was said and where the conversation stands (same states as admin_notes)
create table if not exists public.admin_buyer_notes (
  id         bigint generated always as identity primary key,
  buyer_id   uuid not null references public.buyers(id) on delete cascade,
  body       text not null default '' check (char_length(body) <= 2000),
  status     text check (status in ('contacted','callback','thinking','will_pay','paid','no_answer','declined')),
  author     uuid default auth.uid(),
  created_at timestamptz not null default now()
);
create index if not exists admin_buyer_notes_buyer on public.admin_buyer_notes (buyer_id, created_at desc);
alter table public.admin_buyer_notes enable row level security;
drop policy if exists admin_buyer_notes_read on public.admin_buyer_notes;
drop policy if exists admin_buyer_notes_add on public.admin_buyer_notes;
drop policy if exists admin_buyer_notes_del on public.admin_buyer_notes;
create policy admin_buyer_notes_read on public.admin_buyer_notes for select using (public.is_admin());
create policy admin_buyer_notes_add on public.admin_buyer_notes for insert with check (public.is_admin());
create policy admin_buyer_notes_del on public.admin_buyer_notes for delete using (public.is_admin());
revoke all on public.admin_buyer_notes from anon, authenticated;
grant select, insert, delete on public.admin_buyer_notes to authenticated;
grant select, insert, delete on public.admin_buyer_notes to service_role;

-- record a payment (or a gift with p_amount = 0): extends from today, or from the end of the period already paid
create or replace function public.admin_buyer_ctr_pay(p_buyer uuid, p_months int, p_amount int, p_note text)
returns date language plpgsql security definer set search_path = public as $$
declare t date := (now() at time zone 'Asia/Yerevan')::date; cur date; u date;
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  if p_months is null or p_months not between 1 and 24 then raise exception 'bad months'; end if;
  if p_amount is null or p_amount < 0 then raise exception 'bad amount'; end if;
  select ctr_paid_until into cur from public.buyers where id = p_buyer for update;
  if not found then raise exception 'not found'; end if;
  u := (greatest(t, coalesce(cur, t)) + make_interval(months => p_months))::date;
  update public.buyers set ctr_paid_until = u,
    ctr_notified = array(select x from unnest(ctr_notified) x where x not like 'paid%')   -- a new period: notices start again
  where id = p_buyer;
  insert into public.buyer_payments (buyer_id, months, amount, note, until)
    values (p_buyer, p_months, p_amount, left(coalesce(p_note, ''), 300), u);
  return u;
end $$;

-- +N days of trial, from today or from the end of the current trial
create or replace function public.admin_buyer_ctr_trial(p_buyer uuid, p_days int)
returns date language plpgsql security definer set search_path = public as $$
declare t date := (now() at time zone 'Asia/Yerevan')::date; u date;
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  if p_days is null or p_days not between 1 and 60 then raise exception 'bad days'; end if;
  update public.buyers set ctr_trial_until = greatest(t, coalesce(ctr_trial_until, t)) + p_days,
    ctr_notified = array(select x from unnest(ctr_notified) x where x not like 'trial%')
  where id = p_buyer returning ctr_trial_until into u;
  if not found then raise exception 'not found'; end if;
  return u;
end $$;

-- the admin checked the tax ID by hand
create or replace function public.admin_buyer_tin_ok(p_buyer uuid)
returns void language plpgsql security definer set search_path = public as $$
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  update public.buyers set tin_status = 'manual' where id = p_buyer;
  if not found then raise exception 'not found'; end if;
end $$;

create or replace function public.admin_buyer_payments()
returns setof public.buyer_payments language plpgsql stable security definer set search_path = public as $$
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  return query select * from public.buyer_payments order by paid_at desc, id desc;
end $$;

do $$ declare f text; begin
  foreach f in array array['admin_buyer_ctr_pay(uuid, int, int, text)', 'admin_buyer_ctr_trial(uuid, int)', 'admin_buyer_tin_ok(uuid)', 'admin_buyer_payments()'] loop
    execute format('revoke all on function public.%s from public, anon', f);
    execute format('grant execute on function public.%s to authenticated', f);
  end loop;
end $$;
