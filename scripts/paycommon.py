"""Payment details shared by the reminder and "I have paid" scripts.

The payee, prices and launch prices are read from the site's own config.js, so they are kept in one place.
The package names and the transfer reference match app.js (pkgName / payPurpose) on the site.
"""
import re
import requests

# same defaults as app.js (config.js may override some of them)
PRICE_DEFAULTS = {"month": 6900, "year": 59000, "consult": 24900, "watch": 3000, "watch_org": 9900, "watch_y": 25500,
                  "watch_org_y": 84900, "consult_y": 212900, "consult_pro": 49800, "consult_pro_y": 425900, "acc": 4900, "acc_y": 49000}
LAUNCH_DEFAULTS = {"month": 4900, "year": 39000, "consult": 19900, "watch": 2000, "watch_org": 6900, "watch_y": 15900,
                   "watch_org_y": 54900, "consult_y": 158900, "consult_pro": 39800, "consult_pro_y": 317900, "acc": 3900, "acc_y": 39000}
_cfg = None


def _block(text, name):
    m = re.search(name + r"\s*:\s*\{([^}]*)\}", text)
    return m.group(1) if m else ""


def config(site):
    """{'payee': {...}, 'prices': {...}, 'launch': {...}} from SITE/config.js; empty parts when it can't be read."""
    global _cfg
    if _cfg is not None: return _cfg
    _cfg = {"payee": {}, "prices": dict(PRICE_DEFAULTS), "launch": dict(LAUNCH_DEFAULTS)}
    try:
        r = requests.get(f"{site}/config.js", timeout=20); r.raise_for_status(); t = r.text
        payee = {k: v for k, v in re.findall(r'(\w+)\s*:\s*"([^"]*)"', _block(t, "PAYEE"))}
        if payee and not any("ԼՐԱՑՆԵԼ" in v for v in payee.values()): _cfg["payee"] = payee
        for key, part in (("prices", "PRICES"), ("launch", "LAUNCH_PRICES")):
            _cfg[key].update({k: int(v) for k, v in re.findall(r"(\w+)\s*:\s*(\d+)", _block(t, r"\b" + part))})
    except Exception as ex:
        print("paycommon: config.js not read:", ex)
    return _cfg


def is_yearly(p): return p == "year" or (p or "").endswith("_y")


def pkg_name(p):
    p = p or "month"
    if p.startswith("acc"): return "Հաշվապահ"
    if p.startswith("consult_pro"): return "Խորհրդատու PRO"
    if p.startswith("consult"): return "Խորհրդատու"
    if p.startswith("watch_org"): return "Մոնիտորինգ Կազմակերպություն"
    if p.startswith("watch"): return "Մոնիտորինգ Անհատ"
    return "Մատակարար"


def has_launch(s, today):
    return bool(s.get("launch")) and (not s.get("launch_until") or s["launch_until"] >= str(today))


def price_of(s, site, today):
    c = config(site); p = s.get("plan") or "month"
    table = c["launch"] if has_launch(s, today) else c["prices"]
    return table.get(p) or c["prices"]["month"]


def purpose(s):
    """Bank transfer reference, e.g. 'GN-1004, «Մատակարար» ամսական փաթեթ, Սմարթ ՍՊԸ, ՀՎՀՀ 01234567' (max 140 chars)."""
    head = f"{s.get('pay_code') or ''}, «{pkg_name(s.get('plan'))}» {'տարեկան' if is_yearly(s.get('plan')) else 'ամսական'} փաթեթ, "
    if head.startswith(", "): head = head[2:]
    tail = f", ՀՎՀՀ {s['tin']}" if s.get("tin") else ""
    who = ((s.get("company") if s.get("tin") else (s.get("full_name") or s.get("company"))) or s.get("email") or "").strip()
    room = 140 - len(head) - len(tail)
    if len(who) > room: who = who[:max(room - 1, 8)].strip() + "…"
    return head + who + tail


def amd(n): return f"{n:,} դրամ"
