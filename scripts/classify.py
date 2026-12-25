#!/usr/bin/env python3
"""Turn fetcher output into page records with a verdict.

Usage: python3 classify.py YYYY-MM-DD out_g/tenders.json out_b/tenders.json out_a/tenders.json
Writes data/days.json (adds/replaces the day, keeps the latest 30 days).

If the ANTHROPIC_API_KEY environment variable is set, each notice is judged by
Claude (model from CLAUDE_MODEL, default claude-sonnet-5-5). Otherwise rule-based
verdicts are used (rougher: more false alarms).
"""
import datetime as dt, json, os, re, sys, time
import requests
from categories import categorize, CATEGORIES
from regions import region_of

DAY = sys.argv[1]
SRC = sys.argv[2:]
DATA = os.path.join(os.path.dirname(__file__), "..", "data", "days.json")
KEY = os.environ.get("ANTHROPIC_API_KEY", "").strip()
VALID_CATS = {c[0] for c in CATEGORIES}
MODEL = os.environ.get("CLAUDE_MODEL", "") or "claude-haiku-5-5"   # cheapest; set CLAUDE_MODEL to change
MON = {"հունվար": 1, "փետրվար": 2, "մարտ": 3, "ապրիլ": 4, "մայիս": 5, "հունիս": 6, "հուլիս": 7,
       "օգոստոս": 8, "սեպտեմբեր": 9, "հոկտեմբեր": 10, "նոյեմբեր": 11, "դեկտեմբեր": 12}

def norm(s): return re.sub(r"\s+", " ", (s or "").replace("\uf6b6", "«").replace("\uf6b7", "»")).strip()

def appr_date(t):
    t = (t or "").lower(); y = re.search(r"20\d\d", t)
    for k, v in MON.items():
        m = re.search(k + r"\w*\W{0,6}(\d{1,2})", t)
        if m and y: return f"{y.group(0)}-{v:02d}-{int(m.group(1)):02d}"
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(20\d\d)", t)
    return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}" if m else ""

def short_cust(c):
    c = norm(c).strip(" «»\"“”")
    return re.sub(r"\s*-?\s*(ը|ն)$", "", c)[:110]

def subj_of(r):
    t = r.get("title", "")
    m = re.findall(r"[«\"“]([^»\"”]{3,90})[»\"”]", t)
    m = [x for x in m if not re.search(r"ԳՀ|ԷԱՃ|ԲՄ|ԱՊՁԲ|ԾՁԲ|\d{2}/\d", x)]
    if m and r.get("kind") != "gnanshum": return norm(m[-1])[:100]
    s = norm(r.get("subj"))
    if s: return (s[0].upper() + s[1:])[:110]
    # from the title: "... կարիքների համար էլեկտրաէներգիայի մատակարարման ծառայությունների ձեռքբերում" - stop at "ձեռքբեր" first,
    # so "մատակարարման" inside the subject does not cut it to one word
    m = (re.search(r"(?:համար[`՝]?\s+)(.{5,120}?)\s+(?:ձեռքբեր|ձեռք բեր)", t)
         or re.search(r"(?:համար[`՝]?\s+)(.{5,120}?)\s+(?:գնման|մատակար)", t))
    s = re.sub(r"(?:ՀՀ\s+)?" + CODE_RE.pattern + r"\s*ծածկագրով\s*", "", norm(m.group(1) if m else t))
    return (s[0].upper() + s[1:])[:110] if s else ""

# when no document could be read (not yet uploaded, the site did not answer), the title still has the code and the buyer
CODE_RE = re.compile(r"([Ա-ՖA-Z0-9][Ա-ՖA-Z0-9\-]*-\s?(?:ԳՀ|ԷԱՃ|ԲՄ|ՀՄԱ|ՀԲՄ)[Ա-Ֆ]*\s?-\s?\d{2,4}/\d{1,4}[Ա-Ֆ]?)")
def code_from_title(t):
    m = CODE_RE.search(t or ""); return re.sub(r"\s+", "", m.group(1)) if m else ""

def cust_from_title(t):
    t = norm(t)
    m = re.search(r"[«\"“<]{1,2}([^»\"”>]{3,100})[»\"”>]{1,2}\s*([Ա-Ֆ]{2,5})?", t)   # «Name» ՊՈԱԿ
    if m and not re.search(r"ԳՀ|ԷԱՃ|ԲՄ|\d{2}/\d", m.group(1)):
        return norm(f"«{m.group(1)}» {m.group(2) or ''}")[:110]
    m = re.search(r"^(.{5,110}?)\s*(?:-ի|-ն)?\s+(?:կարիքների|կողմից)", t)          # "ՀՀ ... ծառայության կարիքների համար"
    return re.sub(r"\s+\d{4}\s*թ(?:վականի|\.)?$", "", m.group(1)).strip(" ,-") if m else ""

def incomplete(t):
    return (t.get("code") or "—") == "—" or (t.get("cust") or "—") == "—"

def items_of(r):
    out = []
    for x in r.get("items", []):
        if re.search(r"Տես|ստորև|ՀՀ դրամ|կից|Համաձայն|^\W*$", x): continue
        out.append(norm(x)[:45])
    return out[:3]

# ---------- rule-based verdict ----------
NOT_BRAND = set("""CHIPSET CACHE GRAPHICS COOLER CASE PSU ARGB XGA DLP MAF ADF DAF FLAP DISC ZIRCONIA ALUMINA GRIT FIBERGLASS XPS AWS INOX
SODIUM HYPOCHLORITE ACICLOVIR VALACICLOVIR PARACETAMOL AMINOPHYLLINE ACETYLCYSTEINE THIOCTIC THIOSULFATE NIFEDIPINE BOROSILICATE CAPS MASK CPAP
CLASS QUICK REFRACTION MODE MIRE FOURIER IOP GENTLE AIR PUFF FIBER OPTIC DOWNLOAD UPLOAD REAL PUBLIC SCREEN TFT DIRECT BACKLIGHT MOHS DIAGONAL
RESOLUTION ULTRA ASPECT RATIO NUMPAD TWAIN WIA HI-SPEED VISTA MAC REACH IMPRESSIONS ENGAGEMENT RATE CALL-TO-ACTION CTA HTML5 GPRS GPU NEURAL ENGINE
UNIFIED MEMORY OTW PEBA RESPONSIVE UNI VVIR VVI VVT VOOR VOO AAI AAIR PTFE SMS MARK FDA MDA ISO13485 ISO9001 CPDA-1 SAGM LCF HOLDER PFO PRIMING PRIME HVR
DEBAKEY COOLEY GIGLI LISTON PHILOS LISS SPLIT REF PRO CARBON RPR ANTI TPO TGA CEA AFP FERRITIN FSH PROLACTIN CANCER VITAMIN FOR IN VITRO DIAGNOSTIC
DELTA RESET UEFA OUTDOR XXL XXXL PRIMALOFT FIVB DIMPLE CR-V LED-BACKLIGHT FULL-HD SMART POINT SOURCE MINI GOOGLE STEVENS BULLDOG CLAMP""".split())
COMPAT = re.compile(r"համար\s+նախատեսված|համատեղելի|սարքի\s+համար|վերլուծիչի\s+համար|կիրառելի\s+լինի|նախատեսված\s+է\s+\S+\s+սարք|для\s+анализатора|совместим", re.I)
OK_NEAR = re.compile(r"կամ\s+համարժեք|կամ\s+նմանատիպ|օրինակ|կամ\s+դրան\s+համարժեք|или\s+эквивалент", re.I)
MUST = re.compile(r"պարտավոր\s+է\s+օգտագործել[^։]{0,120}(ապրանքանիշ|\b[A-Z]{3,}\b)|միայն\s+\S+\s+ապրանքանիշ|Արտադրող[ը]?\s*[`՝:]?\s*[A-Z]{2,}|Մոդել\s*/\s*REF")
EN = set("""DISPLAY COLORS COLOURS BRIGHTNESS VIEWING ANGLE WORKPLACE ROOMS LARGE MEETINGS PHONE WEBINARS PREMIUM DUPLEX ASIA IRAN ERITREA GOOD
CONTRAST TOUCH POINTS INTERACTIVE SYSTEM BOARD STANDARD BASIC ADVANCED PLUS MAX LITE SERIES MODEL TYPE VERSION LICENSE ANNUAL MONTHLY SUPPORT
SERVICE CLOUD SERVER CLIENT USER USERS ADMIN STORAGE NETWORK SECURITY BACKUP POWER SUPPLY INPUT OUTPUT LEVEL HIGH LOW MEDIUM SIZE WEIGHT COLOR
BLACK WHITE GREY GRAY BLUE RED GREEN YELLOW OFFICE HOME BUSINESS EDITION SINGLE DOUBLE DUAL QUAD CORE THREAD SPEED FAST SLOW TOTAL NET GROSS
HDMI-OUT RJ-45 USB-A USB-B MICRO NANO SLIM COMPACT PORTABLE WIRELESS WIRED DIGITAL ANALOG ANALOGUE AUTO MANUAL FRONT BACK REAR TOP BOTTOM
WINDOWS LINUX ANDROID IOS MACOS RYZEN INTEL CORE CELERON PENTIUM XEON ATHLON
VOIP VOICE IVR PBX IP-PBX SIP SOFTPHONE CALL CALLS CENTER CENTRE RECORDER RECORDING CRM ERP API SDK SMS MMS GSM LTE WI-FI WIFI LAN WAN VPN
USB LED LCD OLED IPS HDMI VGA DVI SSD HDD RAM ROM CPU GPU UPS DNS DHCP HTTP HTTPS FTP SSL TLS PDF CSV XML JSON SQL WEB ONLINE OFFLINE
EMAIL E-MAIL FAX SCANNER PRINTER COPIER MONITOR CAMERA VIDEO AUDIO MICROPHONE SPEAKER HEADSET ROUTER SWITCH MODEM CABLE ADAPTER""".split())
def brandish(w):
    u = w.upper().strip(".-")
    if u in NOT_BRAND or u in EN or len(u) < 3: return False
    if re.search(r"\d.*-|-\d|^[IVX]+-|\.(rar|zip|docx?|xlsx?|aspx?|php|html?|pdf)$|-$", w, re.I): return False
    return True

def rule_verdict(r):
    if not r.get("spec_len"): return "na", "Բնութագիրը ավտոմատ չգտնվեց կամ ֆայլերը չբացվեցին։"
    sp = re.sub(r"\[(ՖԱՅԼ|XLSX)[^\]]*\]", " ", r.get("spec", ""))
    if MUST.search(sp):
        m = MUST.search(sp); return "risk", "Պահանջվում են կոնկրետ ապրանքանիշ/արտադրող՝ «" + norm(sp[m.start(): m.start() + 110]) + "…»։"
    risky, compat = [], []
    for w in r.get("brands", []):
        if not brandish(w): continue
        i = sp.find(w)
        if i < 0: continue
        ctx = sp[max(0, i - 160): i + 160]
        if OK_NEAR.search(ctx): continue
        after = sp[i: i + 70]
        (compat if (COMPAT.search(ctx) or re.search(r"համար|для|for\s", after)) else risky).append(w)
    if risky:
        return "risk", "Բնութագրում նշված են ապրանքանիշ/մոդել՝ " + ", ".join(dict.fromkeys(risky[:5])) + ", առանց «կամ համարժեք» (ավտոմատ գնահատում, ստուգեք)։"
    if compat:
        return "warn", "Պահանջը կապված է կոնկրետ սարքի/համակարգի հետ՝ " + ", ".join(dict.fromkeys(compat[:4])) + " (համատեղելիություն)։"
    m = re.search(r"ցանկալի[^։|]{0,60}\b[A-Z][A-Za-z]{2,}", sp)
    if m: return "warn", "Ապրանքանիշը նշված է որպես «ցանկալի»՝ «" + norm(m.group(0)) + "»։"
    return "ok", ""

# ---------- Claude verdict ----------
PROMPT_T = """You judge whether an Armenian public procurement technical specification is discriminatory.
Return ONLY JSON: {"v":"risk|warn|ok|na","note":"one Armenian sentence (empty for plain ok)","subj":"short Armenian subject","cust":"short customer name","items":["≤3 short item names"],
"sum":"2 short Armenian sentences for a supplier: what exactly is bought, quantity/scale, where and when it must be delivered or done",
"req":["≤4 short Armenian phrases: the conditions a supplier must check before bidding - delivery term, prepayment/guarantee, licence or certificate, sample, warranty, installation; omit standard boilerplate"],
"docs":["≤6 short Armenian phrases: what the bidder must submit or prepare - specific documents, certificates, licences, guarantees (bid/contract/qualification), samples, experience proof; only what this notice actually asks, no generic law boilerplate"],
"traps":["≤3 short Armenian phrases: conditions in THIS notice that often get bids rejected or make the contract costly - very short delivery (only when the text gives a short term in days), high penalties, sample deadlines, unusual guarantees, required prior experience, a fixed price for a long period (e.g. fuel or food delivered in parts over a year). Compare dates with 'today' in the input: delivery 'by request until <end of year>' is a LONG term, never call it short. Empty if none"],
"cats":["1-3 category ids from CATS that fit the subject"],
"price":0__TR__}.
"price" = the total estimated price (նախահաշվային գին / ընդհանուր գին / գնման համար նախատեսված ֆինանսական միջոցներ) in AMD as a plain number, only when the text states it; 0 when not stated. Never guess.__TRNOTE__
CATS: __CATS__
Base sum and req only on the text given; never invent numbers or dates.
risk = specific brand/model/manufacturer/catalog number/origin required without «կամ համարժեք», mandatory brand list, or spec only one brand can meet.
warn = restrictive but possibly justified: reagents/spare parts for an existing device, compatibility with existing systems, «ցանկալի» brand, proprietary OS/printer language, brand drug name next to INN, specific software/SaaS.
ok = nothing found; brands only as examples or with «կամ համարժեք»/«կամ նմանատիպ»; customer's own equipment; standards (ISO, CE, FDA, SAE, API, EAC, hygiene norms); medical eponyms; «առնվազն <model>» performance floor; template column header «ապրանքային նշանը, արտադրողի անվանումը» is NOT evidence.
na = no specification text available.
""".replace("__CATS__", ", ".join(f"{c[0]}={c[1]}" for c in CATEGORIES))
LANG_NAMES = {"ru": "Russian", "en": "English"}
TR_ITEM = '{"subj":"...","sum":"...","req":["..."],"docs":["..."],"traps":["..."],"note":"..."}'

def prompt_for(langs):
    """Ask for translations only into the languages some subscriber actually reads (output tokens are the expensive part)."""
    if not langs: return PROMPT_T.replace("__TR__", "").replace("__TRNOTE__", "")
    tr = ',\n"tr":{' + ",".join(f'"{L}":{TR_ITEM}' for L in langs) + "}"
    note = f'\n"tr" holds {" and ".join(LANG_NAMES[L] for L in langs)} translations of subj, sum, req, docs, traps and note (same meaning, empty where the Armenian is empty).'
    return PROMPT_T.replace("__TR__", tr).replace("__TRNOTE__", note)

def needed_langs():
    """ru/en if any subscriber (or a consultant's client) gets alerts in that language; both when the check fails."""
    sb, key = os.environ.get("SUPABASE_URL", "").rstrip("/"), os.environ.get("SUPABASE_SERVICE_KEY", "")
    if not (sb and key): return ["ru", "en"]
    try:
        r = requests.get(f"{sb}/rest/v1/subscribers?select=*", headers={"apikey": key, "Authorization": f"Bearer {key}"}, timeout=60)
        r.raise_for_status()
        found = set(re.findall(r'"lang":\s*"(ru|en)"', json.dumps(r.json())))
        return [L for L in ("ru", "en") if L in found]
    except Exception as ex:
        print("langs check:", ex, file=sys.stderr); return ["ru", "en"]

PROMPT = PROMPT_T   # set in main() from the subscribers' languages
AI_DOWN = ""   # set when the API refuses for billing/auth reasons: stop calling it and tell the admin
AI_FAILS = 0   # notices in a row the AI could not handle; after 8 the run stops calling it (keeps the job inside its time limit)

def claude_verdict(r):
    global AI_DOWN, AI_FAILS
    if AI_DOWN: return None
    body = dict(today=dt.date.today().isoformat(), kind=r.get("kind"), title=r.get("title"), customer=r.get("cust"), subject=r.get("subj"),
                brand_contexts=r.get("brand_ctx", [])[:8], keyword_counts=r.get("kw"), spec_excerpt=(r.get("spec") or "")[:7000])
    last = "no valid answer"
    for i in range(3):
        try:
            res = requests.post("https://api.anthropic.com/v1/messages", timeout=120, headers={
                "x-api-key": KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                json=dict(model=MODEL, max_tokens=4000, system=[{"type": "text", "text": PROMPT, "cache_control": {"type": "ephemeral"}}],
                          messages=[{"role": "user", "content": json.dumps(body, ensure_ascii=False)}]))
            if res.status_code in (400, 401, 403) and re.search(r"credit balance|billing|invalid x-api-key|authentication|permission", res.text, re.I):
                AI_DOWN = f"{res.status_code}: {res.text[:200]}"; print("claude unavailable:", AI_DOWN, file=sys.stderr); return None
            res.raise_for_status()
            data = res.json()
            txt = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
            m = re.search(r"\{.*\}", txt, re.S)
            if not m:
                raise ValueError(f"no JSON (stop={data.get('stop_reason')}, blocks={[b.get('type') for b in data.get('content', [])]})")
            j = json.loads(m.group(0))
            if j.get("v") in ("risk", "warn", "ok", "na"): AI_FAILS = 0; return j
        except Exception as e:
            last = str(e)[:150]; print("claude error:", last, file=sys.stderr); time.sleep(5 * (i + 1))
    AI_FAILS += 1
    if AI_FAILS >= 8:
        AI_DOWN = "8 notices in a row failed: " + last
        print("claude stopped for this run:", AI_DOWN, file=sys.stderr)
    return None

def _pct(xs, q):
    xs = sorted(xs); i = (len(xs) - 1) * q; lo = int(i)
    return xs[lo] + (xs[min(lo + 1, len(xs) - 1)] - xs[lo]) * (i - lo)

GENERIC = {"նախատ", "մատակա", "մատուց", "կատարմ", "աշխատ", "տեխնիկ", "սպասար", "համայն", "քաղաքա", "մարզպե", "նախարա", "կազմակ", "իրակա", "ձեռքբե"}

def add_hints(out):
    """Past e-auctions of similar items: how far below the estimate the winners went, typical number of bidders, a price range
    for this notice when its estimated price is known, and the same buyer's earlier purchases first. Plain statistics, no AI."""
    from prices import PriceIndex, stems, sup_key, sup_id
    from collections import Counter
    idx = PriceIndex()
    if not idx.lots: return
    nbids = Counter(sup_key(b[0]) for L in idx.lots for b in (L.get("bids") or []) if b and b[0])   # who has a history page (3+ bids)
    sid = lambda name: (lambda k: sup_id(k) if k and nbids[k] >= 3 else "")(sup_key(name or ""))
    for t in out:
        if t.get("kind") not in ("gnanshum", "achurd", "bac"): continue
        lots, seen, allc = [], set(), []
        names = (t.get("items") or [])[:3] or [t.get("subj", "")]
        for name in names:
            st = stems(name) - GENERIC
            if not st: continue
            cand = []
            for L in idx.lots:
                ls = stems(L["name"]) - GENERIC
                common = len(st & ls)
                if not common: continue
                jac = common / len(st | ls)
                if jac >= 0.5 and (common >= 2 or (len(st) == 1 and len(ls) <= 2)):
                    cand.append((jac, L["d"] or "", L))
            allc += [L for _, _, L in cand]
            for _, _, L in sorted(cand, key=lambda x: (x[0], x[1]), reverse=True)[:6]:
                if L["tid"] not in seen: seen.add(L["tid"]); lots.append(L)
        if not lots: continue
        cs = stems(t.get("cust"))
        same = lambda L: bool(cs) and len(cs & stems(L.get("buyer"))) / max(1, len(cs)) >= 0.6
        disc = [1 - L["wp"] / L["est"] for L in lots if L.get("est") and L.get("wp") and 0.3 <= L["wp"] / L["est"] <= 1.2]
        bids = sorted(L.get("n") or 0 for L in lots if L.get("n"))
        h = {"n": len(lots), "lots": [dict(name=L["name"][:90], buyer=L["buyer"][:80], d=L["d"], win=L.get("win", "")[:60], wp=L["wp"],
                                           est=L.get("est"), n=L.get("n"), tid=L["tid"], same=same(L), sid=sid(L.get("win")))
                                      for L in sorted(lots, key=lambda L: (same(L), L["d"] or ""), reverse=True)[:5]]}
        if len(disc) >= 3:
            h.update(nd=len(disc), med=round(_pct(disc, .5), 3), lo=round(_pct(disc, .25), 3), hi=round(_pct(disc, .75), 3))
            if t.get("price"):
                h["range"] = [int(t["price"] * (1 - h["hi"])), int(t["price"] * (1 - h["lo"]))]
        if bids: h["bids"] = bids[len(bids) // 2]
        # who usually wins similar lots (each lot counted once), with a link to the competitor history
        wins, uniq, nm = Counter(), set(), {}
        for L in allc:
            k = sup_key(L.get("win") or "")
            if not k or (L["tid"], L.get("lot")) in uniq: continue
            uniq.add((L["tid"], L.get("lot"))); wins[k] += 1; nm.setdefault(k, L["win"].strip())
        top = [[sid(nm[k]), nm[k][:60], n] for k, n in wins.most_common(3) if n >= 2]
        if top: h["top"] = top; h["nw"] = len(uniq)
        t["hint"] = h

def store_notices(out, bodies):
    """Notice details for the site's notice page and the "ask the notice" assistant (Supabase table public.notices)."""
    sb, key = os.environ.get("SUPABASE_URL", "").rstrip("/"), os.environ.get("SUPABASE_SERVICE_KEY", "")
    if not (sb and key): return
    H = {"apikey": key, "Authorization": f"Bearer {key}", "Prefer": "resolution=merge-duplicates"}
    rows = []
    for t in out:
        rows.append({"key": f"{t['kind']}:{t.get('code') if t.get('code') not in ('', '—') else t.get('url')}", "day": DAY, "kind": t["kind"],
                     "code": t.get("code", ""), "subj": t.get("subj", ""), "cust": t.get("cust", ""), "dl": t.get("dl", ""), "url": t.get("url", ""),
                     "price": t.get("price"), "sum": t.get("sum", ""), "req": t.get("req") or [], "docs": t.get("docs") or [], "traps": t.get("traps") or [],
                     "v": t.get("v", ""), "note": t.get("note", ""), "hint": t.get("hint"), "cats": t.get("cats") or [], "reg": t.get("reg"),
                     "tr": {L: {k: t.get(f"{k}_{L}") for k in ("subj", "sum", "req", "docs", "traps", "note") if t.get(f"{k}_{L}")} for L in ("ru", "en")},
                     "body": bodies.get((t["kind"], t.get("url")), "")})
    # one row per key (the same notice can appear twice in a day), and no NUL characters (Postgres text rejects them)
    rows = list({r["key"]: r for r in rows}.values())
    rows = json.loads(json.dumps(rows, ensure_ascii=False).replace("\\u0000", ""))
    bad = 0
    for i in range(0, len(rows), 50):
        r = requests.post(f"{sb}/rest/v1/notices", headers=H, json=rows[i:i + 50], timeout=60)
        if r.status_code >= 300:
            bad += 1; print("notices batch failed:", r.status_code, r.text[:300])
    old = str(dt.date.fromisoformat(DAY) - dt.timedelta(days=45))
    requests.delete(f"{sb}/rest/v1/notices?day=lt.{old}", headers=H, timeout=60)
    print("notices table:", len(rows), "rows" + (f", {bad} failed batches" if bad else ""))

def alert_admin(err):
    """Tell the admins (e-mail + Telegram) that AI checks stopped, e.g. the API credit balance ran out."""
    sb, key = os.environ.get("SUPABASE_URL", "").rstrip("/"), os.environ.get("SUPABASE_SERVICE_KEY", "")
    brevo, tg, frm = os.environ.get("BREVO_API_KEY", ""), os.environ.get("TELEGRAM_BOT_TOKEN", ""), os.environ.get("MAIL_FROM", "")
    if not (sb and key): print("alert_admin: no Supabase secrets"); return
    credit = re.search(r"credit balance|billing", err, re.I)
    msg = ("⚠️ GnumnerAI: AI ստուգումը դադարեց, որովհետև Anthropic-ի հաշվի բալանսը սպառվել է։ Ծանուցումները շարունակում են գնալ առանց AI-ի։ "
           "Լիցքավորեք՝ https://platform.claude.com/settings/billing" if credit else
           "⚠️ GnumnerAI: AI ստուգումը չաշխատեց (բանալու կամ հասանելիության խնդիր)։ Ծանուցումները շարունակում են գնալ առանց AI-ի։ Սխալը՝ " + err[:160])
    try:
        H = {"apikey": key, "Authorization": f"Bearer {key}"}
        ids = [a["user_id"] for a in requests.get(f"{sb}/rest/v1/admins?select=user_id", headers=H, timeout=30).json()]
        rec = requests.get(f"{sb}/rest/v1/subscribers?select=email,telegram_chat_id&id=in.({','.join(ids)})", headers=H, timeout=30).json() if ids else []
        extra = [x.strip() for x in os.environ.get("ADMIN_EMAIL", "").split(",") if x.strip()]
        if extra:   # ADMIN_EMAIL replaces the admins' login addresses for e-mail; Telegram chats stay
            rec = [{"telegram_chat_id": r.get("telegram_chat_id")} for r in rec] + [{"email": e} for e in extra]
        m = re.match(r"\s*(.*?)\s*<([^>]+)>", frm)
        for r in rec:
            if brevo and r.get("email") and m:
                requests.post("https://api.brevo.com/v3/smtp/email", timeout=60, headers={"api-key": brevo, "accept": "application/json"},
                              json={"sender": {"name": m.group(1) or "GnumnerAI", "email": m.group(2)}, "to": [{"email": r["email"]}],
                                    "subject": "⚠️ GnumnerAI: AI ստուգումը դադարեց", "textContent": msg})
            if tg and r.get("telegram_chat_id"):
                requests.post(f"https://api.telegram.org/bot{tg}/sendMessage", timeout=30, json={"chat_id": r["telegram_chat_id"], "text": msg})
    except Exception as ex:
        print("alert_admin failed:", ex, file=sys.stderr)

def main():
    recs = []
    for p in SRC:
        if os.path.exists(p): recs += json.load(open(p))
    if not recs:
        print("no notices for", DAY); return 0
    global PROMPT
    langs = needed_langs() if KEY else []
    PROMPT = prompt_for(langs)
    print("translations for:", langs or "none")
    counters = {"gnanshum": 0, "bac": 100, "achurd": 200}
    out = []
    # reuse AI results already stored for the same notice (a day is processed up to three times): no second API call
    data = json.load(open(DATA)) if os.path.exists(DATA) else {"days": []}
    cache = {}
    for d in data["days"]:
        for t in d["tenders"]:
            if t.get("ai"): cache[(t.get("kind"), t.get("url"))] = t
    reused = 0
    bodies = {}
    for r in recs:
        kind = r.get("kind", "gnanshum"); counters[kind] += 1
        v, note = rule_verdict(r)
        ai_sum, ai_req, ai_cats, ai_tr, ai_docs, ai_traps = "", [], [], {}, [], []
        subj, cust, items = subj_of(r), short_cust(r.get("cust") or "") or cust_from_title(r.get("title")), items_of(r)
        hit = cache.get((kind, r.get("url") or r.get("href")))
        if hit:
            reused += 1
            j = dict(v=hit["v"], note=hit.get("note", ""), subj=hit.get("subj"), cust=hit.get("cust"), items=hit.get("items"), sum=hit.get("sum", ""),
                     req=hit.get("req") or [], cats=hit.get("cats") or [], docs=hit.get("docs") or [], traps=hit.get("traps") or [],
                     price=hit.get("price") if hit.get("price_src") == "ai" else 0,
                     tr={L: dict(subj=hit.get(f"subj_{L}", ""), sum=hit.get(f"sum_{L}", ""), note=hit.get(f"note_{L}", ""), req=hit.get(f"req_{L}") or [],
                               docs=hit.get(f"docs_{L}") or [], traps=hit.get(f"traps_{L}") or [])
                         for L in ("ru", "en")})
        else:
            j = claude_verdict(r) if KEY and r.get("spec_len") else None
        if True:
            if j:
                v, note = j["v"], j.get("note", "")
                subj = j.get("subj") or subj; cust = j.get("cust") or cust; items = j.get("items") or items
                ai_sum = norm(j.get("sum"))[:400]
                ai_req = [norm(x)[:120] for x in (j.get("req") or []) if norm(x)][:4]
                ai_docs = [norm(x)[:120] for x in (j.get("docs") or []) if norm(x)][:6]
                ai_traps = [norm(x)[:140] for x in (j.get("traps") or []) if norm(x)][:3]
                ai_cats = [c for c in (j.get("cats") or []) if c in VALID_CATS][:3]
                for L in ("ru", "en"):   # translations for subscribers who chose Russian or English alerts
                    t = (j.get("tr") or {}).get(L) or {}
                    if isinstance(t, dict):
                        ai_tr[L] = dict(subj=norm(t.get("subj"))[:200], sum=norm(t.get("sum"))[:500], note=norm(t.get("note"))[:300],
                                        req=[norm(x)[:140] for x in (t.get("req") or []) if norm(x)][:4],
                                        docs=[norm(x)[:140] for x in (t.get("docs") or []) if norm(x)][:6],
                                        traps=[norm(x)[:160] for x in (t.get("traps") or []) if norm(x)][:3])
        if j and not r.get("price"):   # the estimated price, read by the AI when the scraper did not find it
            try:
                ap = int(float(str(j.get("price") or 0).replace(",", "").replace(" ", "")))
                if 10000 <= ap <= 50_000_000_000: r["price"], r["price_src"] = ap, "ai"
            except (TypeError, ValueError): pass
        ea = r.get("ea") or {}
        bodies[(kind, r.get("url") or r.get("href"))] = (r.get("spec") or "")[:12000]
        head = " ".join([subj, re.sub(r"[«\"“][^»\"”]*[»\"”]", " ", r.get("title", "")), " ".join(items), " ".join(r.get("items", []))])  # quoted parts are usually customer names
        cats = categorize(head, (r.get("spec") or "")[:3000])
        if ai_cats:  # AI categories first, rules add what AI missed
            cats = list(dict.fromkeys(ai_cats + [c for c in cats if c != "other"]))
        reg = region_of(f"{r.get('cust') or ''} {cust or ''}", r.get("title"), r.get("addr"), r.get("place"))
        out.append(dict(k=counters[kind], reg=reg, cats=cats, sum=ai_sum, req=ai_req, cpvs=list(dict.fromkeys(re.findall(r"\b([0-4689]\d{7})(?:/\d+)?\b", r.get("spec") or "")))[:12], kind=kind, code=norm(r.get("code"))[:60] or code_from_title(r.get("title"))[:60] or "—", cust=cust or "—", subj=subj,
                        appr=appr_date(r.get("appr")), items=items[:3], v=v, note=note, pub=r.get("pub", ""),
                        dl=(ea.get("deadline") or r.get("dl") or "")[:16], src=r.get("src", ""), url=r.get("url") or r.get("href"),
                        **({"price": r["price"], "price_src": r.get("price_src", "")} if r.get("price") else {}),
                        **({"ai": True} if j else {}),
                        **({"docs": ai_docs} if ai_docs else {}), **({"traps": ai_traps} if ai_traps else {}),
                        **{f"{k}_{L}": v2 for L, d in ai_tr.items() for k, v2 in d.items() if v2}))
    try: add_hints(out)
    except Exception as ex: print("price hints:", ex, file=sys.stderr)
    if AI_DOWN: alert_admin(AI_DOWN)
    old = next((d for d in data["days"] if d["date"] == DAY), None)
    if os.environ.get("BACKFILL") and old and len(old["tenders"]) >= len(out):
        # keep the day as it is, only add what the earlier pass did not have (price hints, prices, checklist) and refresh the notices table
        new = {(t["kind"], t.get("url")): t for t in out}
        repaired = 0
        for i, t in enumerate(old["tenders"]):
            n = new.get((t.get("kind"), t.get("url")))
            if not n: continue
            # the earlier pass could not read this notice (documents not uploaded yet or the site did not answer) and this pass could:
            # take this pass's record, keeping the number the notice already has on the page
            if (incomplete(t) and not incomplete(n)) or (not t.get("ai") and n.get("ai")):
                old["tenders"][i] = dict(n, k=t.get("k", n.get("k"))); repaired += 1; continue
            for k in ("hint", "price", "price_src", "docs", "traps", "docs_ru", "docs_en", "traps_ru", "traps_en", "reg"):
                if n.get(k) and not t.get(k): t[k] = n[k]
            if "reg" in n: t.setdefault("reg", n["reg"])
        if repaired: print("backfill: repaired", repaired, "notices the earlier pass could not read")
        json.dump(data, open(DATA, "w"), ensure_ascii=False)
        print("backfill: existing day has", len(old["tenders"]), ">=", len(out), "- kept, extras merged")
        try: store_notices(old["tenders"], bodies)
        except Exception as ex: print("notices table:", ex, file=sys.stderr)
        return 0
    days = [d for d in data["days"] if d["date"] != DAY] + [{"date": DAY, "tenders": out}]
    data["days"] = sorted(days, key=lambda d: d["date"])[-30:]
    json.dump(data, open(DATA, "w"), ensure_ascii=False)
    from collections import Counter
    print(DAY, len(out), dict(Counter(t["v"] for t in out)), "claude" if KEY else "rules", "reused", reused, "AI DOWN" if AI_DOWN else "",
          "hints", sum(1 for t in out if t.get("hint")))
    try: store_notices(out, bodies)
    except Exception as ex: print("notices table:", ex, file=sys.stderr)
    return 0

if __name__ == "__main__":
    sys.exit(main())
