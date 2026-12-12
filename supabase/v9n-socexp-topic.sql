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
