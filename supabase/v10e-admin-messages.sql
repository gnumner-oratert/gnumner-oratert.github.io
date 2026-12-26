-- v10e: admins write to one subscriber from admin.html («✉️ Գրել») by Telegram, in the name of the bot, or by e-mail;
-- replies to the bot are kept.
-- The bot token and the mail key stay in GitHub: admin_send_message() only checks the caller and queues the message, then
-- starts the GitHub run admin-msg.yml (scripts/admin_msg.py), which takes the chat / address from subscribers by id, sends it
-- (Telegram as plain text; e-mail from GnumnerAI with replies to info@gnumnerai.am) and writes the result back here.
-- Anything a linked subscriber writes to the bot besides /start and /stop goes to tg_replies (tg-hook, or tg_link.py when
-- the webhook is off); a new reply starts the same run, which tells the admins.

create table if not exists public.admin_messages (
  id bigint generated always as identity primary key,
  subscriber_id uuid references public.subscribers(id) on delete set null,
  channel text not null check (channel in ('telegram', 'email')),
  subject text check (subject is null or char_length(subject) <= 150),     -- e-mail only
  greeting text check (greeting is null or char_length(greeting) <= 120),  -- e-mail only, shown in bold
  body text not null check (char_length(body) between 1 and 2000),
  status text not null default 'queued' check (status in ('queued', 'sending', 'sent', 'error')),
  error text,
  sent_by uuid default auth.uid(),
  sent_to text,                 -- the chat id or address admin_msg.py took from subscribers at send time
  provider_id text,             -- Telegram message id / Brevo message id
  created_at timestamptz not null default now(),
  sent_at timestamptz
);
create index if not exists admin_messages_sub on public.admin_messages (subscriber_id, created_at desc);
create index if not exists admin_messages_open on public.admin_messages (id) where status in ('queued', 'sending');
alter table public.admin_messages enable row level security;
drop policy if exists admin_messages_read on public.admin_messages;
create policy admin_messages_read on public.admin_messages for select to authenticated using (public.is_admin());
revoke all on public.admin_messages from anon;
revoke insert, update, delete, truncate on public.admin_messages from authenticated;

create table if not exists public.tg_replies (
  id bigint generated always as identity primary key,
  subscriber_id uuid references public.subscribers(id) on delete set null,
  chat_id bigint not null,
  body text not null,
  created_at timestamptz not null default now(),
  notified_at timestamptz       -- set by admin_msg.py once the admins were told
);
create index if not exists tg_replies_sub on public.tg_replies (subscriber_id, created_at desc);
create index if not exists tg_replies_new on public.tg_replies (id) where notified_at is null;
alter table public.tg_replies enable row level security;
drop policy if exists tg_replies_read on public.tg_replies;
create policy tg_replies_read on public.tg_replies for select to authenticated using (public.is_admin());
revoke all on public.tg_replies from anon;
revoke insert, update, delete, truncate on public.tg_replies from authenticated;
-- this project gives new tables no default grants: admins read (RLS above), the GitHub run and tg-hook write
grant select on public.admin_messages, public.tg_replies to authenticated;
grant select, insert, update on public.admin_messages, public.tg_replies to service_role;

-- starts .github/workflows/admin-msg.yml (same token and way as dispatch_signup_alert); a problem here never blocks the caller
create or replace function public.dispatch_admin_msg() returns void
language plpgsql security definer set search_path = public, extensions as $$
declare tok text;
begin
  select decrypted_secret into tok from vault.decrypted_secrets where name = 'github_dispatch_token' limit 1;
  if coalesce(tok, '') <> '' then
    perform net.http_post(
      url := 'https://api.github.com/repos/gnumner-oratert/gnumner-oratert.github.io/actions/workflows/admin-msg.yml/dispatches',
      body := jsonb_build_object('ref', 'main'),
      headers := jsonb_build_object('Authorization', 'Bearer ' || tok, 'Accept', 'application/vnd.github+json',
                                    'X-GitHub-Api-Version', '2022-11-28', 'User-Agent', 'gnumnerai-supabase',
                                    'Content-Type', 'application/json'),
      timeout_milliseconds := 5000);
  end if;
exception when others then
  null;   -- the half-hourly schedule of admin-msg.yml picks the message up anyway
end $$;
revoke all on function public.dispatch_admin_msg() from public, anon, authenticated;

-- the admin page calls this; errors are short codes that admin.html translates
create or replace function public.admin_send_message(p_subscriber uuid, p_channel text, p_text text,
                                                     p_subject text default null, p_greeting text default null) returns bigint
language plpgsql security definer set search_path = public as $$
declare t text := btrim(coalesce(p_text, '')); subj text := nullif(btrim(coalesce(p_subject, '')), '');
        hi text := nullif(btrim(coalesce(p_greeting, '')), ''); nid bigint;
begin
  if not public.is_admin() then raise exception 'not_admin' using errcode = '42501'; end if;
  if p_channel not in ('telegram', 'email') then raise exception 'bad_channel'; end if;
  if t = '' then raise exception 'empty_text'; end if;
  if char_length(t) > 2000 then raise exception 'text_too_long'; end if;
  if p_channel = 'telegram' then
    subj := null; hi := null;
    if not exists (select 1 from public.subscribers where id = p_subscriber and telegram_chat_id is not null) then
      raise exception 'no_telegram';
    end if;
  else
    if subj is null then raise exception 'empty_subject'; end if;
    if char_length(subj) > 150 or char_length(coalesce(hi, '')) > 120 then raise exception 'text_too_long'; end if;
    if not exists (select 1 from public.subscribers where id = p_subscriber and coalesce(email, '') like '%@%') then
      raise exception 'no_email';
    end if;
  end if;
  if (select count(*) from public.admin_messages where sent_by = auth.uid() and created_at > now() - interval '1 minute') >= 10 then
    raise exception 'too_many';
  end if;
  insert into public.admin_messages (subscriber_id, channel, subject, greeting, body, sent_by)
    values (p_subscriber, p_channel, subj, hi, t, auth.uid()) returning id into nid;
  perform public.dispatch_admin_msg();
  return nid;
end $$;
revoke all on function public.admin_send_message(uuid, text, text, text, text) from public, anon;
grant execute on function public.admin_send_message(uuid, text, text, text, text) to authenticated;

create or replace function public.on_tg_reply() returns trigger
language plpgsql security definer set search_path = public as $$
begin
  perform public.dispatch_admin_msg();
  return new;
exception when others then
  return new;
end $$;
revoke all on function public.on_tg_reply() from public, anon, authenticated;
drop trigger if exists on_tg_reply_created on public.tg_replies;
create trigger on_tg_reply_created after insert on public.tg_replies for each row execute function public.on_tg_reply();
