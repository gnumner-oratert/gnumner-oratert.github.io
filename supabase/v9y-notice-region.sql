-- v9y: region (marz) of each notice, shown next to the buyer on the notice page and in the subscribers' lists.
-- Key from scripts/regions.py (yerevan, ararat, ...); '' = region not clear; null = notice stored before regions existed (nothing shown).
alter table public.notices add column if not exists reg text;
