#!/usr/bin/env python3
"""One-off probe: how do the three sources show amendments, clarifications and results? Prints structure only."""
import re, sys, json, html
sys.argv = [sys.argv[0], "2026-01-01", "/tmp/probe"]
import fetch_tenders as F
from bs4 import BeautifulSoup

def show(title, s, n=2500):
    print("\n=====", title, "=====\n" + re.sub(r"\n\s*\n+", "\n", s)[:n])

try:
    soup = BeautifulSoup(F.get("https://gnumner.minfin.am/hy/").text, "html.parser")
    links = sorted({(F.norm(a.get_text())[:70], a["href"]) for a in soup.select("a[href*='/hy/page/']")}, key=lambda x: x[1])
    show("gnumner menu", "\n".join(f"{t} => {h}" for t, h in links), 6000)
except Exception as e:
    print("gnumner home failed", e)

for slug in ["gnanshman_harcman_haytararutyun_ev_hraver"]:
    try:
        soup = BeautifulSoup(F.get(f"https://gnumner.minfin.am/hy/page/{slug}/").text, "html.parser")
        show(f"{slug} first entries html", "\n---\n".join(str(t)[:700] for t in soup.select("div.tender")[:3]), 3000)
    except Exception as e:
        print(slug, "failed", e)

days = json.load(open("../data/days.json"))["days"]
ar = [t for d in days for t in d["tenders"] if "armeps.am/epps" in (t.get("url") or "")][:3]
for t in ar:
    try:
        rid = re.search(r"resourceId=(\d+)", t["url"]).group(1)
        h = F.get(f"https://armeps.am/epps/cft/listContractDocuments.do?resourceId={rid}").text
        soup = BeautifulSoup(h, "html.parser")
        rows = [" | ".join(F.norm(td.get_text()) for td in tr.select("td"))[:220] for tr in soup.select("tr")]
        show(f"ARMEPS docs {t['code']} (pub {t.get('pub')})", "\n".join(rows), 2500)
        h2 = F.get(f"https://armeps.am/epps/cft/prepareViewCfTWS.do?resourceId={rid}").text
        tx = BeautifulSoup(h2, "html.parser").get_text("\n")
        for kw in ["Փոփոխ", "Պարզաբան", "Հարց", "Amend", "Clarif", "Deadline", "վերջնաժամկետ", "Status", "Կարգավիճակ"]:
            for m in list(re.finditer(kw, tx))[:2]:
                print(f"  [{kw}] ...{F.norm(tx[max(0, m.start()-120):m.start()+200])}...")
    except Exception as e:
        print("armeps failed", t.get("code"), e)

ea = [t for d in days for t in d["tenders"] if "eauction" in (t.get("url") or "")]
for t in ea[:2] + ea[-1:]:
    try:
        h = F.get(t["url"]).text
        soup = BeautifulSoup(h, "html.parser")
        tx = soup.get_text("\n")
        show(f"eAuction {t['code']} (pub {t.get('pub')})", tx, 3500)
        print("  links:", [a.get("href")[:120] for a in soup.select("a[href]") if re.search(r"document|download|file|tab", a.get("href", ""))][:20])
    except Exception as e:
        print("eauction failed", t.get("code"), e)
