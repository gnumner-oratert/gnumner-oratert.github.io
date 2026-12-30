"""Morning check: did today's fetch find a normal number of notices?

If a source (gnumner.minfin.am announcements, ARMEPS, e-auctions) suddenly returns nothing on a working day,
the site probably changed or moved (e.g. the new procurement law's unified platform from 2027) or is down.
The fetch itself does not fail in that case - subscribers would just get "nothing new" - so tell the admins.

usage: python3 source_check.py YYYY-MM-DD
"""
import datetime as dt, json, os, re, sys
import requests

HERE = os.path.dirname(os.path.abspath(__file__))
DAY = sys.argv[1] if len(sys.argv) > 1 else str(dt.date.today() - dt.timedelta(days=1))
MIN_TOTAL = 30   # a normal working day has 100-140 notices
# public holidays (month, day): nothing is published, so no alarm
HOLIDAYS = {(1, 1), (1, 2), (1, 6), (1, 28), (3, 8), (4, 24), (5, 1), (5, 9), (5, 28), (7, 5), (9, 21), (12, 31)}
SOURCES = {"gnumner": "gnumner.minfin.am (հայտարարություններ)", "ARMEPS": "ARMEPS (armeps.am)", "eAuction": "Էլեկտրոնային աճուրդներ"}
# Announcement sections in gnumner.minfin.am's menu on 25.12.2026. The new procurement law (from 01.01.2027) may add sections
# (new procedure types, digital store, public offer) or drop the ones we read; then the admins are told every morning
# until this list and fetch_tenders.py CATS are updated.
READ_NAMES = {"gnanshman_harcman_haytararutyun_ev_hraver": "Գնանշման հարցում", "bac_mrcuyti_haytararutyun_ev_hraver": "Բաց մրցույթ",
              "elektronayin_achurdi_haytararutyun_ev_hraver": "Էլեկտրոնային աճուրդ"}
READ = set(READ_NAMES)
KNOWN = READ | {
    "gnumneri_haytararutyunner_", "shrjanakayin-hamadzaynagir", "erkpul_mrcuyti_nakhaorakavorman_haytararutyun",
    "bac_mrcuyti_nakhaorakavorman_haytararutyun", "gnanshman_harcman_nakhaorakavorman_haytararutyun",
    "_pak_npatakayin_mrcuyti_nakhaorakavorman_haytararutyun", "pak_parberakan_mrcuyti_nakhaorakavorman_haytararutyun_ev_hraver",
    "pak_parberakan_mrcuyti_ardyunqum_knqvats_skzbnakan_paymanagrer", "_mek_andzic_gnumneri_katarman_haytararutyun_ev_hraver",
    "tsragri_irakanacman_grasenyakneri_koghmic_katarvogh_gnumneri_masin_haytararutyunner_ev_hraverner",
    "paymanagir_knqelu_masin_haytararutyun", "knqvats_paymanagri_masin_haytararutyun", "chkayacats_gnman_yntacakargi_masin_haytararutyunner",
    "hraverum_katarvats_popokhutyunner", "hraveri_veraberyal_tramadrvats_parzabanumneri_masin_haytararutyun_1",
    "mayr_ator_s_ejmiatsni_haytararutyunner", "hanrayin_kazmakerputyunneri_koghmic_katarvogh_gnumneri_veraberyal_haytararutyunner",
    "gnman_gortsyntacneri_kazmakerpman_masin_haytararutyunner", "knqvats_paymanagreri_masin_haytararutyunner",
    "paymanagir_knqelu_masin_haytararutyunner_1", "hravernerum_katarvats_popokhutyunner_1",
    "haytararutyun_2018t_verapatrastman_dasyntacneri_veraberyal", "nerkayacvats_boghoqneri_veraberyal_haytararutyunner",
    "_boghoqarkman_khorhrdi_andamneri_shaheri_bakhman_bacakayutyan_masin_haytararutyunner", "naxavorakavorman_haytararutyunner",
    "otarerkrya_petutyunneri_koghmic_kazmakerpvogh_gnumner", "gnumneri_hamakargoghneri_vorakavorum1",
    "gnumneri_hamakargoghneri_orakavorman_qnnutyunneri_zhamanakacuyc_", "gnumneri_hamakargoghneri_orakavorman_qnnutyunneri_harcashar",
    "gnumneri_hamakargoxneri_vorakavorman_dadavecvacneri_cucak", "gnumneri_gortsyntacnerum_kirarvogh_pastatghteri_orinakeli_dzever",
    "hanrayin_kazmakerputyunneri_gnumneri_katarman_karger", "elektronain_gnumner"}
# «Հրապարակային օֆերտա» (new law), added to the menu on 30.12.2026: one section per buyer type, each with market-research
# minutes, documents confirming the chosen offer and the transactions made. These publish results, not invitations to bid,
# so they are not read; listed here (with their sub-pages) so the morning alert does not repeat.
KNOWN |= {f"hraparakayin-oferta-{b}{s}" for b in ("hanrayin", "teghakan", "kazmakerputyunner", "himnadramner")
          for s in ("", "-ardzanagrutyunner", "-pastatghter", "-gortsarqner")}
WATCH = re.compile(r"haytararutyun|hraver|mrcuyt|achurd|gnanshm|ofert|offer|khanut|shrjanak|yntacakarg|gnum")


def sections():
    """New announcement sections in the gnumner.minfin.am menu, and sections we read that are gone. None if the page can't be read."""
    try:
        r = requests.get("https://gnumner.minfin.am/hy/", timeout=60, headers={"User-Agent": "Mozilla/5.0 (tender-digest)"}); r.raise_for_status()
    except requests.RequestException as ex:
        print("source_check menu:", type(ex).__name__, file=sys.stderr); return None
    found = {}
    for href, text in re.findall(r'<a[^>]+href="[^"]*/hy/page/([^"/?#]+)/?"[^>]*>(.*?)</a>', r.text, re.S):
        found.setdefault(href, re.sub(r"<[^>]+>|\s+", " ", text).strip())
    if len(found) < 50:   # menu not in the page (layout changed or error page): the notice count check still runs
        print(f"source_check menu: only {len(found)} links found", file=sys.stderr); return None
    new = {k: v for k, v in found.items() if WATCH.search(k) and k not in KNOWN}
    gone = sorted(READ - set(found))
    return new, gone


def counts():
    days = json.load(open(os.path.join(HERE, "..", "data", "days.json"), encoding="utf8"))["days"]
    day = next((d for d in days if d["date"] == DAY), {"tenders": []})
    c = {k: 0 for k in SOURCES}
    for t in day["tenders"]:
        if t.get("src") in c: c[t["src"]] += 1
    return len(day["tenders"]), c


def alert(msg, subject):
    sb, key = os.environ.get("SUPABASE_URL", "").rstrip("/"), os.environ.get("SUPABASE_SERVICE_KEY", "")
    brevo, tg, frm = os.environ.get("BREVO_API_KEY", ""), os.environ.get("TELEGRAM_BOT_TOKEN", ""), os.environ.get("MAIL_FROM", "")
    if not (sb and key): print("source_check: no Supabase secrets"); return
    H = {"apikey": key, "Authorization": f"Bearer {key}"}
    ids = [a["user_id"] for a in requests.get(f"{sb}/rest/v1/admins?select=user_id", headers=H, timeout=30).json()]
    rec = requests.get(f"{sb}/rest/v1/subscribers?select=email,telegram_chat_id&id=in.({','.join(ids)})", headers=H, timeout=30).json() if ids else []
    extra = [x.strip() for x in os.environ.get("ADMIN_EMAIL", "").split(",") if x.strip()]
    emails = extra or [r["email"] for r in rec if r.get("email")]
    chats = [r["telegram_chat_id"] for r in rec if r.get("telegram_chat_id")]
    m = re.match(r"\s*(.*?)\s*<([^>]+)>", frm)
    for to in emails:
        if not (brevo and m): break
        try:
            requests.post("https://api.brevo.com/v3/smtp/email", timeout=60, headers={"api-key": brevo, "accept": "application/json"},
                          json={"sender": {"name": m.group(1) or "GnumnerAI", "email": m.group(2)}, "to": [{"email": to}],
                                "subject": subject, "textContent": msg})
        except requests.RequestException as ex: print("source_check mail:", type(ex).__name__, file=sys.stderr)
    for c in chats:
        if not tg: break
        try: requests.post(f"https://api.telegram.org/bot{tg}/sendMessage", timeout=30, json={"chat_id": c, "text": msg})
        except requests.RequestException as ex: print("source_check telegram:", type(ex).__name__, file=sys.stderr)
    print(f"source_check: alert sent -> {len(emails)} e-mail(s), {len(chats)} chat(s)")


def menu_alert():
    res = sections()
    if not res: return
    new, gone = res
    print("source_check menu: new", list(new), "gone", gone)
    if not (new or gone): return
    lines = ["⚠️ GnumnerAI: gnumner.minfin.am-ի ընտրացանկում փոփոխություն կա (հնարավոր է՝ նոր օրենքի պատճառով)։"]
    if gone: lines.append("Անհետացել են այն բաժինները, որոնցից կարդում ենք հայտարարությունները՝ " + ", ".join(READ_NAMES[g] for g in gone) + "։ Ծանուցումները կարող են դադարել։")
    if new: lines.append("Նոր բաժիններ՝\n" + "\n".join(f"• {v or k} — https://gnumner.minfin.am/hy/page/{k}/" for k, v in new.items()))
    lines.append("Պետք է ստուգել և, անհրաժեշտության դեպքում, ավելացնել դրանք fetch_tenders.py-ում (CATS) և source_check.py-ում (KNOWN)։")
    alert("\n".join(lines), "⚠️ GnumnerAI: gnumner.minfin.am-ի բաժինները փոխվել են")


def main():
    d = dt.date.fromisoformat(DAY)
    total, c = counts()
    print("source_check", DAY, total, c)
    menu_alert()   # every morning, also on weekends: the menu can change any day
    if d.weekday() >= 5 or (d.month, d.day) in HOLIDAYS:
        print("weekend/holiday - not checked"); return 0
    empty = [SOURCES[k] for k, n in c.items() if n == 0]
    if total >= MIN_TOTAL and not empty: return 0
    lines = [f"⚠️ GnumnerAI: {d.day:02d}.{d.month:02d}.{d.year} աշխատանքային օրվա համար գտնվել է ընդամենը {total} հայտարարություն (սովորաբար 100-140)։"]
    if empty: lines.append("Ոչինչ չի գտնվել՝ " + ", ".join(empty) + "։")
    lines.append("Հավանաբար աղբյուր կայքը չի աշխատում, փոխվել է կամ տեղափոխվել (օր.՝ նոր միասնական հարթակ)։ "
                 "Բաժանորդները կարող են ստանալ «նոր բան չկա»։ Ստուգեք կայքը և GitHub Actions-ի «Fetch notices» քայլը։")
    lines.append(f"Ըստ աղբյուրների՝ " + ", ".join(f"{SOURCES[k]}՝ {n}" for k, n in c.items()))
    alert("\n".join(lines), f"⚠️ GnumnerAI: {DAY}-ի հայտարարությունները չեն գտնվել")
    return 0


if __name__ == "__main__":
    try: sys.exit(main())
    except Exception as ex:   # the check must never fail the run
        print("source_check failed:", ex, file=sys.stderr); sys.exit(0)
