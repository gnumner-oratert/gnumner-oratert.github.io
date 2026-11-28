# Էլ. ծանուցումների backend

Լենդինգը (գրանցում, Իմ էջ, ադմին) առանձին կայք է և այս պահոցում չէ. տեղադրման քայլերը՝ նրա `INTEGRATION.md` ֆայլում։
Այս պահոցում մնում են միայն նամակներ ուղարկող մասերը.

| Ֆայլ | Ինչ է անում |
| --- | --- |
| `scripts/categories.py` | 19 ոլորտ և կանոններ |
| `scripts/classify.py` | ամեն հայտարարությանը կցում է ոլորտներ (`cats`), API բանալու դեպքում՝ նաև AI ամփոփում (`sum`, `req`) |
| `scripts/notify.py` | ամեն առավոտ 07:41-ին ուղարկում է նամակներ (Brevo) և Telegram հաղորդագրություններ. նախկին գներ, օրացույց, «Մասնակցում եմ», նամակ պատվիրատուին, վերջնաժամկետի հիշեցում, գործընկերների ահազանգ, երկուշաբթի՝ «Շուտով» |
| `scripts/prices.py` | eauction.armeps.am-ի աճուրդների հաղթող գները՝ `data/prices/`, հրապարակում՝ `site/data/prices/<ոլորտ>.json` և `site/data/soon.json` |
| `scripts/blacklist.py` | սև ցուցակ և փոխկապակցված անձինք (gnumner.minfin.am xlsx)՝ `site/data/blacklist.json` |
| `scripts/tg_link.py` | Telegram բոտի `/start` և `/stop` (30 րոպեն մեկ, `telegram.yml`) |
| `scripts/verify_tin.py` | նոր բաժանորդների ՀՎՀՀ-ի ստուգում e-register.moj.am-ում (30 րոպեն մեկ, `telegram.yml`) |
| `.github/workflows/prices-backfill.yml` | մեկանգամյա՝ անցյալ տարվա աճուրդների հավաքում (ձեռքով գործարկում) |
| `supabase/schema.sql` | բազայի սխեման |

GitHub Secrets՝ `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `BREVO_API_KEY`, `TELEGRAM_BOT_TOKEN`, ըստ ցանկության՝ `ANTHROPIC_API_KEY`։
Variables՝ `SITE_URL` (կայքի հասցեն, օր.՝ `https://gnumner-oratert.github.io/tender`), `MAIL_FROM`, `BRAND`։

Ծանուցումները գնում են բաժանորդի ընտրած լեզվով (`subscribers.lang`՝ hy, ru, en)։ ռուսերեն և անգլերեն հղումները տանում են կայքի `/ru/` և `/en/` էջեր։ `ANTHROPIC_API_KEY`-ի դեպքում `classify.py`-ը պատրաստում է նաև վերնագրի, ամփոփման և նշումների ռուսերեն ու անգլերեն թարգմանությունները։

Գների և սև ցուցակի տվյալները հավաքվում են առավոտյան գործարկման ժամանակ, secret-ներ պետք չեն։ «Շուտով»-ի համար մեկ անգամ գործարկեք **Actions → Prices backfill**։

Առանց Supabase-ի secret-ների նամակների քայլը պարզապես բաց է թողնվում, և օրաթերթը աշխատում է ինչպես նախկինում։

Տեղական փորձարկում առանց ուղարկելու.
```bash
cd scripts && SUBSCRIBERS_JSON=test_subs.json SITE_URL=https://tender.example.am python3 notify.py 2026-11-27   # նամակները՝ out_mail/
```

## Փորձաշրջան, ՀՎՀՀ, մեկնարկային գին

- Փորձաշրջանը տրվում է մեկ անգամ ՀՎՀՀ-ի, հեռախոսի և էլ. հասցեի համար (Gmail-ի կետերն ու `+`-ը հաշվի են առնվում)։ Կրկնվող գրանցումը փորձաշրջան չի ստանում (`dup_of`)։ Ադմինը կարող է տալ այն ձեռքով։
- `verify_tin.py`-ը ՀՎՀՀ-ն ստուգում է պետական ռեգիստրում. `ok`, `mismatch` (անունը տարբեր է), `notfound` (փորձաշրջանի ծանուցումները դադարում են, մինչև ադմինը հաստատի, օր.՝ ԱՁ-ի դեպքում)։
- Առաջին 50 բաժանորդները (`launch`) 12 ամիս վճարում են մեկնարկային գինը (`LAUNCH_PRICES` կայքի `config.js`-ում)։
- Խորհրդատու. հաճախորդի պատճենը գնում է նրա էլ. հասցեին՝ «<խորհրդատու> via Tender Intelligence» անունով, Reply-To՝ խորհրդատուն։ Ամսվա 1-ին խորհրդատուն ստանում է հաշվետվություն ըստ հաճախորդների։
- AI մոդելը լռելյայն `claude-haiku-5-5` է. փոխելու համար GitHub Variables-ում դրեք `CLAUDE_MODEL`։
