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
