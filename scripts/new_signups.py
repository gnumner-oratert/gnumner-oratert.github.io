#!/usr/bin/env python3
"""Tell the admins about new sign-ups: one e-mail and one Telegram message per new subscriber.

Runs every 30 minutes (.github/workflows/telegram.yml), after verify_tin.py, so the message already
shows whether the ՀՎՀՀ was found in the state register. Recipients are the users in public.admins
(their e-mail and linked Telegram chat) plus ADMIN_EMAIL if set. Each subscriber is announced once
(subscribers.admin_notified).

Environment: SUPABASE_URL, SUPABASE_SERVICE_KEY, BREVO_API_KEY, MAIL_FROM, TELEGRAM_BOT_TOKEN,
             SITE_URL, BRAND, ADMIN_EMAIL (optional, comma-separated)
"""
import html, os, re, sys, time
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

PLAN = {"month": "Ամսական", "year": "Տարեկան", "consult": "Խորհրդատու", "consult_y": "Խորհրդատու (տարեկան)", "consult_pro": "Խորհրդատու PRO", "consult_pro_y": "Խորհրդատու PRO (տարեկան)", "acc": "Հաշվապահ", "acc_y": "Հաշվապահ (տարեկան)", "watch": "Մոնիտորինգ (անհատ)", "watch_org": "Մոնիտորինգ (կազմակերպություն)",
        "watch_y": "Մոնիտորինգ (անհատ, տարեկան)", "watch_org_y": "Մոնիտորինգ (կազմակերպություն, տարեկան)"}
TIN = {"pending": "դեռ ստուգվում է", "ok": "գտնվեց ռեգիստրում", "mismatch": "գտնվեց, բայց անունը չի համընկնում",
       "notfound": "ՉԻ ԳՏՆՎԵԼ ռեգիստրում", "manual": "հաստատված է ձեռքով", "none": "նշված չէ"}
DUP = {"tin": "ՀՎՀՀ-ով", "phone": "հեռախոսահամարով", "email": "էլ. հասցեով"}
LANG = {"hy": "հայերեն", "ru": "ռուսերեն", "en": "անգլերեն"}


def get(path):
    r = requests.get(f"{SB}/rest/v1/{path}", headers=H, timeout=30); r.raise_for_status(); return r.json()


def tg_send(chat, msg):
    """One Telegram message; a dropped connection is tried once more after a few seconds instead of stopping the run.
    True if Telegram accepted it."""
    for attempt in (1, 2):
        try:
            r = requests.post(f"https://api.telegram.org/bot{TG}/sendMessage", timeout=30,
                              json={"chat_id": chat, "text": msg, "parse_mode": "HTML", "disable_web_page_preview": True})
        except requests.RequestException as e:
            print(f"telegram: {type(e).__name__} (attempt {attempt})", file=sys.stderr)
            if attempt == 1:
                time.sleep(5); continue
            return False
        if r.status_code >= 300: print("telegram", r.status_code, r.text[:200], file=sys.stderr); return False
        return True
    return False


def brevo_send(payload):
    """One e-mail through Brevo; a network error is reported, not raised. True if Brevo accepted it."""
    try:
        r = requests.post("https://api.brevo.com/v3/smtp/email", timeout=60, headers={"api-key": BREVO, "accept": "application/json"}, json=payload)
    except requests.RequestException as e:
        print(f"brevo: {type(e).__name__}", file=sys.stderr); return False
    if r.status_code >= 300: print("brevo", r.status_code, r.text[:200], file=sys.stderr); return False
    return True


def lines(s):
    out = [("Կազմակերպություն / անուն", s.get("company") or "—"),
           ("Անուն, ազգանուն", s.get("full_name") or ""),
           ("ՀՎՀՀ", (s.get("tin") or "—") + f" ({TIN.get(s.get('tin_status'), s.get('tin_status') or '')})"),
           ("Ռեգիստրում", s.get("registry_name") or ""),
           ("Էլ. փոստ", s.get("email")), ("Հեռախոս", s.get("phone") or "—"),
           ("Փաթեթ", PLAN.get(s.get("plan"), s.get("plan")) + (" · մեկնարկային գին" if s.get("launch") else "")),
           ("Ծանուցումների լեզու", LANG.get(s.get("lang"), s.get("lang") or "hy")),
           ("Ոլորտներ", str(len(s.get("categories") or [])) if s.get("plan") not in ("watch", "watch_org", "watch_y", "watch_org_y") else "բոլորը (միայն նշվածները)")]
    if s.get("dup_of"):
        out.append(("Ուշադրություն", f"կրկնակի գրանցում՝ նույն {DUP.get(s['dup_of'], s['dup_of'])}, փորձաշրջան չի տրվել"))
    return [(k, v) for k, v in out if v]


def admin_targets():
    """The admins' e-mail addresses and Telegram chats (ADMIN_EMAIL, when set, replaces the admins' login addresses)."""
    admins = [a["user_id"] for a in get("admins?select=user_id")]
    rec = get("subscribers?select=email,telegram_chat_id&id=in.(" + ",".join(admins) + ")") if admins else []
    emails = sorted(set(EXTRA)) if EXTRA else sorted({r["email"] for r in rec if r.get("email")})
    return emails, [r["telegram_chat_id"] for r in rec if r.get("telegram_chat_id")]


def send_admins(title, rows, warn="⚠️ "):
    """One e-mail and one Telegram message to the admins (used by verify_tin.py). True if everything went out."""
    emails, chats = admin_targets()
    m = re.match(r"\s*(.*?)\s*<([^>]+)>", MAIL_FROM)
    sender = {"name": BRAND, "email": m.group(2) if m else MAIL_FROM}
    admin_url = f"{SITE}/admin.html" if SITE else ""
    ok = True
    if emails and BREVO:
        trs = "".join(f'<tr><td style="padding:4px 12px 4px 0;color:#4a5672">{html.escape(k)}</td><td style="padding:4px 0"><b>{html.escape(str(v))}</b></td></tr>' for k, v in rows)
        body = (f'<div style="font-family:Arial,sans-serif;color:#14213d;max-width:560px"><h2 style="margin:0 0 10px">{html.escape(title)}</h2><table>{trs}</table>'
                + (f'<p><a href="{admin_url}">Բացել ադմին էջը</a></p>' if admin_url else "") + "</div>")
        text = title + "\n" + "\n".join(f"{k}: {v}" for k, v in rows) + (f"\n\n{admin_url}" if admin_url else "")
        if not brevo_send({"sender": sender, "to": [{"email": x} for x in emails], "subject": f"{warn}{BRAND}: {title}", "htmlContent": body, "textContent": text}):
            ok = False
    if chats and TG:
        msg = (f"{warn}<b>{html.escape(title)}</b>\n" + "\n".join(f"{html.escape(k)}: <b>{html.escape(str(v))}</b>" for k, v in rows)
               + (f'\n<a href="{admin_url}">Ադմին էջ</a>' if admin_url else ""))
        for c in chats:
            if not tg_send(c, msg): ok = False
    return ok


def main():
    if not (SB and SKEY):
        print("new_signups: secrets not set - skipped"); return 0
    new = get("subscribers?select=*&admin_notified=eq.false&order=created_at&limit=50")
    if not new:
        print("new_signups: none"); return 0
    admins = [a["user_id"] for a in get("admins?select=user_id")]
    rec = get("subscribers?select=email,telegram_chat_id&id=in.(" + ",".join(admins) + ")") if admins else []
    emails = sorted(set(EXTRA)) if EXTRA else sorted({r["email"] for r in rec if r.get("email")})   # ADMIN_EMAIL, when set, replaces the admins' login addresses
    chats = [r["telegram_chat_id"] for r in rec if r.get("telegram_chat_id")]
    total = len(get("subscribers?select=id"))
    m = re.match(r"\s*(.*?)\s*<([^>]+)>", MAIL_FROM)
    sender = {"name": BRAND, "email": m.group(2) if m else MAIL_FROM}
    admin_url = f"{SITE}/admin.html" if SITE else ""
    for s in new:
        L = lines(s)
        who = s.get("company") or s["email"]
        warn = "⚠️ " if s.get("dup_of") or s.get("tin_status") == "notfound" else ""
        ok = True
        if emails and BREVO:
            rows = "".join(f'<tr><td style="padding:4px 12px 4px 0;color:#4a5672">{html.escape(k)}</td><td style="padding:4px 0"><b>{html.escape(str(v))}</b></td></tr>' for k, v in L)
            body = (f'<div style="font-family:Arial,sans-serif;color:#14213d;max-width:560px">'
                    f'<h2 style="margin:0 0 10px">Նոր բաժանորդ՝ {html.escape(who)}</h2><table>{rows}</table>'
                    f'<p style="color:#4a5672">Ընդհանուր բաժանորդներ՝ {total}.'
                    + (f' <a href="{admin_url}">Բացել ադմին էջը</a>' if admin_url else "") + "</p></div>")
            text = f"Նոր բաժանորդ՝ {who}\n" + "\n".join(f"{k}: {v}" for k, v in L) + (f"\n\n{admin_url}" if admin_url else "")
            if not brevo_send({"sender": sender, "to": [{"email": x} for x in emails], "subject": f"{warn}{BRAND}: նոր բաժանորդ՝ {who}",
                               "htmlContent": body, "textContent": text}):
                ok = False
        if chats and TG:
            msg = (f"{warn}<b>Նոր բաժանորդ՝ {html.escape(who)}</b>\n" + "\n".join(f"{html.escape(k)}: <b>{html.escape(str(v))}</b>" for k, v in L)
                   + f"\nԸնդհանուր՝ {total}" + (f'\n<a href="{admin_url}">Ադմին էջ</a>' if admin_url else ""))
            for c in chats:
                if not tg_send(c, msg): ok = False
        if ok or not (emails or chats):
            requests.patch(f"{SB}/rest/v1/subscribers?id=eq.{s['id']}", headers=H, timeout=30, json={"admin_notified": True}).raise_for_status()
    print(f"new_signups: {len(new)} announced to {len(emails)} e-mail(s), {len(chats)} chat(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
