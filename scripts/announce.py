"""One-off announcement to subscribers: region (marz) choice in «Իմ էջ» (25 Dec 2026).

  python3 announce.py test   - send only to the admins (their e-mail and Telegram), to check the look
  python3 announce.py send   - send to every active or trial subscriber who gets tender alerts
                               (not «Հաշվապահ», not paused / expired / blocked); e-mail only if e-mail alerts are on

Environment: SUPABASE_URL, SUPABASE_SERVICE_KEY, BREVO_API_KEY, MAIL_FROM, TELEGRAM_BOT_TOKEN, SITE_URL, BRAND, ADMIN_EMAIL.
Nothing is written to the database; the log lists each recipient (e-mail masked) and the result.
"""
import datetime as dt, html, os, re, sys, time
import requests

SB = os.environ.get("SUPABASE_URL", "").rstrip("/")
SKEY = os.environ.get("SUPABASE_SERVICE_KEY", "")
BREVO = os.environ.get("BREVO_API_KEY", "")
TG = os.environ.get("TELEGRAM_BOT_TOKEN", "")
MAIL_FROM = os.environ.get("MAIL_FROM", "") or "GnumnerAI <info@gnumnerai.am>"
SITE = (os.environ.get("SITE_URL", "") or "https://gnumnerai.am").rstrip("/")
BRAND = os.environ.get("BRAND", "") or "GnumnerAI"
EXTRA = [x.strip() for x in os.environ.get("ADMIN_EMAIL", "").split(",") if x.strip()]
H = {"apikey": SKEY, "Authorization": f"Bearer {SKEY}"}
TODAY = str((dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=4)).date())
ACC = ("acc", "acc_y")
PHONE = "+374 95 12 21 96"
e = html.escape

T = {
    "hy": dict(
        subj=f"{BRAND}. ընտրեք Ձեր մարզերը",
        hi="Հարգելի {n},", hi0="Հարգելի բաժանորդ,",
        h1="Նորություն. ընտրեք, թե որ մարզերի մրցույթներն եք ուզում ստանալ",
        p1="Այսուհետ յուրաքանչյուր մրցույթի կողքին նշված է նաև մարզը՝ նամակում, Telegram-ում և կայքում (📍 Երևան, 📍 Սյունիք և այլն)։",
        p2="Եթե աշխատում եք միայն որոշ մարզերում, կարող եք ստանալ միայն դրանց մրցույթները.",
        steps=["մտեք «Իմ էջ» → «Կարգավորումներ»,", "«Մարզեր» բաժնում ընտրեք «Միայն ընտրված մարզերը» և նշեք Ձեզ անհրաժեշտ մարզերը,", "սեղմեք «Պահպանել»։"],
        box="Եթե ոչինչ չփոխեք, կշարունակեք ստանալ ամբողջ Հայաստանի մրցույթները։ Այն մրցույթները, որոնց մարզը պարզ չէ (օրինակ՝ նախարարության գնում՝ առանց մատակարարման վայրի), միշտ կուղարկվեն, որ ոչինչ բաց չթողնեք։",
        p3="Մարզերի ընտրությունը ներառված է Ձեր փաթեթում՝ առանց հավելավճարի։",
        btn="Ընտրել մարզերը", q="Հարցերի դեպքում պատասխանեք այս նամակին կամ զանգահարեք։",
        bye=["Հարգանքով,", f"{BRAND} թիմ"],
        foot=f"Դուք ստանում եք այս նամակը որպես {BRAND}-ի բաժանորդ։",
        tg="📍 <b>Նորություն.</b> այսուհետ յուրաքանչյուր մրցույթի կողքին նշված է մարզը։ «Իմ էջ» → «Կարգավորումներ» → «Մարզեր» բաժնում կարող եք ընտրել միայն Ձեզ անհրաժեշտ մարզերը։ Եթե ոչինչ չփոխեք, կստանաք ամբողջ Հայաստանի մրցույթները, իսկ «մարզը պարզ չէ» մրցույթները միշտ կուղարկվեն։"),
    "ru": dict(
        subj=f"{BRAND}: выберите свои регионы",
        hi="Уважаемые {n},", hi0="Уважаемый подписчик,",
        h1="Новое: выберите, из каких регионов получать тендеры",
        p1="Теперь рядом с каждым тендером указан и регион — в письме, в Telegram и на сайте (📍 Ереван, 📍 Сюник и т. д.).",
        p2="Если Вы работаете только в некоторых регионах, можно получать тендеры только из них:",
        steps=["откройте «Личный кабинет» → «Настройки»,", "в разделе «Регионы» выберите «Только выбранные регионы» и отметьте нужные,", "нажмите «Сохранить»."],
        box="Если ничего не менять, Вы продолжите получать тендеры по всей Армении. Тендеры, регион которых не ясен (например, закупка министерства без места поставки), отправляются всегда, чтобы Вы ничего не пропустили.",
        p3="Выбор регионов входит в Ваш тариф без доплаты.",
        btn="Выбрать регионы", q="Если есть вопросы, ответьте на это письмо или позвоните.",
        bye=["С уважением,", f"команда {BRAND}"],
        foot=f"Вы получили это письмо как подписчик {BRAND}.",
        tg="📍 <b>Новое:</b> теперь рядом с каждым тендером указан регион. В «Личном кабинете» → «Настройки» → «Регионы» можно выбрать только нужные регионы. Если ничего не менять, будут приходить тендеры по всей Армении, а тендеры с неясным регионом отправляются всегда."),
    "en": dict(
        subj=f"{BRAND}: choose your regions",
        hi="Dear {n},", hi0="Dear subscriber,",
        h1="New: choose which regions' tenders you receive",
        p1="Each tender now also shows its region — in the e-mail, in Telegram and on the site (📍 Yerevan, 📍 Syunik and so on).",
        p2="If you work only in some regions, you can receive only their tenders:",
        steps=["open «My account» → «Settings»,", "in «Regions» choose «Only selected regions» and tick the ones you need,", "press «Save»."],
        box="If you change nothing, you keep receiving tenders from all of Armenia. Tenders whose region is not clear (for example, a ministry purchase with no delivery place) are always sent, so you miss nothing.",
        p3="Region choice is included in your plan at no extra cost.",
        btn="Choose regions", q="If you have questions, reply to this e-mail or call us.",
        bye=["Best regards,", f"the {BRAND} team"],
        foot=f"You receive this e-mail as a {BRAND} subscriber.",
        tg="📍 <b>New:</b> each tender now shows its region. In «My account» → «Settings» → «Regions» you can choose only the regions you need. If you change nothing, you get tenders from all of Armenia, and tenders whose region is not clear are always sent."),
}


def acc_url(lang): return f"{SITE}/{'' if lang == 'hy' else lang + '/'}account.html"


def message(s):
    L = s.get("lang") if s.get("lang") in T else "hy"; t = T[L]
    name = (s.get("company") or s.get("full_name") or "").strip()
    hi = t["hi"].format(n=name) if name else t["hi0"]
    url = acc_url(L)
    body = f"""<!doctype html><html lang="{L}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:0;background:#f3f2f8">
<div style="max-width:600px;margin:0 auto;padding:24px 12px;font-family:'Noto Sans Armenian','Noto Sans',Arial,Helvetica,sans-serif;color:#1d1b2e;line-height:1.55">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin:0 0 14px"><tr>
<td style="vertical-align:middle;width:44px"><img src="{SITE}/logo-128.png" width="36" height="36" alt="{e(BRAND)}" style="display:block;border:0;border-radius:9px"></td>
<td style="vertical-align:middle;font-size:20px;font-weight:800;letter-spacing:-.2px">Gnumner<span style="color:#4b3aa8">AI</span></td>
</tr></table>
<div style="background:#ffffff;border:1px solid #e4e1f0;border-radius:14px;padding:26px 22px">
<p style="margin:0 0 16px;font-size:16px"><b>{e(hi)}</b></p>
<h1 style="font-size:22px;line-height:1.3;margin:0 0 12px">{e(t['h1'])}</h1>
<p style="margin:0 0 12px;font-size:15px">{e(t['p1'])}</p>
<p style="margin:0 0 12px;font-size:15px">{e(t['p2'])}</p>
<ol style="margin:0 0 14px;padding-left:22px;font-size:15px">{''.join(f'<li>{e(x)}</li>' for x in t['steps'])}</ol>
<div style="margin:0 0 18px;padding:12px 14px;background:#f6f5fb;border:1px solid #e4e1f0;border-radius:10px;font-size:14px;color:#3d3a52">{e(t['box'])}</div>
<p style="margin:0 0 18px;font-size:15px">{e(t['p3'])}</p>
<a href="{url}" style="display:inline-block;background:#4b3aa8;color:#ffffff;text-decoration:none;font-weight:bold;padding:12px 22px;border-radius:8px">{e(t['btn'])}</a>
<p style="margin:22px 0 0;font-size:14px;color:#5b5870">{e(t['q'])}</p>
<p style="margin:16px 0 0;font-size:15px"><b>{e(t['bye'][0])}<br>{e(t['bye'][1])}<br><a href="{SITE}" style="color:#4b3aa8">gnumnerai.am</a> · {PHONE}</b></p>
</div>
<div style="padding:16px 8px 0;font-size:12px;line-height:1.6;color:#5b5870">{e(t['foot'])}</div>
</div></body></html>"""
    text = (f"{hi}\n\n{t['h1']}\n\n{t['p1']}\n\n{t['p2']}\n" + "\n".join(f"{i}. {x}" for i, x in enumerate(t["steps"], 1))
            + f"\n\n{t['box']}\n\n{t['p3']}\n\n{t['btn']}: {url}\n\n{t['q']}\n\n{t['bye'][0]}\n{t['bye'][1]}\ngnumnerai.am · {PHONE}")
    return t["subj"], body, text, t["tg"], [(t["btn"], url)]


def get(path):
    r = requests.get(f"{SB}/rest/v1/{path}", headers=H, timeout=30); r.raise_for_status(); return r.json()


def sender():
    m = re.match(r"\s*(.*?)\s*<([^>]+)>", MAIL_FROM)
    return {"name": BRAND, "email": m.group(2) if m else MAIL_FROM}


def mail(to, subject, body_html, text):
    if not (BREVO and to): return False
    r = requests.post("https://api.brevo.com/v3/smtp/email", timeout=60, headers={"api-key": BREVO, "accept": "application/json"},
                      json={"sender": sender(), "to": [{"email": to}], "replyTo": {"email": "info@gnumnerai.am"},
                            "subject": subject, "htmlContent": body_html, "textContent": text})
    if r.status_code >= 300: print("  brevo", r.status_code, r.text[:200]); return False
    return True


def tg(chat, text, buttons):
    if not (TG and chat): return False
    body = {"chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True,
            "reply_markup": {"inline_keyboard": [[{"text": a, "url": u} for a, u in buttons]]}}
    r = requests.post(f"https://api.telegram.org/bot{TG}/sendMessage", timeout=30, json=body)
    if r.status_code >= 300: print("  telegram", r.status_code, r.text[:200]); return False
    return True


def mask(m): return re.sub(r"(^.).*?(@)", r"\1***\2", m or "")


def effective(s):
    if s.get("status") == "paused": return "paused"
    if s.get("paid_until") and s["paid_until"] >= TODAY: return "active"
    if not s.get("paid_until") and (s.get("trial_until") or "") >= TODAY:
        return "blocked" if s.get("tin_status") == "notfound" else "trial"
    return "expired"


def main():
    mode = (sys.argv[1] if len(sys.argv) > 1 else "test").strip().lower()
    if not (SB and SKEY): print("announce: secrets not set"); return 1
    cols = "id,email,company,full_name,plan,lang,status,paid_until,trial_until,tin_status,telegram_chat_id,email_on"
    subs = get(f"subscribers?select={cols}")
    if mode == "test":
        admins = {a["user_id"] for a in get("admins?select=user_id")}
        targets = [dict(s, email=(EXTRA[0] if EXTRA else s.get("email")), email_on=True) for s in subs if s["id"] in admins]
    elif mode == "send":
        targets = [s for s in subs if effective(s) in ("active", "trial") and s.get("plan") not in ACC]
    else:
        print("announce: mode must be test or send"); return 1
    n_mail = n_tg = n_fail = 0
    print(f"announce {mode}: {len(targets)} recipient(s)")
    for s in targets:
        subj, body, text, tgtext, buttons = message(s)
        m = mail(s["email"], subj, body, text) if (s.get("email") and s.get("email_on", True) is not False) else None
        t = tg(s.get("telegram_chat_id"), tgtext, buttons) if s.get("telegram_chat_id") else None
        n_mail += bool(m); n_tg += bool(t); n_fail += (m is False) + (t is False)
        print(f"  {mask(s.get('email'))} [{s.get('lang') or 'hy'}] mail={'-' if m is None else ('ok' if m else 'FAILED')} tg={'-' if t is None else ('ok' if t else 'FAILED')}")
        time.sleep(0.4)
    print(f"announce {mode}: e-mails {n_mail}, telegram {n_tg}, failed {n_fail}")
    return 0 if n_fail == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
