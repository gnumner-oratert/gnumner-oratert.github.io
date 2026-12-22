-- v9r: admin notes on subscribers - what the client said on the phone and where the conversation stands.
-- admin.html shows the latest status and note on each client row and keeps the full history below it.
-- Only admins can read, add or delete notes; subscribers never see them.
create table if not exists public.admin_notes (
  id bigint generated always as identity primary key,
  subscriber_id uuid not null references public.subscribers(id) on delete cascade,
  body text not null default '' check (char_length(body) <= 2000),
  status text check (status in ('contacted','callback','thinking','will_pay','paid','no_answer','declined')),
  author uuid default auth.uid(),
  created_at timestamptz not null default now()
);
create index if not exists admin_notes_sub on public.admin_notes (subscriber_id, created_at desc);
alter table public.admin_notes enable row level security;
drop policy if exists admin_notes_read on public.admin_notes;
drop policy if exists admin_notes_add on public.admin_notes;
drop policy if exists admin_notes_del on public.admin_notes;
create policy admin_notes_read on public.admin_notes for select using (public.is_admin());
create policy admin_notes_add on public.admin_notes for insert with check (public.is_admin());
create policy admin_notes_del on public.admin_notes for delete using (public.is_admin());
revoke all on public.admin_notes from anon;
revoke truncate, references, trigger, update on public.admin_notes from authenticated;
grant select, insert, delete on public.admin_notes to authenticated;
