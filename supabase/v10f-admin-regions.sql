-- v10f: admins change a subscriber's regions from admin.html («📍 Մարզեր»). Same rules as set_my_regions (v9z):
-- empty = whole Armenia, keys cleaned by clean_regions(); all 11 regions are stored as empty (the same thing).
-- The filter itself is unchanged (scripts/notify.py: a notice whose region is not clear is always sent).
-- Every change is written to the subscriber's admin notes: who, when (created_at), from what to what.

create or replace function public.region_names_hy(p text[]) returns text language sql immutable as $$
  select case when coalesce(cardinality(p), 0) = 0 then 'Ամբողջ Հայաստան' else (
    select string_agg(case r when 'yerevan' then 'Երևան' when 'aragatsotn' then 'Արագածոտն' when 'ararat' then 'Արարատ'
      when 'armavir' then 'Արմավիր' when 'gegharkunik' then 'Գեղարքունիք' when 'kotayk' then 'Կոտայք' when 'lori' then 'Լոռի'
      when 'shirak' then 'Շիրակ' when 'syunik' then 'Սյունիք' when 'tavush' then 'Տավուշ' when 'vayots_dzor' then 'Վայոց ձոր' else r end,
      ', ' order by ord) from unnest(p) with ordinality as u(r, ord)) end
$$;

create or replace function public.admin_set_regions(p_subscriber uuid, p_regions text[])
returns text[] language plpgsql security definer set search_path = public as $$
declare v text[] := public.clean_regions(p_regions); old text[]; who text;
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  if cardinality(v) = 11 then v := '{}'; end if;
  select regions into old from public.subscribers where id = p_subscriber for update;
  if not found then raise exception 'subscriber not found'; end if;
  if coalesce(old, '{}') = v then return v; end if;
  update public.subscribers set regions = v where id = p_subscriber;
  select email into who from auth.users where id = auth.uid();
  insert into public.admin_notes (subscriber_id, body, author)
    values (p_subscriber, '📍 Մարզերը փոխվեցին՝ ' || public.region_names_hy(old) || ' → ' || public.region_names_hy(v)
                          || coalesce(' (' || who || ')', ''), auth.uid());
  return v;
end $$;

revoke all on function public.region_names_hy(text[]) from public, anon;
revoke all on function public.admin_set_regions(uuid, text[]) from public, anon;
grant execute on function public.admin_set_regions(uuid, text[]) to authenticated;
