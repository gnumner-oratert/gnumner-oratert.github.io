-- v10b: individuals (ֆիզիկական անձ) in the short sign-up's profile card: a full name instead of company and TIN.
-- Safe to run again.

alter table public.subscribers add column if not exists entity text not null default 'org';   -- 'org' (company or sole trader) or 'person'
update public.subscribers set entity = 'person' where plan in ('watch', 'watch_y') and entity <> 'person';

create or replace function public.set_my_person(p_name text)
returns void language plpgsql security definer set search_path = public as $$
declare v text := left(btrim(coalesce(p_name, '')), 120);
begin
  if auth.uid() is null then raise exception 'not signed in'; end if;
  if length(v) < 3 then raise exception 'name required'; end if;
  update public.subscribers set entity = 'person', full_name = v where id = auth.uid();
end $$;
revoke all on function public.set_my_person(text) from public, anon;
grant execute on function public.set_my_person(text) to authenticated, service_role;
