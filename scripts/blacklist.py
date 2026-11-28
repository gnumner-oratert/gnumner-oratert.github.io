#!/usr/bin/env python3
"""Procurement blacklist (սև ցուցակ) and persons affiliated with listed participants, from gnumner.minfin.am.

Usage: python3 blacklist.py
Writes site/data/blacklist.json:
  {"updated": "...", "src": {...}, "list": [{n, tin, from, until, buyer, code, item}], "aff": [{n, tin, of, of_tin}]}
Only entries whose restriction is in force (or ended less than 180 days ago) are kept in "list".
"""
import datetime as dt, io, json, os, re, sys
from urllib.parse import quote
import openpyxl

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "site", "data", "blacklist.json")
sys.argv = [sys.argv[0], "2000-01-01", "/tmp/_bl"]          # fetch_tenders reads argv at import
import importlib.util
_spec = importlib.util.spec_from_file_location("ft", os.path.join(HERE, "fetch_tenders.py"))
ft = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(ft)   # reuse its session + certificate fix

BL_PAGE = "https://gnumner.minfin.am/hy/page/sev_cucak/"
AFF_PAGE = "https://gnumner.minfin.am/hy/page/auction_hy/"
DATE = re.compile(r"(\d{2})\.(\d{2})\.(\d{4})")


def latest_file(page, pattern):
    html = ft.get(page).text
    best = None
    for h in set(re.findall(r'href="([^"]+\.xlsx)"', html)):
        m = DATE.search(h)
        if not m or not re.search(pattern, h): continue
        d = dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        if best is None or d > best[0]: best = (d, h)
    if not best: raise RuntimeError("no file on " + page)
    u = best[1] if best[1].startswith("http") else "https://gnumner.minfin.am" + best[1]
    base, name = u.rsplit("/", 1)
    return best[0], u, ft.get(base + "/" + quote(name)).content


def clean(s): return re.sub(r"\s+", " ", str(s or "")).strip()
def tin_of(s):
    m = re.search(r"\b(\d{8})\b", str(s or "")); return m.group(1) if m else ""
def iso(s):
    m = DATE.search(str(s or "")); return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else ""


def parse_blacklist(b):
    ws = openpyxl.load_workbook(io.BytesIO(b), read_only=True, data_only=True).worksheets[0]
    keep_from = str(dt.date.today() - dt.timedelta(days=180))
    out = []
    for r in ws.iter_rows(values_only=True):
        if not r or not str(r[0] or "").strip().isdigit() or len(r) < 6: continue
        cells = [clean(c) for c in r]
        dates = [iso(c) for c in cells[3:] if iso(c)]
        if len(dates) < 2: continue
        start, until = dates[-2], dates[-1]
        if until < keep_from: continue
        name = re.sub(r"\(?\s*ՀՎՀՀ\s*\d{8}\s*\)?", "", cells[1]).strip(" ,")
        rich = len([c for c in cells if c]) >= 9          # newer rows carry buyer, procedure code, item
        out.append(dict(n=name, tin=tin_of(cells[1]), **{"from": start}, until=until,
                        buyer=cells[4] if rich else "", code=cells[5] if rich else "", item=cells[8] if rich else ""))
    return out


def parse_affiliated(b):
    ws = openpyxl.load_workbook(io.BytesIO(b), read_only=True, data_only=True).worksheets[0]
    out, parent = [], None
    for r in ws.iter_rows(values_only=True):
        cells = [clean(c) for c in (r or [])] + [""] * 4
        if cells[0] and tin_of(cells[1]):
            parent = (cells[0], tin_of(cells[1]))
        if parent and cells[2] and tin_of(cells[3]):
            out.append(dict(n=cells[2], tin=tin_of(cells[3]), of=parent[0], of_tin=parent[1]))
    return out


def main():
    d1, u1, b1 = latest_file(BL_PAGE, r"arm\.xlsx$")
    d2, u2, b2 = latest_file(AFF_PAGE, r"/\d\d\.\d\d\.\d{4}\.xlsx$")
    data = dict(updated=str(dt.date.today()), src=dict(list=u1, list_date=str(d1), aff=u2, aff_date=str(d2)),
                list=parse_blacklist(b1), aff=parse_affiliated(b2))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(data, open(OUT, "w", encoding="utf8"), ensure_ascii=False, separators=(",", ":"))
    today = str(dt.date.today())
    print("blacklist:", sum(1 for x in data["list"] if x["until"] >= today), "in force,", len(data["aff"]), "affiliated")


if __name__ == "__main__":
    main()
