"""Legal and regulatory changes for accountants (Խորհրդատու plans).

Sources
  e-draft.am   draft laws and government decisions put up for public discussion (sequential project ids)
  src.am       State Revenue Committee news (JSON API behind the news page)
  arlis.am     adopted and published acts
  parliament.am  bills in the National Assembly (JSON API of the site), with their current stage

Stages: parliament bills keep their stage history (legal_items.stages); an e-draft law draft is linked to the bill
with the same title when it reaches the National Assembly, and drafts/bills to the arlis.am law when it is published.
legal_follow.py tells the subscribers who follow a draft (legal_follows) about every new stage.

Each new item is judged by Claude: is it relevant to an accountant / tax or procurement consultant,
which topics it touches (tax, labor, accounting, customs, procurement, social, socexp, edu, business), how important it is,
and a 2-3 sentence plain-Armenian summary. Results go to the Supabase table legal_items.

usage:
  python3 legal.py collect            fetch new items, judge them, store them
  python3 legal.py preview [days]     e-mail the admins the relevant items of the last N days (default 7)
  python3 legal.py retag              judge again the stored items about social-expense refunds (topic socexp, added later)
"""
import datetime as dt, html, json, os, re, sys, time
import requests

SB = os.environ.get("SUPABASE_URL", "").rstrip("/")
SKEY = os.environ.get("SUPABASE_SERVICE_KEY", "")
KEY = os.environ.get("ANTHROPIC_API_KEY", "").strip()
MODEL = os.environ.get("CLAUDE_MODEL", "") or "claude-haiku-5-5"
EDRAFT = "https://www.e-draft.am"
ARLIS = "https://www.arlis.am"
SRC = "https://www.src.am"
PARL = "https://www.parliament.am"
UA = {"User-Agent": "Mozilla/5.0 (GnumnerAI legal monitor)"}
FIRST_RUN_BACK = 80        # e-draft projects to look back on the very first run (~1 week)
MAX_PER_RUN = 120
TOPICS = {"tax": "Հարկեր", "labor": "Աշխատանքային", "accounting": "Հաշվապահություն և հաշվետվություն",
          "customs": "Մաքսային", "procurement": "Գնումներ", "social": "Սոցիալական վճարներ",
          "socexp": "Սոցիալական ծախսերի փոխհատուցում",
          "edu": "Կրթական հաստատություններ", "business": "Բիզնես և լիցենզիաներ"}

S = requests.Session(); S.headers.update(UA)


def get(url, **kw):
    for i in range(4):
        try:
            r = S.get(url, timeout=60, **kw)
            if r.status_code < 500: return r
        except requests.RequestException as ex:
            print("get", url, type(ex).__name__, file=sys.stderr)
        time.sleep(3 + 4 * i)
    return None


def text(s):
    s = re.sub(r"<br\s*/?>|</p>", "\n", s or "", flags=re.I)
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    return re.sub(r"[ \t\xa0]+", " ", re.sub(r"\n\s*\n+", "\n", s)).strip()


def ddmmyyyy(s):
    m = re.match(r"(\d{2})[.-](\d{2})[.-](\d{4})", s or "")
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else None


# ---------- Supabase ----------
def H(): return {"apikey": SKEY, "Authorization": f"Bearer {SKEY}"}
def sb_get(path):
    r = requests.get(f"{SB}/rest/v1/{path}", timeout=60, headers=H()); r.raise_for_status(); return r.json()
def sb_upsert(rows):
    for i in range(0, len(rows), 50):
        r = requests.post(f"{SB}/rest/v1/legal_items?on_conflict=source,ext_id", timeout=60, json=rows[i:i + 50],
                          headers={**H(), "Prefer": "resolution=merge-duplicates"})
        r.raise_for_status()


DRY = False
def last_id(source):
    if DRY: return None
    rows = sb_get(f"legal_items?select=ext_num&source=eq.{source}&order=ext_num.desc&limit=1")
    return rows[0]["ext_num"] if rows else None


# ---------- e-draft.am ----------
def edraft_max():
    r = get(f"{EDRAFT}/projects")
    ids = [int(x) for x in re.findall(r"/projects/(\d+)", r.text)] if r is not None and r.ok else []
    return max(ids) if ids else None


def edraft_item(pid):
    r = get(f"{EDRAFT}/projects/{pid}")
    if r is None or r.status_code != 200: return None
    h = r.text
    m = re.search(r'<h1[^>]*inner-title[^>]*>(.*?)</h1>', h, re.S)
    if not m: return None
    meta = {}
    for lab, body in re.findall(r'<p class="font-bold sub-title">\s*(.*?)\s*</p>(.*?)</li>', h, re.S):
        meta[text(lab)] = text(body)
    dates = re.findall(r"\d{2}\.\d{2}\.\d{4}", meta.get("Տևողություն", ""))
    desc = re.search(r'<div class="static-content[^"]*">(.*?)</div>', h, re.S)
    tb = re.search(r'class="tag-block"(.*?)</ul>', h, re.S)
    tags = [text(t).lstrip("#") for t in re.findall(r"<li[^>]*>(.*?)</li>", tb.group(1), re.S)] if tb else []
    return dict(source="edraft", ext_id=str(pid), ext_num=pid, url=f"{EDRAFT}/projects/{pid}", title=text(m.group(1))[:500],
                kind=meta.get("Տեսակ", "")[:80], area=meta.get("Ոլորտ", "")[:200], agency=meta.get("Գերատեսչություն", "")[:200],
                start_date=ddmmyyyy(dates[0]) if dates else None, end_date=ddmmyyyy(dates[1]) if len(dates) > 1 else None,
                published=ddmmyyyy(dates[0]) if dates else None,
                descr=text(desc.group(1))[:3000] if desc else "", tags=[t.strip() for t in tags][:12])


def community_noise(it):
    """Community budgets and local council decisions are a large share of e-draft and never matter to accountants."""
    t = it["title"].upper()
    return (re.search(r"ՀԱՄԱՅՆՔ(Ի|ՈՒՄ|ՆԵՐԻ)\b", t) and re.search(r"ԲՅՈՒՋԵ|ԱՎԱԳԱՆՈՒ|ՏԵՂԱԿԱՆ ՏՈՒՐՔ|ՎԱՐՁԱՎՃԱՐ|ՏԵՂԱԿԱՅՄԱՆ|ԳԼԽԱՎՈՐ ՀԱՏԱԿԱԳԾ|ՍԽԵՄԱ", t)) or "ՏԻՄ" in [x.upper() for x in it.get("tags", [])]


def collect_edraft():
    top = edraft_max()
    if not top: print("e-draft: list page unavailable", file=sys.stderr); return []
    start = (last_id("edraft") or top - FIRST_RUN_BACK) + 1
    out, misses = [], 0
    for pid in range(start, min(top, start + MAX_PER_RUN - 1) + 1):
        it = edraft_item(pid)
        if not it: misses += 1; continue
        out.append(it)
    print(f"e-draft: ids {start}..{top}, {len(out)} read, {misses} missing")
    return out


# ---------- arlis.am (adopted and published acts) ----------
ARLIS_LOCAL = re.compile(r"ԵՐԵՎԱՆ|ՔԱՂԱՔԱՊԵՏ|ԱՎԱԳԱՆԻ|ՀԱՄԱՅՆՔ|ՄԱՐԶՊԵՏ", re.I)


def arlis_top():
    r = get(f"{ARLIS}/hy/")
    ids = [int(x) for x in re.findall(r"/hy/acts/(\d+)/latest", r.text)] if r is not None and r.ok else []
    return max(ids) if ids else None


def arlis_item(aid):
    r = get(f"{ARLIS}/hy/acts/{aid}/latest")
    if r is None or r.status_code != 200: return None
    h = r.text
    m = re.search(r'<div class="act-info__title[^"]*">(.*?)</div>', h, re.S)
    if not m: return None
    info = {text(k): text(v) for k, v in re.findall(r'<div class="act-info__label[^"]*">(.*?)</div>\s*<div class="act-info__value[^"]*">(.*?)</div>', h, re.S)}
    i = h.find('class="act-block__section')
    body = text(h[i:i + 12000].split(">", 1)[-1]) if i >= 0 else ""   # nested divs: strip tags from a slice instead
    org = info.get("Ընդունող մարմին", "")
    return dict(source="arlis", ext_id=str(aid), ext_num=aid, url=f"{ARLIS}/hy/acts/{aid}", title=text(m.group(1))[:500],
                kind=(info.get("Տիպ", "") + (" " + info.get("Համար", "") if info.get("Համար") else ""))[:80], area="", agency=org[:200],
                start_date=ddmmyyyy(info.get("Ուժի մեջ մտնելու ամսաթիվ", "")), end_date=None,
                published=ddmmyyyy(info.get("Ընդունման ամսաթիվ", "")), descr=body[:3000], tags=[])


def collect_arlis():
    """Act ids are roughly sequential but not strictly in publishing order: rescan a window behind the last id
    and skip ids already stored."""
    top = arlis_top()
    if not top: print("arlis.am: home page unavailable", file=sys.stderr); return []
    last = last_id("arlis") or top - 120
    lo, hi = max(last - 150, top - 600), top + 25
    have = set()
    if not DRY:
        have = {int(r["ext_id"]) for r in sb_get(f"legal_items?select=ext_id&source=eq.arlis&ext_num=gte.{lo}")}
    out, seen = [], 0
    for aid in range(lo, hi + 1):
        if aid in have: continue
        it = arlis_item(aid); seen += 1
        if it: out.append(it)
        if len(out) >= 250: break
    print(f"arlis.am: ids {lo}..{hi}, {seen} fetched, {len(out)} acts")
    return out


# ---------- src.am ----------
def collect_src():
    r = get(f"{SRC}/am/getNews1", params=dict(page=1, currentPage=1, perPage=30, start="", end="", searchWord="", lang="am"),
            headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"})
    try: data = r.json().get("data", []) if r is not None else []
    except ValueError: data = []
    if not data: print("src.am: news API unavailable", file=sys.stderr); return []
    since = last_id("src") or 0
    out = []
    for n in data:
        if int(n["id"]) <= since: continue
        out.append(dict(source="src", ext_id=str(n["id"]), ext_num=int(n["id"]), url=f"{SRC}/am/getNews/{n['id']}",
                        title=text(n.get("title_am"))[:500], kind="ՊԵԿ նորություն", area="", agency="Պետական եկամուտների կոմիտե",
                        start_date=None, end_date=None, published=(n.get("date") or "")[:10] or None,
                        descr=text(n.get("desc_am"))[:3000], tags=[]))
    print(f"src.am: {len(out)} new (after id {since})")
    return out


# ---------- parliament.am (bills in the National Assembly) ----------
PARL_CATS = ("notIncluded", "included", "approved")


def parl_json(path):
    r = get(f"{PARL}/api/v1/{path}", headers={"Accept": "application/json"})
    try: return r.json() if r is not None and r.ok else None
    except ValueError: return None


def collect_parl():
    """All bills of the current convocation with their active status. Packages (a main bill and the laws amended
    with it) come as one item with children: each child is stored too, under the main bill's stage."""
    conv = parl_json("convocations/website/all/hy?current=true")
    cid = (conv[0] if isinstance(conv, list) and conv else conv or {}).get("id") if conv else None
    if not cid: print("parliament.am: convocation unavailable", file=sys.stderr); return []
    out, seen = [], set()
    def add(x, stage, gov):
        if not x or x.get("id") in seen: return
        seen.add(x["id"])
        code = re.sub(r"<sup>(.*?)</sup>", r"^\1", x.get("codeForWbsite0") or x.get("codeForWbsite") or "")
        out.append(dict(source="parl", ext_id=str(x["id"]), ext_num=int(x["id"]), url=f"{PARL}/hy/blueprints/inner-history/{x['id']}/",
                        title=text(x.get("title"))[:500], kind=("ԱԺ նախագիծ " + re.sub(r"<[^>]+>", "", code))[:80], area="",
                        agency="ՀՀ կառավարություն" if gov else "Պատգամավորներ", start_date=None, end_date=None,
                        published=ddmmyyyy((re.search(r"\d{2}\.\d{2}\.\d{4}", code) or [None])[0] or ""), descr="", tags=[], stage=stage[:120]))
    for cat in PARL_CATS:
        rows = parl_json(f"legislativeInitiatives/website/all/hy/{cat}/?convocation_id={cid}")
        if not isinstance(rows, list): print("parliament.am:", cat, "unavailable", file=sys.stderr); continue
        for x in rows:
            act = [st.get("name") for st in x.get("statuses") or [] if st.get("isActive")]
            stage = (act[-1] if act else {"approved": "Ընդունված", "included": "Օրակարգում", "notIncluded": "Շրջանառության մեջ"}[cat]) or ""
            stage = re.sub(r"\s*\(.*?\)\s*$", "", stage)                # "Ընդունված(0 ամբ կամ 2 ամբ)" -> "Ընդունված"
            gov = any((a or {}).get("type") == "governments" for a in x.get("authors") or [])
            add(x, stage, gov)
            for ch in x.get("children") or []: add(ch, stage, gov)
    print(f"parliament.am: convocation {cid}, {len(out)} bills")
    return out


def norm_title(t):
    t = (t or "").upper().replace("Ե՛", "Ե").replace("և", "ԵՎ").replace("ԵՒ", "ԵՎ")
    t = re.sub(r"ՀԱՅԱՍՏԱՆԻ ՀԱՆՐԱՊԵՏՈՒԹՅԱՆ|\bՀՀ\b|ՆԱԽԱԳԻԾ|ՕՐԵՆՔԻ|ՕՐԵՆՔՈՒՄ|ՕՐԵՆՔ", " ", t)
    return {w[:7] for w in re.findall(r"[\w]+", t) if len(w) > 2}


def laws_in(t):
    return {re.sub(r"\W+", "", m.upper())[:40] for m in re.findall(r"«([^»]{4,})»", t or "")}


def same_bill(a, b):
    la, lb = laws_in(a), laws_in(b)
    if la and lb and la != lb: return False
    A, B = norm_title(a), norm_title(b)
    return bool(A and B) and len(A & B) / len(A | B) >= 0.8


def unique_match(title, cands):
    hits = [c for c in cands if same_bill(title, c["title"])]
    return hits[0] if len(hits) == 1 else None      # several bills amend the same law under the same title: do not guess


def update_stages(new_parl):
    """Store parliament stage changes and link drafts to the bill / the adopted law. Returns the number of rows changed."""
    today = dt.date.today().isoformat()
    cols = "id,source,title,url,stage,stages,links,published,start_date,kind"
    old = {r["ext_id"]: r for r in sb_get(f"legal_items?select={cols},ext_id&source=eq.parl")}
    patch = {}
    for x in new_parl:
        r = old.get(x["ext_id"])
        if r and x["stage"] and x["stage"] != r.get("stage"):
            r["stages"] = (r.get("stages") or []) + [{"s": x["stage"], "d": today}]
            r["stage"] = x["stage"]; patch[r["id"]] = r
    since = (dt.date.today() - dt.timedelta(days=400)).isoformat()
    parl = list(old.values())
    drafts = [r for r in sb_get(f"legal_items?select={cols}&source=eq.edraft&relevant=is.true&published=gte.{since}") if "ՕՐԵՆՔ" in r["title"].upper()]
    laws = [r for r in sb_get(f"legal_items?select={cols}&source=eq.arlis&published=gte.{since}") if "ՕՐԵՆՔ" in (r.get("kind") or "").upper() + r["title"].upper()[:60]]
    for d in drafts:
        L = d.get("links") or {}; st = d.get("stages") or []; ch = False
        if not L.get("parl"):
            m = unique_match(d["title"], [p for p in parl if (p.get("published") or "9") >= (d.get("published") or "")])
            if m:
                L["parl"] = m["id"]; L["pstage"] = m.get("stage") or ""; ch = True
                st.append({"s": "Ներկայացվել է Ազգային ժողով" + (f" ({m['stage']})" if m.get("stage") else ""), "d": today, "u": m["url"]})
        else:
            m = next((p for p in parl if p["id"] == L["parl"]), None)
            if m and m.get("stage") and m["stage"] != L.get("pstage"):
                L["pstage"] = m["stage"]; ch = True
                st.append({"s": "Ազգային ժողով՝ " + m["stage"], "d": today, "u": m["url"]})
        if ch: d["links"], d["stages"] = L, st; patch[d["id"]] = d
    for d in drafts + parl:
        L = d.get("links") or {}
        if L.get("arlis"): continue
        m = unique_match(d["title"], [a for a in laws if (a.get("published") or "") >= (d.get("published") or "")])
        if m:
            L["arlis"] = m["id"]; d["links"] = L
            d["stages"] = (d.get("stages") or []) + [{"s": "Ընդունվել և հրապարակվել է", "d": m.get("published") or today, "u": m["url"], "f": m.get("start_date")}]
            patch[d["id"]] = d
    for i, r in patch.items():
        q = requests.patch(f"{SB}/rest/v1/legal_items?id=eq.{i}", timeout=60, headers=H(),
                           json={"stage": r.get("stage") or "", "stages": r.get("stages") or [], "links": r.get("links") or {}})
        if not q.ok: print("stage patch", i, q.status_code, q.text[:200], file=sys.stderr)
    print(f"stages: {len(patch)} items updated")
    return len(patch)


# ---------- AI ----------
PROMPT = """You screen Armenian legal and tax news for accountants, tax consultants and public-procurement consultants in Armenia.
Items come from e-draft.am (drafts in public discussion), parliament.am (bills in the National Assembly), src.am (State Revenue Committee news) and arlis.am (acts already adopted and published: laws, government decisions, ministerial orders; "-Ա" acts are individual decisions and are rarely relevant).
For every item decide:
- rel: true only if it changes or proposes to change rules an accountant or a business must follow or plan for: taxes (VAT, profit, income, turnover, excise, property, tax administration, e-invoicing, cash registers, tax reporting), labor law and payroll, social/pension contributions, refunds of social expenses through the income-tax declaration, financing, accounting and reporting rules for state and community educational institutions (nationwide acts only), accounting and financial reporting standards, audit, customs, public procurement rules, business licensing or registration, financial sanctions, state support programmes for businesses. Press releases about meetings, visits, trainings, awards, seizures, crime cases, charity, a single community's budget, zoning or local rules, building or energy norms, and personnel appointments are NOT relevant.
- topics: subset of ["tax","labor","accounting","customs","procurement","social","socexp","edu","business"]
  social = social (funded pension) contributions withheld from pay; socexp = refunds of individuals' social expenses (education, health, dental care, health insurance, family members) claimed in the annual income-tax declaration, Government decision N 1067-Ն of 29.06.2023 and its amendments;
  edu = educational institutions (schools, kindergartens, colleges): how they are financed from the state budget (Government decision N 850-Ն of 26.06.2025 and its amendments, coefficients, norms, per-class financing), and every nationwide rule on public-sector accounting and reporting or on public-sector accountants (standards, reports, qualification, registers), because these apply to schools too. Nationwide acts only; one community's decision about its own kindergarten is NOT relevant
- imp: 1 (minor or technical), 2 (useful to know), 3 (important: many businesses must act or rates/deadlines change)
- sum: 2-3 short sentences in plain Armenian: what changes, for whom, from when (if stated). Do not invent facts that are not in the text. Empty string if rel is false.
Answer ONLY with a JSON array: [{"i":0,"rel":true,"topics":["tax"],"imp":2,"sum":"..."}, ...] with one object per item, same i."""


def judge(items):
    if not KEY:
        print("no ANTHROPIC_API_KEY: items stored without AI judgement", file=sys.stderr); return
    for b in range(0, len(items), 12):
        batch = items[b:b + 12]
        body = [dict(i=i, source=x["source"], type=x["kind"], area=x["area"], agency=x["agency"], title=x["title"],
                     tags=x.get("tags", []), text=x["descr"][:1800]) for i, x in enumerate(batch)]
        for attempt in range(3):
            try:
                res = requests.post("https://api.anthropic.com/v1/messages", timeout=180, headers={
                    "x-api-key": KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                    json=dict(model=MODEL, max_tokens=6000, system=[{"type": "text", "text": PROMPT, "cache_control": {"type": "ephemeral"}}],
                              messages=[{"role": "user", "content": json.dumps(body, ensure_ascii=False)}]))
                res.raise_for_status()
                txt = "".join(c.get("text", "") for c in res.json().get("content", []) if c.get("type") == "text")
                arr = json.loads(re.search(r"\[.*\]", txt, re.S).group(0))
                for a in arr:
                    x = batch[int(a["i"])]
                    x["relevant"] = bool(a.get("rel"))
                    x["topics"] = [t for t in a.get("topics", []) if t in TOPICS]
                    x["importance"] = max(1, min(3, int(a.get("imp") or 1)))
                    x["summary_hy"] = (a.get("sum") or "").strip()[:900]
                    x["ai"] = True
                break
            except Exception as ex:
                print("claude error:", str(ex)[:200], file=sys.stderr); time.sleep(8 * (attempt + 1))


def collect():
    parl = collect_parl()
    known = set() if DRY or not parl else {r["ext_id"] for r in sb_get("legal_items?select=ext_id&source=eq.parl")}
    today = dt.date.today().isoformat()
    for x in parl: x["stages"] = [{"s": x["stage"], "d": today}] if x["stage"] else []
    items = collect_edraft() + collect_src() + collect_arlis() + [x for x in parl if x["ext_id"] not in known]
    for x in items:
        x.setdefault("relevant", None); x.setdefault("topics", []); x.setdefault("importance", None)
        x.setdefault("summary_hy", ""); x.setdefault("ai", False)
        x.setdefault("stage", ""); x.setdefault("stages", [])          # every row of a batch insert needs the same keys
        if x["source"] == "edraft" and community_noise(x):
            x.update(relevant=False, ai=False)
        if x["source"] == "arlis" and ARLIS_LOCAL.search(x["agency"]):
            x.update(relevant=False, ai=False)   # local councils and Yerevan acts
    judge([x for x in items if x["relevant"] is None])
    old_cut = (dt.date.today() - dt.timedelta(days=21)).isoformat()
    for x in items:
        x["collected"] = dt.date.today().isoformat()
        if x["source"] == "parl" and x.get("published") and x["published"] < old_cut:
            x["collected"] = x["published"]     # bills submitted long ago (first run) are stored for following, not sent as news
    if DRY:
        for x in items: print(json.dumps({k: x[k] for k in ("source", "ext_id", "kind", "agency", "area", "start_date", "end_date", "tags", "relevant", "importance", "topics", "title", "summary_hy")}, ensure_ascii=False))
        return
    if items: sb_upsert(items)
    try: update_stages(parl)
    except Exception as ex: print("stages failed:", ex, file=sys.stderr)
    rel = [x for x in items if x.get("relevant")]
    proc = [x for x in rel if "procurement" in (x.get("topics") or []) and (x.get("importance") or 0) >= 2]
    if proc: alert_procurement(proc)
    print(f"stored {len(items)} items, relevant {len(rel)}")
    for x in rel: print(" +", x["source"], x["ext_id"], x["importance"], ",".join(x["topics"]), x["title"][:90])


# ---------- e-mail block (also used by notify.py) ----------
def block_html(items, e=html.escape, ink="#14213d", mute="#5b6475", red="#c8321e", violet="#4b3aa8", rule="#e4e7ee", follow=None):
    rows = []
    for x in items:
        tps = " · ".join(TOPICS[t] for t in x.get("topics") or [] if t in TOPICS)
        src = {"edraft": "Նախագիծ · e-draft.am", "arlis": "Ընդունված ակտ · arlis.am", "parl": "Նախագիծ · Ազգային ժողով"}.get(x["source"], "ՊԵԿ")
        when = ""
        if x.get("end_date"): when = f" · առաջարկներ մինչև {x['end_date'][8:10]}.{x['end_date'][5:7]}"
        if x["source"] == "arlis" and x.get("start_date"): when = f" · ուժի մեջ՝ {x['start_date'][8:10]}.{x['start_date'][5:7]}.{x['start_date'][:4]}"
        if x["source"] == "parl" and x.get("stage"): when = f" · {x['stage']}"
        fl = (f'<div style="margin-top:6px;font-size:13px"><a href="{e(follow)}?law={x["id"]}" style="color:{violet};font-weight:600">🔔 Հետևել նախագծի ընթացքին</a></div>'
              if follow and x.get("id") and x["source"] in ("edraft", "parl") else "")
        edge = red if x.get("importance") == 3 else violet
        rows.append(f'<tr><td style="padding:12px 0;border-bottom:1px solid {rule}">'
                    f'<div style="border-left:3px solid {edge};padding-left:12px">'
                    f'<div style="font-size:12px;color:{mute}">{e(src)}{(" · " + e(x["agency"])) if x.get("agency") and x["source"] != "src" else ""}{e(when)}</div>'
                    f'<a href="{e(x["url"])}" style="color:{ink};font-weight:700;font-size:15px;text-decoration:none">{e(x["title"])}</a>'
                    + (f'<div style="font-size:12px;color:{violet};margin-top:2px">{e(tps)}</div>' if tps else '') +
                    f'<p style="margin:6px 0 0;font-size:14px;line-height:1.5">{e(x.get("summary_hy") or "")}</p>{fl}</div></td></tr>')
    return f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0">{"".join(rows)}</table>'


def alert_procurement(items):
    """New procurement-law drafts or SRC news: tell the admins at once (the product itself depends on these rules)."""
    try:
        sys.argv = ["notify.py", dt.date.today().isoformat()]
        import notify as N
        inner = N.section(f"Գնումների ոլորտի նոր նախագծեր և փոփոխություններ ({len(items)})", block_html(items))
        body = N.shell("hy", "Գնումների օրենսդրություն. նոր նախագիծ", "Ստուգեք՝ արդյոք պետք է թարմացնել GnumnerAI-ը", inner, "GnumnerAI · ադմինի ծանուցում")
        txt = "\n\n".join(f"{x['title']}\n{x.get('summary_hy') or ''}\n{x['url']}" for x in items)
        for a in [a.strip() for a in os.environ.get("ADMIN_EMAIL", "").split(",") if a.strip()]:
            N.send_mail(a, f"GnumnerAI · Գնումների օրենսդրություն. {len(items)} նոր նախագիծ", body, txt, f"{N.site('hy')}/admin.html")
        print("procurement alert sent:", len(items))
    except Exception as ex:
        print("procurement alert failed:", ex, file=sys.stderr)


def preview(days=7):
    since = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    items = sb_get(f"legal_items?select=*&relevant=is.true&importance=gte.2&collected=gte.{since}&order=importance.desc,published.desc&limit=60")
    allc = sb_get(f"legal_items?select=id&collected=gte.{since}")
    sys.argv = ["notify.py", dt.date.today().isoformat()]
    import notify as N
    inner = N.section(f"Օրենսդրական փոփոխություններ ({len(items)})",
                      block_html(items) if items else '<p style="margin:0">Այս ընթացքում հաշվապահներին վերաբերող նոր նախագիծ կամ փոփոխություն չի գտնվել։</p>')
    note = (f'<p style="margin:14px 0 0;font-size:13px;color:{N.MUTE}">Փորձնական նամակ միայն ադմինի համար։ Ստուգվել է {len(allc)} նյութ '
            f'(e-draft.am-ի նախագծեր և ՊԵԿ-ի նորություններ), AI-ն ընտրել է {len(items)}-ը։</p>')
    body = N.shell("hy", "Օրենսդրական փոփոխություններ՝ հաշվապահների համար", f"Վերջին {days} օր", inner + note,
                   "GnumnerAI · Խորհրդատու և Խորհրդատու PRO փաթեթների նոր բաժնի նախադիտում")
    txt = "\n\n".join(f"{x['title']}\n{x.get('summary_hy') or ''}\n{x['url']}" for x in items)
    to = [a.strip() for a in os.environ.get("ADMIN_EMAIL", "").split(",") if a.strip()]
    for a in to:
        ok = N.send_mail(a, f"GnumnerAI · Օրենսդրական փոփոխություններ (նախադիտում) · {len(items)}", body, txt, f"{N.site('hy')}/account.html")
        print("preview to", a.split("@")[0][:3] + "…", "ok" if ok else "FAILED")


RETAG = {"socexp": ["սոցիալական ծախս", "1067-Ն", "սոցծախս", "ծախսերի փոխհատուց"],
         "edu": ["850-Ն", "հանրակրթական", "ուսումնական հաստատություն", "նախադպրոցական", "մանկապարտեզ", "քոլեջ",
                 "հանրային հատվածի հաշվապահ", "հանրային հատվածի հաշվառ"]}
RETAG_WORDS = [w for ws in RETAG.values() for w in ws]
def retag():
    """One-off: topics added later (RETAG) are added to the stored items that match their words, after a new judgement."""
    flt = ",".join(f"{c}.ilike.*{w}*" for w in RETAG_WORDS for c in ("title", "descr", "summary_hy"))
    items = sb_get(f"legal_items?select=id,source,kind,area,agency,title,tags,descr,relevant,topics&or=({flt})&limit=300")
    print(f"retag: {len(items)} matching items")
    for x in items:
        x["descr"] = x.get("descr") or ""; x["tags"] = x.get("tags") or []
        x["kind"] = x.get("kind") or ""; x["area"] = x.get("area") or ""; x["agency"] = x.get("agency") or ""
    old = {x["id"]: (x.get("relevant"), list(x.get("topics") or [])) for x in items}
    judge(items)
    n = 0
    for x in items:
        # only ADD the new topics: the earlier judgement (relevance, other topics, summary) stays as it was
        was_rel, was_t = old[x["id"]]
        add = [t for t in x.get("topics") or [] if t in RETAG and t not in was_t]
        if not x.get("ai") or not add: continue
        upd = {"topics": was_t + add}
        if not was_rel: upd.update(relevant=True, importance=x["importance"], summary_hy=x["summary_hy"])
        if DRY: print(" ", x["id"], old[x["id"]], "->", upd, x["title"][:80]); continue
        q = requests.patch(f"{SB}/rest/v1/legal_items?id=eq.{x['id']}", timeout=60, headers=H(), json=upd)
        if q.ok: n += 1
        else: print("retag patch", x["id"], q.status_code, q.text[:200], file=sys.stderr)
        print(" ", x["id"], old[x["id"]], "->", upd, x["title"][:80])
    print(f"retag: {n} items got a new topic")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "collect"
    if cmd == "dry": DRY = True; collect()
    elif cmd == "collect": collect()
    elif cmd == "retag": retag()
    elif cmd == "retag-dry": DRY = True; retag()
    elif cmd == "preview": preview(int(sys.argv[2]) if len(sys.argv) > 2 else 7)
    else: print(__doc__)
