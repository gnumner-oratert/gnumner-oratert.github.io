-- v10d: a ՀՎՀՀ that is not found in the state register (e-register.moj.am) no longer stops the free trial:
-- sole traders (ԱՁ) are often not there. The admins see it in the new sign-up message instead.
-- (notify.py effective() no longer returns 'blocked' for it either.) Referral rewards still skip such accounts.
create or replace function public.is_active_subscriber() returns boolean
language sql stable security definer set search_path = public as $$
  select public.is_admin() or exists (select 1 from public.subscribers s where s.id = auth.uid()
    and (s.paid_until >= current_date or (s.paid_until is null and s.trial_until >= current_date)))
$$;
