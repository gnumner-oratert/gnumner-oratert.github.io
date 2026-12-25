#!/usr/bin/env python3
"""Check new subscribers' tax IDs (ՀՎՀՀ) against the state register e-register.moj.am.

For every subscriber with tin_status = 'pending':
  ok        the register has a company with this ՀՎՀՀ and its name resembles the one entered
  mismatch  the ՀՎՀՀ exists but the name differs (allowed; shown to the admin)
  notfound  no company with this ՀՎՀՀ (often a sole trader / ԱՁ): alerts continue, the admins see it in the sign-up message
Network errors leave the status 'pending' for the next run.

Environment: SUPABASE_URL, SUPABASE_SERVICE_KEY
Usage: python3 verify_tin.py            (run every 30 minutes by .github/workflows/telegram.yml)
       python3 verify_tin.py 01053569   (check one ՀՎՀՀ, print the result)
"""
import html, os, re, sys, time
import requests

SB = os.environ.get("SUPABASE_URL", "").rstrip("/")
SKEY = os.environ.get("SUPABASE_SERVICE_KEY", "")
REG = "https://e-register.moj.am"
UA = {"User-Agent": "Mozilla/5.0 (TenderIntelligence tax-ID check; once per new subscriber)"}


def get(url):
    for i in range(3):
        try:
            r = requests.get(url, headers=UA, timeout=30)
            if r.status_code == 200:
                return r.text
        except requests.RequestException:
            pass
        time.sleep(3 * (i + 1))
    return None


def lookup(tin):
    """-> ('ok', name) | ('notfound', '') | (None, '') on network error"""
    if not re.fullmatch(r"\d{8}", tin or ""):
        return "notfound", ""
    page = get(f"{REG}/hy/search/companies?query={tin}")
    if page is None:
        return None, ""
    hits = re.findall(r'<a href="(/hy/companies/\d+)">\s*<h4>(.*?)</h4>', page, re.S)
    for href, name in hits[:3]:
        card = get(REG + href)
        if card is None:
            return None, ""
        m = re.search(r"<dt>\s*ՀՎՀՀ\s*</dt>\s*<dd>\s*(\d+)\s*</dd>", card)
        if m and m.group(1) == tin:
            return "ok", html.unescape(re.sub(r"\s+", " ", name)).strip()
        time.sleep(1)
    return "notfound", ""


FORMS = r"\b(ՍՊԸ|ՓԲԸ|ԲԲԸ|ԱԲԸ|ՀԿ|ՊՈԱԿ|ՀՈԱԿ|ՍՊ|ԱՁ|LLC|CJSC|OJSC|ООО|ЗАО|ОАО)\b"


def norm(s):
    s = re.sub(FORMS, " ", (s or "").upper())
    return re.sub(r"[^0-9A-ZА-ЯЁԱ-և]+", "", s)


def similar(a, b):
    a, b = norm(a), norm(b)
    if not a or not b:
        return False
    if a in b or b in a:
        return True
    grams = lambda x: {x[i:i + 3] for i in range(max(1, len(x) - 2))}
    ga, gb = grams(a), grams(b)
    return len(ga & gb) / max(1, min(len(ga), len(gb))) >= 0.5


def main():
    if len(sys.argv) > 1:
        print(lookup(sys.argv[1])); return 0
    if not (SB and SKEY):
        print("verify_tin: secrets not set - skipped"); return 0
    H = {"apikey": SKEY, "Authorization": f"Bearer {SKEY}"}
    rows = requests.get(f"{SB}/rest/v1/subscribers?select=id,tin,company,email,phone,plan,admin_notified&tin_status=eq.pending&limit=40",
                        headers=H, timeout=30).json()
    done, late = 0, []
    for r in rows:
        status, name = lookup(r.get("tin", ""))
        if status is None:
            continue
        if status == "ok" and not similar(name, r.get("company", "")):
            status = "mismatch"
        requests.patch(f"{SB}/rest/v1/subscribers?id=eq.{r['id']}", headers=H, timeout=30,
                       json={"tin_status": status, "registry_name": name, "tin_checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
        done += 1
        # a ՀՎՀՀ added or changed on «Իմ էջ» after the sign-up message: tell the admins (new sign-ups get it in that message)
        if status == "notfound" and r.get("admin_notified"): late.append(r)
        time.sleep(1)
    for r in late:
        try:
            import new_signups as NS
            NS.send_admins(f"ՀՎՀՀ-ն չգտնվեց ռեգիստրում՝ {r.get('company') or r.get('email')}", [
                ("Կազմակերպություն / անուն", r.get("company") or "—"), ("ՀՎՀՀ", r.get("tin") or "—"),
                ("Էլ. փոստ", r.get("email") or "—"), ("Հեռախոս", r.get("phone") or "—"), ("Փաթեթ", NS.PLAN.get(r.get("plan"), r.get("plan") or "")),
                ("Նշում", "ՀՎՀՀ-ն ավելացվել կամ փոխվել է «Իմ էջ»-ում։ Ծանուցումները շարունակվում են։ Եթե ՀՎՀՀ-ն ճիշտ է (օրինակ՝ ԱՁ), ադմին էջում սեղմեք «ՀՎՀՀ-ն ճիշտ է»։")])
        except Exception as ex:   # the check itself is done; a failed message must not stop the workflow
            print("verify_tin: admin message failed:", ex, file=sys.stderr)
    print(f"verify_tin: {done}/{len(rows)} checked")
    return 0


if __name__ == "__main__":
    sys.exit(main())
