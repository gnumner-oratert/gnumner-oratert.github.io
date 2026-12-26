"""Messages that admins write to one subscriber on admin.html («✉️ Գրել», v10e-admin-messages.sql), and replies to the bot.

1. Sends the queued admin_messages. The chat / address comes from subscribers by subscriber id, never from the browser.
   - Telegram: the text goes out exactly as written, as plain text (no parse_mode, so «, <, *, _ are shown as typed).
   - E-mail: from GnumnerAI (MAIL_FROM), replies to info@gnumnerai.am; the greeting and the sign-off are in bold.
   Each row ends as "sent" or "error" with a short reason the admin page shows. A row is claimed (queued -> sending) before
   sending, so two runs never send the same message; one stuck in "sending" (run cut off) is marked as an error, never resent.
2. Tells the admins (e-mail + Telegram, like new sign-ups) about new tg_replies: one message per subscriber per run.

Started from the database (admin_send_message / a new reply) through .github/workflows/admin-msg.yml, plus a half-hourly
schedule. `python3 scripts/admin_msg.py --preview out.html` only writes a sample e-mail (no database, nothing sent).
"""
import datetime as dt, html, os, re, sys
import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import new_signups as NS   # noqa: E402  admin_targets / send_admins

SB = os.environ.get("SUPABASE_URL", "").rstrip("/")
SKEY = os.environ.get("SUPABASE_SERVICE_KEY", "")
TG = os.environ.get("TELEGRAM_BOT_TOKEN", "")
BREVO = os.environ.get("BREVO_API_KEY", "")
MAIL_FROM = os.environ.get("MAIL_FROM", "") or "GnumnerAI <info@gnumnerai.am>"
SITE = (os.environ.get("SITE_URL", "") or "https://gnumnerai.am").rstrip("/")
BRAND = os.environ.get("BRAND", "") or "GnumnerAI"
PHONE = "+374 95 12 21 96"
REPLY_TO = "info@gnumnerai.am"
H = {"apikey": SKEY, "Authorization": f"Bearer {SKEY}", "Prefer": "return=representation"}
e = html.escape
# Telegram's reasons, as the admin page shows them
WHY = {"Forbidden: bot was blocked by the user": "Բաժանորդն արգելափակել է բոտը",
       "Bad Request: chat not found": "Զրույցը չի գտնվել (Telegram-ը անջատված է)",
       "Forbidden: user is deactivated": "Բաժանորդի Telegram հաշիվը փակված է"}


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def clean(x):   # requests errors carry the URL, and the URL carries the bot token
    return str(x).replace(TG, "***") if TG else str(x)


def get(path):
    r = requests.get(f"{SB}/rest/v1/{path}", headers=H, timeout=30); r.raise_for_status(); return r.json()


def patch(path, data):
    r = requests.patch(f"{SB}/rest/v1/{path}", json=data, headers=H, timeout=30); r.raise_for_status(); return r.json()


def email_body(greeting, text):
    """The e-mail as the subscriber sees it: same look as our other letters; greeting and sign-off in bold."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
    body_html = "".join(f'<p style="margin:0 0 12px;font-size:15px">{e(p).replace(chr(10), "<br>")}</p>' for p in paras)
    hi = f'<p style="margin:0 0 16px;font-size:16px"><b>{e(greeting)}</b></p>' if greeting else ""
    page = f"""<!doctype html><html lang="hy"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:0;background:#f3f2f8">
<div style="max-width:600px;margin:0 auto;padding:24px 12px;font-family:'Noto Sans Armenian','Noto Sans',Arial,Helvetica,sans-serif;color:#1d1b2e;line-height:1.55">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin:0 0 14px"><tr>
<td style="vertical-align:middle;width:44px"><img src="{SITE}/logo-128.png" width="36" height="36" alt="{e(BRAND)}" style="display:block;border:0;border-radius:9px"></td>
<td style="vertical-align:middle;font-size:20px;font-weight:800;letter-spacing:-.2px">Gnumner<span style="color:#4b3aa8">AI</span></td>
</tr></table>
<div style="background:#ffffff;border:1px solid #e4e1f0;border-radius:14px;padding:26px 22px">
{hi}{body_html}
<p style="margin:16px 0 0;font-size:15px"><b>Հարգանքով,<br>{e(BRAND)} թիմ<br><a href="{SITE}" style="color:#4b3aa8">gnumnerai.am</a> · {PHONE}</b></p>
</div>
<div style="padding:16px 8px 0;font-size:12px;line-height:1.6;color:#5b5870">Դուք ստանում եք այս նամակը որպես {e(BRAND)}-ի բաժանորդ։</div>
</div></body></html>"""
    plain = (f"{greeting}\n\n" if greeting else "") + "\n\n".join(paras) + f"\n\nՀարգանքով,\n{BRAND} թիմ\ngnumnerai.am · {PHONE}"
    return page, plain


def send_telegram(row, sub):
    chat = sub.get("telegram_chat_id")
    if not chat:
        return {"error": "Բաժանորդի Telegram-ը միացված չէ"}
    j = requests.post(f"https://api.telegram.org/bot{TG}/sendMessage", json={"chat_id": chat, "text": row["body"]}, timeout=30).json()
    if j.get("ok"):
        return {"sent_to": str(chat), "provider_id": str(j["result"]["message_id"])}
    d = j.get("description") or "Telegram-ը մերժեց"
    return {"sent_to": str(chat), "error": WHY.get(d, d)[:300]}


def send_email(row, sub):
    to = (sub.get("email") or "").strip()
    if "@" not in to:
        return {"error": "Բաժանորդի էլ. հասցեն նշված չէ"}
    if not BREVO:
        return {"error": "Նամակի ծառայությունը կարգավորված չէ"}
    m = re.match(r"\s*(.*?)\s*<([^>]+)>", MAIL_FROM)
    page, plain = email_body(row.get("greeting") or "", row["body"])
    r = requests.post("https://api.brevo.com/v3/smtp/email", timeout=60, headers={"api-key": BREVO, "accept": "application/json"},
                      json={"sender": {"name": BRAND, "email": m.group(2) if m else MAIL_FROM}, "to": [{"email": to}],
                            "replyTo": {"email": REPLY_TO}, "subject": row.get("subject") or BRAND,
                            "htmlContent": page, "textContent": plain})
    if r.status_code < 300:
        return {"sent_to": to, "provider_id": str((r.json() or {}).get("messageId", ""))[:200]}
    print("admin_msg: brevo", r.status_code, r.text[:200], file=sys.stderr)
    return {"sent_to": to, "error": f"Նամակը չուղարկվեց (Brevo {r.status_code})"}


def send_queued():
    old = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=15)).strftime("%Y-%m-%dT%H:%M:%SZ")   # no "+" in the URL
    stuck = patch(f"admin_messages?status=eq.sending&created_at=lt.{old}",
                  {"status": "error", "error": "Ուղարկումն ընդհատվեց։ Ստուգեք և անհրաժեշտության դեպքում ուղարկեք նորից։"})
    sent = failed = 0
    for row in get("admin_messages?select=id,subscriber_id,channel,subject,greeting,body&status=eq.queued&order=id&limit=50"):
        if not patch(f"admin_messages?id=eq.{row['id']}&status=eq.queued", {"status": "sending"}):
            continue   # another run took it
        subs = get(f"subscribers?select=telegram_chat_id,email&id=eq.{row['subscriber_id']}") if row.get("subscriber_id") else []
        try:
            res = (send_email if row["channel"] == "email" else send_telegram)(row, subs[0] if subs else {})
        except Exception as ex:
            res = {"error": "Կապի սխալ՝ " + clean(type(ex).__name__)}
            print("admin_msg: send failed:", clean(ex)[:200], file=sys.stderr)
        res.update(status="error") if res.get("error") else res.update(status="sent", sent_at=now())
        patch(f"admin_messages?id=eq.{row['id']}", res)
        sent += res["status"] == "sent"; failed += res["status"] == "error"
    print(f"admin_msg: {sent} sent, {failed} failed, {len(stuck)} stuck marked")


def tell_replies():
    rows = get("tg_replies?select=id,subscriber_id,body&notified_at=is.null&order=id&limit=200")
    if not rows:
        print("admin_msg: no new replies"); return
    by = {}
    for r in rows:
        by.setdefault(r.get("subscriber_id"), []).append(r)
    ids = [k for k in by if k]
    subs = {s["id"]: s for s in get("subscribers?select=id,company,full_name,email,phone&id=in.(" + ",".join(ids) + ")")} if ids else {}
    for sid, rs in by.items():
        s = subs.get(sid, {})
        name = s.get("full_name") or s.get("company") or "—"
        text = "\n".join(r["body"] for r in rs)
        info = [("Բաժանորդ", name), ("Կազմակերպություն", s.get("company") if s.get("company") and s.get("company") != name else ""),
                ("Էլ. փոստ", s.get("email") or ""), ("Հեռախոս", s.get("phone") or ""),
                ("Պատասխան", text if len(text) <= 1500 else text[:1499] + "…")]
        ok = NS.send_admins("Պատասխան Telegram-ով", [(k, v) for k, v in info if v], warn="💬 ")
        # marked either way: a mail problem must not repeat the Telegram message every run
        patch("tg_replies?id=in.(" + ",".join(str(r["id"]) for r in rs) + ")", {"notified_at": now()})
        print(f"admin_msg: reply from {sid} ({len(rs)}) -> admins {'ok' if ok else 'partly failed'}")


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--preview":
        page, _ = email_body("Հարգելի «Կանաչ դաշտ» ԱՁ,", "Ձեր անվճար փորձաշրջանն ավարտվում է վաղը։ Եթե ժամանակը քիչ էր, պատասխանեք այս նամակին «այո» բառով, և կերկարացնենք ևս 1 ամիս անվճար։")
        open(sys.argv[2], "w", encoding="utf8").write(page); return 0
    if not (SB and SKEY and TG):
        print("admin_msg: SUPABASE_URL, SUPABASE_SERVICE_KEY or TELEGRAM_BOT_TOKEN is missing"); return 1
    code = 0
    for step in (send_queued, tell_replies):
        try:
            step()
        except Exception as ex:
            print(f"admin_msg: {step.__name__} failed:", clean(ex)[:300]); code = 1
    return code


if __name__ == "__main__":
    sys.exit(main())
