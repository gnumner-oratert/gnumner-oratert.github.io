-- v10g: start telegram.yml (Telegram link fallback, ՀՎՀՀ check, new sign-ups, welcome mail, expiry reminders, payment
-- claims, contact form, contract reminders) from the database every 15 minutes. Its own "*/5" GitHub schedule stays,
-- but GitHub often skips it for hours; this makes the runs regular. Same token and way as dispatch_signup_alert and the
-- "morning-digest" job. The workflow runs one at a time (concurrency group "telegram"), so extra starts are harmless.

create or replace function public.dispatch_telegram_checks() returns void
language plpgsql security definer set search_path = public, extensions as $$
declare tok text;
begin
  select decrypted_secret into tok from vault.decrypted_secrets where name = 'github_dispatch_token' limit 1;
  if coalesce(tok, '') <> '' then
    perform net.http_post(
      url := 'https://api.github.com/repos/gnumner-oratert/gnumner-oratert.github.io/actions/workflows/telegram.yml/dispatches',
      body := jsonb_build_object('ref', 'main'),
      headers := jsonb_build_object('Authorization', 'Bearer ' || tok, 'Accept', 'application/vnd.github+json',
                                    'X-GitHub-Api-Version', '2022-11-28', 'User-Agent', 'gnumnerai-supabase',
                                    'Content-Type', 'application/json'),
      timeout_milliseconds := 5000);
  end if;
exception when others then
  null;   -- GitHub's own schedule is still there
end $$;
revoke all on function public.dispatch_telegram_checks() from public, anon, authenticated;

-- every 15 minutes, off the round minutes; re-running this file updates the same job
select cron.schedule('telegram-checks', '7,22,37,52 * * * *', 'select public.dispatch_telegram_checks()');
