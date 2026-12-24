"""«Պայմանագրեր» for buyers: daily reminders about contract deliveries (contracts.html, v9u-buyer-contracts.sql).

For every buyer whose trial or payment is running, for every delivery that is not marked delivered yet:
  - the supplier gets a reminder 7, 3 and 1 day before the due date (one e-mail per contract, from GnumnerAI in the
    buyer's name, replies go to the buyer). A short on-request order gets only the reminders that fit before it is due.
  - the buyer gets one e-mail a day with what is due today, what became late (with the penalty when the contract has a
    daily rate and the delivery a value) and which reminders went to suppliers.
Trial and payment notices: the day before the trial ends, when it has ended, 3 days before the payment period ends and
when it has ended. Every message is sent once (markers in contract_deliveries.reminded and buyers.ctr_notified), so a
late or repeated run sends nothing twice.

Env: SUPABASE_URL, SUPABASE_SERVICE_KEY, BREVO_API_KEY, MAIL_FROM, SITE_URL; DRY_RUN=1 writes the e-mails to
out_contracts/ and changes nothing; CONTRACTS_TODAY=YYYY-MM-DD for tests.
"""
import datetime as dt, html, os, re, sys, time
import requests

YER = dt.timezone(dt.timedelta(hours=4))
TODAY = dt.date.fromisoformat(os.environ["CONTRACTS_TODAY"]) if os.environ.get("CONTRACTS_TODAY") else dt.datetime.now(YER).date()
SB = os.environ.get("SUPABASE_URL", "").rstrip("/")
SKEY = os.environ.get("SUPABASE_SERVICE_KEY", "")
BREVO = os.environ.get("BREVO_API_KEY", "")
MAIL_FROM = os.environ.get("MAIL_FROM", "") or "GnumnerAI <info@gnumnerai.am>"
SITE = (os.environ.get("SITE_URL", "") or "https://gnumnerai.am").rstrip("/")
DRY = bool(os.environ.get("DRY_RUN"))
BRAND = "GnumnerAI"
PHONE = "+374 95 12 21 96"
PAGE = f"{SITE}/contracts.html"
INK, MUTE, RULE, VIOLET, RED = "#1d1b2e", "#5b5870", "#e4e1f0", "#4b3aa8", "#c8321e"
MON = ["հունվարի", "փետրվարի", "մարտի", "ապրիլի", "մայիսի", "հունիսի", "հուլիսի", "օգոստոսի", "սեպտեմբերի", "հոկտեմբերի", "նոյեմբերի", "դեկտեմբերի"]
STEPS = [("d7", 7), ("d3", 3), ("d1", 1)]   # supplier reminders: marker, days before


def H(): return {"apikey": SKEY, "Authorization": f"Bearer {SKEY}"}
def sb_get(path):
    r = requests.get(f"{SB}/rest/v1/{path}", timeout=60, headers=H()); r.raise_for_status(); return r.json()
def sb_patch(path, body):
    if DRY: return
    r = requests.patch(f"{SB}/rest/v1/{path}", timeout=60, json=body, headers={**H(), "Prefer": "return=minimal"}); r.raise_for_status()


def e(s): return html.escape(str(s or ""))
def day(d): d = dt.date.fromisoformat(str(d)[:10]); return f"{d.day} {MON[d.month - 1]}"
def amd(n): return f"{round(float(n)):,}".replace(",", " ") + " դրամ"
def when(n): return "այսօր" if n == 0 else "վաղը" if n == 1 else f"{n} օր հետո"


def step_for(days_left):
    """The reminder that fits now: d1 when it is due tomorrow, d3 within 3 days, d7 within 7 days."""
    for mark, n in reversed(STEPS):
        if 0 < days_left <= n: return mark
    return None


def penalty(c, d, late):
    """Daily rate from the contract x value of this delivery x days late; None when either is missing."""
    try:
        if c.get("penalty_pct") is None or d.get("amount") is None: return None
        return float(d["amount"]) * float(c["penalty_pct"]) / 100 * late
    except (TypeError, ValueError): return None


def active(b):
    return any(b.get(k) and dt.date.fromisoformat(b[k]) >= TODAY for k in ("ctr_trial_until", "ctr_paid_until"))


# ---------- e-mail ----------
def wrap(inner):
    return (f'<div style="background:#f3f2f8;padding:24px 12px;font-family:\'Noto Sans Armenian\',Arial,sans-serif">'
            f'<div style="max-width:620px;margin:0 auto;background:#fff;border:1px solid {RULE};border-radius:14px;padding:26px 26px 22px;color:{INK};font-size:15px;line-height:1.6">'
            f'<div style="font-weight:800;color:{VIOLET};font-size:18px;margin-bottom:16px">{BRAND}</div>{inner}</div></div>')
def para(s, style=""): return f'<p style="margin:0 0 12px;{style}">{s}</p>'
def table(rows, head):
    th = "".join(f'<th style="text-align:left;font-size:13px;color:{MUTE};font-weight:600;padding:6px 8px;border-bottom:1px solid {RULE}">{e(h)}</th>' for h in head)
    tr = "".join("<tr>" + "".join(f'<td style="padding:7px 8px;border-bottom:1px solid {RULE};vertical-align:top">{c}</td>' for c in r) + "</tr>" for r in rows)
    return f'<table style="border-collapse:collapse;width:100%;margin:4px 0 16px;font-size:14px"><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table>'
def button(href, label):
    return f'<p style="margin:6px 0 18px"><a href="{e(href)}" style="display:inline-block;background:{VIOLET};color:#fff;text-decoration:none;font-weight:700;padding:10px 18px;border-radius:10px">{e(label)}</a></p>'
def team_sign():
    return para(f'<b>Հարգանքով՝<br>{BRAND} թիմ</b><br><a href="{SITE}" style="color:{VIOLET}">gnumnerai.am</a> · {PHONE}', "margin-top:22px")
def to_text(h):
    t = re.sub(r"<br\s*/?>", "\n", h); t = re.sub(r"</(p|tr|h\d|div)>", "\n", t); t = re.sub(r"</t[dh]>", "  ", t)
    return re.sub(r"\n{3,}", "\n\n", html.unescape(re.sub(r"<[^>]+>", "", t))).strip()


SENT = []   # (to, subject) for the log and tests
def send(to, subject, inner, sender_name=None, reply_to=None, tag=""):
    body = wrap(inner)
    SENT.append((to, subject))
    if DRY:
        os.makedirs("out_contracts", exist_ok=True)
        name = re.sub(r"[^A-Za-z0-9_.@-]", "_", f"{tag}-{to}")[:120]
        open(os.path.join("out_contracts", name + ".html"), "w", encoding="utf8").write(f"<!-- {subject} | from {sender_name} | reply {reply_to} -->\n{body}")
        return True
    m = re.match(r"\s*(.*?)\s*<([^>]+)>", MAIL_FROM)
    sender = {"name": (sender_name or m.group(1))[:70], "email": m.group(2)} if m else {"email": MAIL_FROM}
    msg = {"sender": sender, "to": [{"email": to}], "subject": subject, "htmlContent": body, "textContent": to_text(inner)}
    if reply_to: msg["replyTo"] = {"email": reply_to}
    for i in range(3):
        try:
            r = requests.post("https://api.brevo.com/v3/smtp/email", timeout=60, headers={"api-key": BREVO, "accept": "application/json"}, json=msg)
        except requests.RequestException as ex:
            print("brevo", type(ex).__name__, str(ex)[:200], file=sys.stderr); time.sleep(5 * (i + 1)); continue
        if r.status_code < 300: return True
        print("brevo", r.status_code, r.text[:200], file=sys.stderr); time.sleep(5 * (i + 1))
    return False


def supplier_mail(b, c, items):
    """items: [(delivery, days_left)] for one contract."""
    first = min(n for _, n in items)
    rows = [[e(d.get("what") or c["title"]), f"<b>{day(d['due_on'])}</b> ({when(n)})"] for d, n in items]
    ref = " · ".join(x for x in [f"պայմանագիր՝ {e(c['contract_no'])}" if c.get("contract_no") else "",
                                  f"ծածկագիր՝ {e(c['proc_code'])}" if c.get("proc_code") else ""] if x)
    contact = ", ".join(x for x in [e(b.get("contact_name")), e(b.get("phone"))] if x)
    inner = (para("<b>Հարգելի գործընկեր,</b>") +
             para(f"<b>{e(b['company'])}</b>-ը հիշեցնում է «{e(c['title'])}» պայմանագրով մատակարարման ժամկետի մասին" + (f" ({ref})" if ref else "") + "։") +
             table(rows, ["Ինչ", "Ժամկետ"]) +
             para("Եթե արդեն մատակարարել եք, խնդրում ենք անտեսել այս նամակը։") +
             para("Հարցերի համար պատասխանեք այս նամակին" + (f" կամ կապվեք՝ {contact}" if contact else "") + "։") +
             para(f"<b>Հարգանքով՝<br>{e(b['company'])}</b>", "margin-top:20px") +
             para(f"Հիշեցումն ուղարկվել է պատվիրատուի խնդրանքով՝ {BRAND} ծառայության միջոցով (gnumnerai.am)։", f"font-size:12px;color:{MUTE};margin-top:18px"))
    subject = f"Հիշեցում. մատակարարում {b['company']}-ին՝ {day(min(d['due_on'] for d, _ in items))}"
    if first <= 1: subject = "Վաղը՝ " + subject[len("Հիշեցում. "):]
    return subject, inner


def buyer_mail(b, due, late, reminded):
    rows_due = [[e(c["title"]), e(c["supplier_name"]), e(d.get("what") or "—")] for c, d in due]
    rows_late = []
    for c, d, n in late:
        p = penalty(c, d, n)
        rows_late.append([e(c["title"]), e(c["supplier_name"]), f"{e(d.get('what') or '—')}<br><span style='color:{MUTE};font-size:13px'>ժամկետը՝ {day(d['due_on'])}</span>",
                          f"<b style='color:{RED}'>{n} օր</b>" + (f"<br><span style='font-size:13px'>տուժանք՝ ≈ {amd(p)}</span>" if p else "")])
    rows_rem = [[e(c["supplier_name"]), e(c["title"]), f"{day(d['due_on'])} ({when(n)})"] for c, d, n in reminded]
    parts = [para(f"<b>Հարգելի {e(b.get('contact_name') or b['company'])},</b>")]
    if due:
        parts += ["<h3 style='font-size:16px;margin:18px 0 4px'>Այսօր է ժամկետը</h3>",
                  para("Երբ մատակարարումը կատարվի, նշեք այն Ձեր էջում. այդ դեպքում ուշացման մասին ծանուցում չի գա։", f"font-size:14px;color:{MUTE}"),
                  table(rows_due, ["Պայմանագիր", "Մատակարար", "Ինչ"])]
    if late:
        parts += [f"<h3 style='font-size:16px;margin:18px 0 4px;color:{RED}'>Ուշանում է</h3>",
                  table(rows_late, ["Պայմանագիր", "Մատակարար", "Ինչ", "Ուշացում"])]
        if any(penalty(c, d, n) for c, d, n in late):
            parts.append(para("Տուժանքը հաշվարկված է պայմանագրում Ձեր նշած օրական տոկոսով և խմբաքանակի արժեքով. ստուգեք պայմանագրի պայմանները։", f"font-size:13px;color:{MUTE}"))
    if reminded:
        parts += ["<h3 style='font-size:16px;margin:18px 0 4px'>Հիշեցում ուղարկվեց մատակարարներին</h3>", table(rows_rem, ["Մատակարար", "Պայմանագիր", "Ժամկետ"])]
    parts += [button(PAGE, "Բացել պայմանագրերը"), team_sign()]
    bits = ([f"այսօր՝ {len(due)}"] if due else []) + ([f"ուշացած՝ {len(late)}"] if late else []) + ([f"հիշեցումներ՝ {len(reminded)}"] if reminded else [])
    return "Մատակարարումներ. " + ", ".join(bits), "".join(parts)


NOTICES = {
    "trial_end_1": ("Պայմանագրերի վերահսկման փորձաշրջանն ավարտվում է վաղը",
                    "Պայմանագրերի վերահսկման փորձաշրջանն ավարտվում է <b>վաղը</b>։ Որպեսզի մատակարարներին հիշեցումները շարունակվեն, "
                    "վճարեք բանկային փոխանցումով. գինը և վճարման տվյալները Ձեր էջում են։"),
    "trial_over": ("Փորձաշրջանն ավարտվեց",
                   "Պայմանագրերի վերահսկման փորձաշրջանն ավարտվեց, և մատակարարներին հիշեցումներն այլևս չեն ուղարկվում։ "
                   "Ձեր պայմանագրերը պահված են։ Վճարումից հետո ամեն ինչ կշարունակվի նույն տեղից։"),
    "paid_end_3": ("Վճարված ժամկետն ավարտվում է 3 օրից",
                   "Պայմանագրերի վերահսկման վճարված ժամկետն ավարտվում է <b>{d}</b>-ին։ Որպեսզի հիշեցումները չդադարեն, երկարաձգեք այն. "
                   "վճարման տվյալները Ձեր էջում են։"),
    "paid_over": ("Վճարված ժամկետն ավարտվեց",
                  "Պայմանագրերի վերահսկման վճարված ժամկետն ավարտվեց, և մատակարարներին հիշեցումներն այլևս չեն ուղարկվում։ "
                  "Ձեր պայմանագրերը պահված են։ Վճարումից հետո ամեն ինչ կշարունակվի նույն տեղից։"),
}


def account_notice(b):
    """At most one trial/payment notice per buyer and run; returns the marker sent (or None)."""
    T, done = TODAY, set(b.get("ctr_notified") or [])
    tu = dt.date.fromisoformat(b["ctr_trial_until"]) if b.get("ctr_trial_until") else None
    pu = dt.date.fromisoformat(b["ctr_paid_until"]) if b.get("ctr_paid_until") else None
    paid = pu is not None and pu >= T
    key = None
    if pu and T <= pu <= T + dt.timedelta(days=3) and "paid_end_3" not in done: key = "paid_end_3"
    elif pu and T - dt.timedelta(days=7) <= pu < T and not (tu and tu >= T) and "paid_over" not in done: key = "paid_over"
    elif tu and not paid and tu == T + dt.timedelta(days=1) and "trial_end_1" not in done: key = "trial_end_1"
    elif tu and not paid and not pu and T - dt.timedelta(days=7) <= tu < T and "trial_over" not in done: key = "trial_over"
    if not key: return None
    subj, text = NOTICES[key]
    inner = para(f"<b>Հարգելի {e(b.get('contact_name') or b['company'])},</b>") + para(text.replace("{d}", day(pu) if pu else "")) + button(PAGE, "Բացել էջը") + team_sign()
    if send(b["email"], subj, inner, tag=key):
        sb_patch(f"buyers?id=eq.{b['id']}", {"ctr_notified": sorted(done | {key})})
        return key
    return None


def main():
    if not DRY and not (SB and SKEY and BREVO): print("contracts: SUPABASE_URL / SUPABASE_SERVICE_KEY / BREVO_API_KEY missing"); return 1
    # runs with the frequent Telegram workflow; e-mails go out only in working hours (the first run after 9:00 sends the day's)
    h = dt.datetime.now(YER).hour
    if not (9 <= h < 21) and not (DRY or os.environ.get("CONTRACTS_TODAY") or os.environ.get("CONTRACTS_ANYTIME")):
        print("contracts: outside 9:00-21:00 Yerevan, nothing sent"); return 0
    buyers = sb_get("buyers?select=id,email,company,contact_name,phone,blocked,ctr_trial_until,ctr_paid_until,ctr_notified"
                    "&or=(ctr_trial_until.not.is.null,ctr_paid_until.not.is.null)")
    stats = {"buyers": 0, "supplier_mails": 0, "buyer_mails": 0, "notices": 0, "failed": 0}
    for b in buyers:
        if b.get("blocked"): continue
        if account_notice(b): stats["notices"] += 1
        if not active(b): continue
        stats["buyers"] += 1
        contracts = sb_get(f"buyer_contracts?select=*,contract_deliveries(*)&buyer_id=eq.{b['id']}&status=eq.active")
        due, late, reminded, marks_after = [], [], [], []   # marks_after: set once the buyer's e-mail went out
        for c in contracts:
            to_remind = []
            for d in c.get("contract_deliveries") or []:
                if d.get("delivered_on"): continue
                n = (dt.date.fromisoformat(d["due_on"]) - TODAY).days
                marks = set(d.get("reminded") or [])
                step = step_for(n)
                if step and step not in marks and c.get("remind_supplier") and c.get("supplier_email"):
                    to_remind.append((d, n, step))
                elif n == 0 and "due" not in marks:
                    due.append((c, d)); marks_after.append((d, marks | {"due"}))
                elif n < 0 and "late" not in marks:
                    late.append((c, d, -n)); marks_after.append((d, marks | {"due", "late"}))
            if to_remind:
                subj, inner = supplier_mail(b, c, [(d, n) for d, n, _ in to_remind])
                if send(c["supplier_email"], subj, inner, sender_name=f"{b['company']} · {BRAND}", reply_to=b["email"], tag=f"sup-{c['id'][:8]}"):
                    stats["supplier_mails"] += 1
                    for d, n, step in to_remind:
                        # this step and the earlier ones are done: a delivery entered 2 days before never gets "7 days" later
                        upto = {m for m, _ in STEPS[:[m for m, _ in STEPS].index(step) + 1]}
                        sb_patch(f"contract_deliveries?id=eq.{d['id']}", {"reminded": sorted(set(d.get("reminded") or []) | upto)})
                        reminded.append((c, d, n))
                else: stats["failed"] += 1
        if due or late or reminded:
            subj, inner = buyer_mail(b, due, late, reminded)
            if send(b["email"], subj, inner, tag="buyer"):
                stats["buyer_mails"] += 1
                for d, m in marks_after: sb_patch(f"contract_deliveries?id=eq.{d['id']}", {"reminded": sorted(m)})
            else: stats["failed"] += 1   # due/late stay unmarked: the next run tells the buyer
        time.sleep(0.2)
    print("contracts", TODAY, stats)
    return 0


if __name__ == "__main__":
    sys.exit(main())
