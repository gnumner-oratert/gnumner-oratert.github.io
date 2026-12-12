-- v9m: legal-change topics chosen at sign-up (Accountant and Consultant plans).
-- signup.html sends raw_user_meta_data.legal_topics; without it the column default (all topics) stays.
-- Runs after on_auth_user_created (triggers fire in name order), so the subscriber row already exists.
create or replace function public.apply_signup_legal_topics() returns trigger
language plpgsql security definer set search_path = public as $$
declare t text[];
begin
  if jsonb_typeof(new.raw_user_meta_data -> 'legal_topics') = 'array' then
    select array_agg(distinct x) into t
    from jsonb_array_elements_text(new.raw_user_meta_data -> 'legal_topics') as x
    where x in ('tax', 'labor', 'accounting', 'customs', 'procurement', 'social', 'business');
    if t is not null and cardinality(t) > 0 then
      update public.subscribers set legal_topics = t where id = new.id;
    end if;
  end if;
  return new;
end $$;
revoke all on function public.apply_signup_legal_topics() from public, anon, authenticated;

drop trigger if exists on_auth_user_topics on auth.users;
create trigger on_auth_user_topics after insert on auth.users
  for each row execute function public.apply_signup_legal_topics();
