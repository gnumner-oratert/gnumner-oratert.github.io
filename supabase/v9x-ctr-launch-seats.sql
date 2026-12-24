-- v9x: «Պայմանագրերի վերահսկում» launch offer on pricing.html - the first 50 paying buyers keep the lower price for 12 months.
-- Seats left = 50 minus the buyers with at least one paid (non-gift) payment. Only a number is exposed. Re-runnable.
create or replace function public.launch_seats_left_ctr()
returns int language sql stable security definer set search_path = public as $$
  select greatest(0, 50 - (select count(distinct buyer_id) from public.buyer_payments where amount > 0))::int
$$;
revoke all on function public.launch_seats_left_ctr() from public;
grant execute on function public.launch_seats_left_ctr() to anon, authenticated;
