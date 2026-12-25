-- v10c: the sign-up form asks again whether the subscriber is an organisation / sole trader (name + TIN) or an individual
-- (full name), so the payment can be made out correctly. Keep that choice in subscribers.entity (added in v10b).
-- Safe to run again.

-- new sign-ups: copy the choice from the sign-up metadata (runs after on_auth_user_created, triggers fire in name order)
create or replace function public.apply_signup_entity() returns trigger
language plpgsql security definer set search_path = public as $$
begin
  if new.raw_user_meta_data->>'entity' = 'person' then
    update public.subscribers set entity = 'person' where id = new.id;
  end if;
  return new;
end $$;
drop trigger if exists on_auth_user_entity on auth.users;
create trigger on_auth_user_entity after insert on auth.users for each row execute function public.apply_signup_entity();

-- earlier sign-ups that chose «Ֆիզիկական անձ» on the old form (their full name is already in subscribers.full_name)
update public.subscribers s set entity = 'person'
from auth.users u
where u.id = s.id and u.raw_user_meta_data->>'entity' = 'person' and s.entity <> 'person';
