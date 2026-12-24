-- v9t: partly failed deliveries (e.g. the mail service was down in the morning).
-- notify.py writes a row when a subscriber's alert did not reach every channel:
--   got      = {"mail": [...keys], "tg": [...], "push": [...], "copy": [...]}  what each channel already received
--   keys     = the notices that alert tried to deliver
--   legal_ok = channels that already got the legal-changes batch up to legal_to (legal_items.id)
-- got = null / legal_ok = null mean nothing is pending. The 07:41 backup run (and any run started by hand)
-- then sends only the missing part, only on the channels that missed it, so nobody gets the same message twice.
-- Only the service role (GitHub Actions) uses this table: no access for site visitors.

create table if not exists public.send_retry (
  subscriber_id uuid not null references public.subscribers(id) on delete cascade,
  day           date not null,
  keys          text[] not null default '{}',
  got           jsonb,
  legal_ok      text[],
  legal_to      bigint,
  updated_at    timestamptz not null default now(),
  primary key (subscriber_id, day)
);

alter table public.send_retry enable row level security;
revoke all on public.send_retry from anon, authenticated;
grant select, insert, update, delete on public.send_retry to service_role;   -- the daily job reads and writes it
