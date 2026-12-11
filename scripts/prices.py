#!/usr/bin/env python3
"""Price history from finished e-auctions on eauction.armeps.am.

Usage:
  python3 prices.py update [PAGES]      scan the newest PAGES listing pages (default 40, 30 tenders each)
                                        and store every finished auction not stored yet
  python3 prices.py backfill FROM TO    scan listing pages FROM..TO (older auctions), same storage
  python3 prices.py publish             write public shards site/data/prices/<category>.json,
                                        site/data/soon.json (recurring purchases expected soon)
                                        and site/data/sup/ (bidder history: index.json + 64 shards)

Storage: data/prices/lots-YYYY.jsonl  (one lot per line)
         data/prices/state.json       (tender ids already stored or not finished for good)
"""
import datetime as dt, gzip, json, os, re, sys, time, html
from concurrent.futures import ThreadPoolExecutor
import requests

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data", "prices")
PUB = os.path.join(HERE, "..", "site", "data")
BASE = "https://eauction.armeps.am/hy/public"
S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0 (tender-digest prices)"
FINISHED = "Ավարտված"
FINAL = {"Ավարտված", "Չկայացած", "Չեղարկված"}

# CPV division (first 2 digits) -> category id used in scripts/categories.py
CPV_CAT = {"03": "agro", "09": "fuel_auto", "14": "materials", "15": "food", "16": "agro", "18": "textile", "19": "textile",
           "22": "events", "24": "materials", "30": "it", "31": "materials", "32": "it", "33": "medical", "34": "fuel_auto",
           "35": "security", "37": "textile", "38": "equipment", "39": "office", "41": "food", "42": "equipment",
           "43": "equipment", "44": "materials", "45": "works", "48": "it", "50": "engineering", "51": "equipment",
           "55": "events", "60": "transport", "63": "transport", "64": "telecom", "65": "engineering", "66": "services",
           "70": "services", "71": "design", "72": "it", "73": "services", "75": "services", "77": "agro", "79": "services",
           "80": "services", "85": "medical", "90": "household", "92": "events", "98": "services"}


def cat_of_cpv(cpv):
    return CPV_CAT.get((cpv or "")[:2], "other")


def cats_of_lot(L):
    if L.get("cpv"): return [cat_of_cpv(L["cpv"])]
    from categories import categorize
    return categorize(L.get("name", ""))


def get(url):
    for i in range(5):
        try:
            r = S.get(url, timeout=60)
            if r.status_code < 500: r.raise_for_status(); return r.text
        except requests.RequestException:
            if i == 4: raise
        time.sleep(2 + 3 * i)
    raise RuntimeError(url)


def text(x): return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", x or ""))).strip()
def num(x):
    m = re.search(r"[\d.]+", (x or "").replace(",", "")); return round(float(m.group(0))) if m else None


# ---------- listing ----------
def listing(page):
    s = get(f"{BASE}/tender/by_id/2/start/{page}/")
    return [dict(tid=int(r[0]), code=text(r[1]), title=text(r[2]), status=text(r[4]), end=text(r[5])[:10])
            for r in re.findall(r"<tr><td>(\d+)</td><td>(.*?)</td><td>(.*?)</td><td>(\d+)</td><td>(.*?)</td><td>(.*?)</td>", s, re.S)]


# ---------- detail ----------
def field(t, label):
    m = re.search(re.escape(label) + r"\s*\n+\s*([^\n]+)", t)
    return m.group(1).strip() if m else ""


def spec_names(href):
    """{lot: short item description} from a bidder's specification PDF (needs pdftotext)."""
    import subprocess
    try:
        r = S.get(href, timeout=60)
        if r.status_code != 200 or not r.content.startswith(b"%PDF"): return {}
        txt = subprocess.run(["pdftotext", "-layout", "-", "-"], input=r.content, capture_output=True, timeout=60).stdout.decode("utf8", "ignore")
    except Exception:
        return {}
    txt = txt.split("ПОЛНОЕ ОПИСАНИЕ")[0]
    out = {}
    for m in re.finditer(r"^\s{0,8}(\d{1,3})\s{2,}(.+)$", txt, re.M):
        cols = [c.strip() for c in re.split(r"\s{2,}", m.group(2)) if c.strip()]
        if not cols: continue
        desc = cols[-1] if len(cols) >= 3 else cols[0]
        desc = re.split(r"[.։:]|\sհետևյալ|\s\(|,", desc)[0].strip()[:70]
        if len(desc) >= 3 and m.group(1) not in out:
            out[m.group(1)] = desc
    return out


def detail(tid):
    from bs4 import BeautifulSoup
    s = get(f"{BASE}/tender_details/by_title/2/tid/{tid}/")
    t = re.sub(r"<script.*?</script>|<style.*?</style>", "", s, flags=re.S)
    t = html.unescape(re.sub(r"\n\s*\n+", "\n", re.sub(r"<[^>]+>", "\n", t)))
    head = dict(code=field(t, "Ծածկագիր"), title=field(t, "Վերնագիր"), buyer=field(t, "Գնորդ"), ptype=field(t, "Գնման տեսակ"),
                auction=field(t, "Հակադարձ աճուրդ")[:10] or field(t, "Հայտերի ընդունման վերջնաժամկետ")[:10])
    soup = BeautifulSoup(s, "html.parser")
    bids, names = {}, {}
    for h3 in soup.find_all("h3"):
        tb = h3.find_next_sibling("table")
        if not tb: continue
        if "Գնառաջարկներ" in h3.get_text():
            for tr in tb.find_all("tr", recursive=False) + (tb.tbody.find_all("tr", recursive=False) if tb.tbody else []):
                c = tr.find_all("td", recursive=False)
                if len(c) < 11 or not c[0].get_text(strip=True).isdigit(): continue
                a = c[2].find("a")
                name = (a.get_text(" ", strip=True) if a and "dms/" not in (a.get("href") or "") else c[2].get_text(" ", strip=True))
                name = re.sub(r"\s*Ապրանքի ամբողջական նկարագիր\s*$", "", name).strip()
                sp = c[2].find("a", href=re.compile(r"dms/specification/bid_id/\d+"))
                bids.setdefault(c[0].get_text(strip=True), []).append(dict(
                    rank=int(c[1].get_text(strip=True) or 0), name=name, est=num(c[3].get_text()), first=num(c[6].get_text()),
                    last=num(c[9].get_text()), st=c[10].get_text(" ", strip=True), spec=sp["href"] if sp else ""))
        elif h3.get_text(strip=True) == "Աճուրդ":
            body = tb.tbody or tb
            for tr in body.find_all("tr", recursive=False):
                c = tr.find_all("td", recursive=False)
                if len(c) >= 3 and c[0].get_text(strip=True).isdigit():
                    names[c[0].get_text(strip=True)] = (c[1].get_text(strip=True).split("/")[0], c[2].get_text(" ", strip=True))
    title = re.sub(r"\s+", " ", head["title"])[:160]
    for lot in [l for l in bids if l not in names][:25]:  # lots without a reverse auction: name from a bidder's specification
        for b in sorted(bids[lot], key=lambda b: b["rank"] or 99):
            if not b["spec"]: continue
            nm = spec_names(b["spec"]).get(lot)
            if nm: names[lot] = ("", nm); break
    out = []
    for lot, bs in sorted(bids.items(), key=lambda x: int(x[0])):
        bs = sorted(bs, key=lambda b: b["rank"] or 99)
        ok = [b for b in bs if not re.search(r"մերժ|չի\s+համապատ|հրաժար", b["st"], re.I)] or bs
        w = ok[0]
        cpv, name = names.get(lot, ("", f"{title} (չափաբաժին {lot})" if len(bids) > 1 else title))
        out.append(dict(tid=tid, code=head["code"], buyer=head["buyer"], d=head["auction"], lot=lot, cpv=cpv, name=name,
                        est=bs[0]["est"], n=len(bs), win=w["name"], wp=w["last"],
                        bids=[[b["name"], b["first"], b["last"]] for b in bs[:6]]))
    return head, out


# ---------- storage ----------
def load_state():
    p = os.path.join(DATA, "state.json")
    return set(json.load(open(p))) if os.path.exists(p) else set()


def save(state, lots):
    os.makedirs(DATA, exist_ok=True)
    by_year = {}
    for L in lots: by_year.setdefault((L["d"] or "0000")[:4], []).append(L)
    for y, ls in by_year.items():
        with open(os.path.join(DATA, f"lots-{y}.jsonl"), "a", encoding="utf8") as f:
            for L in ls: f.write(json.dumps(L, ensure_ascii=False, separators=(",", ":")) + "\n")
    json.dump(sorted(state), open(os.path.join(DATA, "state.json"), "w"))


def all_lots():
    out = []
    if not os.path.isdir(DATA): return out
    for fn in sorted(os.listdir(DATA)):
        if fn.startswith("lots-") and fn.endswith(".jsonl"):
            out += [json.loads(l) for l in open(os.path.join(DATA, fn), encoding="utf8") if l.strip()]
    return out


def scan(pages):
    state = load_state(); todo = []
    for p in pages:
        try: rows = listing(p)
        except Exception as e: print("listing", p, e, file=sys.stderr); continue
        for r in rows:
            if r["tid"] in state: continue
            if r["status"] == FINISHED: todo.append(r["tid"])
            elif r["status"] in FINAL: state.add(r["tid"])  # failed / cancelled: nothing to store
        time.sleep(0.5)
    print(f"{len(todo)} finished auctions to fetch", file=sys.stderr)
    got = []

    def one(tid):
        try: return tid, detail(tid)[1]
        except Exception as e: print("detail", tid, e, file=sys.stderr); return tid, None

    with ThreadPoolExecutor(3) as ex:
        for k, (tid, lots) in enumerate(ex.map(one, todo), 1):
            if lots is None: continue
            got += lots; state.add(tid)
            if k % 50 == 0:
                save(state, got); got = []; print(k, "done", file=sys.stderr)
    save(state, got)
    print("stored", len(state), "tenders", file=sys.stderr)


# ---------- matching (used by notify.py) ----------
STOP = set("և ու կամ համար ձեռքբերում գնում ապրանքներ ապրանքի ծառայություններ ծառայության կարիքների".split())
def stems(s):
    ws = re.findall(r"[\wԱ-և]+", (s or "").lower())
    return {w[:6] for w in ws if len(w) > 2 and w not in STOP and not w.isdigit()}


class PriceIndex:
    def __init__(self, lots=None, years=2):
        lots = lots if lots is not None else all_lots()
        cut = str(dt.date.today().year - years)
        self.lots = [L for L in lots if L.get("wp") and (L.get("d") or "") >= cut and "(չափաբաժին" not in L.get("name", "")]
        self.by_cpv = {}
        for L in self.lots: self.by_cpv.setdefault(L["cpv"], []).append(L)

    def similar(self, name, cpvs=(), k=3):
        st = stems(name)
        if not st: return []
        pool = [L for c in cpvs for L in self.by_cpv.get(c, [])] or self.lots
        scored = []
        for L in pool:
            ls = stems(L["name"])
            if not ls: continue
            j = len(st & ls) / len(st | ls)
            if j >= 0.5 or (L["cpv"] in cpvs and j >= 0.34):
                scored.append((j, L["d"], L))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        seen, out = set(), []
        for _, _, L in scored:
            key = (L["buyer"], L["name"])
            if key in seen: continue
            seen.add(key); out.append(L)
            if len(out) == k: break
        return out


# ---------- publish ----------
def norm_title(s):
    return " ".join(sorted(stems(s)))


def publish():
    lots = all_lots()
    os.makedirs(os.path.join(PUB, "prices"), exist_ok=True)
    cut = str(dt.date.today().year - 2)
    shards = {}
    for L in lots:
        if not L.get("wp") or (L.get("d") or "") < cut: continue
        row = [L["name"][:90], L["cpv"], L["buyer"][:80], L["d"], L["win"][:60], L["wp"], L["n"], L["est"], L["tid"]]
        for c in cats_of_lot(L): shards.setdefault(c, []).append(row)
    for c, rows in shards.items():
        rows.sort(key=lambda r: r[3], reverse=True)
        json.dump({"cols": ["name", "cpv", "buyer", "date", "winner", "price", "bids", "est", "tid"], "rows": rows},
                  open(os.path.join(PUB, "prices", f"{c}.json"), "w", encoding="utf8"), ensure_ascii=False, separators=(",", ":"))
    json.dump(soon(lots), open(os.path.join(PUB, "soon.json"), "w", encoding="utf8"), ensure_ascii=False, separators=(",", ":"))
    print("published", {c: len(r) for c, r in shards.items()}, file=sys.stderr)
    publish_suppliers(lots)
    publish_buyers(lots)


# ---------- buyer profile ----------
BUY_SHARDS = 32


def publish_buyers(lots, min_lots=2):
    """site/data/buy/index.json: [id, name, lots, last]; site/data/buy/<00..31>.json: {id: profile} with how many bidders
    the buyer usually gets, how far below the estimate it buys, who wins its auctions and its latest lots."""
    from collections import Counter, defaultdict
    from statistics import median
    B = defaultdict(lambda: {"names": Counter(), "lots": [], "seen": set()})
    for L in lots:
        k = buy_key(L.get("buyer"))
        if not k or not L.get("d"): continue
        b = B[k]
        if (L["tid"], L.get("lot")) in b["seen"]: continue
        b["seen"].add((L["tid"], L.get("lot"))); b["names"][L["buyer"].strip()] += 1; b["lots"].append(L)
    out_dir = os.path.join(PUB, "buy"); os.makedirs(out_dir, exist_ok=True)
    index, shards = [], defaultdict(dict)
    for k, b in B.items():
        ls = b["lots"]
        if len(ls) < min_lots: continue
        name = b["names"].most_common(1)[0][0]; i = buy_id(name)
        done = [L for L in ls if L.get("win") and won_ok(L)]
        ns = [L.get("n") or len(L.get("bids") or []) for L in ls if (L.get("n") or L.get("bids"))]
        disc = [1 - L["wp"] / L["est"] for L in done if L.get("est") and 0.3 <= L["wp"] / L["est"] <= 1.2]
        wins, wname = Counter(), {}
        for L in done:
            wk = sup_key(L["win"])
            if wk: wins[wk] += 1; wname.setdefault(wk, L["win"].strip())
        cats = Counter(c for L in ls for c in cats_of_lot(L) if c != "other")
        last = max(L["d"] for L in ls)
        index.append([i, name, len(ls), last])
        recent = sorted(ls, key=lambda L: L["d"], reverse=True)[:40]
        shards[int(i, 16) % BUY_SHARDS][i] = {
            "n": name, "lots": len(ls), "first": min(L["d"] for L in ls), "last": last,
            "est": sum(L.get("est") or 0 for L in ls), "won": sum(L["wp"] for L in done),
            "bids": round(median(ns), 1) if ns else None, "one": round(sum(1 for x in ns if x <= 1) / len(ns), 3) if ns else None,
            "disc": round(median(disc), 3) if len(disc) >= 3 else None, "nw": len(wins),
            "top": [[sup_id(w), wname[w][:60], n] for w, n in wins.most_common(10)],
            "cats": [[c, n] for c, n in cats.most_common(5)],
            "recent": [[L["tid"], L["d"], L.get("name", "")[:80], L.get("est") or 0, (L.get("win") or "")[:50], L.get("wp") or 0,
                        L.get("n") or len(L.get("bids") or []), sup_id(sup_key(L["win"])) if L.get("win") and sup_key(L["win"]) else ""] for L in recent]}
    index.sort(key=lambda r: -r[2])
    dump = lambda o, fn: json.dump(o, open(os.path.join(out_dir, fn), "w", encoding="utf8"), ensure_ascii=False, separators=(",", ":"))
    dump({"made": str(dt.date.today()), "rows": index}, "index.json")
    for n in range(BUY_SHARDS): dump(shards.get(n, {}), f"{n:02d}.json")
    print("buyers", len(index), file=sys.stderr)


# ---------- supplier history ----------
_LEGAL = re.compile(r"\b(?:ՍՊԸ|ՓԲԸ|ԲԲԸ|ԲԸ|ՀՁ|ԱՁ|LLC|CJSC)\b")
SUP_SHARDS = 64


def sup_key(name):
    """Normalized bidder name: case, quotes, spaces and legal form do not matter."""
    s = (name or "").upper().replace("Ա/Ձ", " ").replace("Ա.Ձ.", " ")
    return re.sub(r"[^\w]", "", _LEGAL.sub(" ", s))


def sup_id(key):
    import hashlib
    return hashlib.sha1(key.encode()).hexdigest()[:10]


def buy_key(name):
    return re.sub(r"[^\w]", "", (name or "").upper())


def buy_id(name):
    import hashlib
    return hashlib.sha1(("b:" + buy_key(name)).encode()).hexdigest()[:10]


def won_ok(L):
    """Winning price is plausible (some source rows have a broken price)."""
    wp, est = L.get("wp") or 0, L.get("est") or 0
    return wp > 0 and ((est and wp <= 1.5 * est) or (not est and wp <= 2e8))


def publish_suppliers(lots, min_bids=3):
    """site/data/sup/index.json: [id, name, bids, wins, last] for the search box;
    site/data/sup/<00..63>.json: {id: details} with buyers, rivals and recent lots."""
    from collections import Counter, defaultdict
    A = defaultdict(lambda: {"names": Counter(), "bids": 0, "wins": 0, "won": 0, "buyers": Counter(), "bwins": Counter(),
                             "cats": Counter(), "met": Counter(), "beat": Counter(), "lost": Counter(), "lots": [], "first": "", "last": ""})
    for L in lots:
        bids = [b for b in (L.get("bids") or []) if b and b[0]]
        if not bids: continue
        keys = []
        for b in bids:
            k = sup_key(b[0])
            if k and k not in keys: keys.append(k)
        wk = sup_key(L.get("win") or "")
        cats = [c for c in cats_of_lot(L) if c != "other"]
        d = L.get("d") or ""
        for b in bids:
            k = sup_key(b[0])
            if not k: continue
            a = A[k]
            if any(x[0] == L["tid"] and x[1] == L.get("lot") for x in a["lots"][-3:]): continue   # same lot twice
            a["names"][b[0].strip()] += 1; a["bids"] += 1; a["buyers"][L["buyer"]] += 1
            for c in cats: a["cats"][c] += 1
            win = k == wk
            if win:
                a["wins"] += 1; a["bwins"][L["buyer"]] += 1
                if won_ok(L): a["won"] += L["wp"]
            for o in keys:
                if o == k: continue
                a["met"][o] += 1
                if win: a["beat"][o] += 1
                elif o == wk: a["lost"][o] += 1
            price = b[2] if len(b) > 2 and b[2] else (b[1] if len(b) > 1 else 0)
            a["lots"].append((L["tid"], L.get("lot"), d, L.get("name", "")[:80], L["buyer"][:70], L.get("est") or 0, price or 0,
                              (L.get("win") or "")[:50], L.get("wp") or 0, L.get("n") or len(bids), 1 if win else 0))
            if not a["first"] or d < a["first"]: a["first"] = d
            if d > a["last"]: a["last"] = d
    keep = {k: a for k, a in A.items() if a["bids"] >= min_bids}
    name = {k: a["names"].most_common(1)[0][0] for k, a in keep.items()}
    out_dir = os.path.join(PUB, "sup"); os.makedirs(out_dir, exist_ok=True)
    index, shards = [], defaultdict(dict)
    for k, a in keep.items():
        i = sup_id(k)
        index.append([i, name[k], a["bids"], a["wins"], a["last"]])
        rivals = [[sup_id(o), name[o], n, a["beat"][o], a["lost"][o]] for o, n in a["met"].most_common(40) if o in keep][:12]
        recent = sorted(a["lots"], key=lambda x: x[2], reverse=True)[:40]
        shards[int(i, 16) % SUP_SHARDS][i] = {
            "n": name[k], "aka": [x for x, _ in a["names"].most_common(4)][1:], "bids": a["bids"], "wins": a["wins"], "won": a["won"],
            "first": a["first"], "last": a["last"], "nb": len(a["buyers"]), "cats": [[c, n] for c, n in a["cats"].most_common(5)],
            "buyers": [[b, n, a["bwins"][b], buy_id(b)] for b, n in a["buyers"].most_common(10)],
            "rivals": rivals,
            "lots": [[t, d, nm, by, est, p, w, wp, n, won] for t, _, d, nm, by, est, p, w, wp, n, won in recent]}
    index.sort(key=lambda r: -r[2])
    dump = lambda o, fn: json.dump(o, open(os.path.join(out_dir, fn), "w", encoding="utf8"), ensure_ascii=False, separators=(",", ":"))
    dump({"made": str(dt.date.today()), "from": min((a["first"] for a in keep.values()), default=""), "rows": index}, "index.json")
    for n in range(SUP_SHARDS): dump(shards.get(n, {}), f"{n:02d}.json")
    print("suppliers", len(index), file=sys.stderr)


def soon(lots, ahead=45):
    """Purchases a buyer made about a year ago that are not repeated yet and are due within `ahead` days."""
    today = dt.date.today()
    hist = {}
    for L in lots:
        if not L.get("d"): continue
        key = (L["buyer"], L["cpv"] or norm_title(L["name"]))
        hist.setdefault(key, []).append(L)
    out = []
    for key, ls in hist.items():
        ds = sorted({dt.date.fromisoformat(L["d"]) for L in ls})
        last = ds[-1]
        if (today - last).days < 300: continue           # already bought this year
        due = last + dt.timedelta(days=365)
        if not (today - dt.timedelta(days=7) <= due <= today + dt.timedelta(days=ahead)): continue
        L = max((x for x in ls if x["d"] == str(last)), key=lambda x: x.get("wp") or 0)
        out.append(dict(buyer=L["buyer"], name=L["name"], cpv=L["cpv"], cats=cats_of_lot(L), last=str(last),
                        due=str(due), price=L.get("wp"), win=L.get("win"), years=len({d.year for d in ds}), tid=L["tid"]))
    out.sort(key=lambda x: x["due"])
    return {"made": str(today), "items": out}


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "update"
    if cmd == "update": scan(range(1, int(sys.argv[2] if len(sys.argv) > 2 else 40) + 1))
    elif cmd == "backfill": scan(range(int(sys.argv[2]), int(sys.argv[3]) + 1))
    elif cmd == "publish": publish()
    elif cmd == "detail": print(json.dumps(detail(int(sys.argv[2])), ensure_ascii=False, indent=1))
