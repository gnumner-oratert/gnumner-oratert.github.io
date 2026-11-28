#!/usr/bin/env python3
"""Morning digest: e-mail and Telegram to each subscriber with the notices of one day that match
their categories, plus deadline reminders, past prices, blacklist alerts for watched partners and
(on Mondays) purchases expected soon.

Usage: python3 notify.py [YYYY-MM-DD]     (default: yesterday, Yerevan time)

Environment:
  SUPABASE_URL, SUPABASE_SERVICE_KEY   subscribers (service_role key: server-side only!)
  BREVO_API_KEY                        e-mail (brevo.com)
  MAIL_FROM                            "Tender Intelligence <info@yourdomain.am>" (sender verified in Brevo)
  TELEGRAM_BOT_TOKEN                   Telegram bot (optional)
  SITE_URL                             address of the landing; Russian and English pages live in /ru and /en
  BRAND                                brand name in the header (default Tender Intelligence)
  DRY_RUN=1                            do not send, write previews to out_mail/
  SUBSCRIBERS_JSON=path                read subscribers (and optional "clients", "tracked") from a local file (testing)
"""
import datetime as dt, html, json, os, re, sys, time
from urllib.parse import urlencode
import requests
from categories import categorize_record, NAMES

HERE = os.path.dirname(os.path.abspath(__file__))
YER = dt.timezone(dt.timedelta(hours=4))
TODAY = dt.datetime.now(YER).date()
DAY = sys.argv[1] if len(sys.argv) > 1 else str(TODAY - dt.timedelta(days=1))
SB = os.environ.get("SUPABASE_URL", "").rstrip("/")
SKEY = os.environ.get("SUPABASE_SERVICE_KEY", "")
BREVO = os.environ.get("BREVO_API_KEY", "")
TG = os.environ.get("TELEGRAM_BOT_TOKEN", "")
MAIL_FROM = os.environ.get("MAIL_FROM", "") or "Tender Intelligence <noreply@example.com>"
SITE = (os.environ.get("SITE_URL", "") or "https://example.am").rstrip("/")
BRAND = os.environ.get("BRAND", "") or "Tender Intelligence"
LOCAL = os.environ.get("SUBSCRIBERS_JSON", "")
DRY = bool(os.environ.get("DRY_RUN")) or bool(LOCAL)
MONDAY = TODAY.weekday() == 0 or bool(os.environ.get("FORCE_SOON"))
REPORT_DAY = TODAY.day == 1 or bool(os.environ.get("FORCE_REPORT"))   # consultant monthly report

KIND = {"gnanshum": "Գնանշման հարցում", "bac": "Բաց մրցույթ", "achurd": "Էլ. աճուրդ"}   # keys = procedure types
INK, MUTE, RULE, BG = "#14213d", "#4a5672", "#d5dce6", "#f2f5f8"
LANGS = ("hy", "ru", "en")
PATH = {"hy": "", "ru": "/ru", "en": "/en"}      # landing language folders

MON = {
    "hy": ["հունվարի", "փետրվարի", "մարտի", "ապրիլի", "մայիսի", "հունիսի", "հուլիսի", "օգոստոսի", "սեպտեմբերի", "հոկտեմբերի", "նոյեմբերի", "դեկտեմբերի"],
    "ru": ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"],
    "en": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"],
}
CAT = {   # category names for ru/en (hy comes from categories.NAMES)
    "ru": {"food": "Продукты питания и напитки", "medical": "Лекарства и медицинские товары", "it": "Компьютерная техника и ПО",
           "telecom": "Связь и интернет", "works": "Строительные и ремонтные работы", "materials": "Стройматериалы, электротехника, инструменты",
           "design": "Проектирование, экспертиза, технадзор", "fuel_auto": "Топливо, автомобили, запчасти", "transport": "Перевозки и транспортные услуги",
           "office": "Канцтовары и мебель", "household": "Хозтовары и клининг", "security": "Охрана и системы безопасности",
           "engineering": "Отопление, кондиционирование, инженерные системы", "equipment": "Оборудование и бытовая техника",
           "events": "Мероприятия, реклама, полиграфия", "textile": "Одежда, униформа, спортинвентарь", "services": "Профессиональные услуги",
           "agro": "Сельское хозяйство и озеленение", "other": "Прочее (без категории)"},
    "en": {"food": "Food and beverages", "medical": "Medicines and medical supplies", "it": "Computers and software",
           "telecom": "Telecom and internet", "works": "Construction and repair works", "materials": "Building materials, electrical, tools",
           "design": "Design, expert review, supervision", "fuel_auto": "Fuel, vehicles, spare parts", "transport": "Transport services",
           "office": "Office supplies and furniture", "household": "Household goods and cleaning", "security": "Guarding and security systems",
           "engineering": "Heating, cooling, building systems", "equipment": "Equipment and appliances",
           "events": "Events, advertising, printing", "textile": "Clothing, uniforms, sports gear", "services": "Professional services",
           "agro": "Agriculture and landscaping", "other": "Other (unclassified)"},
}
T = {
 "kind": {"hy": KIND,
          "ru": {"gnanshum": "Запрос котировок", "bac": "Открытый конкурс", "achurd": "Эл. аукцион"},
          "en": {"gnanshum": "Request for quotations", "bac": "Open tender", "achurd": "E-auction"}},
 "risk": {"hy": "Խտրական բնութագիր", "ru": "Дискриминационное ТЗ", "en": "Biased specification"},
 "warn": {"hy": "Ուշադրություն", "ru": "Внимание", "en": "Check the spec"},
 "letter": {"hy": "Պատրաստել նամակ պատվիրատուին", "ru": "Подготовить письмо заказчику", "en": "Draft a letter to the buyer"},
 "check": {"hy": "Ստուգեք՝", "ru": "Проверьте:", "en": "Check:"},
 "prices": {"hy": "Նախկին գներ (աճուրդներ, չափաբաժնի ընդհանուր գին)՝", "ru": "Прошлые цены (аукционы, общая цена лота):",
            "en": "Past prices (auctions, whole-lot price):"},
 "bidders": {"hy": "մասնակից", "ru": "участн.", "en": "bidders"},
 "inv": {"hy": "Հրավերը", "ru": "Приглашение", "en": "Invitation"},
 "cal": {"hy": "Ավելացնել օրացույցում", "ru": "В календарь", "en": "Add to calendar"},
 "track": {"hy": "Մասնակցում եմ (հիշեցում)", "ru": "Участвую (напомнить)", "en": "I'm bidding (remind me)"},
 "dl": {"hy": "Վերջնաժամկետ՝", "ru": "Срок подачи:", "en": "Deadline:"},
 "cal_title": {"hy": "Վերջնաժամկետ՝", "ru": "Срок подачи:", "en": "Deadline:"},
 "n_dl": {"hy": "{n} վերջնաժամկետ վաղը", "ru": "сроков завтра: {n}", "en": "{n} deadline(s) tomorrow"},
 "tomorrow": {"hy": "Վաղը վերջնաժամկետ է", "ru": "Завтра срок подачи", "en": "Deadline tomorrow"},
 "partner_bl": {"hy": "գործընկեր սև ցուցակում", "ru": "партнёр в чёрном списке", "en": "partner blacklisted"},
 "partners_h": {"hy": "Ձեր գործընկերները սև ցուցակում", "ru": "Ваши партнёры в чёрном списке", "en": "Your partners on the blacklist"},
 "new": {"hy": "Նոր հայտարարություններ", "ru": "Новые объявления", "en": "New notices"},
 "n_new": {"hy": "{n} հայտարարություն", "ru": "объявлений: {n}", "en": "{n} notice(s)"},
 "soon_h": {"hy": "Սպասվող գնումներ (նախորդ տարվա աճուրդներից)", "ru": "Ожидаемые закупки (по аукционам прошлого года)",
            "en": "Upcoming purchases (from last year's auctions)"},
 "soon_p": {"hy": "Այս պատվիրատուները նույն ապրանքը գնել են մոտ մեկ տարի առաջ և դեռ չեն հայտարարել նորը։ Սա կանխատեսում է, ոչ թե պաշտոնական պլան։",
            "ru": "Эти заказчики покупали тот же товар около года назад и ещё не объявили новую закупку. Это прогноз, а не официальный план.",
            "en": "These buyers bought the same item about a year ago and haven't announced a new purchase yet. A forecast, not an official plan."},
 "soon_last": {"hy": "Նախորդ անգամ՝", "ru": "В прошлый раз:", "en": "Last time:"},
 "winner": {"hy": "հաղթող՝", "ru": "победитель:", "en": "winner:"},
 "soon_s": {"hy": "սպասվող գնումներ", "ru": "ожидаемые закупки", "en": "upcoming purchases"},
 "subject": {"hy": "Գնումներ՝ {d}", "ru": "Закупки за {d}", "en": "Tenders, {d}"},
 "h1": {"hy": "{d}՝ {n} նոր հայտարարություն", "ru": "{d}: новых объявлений — {n}", "en": "{d}: {n} new notice(s)"},
 "trial_ends": {"hy": "Փորձաշրջանը", "ru": "Пробный период", "en": "Your trial"},
 "sub_ends": {"hy": "Բաժանորդագրությունը", "ru": "Подписка", "en": "Your subscription"},
 "ends": {"hy": "{what} ավարտվում է {d}։ Շարունակելու համար վճարման տվյալները կգտնեք <a href=\"{acc}\">Իմ էջում</a>։",
          "ru": "{what} заканчивается {d}. Реквизиты для оплаты — в <a href=\"{acc}\">личном кабинете</a>.",
          "en": "{what} ends on {d}. Payment details are in <a href=\"{acc}\">your account</a>."},
 "dis_ai": {"hy": "Ամփոփումը, պահանջները, ոլորտը և բնութագրի գնահատականը պատրաստվում են ավտոմատ (AI) և կարող են սխալ լինել։",
            "ru": "Сводка, требования, отрасль и оценка ТЗ готовятся автоматически (ИИ) и могут содержать ошибки.",
            "en": "Summaries, requirements, industries and spec checks are automatic (AI) and may be wrong."},
 "dis": {"hy": "Ոլորտը, նախկին գները և բնութագրի գնահատականը որոշվում են ավտոմատ և կարող են սխալ լինել։",
         "ru": "Отрасль, прошлые цены и оценка ТЗ определяются автоматически и могут содержать ошибки.",
         "en": "Industries, past prices and spec checks are automatic and may be wrong."},
 "orig": {"hy": "", "ru": "Названия объявлений — на армянском, как в оригинале.", "en": "Notice titles are in Armenian, as in the original."},
 "foot": {"hy": "Ոլորտներ, լեզու, Telegram, գործընկերներ և վճարում՝ <a href=\"{acc}\">Իմ էջ</a> · <a href=\"{tools}\">Գներ և սև ցուցակ</a> · <a href=\"{unsub}\">Հրաժարվել</a>",
          "ru": "Отрасли, язык, Telegram, партнёры и оплата — <a href=\"{acc}\">личный кабинет</a> · <a href=\"{tools}\">Цены и чёрный список</a> · <a href=\"{unsub}\">Отписаться</a>",
          "en": "Industries, language, Telegram, partners and payment: <a href=\"{acc}\">My account</a> · <a href=\"{tools}\">Prices and blacklist</a> · <a href=\"{unsub}\">Unsubscribe</a>"},
 "src": {"hy": "Տվյալները՝ gnumner.minfin.am և eauction.armeps.am։ {dis} Որոշում կայացնելուց առաջ ստուգեք բնօրինակը։",
         "ru": "Данные: gnumner.minfin.am и eauction.armeps.am. {dis} Перед решением сверяйтесь с оригиналом.",
         "en": "Data: gnumner.minfin.am and eauction.armeps.am. {dis} Check the original before deciding."},
 "acc_t": {"hy": "Իմ էջ՝", "ru": "Кабинет:", "en": "Account:"},
 "unsub_t": {"hy": "Հրաժարվել՝", "ru": "Отписаться:", "en": "Unsubscribe:"},
 "bl_list": {"hy": "{n} (ՀՎՀՀ {tin}) ներառվել է սև ցուցակում մինչև {until}", "ru": "{n} (ИНН {tin}) включена в чёрный список до {until}",
             "en": "{n} (tax ID {tin}) has been blacklisted until {until}"},
 "bl_aff": {"hy": "{n} (ՀՎՀՀ {tin}) փոխկապակցված է սև ցուցակում ներառված {of}-ի հետ", "ru": "{n} (ИНН {tin}) аффилирована с {of} из чёрного списка",
            "en": "{n} (tax ID {tin}) is affiliated with blacklisted {of}"},
 "tin": {"hy": "ՀՎՀՀ", "ru": "ИНН", "en": "tax ID"},
 "bl_short": {"hy": "Սև ցուցակ", "ru": "Чёрный список", "en": "Blacklist"},
 "prev": {"hy": "նախորդը՝", "ru": "прошлая:", "en": "last:"},
 "copy_foot": {"hy": "Այս ծանուցումը ձեզ համար պատրաստել է {c}-ն ({b} ծառայության միջոցով)։ Հարցերի կամ դադարեցնելու համար պատասխանեք այս նամակին։",
               "ru": "Это уведомление подготовила для вас компания {c} (через сервис {b}). Чтобы задать вопрос или отписаться, ответьте на это письмо.",
               "en": "This alert was prepared for you by {c} (via {b}). Reply to this e-mail with questions or to stop receiving it."},
 "partner_of": {"hy": "{c}-ի գործընկեր՝ ", "ru": "Партнёр {c}: ", "en": "{c} partner: "},
 "rep_subject": {"hy": "Ամսական հաշվետվություն՝ {m}", "ru": "Ежемесячный отчёт: {m}", "en": "Monthly report: {m}"},
 "rep_h1": {"hy": "{m}՝ գնումներ ձեր ոլորտներում", "ru": "{m}: закупки в ваших отраслях", "en": "{m}: tenders in your industries"},
 "rep_cols": {"hy": ["Ընկերություն", "Հայտարարություններ", "Խտրական բնութագրով", "Ամենաակտիվ պատվիրատուները"],
              "ru": ["Компания", "Объявлений", "С дискриминационным ТЗ", "Самые активные заказчики"],
              "en": ["Company", "Notices", "With biased spec", "Most active buyers"]},
 "rep_note": {"hy": "Հաշվարկը՝ gnumner.minfin.am-ի հայտարարություններից՝ ըստ յուրաքանչյուր ընկերության ոլորտների։",
              "ru": "Подсчёт по объявлениям gnumner.minfin.am с учётом отраслей каждой компании.",
              "en": "Counted from gnumner.minfin.am notices using each company's industries."},
 "you": {"hy": "Ձեր ընկերությունը", "ru": "Ваша компания", "en": "Your company"},
}
MON_NOM = {"hy": ["Հունվար", "Փետրվար", "Մարտ", "Ապրիլ", "Մայիս", "Հունիս", "Հուլիս", "Օգոստոս", "Սեպտեմբեր", "Հոկտեմբեր", "Նոյեմբեր", "Դեկտեմբեր"],
           "ru": ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"],
           "en": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]}


def tr(key, lang, **kw):
    v = T[key][lang] if lang in T[key] else T[key]["hy"]
    return v.format(**kw) if kw else v
def lang_of(s): return s.get("lang") if s.get("lang") in LANGS else "hy"
def site(lang): return SITE + PATH[lang]
def cat_name(c, lang): return NAMES.get(c, c) if lang == "hy" else CAT[lang].get(c, c)
def fmt_day(d, lang="hy"):
    d = dt.date.fromisoformat(d[:10]); m = MON[lang][d.month - 1]
    return f"{m} {d.day}" if lang == "en" else f"{d.day} {m}"
def fmt_on(d, lang="hy"):
    d = dt.date.fromisoformat(d[:10])
    if lang == "hy": return f"{MON['hy'][d.month - 1]} {d.day}-ին"
    return f"{d.day} {MON[lang][d.month - 1]}" if lang == "ru" else f"{MON['en'][d.month - 1]} {d.day}"
def hy_date(d): return fmt_day(d, "hy")
def e(s): return html.escape(str(s or ""))
def amd(n, lang="hy"): return (f"{int(n):,} " + {"hy": "դր.", "ru": "драм", "en": "AMD"}[lang]) if n else "—"
def summary(t, lang):
    """AI summary in the subscriber's language if classify produced one."""
    return t.get(f"sum_{lang}") or (t.get("sum") if lang == "hy" else "") or ""
def reqs(t, lang):
    return t.get(f"req_{lang}") or (t.get("req") if lang == "hy" else []) or []


# ---------- data ----------
def day_notices():
    data = json.load(open(os.path.join(HERE, "..", "data", "days.json"), encoding="utf8"))
    day = next((d for d in data["days"] if d["date"] == DAY), None)
    if not day: return []
    for t in day["tenders"]:
        t["cats"] = categorize_record(t)
    return day["tenders"]


def public_json(name):
    p = os.path.join(HERE, "..", "site", "data", name)
    return json.load(open(p, encoding="utf8")) if os.path.exists(p) else None


def H(): return {"apikey": SKEY, "Authorization": f"Bearer {SKEY}"}
def sb_get(path):
    r = requests.get(f"{SB}/rest/v1/{path}", timeout=60, headers=H()); r.raise_for_status(); return r.json()
def sb_post(path, body, prefer="resolution=merge-duplicates"):
    r = requests.post(f"{SB}/rest/v1/{path}", timeout=60, json=body, headers={**H(), "Prefer": prefer}); r.raise_for_status()
def sb_patch(path, body):
    r = requests.patch(f"{SB}/rest/v1/{path}", timeout=60, json=body, headers=H()); r.raise_for_status()


def load():
    if LOCAL:
        d = json.load(open(LOCAL, encoding="utf8"))
        if isinstance(d, list): d = {"subscribers": d}
        return d["subscribers"], d.get("clients", []), d.get("tracked", []), set()
    subs = sb_get("subscribers?select=*")
    clients = sb_get("clients?select=*")
    tomorrow = str(TODAY + dt.timedelta(days=1))
    tracked = [x for x in sb_get("tracked?select=*&reminded=eq.false") if (x.get("dl") or "")[:10] == tomorrow]
    sent = {s["subscriber_id"] for s in sb_get(f"sends?select=subscriber_id&day=eq.{DAY}")}
    return subs, clients, tracked, sent


def effective(s):
    t = str(TODAY)
    if s.get("status") == "paused": return "paused"
    if s.get("paid_until") and s["paid_until"] >= t: return "active"
    if not s.get("paid_until") and (s.get("trial_until") or "") >= t:
        return "blocked" if s.get("tin_status") == "notfound" else "trial"   # ՀՎՀՀ not in the state register
    return "expired"


def matches(prof, notices, only_flagged=False):
    cats, kinds = set(prof.get("categories") or []), set(prof.get("kinds") or KIND)
    out = [t for t in notices if t.get("kind") in kinds and cats & set(t["cats"])]
    if only_flagged: out = [t for t in out if t.get("v") in ("risk", "warn")]
    return sorted(out, key=lambda t: (t.get("dl") or "9999", t.get("cust") or ""))


# ---------- enrichment ----------
PRICE_IDX = None
def past_prices(t):
    global PRICE_IDX
    if PRICE_IDX is None:
        try:
            from prices import PriceIndex
            PRICE_IDX = PriceIndex()
        except Exception as ex:
            print("prices unavailable:", ex, file=sys.stderr); PRICE_IDX = False
    if not PRICE_IDX: return []
    out, seen = [], set()
    for name in (t.get("items") or [])[:3] + [t.get("subj", "")]:
        for L in PRICE_IDX.similar(name, t.get("cpvs") or [], k=2):
            if L["tid"] in seen: continue
            seen.add(L["tid"]); out.append(L)
    return out[:3]


def cal_link(t, lang="hy"):
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)\s+(\d\d):(\d\d)", t.get("dl") or "")
    if not m: return ""
    end = dt.datetime(*map(int, m.groups()))
    start = end - dt.timedelta(hours=1)
    f = lambda x: x.strftime("%Y%m%dT%H%M%S")
    return "https://calendar.google.com/calendar/render?" + urlencode({
        "action": "TEMPLATE", "text": f"{tr('cal_title', lang)} {t.get('subj', '')}"[:120],
        "dates": f"{f(start)}/{f(end)}", "ctz": "Asia/Yerevan",
        "details": f"{t.get('cust', '')}\n{t.get('code', '')}\n{t.get('url', '')}"})


def track_link(t, lang="hy"):
    return f"{site(lang)}/track.html?" + urlencode({"u": t.get("url", ""), "c": t.get("code", ""), "s": t.get("subj", ""),
                                                    "k": t.get("cust", ""), "d": t.get("dl", "")})


def letter_link(t, lang="hy", who=None):
    q = {"u": t.get("url", ""), "c": t.get("code", ""), "s": t.get("subj", ""), "k": t.get("cust", ""), "d": t.get("dl", ""), "n": t.get("note", "")}
    if who:   # consultant: prefill the client's company and tax ID
        q.update({"co": who.get("company", ""), "tin": who.get("tin", "")})
    return f"{site(lang)}/letter.html?" + urlencode(q)


def partner_alerts(s, bl, lang="hy"):
    if not bl or not s.get("partners"): return []
    watch, out = set(s["partners"]), []
    since = str(dt.date.fromisoformat(DAY) - dt.timedelta(days=1))
    for x in bl.get("list", []):
        if x.get("tin") in watch and x.get("from", "") >= since:
            out.append(tr("bl_list", lang, n=x["n"], tin=x["tin"], until=x["until"]) +
                       (f" ({x['buyer']}, {x['code']})" if x.get("buyer") else ""))
    if bl.get("src", {}).get("aff_date", "") >= since:
        for x in bl.get("aff", []):
            if x.get("tin") in watch:
                out.append(tr("bl_aff", lang, n=x["n"], tin=x["tin"], of=x["of"]))
    return out


def soon_for(cats, soon):
    if not soon or not MONDAY: return []
    return [x for x in soon.get("items", []) if set(cats) & set(x.get("cats") or [])][:10]


# ---------- rendering ----------
def verdict(t, lang):
    if t.get("v") == "risk": return tr("risk", lang), "#c8321e"
    if t.get("v") == "warn": return tr("warn", lang), "#9a6a00"
    return None


def notice_html(t, cats_shown, prices, lang="hy", who=None):
    badge = ""
    vd = verdict(t, lang)
    if vd:
        lbl, col = vd
        badge = (f'<div style="margin-top:6px;font-size:13px;color:{col}"><b>{lbl}.</b> {e(t.get(f"note_{lang}") or t.get("note"))} '
                 f'<a href="{e(letter_link(t, lang, who))}" style="color:{col}">{tr("letter", lang)}</a></div>')
    ai = ""
    if summary(t, lang): ai += f'<div style="margin-top:6px;font-size:14px;line-height:1.45">{e(summary(t, lang))}</div>'
    if reqs(t, lang): ai += f'<div style="margin-top:4px;font-size:13px;color:{MUTE}">{tr("check", lang)} ' + " · ".join(e(x) for x in reqs(t, lang)) + "</div>"
    pp = ""
    if prices:
        pp = (f'<div style="margin-top:6px;font-size:13px;color:{MUTE}">{tr("prices", lang)} ' + "; ".join(
            f'«{e(L["name"][:50])}»: <b style="color:{INK}">{amd(L["wp"], lang)}</b>, {e(L["buyer"][:40])}, {L["d"][:7]}, {L["n"]} {tr("bidders", lang)}'
            for L in prices) + "</div>")
    links = [f'<a href="{e(t.get("url"))}" style="color:{INK}">{tr("inv", lang)}</a>']
    if cal_link(t, lang): links.append(f'<a href="{e(cal_link(t, lang))}" style="color:{INK}">{tr("cal", lang)}</a>')
    links.append(f'<a href="{e(track_link(t, lang))}" style="color:{INK}">{tr("track", lang)}</a>')
    return f"""<tr><td style="padding:14px 0;border-bottom:1px solid {RULE}">
<div style="font-size:12px;color:{MUTE}">{e(tr('kind', lang).get(t.get('kind'), ''))} · {e(t.get('code'))} · {e(cats_shown)}</div>
<div style="font-size:16px;font-weight:700;margin:3px 0"><a href="{e(t.get('url'))}" style="color:{INK}">{e(t.get('subj'))}</a></div>
{f'<div style="font-size:14px;font-style:italic">{e(t[f"subj_{lang}"])}</div>' if lang != "hy" and t.get(f"subj_{lang}") else ""}
<div style="font-size:14px">{e(t.get('cust'))}</div>
<div style="font-size:13px;color:{MUTE}">{tr('dl', lang)} <b style="color:{INK}">{e(t.get('dl') or '—')}</b>{(' · ' + e(', '.join(t.get('items') or []))) if t.get('items') else ''}</div>
{ai}{pp}{badge}
<div style="margin-top:6px;font-size:13px">{' · '.join(links)}</div></td></tr>"""


def section(title, inner):
    return f'<h2 style="font-size:17px;margin:26px 0 6px;color:{INK}">{e(title)}</h2>{inner}'


def render(s, state, groups, reminders, alerts, soon, copy_by=None):
    """groups: [(label or '', items, categories of that profile, client row or None)].
    copy_by: consultant's company name when this is the copy sent to the client itself."""
    lang = lang_of(s)
    n = sum(len(g[1]) for g in groups)
    parts, subj_bits = [], []
    if reminders:
        subj_bits.append(tr("n_dl", lang, n=len(reminders)))
        rows = "".join(f'<li style="margin:4px 0"><a href="{e(r["url"])}" style="color:{INK}">{e(r["subj"])}</a> — {e(r["cust"])}, '
                       f'<b>{e(r["dl"])}</b></li>' for r in reminders)
        parts.append(section(tr("tomorrow", lang), f'<ul style="padding-left:18px;margin:0">{rows}</ul>'))
    if alerts:
        subj_bits.append(tr("partner_bl", lang))
        rows = "".join(f'<li style="margin:4px 0">{e(a)}</li>' for a in alerts)
        parts.append(section(tr("partners_h", lang), f'<ul style="padding-left:18px;margin:0;color:#c8321e">{rows}</ul>'))
    for label, items, cats, who in groups:
        if not items: continue
        rows = "".join(notice_html(t, ", ".join(cat_name(c, lang) for c in t["cats"] if c in cats), past_prices(t), lang, who) for t in items)
        parts.append(section(f"{label} ({len(items)})" if label else f"{tr('new', lang)} ({len(items)})",
                             f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0">{rows}</table>'))
    if n: subj_bits.insert(0, tr("n_new", lang, n=n))
    if soon:
        rows = "".join(f'<li style="margin:4px 0"><b>{e(x["name"][:80])}</b> — {e(x["buyer"])}. {tr("soon_last", lang)} {fmt_day(x["last"], lang)} '
                       f'{x["last"][:4]}, {amd(x.get("price"), lang)}{(", " + tr("winner", lang) + " " + e(x["win"])) if x.get("win") else ""}</li>' for x in soon)
        parts.append(section(tr("soon_h", lang),
                             f'<p style="margin:0 0 6px;font-size:13px;color:{MUTE}">{tr("soon_p", lang)}</p><ul style="padding-left:18px;margin:0">{rows}</ul>'))
        subj_bits.append(tr("soon_s", lang))
    if not parts: return None
    subject = tr("subject", lang, d=fmt_day(DAY, lang)) + " · " + ", ".join(subj_bits)
    unsub = f"{site(lang)}/unsub.html?t={s['unsub_token']}" if not copy_by else f"mailto:{s.get('reply_to', '')}?subject=unsubscribe"
    acc = f"{site(lang)}/account.html"
    end = s.get("paid_until") if state == "active" else s.get("trial_until")
    left = (dt.date.fromisoformat(end) - TODAY).days if end else 99
    remind = ""
    if left <= 3 and not copy_by:
        what = tr("trial_ends", lang) if state == "trial" else tr("sub_ends", lang)
        remind = (f'<p style="margin:0 0 18px;padding:12px 14px;border:1px solid #c8321e;border-radius:8px">'
                  + tr("ends", lang, what=what, d=fmt_on(end, lang), acc=acc) + '</p>')
    ai_used = any(summary(t, lang) for g in groups for t in g[1])
    dis = tr("dis_ai", lang) if ai_used else tr("dis", lang)
    orig = tr("orig", lang)
    body = f"""<!doctype html><html lang="{lang}"><body style="margin:0;background:{BG}">
<div style="max-width:660px;margin:0 auto;padding:24px 18px;font-family:'Noto Sans Armenian','Noto Sans',Arial,sans-serif;color:{INK};line-height:1.5">
<div style="border-bottom:3px solid {INK};padding-bottom:8px;margin-bottom:18px;font-weight:800;font-size:20px">{e(BRAND)}</div>
<h1 style="font-size:22px;margin:0 0 6px">{tr('h1', lang, d=fmt_day(DAY, lang), n=n)}</h1>
<p style="margin:0 0 6px;color:{MUTE}">{e(s.get('company'))}</p>
{remind}{''.join(parts)}
<p style="font-size:13px;color:{MUTE};margin-top:22px">{e(tr('copy_foot', lang, c=copy_by, b=BRAND)) if copy_by else tr('foot', lang, acc=acc, tools=site(lang) + '/tools.html', unsub=unsub)}</p>
<p style="font-size:12px;color:{MUTE}">{tr('src', lang, dis=dis)}{(' ' + orig) if orig else ''}</p>
</div></body></html>"""
    text = [subject, ""]
    for r in reminders: text.append(f"{tr('tomorrow', lang)}: {r['subj']} — {r['dl']} {r['url']}")
    for a in alerts: text.append(f"{tr('bl_short', lang)}: " + a)
    for label, items, *_ in groups:
        if label and items: text += ["", label]
        for t in items:
            text += [f"- {t.get('subj')} — {t.get('cust')}",
                     f"  {tr('kind', lang).get(t.get('kind'), '')} {t.get('code')}, {tr('dl', lang)} {t.get('dl') or '—'}",
                     *([f"  {summary(t, lang)}"] if summary(t, lang) else []), f"  {t.get('url')}", ""]
    text += ["", tr('copy_foot', lang, c=copy_by, b=BRAND)] if copy_by else ["", f"{tr('acc_t', lang)} {acc}", f"{tr('unsub_t', lang)} {unsub}"]
    return subject, body, "\n".join(text), unsub


def telegram_messages(groups, reminders, alerts, soon, lang="hy"):
    blocks = []
    if reminders:
        blocks.append(f"<b>{tr('tomorrow', lang)}</b>\n" + "\n".join(f'• <a href="{e(r["url"])}">{e(r["subj"])}</a> — {e(r["dl"])}' for r in reminders))
    if alerts:
        blocks.append(f"<b>{tr('bl_short', lang)}</b>\n" + "\n".join("• " + e(a) for a in alerts))
    for label, items, *_ in groups:
        for t in items:
            flag = "🔴 " if t.get("v") == "risk" else ("🟡 " if t.get("v") == "warn" else "")
            line = (f'{flag}<a href="{e(t.get("url"))}">{e(t.get("subj"))}</a>\n{e(t.get("cust"))}\n'
                    f'{tr("dl", lang)} <b>{e(t.get("dl") or "—")}</b>' + (f"\n<i>{e(label)}</i>" if label else ""))
            if summary(t, lang): line += f"\n{e(summary(t, lang))}"
            vd = verdict(t, lang)
            if lang != "hy" and t.get(f"subj_{lang}"): line = line.replace("</a>\n", f"</a>\n<i>{e(t[f'subj_{lang}'])}</i>\n", 1)
            if vd and t.get("note"): line += f"\n{vd[0]}: {e(t.get(f'note_{lang}') or t['note'])}"
            line += f'\n<a href="{e(track_link(t, lang))}">{tr("track", lang)}</a>'
            blocks.append(line)
    if soon:
        blocks.append(f"<b>{tr('soon_h', lang)}</b>\n" + "\n".join(f'• {e(x["name"][:60])} — {e(x["buyer"][:50])} ({tr("prev", lang)} {x["last"]})' for x in soon))
    head = f"<b>{e(BRAND)}</b> · {fmt_day(DAY, lang)}\n\n"
    msgs, cur = [], head
    for b in blocks:
        if len(cur) + len(b) + 2 > 3900: msgs.append(cur); cur = ""
        cur += b + "\n\n"
    if cur.strip(): msgs.append(cur)
    return msgs


def month_notices():
    """Notices of the previous calendar month that are still in data/days.json (it keeps ~30 days)."""
    first = TODAY.replace(day=1); prev_last = first - dt.timedelta(days=1); prev_first = prev_last.replace(day=1)
    data = json.load(open(os.path.join(HERE, "..", "data", "days.json"), encoding="utf8"))
    out = []
    for d in data["days"]:
        if str(prev_first) <= d["date"] <= str(prev_last):
            for t in d["tenders"]:
                t["cats"] = categorize_record(t); out.append(t)
    return out, prev_first


def report(s, profiles, notices, month, copy_by=None):
    """profiles: [(label, profile dict)] -> (subject, html, text)"""
    lang = lang_of(s)
    m = f"{MON_NOM[lang][month.month - 1]} {month.year}"
    rows, text = [], [tr("rep_subject", lang, m=m), ""]
    for label, prof in profiles:
        items = matches(prof, notices)
        flagged = sum(1 for t in items if t.get("v") == "risk")
        buyers = {}
        for t in items: buyers[t.get("cust") or "—"] = buyers.get(t.get("cust") or "—", 0) + 1
        top = ", ".join(f"{b} ({n})" for b, n in sorted(buyers.items(), key=lambda x: -x[1])[:3]) or "—"
        rows.append(f'<tr><td style="padding:8px;border-bottom:1px solid {RULE}"><b>{e(label)}</b></td>'
                    f'<td style="padding:8px;border-bottom:1px solid {RULE};text-align:right">{len(items)}</td>'
                    f'<td style="padding:8px;border-bottom:1px solid {RULE};text-align:right;color:#c8321e">{flagged}</td>'
                    f'<td style="padding:8px;border-bottom:1px solid {RULE};font-size:13px">{e(top)}</td></tr>')
        text.append(f"{label}: {len(items)} / {flagged} — {top}")
    cols = tr("rep_cols", lang)
    head = "".join(f'<th style="text-align:left;padding:8px;font-size:12px;color:{MUTE}">{c}</th>' for c in cols)
    foot = e(tr("copy_foot", lang, c=copy_by, b=BRAND)) if copy_by else tr("rep_note", lang)
    body = f"""<!doctype html><html lang="{lang}"><body style="margin:0;background:{BG}">
<div style="max-width:660px;margin:0 auto;padding:24px 18px;font-family:'Noto Sans Armenian','Noto Sans',Arial,sans-serif;color:{INK};line-height:1.5">
<div style="border-bottom:3px solid {INK};padding-bottom:8px;margin-bottom:18px;font-weight:800;font-size:20px">{e(BRAND)}</div>
<h1 style="font-size:22px;margin:0 0 14px">{e(tr('rep_h1', lang, m=m))}</h1>
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:#fff;border:1px solid {RULE}"><tr>{head}</tr>{''.join(rows)}</table>
<p style="font-size:12px;color:{MUTE};margin-top:16px">{foot}</p></div></body></html>"""
    return tr("rep_subject", lang, m=m), body, "\n".join(text)


# ---------- sending ----------
def send_mail(to, subject, body, text, unsub, sender_name=None, reply_to=None):
    m = re.match(r"\s*(.*?)\s*<([^>]+)>", MAIL_FROM)
    sender = {"name": m.group(1), "email": m.group(2)} if m else {"email": MAIL_FROM}
    if sender_name: sender["name"] = sender_name[:70]
    msg = {"sender": sender, "to": [{"email": to}], "subject": subject, "htmlContent": body, "textContent": text,
           "headers": {"List-Unsubscribe": f"<{unsub}>"}}
    if reply_to: msg["replyTo"] = {"email": reply_to}
    for i in range(3):
        r = requests.post("https://api.brevo.com/v3/smtp/email", timeout=60, headers={"api-key": BREVO, "accept": "application/json"}, json=msg)
        if r.status_code < 300: return True
        print("brevo", r.status_code, r.text[:200], file=sys.stderr); time.sleep(5 * (i + 1))
    return False


def send_tg(chat, msgs):
    ok = True
    for m in msgs:
        r = requests.post(f"https://api.telegram.org/bot{TG}/sendMessage", timeout=60,
                          json={"chat_id": chat, "text": m, "parse_mode": "HTML", "disable_web_page_preview": True})
        if r.status_code >= 300: print("telegram", r.status_code, r.text[:200], file=sys.stderr); ok = False
        time.sleep(0.2)
    return ok


def main():
    if not LOCAL and not (SB and SKEY):
        print("notify: SUPABASE_URL / SUPABASE_SERVICE_KEY not set - skipped"); return 0
    notices = day_notices()
    subs, clients, tracked, sent = load()
    bl, soon = public_json("blacklist.json"), public_json("soon.json")
    month, month_start = month_notices() if REPORT_DAY else ([], None)
    os.makedirs("out_mail", exist_ok=True)
    stats = dict(mail=0, telegram=0, client_copies=0, reports=0, empty=0, inactive=0, already=0, failed=0)

    def deliver(to, subject, body, text, unsub, tag, **kw):
        if DRY:
            open(os.path.join("out_mail", f"{tag}.html"), "w", encoding="utf8").write(body)
            print("DRY", tag, to, subject); return True
        return send_mail(to, subject, body, text, unsub, **kw) if BREVO else False

    for s in subs:
        state = effective(s)
        if state in ("paused", "expired", "blocked"): stats["inactive"] += 1; continue
        if s["id"] in sent: stats["already"] += 1; continue
        lang = lang_of(s)
        mine = [c for c in clients if c["owner"] == s["id"]] if s.get("plan") == "consult" else []
        groups = [("", matches(s, notices, s.get("only_flagged")), set(s.get("categories") or []), None)]
        for c in mine:
            label = f"{c['company']} ({tr('tin', lang)} {c['tin']})" if c.get("tin") else c["company"]
            groups.append((label, matches(c, notices), set(c.get("categories") or []), c))
        rem = [r for r in tracked if r["subscriber_id"] == s["id"]]
        alerts = partner_alerts(s, bl, lang)
        for c in mine:
            alerts += [tr("partner_of", lang, c=c["company"]) + a for a in partner_alerts(c, bl, lang)]
        sn = soon_for(set().union(*[g[2] for g in groups]), soon)

        # monthly report for consultants (1st of the month)
        if REPORT_DAY and mine and month:
            profiles = [(s.get("company") or tr("you", lang), s)] + [(c["company"], c) for c in mine]
            subj, body, text = report(s, profiles, month, month_start)
            if s.get("email_on", True) and deliver(s["email"], subj, body, text, f"{site(lang)}/unsub.html?t={s['unsub_token']}", f"{s['id']}.report"):
                stats["reports"] += 1
            for c in mine:
                if c.get("send_copy") and c.get("email"):
                    subj, body, text = report(s, [(c["company"], c)], month, month_start, copy_by=s.get("company"))
                    deliver(c["email"], subj, body, text, f"mailto:{s['email']}?subject=unsubscribe", f"{s['id']}.report.{c['id']}",
                            sender_name=f"{s.get('company') or BRAND} via {BRAND}", reply_to=s["email"])

        r = render(s, state, groups, rem, alerts, sn)
        if not r: stats["empty"] += 1; continue
        subject, body, text, unsub = r
        n = sum(len(g[1]) for g in groups)
        ok = True
        if s.get("email_on", True):
            ok = deliver(s["email"], subject, body, text, unsub, s["id"]); stats["mail"] += ok
        if s.get("telegram_chat_id"):
            msgs = telegram_messages(groups, rem, alerts, sn, lang)
            if DRY:
                open(os.path.join("out_mail", f"{s['id']}.tg.txt"), "w", encoding="utf8").write("\n---\n".join(msgs))
            elif TG:
                ok = send_tg(s["telegram_chat_id"], msgs) and ok; stats["telegram"] += 1
        # consultant: each client that asked for it gets their own copy, from the consultant
        for (label, items, cats, c) in groups[1:]:
            if not (items and c.get("send_copy") and c.get("email")): continue
            cs = {"company": c["company"], "lang": lang, "unsub_token": "", "reply_to": s["email"], "paid_until": "2999-12-31"}
            cr = render(cs, "active", [("", items, cats, c)], [], partner_alerts(c, bl, lang), [], copy_by=s.get("company") or BRAND)
            if cr and deliver(c["email"], cr[0], cr[1], cr[2], cr[3], f"{s['id']}.copy.{c['id']}",
                              sender_name=f"{s.get('company') or BRAND} via {BRAND}", reply_to=s["email"]):
                stats["client_copies"] += 1
        if DRY: continue
        if ok:
            sb_post("sends", {"subscriber_id": s["id"], "day": DAY, "n": n})
            for x in rem: sb_patch(f"tracked?id=eq.{x['id']}", {"reminded": True})
        else:
            stats["failed"] += 1
        time.sleep(0.3)
    print("notify", DAY, len(notices), "notices", stats)
    return 0

if __name__ == "__main__":
    sys.exit(main())
