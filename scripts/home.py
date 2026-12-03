#!/usr/bin/env python3
"""Weekly figures and sample notices for the landing page's home screen (site/data/home.json).

Uses the previous full week (Monday-Sunday, Yerevan time) from data/days.json, so the file changes
once a week, on Monday. If that week has fewer than 3 days of data, the last 7 days with data are used.

  stats:  notices published, industries they fall into, specs the AI flagged as naming a brand
  slips:  three real notices from that week (two ordinary, one flagged by the AI) for the hero

Runs in .github/workflows/daily.yml (Build page step); the landing reads it from DATA_URL/home.json.
"""
from collections import Counter
import datetime as dt, json, os, re, sys
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
DAYS = os.path.join(HERE, "..", "data", "days.json")
OUT = os.path.join(HERE, "..", "site", "data", "home.json")


def week_days(days):
    today = dt.datetime.now(ZoneInfo("Asia/Yerevan")).date()
    mon = today - dt.timedelta(days=today.weekday() + 7)
    want = {str(mon + dt.timedelta(days=i)) for i in range(7)}
    sel = [d for d in days if d["date"] in want]
    if len(sel) >= 3:
        return sel, str(mon), str(mon + dt.timedelta(days=6))
    sel = sorted(days, key=lambda d: d["date"])[-7:]
    return sel, sel[0]["date"], sel[-1]["date"]


def clean(s):
    return re.sub(r"\s+", " ", (s or "").replace("", "«").replace("", "»")).strip()


def cap(s):
    return s[:1].upper() + s[1:]


def good_subject(t):
    s = clean(t.get("subj"))
    return 12 <= len(s) <= 80 and not re.search(r"ծածկագրով|\d{4}/\d", s)


def slip(t, flagged=False):
    out = {"kind": t.get("kind", ""), "code": clean(t.get("code")), "cust": clean(t.get("cust")), "dl": t.get("dl", ""),
           "subj": cap(clean(t.get("subj"))), "subj_ru": clean(t.get("subj_ru")), "subj_en": clean(t.get("subj_en")), "flagged": flagged}
    if flagged:
        out.update(note=clean(t.get("note")), note_ru=clean(t.get("note_ru")), note_en=clean(t.get("note_en")))
    return out


def main():
    if not os.path.exists(DAYS):
        print("home: no days.json"); return 0
    days = json.load(open(DAYS, encoding="utf8"))["days"]
    if not days:
        print("home: no data"); return 0
    sel, frm, to = week_days(days)
    recs = [t for d in sel for t in d["tenders"]]
    cats = {c for t in recs for c in (t.get("cats") or [])}
    flagged = [t for t in recs if t.get("v") == "risk" and t.get("ai")]
    end = to + " 23:59"
    future = lambda t: bool(re.match(r"\d{4}-\d{2}-\d{2}", t.get("dl") or "")) and t["dl"] > end
    # samples: latest first, prefer AI-checked records (they carry translations), different buyers
    pool = sorted([t for t in recs if good_subject(t) and future(t)], key=lambda t: (bool(t.get("ai")), t.get("dl", "")), reverse=True)
    risk = next((t for t in pool if t in flagged and clean(t.get("note"))), None)
    plain, seen = [], {clean(risk.get("cust")) if risk else ""}
    for t in pool:
        subj = clean(t.get("subj")).lower()
        if t.get("v") in ("ok", "na") and clean(t.get("cust")) not in seen and subj not in seen:
            plain.append(t); seen.update({clean(t.get("cust")), subj})
        if len(plain) == 2: break
    slips = [slip(plain[0])] if plain else []
    if risk: slips.append(slip(risk, True))
    slips += [slip(t) for t in plain[1:2]]
    data = {"from": frm, "to": to, "days": len(sel), "total": len(recs), "per_day": round(len(recs) / max(1, len(sel))),
            "cats": len(cats), "per_cat": dict(Counter(c for t in recs for c in (t.get("cats") or [])).most_common()), "flagged": len(flagged), "ai_share": round(sum(1 for t in recs if t.get("ai")) / max(1, len(recs)), 2),
            "slips": slips}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(data, open(OUT, "w", encoding="utf8"), ensure_ascii=False, indent=1)
    print(f"home: {frm}..{to} {len(recs)} notices, {len(cats)} industries, {len(flagged)} AI flags, {len(slips)} samples")
    return 0


if __name__ == "__main__":
    sys.exit(main())
