#!/usr/bin/env python3
"""Weekly figures and sample notices for the landing page's home screen (site/data/home.json).

Uses the last 7 days that have data in data/days.json, so the figures change with every run (three times a day).

  stats:  notices published, industries they fall into, specs the AI flagged as naming a brand
  series: notices per day for the small bar chart
  slips:  up to 12 real, still-open notices from the latest days (about one in three flagged by the AI) for the hero feed

Runs in .github/workflows/daily.yml (Build page step); the landing reads it from DATA_URL/home.json.
"""
from collections import Counter
import datetime as dt, json, os, re, sys
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
DAYS = os.path.join(HERE, "..", "data", "days.json")
OUT = os.path.join(HERE, "..", "site", "data", "home.json")


def week_days(days):
    """The last 7 days that have data (rolling), so the figures change every day."""
    sel = sorted([d for d in days if d.get("tenders")], key=lambda d: d["date"])[-7:]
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
    now = dt.datetime.now(ZoneInfo("Asia/Yerevan"))
    end = now.strftime("%Y-%m-%d %H:%M")
    future = lambda t: bool(re.match(r"\d{4}-\d{2}-\d{2}", t.get("dl") or "")) and t["dl"] > end   # still open
    # samples for the hero feed: the latest days first, AI-checked records (they carry translations), different buyers;
    # the first three keep the old layout (plain, flagged, plain), the rest rotate in on the page
    recent = [t for d in sorted(sel, key=lambda d: d["date"], reverse=True)[:3] for t in d["tenders"]]
    pool = sorted([t for t in recent if good_subject(t) and future(t)], key=lambda t: (bool(t.get("ai")), t.get("dl", "")), reverse=True)
    risky = [t for t in pool if t.get("v") == "risk" and t.get("ai") and clean(t.get("note"))]
    plain, rk, seen = [], [], set()
    for t in pool:
        cu, subj = clean(t.get("cust")), clean(t.get("subj")).lower()
        if cu in seen or subj in seen: continue
        if t in risky and len(rk) < 4: rk.append(t); seen.update({cu, subj})
        elif t.get("v") in ("ok", "na") and len(plain) < 8: plain.append(t); seen.update({cu, subj})
    slips, pi, ri = [], 0, 0
    while pi < len(plain) or ri < len(rk):   # plain, flagged, plain, plain, flagged, plain ...
        for want in ("p", "r", "p"):
            if want == "p" and pi < len(plain): slips.append(slip(plain[pi])); pi += 1
            elif want == "r" and ri < len(rk): slips.append(slip(rk[ri], True)); ri += 1
    by_day = Counter(d["date"] for d in sel for _ in d["tenders"])
    data = {"from": frm, "to": to, "days": len(sel), "total": len(recs), "per_day": round(len(recs) / max(1, len(sel))),
            "cats": len(cats), "per_cat": dict(Counter(c for t in recs for c in (t.get("cats") or [])).most_common()), "flagged": len(flagged), "ai_share": round(sum(1 for t in recs if t.get("ai")) / max(1, len(recs)), 2),
            "series": [{"d": d, "n": by_day[d]} for d in sorted(by_day)], "updated": now.strftime("%Y-%m-%d %H:%M"),
            "slips": slips[:12]}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(data, open(OUT, "w", encoding="utf8"), ensure_ascii=False, indent=1)
    print(f"home: {frm}..{to} {len(recs)} notices, {len(cats)} industries, {len(flagged)} AI flags, {len(slips)} samples")
    return 0


if __name__ == "__main__":
    sys.exit(main())
