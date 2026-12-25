#!/usr/bin/env python3
"""One-off e-mail: subscribers who signed up with the short form (25 Dec 2026, before company / TIN or a full name
became required) are asked to complete their profile on «Իմ էջ», so the payment can be made out correctly.

  python3 profile_reminder.py preview   write profile_reminder.html (nothing is sent, no database needed)
  python3 profile_reminder.py test      send only to the admins (ADMIN_EMAIL or the admins table)
  python3 profile_reminder.py send      send to every subscriber whose profile is still incomplete and who signed up
                                        on 25 Dec 2026 from 18:00 Yerevan time (the short form)

Environment: SUPABASE_URL, SUPABASE_SERVICE_KEY, BREVO_API_KEY, MAIL_FROM, SITE_URL, BRAND, ADMIN_EMAIL.
Nothing is written to the database; the log lists each recipient (e-mail masked) and the result.
"""
import sys

MODE = (sys.argv[1:] or ["preview"])[0]
sys.argv = sys.argv[:1]          # notify.py reads sys.argv[1] as its day
import notify as N
from notify import e

SINCE = "2026-12-25T14:00:00Z"   # 18:00 Yerevan: the short sign-up form went live after this
PHONE = "+374 95 12 21 96"


def render(email):
    V, INK, MUTE = N.VIOLET, N.INK, N.MUTE
    acc = N.site("hy") + "/account.html"
    inner = f"""
<p style="margin:10px 0 0;font-size:15px;line-height:1.6">Շնորհակալություն GnumnerAI-ում գրանցվելու համար։ Ձեր ծանուցումներն արդեն աշխատում են։</p>
<p style="margin:12px 0 0;font-size:15px;line-height:1.6">Խնդրում ենք «Իմ էջը»-ում լրացնել պրոֆիլը՝ կազմակերպության անվանումը և ՀՎՀՀ-ն, իսկ եթե ֆիզիկական անձ եք՝ անուն-ազգանունը։
Այս տվյալները պետք են, որ փորձաշրջանից հետո վճարումը ճիշտ ձևակերպենք։ Դա կտևի մեկ րոպե։</p>
<p style="margin:18px 0 0"><a href="{acc}" style="display:inline-block;background:{V};color:#ffffff;text-decoration:none;font-weight:700;font-size:15px;padding:11px 20px;border-radius:8px">Լրացնել պրոֆիլը</a></p>
<p style="margin:16px 0 0;font-size:14px;color:{MUTE}">Հարցեր ունե՞ք։ Պատասխանեք այս նամակին։</p>"""
    sign = (f'<p style="margin:28px 0 0;font-size:15px;line-height:1.6;color:{INK}"><b>Հարգանքով՝<br>GnumnerAI թիմ</b><br>'
            f'<b><a href="https://gnumnerai.am" style="color:{V}">gnumnerai.am</a> · {PHONE}</b></p>')
    body = N.shell("hy", "Լրացրեք Ձեր պրոֆիլը՝ 1 րոպե", "", inner,
                   e(f"Դուք ստացել եք այս նամակը, քանի որ գրանցվել եք gnumnerai.am կայքում ({email})։"))
    body = body.replace(N.regards_html("hy"), sign)
    body = body.replace('<h1 style="font-size:22px', f'<p style="margin:0 0 16px;font-size:15px;line-height:1.6;color:{INK}"><b>Հարգելի բաժանորդ,</b></p><h1 style="font-size:22px', 1)
    text = "\n".join(["Հարգելի բաժանորդ,", "", "Լրացրեք Ձեր պրոֆիլը՝ 1 րոպե", "",
                      "Շնորհակալություն GnumnerAI-ում գրանցվելու համար։ Ձեր ծանուցումներն արդեն աշխատում են։",
                      "Խնդրում ենք «Իմ էջը»-ում լրացնել պրոֆիլը՝ կազմակերպության անվանումը և ՀՎՀՀ-ն, իսկ եթե ֆիզիկական անձ եք՝ անուն-ազգանունը։ "
                      "Այս տվյալները պետք են, որ փորձաշրջանից հետո վճարումը ճիշտ ձևակերպենք։ Դա կտևի մեկ րոպե։", "", acc, "",
                      "Հարցեր ունե՞ք։ Պատասխանեք այս նամակին։", "", "Հարգանքով՝", "GnumnerAI թիմ", f"gnumnerai.am · {PHONE}"])
    return "GnumnerAI․ լրացրեք Ձեր պրոֆիլը՝ 1 րոպե", body, text


def incomplete(s):
    if s.get("plan") in ("watch", "watch_y"): return False
    return not s.get("full_name") if s.get("entity") == "person" else not (s.get("company") and s.get("tin"))


def mask(m):
    a, _, d = (m or "").partition("@")
    return (a[:2] + "***@" + d) if d else "***"


def main():
    if MODE == "preview":
        subject, body, _ = render("demo@example.am")
        open("profile_reminder.html", "w", encoding="utf8").write(body); print(subject); return 0
    if not (N.SB and N.SKEY and N.BREVO):
        print("profile_reminder: secrets not set"); return 1
    if MODE == "test":
        import new_signups as NS
        to = [(m, N.site("hy") + "/account.html") for m in NS.admin_targets()[0]]
    elif MODE == "send":
        subs = N.sb_get("subscribers?select=email,plan,entity,company,tin,full_name,status,unsub_token&created_at=gte." + SINCE)
        to = [(s["email"], f"{N.site('hy')}/unsub.html?t={s.get('unsub_token', '')}") for s in subs
              if incomplete(s) and s.get("status") != "paused" and s.get("email")]
    else:
        print("usage: profile_reminder.py preview|test|send"); return 1
    bad = 0
    for m, unsub in to:
        subject, body, text = render(m)
        ok = N.send_mail(m, subject, body, text, unsub)
        bad += not ok
        print(f"profile_reminder: {mask(m)} {'sent' if ok else 'FAILED'}")
    print(f"profile_reminder: {len(to) - bad} sent, {bad} failed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
