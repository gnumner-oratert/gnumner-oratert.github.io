#!/usr/bin/env python3
"""Remind subscribers three days and one day before their access ends (and the admins one day before).

Access ends on paid_until for paying subscribers, otherwise on trial_until (the free trial).
When that date is tomorrow (Yerevan time), the subscriber gets an e-mail and, if linked, a Telegram
message in their own language with a link to renew; the admins get one summary message.
The reminder carries the payment details (payee, amount, the transfer reference with the GN- code) and two
buttons: "payment details" and "I have paid" (both open the account page).
Each end date is announced once per reminder (expiry_notified3 / expiry_notified). Messages go out only between
10:00 and 20:59 Yerevan time, so nobody is woken up at night.

Runs every 30 minutes from .github/workflows/telegram.yml.
Environment: SUPABASE_URL, SUPABASE_SERVICE_KEY, BREVO_API_KEY, MAIL_FROM, TELEGRAM_BOT_TOKEN,
             SITE_URL, BRAND, ADMIN_EMAIL (optional, comma-separated)
"""
import datetime as dt, html, os, re, sys
from zoneinfo import ZoneInfo
import requests
import paycommon as pc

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
IN3 = (NOW + dt.timedelta(days=3)).date()

PLAN = {"month": "Ամսական", "year": "Տարեկան", "consult": "Խորհրդատու", "consult_y": "Խորհրդատու (տարեկան)", "consult_pro": "Խորհրդատու PRO", "consult_pro_y": "Խորհրդատու PRO (տարեկան)", "acc": "Հաշվապահ", "acc_y": "Հաշվապահ (տարեկան)", "watch": "Մոնիտորինգ (անհատ)", "watch_org": "Մոնիտորինգ (կազմակերպություն)",
        "watch_y": "Մոնիտորինգ (անհատ, տարեկան)", "watch_org_y": "Մոնիտորինգ (կազմակերպություն, տարեկան)"}
T = {
    "hy": dict(
        subj_trial="Ձեր անվճար փորձաշրջանն ավարտվում է վաղը",
        subj_paid="Ձեր բաժանորդագրությունն ավարտվում է վաղը",
        trial="Ձեր {b}-ի անվճար փորձաշրջանն ավարտվում է վաղը՝ {d}։",
        paid="Ձեր {b}-ի բաժանորդագրությունն ավարտվում է վաղը՝ {d}։",
        subj_trial3="Ձեր անվճար փորձաշրջանն ավարտվում է 3 օրից",
        subj_paid3="Ձեր բաժանորդագրությունն ավարտվում է 3 օրից",
        trial3="Ձեր {b}-ի անվճար փորձաշրջանն ավարտվում է 3 օրից՝ {d}։",
        paid3="Ձեր {b}-ի բաժանորդագրությունն ավարտվում է 3 օրից՝ {d}։",
        pay_head="Վճարման տվյալներ", payee="Ստացող", tin="ՀՎՀՀ", bank="Բանկ", account="Հաշվեհամար", amount="Գումար", ref="Նպատակ",
        ref_note="Նպատակը գրեք ճիշտ այսպես, որ վճարումն արագ գտնենք։ Փոխանցումից հետո սեղմեք «Վճարել եմ»։",
        b_details="💳 Վճարման տվյալներ", b_paid="✅ Վճարել եմ",
        after="Դրանից հետո ծանուցումներն այլևս չեն գա։ Որպեսզի շարունակեք ստանալ ձեր ոլորտի նոր հայտարարությունները, ընտրեք փաթեթը և վճարեք։",
        btn="Երկարաձգել բաժանորդագրությունը", btn_trial="Ընտրել փաթեթը", hello="Բարև ձեզ", q="Հարցերի դեպքում պատասխանեք այս նամակին։",
        val_head="Ձեր փորձաշրջանը թվերով",
        val_n="Փորձաշրջանի ընթացքում ստացել եք {n} հայտարարություն ձեր ոլորտներով՝ {days} ծանուցումով։",
        val_f="Դրանցից {f}-ում AI-ը գտել է խտրական բնութագիր (կոնկրետ ապրանքանիշ առանց «կամ համարժեք»-ի)։",
        val_o="{o} մրցույթի վերջնաժամկետը դեռ չի անցել. դեռ կարող եք մասնակցել։",
        rate_head="Ինչպե՞ս եք գնահատում ծառայությունը",
        rate_note="Սեղմեք աստղերից մեկին (1՝ շատ վատ, 5՝ գերազանց)։ Ձեր կարծիքն օգնում է մեզ ծառայությունը լավացնել։",
        regards="Հարգանքով՝\n{b} թիմ 🩷"),
    "ru": dict(
        subj_trial="Ваш бесплатный пробный период заканчивается завтра",
        subj_paid="Ваша подписка заканчивается завтра",
        trial="Бесплатный пробный период {b} заканчивается завтра, {d}.",
        paid="Ваша подписка на {b} заканчивается завтра, {d}.",
        subj_trial3="Ваш бесплатный пробный период заканчивается через 3 дня",
        subj_paid3="Ваша подписка заканчивается через 3 дня",
        trial3="Бесплатный пробный период {b} заканчивается через 3 дня, {d}.",
        paid3="Ваша подписка на {b} заканчивается через 3 дня, {d}.",
        pay_head="Реквизиты для оплаты", payee="Получатель", tin="ИНН (ՀՎՀՀ)", bank="Банк", account="Счёт", amount="Сумма", ref="Назначение",
        ref_note="Укажите назначение именно так, чтобы мы быстро нашли платёж. После перевода нажмите «Я оплатил».",
        b_details="💳 Реквизиты", b_paid="✅ Я оплатил",
        after="После этого уведомления больше не будут приходить. Чтобы и дальше получать новые объявления по вашим отраслям, выберите тариф и оплатите его.",
        btn="Продлить подписку", btn_trial="Выбрать тариф", hello="Здравствуйте", q="Если есть вопросы, просто ответьте на это письмо.",
        val_head="Ваш пробный период в цифрах",
        val_n="За пробный период вы получили {n} объявлений по вашим отраслям в {days} уведомлениях.",
        val_f="В {f} из них ИИ нашёл дискриминационное ТЗ (конкретный бренд без «или эквивалент»).",
        val_o="По {o} закупкам срок подачи ещё не истёк: вы ещё успеваете участвовать.",
        rate_head="Как вы оцениваете сервис?",
        rate_note="Нажмите на одну из звёзд (1 — очень плохо, 5 — отлично). Ваше мнение помогает нам стать лучше.",
        regards="С уважением,\nкоманда {b} 🩷"),
    "en": dict(
        subj_trial="Your free trial ends tomorrow",
        subj_paid="Your subscription ends tomorrow",
        trial="Your {b} free trial ends tomorrow, {d}.",
        paid="Your {b} subscription ends tomorrow, {d}.",
        subj_trial3="Your free trial ends in 3 days",
        subj_paid3="Your subscription ends in 3 days",
        trial3="Your {b} free trial ends in 3 days, {d}.",
        paid3="Your {b} subscription ends in 3 days, {d}.",
        pay_head="Payment details", payee="Payee", tin="Tax ID", bank="Bank", account="Account", amount="Amount", ref="Reference",
        ref_note="Use exactly this reference so we can find the payment quickly. After the transfer, press «I have paid».",
        b_details="💳 Payment details", b_paid="✅ I have paid",
        after="After that, alerts will stop. To keep receiving new notices in your industries, choose a plan and pay for it.",
        btn="Renew subscription", btn_trial="Choose a plan", hello="Hello", q="If you have any questions, just reply to this e-mail.",
        val_head="Your trial in numbers",
        val_n="During the trial you received {n} notices in your industries, in {days} alerts.",
        val_f="In {f} of them the AI found a biased specification (a brand with no \"or equivalent\").",
        val_o="{o} tenders are still open: you can still bid.",
        rate_head="How would you rate the service?",
        rate_note="Tap one of the stars (1 — very poor, 5 — excellent). Your opinion helps us improve.",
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


def tg(chat, text, buttons=None):
    if not (TG and chat): return False
    body = {"chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
    if buttons:   # one row of (text, url) pairs, or a list of such rows
        rows = buttons if isinstance(buttons[0], list) else [buttons]
        body["reply_markup"] = {"inline_keyboard": [[{"text": t, "url": u} for t, u in row] for row in rows]}
    r = requests.post(f"https://api.telegram.org/bot{TG}/sendMessage", timeout=30, json=body)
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


def trial_value(s):
    """What the trial gave this subscriber: alert days, notices sent, AI flags among them, still-open ones. None if nothing."""
    try:
        rows = get(f"sends?select=day,n,keys&subscriber_id=eq.{s['id']}")
        keys = sorted({k for r in rows for k in (r.get("keys") or [])})
        if not keys: return None
        nts = []
        for i in range(0, len(keys), 60):
            q = ",".join('"' + k.replace('"', '') + '"' for k in keys[i:i + 60])
            nts += get("notices?select=v,dl&key=in.(" + requests.utils.quote(q, safe=',"') + ")")
        now = NOW.strftime("%Y-%m-%d %H:%M")
        return {"days": len(rows), "n": len(keys), "f": sum(1 for t in nts if t.get("v") == "risk"),
                "o": sum(1 for t in nts if re.match(r"\d{4}-\d{2}-\d{2}", t.get("dl") or "") and t["dl"] > now)}
    except Exception as ex:
        print("trial_value:", ex, file=sys.stderr); return None


def rated(s):
    try: return bool(get(f"service_ratings?select=rating&subscriber_id=eq.{s['id']}"))
    except Exception: return True   # table missing or error: do not ask


def customer_message(s, end, is_trial, days=1):
    L = s.get("lang") if s.get("lang") in T else "hy"; t = T[L]
    d = end.strftime("%d.%m.%Y"); base = f"{SITE}/{'' if L == 'hy' else L + '/'}"
    url = base + "pricing.html"
    t = dict(t, btn=t["btn_trial"]) if is_trial else t
    k = ("trial" if is_trial else "paid") + ("3" if days == 3 else "")
    line = t[k].format(b=BRAND, d=d)
    subj = f"{BRAND}: " + t["subj_" + k]
    name = s.get("company") or s.get("full_name") or ""
    hi = f"{t['hello']}{', ' + name if name else ''},"
    regards = t["regards"].format(b=BRAND)
    payee = pc.config(SITE)["payee"]
    buttons = [(t["b_details"], base + "account.html#paybox"), (t["b_paid"], base + "account.html#paid")]
    rows = []
    if payee:
        rows = [(t["payee"], payee.get("name", "")), (t["tin"], payee.get("tin", "")), (t["bank"], payee.get("bank", "")),
                (t["account"], payee.get("account", "")), (t["amount"], pc.amd(pc.price_of(s, SITE, NOW.date()))), (t["ref"], pc.purpose(s))]
    e = html.escape
    box = ""
    val = trial_value(s) if (is_trial and days == 3) else None
    vlines = []
    if val:
        vlines.append(t["val_n"].format(days=val["days"], n=val["n"]))
        if val["f"]: vlines.append(t["val_f"].format(f=val["f"]))
        if val["o"]: vlines.append(t["val_o"].format(o=val["o"]))
    ask = is_trial and days == 3 and s.get("unsub_token") and not rated(s)
    rate = lambda r, src: f"{base}rate.html?t={s['unsub_token']}&r={r}&s={src}"
    vbox = (f'<div style="margin:0 0 20px;padding:14px 16px;background:#eef7f2;border:1px solid #cfe8db;border-radius:10px">'
            f'<b style="color:#1d7a52">{e(t["val_head"])}</b>'
            + "".join(f'<p style="margin:6px 0 0;font-size:15px">{e(x)}</p>' for x in vlines) + '</div>') if vlines else ""
    rbox = (f'<div style="margin:22px 0 0;padding:16px;border:1px solid #e4e1f0;border-radius:10px;text-align:center">'
            f'<b style="font-size:16px">{e(t["rate_head"])}</b><div style="margin:10px 0 6px">'
            + "".join(f'<a href="{rate(r, "email")}" style="display:inline-block;margin:0 3px;padding:8px 10px;border:1px solid #e4e1f0;border-radius:8px;'
                      f'text-decoration:none;color:#e0a100;font-size:22px;line-height:1">{"★" * r}<br><span style="font-size:12px;color:#5b5870">{r}</span></a>' for r in range(1, 6))
            + f'</div><p style="margin:0;font-size:13px;color:#5b5870">{e(t["rate_note"])}</p></div>') if ask else ""
    if rows:
        box = (f'<div style="margin:0 0 20px;padding:14px 16px;background:#f6f5fb;border:1px solid #e4e1f0;border-radius:10px">'
               f'<b style="color:#4b3aa8">{e(t["pay_head"])}</b><table style="margin-top:6px;font-size:14px;border-collapse:collapse">'
               + "".join(f'<tr><td style="padding:3px 14px 3px 0;color:#5a5770;white-space:nowrap;vertical-align:top">{e(a)}</td><td style="padding:3px 0"><b>{e(b)}</b></td></tr>' for a, b in rows)
               + f'</table><p style="margin:8px 0 0;font-size:13px;color:#5a5770">{e(t["ref_note"])}</p></div>')
    btn = lambda label, href, main: (f'<a href="{href}" style="display:inline-block;margin:0 8px 8px 0;background:{"#4b3aa8" if main else "#ece9fb"};'
                                     f'color:{"#ffffff" if main else "#4b3aa8"};text-decoration:none;font-weight:bold;padding:12px 20px;border-radius:8px">{e(label)}</a>')
    body = (f'<div style="background:#f3f2f8;padding:24px 12px;font-family:Arial,Helvetica,sans-serif;color:#1d1b2e">'
            f'<div style="max-width:560px;margin:0 auto;background:#ffffff;border:1px solid #e4e1f0;border-radius:12px;padding:28px">'
            f'<img src="{SITE}/logo-128.png" width="44" height="44" alt="{e(BRAND)}" style="border-radius:10px;display:block;margin-bottom:16px">'
            f'<p style="margin:0 0 12px;font-size:16px">{e(hi)}</p>'
            f'<p style="margin:0 0 12px;font-size:17px"><b>{e(line)}</b></p>'
            f'<p style="margin:0 0 20px;font-size:15px;line-height:1.55;color:#5b5870">{e(t["after"])}</p>'
            + vbox + box
            + (btn(buttons[1][0], buttons[1][1], True) + btn(buttons[0][0], buttons[0][1], False) if rows else btn(t["btn"], url, True))
            + rbox
            + f'<p style="margin:22px 0 0;font-size:14px;color:#5b5870">{e(t["q"])}</p>'
            f'<p style="margin:16px 0 0;font-size:15px;white-space:pre-line">{e(regards)}</p></div></div>')
    details = "\n".join(f"{a}: {b}" for a, b in rows)
    vtext = (t["val_head"] + "\n" + "\n".join(vlines) + "\n\n") if vlines else ""
    rtext = (f"\n\n{t['rate_head']}\n" + "\n".join(f"{r}/5: {rate(r, 'email')}" for r in range(1, 6))) if ask else ""
    text = f"{hi}\n\n{line}\n{t['after']}\n\n" + vtext + (f"{t['pay_head']}\n{details}\n{t['ref_note']}\n\n{t['b_paid']}: {buttons[1][1]}" if rows else f"{t['btn']}: {url}") + rtext + f"\n\n{t['q']}\n\n{regards}"
    tg_details = "\n".join(f"{e(a)}: <b>{e(b)}</b>" if a != t["ref"] else f"{e(a)}: <code>{e(b)}</code>" for a, b in rows)
    tgval = (f"📊 <b>{e(t['val_head'])}</b>\n" + "\n".join(e(x) for x in vlines) + "\n\n") if vlines else ""
    tgtext = (f"⏳ <b>{e(line)}</b>\n\n{e(t['after'])}\n\n" + tgval + (f"<b>{e(t['pay_head'])}</b>\n{tg_details}\n\n{e(t['ref_note'])}" if rows else f'<a href="{url}">{e(t["btn"])}</a>')
              + (f"\n\n⭐ <b>{e(t['rate_head'])}</b>" if ask else "") + f"\n\n{e(regards)}")
    kb = buttons if rows else [(t["btn"], url)]
    if ask: kb = [kb, [(f"{r}⭐", rate(r, "telegram")) for r in range(1, 6)]]
    return subj, body, text, tgtext, kb


def main():
    if not (SB and SKEY):
        print("expiry: secrets not set - skipped"); return 0
    if not (10 <= NOW.hour <= 20):
        print("expiry: outside 10:00-20:59 Yerevan - skipped"); return 0
    subs = get("subscribers?select=id,email,company,full_name,tin,phone,plan,lang,status,paid_until,trial_until,telegram_chat_id,"
               "expiry_notified,expiry_notified3,pay_code,launch,launch_until,unsub_token"
               f"&or=(paid_until.eq.{TOMORROW},trial_until.eq.{TOMORROW},paid_until.eq.{IN3},trial_until.eq.{IN3})")
    due, early = [], 0
    for s in subs:
        if s.get("status") == "paused": continue
        end, is_trial = end_of(s)
        if end == IN3 and s.get("expiry_notified3") != str(end):
            days, field = 3, "expiry_notified3"
        elif end == TOMORROW and s.get("expiry_notified") != str(end):
            days, field = 1, "expiry_notified"
        else:
            continue
        subj, body, text, tgtext, buttons = customer_message(s, end, is_trial, days)
        sent = mail([s["email"]], subj, body, text) if s.get("email") else False
        sent = tg(s.get("telegram_chat_id"), tgtext, buttons) or sent
        requests.patch(f"{SB}/rest/v1/subscribers?id=eq.{s['id']}", headers=H, timeout=30, json={field: str(end)}).raise_for_status()
        if days == 1: due.append((s, is_trial, sent))
        else: early += 1
    if early: print(f"expiry: {early} three-day reminder(s) sent")
    if not due:
        print("expiry: nobody ends tomorrow"); return 0
    admins = [a["user_id"] for a in get("admins?select=user_id")]
    rec = get("subscribers?select=email,telegram_chat_id&id=in.(" + ",".join(admins) + ")") if admins else []
    emails = sorted(set(EXTRA)) if EXTRA else sorted({r["email"] for r in rec if r.get("email")})   # ADMIN_EMAIL, when set, replaces the admins' login addresses
    chats = [r["telegram_chat_id"] for r in rec if r.get("telegram_chat_id")]
    rows = [(s.get("company") or s.get("full_name") or s["email"], "փորձաշրջան" if tr else "վճարովի", PLAN.get(s.get("plan"), s.get("plan") or ""),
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
