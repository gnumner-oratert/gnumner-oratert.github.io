#!/usr/bin/env python3
""""I have paid" claims: tell the admins about new claims, tell subscribers about the decision.

1. A new pending claim (payment_claims.admin_notified = false) -> one Telegram message and one e-mail to the admins
   with the payer, amount (and the expected amount), payment date, the transfer reference and a link to the admin page.
2. A confirmed / rejected claim (client_notified = false) -> e-mail and Telegram to the subscriber in their language.

Runs from .github/workflows/telegram.yml; a new claim or a decision starts that workflow right away (Supabase trigger).
Environment: SUPABASE_URL, SUPABASE_SERVICE_KEY, BREVO_API_KEY, MAIL_FROM, TELEGRAM_BOT_TOKEN, SITE_URL, BRAND, ADMIN_EMAIL
"""
import datetime as dt, html, os, sys
from zoneinfo import ZoneInfo
import requests
import paycommon as pc
from expiry import mail, tg, H, SB, SKEY, SITE, BRAND, EXTRA

NOW = dt.datetime.now(ZoneInfo("Asia/Yerevan"))
SEL = "id,subscriber_id,pay_code,plan,amount,paid_on,note,status,reason,created_at"
SUBF = "id,email,company,full_name,tin,phone,plan,lang,paid_until,trial_until,telegram_chat_id,pay_code,launch,launch_until"
T = {
    "hy": dict(ok_subj="Վճարումը հաստատված է", ok="Ձեր {a} վճարումը ստացել ենք։ Բաժանորդագրությունը վճարված է մինչև {d}։ Շնորհակալություն։",
               no_subj="Վճարումը չգտանք", no="Ձեր նշած {a} վճարումը ({p}) դեռ չենք գտել մեր հաշվում։",
               no2="Ստուգեք փոխանցումը և նպատակը, ապա նորից սեղմեք «Վճարել եմ», կամ պատասխանեք այս նամակին։",
               why="Պատճառ", btn="Բացել իմ էջը", b_paid="✅ Վճարել եմ", regards="Հարգանքով՝\n{b} թիմ 🩷"),
    "ru": dict(ok_subj="Платёж подтверждён", ok="Мы получили ваш платёж {a}. Подписка оплачена до {d}. Спасибо!",
               no_subj="Платёж не найден", no="Ваш платёж {a} ({p}) пока не поступил на наш счёт.",
               no2="Проверьте перевод и назначение, затем снова нажмите «Я оплатил» или ответьте на это письмо.",
               why="Причина", btn="Открыть кабинет", b_paid="✅ Я оплатил", regards="С уважением,\nкоманда {b} 🩷"),
    "en": dict(ok_subj="Payment confirmed", ok="We have received your payment of {a}. Your subscription is paid until {d}. Thank you!",
               no_subj="Payment not found", no="We have not found your payment of {a} ({p}) on our account yet.",
               no2="Please check the transfer and its reference, then press «I have paid» again, or reply to this e-mail.",
               why="Reason", btn="Open my account", b_paid="✅ I have paid", regards="Best regards,\nthe {b} team 🩷"),
}


def get(path):
    r = requests.get(f"{SB}/rest/v1/{path}", headers=H, timeout=30); r.raise_for_status(); return r.json()


def patch(cid, body):
    requests.patch(f"{SB}/rest/v1/payment_claims?id=eq.{cid}", headers=H, timeout=30, json=body).raise_for_status()


def ddmmyyyy(d): return dt.date.fromisoformat(str(d)[:10]).strftime("%d.%m.%Y") if d else "—"


def admins():
    ids = [a["user_id"] for a in get("admins?select=user_id")]
    rec = get("subscribers?select=email,telegram_chat_id&id=in.(" + ",".join(ids) + ")") if ids else []
    emails = sorted(set(EXTRA)) if EXTRA else sorted({r["email"] for r in rec if r.get("email")})
    return emails, [r["telegram_chat_id"] for r in rec if r.get("telegram_chat_id")]


def tell_admins(claims, subs):
    emails, chats = admins()
    url = f"{SITE}/admin.html#payments"; e = html.escape
    for c in claims:
        s = subs.get(c["subscriber_id"], {})
        sub = dict(s, plan=c.get("plan") or s.get("plan"), pay_code=c.get("pay_code") or s.get("pay_code"))
        want = pc.price_of(sub, SITE, NOW.date())
        who = s.get("company") or s.get("full_name") or s.get("email") or "—"
        amount = pc.amd(c["amount"]) + ("" if c["amount"] == want else f" (սպասվում էր {pc.amd(want)})")
        lines = [("Ով", who + (f", ՀՎՀՀ {s['tin']}" if s.get("tin") else "")), ("Գումար", amount), ("Վճարման օր", ddmmyyyy(c["paid_on"])),
                 ("Նպատակը քաղվածքում", pc.purpose(sub)), ("Կապ", " · ".join(x for x in (s.get("email"), s.get("phone")) if x))]
        if c.get("note"): lines.append(("Մեկնաբանություն", c["note"]))
        head = f"💳 Նոր «Վճարել եմ» հայտ՝ {who}"
        msg = f"<b>{e(head)}</b>\n" + "\n".join(f"{e(a)}: <b>{e(b)}</b>" for a, b in lines) + "\n\nՍտուգեք քաղվածքում և հաստատեք ադմին էջում։"
        for ch in chats: tg(ch, msg, [("Բացել «Վճարումներ»", url)])
        body = (f'<div style="font-family:Arial,sans-serif;color:#1d1b2e;max-width:640px"><h2 style="margin:0 0 12px">{e(head)}</h2><table style="font-size:15px">'
                + "".join(f'<tr><td style="padding:4px 14px 4px 0;color:#5b5870">{e(a)}</td><td><b>{e(b)}</b></td></tr>' for a, b in lines)
                + f'</table><p><a href="{url}" style="display:inline-block;background:#4b3aa8;color:#fff;text-decoration:none;font-weight:bold;padding:11px 18px;border-radius:8px">Բացել «Վճարումներ»</a></p></div>')
        mail(emails, f"{BRAND}: {head}", body, head + "\n" + "\n".join(f"{a}: {b}" for a, b in lines) + f"\n\n{url}")
        patch(c["id"], {"admin_notified": True})
    if claims: print(f"pay_claims: admins told about {len(claims)} claim(s)")


def tell_clients(claims, subs):
    e = html.escape
    for c in claims:
        s = subs.get(c["subscriber_id"])
        if not s: patch(c["id"], {"client_notified": True}); continue
        L = s.get("lang") if s.get("lang") in T else "hy"; t = T[L]
        base = f"{SITE}/{'' if L == 'hy' else L + '/'}"
        ok = c["status"] == "confirmed"
        if ok:
            subj, lines = t["ok_subj"], [t["ok"].format(a=pc.amd(c["amount"]), d=ddmmyyyy(s.get("paid_until")))]
            buttons = [(t["btn"], base + "account.html")]
        else:
            subj = t["no_subj"]
            lines = [t["no"].format(a=pc.amd(c["amount"]), p=ddmmyyyy(c["paid_on"]))]
            if c.get("reason"): lines.append(f"{t['why']}: {c['reason']}")
            lines.append(t["no2"])
            buttons = [(t["b_paid"], base + "account.html#paid")]
        regards = t["regards"].format(b=BRAND)
        name = s.get("company") or s.get("full_name") or ""
        body = (f'<div style="background:#f3f2f8;padding:24px 12px;font-family:Arial,Helvetica,sans-serif;color:#1d1b2e">'
                f'<div style="max-width:560px;margin:0 auto;background:#ffffff;border:1px solid #e4e1f0;border-radius:12px;padding:28px">'
                f'<img src="{SITE}/logo-128.png" width="44" height="44" alt="{e(BRAND)}" style="border-radius:10px;display:block;margin-bottom:16px">'
                + (f'<p style="margin:0 0 12px;font-size:16px">{e(name)},</p>' if name else "")
                + "".join(f'<p style="margin:0 0 12px;font-size:{17 if i == 0 else 15}px">{"<b>" if i == 0 else ""}{e(x)}{"</b>" if i == 0 else ""}</p>' for i, x in enumerate(lines))
                + f'<a href="{buttons[0][1]}" style="display:inline-block;margin-top:8px;background:#4b3aa8;color:#ffffff;text-decoration:none;font-weight:bold;padding:12px 20px;border-radius:8px">{e(buttons[0][0])}</a>'
                f'<p style="margin:20px 0 0;font-size:15px;white-space:pre-line">{e(regards)}</p></div></div>')
        text = "\n\n".join(lines) + f"\n\n{buttons[0][0]}: {buttons[0][1]}\n\n{regards}"
        icon = "✅" if ok else "⚠️"
        sent = mail([s["email"]], f"{icon} {BRAND}: {subj}", body, text) if s.get("email") else False
        sent = tg(s.get("telegram_chat_id"), f"{icon} <b>{e(lines[0])}</b>" + "".join(f"\n\n{e(x)}" for x in lines[1:]), buttons) or sent
        patch(c["id"], {"client_notified": True})
        print(f"pay_claims: subscriber told ({c['status']}, sent={sent})")


def main():
    if not (SB and SKEY):
        print("pay_claims: secrets not set - skipped"); return 0
    new = get(f"payment_claims?select={SEL}&status=eq.pending&admin_notified=is.false&order=created_at")
    done = get(f"payment_claims?select={SEL}&status=in.(confirmed,rejected)&client_notified=is.false&order=created_at")
    ids = sorted({c["subscriber_id"] for c in new + done})
    subs = {s["id"]: s for s in get(f"subscribers?select={SUBF}&id=in.({','.join(ids)})")} if ids else {}
    tell_admins(new, subs)
    tell_clients(done, subs)
    if not (new or done): print("pay_claims: nothing to do")
    return 0


if __name__ == "__main__":
    sys.exit(main())
