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
