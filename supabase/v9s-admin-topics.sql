-- v9s: the admin page sets what a subscriber receives after a plan change:
-- legal-change topics (Accountant, Consultant) or tender sectors (Supplier). Admins only.
create or replace function public.admin_set_legal_topics(p_subscriber uuid, p_topics text[])
returns text[] language plpgsql security definer set search_path = public as $$
declare t text[] := public.clean_legal_topics(p_topics);
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  if cardinality(t) = 0 then raise exception 'choose at least one topic'; end if;
  update public.subscribers set legal_topics = t where id = p_subscriber;
  return t;
end $$;

create or replace function public.admin_set_categories(p_subscriber uuid, p_categories text[])
returns text[] language plpgsql security definer set search_path = public as $$
declare c text[];
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  select coalesce(array_agg(distinct x order by x), '{}') into c
    from unnest(coalesce(p_categories, '{}')) x where x ~ '^[a-z0-9_]{1,40}$';
  if cardinality(c) = 0 then raise exception 'choose at least one sector'; end if;
  update public.subscribers set categories = c where id = p_subscriber;
  return c;
end $$;

revoke all on function public.admin_set_legal_topics(uuid, text[]) from public, anon;
revoke all on function public.admin_set_categories(uuid, text[]) from public, anon;
grant execute on function public.admin_set_legal_topics(uuid, text[]) to authenticated;
grant execute on function public.admin_set_categories(uuid, text[]) to authenticated;
