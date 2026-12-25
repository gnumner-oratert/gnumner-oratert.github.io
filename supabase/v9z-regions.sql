-- v9z: region (marz) filter for the daily alerts. Empty array = whole Armenia (default, nothing changes).
-- Keys as in scripts/regions.py. Notices whose region is not clear are always sent (scripts/notify.py matches()).
alter table public.subscribers add column if not exists regions text[] not null default '{}';
alter table public.clients add column if not exists regions text[] not null default '{}';

create or replace function public.clean_regions(p text[]) returns text[] language sql immutable as $$
  select coalesce(array_agg(distinct r order by r), '{}') from unnest(coalesce(p, '{}')) r
  where r in ('yerevan', 'aragatsotn', 'ararat', 'armavir', 'gegharkunik', 'kotayk', 'lori', 'shirak', 'syunik', 'tavush', 'vayots_dzor')
$$;

create or replace function public.set_my_regions(p_regions text[]) returns void
language plpgsql security definer set search_path = public as $$
begin
  if auth.uid() is null then raise exception 'not signed in'; end if;
  update public.subscribers set regions = public.clean_regions(p_regions) where id = auth.uid();
end $$;

create or replace function public.set_client_regions(p_id bigint, p_regions text[]) returns void
language plpgsql security definer set search_path = public as $$
begin
  if auth.uid() is null then raise exception 'not signed in'; end if;
  update public.clients set regions = public.clean_regions(p_regions) where id = p_id and owner = auth.uid();
end $$;

revoke all on function public.set_my_regions(text[]) from public, anon;
revoke all on function public.set_client_regions(bigint, text[]) from public, anon;
grant execute on function public.set_my_regions(text[]) to authenticated;
grant execute on function public.set_client_regions(bigint, text[]) to authenticated;
