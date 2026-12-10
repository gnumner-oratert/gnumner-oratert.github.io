#!/usr/bin/env python3
"""Tell the admins about new messages from the Contact page (e-mail + Telegram), once per message.

Runs every 30 minutes (.github/workflows/telegram.yml). The e-mail goes out with Reply-To set to the
visitor's address, so the admin can answer with the mail program's ordinary "Reply".
Marks each message contact_messages.notified = true.

Environment: SUPABASE_URL, SUPABASE_SERVICE_KEY, BREVO_API_KEY, MAIL_FROM, TELEGRAM_BOT_TOKEN,
             SITE_URL, BRAND, ADMIN_EMAIL (optional, comma-separated)
"""
import html, os, re, sys, urllib.parse
import requests

SB = os.environ.get("SUPABASE_URL", "").rstrip("/")
SKEY = os.environ.get("SUPABASE_SERVICE_KEY", "")
BREVO = os.environ.get("BREVO_API_KEY", "")
TG = os.environ.get("TELEGRAM_BOT_TOKEN", "")
MAIL_FROM = os.environ.get("MAIL_FROM", "") or "GnumnerAI <noreply@example.com>"
SITE = (os.environ.get("SITE_URL", "") or "").rstrip("/")
BRAND = os.environ.get("BRAND", "") or "GnumnerAI"
EXTRA = [x.strip() for x in os.environ.get("ADMIN_EMAIL", "").split(",") if x.strip()]
H = {"apikey": SKEY, "Authorization": f"Bearer {SKEY}"}
TOPIC = {"general": "Ընդհանուր հարց", "billing": "Վճարում և հաշիվ-ապրանքագիր", "consult": "Խորհրդատուի փաթեթ", "data": "Սխալ տվյալներում", "partner": "Համագործակցություն", "rating": "⭐ Ծառայության գնահատական", "referral": "🎁 Ուղեգրման պարգև"}
LANG = {"hy": "հայերեն", "ru": "ռուսերեն", "en": "անգլերեն"}


def get(path):
    r = requests.get(f"{SB}/rest/v1/{path}", headers=H, timeout=30); r.raise_for_status(); return r.json()


def gmail(c, topic):
    """Gmail compose link: the visitor's address, a subject and the question quoted below."""
    body = f"Բարև Ձեզ, {c.get('name') or ''},\n\n\n\nՀարգանքով՝\nGnumnerAI թիմ\n\n---\n" + "\n".join("> " + l for l in c["body"][:1500].splitlines())
    return "https://mail.google.com/mail/?" + urllib.parse.urlencode({"view": "cm", "fs": "1", "to": c["email"], "su": f"Re: {topic} — {BRAND}", "body": body}, quote_via=urllib.parse.quote)


def main():
    if not (SB and SKEY):
        print("contact_notify: secrets not set - skipped"); return 0
    new = get("contact_messages?select=*&notified=eq.false&order=created_at&limit=50")
    if not new:
        print("contact_notify: none"); return 0
    admins = [a["user_id"] for a in get("admins?select=user_id")]
    rec = get("subscribers?select=email,telegram_chat_id&id=in.(" + ",".join(admins) + ")") if admins else []
    emails = sorted(set(EXTRA)) if EXTRA else sorted({r["email"] for r in rec if r.get("email")})   # ADMIN_EMAIL, when set, replaces the admins' login addresses
    chats = [r["telegram_chat_id"] for r in rec if r.get("telegram_chat_id")]
    m = re.match(r"\s*(.*?)\s*<([^>]+)>", MAIL_FROM)
    sender = {"name": BRAND, "email": m.group(2) if m else MAIL_FROM}
    admin_url = f"{SITE}/admin.html" if SITE else ""
    for c in new:
        who = c.get("name") or c["email"]
        topic = TOPIC.get(c.get("topic"), c.get("topic") or "—")
        info = [("Անուն", who), ("Էլ. փոստ", c["email"]), ("Ընկերություն", c.get("company") or ""), ("Թեմա", topic),
                ("Լեզու", LANG.get(c.get("lang"), c.get("lang") or ""))]
        info = [(k, v) for k, v in info if v]
        ok = True
        if emails and BREVO:
            rows = "".join(f'<tr><td style="padding:3px 12px 3px 0;color:#4a5672">{html.escape(k)}</td><td><b>{html.escape(v)}</b></td></tr>' for k, v in info)
            body = (f'<div style="font-family:Arial,sans-serif;color:#14213d;max-width:600px">'
                    f'<h2 style="margin:0 0 10px">Նոր հաղորդագրություն «Կապ» էջից</h2><table>{rows}</table>'
                    f'<div style="margin:14px 0;padding:12px 14px;background:#f2f5f8;border-radius:8px;white-space:pre-wrap">{html.escape(c["body"])}</div>'
                    f'<p><a href="{html.escape(gmail(c, topic))}" style="display:inline-block;background:#4b3aa8;color:#fff;padding:10px 16px;border-radius:8px;text-decoration:none;font-weight:bold">✉️ Պատասխանել Gmail-ով</a></p>'
                    f'<p style="color:#4a5672">Կամ պարզապես սեղմեք «Reply» (Պատասխանել)՝ նամակը կգնա {html.escape(c["email"])} հասցեին։'
                    + (f' <a href="{admin_url}">Ադմին էջ</a>' if admin_url else "") + "</p></div>")
            text = "Նոր հաղորդագրություն «Կապ» էջից\n" + "\n".join(f"{k}: {v}" for k, v in info) + "\n\n" + c["body"]
            r = requests.post("https://api.brevo.com/v3/smtp/email", timeout=60, headers={"api-key": BREVO, "accept": "application/json"},
                              json={"sender": sender, "to": [{"email": x} for x in emails], "replyTo": {"email": c["email"], "name": who},
                                    "subject": f"✉️ {BRAND}: հաղորդագրություն՝ {who} ({topic})", "htmlContent": body, "textContent": text})
            if r.status_code >= 300: print("brevo", r.status_code, r.text[:200], file=sys.stderr); ok = False
        if chats and TG:
            msg = (f"✉️ <b>Նոր հաղորդագրություն «Կապ» էջից</b>\n" + "\n".join(f"{html.escape(k)}: <b>{html.escape(v)}</b>" for k, v in info)
                   + f"\n\n{html.escape(c['body'][:3000])}\n\n"
                   + f'<a href="{gmail(c, topic)}">✉️ Պատասխանել Gmail-ով</a>'
                   + f"  ({html.escape(c['email'])})"
                   + (f'\n<a href="{admin_url}">Ադմին էջ</a>' if admin_url else ""))
            for ch in chats:
                r = requests.post(f"https://api.telegram.org/bot{TG}/sendMessage", timeout=30,
                                  json={"chat_id": ch, "text": msg, "parse_mode": "HTML", "disable_web_page_preview": True})
                if r.status_code >= 300: print("telegram", r.status_code, r.text[:200], file=sys.stderr); ok = False
        if ok or not (emails or chats):
            requests.patch(f"{SB}/rest/v1/contact_messages?id=eq.{c['id']}", headers=H, timeout=30, json={"notified": True}).raise_for_status()
    print(f"contact_notify: {len(new)} message(s) to {len(emails)} e-mail(s), {len(chats)} chat(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
