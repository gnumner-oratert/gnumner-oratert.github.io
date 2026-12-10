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


def main():
    d = dt.date.fromisoformat(DAY)
    total, c = counts()
    print("source_check", DAY, total, c)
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
