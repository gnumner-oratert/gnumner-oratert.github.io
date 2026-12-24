#!/usr/bin/env python3
"""Pipeline state kept off GitHub.

data/days.json (every notice of the last 30 days with the AI results: summary, traps, requirements, prices, translations)
is what subscribers pay for, so it no longer lives in the public repository. It is kept in a private Supabase Storage
bucket; the repository only gets data/public.json (code, subject, buyer, deadline, industry, flagged yes/no), which is
what the public pages on gnumnerai.am/gnumner/ need.

  python3 scripts/state.py get      before the run: storage -> data/days.json
  python3 scripts/state.py put      after the run:  data/days.json -> storage (the previous copy is kept as days.prev.json)
  python3 scripts/state.py public   data/days.json -> data/public.json
  python3 scripts/state.py seed     first switch only: upload the repository's own data/days.json
  python3 scripts/state.py check    download and print what is stored (nothing is written)

Safety rules, so the alerts always go out and the stored history is never lost:
  * get retries, then falls back to the backup copy; if storage cannot be reached at all the run still goes on
    (the AI results are then computed again) and a marker file tells put not to overwrite the stored history.
  * put always merges with what is stored (by date, this run's days win) before uploading, so a partial local
    file can never shrink the history; with the marker set it uploads only if storage is reachable again.
Env: SUPABASE_URL, SUPABASE_SERVICE_KEY.
"""
import json, os, sys, time

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
DAYS = os.path.join(DATA, "days.json")
PUBLIC = os.path.join(DATA, "public.json")
MARK = os.path.join(DATA, ".state_unreachable")
BUCKET, MAIN, PREV = "pipeline", "days.json", "days.prev.json"
KEEP = 30

SB = (os.environ.get("SUPABASE_URL") or "").rstrip("/")
KEY = os.environ.get("SUPABASE_SERVICE_KEY") or ""
H = {"Authorization": f"Bearer {KEY}", "apikey": KEY}


class Missing(Exception):
    """The object (or the bucket) does not exist yet."""


def is_missing(r):
    """Supabase Storage's own "Object not found" / "Bucket not found" answer (not a proxy error page)."""
    if r.status_code not in (400, 404): return False
    try: j = r.json()
    except ValueError: return False
    t = f"{j.get('error', '')} {j.get('message', '')}".lower() if isinstance(j, dict) else ""
    return "not found" in t or "not_found" in t


def valid(d):
    return isinstance(d, dict) and isinstance(d.get("days"), list) and all(isinstance(x, dict) and "date" in x and "tenders" in x for x in d["days"])


def download(name, tries=5):
    """Stored JSON, Missing if it was never stored, or raises after the retries if storage cannot be reached."""
    last = None
    for i in range(tries):
        try:
            r = requests.get(f"{SB}/storage/v1/object/{BUCKET}/{name}", headers=H, timeout=120)
            if is_missing(r): raise Missing(name)
            r.raise_for_status()
            d = r.json()
            if not valid(d): raise ValueError(f"{name}: unexpected content")
            return d
        except Missing:
            raise
        except Exception as ex:
            last = ex
            print(f"state: download {name} attempt {i + 1} failed: {ex}", file=sys.stderr)
            time.sleep(min(60, 5 * 2 ** i))
    raise RuntimeError(f"storage unreachable: {last}")


def upload(name, body):
    for i in range(5):
        try:
            r = requests.post(f"{SB}/storage/v1/object/{BUCKET}/{name}", data=body, timeout=180,
                              headers={**H, "Content-Type": "application/json", "x-upsert": "true", "cache-control": "no-cache"})
            if is_missing(r) and "bucket" in r.text.lower():
                b = requests.post(f"{SB}/storage/v1/bucket", headers=H, timeout=60, json={"id": BUCKET, "name": BUCKET, "public": False})
                print("state: bucket created" if b.status_code < 300 else f"state: bucket create: {b.status_code} {b.text[:200]}")
                continue
            r.raise_for_status()
            return
        except Exception as ex:
            print(f"state: upload {name} attempt {i + 1} failed: {ex}", file=sys.stderr)
            time.sleep(min(60, 5 * 2 ** i))
    raise RuntimeError(f"upload of {name} failed")


def summary(d):
    days = d["days"]
    return f"{len(days)} days, {sum(len(x['tenders']) for x in days)} notices, last {days[-1]['date'] if days else '-'}"


def merge(local, stored):
    """Union by date; this run's version of a day wins; newest KEEP days."""
    by = {x["date"]: x for x in stored["days"]}
    by.update({x["date"]: x for x in local["days"]})
    return {**stored, **local, "days": sorted(by.values(), key=lambda x: x["date"])[-KEEP:]}


def load_local():
    if not os.path.exists(DAYS): return None
    try:
        d = json.load(open(DAYS, encoding="utf8"))
        return d if valid(d) else None
    except ValueError:
        return None


def save_local(d):
    os.makedirs(DATA, exist_ok=True)
    json.dump(d, open(DAYS, "w", encoding="utf8"), ensure_ascii=False)


def get():
    if os.path.exists(MARK): os.remove(MARK)
    for name in (MAIN, PREV):
        try:
            d = download(name)
            save_local(d)
            print(f"state: got {name} from storage: {summary(d)}")
            return 0
        except Missing:
            print(f"state: {name} not in storage yet")
        except RuntimeError as ex:
            print(f"state: {name}: {ex}", file=sys.stderr)
    local = load_local()
    try:
        download(MAIN, tries=1)
    except Missing:
        # never stored: the first switch; the checked-out copy (if any) is the history and put will store it
        print("state: first run - using the repository copy" if local else "state: first run - starting empty")
        if not local: save_local({"days": []})
        return 0
    except RuntimeError:
        pass
    # storage exists but cannot be read right now: go on (alerts must still go out), but never overwrite the history
    open(MARK, "w").write(time.strftime("%F %T"))
    if not local: save_local({"days": []})
    print("::warning::state: storage unreachable - this run computes the AI results again and will not overwrite the stored history")
    return 0


def put():
    local = load_local()
    if not local:
        print("::warning::state: no data/days.json to store"); return 1
    stored = None
    try:
        stored = download(MAIN, tries=3 if os.path.exists(MARK) else 5)
    except Missing:
        try:
            stored = download(PREV, tries=2)      # main copy gone but the backup is there: merge with the backup
            print("state: main copy missing, merging with the backup")
        except Missing:
            stored = None
        except RuntimeError as ex:
            print(f"::warning::state: storage unreachable, not stored this time ({ex})"); return 1
    except RuntimeError as ex:
        print(f"::warning::state: storage unreachable, not stored this time ({ex})"); return 1
    if stored is None and (os.path.exists(MARK) or len(local["days"]) < 3):
        print("::warning::state: nothing stored yet and this run's file is too small to be the history - not stored"); return 1
    if stored is not None:
        upload(PREV, json.dumps(stored, ensure_ascii=False).encode())
        local = merge(local, stored)
        save_local(local)
    upload(MAIN, json.dumps(local, ensure_ascii=False).encode())
    if os.path.exists(MARK): os.remove(MARK)
    print(f"state: stored {summary(local)}" + (" (merged with the stored history)" if stored is not None else " (first copy)"))
    return 0


def public():
    """Only what is public anyway: code, subject, buyer, deadline, industry, flagged yes/no (+ date, procedure, and the
    official link when a notice has no code, so the public pages can tell notices apart)."""
    local = load_local() or {"days": []}
    out = {"about": "Public list for gnumnerai.am/gnumner/. AI summaries and analysis are for subscribers.", "days": []}
    for d in local["days"]:
        ts = []
        for t in d["tenders"]:
            r = {"kind": t.get("kind", ""), "code": t.get("code", ""), "subj": t.get("subj", ""), "cust": t.get("cust", ""),
                 "dl": t.get("dl", ""), "cats": t.get("cats") or ["other"], "v": "risk" if t.get("v") == "risk" else ""}
            if "reg" in t: r["reg"] = t["reg"]   # region key, "" = not clear (no key: notice processed before regions existed)
            if not r["code"] and t.get("url"): r["url"] = t["url"]
            ts.append(r)
        out["days"].append({"date": d["date"], "tenders": ts})
    os.makedirs(DATA, exist_ok=True)
    json.dump(out, open(PUBLIC, "w", encoding="utf8"), ensure_ascii=False, separators=(",", ":"))
    print(f"state: public.json {sum(len(x['tenders']) for x in out['days'])} notices in {len(out['days'])} days")
    return 0


def seed():
    local = load_local()
    if not local or not local["days"]:
        print("state: nothing to seed"); return 1
    try:
        stored = download(MAIN, tries=2)
        print(f"state: storage already has {summary(stored)}; merging")
        local = merge(local, stored)
    except Missing:
        pass
    upload(MAIN, json.dumps(local, ensure_ascii=False).encode())
    upload(PREV, json.dumps(local, ensure_ascii=False).encode())
    print(f"state: seeded {summary(local)}")
    return 0


def check():
    for name in (MAIN, PREV):
        try: print(f"state: {name}: {summary(download(name, tries=2))}")
        except Missing: print(f"state: {name}: not stored")
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd != "public" and (not SB or not KEY):
        sys.exit("state: SUPABASE_URL / SUPABASE_SERVICE_KEY missing")
    fn = {"get": get, "put": put, "public": public, "seed": seed, "check": check}.get(cmd)
    if not fn: sys.exit(__doc__)
    sys.exit(fn())
