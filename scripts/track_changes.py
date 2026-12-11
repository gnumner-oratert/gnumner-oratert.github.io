#!/usr/bin/env python3
"""Changes in the tenders a subscriber marked «Մասնակցում եմ» (table tracked).

Usage: python3 track_changes.py [DAY]        (DAY = the day whose notices were just fetched; default yesterday)

Every morning, for each open tracked tender:
  - eAuction page: deadline, status, new questions and clarifications, result (winner and price) when finished
  - ARMEPS page:   deadline and new documents (amended invitation, clarifications)
  - any source:    a new notice published on DAY with the same procedure code (e.g. «փոփոխված հրավեր»)
The first check only stores a snapshot (tracked.snap); later checks compare with it and send one separate
e-mail / Telegram message per subscriber. A new deadline is written back to tracked.dl, so the
day-before reminder follows it.
Env: the same as notify.py (SUPABASE_URL, SUPABASE_SERVICE_KEY, BREVO_API_KEY, TELEGRAM_BOT_TOKEN, MAIL_FROM, SITE_URL, BRAND).
DRY_RUN=1 writes the messages to out_mail/ instead of sending; TRACK_JSON=file reads tracked rows from a file.
"""
import datetime as dt, json, os, re, sys, time
from bs4 import BeautifulSoup
import requests
import notify as N
from notify import e, tr, site, lang_of, effective, shell, send_mail, send_tg, sb_get, sb_patch, fmt_day, amd, MUTE, INK, VIOLET, RULE

DRY = N.DRY or bool(os.environ.get("TRACK_JSON"))
FINAL = re.compile(r"Ավարտ|Չկայաց|Չեղարկ|Կասեցված", re.I)
T = {
 "h1": {"hy": "Փոփոխություններ ձեր հետևած մրցույթներում", "ru": "Изменения в тендерах, за которыми вы следите", "en": "Changes in the tenders you follow"},
 "sub": {"hy": "{n} մրցույթ, որոնցում նշել եք «Մասնակցում եմ»", "ru": "Тендеров с пометкой «Участвую»: {n}", "en": "{n} tender(s) you marked “I'm bidding”"},
 "tag_ch": {"hy": "Փոփոխություն", "ru": "Изменение", "en": "Change"},
 "tag_res": {"hy": "Արդյունք", "ru": "Итог", "en": "Result"},
 "dl": {"hy": "⏰ Վերջնաժամկետը փոխվել է՝ <s>{a}</s> → <b>{b}</b>", "ru": "⏰ Срок подачи изменён: <s>{a}</s> → <b>{b}</b>", "en": "⏰ Deadline changed: <s>{a}</s> → <b>{b}</b>"},
 "docs": {"hy": "📄 Հրապարակվել է նոր փաստաթուղթ՝ {d}", "ru": "📄 Опубликован новый документ: {d}", "en": "📄 New document published: {d}"},
 "repost": {"hy": "📄 Հրապարակվել է նոր հայտարարություն նույն ծածկագրով՝ «{s}»", "ru": "📄 Опубликовано новое объявление с тем же кодом: «{s}»", "en": "📄 A new notice with the same code was published: “{s}”"},
 "what": {"hy": "Ինչ է փոխվել (AI համեմատություն, ստուգեք բնօրինակը)՝", "ru": "Что изменилось (сравнение ИИ, сверяйтесь с оригиналом):", "en": "What changed (AI comparison, check the original):"},
 "clar": {"hy": "💬 Նոր հարց և պարզաբանում", "ru": "💬 Новый вопрос и разъяснение", "en": "💬 New question and clarification"},
 "q": {"hy": "Հարց՝", "ru": "Вопрос:", "en": "Question:"},
 "a": {"hy": "Պարզաբանում՝", "ru": "Разъяснение:", "en": "Clarification:"},
 "status": {"hy": "🔄 Կարգավիճակ՝ <b>{s}</b>", "ru": "🔄 Статус: <b>{s}</b>", "en": "🔄 Status: <b>{s}</b>"},
 "res": {"hy": "🏁 Հաղթող՝ <b>{w}</b>, <b>{p}</b>", "ru": "🏁 Победитель: <b>{w}</b>, <b>{p}</b>", "en": "🏁 Winner: <b>{w}</b>, <b>{p}</b>"},
 "res_more": {"hy": "նախահաշիվ՝ {e}, {n} մասնակից", "ru": "смета: {e}, участников: {n}", "en": "estimate {e}, {n} bidders"},
 "res_lots": {"hy": "{n} չափաբաժին, որոնցից {w}-ում հաղթել է {me}", "ru": "лотов: {n}, из них {me} выиграл {w}", "en": "{n} lots, {me} won {w}"},
 "open": {"hy": "Բացել մրցույթը", "ru": "Открыть тендер", "en": "Open the tender"},
 "foot": {"hy": "Ստանում եք, որովհետև այս մրցույթներում նշել եք «Մասնակցում եմ»։ Հետևելը դադարեցնել կարող եք <a href=\"{acc}\">Իմ էջում</a>։",
          "ru": "Вы получили письмо, потому что отметили «Участвую» в этих тендерах. Отключить можно в <a href=\"{acc}\">личном кабинете</a>.",
          "en": "You get this because you marked “I'm bidding” on these tenders. Stop following in <a href=\"{acc}\">your account</a>."},
}
def t(k, lang, **kw): return T[k][lang].format(**kw)


def norm_dl(s):
    """'2026-12-14 16:00:00' or '14/12/2026 16:00' -> '2026-12-14 16:00'."""
    s = (s or "").strip()
    m = re.search(r"(\d{4})-(\d\d)-(\d\d)[ T](\d\d):(\d\d)", s)
    if m: return f"{m[1]}-{m[2]}-{m[3]} {m[4]}:{m[5]}"
    m = re.search(r"(\d\d)/(\d\d)/(\d{4})\s+(\d\d):(\d\d)", s)
    if m: return f"{m[3]}-{m[2]}-{m[1]} {m[4]}:{m[5]}"
    return ""


def show_dl(s, lang):
    return f"{fmt_day(s[:10], lang)}, {s[11:16]}" if len(s) >= 16 else (s or "—")


_G = None
def get(url):
    global _G
    if _G is None:
        sys.argv = sys.argv[:1] + [N.DAY, "/tmp/track"]   # fetch_tenders reads its own arguments on import
        import fetch_tenders as F
        _G = F.get
    return _G(url).text


def probe(url):
    """Current state of a tender page, or None for sources we cannot re-check (gnumner files)."""
    if "eauction.armeps.am" in url:
        soup = BeautifulSoup(get(url), "html.parser")
        f = {}
        for g in soup.select("div.fe_g, div.de_g"):
            k, v = g.select_one(".fe_t, .de_t"), g.select_one(".fe_v, .de_v")
            if k and v: f[k.get_text(" ", strip=True)] = v
        clar = []
        tb = f.get("Պատասխաններ և պարզաբանումներ")
        if tb:
            for tr_ in tb.select("tbody tr"):
                c = [td.get_text(" ", strip=True) for td in tr_.find_all("td")]
                if len(c) >= 3 and (c[0] or c[2]): clar.append([c[0][:600], c[1][:20], c[2][:900]])
        val = lambda k: f[k].get_text(" ", strip=True) if k in f else ""
        tid = re.search(r"tender_(\d+)\.zip", str(soup)) or re.search(r"/tid/(\d+)", url)
        return dict(src="ea", dl=norm_dl(val("Հայտերի ընդունման վերջնաժամկետ")), status=val("Կարգավիճակ"),
                    clar=clar, tid=int(tid.group(1)) if tid else None)
    if "armeps.am/epps" in url:
        rid = re.search(r"resourceId=(\d+)", url)
        if not rid: return None
        rid = rid.group(1)
        tx = BeautifulSoup(get(f"https://armeps.am/epps/cft/prepareViewCfTWS.do?resourceId={rid}"), "html.parser").get_text(" ")
        m = re.search(r"Time-limit for receipt of tenders[^:]*:\s*(\d\d/\d\d/\d{4}\s+\d\d:\d\d)", tx)
        soup = BeautifulSoup(get(f"https://armeps.am/epps/cft/listContractDocuments.do?resourceId={rid}"), "html.parser")
        docs = []
        for a in soup.select("a[onclick*=downloadDocForAnonymous]"):
            tr_ = a.find_parent("tr")
            title = tr_.find_all("td")[1].get_text(" ", strip=True) if tr_ and len(tr_.find_all("td")) > 1 else ""
            nm = a.get_text(" ", strip=True)
            if nm.lower().endswith(".xml"): continue                     # «Tender Structure XML» changes with every cycle
            docs.append(f"{title[:120]} ({nm[:80]})" if title else nm[:120])
        return dict(src="ar", dl=norm_dl(m.group(1)) if m else "", docs=sorted(set(docs)))
    return None


_LOTS = None
def result(tid, status):
    """Lots of a finished e-auction: from the stored price history, or straight from the page."""
    global _LOTS
    if not tid: return []
    import prices
    if _LOTS is None:
        _LOTS = {}
        for L in prices.all_lots(): _LOTS.setdefault(L["tid"], []).append(L)
    if tid in _LOTS: return _LOTS[tid]
    if not re.search("Ավարտ", status or ""): return []
    try: return prices.detail(tid)[1]
    except Exception as ex:
        print("result", tid, ex, file=sys.stderr); return []


AKEY = os.environ.get("ANTHROPIC_API_KEY", "").strip()
AMODEL = os.environ.get("CLAUDE_MODEL", "") or "claude-haiku-5-5"
DIFF_PROMPT = """You compare two versions of an Armenian public procurement notice: the original invitation and the amended one
(«փոփոխված հրավեր»). You get only the changed passages (lines starting with - were removed, + were added).
List what changed that matters to a supplier preparing a bid: deadlines, quantities, technical specifications, delivery place and time,
qualification or document requirements, guarantees, prices, payment terms. Ignore formatting, numbering and typo fixes.
Answer with JSON only: {"hy": ["..."], "ru": ["..."], "en": ["..."]} - at most 6 short items per language, the same items in each language,
each item states old -> new where both are known. Armenian items use standard procurement terms (պատվիրատու, հայտ, որակավորում, երաշխիք).
If nothing material changed, answer {"hy": [], "ru": [], "en": []}."""
_BODY, _DIFF = {}, {}


def notice_body(url):
    """Stored text of a notice (public.notices.body, kept for the «ask the notice» assistant)."""
    if url not in _BODY:
        try:
            r = sb_get("notices?select=body,day&url=eq." + requests.utils.quote(url, safe="") + "&order=day.asc&limit=1")
            _BODY[url] = (r[0].get("body") or "") if r else ""
        except Exception as ex:
            print("notice body", url[:80], ex, file=sys.stderr); _BODY[url] = ""
    return _BODY[url]


def changed_passages(a, b, limit=14000):
    import difflib
    split = lambda x: [s.strip() for s in re.split(r"(?<=[։:.;])\s+|\n+", x or "") if len(s.strip()) > 3]
    out = [l for l in difflib.unified_diff(split(a), split(b), lineterm="", n=0) if l[:1] in "+-" and not l.startswith(("+++", "---"))]
    return "\n".join(out)[:limit]


def ai_changes(old_url, new_url):
    """What changed between the original and the amended invitation, per language; {} when unknown."""
    k = (old_url, new_url)
    if k in _DIFF: return _DIFF[k]
    _DIFF[k] = {}
    a, b = notice_body(old_url), notice_body(new_url)
    if not (AKEY and a and b): return {}
    ch = changed_passages(a, b)
    if not ch: return {}
    for i in range(2):
        try:
            res = requests.post("https://api.anthropic.com/v1/messages", timeout=120, headers={
                "x-api-key": AKEY, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                json=dict(model=AMODEL, max_tokens=2000, system=DIFF_PROMPT, messages=[{"role": "user", "content": ch}]))
            res.raise_for_status()
            txt = "".join(x.get("text", "") for x in res.json().get("content", []) if x.get("type") == "text")
            j = json.loads(re.search(r"\{.*\}", txt, re.S).group(0))
            _DIFF[k] = {L: [str(x)[:300] for x in (j.get(L) or [])][:6] for L in ("hy", "ru", "en")}
            return _DIFF[k]
        except Exception as ex:
            print("ai diff:", str(ex)[:150], file=sys.stderr); time.sleep(5)
    return {}


def diff(old, new, row, same_code, company):
    """Events between two snapshots, newest state wins."""
    ev = []
    if new.get("dl") and old.get("dl") and new["dl"] != old["dl"]: ev.append(("dl", old["dl"], new["dl"]))
    seen = {(c[0], c[1]) for c in old.get("clar", [])}
    for c in new.get("clar", []):
        if (c[0], c[1]) not in seen: ev.append(("clar", c))
    od = set(old.get("docs", []))
    nd = [d for d in new.get("docs", []) if d not in od]
    if nd: ev.append(("docs", nd))
    if new.get("status") and old.get("status") and new["status"] != old["status"]: ev.append(("status", new["status"]))
    if new.get("lots") and not old.get("lots"): ev.append(("res", new["lots"]))
    for n in same_code:
        if n.get("url") != row["url"] and n.get("url") not in old.get("reposts", []): ev.append(("repost", n, ai_changes(row["url"], n.get("url"))))
    return ev


def ev_html(ev, lang, me):
    out = []
    for x in ev:
        if x[0] == "dl": out.append(t("dl", lang, a=e(show_dl(x[1], lang)), b=e(show_dl(x[2], lang))))
        elif x[0] == "docs": out.append(t("docs", lang, d=e("; ".join(x[1])[:400])))
        elif x[0] == "repost":
            n = x[1]; s = n.get("subj") or n.get("code") or ""
            line = t("repost", lang, s=e(s[:160])) + f' <a href="{e(n.get("url"))}">↗</a>'
            ch = (x[2] if len(x) > 2 else {}).get(lang) or []
            if ch:
                line += (f'<div style="margin-top:6px;font-size:13px"><b>{t("what", lang)}</b>'
                         f'<ul style="margin:4px 0 0;padding-left:18px">{"".join(f"<li>{e(c)}</li>" for c in ch)}</ul></div>')
            else:
                sm = N.summary(n, lang)
                if sm: line += f'<div style="margin-top:6px;font-size:13px;color:{MUTE}">{e(sm[:500])}</div>'
            out.append(line)
        elif x[0] == "clar":
            q, when, a = x[1]
            out.append(t("clar", lang) + (f' <span style="color:{MUTE}">({e(when)})</span>' if when else "")
                       + f'<div style="margin-top:6px;font-size:13px"><b>{t("q", lang)}</b> {e(q[:500])}</div>'
                       + (f'<div style="margin-top:4px;font-size:13px"><b>{t("a", lang)}</b> {e(a[:700])}</div>' if a else ""))
        elif x[0] == "status": out.append(t("status", lang, s=e(x[1])))
        elif x[0] == "res":
            lots = x[1]
            if len(lots) == 1:
                L = lots[0]
                out.append(t("res", lang, w=e(L.get("win") or "—"), p=amd(L.get("wp"), lang))
                           + f' <span style="color:{MUTE}">({t("res_more", lang, e=amd(L.get("est"), lang), n=L.get("n") or "—")})</span>')
            else:
                key = re.sub(r"[^\w]", "", (me or "").upper())
                won = sum(1 for L in lots if key and key in re.sub(r"[^\w]", "", (L.get("win") or "").upper())) if key else 0
                out.append("🏁 " + t("res_lots", lang, n=len(lots), w=won, me=e(me or "—")) + "".join(
                    f'<div style="margin-top:4px;font-size:13px">{e(L.get("lot"))}. {e((L.get("name") or "")[:70])} — <b>{e(L.get("win") or "—")}</b>, {amd(L.get("wp"), lang)}</div>'
                    for L in lots[:8]))
    return out


def card(row, lines, lang, final):
    edge = "#1d7a52" if final else "#c27c0e"
    tag = t("tag_res" if final else "tag_ch", lang)
    items = "".join(f'<div style="font-size:14px;margin-top:10px;padding:9px 12px;background:#f6f5fb;border-radius:8px;line-height:1.5">{l}</div>' for l in lines)
    return (f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin-top:14px;background:#ffffff;border:1px solid {RULE};border-left:4px solid {edge};border-radius:10px"><tr><td style="padding:16px 18px">'
            f'<div style="font-size:12px;color:{MUTE}"><span style="display:inline-block;background:{"#e2f3ea" if final else "#fdf1dc"};color:{edge};font-weight:700;border-radius:99px;padding:2px 9px;margin-right:6px">{tag}</span>{e(row.get("code"))}</div>'
            f'<div style="font-size:17px;font-weight:700;line-height:1.35;margin:8px 0 2px"><a href="{e(row["url"])}" style="color:{INK};text-decoration:none">{e(row.get("subj") or row.get("code"))}</a></div>'
            f'<div style="font-size:14px;color:{MUTE}">{e(row.get("cust"))}</div>{items}'
            f'<div style="margin-top:12px"><a href="{e(row["url"])}" style="display:inline-block;background:{VIOLET};color:#fff;font-weight:700;font-size:14px;border-radius:8px;padding:8px 14px;text-decoration:none">{t("open", lang)}</a></div>'
            '</td></tr></table>')


def tg_text(row, lines, lang):
    plain = lambda h: re.sub(r" *\n *", "\n", re.sub(r"<(?!/?(b|s|a)\b)[^>]+>", " ", re.sub(r"<div[^>]*>", "\n", re.sub(r"<li[^>]*>", "\n• ", h)))).strip()
    return (f"🔔 <b>{e(row.get('subj') or row.get('code'))}</b>\n{e(row.get('cust'))}\n{e(row.get('code'))}\n\n"
            + "\n".join(plain(l) for l in lines) + f'\n\n<a href="{e(row["url"])}">{t("open", lang)}</a>')


def main():
    if not os.environ.get("TRACK_JSON") and not (N.SB and N.SKEY):
        print("track_changes: SUPABASE_URL / SUPABASE_SERVICE_KEY not set - skipped"); return 0
    since = str(N.TODAY - dt.timedelta(days=120))
    if os.environ.get("TRACK_JSON"):
        d = json.load(open(os.environ["TRACK_JSON"], encoding="utf8")); rows, subs = d["tracked"], {s["id"]: s for s in d["subscribers"]}
    else:
        rows = sb_get(f"tracked?select=*&done=is.false&created_at=gte.{since}")
        subs = {s["id"]: s for s in sb_get("subscribers?select=*")} if rows else {}
    try: day = N.day_notices()
    except Exception: day = []
    by_code = {}
    for n in day:
        if n.get("code") and n["code"] != "—": by_code.setdefault(n["code"], []).append(n)
    cache, events, stats = {}, {}, dict(rows=len(rows), checked=0, failed=0, changed=0, sent=0)
    for row in rows:
        s = subs.get(row["subscriber_id"])
        if not s or effective(s) in ("paused", "expired", "blocked"): continue
        url = row["url"]
        if url not in cache:
            try: cache[url] = probe(url); stats["checked"] += 1
            except Exception as ex:
                cache[url] = False; stats["failed"] += 1; print("probe", url[:90], str(ex)[:120], file=sys.stderr)
            time.sleep(0.5)
        new = cache[url]
        if new is False: continue
        new = dict(new or {})
        if new.get("src") == "ea" and (FINAL.search(new.get("status") or "") or (new.get("dl") and new["dl"] < N.NOW)):
            new["lots"] = [{k: L.get(k) for k in ("lot", "name", "win", "wp", "est", "n")} for L in result(new.get("tid"), new.get("status"))]
        old = row.get("snap") or {}
        same = by_code.get(row.get("code") or "", [])
        new["reposts"] = sorted(set(old.get("reposts", [])) | {n.get("url") for n in same if n.get("url") != url})
        ev = diff(old, new, row, same, s.get("company")) if old else []
        patch = {"snap": new}
        if new.get("dl") and new["dl"] != (row.get("dl") or ""):
            patch["dl"] = new["dl"]
            if new["dl"][:10] > str(N.TODAY + dt.timedelta(days=1)): patch["reminded"] = False   # the reminder follows the new deadline
        final = bool(new.get("lots")) or bool(FINAL.search(new.get("status") or ""))
        if final or (row.get("dl") and row["dl"][:10] < str(N.TODAY - dt.timedelta(days=45))): patch["done"] = True
        if ev:
            stats["changed"] += 1
            events.setdefault(s["id"], []).append((row, ev, final))
        if not DRY:
            try: sb_patch(f"tracked?id=eq.{row['id']}", patch)
            except Exception as ex: print("patch", row["id"], ex, file=sys.stderr)
    os.makedirs("out_mail", exist_ok=True)
    for sid, items in events.items():
        s = subs[sid]; lang = lang_of(s)
        cards, msgs = [], []
        for row, ev, final in items:
            lines = ev_html(ev, lang, s.get("company"))
            cards.append(card(row, lines, lang, final)); msgs.append(tg_text(row, lines, lang))
        acc = f"{site(lang)}/account.html"
        h1 = t("h1", lang)
        body = shell(lang, h1, e(t("sub", lang, n=len(items))), "".join(cards), t("foot", lang, acc=acc))
        subject = f"{N.BRAND} · {h1}" + (f" · {items[0][0].get('code')}" if len(items) == 1 else f" · {len(items)}")
        text = subject + "\n\n" + "\n\n".join(re.sub(r"<[^>]+>", "", m) for m in msgs) + "\n\n" + N.regards_text(lang)
        unsub = f"{site(lang)}/unsub.html?t={s.get('unsub_token', '')}"
        if DRY:
            open(os.path.join("out_mail", f"{sid}.track.html"), "w", encoding="utf8").write(body)
            open(os.path.join("out_mail", f"{sid}.track.tg.txt"), "w", encoding="utf8").write("\n---\n".join(msgs))
            stats["sent"] += 1; continue
        ok = True
        if s.get("email_on", True) and s.get("email"): ok = send_mail(s["email"], subject, body, text, unsub) and ok
        if s.get("telegram_chat_id") and N.TG: ok = send_tg(s["telegram_chat_id"], msgs) and ok
        stats["sent"] += 1 if ok else 0
        time.sleep(0.3)
    print("track_changes", N.DAY, stats)
    return 0


if __name__ == "__main__":
    sys.exit(main())
