-- v10a: short sign-up (e-mail + phone only). Company and TIN are filled in on the account page,
-- so the account page now refuses a TIN that another subscriber already uses; welcome e-mail flag.
-- Safe to run again.

alter table public.subscribers add column if not exists welcome_sent_at timestamptz;
-- existing subscribers get no welcome e-mail; only accounts created after this migration do
update public.subscribers set welcome_sent_at = now() where welcome_sent_at is null;

create or replace function public.update_my_prefs(
  p_company text, p_tin text, p_phone text, p_categories text[], p_kinds text[], p_only_flagged boolean)
returns void language plpgsql security definer set search_path = public as $$
declare
  v_tin text := left(regexp_replace(coalesce(p_tin, ''), '\D', '', 'g'), 20);
  v_old text := (select tin from public.subscribers where id = auth.uid());
begin
  if auth.uid() is null then raise exception 'not signed in'; end if;
  if length(public.norm_phone(p_phone)) < 8 then raise exception 'phone required'; end if;
  -- a TIN that is being set or changed must not belong to another subscriber (one free trial per company)
  if v_tin <> '' and v_tin is distinct from v_old
     and exists (select 1 from public.subscribers where tin = v_tin and id <> auth.uid()) then
    raise exception 'tax id already used';
  end if;
  update public.subscribers set
    company = left(coalesce(p_company, ''), 200),
    tin_status = case when v_tin = '' then 'none' when tin <> v_tin then 'pending' else tin_status end,
    tin = v_tin,
    phone = left(coalesce(p_phone, ''), 40),
    categories = coalesce(p_categories, '{}'),
    kinds = coalesce(nullif(p_kinds, '{}'), '{gnanshum,bac,achurd}'),
    only_flagged = coalesce(p_only_flagged, false)
  where id = auth.uid();
end $$;
revoke all on function public.update_my_prefs(text, text, text, text[], text[], boolean) from anon;
