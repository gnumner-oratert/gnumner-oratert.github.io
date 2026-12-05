"""Morning watchdog: make sure the subscriber alerts went out.

GitHub sometimes starts the 07:41 run very late, skips it, or a step fails for a
temporary reason. This runs at 10:07 and 12:07 Yerevan and looks at today's
"Daily procurement digest" runs:
  - a run finished successfully          -> nothing to do;
  - a run is still going                 -> wait (the 12:07 check tells the admin if it is still stuck);
  - no run, or it failed                 -> start it again with notify=yes (alerts already sent are
                                            not repeated: notify.py remembers every notice it sent)
                                            and tell the admin by e-mail and Telegram;
  - the restarted run failed too         -> only tell the admin.

Env: GITHUB_TOKEN, GITHUB_REPOSITORY, SUPABASE_URL, SUPABASE_SERVICE_KEY,
     TELEGRAM_BOT_TOKEN, BREVO_API_KEY, MAIL_FROM (all optional except the GitHub ones).
"""
import datetime as dt, os, re, sys
import requests

REPO = os.environ.get("GITHUB_REPOSITORY", "")
GH = {"Authorization": f"Bearer {os.environ.get('GITHUB_TOKEN', '')}", "Accept": "application/vnd.github+json"}
API = f"https://api.github.com/repos/{REPO}/actions/workflows/daily.yml"


def tell_admin(msg):
    sb, key = os.environ.get("SUPABASE_URL", "").rstrip("/"), os.environ.get("SUPABASE_SERVICE_KEY", "")
    brevo, tg, frm = os.environ.get("BREVO_API_KEY", ""), os.environ.get("TELEGRAM_BOT_TOKEN", ""), os.environ.get("MAIL_FROM", "")
    print("ADMIN:", msg)
    if not (sb and key): return
    try:
        H = {"apikey": key, "Authorization": f"Bearer {key}"}
        ids = [a["user_id"] for a in requests.get(f"{sb}/rest/v1/admins?select=user_id", headers=H, timeout=30).json()]
        rec = requests.get(f"{sb}/rest/v1/subscribers?select=email,telegram_chat_id&id=in.({','.join(ids)})", headers=H, timeout=30).json() if ids else []
        extra = [x.strip() for x in os.environ.get("ADMIN_EMAIL", "").split(",") if x.strip()]
        if extra:   # ADMIN_EMAIL replaces the admins' login addresses for e-mail; Telegram chats stay
            rec = [{"telegram_chat_id": r.get("telegram_chat_id")} for r in rec] + [{"email": e} for e in extra]
        m = re.match(r"\s*(.*?)\s*<([^>]+)>", frm)
        for r in rec:
            if tg and r.get("telegram_chat_id"):
                requests.post(f"https://api.telegram.org/bot{tg}/sendMessage", timeout=30, json={"chat_id": r["telegram_chat_id"], "text": msg})
            if brevo and r.get("email") and m:
                requests.post("https://api.brevo.com/v3/smtp/email", timeout=60, headers={"api-key": brevo, "accept": "application/json"},
                              json={"sender": {"name": m.group(1) or "GnumnerAI", "email": m.group(2)}, "to": [{"email": r["email"]}],
                                    "subject": "⚠️ GnumnerAI: առավոտյան ծանուցումներ", "textContent": msg})
    except Exception as ex:
        print("tell_admin failed:", ex, file=sys.stderr)


def main():
    now = dt.datetime.now(dt.timezone.utc)
    since = now.replace(hour=3, minute=0, second=0, microsecond=0)          # 07:00 Yerevan
    late = now.hour >= 8                                                     # the 12:07 check
    r = requests.get(f"{API}/runs", headers=GH, params={"created": ">=" + since.strftime("%Y-%m-%dT%H:%M:%SZ"), "per_page": 30}, timeout=30)
    r.raise_for_status()
    runs = [x for x in r.json().get("workflow_runs", []) if x["event"] in ("schedule", "workflow_dispatch")]
    print("today's runs:", [(x["event"], x["status"], x["conclusion"], x["created_at"]) for x in runs])
    if any(x["conclusion"] == "success" for x in runs):
        print("alerts run finished - ok"); return 0
    going = [x for x in runs if x["status"] in ("queued", "in_progress", "waiting", "pending", "requested")]
    if going:
        if late:
            tell_admin("⚠️ GnumnerAI: առավոտյան ծանուցումների գործարկումը դեռ չի ավարտվել (սկսվել է "
                       f"{going[0]['created_at'][11:16]} UTC)։ Ստուգեք՝ {going[0]['html_url']}")
        else:
            print("a run is still going - check again at 12:07")
        return 0
    failed = [x for x in runs if x["conclusion"] not in (None, "success")]
    if any(x["event"] == "workflow_dispatch" for x in failed):
        tell_admin("❌ GnumnerAI: առավոտյան ծանուցումները նորից չհաջողվեցին նաև վերագործարկումից հետո։ Ստուգեք՝ " + failed[0]["html_url"])
        return 0
    d = requests.post(f"{API}/dispatches", headers=GH, json={"ref": "main", "inputs": {"notify": "yes"}}, timeout=30)
    why = "գործարկումը ձախողվեց" if failed else "GitHub-ը չէր սկսել գործարկումը"
    if d.status_code in (200, 204):
        tell_admin(f"🔁 GnumnerAI: առավոտյան ծանուցումները չէին գնացել ({why})։ Ավտոմատ վերագործարկեցի․ "
                   "արդեն ուղարկվածները չեն կրկնվի։ Ծանուցումները կգան 30–60 րոպեում։")
    else:
        tell_admin(f"❌ GnumnerAI: առավոտյան ծանուցումները չէին գնացել ({why}), և վերագործարկումը չստացվեց "
                   f"({d.status_code})։ Գործարկեք ձեռքով՝ https://github.com/{REPO}/actions/workflows/daily.yml")
    return 0


if __name__ == "__main__":
    sys.exit(main())
