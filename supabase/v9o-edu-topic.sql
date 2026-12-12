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
