#!/usr/bin/env python3
"""Remind subscribers (and the admins) one day before their access ends.

Access ends on paid_until for paying subscribers, otherwise on trial_until (the free trial).
When that date is tomorrow (Yerevan time), the subscriber gets an e-mail and, if linked, a Telegram
message in their own language with a link to renew; the admins get one summary message.
Each end date is announced once (subscribers.expiry_notified). Messages go out only between
10:00 and 20:59 Yerevan time, so nobody is woken up at night.

Runs every 30 minutes from .github/workflows/telegram.yml.
Environment: SUPABASE_URL, SUPABASE_SERVICE_KEY, BREVO_API_KEY, MAIL_FROM, TELEGRAM_BOT_TOKEN,
             SITE_URL, BRAND, ADMIN_EMAIL (optional, comma-separated)
"""
import datetime as dt, html, os, re, sys
from zoneinfo import ZoneInfo
import requests

SB = os.environ.get("SUPABASE_URL", "").rstrip("/")
SKEY = os.environ.get("SUPABASE_SERVICE_KEY", "")
BREVO = os.environ.get("BREVO_API_KEY", "")
TG = os.environ.get("TELEGRAM_BOT_TOKEN", "")
MAIL_FROM = os.environ.get("MAIL_FROM", "") or "GnumnerAI <noreply@example.com>"
SITE = (os.environ.get("SITE_URL", "") or "https://gnumner-oratert.github.io/tender").rstrip("/")
BRAND = os.environ.get("BRAND", "") or "GnumnerAI"
EXTRA = [x.strip() for x in os.environ.get("ADMIN_EMAIL", "").split(",") if x.strip()]
H = {"apikey": SKEY, "Authorization": f"Bearer {SKEY}"}
NOW = dt.datetime.now(ZoneInfo("Asia/Yerevan"))
TOMORROW = (NOW + dt.timedelta(days=1)).date()

PLAN = {"month": "Ամսական", "year": "Տարեկան", "consult": "Խորհրդատու", "consult_y": "Խորհրդատու (տարեկան)", "consult_pro": "Խորհրդատու PRO", "consult_pro_y": "Խորհրդատու PRO (տարեկան)", "watch": "Մոնիտորինգ (անհատ)", "watch_org": "Մոնիտորինգ (կազմակերպություն)",
        "watch_y": "Մոնիտորինգ (անհատ, տարեկան)", "watch_org_y": "Մոնիտորինգ (կազմակերպություն, տարեկան)"}
T = {
    "hy": dict(
        subj_trial="Ձեր անվճար փորձաշրջանն ավարտվում է վաղը",
        subj_paid="Ձեր բաժանորդագրությունն ավարտվում է վաղը",
        trial="Ձեր {b}-ի անվճար փորձաշրջանն ավարտվում է վաղը՝ {d}։",
        paid="Ձեր {b}-ի բաժանորդագրությունն ավարտվում է վաղը՝ {d}։",
        after="Դրանից հետո ծանուցումներն այլևս չեն գա։ Որպեսզի շարունակեք ստանալ ձեր ոլորտի նոր հայտարարությունները, ընտրեք փաթեթը և վճարեք։",
        btn="Երկարաձգել բաժանորդագրությունը", btn_trial="Ընտրել փաթեթը", hello="Բարև ձեզ", q="Հարցերի դեպքում պատասխանեք այս նամակին։",
        regards="Հարգանքով՝\n{b} թիմ 🩷"),
    "ru": dict(
        subj_trial="Ваш бесплатный пробный период заканчивается завтра",
        subj_paid="Ваша подписка заканчивается завтра",
        trial="Бесплатный пробный период {b} заканчивается завтра, {d}.",
        paid="Ваша подписка на {b} заканчивается завтра, {d}.",
        after="После этого уведомления больше не будут приходить. Чтобы и дальше получать новые объявления по вашим отраслям, выберите тариф и оплатите его.",
        btn="Продлить подписку", btn_trial="Выбрать тариф", hello="Здравствуйте", q="Если есть вопросы, просто ответьте на это письмо.",
        regards="С уважением,\nкоманда {b} 🩷"),
    "en": dict(
        subj_trial="Your free trial ends tomorrow",
        subj_paid="Your subscription ends tomorrow",
        trial="Your {b} free trial ends tomorrow, {d}.",
        paid="Your {b} subscription ends tomorrow, {d}.",
        after="After that, alerts will stop. To keep receiving new notices in your industries, choose a plan and pay for it.",
        btn="Renew subscription", btn_trial="Choose a plan", hello="Hello", q="If you have any questions, just reply to this e-mail.",
        regards="Best regards,\nthe {b} team 🩷"),
}


def get(path):
    r = requests.get(f"{SB}/rest/v1/{path}", headers=H, timeout=30); r.raise_for_status(); return r.json()


def sender():
    m = re.match(r"\s*(.*?)\s*<([^>]+)>", MAIL_FROM)
    return {"name": BRAND, "email": m.group(2) if m else MAIL_FROM}


def mail(to, subject, body_html, text):
    if not (BREVO and to): return False
    r = requests.post("https://api.brevo.com/v3/smtp/email", timeout=60, headers={"api-key": BREVO, "accept": "application/json"},
                      json={"sender": sender(), "to": [{"email": x} for x in to], "subject": subject, "htmlContent": body_html, "textContent": text})
    if r.status_code >= 300: print("brevo", r.status_code, r.text[:200], file=sys.stderr); return False
    return True


def tg(chat, text):
    if not (TG and chat): return False
    r = requests.post(f"https://api.telegram.org/bot{TG}/sendMessage", timeout=30,
                      json={"chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True})
    if r.status_code >= 300: print("telegram", r.status_code, r.text[:200], file=sys.stderr); return False
    return True


def end_of(s):
    """(end date, is_trial) of the subscriber's current access, or (None, None)."""
    today = NOW.date()
    paid = dt.date.fromisoformat(s["paid_until"]) if s.get("paid_until") else None
    trial = dt.date.fromisoformat(s["trial_until"]) if s.get("trial_until") else None
    if paid and paid >= today: return paid, False
    if trial and trial >= today and not paid: return trial, True
    return None, None


def customer_message(s, end, is_trial):
    L = s.get("lang") if s.get("lang") in T else "hy"; t = T[L]
    d = end.strftime("%d.%m.%Y"); url = f"{SITE}/{'' if L == 'hy' else L + '/'}pricing.html"
    t = dict(t, btn=t["btn_trial"]) if is_trial else t
    line = (t["trial"] if is_trial else t["paid"]).format(b=BRAND, d=d)
    subj = f"{BRAND}: " + (t["subj_trial"] if is_trial else t["subj_paid"])
    name = s.get("company") or ""
    hi = f"{t['hello']}{', ' + name if name else ''},"
    regards = t["regards"].format(b=BRAND)
    body = (f'<div style="background:#f3f2f8;padding:24px 12px;font-family:Arial,Helvetica,sans-serif;color:#1d1b2e">'
            f'<div style="max-width:560px;margin:0 auto;background:#ffffff;border:1px solid #e4e1f0;border-radius:12px;padding:28px">'
            f'<img src="{SITE}/logo-128.png" width="44" height="44" alt="{html.escape(BRAND)}" style="border-radius:10px;display:block;margin-bottom:16px">'
            f'<p style="margin:0 0 12px;font-size:16px">{html.escape(hi)}</p>'
            f'<p style="margin:0 0 12px;font-size:17px"><b>{html.escape(line)}</b></p>'
            f'<p style="margin:0 0 20px;font-size:15px;line-height:1.55;color:#5b5870">{html.escape(t["after"])}</p>'
            f'<a href="{url}" style="display:inline-block;background:#4b3aa8;color:#ffffff;text-decoration:none;font-weight:bold;padding:13px 22px;border-radius:8px">{html.escape(t["btn"])}</a>'
            f'<p style="margin:22px 0 0;font-size:14px;color:#5b5870">{html.escape(t["q"])}</p>'
            f'<p style="margin:16px 0 0;font-size:15px;white-space:pre-line">{html.escape(regards)}</p></div></div>')
    text = f"{hi}\n\n{line}\n{t['after']}\n\n{t['btn']}: {url}\n\n{t['q']}\n\n{regards}"
    tgtext = f"⏳ <b>{html.escape(line)}</b>\n\n{html.escape(t['after'])}\n\n<a href=\"{url}\">{html.escape(t['btn'])}</a>\n\n{html.escape(regards)}"
    return subj, body, text, tgtext


def main():
    if not (SB and SKEY):
        print("expiry: secrets not set - skipped"); return 0
    if not (10 <= NOW.hour <= 20):
        print("expiry: outside 10:00-20:59 Yerevan - skipped"); return 0
    subs = get("subscribers?select=id,email,company,phone,plan,lang,status,paid_until,trial_until,telegram_chat_id,expiry_notified"
               f"&or=(paid_until.eq.{TOMORROW},trial_until.eq.{TOMORROW})")
    due = []
    for s in subs:
        if s.get("status") == "paused": continue
        end, is_trial = end_of(s)
        if end != TOMORROW or s.get("expiry_notified") == str(end): continue
        subj, body, text, tgtext = customer_message(s, end, is_trial)
        sent = mail([s["email"]], subj, body, text) if s.get("email") else False
        sent = tg(s.get("telegram_chat_id"), tgtext) or sent
        due.append((s, is_trial, sent))
        requests.patch(f"{SB}/rest/v1/subscribers?id=eq.{s['id']}", headers=H, timeout=30, json={"expiry_notified": str(end)}).raise_for_status()
    if not due:
        print("expiry: nobody ends tomorrow"); return 0
    admins = [a["user_id"] for a in get("admins?select=user_id")]
    rec = get("subscribers?select=email,telegram_chat_id&id=in.(" + ",".join(admins) + ")") if admins else []
    emails = sorted(set(EXTRA)) if EXTRA else sorted({r["email"] for r in rec if r.get("email")})   # ADMIN_EMAIL, when set, replaces the admins' login addresses
    chats = [r["telegram_chat_id"] for r in rec if r.get("telegram_chat_id")]
    rows = [(s.get("company") or s["email"], "փորձաշրջան" if tr else "վճարովի", PLAN.get(s.get("plan"), s.get("plan") or ""),
             s.get("email") or "", s.get("phone") or "—", "ուղարկվեց" if ok else "ՉՈՒՂԱՐԿՎԵՑ") for s, tr, ok in due]
    head = f"Վաղը՝ {TOMORROW.strftime('%d.%m.%Y')}, ավարտվում է {len(due)} բաժանորդի հասանելիությունը"
    admin_url = f"{SITE}/admin.html"
    tbl = "".join("<tr>" + "".join(f'<td style="padding:5px 10px 5px 0;border-bottom:1px solid #e4e1f0">{html.escape(str(c))}</td>' for c in r) + "</tr>" for r in rows)
    body = (f'<div style="font-family:Arial,sans-serif;color:#1d1b2e;max-width:720px"><h2 style="margin:0 0 12px">⏳ {html.escape(head)}</h2>'
            f'<table style="border-collapse:collapse;font-size:14px"><tr style="color:#5b5870"><td>Բաժանորդ</td><td>Տեսակ</td><td>Փաթեթ</td><td>Էլ. փոստ</td><td>Հեռախոս</td><td>Հիշեցում</td></tr>{tbl}</table>'
            f'<p style="color:#5b5870">Բաժանորդներին ուղարկվել է հիշեցում՝ երկարաձգելու հղումով։ <a href="{admin_url}">Բացել ադմին էջը</a></p></div>')
    text = head + "\n" + "\n".join(" · ".join(map(str, r)) for r in rows) + f"\n\n{admin_url}"
    mail(emails, f"⏳ {BRAND}: {head}", body, text)
    msg = f"⏳ <b>{html.escape(head)}</b>\n" + "\n".join(
        f"• <b>{html.escape(r[0])}</b> ({r[1]}, {html.escape(r[2])}) {html.escape(r[4])} — {r[5]}" for r in rows) + f'\n<a href="{admin_url}">Ադմին էջ</a>'
    for c in chats: tg(c, msg)
    print(f"expiry: {len(due)} reminded, admins told ({len(emails)} e-mail, {len(chats)} chat)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
