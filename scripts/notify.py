#!/usr/bin/env python3
"""Morning digest: e-mail and Telegram to each subscriber with the notices of one day that match
their categories, plus deadline reminders, past prices, blacklist alerts for watched partners and
(on Mondays) purchases expected soon.

Usage: python3 notify.py [YYYY-MM-DD]     (default: yesterday, Yerevan time)

Environment:
  SUPABASE_URL, SUPABASE_SERVICE_KEY   subscribers (service_role key: server-side only!)
  BREVO_API_KEY                        e-mail (brevo.com)
  MAIL_FROM                            "GnumnerAI <info@yourdomain.am>" (sender verified in Brevo)
  TELEGRAM_BOT_TOKEN                   Telegram bot (optional)
  SITE_URL                             address of the landing; Russian and English pages live in /ru and /en
  BRAND                                brand name in the header (default GnumnerAI)
  DRY_RUN=1                            do not send, write previews to out_mail/
  FORCE_WEEKLY=1                       send the Sunday recap today (testing)
  SUBSCRIBERS_JSON=path                read subscribers (and optional "clients", "tracked") from a local file (testing)
"""
import datetime as dt, html, json, os, re, sys, time
from urllib.parse import urlencode
import requests
from categories import categorize_record, NAMES
from regions import region_name

HERE = os.path.dirname(os.path.abspath(__file__))
YER = dt.timezone(dt.timedelta(hours=4))
TODAY = dt.datetime.now(YER).date()
DAY = sys.argv[1] if len(sys.argv) > 1 else str(TODAY - dt.timedelta(days=1))
SB = os.environ.get("SUPABASE_URL", "").rstrip("/")
SKEY = os.environ.get("SUPABASE_SERVICE_KEY", "")
BREVO = os.environ.get("BREVO_API_KEY", "")
TG = os.environ.get("TELEGRAM_BOT_TOKEN", "")
MAIL_FROM = os.environ.get("MAIL_FROM", "") or "GnumnerAI <noreply@example.com>"
SITE = (os.environ.get("SITE_URL", "") or "https://example.am").rstrip("/")
BRAND = os.environ.get("BRAND", "") or "GnumnerAI"
LOCAL = os.environ.get("SUBSCRIBERS_JSON", "")
DRY = bool(os.environ.get("DRY_RUN")) or bool(LOCAL)
# test send: only the subscriber whose e-mail or company matches TEST_TO, first 10 notices, "[Test]" in the subject;
# nothing is recorded, so the real alert for that day still goes out
TEST = os.environ.get("TEST_TO", "").strip().lower()
MONDAY = TODAY.weekday() == 0 or bool(os.environ.get("FORCE_SOON"))
REPORT_DAY = TODAY.day == 1 or bool(os.environ.get("FORCE_REPORT"))   # consultant monthly report
WEEKLY = TODAY.weekday() == 6 or bool(os.environ.get("FORCE_WEEKLY"))   # Sunday recap of the previous Sunday..Saturday
CONSULT = ("consult", "consult_y", "consult_pro", "consult_pro_y")
ACC = ("acc", "acc_y")                                                                            # «Հաշվապահ»: legal changes only, no tender alerts                             # consultant plans: client companies
WATCH = ("watch", "watch_org", "watch_y", "watch_org_y")                                         # Monitoring plans: flagged notices only, all industries

KIND = {"gnanshum": "Գնանշման հարցում", "bac": "Բաց մրցույթ", "achurd": "Էլ. աճուրդ"}   # keys = procedure types
INK, MUTE, RULE, BG = "#1d1b2e", "#5b5870", "#e4e1f0", "#f3f2f8"
VIOLET, SOFT, RED, AMBER = "#4b3aa8", "#efedf9", "#c8321e", "#9a6a00"
LOGO = SITE + "/logo-128.png"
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
 "p_head": {"hy": "🏢 Մասնավոր մրցույթներ", "ru": "🏢 Частные тендеры", "en": "🏢 Private tenders"},
 "p_tag": {"hy": "Մասնավոր", "ru": "Частный", "en": "Private"},
 "p_contact": {"hy": "Կոնտակտ՝", "ru": "Контакт:", "en": "Contact:"},
 "p_files": {"hy": "Ֆայլեր (PDF)՝", "ru": "Файлы (PDF):", "en": "Files (PDF):"},
 "p_note": {"hy": "Մասնավոր մրցույթները «Գնումների մասին» օրենքով չեն կարգավորվում. պայմանները և ընտրությունը որոշում է պատվիրատուն։ Հայտը ներկայացրեք ուղիղ նրան։",
            "ru": "Частные тендеры не регулируются законом «О закупках»: условия и выбор определяет заказчик. Заявку подавайте напрямую ему.",
            "en": "Private tenders are not governed by the procurement law: the buyer sets the terms and chooses. Bid directly to the buyer."},
 "p_n": {"hy": "{n} մասնավոր", "ru": "частных: {n}", "en": "{n} private"},
 "price": {"hy": "Նախահաշվային գին՝", "ru": "Сметная стоимость:", "en": "Estimated price:"},
 "docs": {"hy": "📋 Պատրաստել՝", "ru": "📋 Подготовить:", "en": "📋 Prepare:"},
 "traps": {"hy": "⚠️ Ուշադրություն՝", "ru": "⚠️ Обратите внимание:", "en": "⚠️ Watch out:"},
 "h_head": {"hy": "📊 Նման {n} աճուրդում հաղթող գինը նախահաշվայինից միջինը <b>{m}%</b> ցածր էր", "ru": "📊 В {n} похожих аукционах цена победителя была в среднем на <b>{m}%</b> ниже сметной",
            "en": "📊 In {n} similar auctions the winning price was on average <b>{m}%</b> below the estimate"},
 "h_bids": {"hy": ", սովորաբար՝ {b} մասնակից", "ru": ", обычно участников: {b}", "en": ", usually {b} bidders"},
 "h_range": {"hy": "Այս հայտարարության համար՝ մոտավորապես <b>{a} – {b}</b>", "ru": "Для этой закупки — примерно <b>{a} – {b}</b>", "en": "For this notice: roughly <b>{a} – {b}</b>"},
 "h_past": {"hy": "📊 Նման նախկին աճուրդներ՝", "ru": "📊 Похожие прошлые аукционы:", "en": "📊 Similar past auctions:"},
 "h_same": {"hy": "այս պատվիրատուն", "ru": "этот заказчик", "en": "this buyer"},
 "h_top": {"hy": "🏆 Նման աճուրդներում հաճախ հաղթում են՝", "ru": "🏆 В похожих аукционах чаще всего побеждают:", "en": "🏆 Most frequent winners of similar auctions:"},
 "h_wins": {"hy": "{w} հաղթանակ", "ru": "побед: {w}", "en": "{w} wins"},
 "h_est": {"hy": "նախահաշվային՝", "ru": "смета:", "en": "estimate:"},
 "h_note": {"hy": "Հաշվարկը նախկին աճուրդների վիճակագրություն է, ոչ թե երաշխիք։", "ru": "Это статистика прошлых аукционов, а не гарантия.", "en": "Statistics from past auctions, not a guarantee."},
 "ask": {"hy": "🤖 Մանրամասն և հարց AI-ին", "ru": "🤖 Подробнее и вопрос ИИ", "en": "🤖 Details and ask AI"},
 "dot": {"hy": "։", "ru": ".", "en": "."},
 "q_subj": {"hy": "{b}. այսօր Ձեր ոլորտներում նոր հայտարարություն չկա", "ru": "{b}: сегодня в ваших отраслях новых объявлений нет",
            "en": "{b}: no new notices in your industries today"},
 "q_h1": {"hy": "Այսօր նոր հայտարարություն չկա", "ru": "Сегодня новых объявлений нет", "en": "No new notices today"},
 "q_body": {"hy": "Նախորդ օրը ({d}) Ձեր ընտրած ոլորտներում նոր գնումներ չեն հրապարակվել։ Համակարգն աշխատում է. վաղը առավոտյան նորից կստուգենք և կուղարկենք նորերը, եթե լինեն։",
            "ru": "За прошлый день ({d}) в выбранных вами отраслях новых закупок не опубликовано. Система работает: завтра утром мы снова проверим и пришлём новые, если они появятся.",
            "en": "No new procurements were published in your industries on the previous day ({d}). Everything is working: we will check again tomorrow morning and send any new ones."},
 "q_tip": {"hy": "Ցանկանո՞ւմ եք ավելի շատ հայտարարություններ ստանալ. ավելացրեք ոլորտներ <a href=\"{acc}\">Ձեր էջում</a>։",
           "ru": "Хотите получать больше объявлений? Добавьте отрасли <a href=\"{acc}\">в личном кабинете</a>.",
           "en": "Want more notices? Add industries <a href=\"{acc}\">in your account</a>."},
 "q_note": {"hy": "Այս կարճ նամակը գալիս է միայն փորձաշրջանի ընթացքում, որ իմանաք՝ ամեն ինչ աշխատում է։",
            "ru": "Это короткое письмо приходит только во время пробного периода, чтобы вы знали, что всё работает.",
            "en": "This short note is sent only during the trial, so you know everything is working."},
 "greet": {"hy": "Հարգելի՜ գործընկեր, կից ուղարկում ենք հայտարարությունների մասին ինֆորմացիան։",
           "ru": "Уважаемый партнёр! Направляем Вам информацию об объявлениях о закупках.",
           "en": "Dear partner, please find below the information on procurement notices."},
 "regards": {"hy": "Հարգանքով՝\n{b} թիմ 🩷", "ru": "С уважением,\nкоманда {b} 🩷", "en": "Kind regards,\nThe {b} team 🩷"},
 "n_flag": {"hy": "խտրական նշումով՝ {n}", "ru": "с пометкой о дискриминации: {n}", "en": "flagged: {n}"},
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
 "b_track": {"hy": "Մասնակցում եմ", "ru": "Участвую", "en": "I'm bidding"},
 "b_prices": {"hy": "Նախկին գներ", "ru": "Прошлые цены", "en": "Past prices"},
 "b_ask": {"hy": "Հարց AI-ին", "ru": "Вопрос ИИ", "en": "Ask AI"},
 "b_open": {"hy": "Հրավերը", "ru": "Приглашение", "en": "Invitation"},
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
 "lg_h": {"hy": "Օրենսդրական փոփոխություններ", "ru": "Изменения законодательства", "en": "Legal and tax changes"},
 "lg_s": {"hy": "{n} օրենսդրական փոփոխություն", "ru": "изменений законодательства: {n}", "en": "{n} legal change(s)"},
 "lg_greet": {"hy": "Հարգելի՜ գործընկեր, ներկայացնում ենք հաշվապահներին վերաբերող օրենսդրական փոփոխությունները։", "ru": "Уважаемый коллега, направляем изменения законодательства, важные для бухгалтеров.", "en": "Dear colleague, here are the legal changes that matter to accountants."},
 "lg_note": {"hy": "e-draft.am-ի նախագծեր և ՊԵԿ-ի հրապարակումներ՝ ընտրված և ամփոփված AI-ով։ Թեմաները փոխում եք «Իմ էջում»։", "ru": "Проекты с e-draft.am и публикации КГД, отобраны и кратко изложены ИИ (на армянском). Темы меняются в «Моей странице».", "en": "Drafts from e-draft.am and State Revenue Committee news, selected and summarised by AI (in Armenian). Change topics on My page."},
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
 "copy_foot": {"hy": "Այս ծանուցումը Ձեզ համար պատրաստել է {c}-ն ({b} ծառայության միջոցով)։ Հարցերի կամ դադարեցնելու համար պատասխանեք այս նամակին։",
               "ru": "Это уведомление подготовила для вас компания {c} (через сервис {b}). Чтобы задать вопрос или отписаться, ответьте на это письмо.",
               "en": "This alert was prepared for you by {c} (via {b}). Reply to this e-mail with questions or to stop receiving it."},
 "partner_of": {"hy": "{c}-ի գործընկեր՝ ", "ru": "Партнёр {c}: ", "en": "{c} partner: "},
 "rep_subject": {"hy": "Ամսական հաշվետվություն՝ {m}", "ru": "Ежемесячный отчёт: {m}", "en": "Monthly report: {m}"},
 "rep_h1": {"hy": "{m}՝ գնումներ Ձեր ոլորտներում", "ru": "{m}: закупки в ваших отраслях", "en": "{m}: tenders in your industries"},
 "rep_cols": {"hy": ["Ընկերություն", "Հայտարարություններ", "Խտրական բնութագրով", "Ամենաակտիվ պատվիրատուները"],
              "ru": ["Компания", "Объявлений", "С дискриминационным ТЗ", "Самые активные заказчики"],
              "en": ["Company", "Notices", "With biased spec", "Most active buyers"]},
 "rep_note": {"hy": "Հաշվարկը՝ gnumner.minfin.am-ի հայտարարություններից՝ ըստ յուրաքանչյուր ընկերության ոլորտների։",
              "ru": "Подсчёт по объявлениям gnumner.minfin.am с учётом отраслей каждой компании.",
              "en": "Counted from gnumner.minfin.am notices using each company's industries."},
 "you": {"hy": "Ձեր ընկերությունը", "ru": "Ваша компания", "en": "Your company"},
 # Monitoring plans: cautious wording, the flag is an automatic assessment
 "w_risk": {"hy": "Հնարավոր սահմանափակող պահանջ", "ru": "Возможно ограничивающее требование", "en": "Possibly restrictive requirement"},
 "w_warn": {"hy": "Ուշադրություն պահանջող պայման", "ru": "Условие, требующее внимания", "en": "Condition worth a closer look"},
 "w_new": {"hy": "Նշված հայտարարություններ", "ru": "Отмеченные объявления", "en": "Flagged notices"},
 "w_dis": {"hy": "Նշումը ավտոմատ (AI) գնահատական է, ոչ թե իրավական եզրակացություն կամ խախտման փաստ։ Հրապարակելուց կամ բողոքարկելուց առաջ ստուգեք հրավերի բնօրինակը։",
           "ru": "Пометка — автоматическая (ИИ) оценка, а не юридическое заключение или факт нарушения. Перед публикацией или обжалованием сверьтесь с оригиналом приглашения.",
           "en": "The flag is an automatic (AI) assessment, not a legal opinion or a finding of a violation. Check the original invitation before publishing or appealing."},
 "w_arch": {"hy": "Ամբողջ արխիվը՝ <a href=\"{mon}\">Մոնիտորինգի էջում</a>։", "ru": "Весь архив — на <a href=\"{mon}\">странице мониторинга</a>.",
            "en": "The full archive is on <a href=\"{mon}\">the Monitoring page</a>."},
 # Sunday recap
 "wk_subject": {"hy": "Շաբաթվա ամփոփում՝ {a} – {b}", "ru": "Итоги недели: {a} – {b}", "en": "Weekly recap: {a} – {b}"},
 "wk_h1": {"hy": "Շաբաթվա ամփոփում՝ {a} – {b}", "ru": "Итоги недели: {a} – {b}", "en": "Weekly recap: {a} – {b}"},
 "wk_count": {"hy": "Այս շաբաթ Ձեր ոլորտներում՝ <b>{n}</b> հայտարարություն, որից <b>{o}</b>-ը դեռ բաց է, <b>{c}</b>-ը՝ փակված։",
              "ru": "За неделю в ваших отраслях: <b>{n}</b> объявлений, из них открыто <b>{o}</b>, закрыто <b>{c}</b>.",
              "en": "This week in your industries: <b>{n}</b> notice(s), <b>{o}</b> still open, <b>{c}</b> closed."},
 "wk_count_w": {"hy": "Այս շաբաթ՝ <b>{n}</b> նշված հայտարարություն, որից <b>{o}</b>-ը դեռ բաց է։",
                "ru": "За неделю: <b>{n}</b> отмеченных объявлений, из них открыто <b>{o}</b>.",
                "en": "This week: <b>{n}</b> flagged notice(s), <b>{o}</b> still open."},
 "wk_none": {"hy": "Այս շաբաթ Ձեր ոլորտներում նոր հրապարակում չի եղել։", "ru": "На этой неделе новых публикаций в ваших отраслях не было.",
             "en": "There were no new notices in your industries this week."},
 "wk_none_w": {"hy": "Այս շաբաթ նշված հայտարարություն չի եղել։", "ru": "На этой неделе отмеченных объявлений не было.",
               "en": "There were no flagged notices this week."},
 "wk_open": {"hy": "Դեռ բաց են (ըստ վերջնաժամկետի)", "ru": "Ещё открыты (по сроку подачи)", "en": "Still open (by deadline)"},
 "wk_flag": {"hy": "Որից խտրական կամ կասկածելի բնութագրով", "ru": "Из них с дискриминационным или сомнительным ТЗ", "en": "Of these, with a biased or doubtful spec"},
 "wk_more": {"hy": "Եվս {n} հայտարարություն կա այս շաբաթվա ամենօրյա ծանուցումներում։", "ru": "Ещё {n} — в ежедневных уведомлениях этой недели.",
             "en": "{n} more are in this week's daily alerts."},
 "wk_off": {"hy": "Կիրակնօրյա ամփոփումը կարող եք անջատել <a href=\"{acc}\">Իմ էջում</a>։", "ru": "Воскресные итоги можно отключить в <a href=\"{acc}\">личном кабинете</a>.",
            "en": "You can turn off the Sunday recap in <a href=\"{acc}\">your account</a>."},
 "wk_tg": {"hy": "Շաբաթվա ամփոփում", "ru": "Итоги недели", "en": "Weekly recap"},
}
MON_NOM = {"hy": ["Հունվար", "Փետրվար", "Մարտ", "Ապրիլ", "Մայիս", "Հունիս", "Հուլիս", "Օգոստոս", "Սեպտեմբեր", "Հոկտեմբեր", "Նոյեմբեր", "Դեկտեմբեր"],
           "ru": ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"],
           "en": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]}


def tr(key, lang, **kw):
    v = T[key][lang] if lang in T[key] else T[key]["hy"]
    return v.format(**kw) if kw else v
def lang_of(s): return s.get("lang") if s.get("lang") in LANGS else "hy"
def reg(t, lang):
    """Region shown next to the buyer: its name, or "region unclear"; nothing for notices processed before regions existed."""
    return region_name(t["reg"], lang) if "reg" in t else ""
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
CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ue000-\uf8ff]")
def e(s): return html.escape(CTRL.sub("", str(s or "").replace("\uf6b6", "«").replace("\uf6b7", "»")))


def regards_html(lang):
    a, b = tr("regards", lang, b=BRAND).split("\n", 1)
    return f'<p style="margin:28px 0 0;font-size:15px;line-height:1.6;color:{INK}">{e(a)}<br><b>{e(b)}</b></p>'


def regards_text(lang): return tr("regards", lang, b=BRAND)


def shell(lang, h1, sub, inner, foot, greet=""):
    """Common e-mail frame: logo header, white sheet (optional greeting first), sign-off, muted footer."""
    return f"""<!doctype html><html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>a{{color:#4b3aa8}}</style></head>
<body style="margin:0;padding:0;background:{BG}">
<div style="max-width:640px;margin:0 auto;padding:24px 12px;font-family:'Noto Sans Armenian','Noto Sans',Arial,Helvetica,sans-serif;color:{INK};line-height:1.5">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin:0 0 14px"><tr>
<td style="vertical-align:middle;width:44px"><img src="{LOGO}" width="36" height="36" alt="{e(BRAND)}" style="display:block;border:0;border-radius:9px"></td>
<td style="vertical-align:middle;font-size:20px;font-weight:800;letter-spacing:-.2px">{e(BRAND[:-2] if BRAND.endswith("AI") else BRAND)}<span style="color:{VIOLET}">{"AI" if BRAND.endswith("AI") else ""}</span></td>
</tr></table>
<div style="background:#ffffff;border:1px solid {RULE};border-radius:14px;padding:26px 22px">
{f'<p style="margin:0 0 16px;font-size:15px;line-height:1.6;color:{INK}">{e(greet)}</p>' if greet else ''}
<h1 style="font-size:22px;line-height:1.3;margin:0 0 6px;color:{INK}">{h1}</h1>
{f'<p style="margin:0 0 4px;color:{MUTE};font-size:14px">{sub}</p>' if sub else ''}
{inner}
{regards_html(lang)}
</div>
<div style="padding:16px 8px 0;font-size:12px;line-height:1.6;color:{MUTE}">{foot}</div>
</div></body></html>"""
def amd(n, lang="hy"): return (f"{int(n):,} " + {"hy": "դրամ", "ru": "драм", "en": "AMD"}[lang]) if n else "—"
def summary(t, lang):
    """AI summary in the subscriber's language if classify produced one."""
    return t.get(f"sum_{lang}") or (t.get("sum") if lang == "hy" else "") or ""
def tlist(t, k, lang):
    return (t.get(f"{k}_{lang}") if lang != "hy" else None) or t.get(k) or []


def nkey(t):
    c = t.get("code")
    return f"{t.get('kind')}:{c if c and c != '—' else t.get('url')}"


def notice_link(t, lang): return f"{site(lang)}/notice.html?" + urlencode({"k": nkey(t)})


def hint_html(t, lang):
    h = t.get("hint")
    if not h: return ""
    out = ""
    if h.get("med") is not None:
        out += tr("h_head", lang, n=h["nd"], m=round(h["med"] * 100)) + (tr("h_bids", lang, b=h["bids"]) if h.get("bids") else "") + tr("dot", lang)
        if h.get("range"): out += " " + tr("h_range", lang, a=amd(h["range"][0], lang), b=amd(h["range"][1], lang)) + tr("dot", lang)
        out = f'<div style="margin-top:8px;font-size:13px;line-height:1.5">{out} <span style="color:{MUTE}">{tr("h_note", lang)}</span></div>'
    rows = "".join(f'<li style="margin:2px 0">«{e(L["name"][:60])}» — <b>{e(L.get("win") or "—")}</b>, {amd(L["wp"], lang)}'
                   + (f' ({tr("h_est", lang)} {amd(L["est"], lang)})' if L.get("est") else "")
                   + f', {e(L["buyer"][:50])}, {L["d"][:7]}' + (f' · <b style="color:{VIOLET}">{tr("h_same", lang)}</b>' if L.get("same") else "") + "</li>"
                   for L in h.get("lots", [])[:3])
    if rows:
        out += (f'<div style="margin-top:6px;font-size:13px;color:{MUTE}">{"" if h.get("med") is not None else tr("h_past", lang)}'
                f'<ul style="margin:4px 0 0;padding-left:18px">{rows}</ul></div>')
    if h.get("top"):
        who = ", ".join((f'<a href="{site(lang)}/tools.html#rival={i}" style="color:{VIOLET}">{e(n)}</a>' if i else e(n)) + f" ({tr('h_wins', lang, w=w)})"
                        for i, n, w in h["top"])
        out += f'<div style="margin-top:6px;font-size:13px">{tr("h_top", lang)} {who}</div>'
    return out


def hint_tg(t, lang):
    h = t.get("hint")
    if not h or h.get("med") is None: return ""
    s = re.sub("</?b>", "", tr("h_head", lang, n=h["nd"], m=round(h["med"] * 100))) + (tr("h_bids", lang, b=h["bids"]) if h.get("bids") else "") + tr("dot", lang)
    if h.get("range"): s += " " + re.sub("</?b>", "", tr("h_range", lang, a=amd(h["range"][0], lang), b=amd(h["range"][1], lang))) + tr("dot", lang)
    return e(s)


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
        return d["subscribers"], d.get("clients", []), d.get("tracked", []), {}, {}
    subs = sb_get("subscribers?select=*")
    clients = sb_get("clients?select=*")
    tomorrow = str(TODAY + dt.timedelta(days=1))
    tracked = [x for x in sb_get("tracked?select=*&reminded=eq.false") if (x.get("dl") or "")[:10] == tomorrow]
    # notices already sent today, per subscriber (a later run sends only the new ones)
    sent = {s["subscriber_id"]: set(s.get("keys") or []) for s in sb_get(f"sends?select=subscriber_id,keys&day=eq.{DAY}")}
    # deliveries that partly failed today (e.g. the mail service was down): which channels already got what,
    # so a later run sends only the missing part (see v9t-send-retry.sql)
    retry = {}
    try:
        retry = {r["subscriber_id"]: r for r in sb_get(f"send_retry?select=*&day=eq.{DAY}")
                 if r.get("got") is not None or r.get("legal_ok") is not None}
    except Exception as ex: print("send_retry:", ex, file=sys.stderr)   # table missing: old behaviour
    return subs, clients, tracked, sent, retry


def retry_put(sid, fields):
    """Remember (or clear) a partly failed delivery for this subscriber and day. Never fails the run."""
    if DRY or TEST: return
    try: sb_post("send_retry", {"subscriber_id": sid, "day": DAY, "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(), **fields})
    except Exception as ex: print("send_retry:", ex, file=sys.stderr)


def effective(s):
    t = str(TODAY)
    if s.get("status") == "paused": return "paused"
    if s.get("paid_until") and s["paid_until"] >= t: return "active"
    if not s.get("paid_until") and (s.get("trial_until") or "") >= t:
        return "trial"   # a ՀՎՀՀ missing from the state register (often a sole trader / ԱՁ) no longer stops the trial; the admins see it
    return "expired"


def in_regions(prof, t):
    """Region filter: no regions chosen = whole Armenia; a notice whose region is not clear (or that was processed before
    regions existed) is always sent, so nothing is missed."""
    regs = set(prof.get("regions") or [])
    return not regs or not t.get("reg") or t["reg"] in regs


def matches(prof, notices, only_flagged=False):
    cats, kinds = set(prof.get("categories") or []), set(prof.get("kinds") or KIND)
    notices = [t for t in notices if in_regions(prof, t)]
    if prof.get("plan") in WATCH:
        out = [t for t in notices if t.get("kind") in kinds and t.get("v") in ("risk", "warn")]
        return sorted(out, key=lambda t: (0 if t.get("v") == "risk" else 1, t.get("dl") or "9999"))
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
def verdict(t, lang, watch=False):
    if t.get("v") == "risk": return tr("w_risk" if watch else "risk", lang), "#c8321e"
    if t.get("v") == "warn": return tr("w_warn" if watch else "warn", lang), "#9a6a00"
    return None


def notice_html(t, cats_shown, prices, lang="hy", who=None, watch=False):
    badge = ""
    vd = verdict(t, lang, watch)
    if vd:
        lbl, col = vd
        letter = "" if watch else f'<a href="{e(letter_link(t, lang, who))}" style="color:{col}">{tr("letter", lang)}</a>'
        badge = (f'<div style="margin-top:6px;font-size:13px;color:{col}"><b>{lbl}.</b> {e(t.get(f"note_{lang}") or t.get("note"))} {letter}</div>')
    ai = ""
    if summary(t, lang): ai += f'<div style="margin-top:6px;font-size:14px;line-height:1.45">{e(summary(t, lang))}</div>'
    if reqs(t, lang): ai += f'<div style="margin-top:4px;font-size:13px;color:{MUTE}">{tr("check", lang)} ' + " · ".join(e(x) for x in reqs(t, lang)) + "</div>"
    if tlist(t, "docs", lang): ai += f'<div style="margin-top:6px;font-size:13px">{tr("docs", lang)} ' + " · ".join(e(x) for x in tlist(t, "docs", lang)) + "</div>"
    if tlist(t, "traps", lang): ai += f'<div style="margin-top:4px;font-size:13px;color:{AMBER}">{tr("traps", lang)} ' + " · ".join(e(x) for x in tlist(t, "traps", lang)) + "</div>"
    pp = "" if watch else hint_html(t, lang)
    if prices and not pp:
        pp = (f'<div style="margin-top:6px;font-size:13px;color:{MUTE}">{tr("prices", lang)} ' + "; ".join(
            f'«{e(L["name"][:50])}»: <b style="color:{INK}">{amd(L["wp"], lang)}</b>, {e(L["buyer"][:40])}, {L["d"][:7]}, {L["n"]} {tr("bidders", lang)}'
            for L in prices) + "</div>")
    links = [f'<a href="{e(t.get("url"))}" style="color:{INK}">{tr("inv", lang)}</a>']
    if cal_link(t, lang): links.append(f'<a href="{e(cal_link(t, lang))}" style="color:{INK}">{tr("cal", lang)}</a>')
    if not watch: links.append(f'<a href="{e(track_link(t, lang))}" style="color:{INK}">{tr("track", lang)}</a>')
    edge = RED if t.get("v") == "risk" else AMBER if t.get("v") == "warn" else VIOLET
    btn = (f'<a href="{e(t.get("url"))}" style="display:inline-block;background:{VIOLET};color:#ffffff;text-decoration:none;font-weight:700;'
           f'font-size:13px;padding:8px 14px;border-radius:8px;margin:0 6px 6px 0">{tr("inv", lang)}</a>')
    more = "".join(f'<a href="{e(h)}" style="display:inline-block;color:{VIOLET};text-decoration:none;font-weight:600;font-size:13px;'
                   f'padding:7px 12px;border:1px solid {RULE};border-radius:8px;margin:0 6px 6px 0">{lbl}</a>'
                   for h, lbl in [(notice_link(t, lang), tr("ask", lang))] + ([(cal_link(t, lang), tr("cal", lang))] if cal_link(t, lang) else [])
                   + ([] if watch else [(track_link(t, lang), tr("track", lang))]))
    alt = f'<div style="font-size:14px;font-style:italic;color:{MUTE};margin-top:2px">{e(t[f"subj_{lang}"])}</div>' if lang != "hy" and t.get(f"subj_{lang}") else ""
    items = f'<div style="font-size:13px;color:{MUTE};margin-top:4px">{e(", ".join(t.get("items") or []))}</div>' if t.get("items") else ""
    return f"""<tr><td style="padding:0 0 14px">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:#ffffff;border:1px solid {RULE};border-left:4px solid {edge};border-radius:10px">
<tr><td style="padding:16px 18px">
<div style="font-size:12px;color:{MUTE}"><span style="display:inline-block;background:{SOFT};color:{VIOLET};font-weight:700;border-radius:99px;padding:2px 9px;margin-right:6px">{e(tr('kind', lang).get(t.get('kind'), ''))}</span>{e(t.get('code'))}</div>
<div style="font-size:17px;font-weight:700;line-height:1.35;margin:8px 0 2px"><a href="{e(t.get('url'))}" style="color:{INK};text-decoration:none">{e(t.get('subj'))}</a></div>
{alt}
<div style="font-size:14px;color:{MUTE};margin-top:4px">{e(t.get('cust'))}{f' · <span style="white-space:nowrap">📍 {e(reg(t, lang))}</span>' if reg(t, lang) else ''}</div>
<div style="font-size:14px;margin-top:10px;padding:8px 12px;background:{BG};border-radius:8px">⏰ {tr('dl', lang)} <b>{e(t.get('dl') or '—')}</b>{f'<br>💰 {tr("price", lang)} <b>{amd(t["price"], lang)}</b>' if t.get("price") else ''}</div>
{items}{ai}{pp}{badge}
{f'<div style="font-size:12px;color:{MUTE};margin-top:8px">{e(cats_shown)}</div>' if cats_shown else ''}
<div style="margin-top:12px">{btn}{more}</div>
</td></tr></table></td></tr>"""


def section(title, inner):
    return (f'<h2 style="font-size:16px;margin:26px 0 12px;padding-left:10px;border-left:4px solid {VIOLET};color:{INK}">{e(title)}</h2>{inner}')


# ---------- private tenders posted by buyers (post-tender.html, approved by an admin) ----------
def signed_url(path, until):
    """Link to a PDF copy in the private bucket, valid until a week after the deadline."""
    secs = max(86400, int((dt.datetime.fromisoformat(until) + dt.timedelta(days=7) - dt.datetime.now()).total_seconds()))
    r = requests.post(f"{SB}/storage/v1/object/sign/private-tenders/{path}", timeout=60, json={"expiresIn": secs}, headers=H())
    r.raise_for_status()
    return f"{SB}/storage/v1{r.json()['signedURL']}"


def load_private():
    if LOCAL or not (SB and SKEY): return []
    try:
        rows = sb_get(f"private_tenders?select=*&status=eq.approved&alert_day=is.null&deadline=gte.{TODAY}&order=deadline.asc")
    except Exception as ex:
        print("private tenders:", ex, file=sys.stderr); return []
    for p in rows:
        p["key"] = f"private:{p['id']}"
        p["links"] = []
        for f in p.get("pdfs") or []:
            try: p["links"].append((f["name"], signed_url(f["path"], p["deadline"])))
            except Exception as ex: print("private pdf link:", ex, file=sys.stderr)
    return rows


def private_for(s, clients, privs):
    """Approved private tenders in the subscriber's (or their clients') industries; not for Monitoring plans or who turned them off."""
    if not privs or s.get("plan") in WATCH or s.get("only_flagged") or s.get("private_on") is False: return []
    cats = set(s.get("categories") or [])
    for c in clients: cats |= set(c.get("categories") or [])
    return [p for p in privs if p["category"] in cats]


def ptext(p, lang):
    """Title and description for this subscriber's language: the AI version the admin chose, otherwise the buyer's own text."""
    ai = p.get("ai") or {}
    use = p.get("use_edit")
    title = (ai.get(f"title_{lang}") if use else "") or p["title"]
    desc = ((ai.get(f"desc_{lang}") if use else "") or p.get("description") or "").strip()
    return title, desc


def private_html(p, lang):
    files = " · ".join(f'<a href="{e(u)}" style="color:{VIOLET}">{e(n)}</a>' for n, u in p["links"])
    title, desc = ptext(p, lang)
    desc = desc if len(desc) <= 600 else desc[:600].rsplit(" ", 1)[0] + "…"
    ai = (p.get("ai") or {}).get("summary") if lang == "hy" and not desc else ""
    return f"""<tr><td style="padding:0 0 14px">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:#ffffff;border:1px solid {RULE};border-left:4px solid {VIOLET};border-radius:10px">
<tr><td style="padding:16px 18px">
<div style="font-size:12px;color:{MUTE}"><span style="display:inline-block;background:{SOFT};color:{VIOLET};font-weight:700;border-radius:99px;padding:2px 9px">🏢 {tr('p_tag', lang)}</span></div>
<div style="font-size:17px;font-weight:700;line-height:1.35;margin:8px 0 2px">{e(title)}</div>
<div style="font-size:14px;color:{MUTE};margin-top:4px">{e(p['company'])}</div>
<div style="font-size:14px;margin-top:10px;padding:8px 12px;background:{BG};border-radius:8px">⏰ {tr('dl', lang)} <b>{fmt_day(p['deadline'], lang)} {p['deadline'][:4]}</b></div>
{f'<div style="margin-top:6px;font-size:14px;line-height:1.45">{e(ai)}</div>' if ai else ''}
{f'<div style="margin-top:6px;font-size:14px;line-height:1.45;white-space:pre-wrap">{e(desc)}</div>' if desc else ''}
<div style="margin-top:8px;font-size:14px">{tr('p_contact', lang)} {e(p['contact_name'])} · <a href="tel:{e(re.sub(r'[^0-9+]', '', p['phone']))}" style="color:{INK}">{e(p['phone'])}</a> · <a href="mailto:{e(p['email'])}" style="color:{INK}">{e(p['email'])}</a></div>
{f'<div style="margin-top:6px;font-size:14px">{tr("p_files", lang)} {files}</div>' if files else ''}
</td></tr></table></td></tr>"""


def private_tg(p, lang):
    title, desc = ptext(p, lang)
    line = f"🏢 <b>{e(title)}</b>\n🏛 {e(p['company'])}\n⏰ {tr('dl', lang)} <b>{fmt_day(p['deadline'], lang)} {p['deadline'][:4]}</b>"
    ai = (p.get("ai") or {}).get("summary") if lang == "hy" else ""
    if desc: line += "\n\n" + e(desc[:500] + ("…" if len(desc) > 500 else ""))
    elif ai: line += f"\n\n{e(ai)}"
    line += f"\n\n📞 {e(p['contact_name'])} · {e(p['phone'])} · {e(p['email'])}"
    line += "".join(f'\n📄 <a href="{e(u)}">{e(n)}</a>' for n, u in p["links"])
    return line


def render(s, state, groups, reminders, alerts, soon, copy_by=None, private=(), legal=()):
    """groups: [(label or '', items, categories of that profile, client row or None)].
    copy_by: consultant's company name when this is the copy sent to the client itself."""
    lang = lang_of(s)
    watch = s.get("plan") in WATCH
    uniq = {nkey(t): t for g in groups for t in g[1]}   # a notice that fits the consultant and a client is counted once
    n = len(uniq)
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
        rows = "".join(notice_html(t, ", ".join(cat_name(c, lang) for c in t["cats"] if (watch or c in cats)), [] if watch else past_prices(t), lang, who, watch)
                       for t in items)
        parts.append(section(f"{label} ({len(items)})" if label else f"{tr('w_new' if watch else 'new', lang)} ({len(items)})",
                             f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0">{rows}</table>'))
    if n: subj_bits.insert(0, tr("n_new", lang, n=n))
    if legal:
        import legal as LG
        parts.append(section(f"⚖️ {tr('lg_h', lang)} ({len(legal)})",
                             LG.block_html(legal) + f'<p style="margin:8px 0 0;font-size:12px;color:{MUTE}">{e(tr("lg_note", lang))}</p>'))
        subj_bits.append(tr("lg_s", lang, n=len(legal)))
    if private:
        rows = "".join(private_html(p, lang) for p in private)
        parts.append(section(f"{tr('p_head', lang)} ({len(private)})",
                             f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0">{rows}</table>'
                             f'<p style="margin:0 0 6px;font-size:12px;color:{MUTE}">{tr("p_note", lang)}</p>'))
        subj_bits.insert(1 if n else 0, tr("p_n", lang, n=len(private)))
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
        remind = (f'<p style="margin:16px 0 0;padding:12px 14px;background:#fdf0ee;border:1px solid {RED};border-radius:10px">'
                  + tr("ends", lang, what=what, d=fmt_on(end, lang), acc=acc) + '</p>')
    ai_used = any(summary(t, lang) for g in groups for t in g[1])
    dis = tr("dis_ai", lang) if ai_used else tr("dis", lang)
    orig = tr("orig", lang)
    if watch:
        dis = tr("w_dis", lang) + " " + tr("w_arch", lang, mon=f"{site(lang)}/monitor.html")
    flagged = sum(1 for t in uniq.values() if t.get("v") == "risk")
    sub = e(s.get('company')) + (f' · <span style="color:{RED};font-weight:700">{tr("n_flag", lang, n=flagged)}</span>' if flagged and not watch else "")
    foot = ((e(tr('copy_foot', lang, c=copy_by, b=BRAND)) if copy_by else tr('foot', lang, acc=acc, tools=site(lang) + '/tools.html', unsub=unsub))
            + "<br>" + tr('src', lang, dis=dis) + ((' ' + orig) if orig else ''))
    h1 = tr('h1', lang, d=fmt_day(DAY, lang), n=n) if n or not legal else f"{fmt_day(DAY, lang)}՝ " * (lang == "hy") + tr("lg_h", lang)
    body = shell(lang, h1, sub, remind + ''.join(parts), foot, tr("greet", lang))
    text = [subject, "", tr("greet", lang), ""]
    for r in reminders: text.append(f"{tr('tomorrow', lang)}: {r['subj']} — {r['dl']} {r['url']}")
    for a in alerts: text.append(f"{tr('bl_short', lang)}: " + a)
    for label, items, *_ in groups:
        if label and items: text += ["", label]
        for t in items:
            text += [f"- {t.get('subj')} — {t.get('cust')}" + (f" · {reg(t, lang)}" if reg(t, lang) else ""),
                     f"  {tr('kind', lang).get(t.get('kind'), '')} {t.get('code')}, {tr('dl', lang)} {t.get('dl') or '—'}",
                     *([f"  {summary(t, lang)}"] if summary(t, lang) else []), f"  {t.get('url')}", ""]
    if legal:
        text += ["", tr("lg_h", lang)] + [f"- {x['title']}\n  {x.get('summary_hy') or ''}\n  {x['url']}" for x in legal]
    if private:
        text += ["", tr("p_head", lang)]
        for p in private:
            text += [f"- {ptext(p, lang)[0]} — {p['company']}", f"  {tr('dl', lang)} {p['deadline']}",
                     f"  {tr('p_contact', lang)} {p['contact_name']}, {p['phone']}, {p['email']}", *[f"  {n}: {u}" for n, u in p["links"]], ""]
        text.append(tr("p_note", lang))
    text += ["", regards_text(lang)]
    text += ["", tr('copy_foot', lang, c=copy_by, b=BRAND)] if copy_by else ["", f"{tr('acc_t', lang)} {acc}", f"{tr('unsub_t', lang)} {unsub}"]
    return subject, body, "\n".join(text), unsub


TG_EACH = 25   # notices sent as separate messages with buttons; the rest are packed together as before


def tg_buttons(t, lang, watch=False):
    """URL buttons under one notice (no bot server needed: each opens the right page of the site)."""
    row1 = [{"text": "🔔 " + tr("b_track", lang), "url": track_link(t, lang)}] if not watch else []
    row1.append({"text": ("📊 " + tr("b_prices", lang)) if t.get("hint") else ("🤖 " + tr("b_ask", lang)),
                 "url": notice_link(t, lang) + ("#past" if t.get("hint") else "")})
    row2 = [{"text": "📄 " + tr("b_open", lang), "url": t.get("url") or notice_link(t, lang)}]
    if t.get("hint"): row2.append({"text": "🤖 " + tr("b_ask", lang), "url": notice_link(t, lang)})
    return [row1, row2]


def telegram_messages(groups, reminders, alerts, soon, lang="hy", watch=False, private=(), legal=()):
    """First message: date, count, reminders and partner alerts. Then one message per notice with buttons
    (silent, so the phone rings once), then private tenders / legal changes / expected purchases and the sign-off."""
    pre, post, notes = [], [], []
    if reminders:
        pre.append(f"<b>{tr('tomorrow', lang)}</b>\n" + "\n".join(f'• <a href="{e(r["url"])}">{e(r["subj"])}</a> — {e(r["dl"])}' for r in reminders))
    if alerts:
        pre.append(f"<b>{tr('bl_short', lang)}</b>\n" + "\n".join("• " + e(a) for a in alerts))
    i = 0
    for label, items, *_ in groups:
        for t in items:
            i += 1
            flag = "🔴 " if t.get("v") == "risk" else ("🟡 " if t.get("v") == "warn" else "")
            line = f'{flag}<b>{i}. <a href="{e(t.get("url"))}">{e(t.get("subj"))}</a></b>'
            if lang != "hy" and t.get(f"subj_{lang}"): line += f"\n<i>{e(t[f'subj_{lang}'])}</i>"
            line += (f"\n🏛 {e(t.get('cust'))}" + (f"\n📍 {e(reg(t, lang))}" if reg(t, lang) else "")
                     + f"\n⏰ {tr('dl', lang)} <b>{e(t.get('dl') or '—')}</b>"
                     + (f"\n💰 {tr('price', lang)} <b>{amd(t['price'], lang)}</b>" if t.get("price") else "")
                     + f"\n📄 {e(tr('kind', lang).get(t.get('kind'), ''))} · {e(t.get('code'))}")
            if label: line += f"\n👤 <i>{e(label)}</i>"
            if summary(t, lang): line += f"\n\n{e(summary(t, lang))}"
            if tlist(t, "traps", lang): line += f"\n{tr('traps', lang)} " + "; ".join(e(x) for x in tlist(t, "traps", lang))
            if not watch and hint_tg(t, lang): line += f"\n{hint_tg(t, lang)}"
            vd = verdict(t, lang, watch)
            if vd and t.get("note"): line += f"\n\n⚠️ <b>{vd[0]}:</b> {e(t.get(f'note_{lang}') or t['note'])}"
            if i <= TG_EACH:
                notes.append({"t": line[:4000], "kb": tg_buttons(t, lang, watch), "q": True})
            else:   # very long days: the rest packed as before, with text links
                line += f'\n\n<a href="{e(notice_link(t, lang))}">{tr("ask", lang)}</a>'
                if not watch: line += f'\n🔔 <a href="{e(track_link(t, lang))}">{tr("track", lang)}</a>'
                post.append(line)
    if private:
        post.append(f"<b>{tr('p_head', lang)}</b>")
        post += [private_tg(p, lang) for p in private]
        post[-1] += f"\n\n<i>{e(tr('p_note', lang))}</i>"
    if legal:
        for k, x in enumerate(legal):   # one block per item so long recaps split cleanly into Telegram messages
            post.append((f"⚖️ <b>{tr('lg_h', lang)}</b>\n\n" if k == 0 else "") + ("🔴 " if x.get("importance") == 3 else "• ")
                        + f'<a href="{e(x["url"])}">{e(x["title"][:160])}</a>' + (f"\n{e(x['summary_hy'][:400])}" if x.get("summary_hy") else ""))
    if soon:
        post.append(f"<b>{tr('soon_h', lang)}</b>\n" + "\n".join(f'• {e(x["name"][:60])} — {e(x["buyer"][:50])} ({tr("prev", lang)} {x["last"]})' for x in soon))
    n = len({nkey(t) for g in groups for t in g[1]})
    head = f"<b>{e(BRAND)}</b> · {fmt_day(DAY, lang)}\n📬 {tr('n_new', lang, n=n)}"
    tail = "\n\n" + e(regards_text(lang))
    if not notes:   # nothing with buttons: the old single packed message
        return pack_tg(head + SEP, pre + post, tail)
    first = pack_tg(head + (SEP if pre else ""), pre, "") if pre else [head]
    last = pack_tg("", post, tail) if post else [tail.strip()]
    return first + notes + last


def tg_text(m): return m["t"] if isinstance(m, dict) else m


SEP = "\n\n━━━━━━━━━━━━\n\n"


def pack_tg(head, blocks, tail, sep=SEP):
    """Split blocks into Telegram messages (limit 4096) with a visible divider between notices."""
    msgs, cur = [], head
    for b in blocks:
        add = b if cur in ("", head) or cur.endswith(SEP) else sep + b
        if len(cur) + len(add) > 3800: msgs.append(cur); cur = b
        else: cur += add
    if len(cur) + len(tail) > 4000: msgs.append(cur); cur = ""
    msgs.append(cur + tail)
    return msgs


def week_notices():
    """Notices of the previous Sunday..Saturday (the week before TODAY), without duplicates."""
    end = TODAY - dt.timedelta(days=1); start = end - dt.timedelta(days=6)
    data = json.load(open(os.path.join(HERE, "..", "data", "days.json"), encoding="utf8"))
    out, seen = [], set()
    for d in sorted(data["days"], key=lambda d: d["date"]):
        if not (str(start) <= d["date"] <= str(end)): continue
        for t in d["tenders"]:
            k = (t.get("kind"), t.get("code") or t.get("url"))
            if k in seen: continue
            seen.add(k); t["cats"] = categorize_record(t); out.append(t)
    return out, start, end


NOW = dt.datetime.now(YER).strftime("%Y-%m-%d %H:%M")
def is_open(t): return not t.get("dl") or t["dl"][:16] >= NOW


def weekly(s, groups, start, end):
    """Sunday recap -> (subject, html, text, telegram messages). Always returns something: an empty week says so."""
    lang, watch = lang_of(s), s.get("plan") in WATCH
    a, b = fmt_day(str(start), lang), fmt_day(str(end), lang)
    acc = f"{site(lang)}/account.html"
    unsub = f"{site(lang)}/unsub.html?t={s['unsub_token']}"
    allitems = [t for g in groups for t in g[1]]
    n, op = len(allitems), [t for t in allitems if is_open(t)]
    flagged = sum(1 for t in allitems if t.get("v") == "risk")
    parts, text, tg = [], [], []
    if not n:
        parts.append(f'<p style="font-size:16px;margin:12px 0">{tr("wk_none_w" if watch else "wk_none", lang)}</p>')
        text.append(re.sub("<[^>]+>", "", tr("wk_none_w" if watch else "wk_none", lang)))
    else:
        line = tr("wk_count_w", lang, n=n, o=len(op)) if watch else tr("wk_count", lang, n=n, o=len(op), c=n - len(op))
        if flagged and not watch: line += f' {tr("wk_flag", lang)}՝ <b style="color:#c8321e">{flagged}</b>.' if lang == "hy" else f' {tr("wk_flag", lang)}: <b style="color:#c8321e">{flagged}</b>.'
        parts.append(f'<p style="font-size:16px;margin:12px 0">{line}</p>')
        text.append(re.sub("<[^>]+>", "", line))
        tg.append(re.sub("<(?!/?b>)[^>]+>", "", line))
        for label, items, cats, who in groups:
            o = sorted([t for t in items if is_open(t)], key=lambda t: t.get("dl") or "9999")
            if not o: continue
            shown = o[:25]
            rows = ""
            for t in shown:
                vd = verdict(t, lang, watch)
                flag = f' <span style="color:{vd[1]};font-size:12px;font-weight:700">● {e(vd[0])}</span>' if vd else ""
                rows += (f'<tr><td style="padding:12px 0;border-bottom:1px solid {RULE}"><a href="{e(t.get("url"))}" style="color:{INK};font-weight:700;text-decoration:none">{e(t.get("subj"))}</a>{flag}'
                         f'<div style="font-size:13px;color:{MUTE}">{e(t.get("cust"))}{" · " + e(reg(t, lang)) if reg(t, lang) else ""} · {e(tr("kind", lang).get(t.get("kind"), ""))} · {tr("dl", lang)} <b style="color:{INK}">{e(t.get("dl") or "—")}</b></div></td></tr>')
                text.append(f"- {t.get('subj')} — {t.get('cust')}{', ' + reg(t, lang) if reg(t, lang) else ''}, {tr('dl', lang)} {t.get('dl') or '—'} {t.get('url')}")
                tg.append(("🔴 " if t.get("v") == "risk" else "🟡 " if t.get("v") == "warn" else "• ") +
                          f'<a href="{e(t.get("url"))}">{e(t.get("subj"))}</a> — {e(t.get("dl") or "—")}')
            more = f'<p style="font-size:13px;color:{MUTE}">{tr("wk_more", lang, n=len(o) - len(shown))}</p>' if len(o) > len(shown) else ""
            title = f"{label} — {tr('wk_open', lang)} ({len(o)})" if label else f"{tr('wk_open', lang)} ({len(o)})"
            parts.append(section(title, f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0">{rows}</table>{more}'))
    subject = tr("wk_subject", lang, a=a, b=b) + (f" · {n}" if n else "")
    foot = tr("wk_off", lang, acc=acc) + " " + (tr("w_dis", lang) if watch else tr("dis", lang))
    body = shell(lang, e(tr('wk_h1', lang, a=a, b=b)), e(s.get('company')), ''.join(parts),
                 foot + "<br>" + tr('foot', lang, acc=acc, tools=site(lang) + '/tools.html', unsub=unsub))
    head = f"<b>{e(BRAND)} · {tr('wk_tg', lang)}</b>\n{a} – {b}\n\n"
    if not n: tg = [re.sub("<[^>]+>", "", tr("wk_none_w" if watch else "wk_none", lang))]
    msgs, cur = [], head
    for x in tg:
        if len(cur) + len(x) + 1 > 3800: msgs.append(cur); cur = ""
        cur += x + "\n"
    msgs.append(cur + "\n" + e(regards_text(lang)))
    return subject, body, "\n".join([subject, ""] + text + ["", regards_text(lang), "", f"{tr('acc_t', lang)} {acc}", f"{tr('unsub_t', lang)} {unsub}"]), msgs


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
    body = shell(lang, e(tr('rep_h1', lang, m=m)), "",
                 f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin-top:14px;border:1px solid {RULE};border-radius:10px"><tr>{head}</tr>{"".join(rows)}</table>', foot)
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
        try:
            r = requests.post("https://api.brevo.com/v3/smtp/email", timeout=60, headers={"api-key": BREVO, "accept": "application/json"}, json=msg)
        except requests.RequestException as ex:   # a dropped connection must not stop the whole morning send
            print("brevo", type(ex).__name__, str(ex)[:200], file=sys.stderr); time.sleep(5 * (i + 1)); continue
        if r.status_code < 300: return True
        print("brevo", r.status_code, r.text[:200], file=sys.stderr); time.sleep(5 * (i + 1))
    return False


TG_GONE = set()   # chats that blocked the bot or no longer exist: unlinked from their subscriber (see unlink_tg)
GONE = re.compile(r"bot was blocked by the user|user is deactivated|chat not found|bot was kicked", re.I)


def unlink_tg(chat):
    """The person blocked the bot (or the chat is gone): nothing will ever arrive there, so stop sending to it.
    Their e-mails go on; they can link Telegram again from their account page."""
    TG_GONE.add(str(chat))
    if DRY or TEST: return
    try:
        requests.patch(f"{SB}/rest/v1/subscribers?telegram_chat_id=eq.{chat}", timeout=30, json={"telegram_chat_id": None}, headers=H()).raise_for_status()
        print("telegram: chat", str(chat)[-4:].rjust(8, "*"), "blocked the bot - unlinked")
    except requests.RequestException as ex:
        print("telegram: unlink failed", type(ex).__name__, file=sys.stderr)


def send_tg(chat, msgs):
    if str(chat) in TG_GONE: return True
    ok = True
    for m in msgs:
        sent = False
        for i in range(3):   # retry dropped connections and Telegram rate limits instead of crashing the run
            try:
                body = {"chat_id": chat, "text": tg_text(m), "parse_mode": "HTML", "disable_web_page_preview": True}
                if isinstance(m, dict):
                    if m.get("kb"): body["reply_markup"] = {"inline_keyboard": m["kb"]}
                    if m.get("q"): body["disable_notification"] = True
                r = requests.post(f"https://api.telegram.org/bot{TG}/sendMessage", timeout=60, json=body)
            except requests.RequestException as ex:
                print("telegram", type(ex).__name__, str(ex)[:120].replace(TG or "-", "***"), file=sys.stderr); time.sleep(5 * (i + 1)); continue
            if r.status_code < 300: sent = True; break
            print("telegram", r.status_code, r.text[:200], file=sys.stderr)
            if r.status_code == 429 or r.status_code >= 500:
                try: wait = int(r.json().get("parameters", {}).get("retry_after", 5))
                except Exception: wait = 5
                time.sleep(min(wait, 60)); continue
            if r.status_code in (400, 403) and GONE.search(r.text):   # blocked / gone for good: not a failed delivery
                unlink_tg(chat); return True
            if r.status_code == 400 and "reply_markup" in body:   # a button Telegram refused: send the notice without buttons
                body.pop("reply_markup"); m = {"t": tg_text(m)}; continue
            break   # other 400/403: retrying will not help
        ok = ok and sent
        time.sleep(0.2)
    return ok


APP_BTN = {"hy": "📲 Բացել GnumnerAI", "ru": "📲 Открыть GnumnerAI", "en": "📲 Open GnumnerAI"}
def with_app(msgs, lang):
    """Add an "Open GnumnerAI" button to the last message: it opens the site inside Telegram, already signed in."""
    if not msgs: return msgs
    btn = [{"text": APP_BTN.get(lang, APP_BTN["hy"]), "web_app": {"url": f"{site(lang)}/tg.html"}}]
    m = msgs[-1]
    m = dict(m, kb=(m.get("kb") or []) + [btn]) if isinstance(m, dict) else {"t": m, "kb": [btn]}
    return msgs[:-1] + [m]


PUSH = {"hy": ("{n} նոր մրցույթ Ձեր ոլորտներում", "Բացեք՝ մանրամասները տեսնելու համար"),
        "ru": ("{n} новых тендеров в ваших отраслях", "Откройте, чтобы посмотреть подробности"),
        "en": ("{n} new tenders in your industries", "Open to see the details")}
_push = None
def push_setup():
    """(vapid private key, {user id: [subscriptions]}) or None when push is not set up yet."""
    global _push
    if _push is None:
        _push = False
        try:
            from pywebpush import webpush  # noqa: F401
            key = sb_get("app_secrets?select=value&key=eq.vapid_private")
            subs = sb_get("push_subs?select=endpoint,user_id,p256dh,auth")
            if key:
                by = {}
                for x in subs: by.setdefault(x["user_id"], []).append(x)
                _push = (key[0]["value"], by)
        except Exception as ex:
            print("push: not set up -", type(ex).__name__, str(ex)[:120], file=sys.stderr)
    return _push or None


def send_push(uid, n, lang):
    """Short phone notification about today's alert. Dead subscriptions (404/410) are removed."""
    ps = push_setup()
    if not ps or not ps[1].get(uid) or n <= 0: return 0
    from pywebpush import webpush, WebPushException
    title, body = PUSH.get(lang, PUSH["hy"])
    data = json.dumps({"title": title.format(n=n), "body": body, "url": f"{site(lang)}/account.html", "tag": f"daily-{DAY}"}, ensure_ascii=False)
    sent = 0
    for x in ps[1][uid]:
        try:
            webpush({"endpoint": x["endpoint"], "keys": {"p256dh": x["p256dh"], "auth": x["auth"]}}, data,
                    vapid_private_key=ps[0], vapid_claims={"sub": "mailto:info@gnumnerai.am"}, ttl=12 * 3600, timeout=20)
            sent += 1
        except WebPushException as ex:
            code = getattr(ex.response, "status_code", 0)
            if code in (404, 410):
                try: requests.delete(f"{SB}/rest/v1/push_subs?endpoint=eq.{requests.utils.quote(x['endpoint'], safe='')}", timeout=30, headers=H())
                except requests.RequestException: pass
            else: print("push", code, str(ex)[:150], file=sys.stderr)
        except Exception as ex:
            print("push", type(ex).__name__, str(ex)[:150], file=sys.stderr)
    return sent


def main():
    if not LOCAL and not (SB and SKEY):
        print("notify: SUPABASE_URL / SUPABASE_SERVICE_KEY not set - skipped"); return 0
    notices = day_notices()
    subs, clients, tracked, sent, retry = load()
    legal_all = []
    if not LOCAL:
        try:   # legal changes for consultant plans (legal.py collects them at 06:13)
            legal_all = sb_get("legal_items?select=id,source,url,title,kind,agency,start_date,end_date,topics,importance,summary_hy,stage"
                               f"&relevant=is.true&importance=gte.2&collected=gte.{TODAY - dt.timedelta(days=8)}&order=importance.desc,id.desc&limit=80")
            legal_all = dedup_legal(legal_all)
        except Exception as ex: print("legal items:", ex, file=sys.stderr)
    # The morning send is started at 07:35 by Supabase (pg_cron); GitHub's own 07:41 schedule often starts
    # 1-2 hours late and is only a backup: if alerts for this day already went out, it sends nothing new.
    # It only retries what the morning run failed to deliver, and only on the channels that missed it.
    # A quiet day (no notices) leaves no rows in sends, so the backup run also checks the mark the morning run
    # leaves in app_config (notify_done_day); without it the "nothing today" notes and the admin report went out twice.
    done = False
    if not (TEST or DRY):
        try: done = any(r.get("value") == DAY for r in sb_get("app_config?select=value&key=eq.notify_done_day"))
        except Exception as ex: print("notify_done_day:", ex, file=sys.stderr)
    retry_only = os.environ.get("GITHUB_EVENT_NAME") == "schedule" and bool(sent or retry or done) and not (TEST or DRY)
    if retry_only and not retry:
        print("notify", DAY, "- already sent by the morning run, backup run skipped"); return 0
    if retry_only:
        print("notify", DAY, f"- backup run: retrying {len(retry)} failed deliveries of the morning run")
    if TEST:
        subs = [s for s in subs if TEST in ((s.get("email") or "").lower(), (s.get("company") or "").strip().lower())]
        sent, tracked, retry = {}, [], {}
        print("TEST send to", len(subs), "subscriber(s)")
    bl, soon = public_json("blacklist.json"), public_json("soon.json")
    privs = load_private()
    p_sent = {p["id"]: 0 for p in privs}   # private tender -> subscribers it reached
    month, month_start = month_notices() if REPORT_DAY else ([], None)
    week, w_start, w_end = week_notices() if WEEKLY else ([], None, None)
    os.makedirs("out_mail", exist_ok=True)
    stats = dict(mail=0, telegram=0, push=0, client_copies=0, reports=0, weekly=0, empty=0, inactive=0, already=0, failed=0)
    log = []   # (subscriber, outcome, notices sent, channels) for the admins' daily report

    # archive of flagged notices for the account page; all days kept in days.json, so missed days fill in too
    flag_rows = {}
    for d in json.load(open(os.path.join(HERE, "..", "data", "days.json"), encoding="utf8"))["days"]:
        for t in d["tenders"]:
            if t.get("v") not in ("risk", "warn") or not t.get("ai"): continue   # only AI-checked flags (the plain keyword check had many false alarms)
            k = f"{t.get('kind')}:{t.get('code') or t.get('url')}"
            flag_rows.setdefault(k, {"key": k, "day": d["date"], "kind": t.get("kind") or "", "code": t.get("code") or "",
                "subj": t.get("subj") or "", "subj_ru": t.get("subj_ru") or "", "subj_en": t.get("subj_en") or "", "cust": t.get("cust") or "",
                "dl": t.get("dl") or "", "url": t.get("url") or "", "v": t["v"], "note": t.get("note") or "",
                "note_ru": t.get("note_ru") or "", "note_en": t.get("note_en") or "", "cats": categorize_record(t)})
    if not DRY and not TEST:
        try:
            if flag_rows: sb_post("flagged", list(flag_rows.values()))
            # drop rows that are no longer flagged (re-checked by the AI, or old keyword-only flags)
            stale = [r["key"] for r in sb_get("flagged?select=key") if r["key"] not in flag_rows]
            for i in range(0, len(stale), 40):
                q = ",".join('"' + k.replace('\\', '\\\\').replace('"', '\\"') + '"' for k in stale[i:i + 40])
                r = requests.delete(f"{SB}/rest/v1/flagged", params={"key": f"in.({q})"}, timeout=60, headers=H()); r.raise_for_status()
            print(f"flagged archive: {len(flag_rows)} kept, {len(stale)} removed")
        except Exception as ex: print("flagged archive:", ex, file=sys.stderr)

    def recipients(s):   # organisation Monitoring plan: up to 5 more addresses
        return [s["email"]] + ([x for x in (s.get("cc") or []) if x != s["email"]][:5] if s.get("plan") in ("watch_org", "watch_org_y") else [])

    def deliver(to, subject, body, text, unsub, tag, **kw):
        if DRY:
            open(os.path.join("out_mail", f"{tag}.html"), "w", encoding="utf8").write(body)
            print("DRY", tag, to, subject); return True
        return send_mail(to, subject, body, text, unsub, **kw) if BREVO else False

    for s in subs:
        # a partly failed delivery earlier today: got = {channel: keys it already received}, keys = what was tried
        pend = retry.get(s["id"]) if (retry.get(s["id"]) or {}).get("got") is not None else None
        if retry_only and not pend: continue   # backup run: only the subscribers the morning run did not reach
        state = effective(s)
        if state in ("paused", "expired", "blocked"): stats["inactive"] += 1; log.append((s, state, 0, "")); continue
        if s.get("plan") in ACC: log.append((s, "acc", 0, "")); continue   # gets only the separate legal e-mail (send_legal)
        lang = lang_of(s)
        if WEEKLY and not TEST and not retry_only and s.get("weekly_on", True) and s.get("weekly_sent") != str(TODAY):
            mine_w = [c for c in clients if c["owner"] == s["id"]] if s.get("plan") in CONSULT else []
            wg = [("", matches(s, week, s.get("only_flagged")), set(s.get("categories") or []), None)]
            for c in mine_w:
                wg.append((c["company"], matches(c, week), set(c.get("categories") or []), c))
            ws, wb, wt, wtg = weekly(s, wg, w_start, w_end)
            wok = True
            if s.get("email_on", True):
                for i, to in enumerate(recipients(s)):
                    wok = deliver(to, ws, wb, wt, f"{site(lang)}/unsub.html?t={s['unsub_token']}", f"{s['id']}.weekly{i or ''}") and wok
            if s.get("telegram_chat_id"):
                if DRY: open(os.path.join("out_mail", f"{s['id']}.weekly.tg.txt"), "w", encoding="utf8").write("\n---\n".join(wtg))
                elif TG: wok = send_tg(s["telegram_chat_id"], with_app(wtg, lang)) and wok
            stats["weekly"] += 1; s["_weekly"] = True
            if wok and not DRY: sb_patch(f"subscribers?id=eq.{s['id']}", {"weekly_sent": str(TODAY)})
        done = sent.get(s["id"])
        mine = [c for c in clients if c["owner"] == s["id"]] if s.get("plan") in CONSULT else []
        groups = [("", matches(s, notices, s.get("only_flagged")), set(s.get("categories") or []), None)]
        for c in mine:
            label = f"{c['company']} ({tr('tin', lang)} {c['tin']})" if c.get("tin") else c["company"]
            groups.append((label, matches(c, notices), set(c.get("categories") or []), c))
        mine_p = private_for(s, mine, privs)
        if retry_only:   # backup run: resend only what the morning run tried, never anything new
            tried = set(pend.get("keys") or [])
            groups = [(g[0], [t for t in g[1] if nkey(t) in tried], g[2], g[3]) for g in groups]
            mine_p = [p for p in mine_p if p["key"] in tried]
        if done is not None:
            groups = [(g[0], [t for t in g[1] if nkey(t) not in done], g[2], g[3]) for g in groups]
            mine_p = [p for p in mine_p if p["key"] not in done]
        if TEST: groups = [(g[0], g[1][:10], g[2], g[3]) for g in groups]
        got = {k: set(v or []) for k, v in ((pend or {}).get("got") or {}).items()}

        def for_ch(ch, groups=groups, mine_p=mine_p, got=got):
            """What one channel still has to get: today's alert minus what that channel already received."""
            have = got.get(ch)
            if not have: return groups, mine_p
            return ([(g[0], [t for t in g[1] if nkey(t) not in have], g[2], g[3]) for g in groups],
                    [p for p in mine_p if p["key"] not in have])
        ch_keys = lambda c: {nkey(t) for g in c[0] for t in g[1]} | {p["key"] for p in c[1]}
        chans = (["mail"] if s.get("email_on", True) else []) + (["tg"] if s.get("telegram_chat_id") else [])
        todo = {ch: for_ch(ch) for ch in chans}
        todo = {ch: c for ch, c in todo.items() if ch_keys(c)}
        if (done is not None or pend) and not todo and not ch_keys(for_ch("push")):
            stats["already"] += 1; log.append((s, "already", 0, ""))
            if pend and not (DRY or TEST): retry_put(s["id"], {"got": None})   # nothing left to deliver
            continue
        new_keys = {nkey(t) for g in groups for t in g[1]} | {p["key"] for p in mine_p}
        rem = [r for r in tracked if r["subscriber_id"] == s["id"]]
        alerts = partner_alerts(s, bl, lang)
        for c in mine:
            alerts += [tr("partner_of", lang, c=c["company"]) + a for a in partner_alerts(c, bl, lang)]
        sn = soon_for(set().union(*[g[2] for g in groups]), soon)
        if s.get("plan") in WATCH: alerts, sn = [], []   # Monitoring plans: flagged notices only

        # monthly report for consultants (1st of the month)
        if REPORT_DAY and not TEST and not retry_only and mine and month:
            profiles = [(s.get("company") or tr("you", lang), s)] + [(c["company"], c) for c in mine]
            subj, body, text = report(s, profiles, month, month_start)
            if s.get("email_on", True) and deliver(s["email"], subj, body, text, f"{site(lang)}/unsub.html?t={s['unsub_token']}", f"{s['id']}.report"):
                stats["reports"] += 1
            for c in mine:
                if c.get("send_copy") and c.get("email"):
                    subj, body, text = report(s, [(c["company"], c)], month, month_start, copy_by=s.get("company"))
                    deliver(c["email"], subj, body, text, f"mailto:{s['email']}?subject=unsubscribe", f"{s['id']}.report.{c['id']}",
                            sender_name=f"{s.get('company') or BRAND} via {BRAND}", reply_to=s["email"])

        r = render(s, state, groups, rem, alerts, sn, private=mine_p)
        if not r:
            stats["empty"] += 1; log.append((s, "empty", 0, ""))
            # trial users get a short "nothing today" note so a quiet day does not look like a broken service
            # (not on Sundays when the weekly summary already went out, and not in test runs)
            if state == "trial" and not s.get("_weekly") and not TEST:
                acc = f"{site(lang)}/account.html"
                tip = "" if s.get("plan") in WATCH else f'<p style="margin:12px 0 0">{tr("q_tip", lang, acc=acc)}</p>'
                qb = shell(lang, tr("q_h1", lang), e(s.get("company") or ""),
                           f'<p style="margin:0">{tr("q_body", lang, d=fmt_day(DAY, lang))}</p>' + tip,
                           tr("q_note", lang))
                qt = "\n\n".join([tr("q_h1", lang), tr("q_body", lang, d=fmt_day(DAY, lang)), tr("q_note", lang), acc])
                qok = True
                if s.get("email_on", True):
                    qok = deliver(s["email"], tr("q_subj", lang, b=BRAND), qb, qt, f"{site(lang)}/unsub.html?t={s['unsub_token']}", f"{s['id']}.quiet")
                if s.get("telegram_chat_id") and TG and not DRY:
                    qok = send_tg(s["telegram_chat_id"], [f"<b>{e(tr('q_h1', lang))}</b>\n{e(tr('q_body', lang, d=fmt_day(DAY, lang)))}"]) and qok
                stats["quiet"] = stats.get("quiet", 0) + 1
                log[-1] = (s, "quiet", 0, "")
            continue
        subject, body, text, unsub = r
        if TEST: subject = "[Test] " + subject
        n = len({nkey(t) for g in groups for t in g[1]})
        ok, okch = True, []   # okch: channels that received their part in this run
        if "mail" in todo:
            mg, mp = todo["mail"]
            mr = r if mg is groups else render(s, state, mg, rem, alerts, sn, private=mp)   # only the part mail missed
            if mr:
                msub = subject if mr is r else ("[Test] " if TEST else "") + mr[0]
                mok = True
                for i, to in enumerate(recipients(s)):
                    mok = deliver(to, msub, mr[1], mr[2], mr[3], f"{s['id']}{'.cc' + str(i) if i else ''}") and mok
                stats["mail"] += mok
                ok = ok and mok
                if mok: okch.append("mail")
        if "tg" in todo:
            tgg, tgp = todo["tg"]
            msgs = telegram_messages(tgg, rem, alerts, sn, lang, s.get("plan") in WATCH, private=tgp)
            if s.get("plan") in WATCH: msgs[-1] += "\n<i>" + e(tr("w_dis", lang)) + "</i>"
            if TEST: msgs[0] = "🧪 <b>Test</b>\n" + msgs[0]
            tok = True
            if DRY:
                open(os.path.join("out_mail", f"{s['id']}.tg.txt"), "w", encoding="utf8").write("\n---\n".join(
                    tg_text(m) + ("\n[" + " | ".join(b["text"] for r in m["kb"] for b in r) + "]" if isinstance(m, dict) else "") for m in msgs))
            elif TG:
                tok = send_tg(s["telegram_chat_id"], with_app(msgs, lang)); stats["telegram"] += 1
            ok = ok and tok
            if tok: okch.append("tg")
        if not DRY and not TEST:
            pk = ch_keys(for_ch("push"))   # a retry does not buzz the phone again for the same notices
            if pk and send_push(s["id"], len(pk), lang) > 0:
                stats["push"] += 1; okch.append("push")
        # consultant: each client that asked for it gets their own copy, from the consultant
        cg = for_ch("copy")[0]
        copies, cok = 0, True
        for (label, items, cats, c) in cg[1:]:
            if not (items and c.get("send_copy") and c.get("email")): continue
            cs = {"company": c["company"], "lang": lang, "unsub_token": "", "reply_to": s["email"], "paid_until": "2999-12-31"}
            cr = render(cs, "active", [("", items, cats, c)], [], partner_alerts(c, bl, lang), [], copy_by=s.get("company") or BRAND)
            if not cr: continue
            copies += 1
            if deliver(c["email"], cr[0], cr[1], cr[2], cr[3], f"{s['id']}.copy.{c['id']}",
                       sender_name=f"{s.get('company') or BRAND} via {BRAND}", reply_to=s["email"]):
                stats["client_copies"] += 1
            else: cok = False
        if copies and cok: okch.append("copy")
        chan = ("✉️" if s.get("email_on", True) else "") + ("📲" if s.get("telegram_chat_id") and TG and str(s["telegram_chat_id"]) not in TG_GONE else "")
        # what came besides new notices, so a "0 notices" line in the admin report shows why a message still went out
        extra = ", ".join(x for x in (f"{len(rem)} հիշեցում" if rem else "", f"{len(mine_p)} մասնավոր" if mine_p else "",
                                      f"{len(alerts)} գործընկերոջ ծանուցում" if alerts else "") if x)
        log.append((s, "sent" if ok else "failed", n, chan, extra))
        if DRY or TEST: continue
        tried = new_keys | set((pend or {}).get("keys") or [])
        if ok:
            for p in mine_p: p_sent[p["id"]] += 1
            keys = sorted((done or set()) | tried)
            sb_post("sends", {"subscriber_id": s["id"], "day": DAY, "n": len(keys), "keys": keys})
            for x in rem: sb_patch(f"tracked?id=eq.{x['id']}", {"reminded": True})
            if pend: retry_put(s["id"], {"got": None})
        else:
            stats["failed"] += 1
            # remember which channel already got what, so the backup run (or a run by hand) sends only the missing part
            for ch in okch:
                got[ch] = got.get(ch, set()) | (ch_keys(todo[ch]) if ch in todo else new_keys)
            retry_put(s["id"], {"got": {k: sorted(v) for k, v in got.items()}, "keys": sorted(tried)})
        time.sleep(0.3)
    if not (DRY or TEST or retry_only):   # the mark the backup run looks for (see above)
        try: sb_post("app_config", {"key": "notify_done_day", "value": DAY, "updated_at": dt.datetime.now(dt.timezone.utc).isoformat()})
        except Exception as ex: print("notify_done_day:", ex, file=sys.stderr)
    if legal_all and not TEST:
        stats["legal"] = send_legal(subs, clients, legal_all, deliver, retry, only_pending=retry_only)
    if retry_only: stats["retry_run"] = True
    print("notify", DAY, len(notices), "notices", stats)
    if privs and not (DRY or TEST) and not retry_only:   # a backup retry must not overwrite the morning counts
        for pid, k in p_sent.items():   # private_submissions.py then tells the buyer how many suppliers got it
            try: sb_patch(f"private_tenders?id=eq.{pid}", {"alert_day": DAY, "sent_count": k})
            except Exception as ex: print("private tender sent count:", ex, file=sys.stderr)
        stats["private"] = {p["title"][:40]: p_sent[p["id"]] for p in privs}
    if not (DRY or TEST):
        try: admin_report(log, stats, notices, subs)
        except Exception as ex: print("admin report:", ex, file=sys.stderr)   # the report must never fail the run
    return 0


def dedup_legal(items):
    """arlis.am sometimes publishes the same act under two ids (main text and an edition): show it once."""
    seen, out = set(), []
    for x in items:
        k = (x.get("source"), (x.get("kind") or "").strip(), x["title"][:150])
        if x.get("source") == "arlis" and k in seen: continue
        seen.add(k); out.append(x)
    return out


def legal_for(s, legal_all):
    """Legal changes due today for one subscriber: consultant plans daily (all chosen topics);
    every other plan only important procurement-law changes."""
    plan = s.get("plan")
    if plan in WATCH: return []
    last = s.get("legal_last_id") or 0
    if plan in CONSULT or plan in ACC:
        mine = set(s.get("legal_topics") or [])
        return [x for x in legal_all if x["id"] > last and mine & set(x.get("topics") or [])][:15]
    if "procurement" not in (s.get("legal_topics") or ["procurement"]): return []
    return [x for x in legal_all if x["id"] > last and "procurement" in (x.get("topics") or []) and x.get("importance") == 3][:5]


def legal_mail(s, items, copy_by=None):
    import legal as LG
    lang = lang_of(s)
    weekly = False
    h1 = tr("lg_h", lang)
    sub = e(s.get("company") or "") + (" · " + ("շաբաթվա ամփոփում" if lang == "hy" else "итоги недели" if lang == "ru" else "weekly recap") if weekly else "")
    inner = LG.block_html(items, follow=None if copy_by else f"{site(lang)}/account.html") + ("" if copy_by else f'<p style="margin:10px 0 0;font-size:12px;color:{MUTE}">{e(tr("lg_note", lang))}</p>')
    acc = f"{site(lang)}/account.html"
    unsub = f"{site(lang)}/unsub.html?t={s['unsub_token']}" if not copy_by else f"mailto:{s.get('reply_to', '')}?subject=unsubscribe"
    foot = e(tr('copy_foot', lang, c=copy_by, b=BRAND)) if copy_by else tr('foot', lang, acc=acc, tools=site(lang) + '/tools.html', unsub=unsub)
    body = shell(lang, h1, sub, inner, foot, tr("lg_greet", lang))
    subject = f"{BRAND} · {h1} · {fmt_day(str(TODAY), lang)}" + (f" · {len(items)}" if len(items) > 1 else "")
    text = "\n\n".join([subject] + [f"{x['title']}\n{x.get('summary_hy') or ''}\n{x['url']}" for x in items] + [regards_text(lang)])
    return subject, body, text, unsub


def legal_tg(items, lang):
    blocks = [("🔴 " if x.get("importance") == 3 else "• ") + f'<a href="{e(x["url"])}">{e(x["title"][:160])}</a>'
              + (f"\n{e(x['summary_hy'][:400])}" if x.get("summary_hy") else "") for x in items]
    return pack_tg(f"⚖️ <b>{e(tr('lg_h', lang))}</b> · {fmt_day(str(TODAY), lang)}" + SEP, blocks, "\n\n" + e(regards_text(lang)))


def send_legal(subs, clients, legal_all, deliver, retry=None, only_pending=False):
    """Separate e-mail / Telegram message with legal changes, so they never mix with the tender alert.
    If one channel failed earlier today, retry[sid] has legal_ok (channels that already got the batch up to
    legal_to): those channels get only newer items, the others the whole batch. only_pending: backup run."""
    retry = retry or {}
    n = 0
    for s in subs:
        if effective(s) in ("paused", "expired", "blocked"): continue
        rt = retry.get(s["id"]) or {}
        lok, lto = rt.get("legal_ok"), rt.get("legal_to") or 0
        if only_pending and lok is None: continue
        items = legal_for(s, legal_all)
        if not items: continue
        lang = lang_of(s)
        part = lambda ch: [x for x in items if x["id"] > lto] if lok and ch in lok else items
        ok, okch = True, []
        try:
            if s.get("email_on", True) and part("mail"):
                subj, body, text, unsub = legal_mail(s, part("mail"))
                mok = deliver(s["email"], subj, body, text, unsub, f"{s['id']}.legal")
                ok = ok and mok
                if mok: okch.append("mail")
            if s.get("telegram_chat_id") and part("tg"):
                msgs = legal_tg(part("tg"), lang)
                tok = True
                if DRY: open(os.path.join("out_mail", f"{s['id']}.legal.tg.txt"), "w", encoding="utf8").write("\n---\n".join(msgs))
                elif TG: tok = send_tg(s["telegram_chat_id"], msgs)
                ok = ok and tok
                if tok: okch.append("tg")
            if s.get("plan") in ("consult_pro", "consult_pro_y") and part("copy"):   # PRO: copies to the clients who asked for them, by their topics
                copies, cok = 0, True
                for c in [c for c in clients if c["owner"] == s["id"] and c.get("legal_copy") and c.get("email")]:
                    ci = [x for x in part("copy") if set(c.get("legal_topics") or []) & set(x.get("topics") or [])]
                    if not ci: continue
                    cs = {"company": c["company"], "lang": lang, "unsub_token": "", "reply_to": s["email"], "plan": s.get("plan")}
                    cj, cb, ct, cu = legal_mail(cs, ci, copy_by=s.get("company") or BRAND)
                    copies += 1
                    cok = deliver(c["email"], cj, cb, ct, cu, f"{s['id']}.legal.{c['id']}", sender_name=f"{s.get('company') or BRAND} via {BRAND}", reply_to=s["email"]) and cok
                if copies and cok: okch.append("copy")
            n += 1
            if not (DRY or TEST):
                top = max(x["id"] for x in items)
                if ok:
                    sb_patch(f"subscribers?id=eq.{s['id']}", {"legal_last_id": top})
                    if lok is not None: retry_put(s["id"], {"legal_ok": None, "legal_to": None})
                else:   # channels that now have everything up to `top`: sent now, or had it and nothing newer came
                    have = sorted({ch for ch in ("mail", "tg", "copy") if ch in okch or (lok and ch in lok and not part(ch))})
                    retry_put(s["id"], {"legal_ok": have, "legal_to": top})
        except Exception as ex:
            print("legal send", s.get("pay_code") or s["id"], ex, file=sys.stderr)
        time.sleep(0.3)
    return n


def admin_report(log, stats, notices, subs):
    """One short e-mail + Telegram message to the admins after the morning send: who got an alert and who did not."""
    admin_ids = {a["user_id"] for a in sb_get("admins?select=user_id")}
    arec = [s for s in subs if s["id"] in admin_ids]
    extra = [x.strip() for x in os.environ.get("ADMIN_EMAIL", "").split(",") if x.strip()]
    emails = extra or sorted({s["email"] for s in arec if s.get("email")})
    chats = [s["telegram_chat_id"] for s in arec if s.get("telegram_chat_id")]
    if not (emails or chats): return
    log = [x for x in log if x[0]["id"] not in admin_ids]   # the admins' own accounts are not customers
    name = lambda s: (s.get("company") or "").strip() or s.get("email") or "?"
    by = {}
    for x in log: by.setdefault(x[1], []).append(x)
    sent, failed = by.get("sent", []), by.get("failed", [])
    if not (sent or failed or by.get("empty") or by.get("quiet")) and by.get("already"):
        print("admin report: everyone already had today's alert (backup run) - not sent again"); return
    flagged = sum(1 for t in notices if t.get("v") == "risk")
    warned = sum(1 for t in notices if t.get("v") == "warn")
    t0, t1 = str(TODAY), str(TODAY + dt.timedelta(days=1))
    ending = lambda d: [name(s) for s in subs if s["id"] not in admin_ids and s.get("status") != "paused"
                        and not s.get("paid_until") and (s.get("trial_until") or "") == d]
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=4))).strftime("%H:%M")
    rows = [("head", f"{BRAND} · {hy_date(str(TODAY))} · ուղարկված է {now}-ին")]
    if stats.get("retry_run"):
        rows.append(("info", "Պահուստային հավաք. նորից ուղարկվել են միայն առավոտյան չհասած ծանուցումները"))
    rows.append(("ok", f"Ծանուցում ստացել է՝ {len(sent)} բաժանորդ (էլ. փոստ՝ {sum('✉️' in x[3] for x in sent)}, Telegram՝ {sum('📲' in x[3] for x in sent)})"))
    rows += [("li", f"{name(x[0])} — {x[2]} հայտ.{', ' + x[4] if len(x) > 4 and x[4] else ''} {x[3]}") for x in sent[:30]]
    dd = dt.date.fromisoformat(DAY[:10])
    rows.append(("info", f"{MON['hy'][dd.month - 1].capitalize()} {dd.day}-ի հայտարարություններ՝ {len(notices)}, որից խտրական բնութագրով՝ {flagged}" + (f", ուշադրության կետերով՝ {warned}" if warned else "")))
    if by.get("empty"): rows.append(("info", f"Նոր բան չկար իրենց ոլորտներում (չի ուղարկվել)՝ {len(by['empty'])}. " + ", ".join(name(x[0]) for x in by["empty"][:15])))
    if by.get("quiet"): rows.append(("info", f"Նոր բան չկար, ստացել են «այսօր նոր հայտարարություն չկա» նամակ (փորձաշրջան)՝ {len(by['quiet'])}. " + ", ".join(name(x[0]) for x in by["quiet"][:15])))
    if by.get("already"): rows.append(("info", f"Արդեն ստացել էին այսօր՝ {len(by['already'])}"))
    off = [(k, by.get(k, [])) for k in ("expired", "paused", "blocked") if by.get(k)]
    if off:
        lbl = {"expired": "ժամկետն անցած", "paused": "դադարեցված", "blocked": "ՀՎՀՀ-ն չի գտնվել"}
        rows.append(("info", "Չեն ստացել՝ " + "; ".join(f"{lbl[k]} {len(v)} ({', '.join(name(x[0]) for x in v[:8])})" for k, v in off)))
    rows.append(("bad" if failed else "ok", f"Ձախողված առաքում՝ {len(failed)}" + (". " + ", ".join(name(x[0]) for x in failed) if failed else "")))
    gone = [name(x) for x in subs if x.get("telegram_chat_id") and str(x["telegram_chat_id"]) in TG_GONE and x["id"] not in admin_ids]
    if gone: rows.append(("warn", "Telegram-ն անջատվեց, որովհետև բաժանորդն արգելափակել է բոտը (էլ. նամակները շարունակում են գալ)՝ " + ", ".join(gone)))
    if WEEKLY: rows.append(("info", f"Շաբաթական ամփոփում ուղարկվեց՝ {stats.get('weekly', 0)} բաժանորդի"))
    if by.get("acc"): rows.append(("info", f"«Հաշվապահ» փաթեթ (միայն օրենսդրություն)՝ {len(by['acc'])}. " + ", ".join(name(x[0]) for x in by["acc"][:15])))
    if stats.get("legal"): rows.append(("ok", f"Օրենսդրական փոփոխությունների նամակ ուղարկվեց՝ {stats['legal']} բաժանորդի"))
    for title, k in (stats.get("private") or {}).items():
        rows.append(("warn" if not k else "ok", f"Մասնավոր մրցույթ «{title}» ուղարկվեց {k} բաժանորդի"))
    if ending(t0): rows.append(("warn", "Փորձաշրջանն ավարտվում է այսօր՝ " + ", ".join(ending(t0))))
    if ending(t1): rows.append(("warn", "Փորձաշրջանն ավարտվում է վաղը՝ " + ", ".join(ending(t1))))
    icon = {"head": "📬", "ok": "✅", "bad": "⚠️", "info": "•", "warn": "⏳", "li": "   ·"}
    warn = "⚠️ " if failed else ""
    admin_url = f"{SITE}/admin.html"
    if emails and BREVO:
        body = ('<div style="font-family:Arial,sans-serif;color:#14213d;max-width:600px;line-height:1.5">'
                + "".join((f'<h2 style="margin:0 0 12px;font-size:18px">{e(v)}</h2>' if k == "head" else
                           f'<div style="margin:2px 0 2px 22px;color:#4a5672">{e(v)}</div>' if k == "li" else
                           f'<p style="margin:6px 0">{icon[k]} {e(v)}</p>') for k, v in rows)
                + f'<p style="margin-top:14px"><a href="{admin_url}">Բացել ադմին էջը</a></p></div>')
        text = "\n".join(f"{icon[k]} {v}" for k, v in rows) + f"\n\n{admin_url}"
        subject = f"{warn}{BRAND}: օրվա հաշվետվություն — {len(sent)} բաժանորդ"
        for to in emails: send_mail(to, subject, body, text, admin_url)
    if chats and TG:
        msg = "\n".join((f"{icon[k]} <b>{e(v)}</b>" if k in ("head", "bad") else f"{icon[k]} {e(v)}") for k, v in rows)[:3900]
        for c in chats: send_tg(c, [warn + msg if warn else msg])
    print(f"admin report: {len(sent)} sent, {len(failed)} failed -> {len(emails)} e-mail(s), {len(chats)} chat(s)")

if __name__ == "__main__":
    sys.exit(main())
