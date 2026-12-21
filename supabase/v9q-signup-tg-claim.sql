-- v9q: Telegram link offered right at sign-up.
-- signup.html makes a random token, sends it as raw_user_meta_data.tg_claim and shows "Connect Telegram"
-- (t.me/<bot>?start=<token>) before the e-mail is even confirmed. This trigger makes that token the new
-- subscriber's tg_token, so tg_link.py (/start <token>) and tg-login (link_token) find the right subscriber.
-- Runs after on_auth_user_created (triggers fire in name order), so the subscriber row already exists.
create or replace function public.apply_signup_tg_claim() returns trigger
language plpgsql security definer set search_path = public as $$
declare c text := new.raw_user_meta_data ->> 'tg_claim';
begin
  if c ~ '^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$'
     and not exists (select 1 from public.subscribers where tg_token = c::uuid) then
    update public.subscribers set tg_token = c::uuid where id = new.id;
  end if;
  return new;
end $$;
revoke all on function public.apply_signup_tg_claim() from public, anon, authenticated;

drop trigger if exists on_auth_user_tgclaim on auth.users;
create trigger on_auth_user_tgclaim after insert on auth.users
  for each row execute function public.apply_signup_tg_claim();
