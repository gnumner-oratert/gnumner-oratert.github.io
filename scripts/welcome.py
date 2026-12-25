#!/usr/bin/env python3
"""Welcome e-mail after the first login (short sign-up: e-mail and phone only).

Runs every 5 minutes (.github/workflows/telegram.yml). Each subscriber gets it once (subscribers.welcome_sent_at),
only after the e-mail link was opened (the auth user is confirmed) and only within 3 days of signing up.
Subscribers who existed before the short sign-up were marked as done by supabase/v10a-short-signup.sql.

Content: trial end date; up to 3 open notices from public.notices that match the subscriber's industries and
regions, with at least 2 days left before the deadline (one per buyer, different regions first); next steps:
fill in the profile, connect Telegram with one tap (the subscriber's own link), "Not spam" tip.
«Հաշվապահ» plans get no notices (legal changes only); Monitoring plans get flagged notices of any industry.
A repeat sign-up (no free trial) gets no welcome e-mail.

  python3 welcome.py                 send to new subscribers
  python3 welcome.py preview hy food write welcome_preview.html for a made-up subscriber (lang, industries); nothing is sent

Environment: SUPABASE_URL, SUPABASE_SERVICE_KEY, BREVO_API_KEY, MAIL_FROM, SITE_URL, BRAND, TG_BOT_NAME (optional).
"""
import datetime as dt, os, sys
from urllib.parse import quote

ARGS = sys.argv[1:]
sys.argv = sys.argv[:1]          # notify.py reads sys.argv[1] as its day
import requests
import notify as N
from notify import e

BOT = os.environ.get("TG_BOT_NAME", "") or "GnumnerAI_bot"
PHONE = "+374 95 12 21 96"
WATCH, ACC = N.WATCH, N.ACC
NOW = dt.datetime.now(N.YER).replace(tzinfo=None)

T = {
    "hy": dict(
        subj="Բարի գալուստ {b}․ բաց մրցույթներ Ձեր ոլորտում", subj_acc="Բարի գալուստ {b}",
        hi="Բարև Ձեզ,", h1="Բարի գալուստ {b}",
        trial="Ձեր 7-օրյա անվճար փորձաշրջանը սկսվեց և տևում է մինչև <b>{d}</b>։",
        daily="Ամեն առավոտ կստանաք նոր հայտարարությունները Ձեր ոլորտում։ Առաջին ամենօրյա ծանուցումը կգա վաղը առավոտյան։",
        daily_w="Ամեն առավոտ կստանաք այն հայտարարությունները, որոնց բնութագիրը AI-ը նշել է որպես խտրական կամ կասկածելի։ Առաջին ծանուցումը կգա վաղը առավոտյան։",
        daily_acc="Կստանաք Ձեր ընտրած ոլորտների օրենսդրական փոփոխությունները՝ ընդունվելուց կարճ ժամանակ անց։",
        open="Բաց մրցույթներ Ձեր ոլորտում, որոնց հայտերը դեռ ընդունվում են", open_w="Վերջին օրերի նշված հայտարարություններ, որոնց հայտերը դեռ ընդունվում են",
        now="Ինչ անել հիմա",
        s1="Ընտրեք Ձեր մարզերը", s1t="Եթե աշխատում եք միայն որոշ մարզերում, նշեք դրանք «Իմ էջը» → «Կարգավորումներ»-ում։ Այլապես կստանաք ամբողջ Հայաստանի մրցույթները։", s1b="Ընտրել մարզերը",
        s2="Միացրեք Telegram-ը", s2t="Ծանուցումները կգան նաև հեռախոսին։ Սեղմեք կոճակը, ապա Telegram-ում՝ «Start»։", s2b="Միացնել Telegram",
        s3="Եթե այս նամակը գտաք «Սպամ»-ում, սեղմեք «Սպամ չէ»", s3t="Այդպես մեր հաջորդ նամակները կգան «Մուտքային» թղթապանակ։ Կարող եք նաև info@gnumnerai.am-ը ավելացնել Ձեր կոնտակտներում։",
        q="Հարցեր ունե՞ք։ Պատասխանեք այս նամակին կամ գրեք մեր կայքի չաթում։",
        bye=["Հարգանքով՝", "{b} թիմ"],
        foot="Դուք ստացել եք այս նամակը, քանի որ գրանցվել եք gnumnerai.am կայքում ({m})։"),
    "ru": dict(
        subj="Добро пожаловать в {b}: открытые тендеры в Вашей отрасли", subj_acc="Добро пожаловать в {b}",
        hi="Здравствуйте,", h1="Добро пожаловать в {b}",
        trial="Ваш 7-дневный бесплатный период начался и продлится до <b>{d}</b>.",
        daily="Каждое утро Вы будете получать новые объявления в Вашей отрасли. Первое ежедневное уведомление придёт завтра утром.",
        daily_w="Каждое утро Вы будете получать объявления, характеристики которых ИИ отметил как дискриминационные или сомнительные. Первое уведомление придёт завтра утром.",
        daily_acc="Вы будете получать изменения законодательства по выбранным темам вскоре после их принятия.",
        open="Открытые тендеры в Вашей отрасли, заявки на которые ещё принимаются", open_w="Отмеченные объявления последних дней, заявки на которые ещё принимаются",
        now="Что сделать сейчас",
        s1="Выберите свои регионы", s1t="Если Вы работаете только в некоторых регионах, отметьте их в личном кабинете → «Настройки». Иначе будут приходить тендеры по всей Армении.", s1b="Выбрать регионы",
        s2="Подключите Telegram", s2t="Уведомления будут приходить и на телефон. Нажмите кнопку, затем в Telegram — «Start».", s2b="Подключить Telegram",
        s3="Если это письмо оказалось в «Спаме», нажмите «Не спам»", s3t="Тогда следующие письма будут приходить во «Входящие». Можно также добавить info@gnumnerai.am в контакты.",
        q="Есть вопросы? Ответьте на это письмо или напишите в чат на нашем сайте.",
        bye=["С уважением,", "команда {b}"],
        foot="Вы получили это письмо, потому что зарегистрировались на сайте gnumnerai.am ({m})."),
    "en": dict(
        subj="Welcome to {b}: open tenders in your industry", subj_acc="Welcome to {b}",
        hi="Hello,", h1="Welcome to {b}",
        trial="Your 7-day free trial has started and runs until <b>{d}</b>.",
        daily="Every morning you will receive the new notices in your industry. The first daily alert arrives tomorrow morning.",
        daily_w="Every morning you will receive the notices whose specifications the AI flagged as discriminatory or doubtful. The first alert arrives tomorrow morning.",
        daily_acc="You will receive legislative changes on your chosen topics soon after they are adopted.",
        open="Open tenders in your industry that still accept bids", open_w="Recently flagged notices that still accept bids",
        now="What to do now",
        s1="Choose your regions", s1t="If you work only in some regions, tick them in My account → Settings. Otherwise you receive tenders from all of Armenia.", s1b="Choose regions",
        s2="Connect Telegram", s2t="Alerts will also reach your phone. Press the button, then «Start» in Telegram.", s2b="Connect Telegram",
        s3="If you found this e-mail in Spam, mark it «Not spam»", s3t="Then our next e-mails will arrive in your Inbox. You can also add info@gnumnerai.am to your contacts.",
        q="Questions? Reply to this e-mail or write in the chat on our site.",
        bye=["Kind regards,", "The {b} team"],
        foot="You received this e-mail because you signed up at gnumnerai.am ({m})."),
}


def pick(notices, prof, n=3):
    """Open notices with at least 2 days left, in the subscriber's industries (main industry first) and regions;
    newest first; one per buyer, different regions first."""
    lim = (NOW + dt.timedelta(days=2)).strftime("%Y-%m-%d %H:%M")
    watch, cats, regs = prof.get("plan") in WATCH, set(prof.get("categories") or []), set(prof.get("regions") or [])
    ok = [t for t in notices if (t.get("dl") or "") >= lim
          and (t.get("v") in ("risk", "warn") if watch else (not cats or cats & set(t.get("cats") or [])))
          and (not regs or t.get("reg") == "" or t.get("reg") in regs)]       # with chosen regions: theirs, or region unclear
    rank = lambda t: 0 if t.get("reg") else 1 if t.get("reg") == "" else 2   # region known, unclear, not computed (older notices)
    ok.sort(key=lambda t: ((t.get("cats") or [""])[0] not in cats if cats and not watch else False, rank(t),
                           -int(str(t.get("day") or "0").replace("-", "")), t["dl"]))
    out, buyers, seen_regs = [], set(), set()
    for strict in (True, False):
        for t in ok:
            if len(out) == n: return out
            if t in out or t.get("cust") in buyers or (strict and (not t.get("reg") or t.get("reg") in seen_regs)): continue
            buyers.add(t.get("cust")); seen_regs.add(t.get("reg")); out.append(t)
    return out


def load_notices():
    lim = (NOW + dt.timedelta(days=2)).strftime("%Y-%m-%d %H:%M")
    rows = N.sb_get("notices?select=day,kind,code,subj,cust,dl,url,price,sum,req,docs,traps,v,note,cats,reg,tr"
                    f"&dl=gte.{quote(lim)}&order=day.desc&limit=1000")
    for t in rows:   # translations are stored as tr = {"ru": {"subj": ...}, "en": {...}}; the card reads subj_ru etc.
        if t.get("reg") is None: t.pop("reg", None)   # processed before regions existed: show no region rather than "unclear"
        for L, d in (t.pop("tr", None) or {}).items():
            for k, v in (d or {}).items(): t[f"{k}_{L}"] = v
    return rows


def render(s, notices):
    lang = s.get("lang") if s.get("lang") in T else "hy"
    L, b, plan = T[lang], N.BRAND, s.get("plan") or "month"
    acc, watch = plan in ACC, plan in WATCH
    V, INK, MUTE, SOFT = N.VIOLET, N.INK, N.MUTE, N.SOFT
    picks = [] if acc else pick(notices, s)
    account = N.site(lang) + "/account.html"

    def num(i):
        return (f'<td style="vertical-align:top;width:34px;padding:0 0 14px"><div style="width:26px;height:26px;border-radius:99px;background:{SOFT};'
                f'color:{V};font-weight:800;font-size:14px;text-align:center;line-height:26px">{i}</div></td>')

    def step(i, title, text, link=""):
        return f'<tr>{num(i)}<td style="vertical-align:top;padding:2px 0 14px;font-size:14.5px;line-height:1.5"><b>{title}</b><br><span style="color:{MUTE}">{text}</span>{link}</td></tr>'

    steps, i = [], 1
    if not acc:   # «Հաշվապահ» gets legal changes only: no regions to choose
        steps.append(step(i, e(L["s1"]), e(L["s1t"]),
                          f'<div style="margin-top:6px"><a href="{account}#regBox" style="color:{V};font-weight:700;text-decoration:none">{e(L["s1b"])} →</a></div>')); i += 1
    tg = f"https://t.me/{BOT}?start={s['tg_token']}" if s.get("tg_token") and not s.get("telegram_chat_id") else ""
    if tg:
        steps.append(step(i, e(L["s2"]), e(L["s2t"]),
                          f'<div style="margin-top:8px"><a href="{tg}" style="display:inline-block;background:{V};color:#ffffff;text-decoration:none;'
                          f'font-weight:700;font-size:14px;padding:9px 16px;border-radius:8px">{e(L["s2b"])}</a></div>')); i += 1
    steps.append(step(i, e(L["s3"]), e(L["s3t"])))

    trial = L["trial"].format(d=e(N.fmt_day(s["trial_until"], lang))) + " " if s.get("trial_until") else ""
    intro = f'<p style="margin:10px 0 0;font-size:15px;line-height:1.6">{trial}{e(L["daily_acc"] if acc else L["daily_w"] if watch else L["daily"])}</p>'
    cards = ""
    if picks:
        cards = N.section(L["open_w"] if watch else L["open"],
                          '<table role="presentation" width="100%" cellspacing="0" cellpadding="0">'
                          + "".join(N.notice_html(t, "", [], lang, watch=watch) for t in picks) + "</table>")
    inner = (intro + cards + N.section(L["now"], '<table role="presentation" width="100%" cellspacing="0" cellpadding="0">' + "".join(steps) + "</table>")
             + f'<p style="margin:8px 0 0;font-size:14px;color:{MUTE}">{e(L["q"])}</p>')
    sign = (f'<p style="margin:28px 0 0;font-size:15px;line-height:1.6;color:{INK}"><b>{e(L["bye"][0])}<br>{e(L["bye"][1].format(b=b))}</b><br>'
            f'<b><a href="https://gnumnerai.am" style="color:{V}">gnumnerai.am</a> · {PHONE}</b></p>')
    body = N.shell(lang, e(L["h1"].format(b=b)), "", inner, e(L["foot"].format(m=s.get("email", ""))))
    body = body.replace(N.regards_html(lang), sign)
    body = body.replace('<h1 style="font-size:22px', f'<p style="margin:0 0 16px;font-size:15px;line-height:1.6;color:{INK}"><b>{e(L["hi"])}</b></p><h1 style="font-size:22px', 1)
    subject = (L["subj_acc"] if acc or not picks else L["subj"]).format(b=b)
    strip = lambda x: x.replace("<b>", "").replace("</b>", "")
    text = [L["hi"], "", L["h1"].format(b=b), "", strip(trial + (L["daily_acc"] if acc else L["daily_w"] if watch else L["daily"]))]
    if picks:
        text += ["", L["open_w"] if watch else L["open"]]
        for t in picks:
            text += ["", f"• {t.get(f'subj_{lang}') or t.get('subj')}", f"  {t.get('cust')}" + (f" · {N.reg(t, lang)}" if N.reg(t, lang) else ""),
                     f"  {N.tr('dl', lang)} {t.get('dl')}", f"  {t.get('url')}"]
    lines = ([(L["s1"], account + "#regBox")] if not acc else []) + ([(L["s2"], tg)] if tg else []) + [(L["s3"], "")]
    text += ["", L["now"], ""] + [x for n, (t, u) in enumerate(lines, 1) for x in ([f"{n}. {t}"] + ([f"   {u}"] if u else []))] + [
             "", L["q"], "", L["bye"][0], L["bye"][1].format(b=b), f"gnumnerai.am · {PHONE}"]
    unsub = f"{N.site(lang)}/unsub.html?t={s.get('unsub_token', '')}"
    return subject, body, "\n".join(text), unsub, len(picks)


def confirmed(uid):
    r = requests.get(f"{N.SB}/auth/v1/admin/users/{uid}", headers=N.H(), timeout=30)
    if r.status_code >= 300: return False
    u = r.json()
    return bool(u.get("email_confirmed_at") or u.get("last_sign_in_at"))


def mask(m):
    a, _, d = (m or "").partition("@")
    return (a[:2] + "***@" + d) if d else "***"


def main():
    if ARGS[:1] == ["preview"]:
        lang = ARGS[1] if len(ARGS) > 1 else "hy"
        cats = ARGS[2].split(",") if len(ARGS) > 2 else ["food"]
        s = {"email": "demo@example.am", "lang": lang, "plan": ARGS[3] if len(ARGS) > 3 else "month", "categories": cats, "regions": [],
             "trial_until": str((NOW + dt.timedelta(days=7)).date()), "tg_token": "TOKEN", "unsub_token": "t"}
        notices = load_notices() if N.SB and N.SKEY else []
        subject, body, text, _, n = render(s, notices)
        open("welcome_preview.html", "w", encoding="utf8").write(body)
        print(subject, "|", n, "notices"); print(text); return 0
    if not (N.SB and N.SKEY and N.BREVO):
        print("welcome: secrets not set - skipped"); return 0
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    subs = N.sb_get("subscribers?select=id,email,lang,plan,categories,regions,trial_until,tg_token,telegram_chat_id,unsub_token,dup_of"
                    f"&welcome_sent_at=is.null&created_at=gte.{since}&order=created_at&limit=20")
    todo = []
    for s in subs:
        if s.get("dup_of"):    # repeat sign-up: no trial, no welcome
            N.sb_patch(f"subscribers?id=eq.{s['id']}", {"welcome_sent_at": dt.datetime.now(dt.timezone.utc).isoformat()}); continue
        if confirmed(s["id"]): todo.append(s)
    if not todo:
        print(f"welcome: none ({len(subs)} waiting for the e-mail link)"); return 0
    notices = load_notices()
    for s in todo:
        subject, body, text, unsub, n = render(s, notices)
        ok = N.send_mail(s["email"], subject, body, text, unsub)
        if ok: N.sb_patch(f"subscribers?id=eq.{s['id']}", {"welcome_sent_at": dt.datetime.now(dt.timezone.utc).isoformat()})
        print(f"welcome: {mask(s['email'])} {s.get('lang') or 'hy'} {s.get('plan')} notices={n} {'sent' if ok else 'FAILED'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
