#!/usr/bin/env python3
"""Alerts about followed competitors (table follows: subscriber_id, sid, name, seen, created_at).

Usage: python3 follow_notify.py [DAY]       (run after `prices.py update`, so the newest e-auction results are stored)

For every follow, the e-auction lots of the last 30 days in which the followed bidder took part (matched by the same
normalized-name id as the competitor history page, prices.sup_id) and that were not reported yet are sent as one
short e-mail / Telegram message per subscriber: who won, at what price, and what the followed bidder offered.
Lots dated before the follow was created are never sent. follows.seen keeps the reported lot keys of the last 30 days.
Env: the same as notify.py. DRY_RUN=1 writes the messages to out_mail/; FOLLOW_JSON=file reads follows and subscribers from a file.
"""
import datetime as dt, json, os, re, sys, time
import notify as N
from notify import e, site, lang_of, effective, shell, send_mail, send_tg, sb_get, sb_patch, fmt_day, amd, MUTE, INK, VIOLET, RULE
from prices import all_lots, sup_key, sup_id, won_ok

DRY = N.DRY or bool(os.environ.get("FOLLOW_JSON"))
DAYS = 30
EA = "https://eauction.armeps.am/hy/public/tender_details/by_title/2/tid/{}/"
T = {
 "h1": {"hy": "Ձեր հետևած մրցակիցների նոր աճուրդները", "ru": "Новые аукционы конкурентов, за которыми вы следите", "en": "New auctions of the competitors you follow"},
 "sub": {"hy": "{n} նոր արդյունք", "ru": "Новых итогов: {n}", "en": "{n} new result(s)"},
 "won": {"hy": "🏆 Հաղթել է՝ <b>{p}</b>", "ru": "🏆 Победил: <b>{p}</b>", "en": "🏆 Won at <b>{p}</b>"},
 "lost": {"hy": "Նրա գինը՝ {mine}։ Հաղթողը՝ <b>{w}</b>, <b>{p}</b>", "ru": "Его цена: {mine}. Победитель: <b>{w}</b>, <b>{p}</b>",
          "en": "Their price: {mine}. Winner: <b>{w}</b>, <b>{p}</b>"},
 "more": {"hy": "նախահաշիվ՝ {est}, {n} մասնակից", "ru": "смета: {est}, участников: {n}", "en": "estimate {est}, {n} bidders"},
 "open": {"hy": "Աճուրդի էջը", "ru": "Страница аукциона", "en": "Auction page"},
 "hist": {"hy": "Մրցակցի պատմությունը", "ru": "История конкурента", "en": "Competitor history"},
 "foot": {"hy": "Ստանում եք, որովհետև հետևում եք այս մրցակիցներին։ Հետևելը դադարեցնել կարող եք <a href=\"{acc}\">Իմ էջում</a>։",
          "ru": "Вы получили письмо, потому что следите за этими конкурентами. Отключить можно в <a href=\"{acc}\">личном кабинете</a>.",
          "en": "You get this because you follow these competitors. Stop following in <a href=\"{acc}\">your account</a>."},
}
def t(k, lang, **kw): return T[k][lang].format(**kw)


def lots_by_bidder(lots, since):
    """sid -> [(lot, the bidder's own price)] for lots dated on or after `since`."""
    out = {}
    for L in lots:
        if (L.get("d") or "") < since: continue
        seen = set()
        for b in L.get("bids") or []:
            if not b or not b[0]: continue
            k = sup_key(b[0])
            if not k or k in seen: continue
            seen.add(k)
            price = b[2] if len(b) > 2 and b[2] else (b[1] if len(b) > 1 else 0)
            out.setdefault(sup_id(k), []).append((L, price or 0))
    return out


def lot_key(L): return f"{L['tid']}:{L.get('lot') or ''}"


def line(L, mine, name, sid, lang):
    win = (L.get("win") or "").strip()
    p = amd(L.get("wp"), lang) if won_ok(L) else "—"
    if win and sup_key(win) and sup_id(sup_key(win)) == sid: s = t("won", lang, p=p)
    elif win: s = t("lost", lang, mine=amd(mine, lang) if mine and (not L.get("est") or mine <= 3 * L["est"]) else "—", w=e(win), p=p)
    else: s = ""
    more = t("more", lang, est=amd(L.get("est"), lang), n=L.get("n") or len(L.get("bids") or []))
    return s, more


def card(name, sid, items, lang):
    rows = ""
    for L, mine in items:
        s, more = line(L, mine, name, sid, lang)
        rows += (f'<div style="font-size:14px;margin-top:10px;padding:9px 12px;background:#f6f5fb;border-radius:8px;line-height:1.5">'
                 f'<a href="{EA.format(L["tid"])}" style="color:{INK};font-weight:700;text-decoration:none">«{e(L.get("name", "")[:90])}»</a>'
                 f'<div style="color:{MUTE};font-size:13px">{e(L.get("buyer", "")[:90])} · {fmt_day(L["d"], lang)}</div>'
                 f'<div style="margin-top:4px">{s}</div><div style="color:{MUTE};font-size:13px">{more}</div></div>')
    hist = f"{site(lang)}/tools.html#rival={sid}"
    return (f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin-top:14px;background:#ffffff;border:1px solid {RULE};border-left:4px solid {VIOLET};border-radius:10px"><tr><td style="padding:16px 18px">'
            f'<div style="font-size:17px;font-weight:700">{e(name)}</div>{rows}'
            f'<div style="margin-top:12px"><a href="{hist}" style="display:inline-block;background:{VIOLET};color:#fff;font-weight:700;font-size:14px;border-radius:8px;padding:8px 14px;text-decoration:none">{t("hist", lang)}</a></div>'
            '</td></tr></table>')


def tg(name, sid, items, lang):
    out = [f"👀 <b>{e(name)}</b>"]
    for L, mine in items[:8]:
        s, more = line(L, mine, name, sid, lang)
        out.append(f'\n«{e(L.get("name", "")[:80])}»\n{e(L.get("buyer", "")[:70])} · {fmt_day(L["d"], lang)}\n{s}\n{more}\n<a href="{EA.format(L["tid"])}">{t("open", lang)}</a>')
    out.append(f'\n<a href="{site(lang)}/tools.html#rival={sid}">{t("hist", lang)}</a>')
    return "\n".join(out)


def main():
    if not os.environ.get("FOLLOW_JSON") and not (N.SB and N.SKEY):
        print("follow_notify: SUPABASE_URL / SUPABASE_SERVICE_KEY not set - skipped"); return 0
    if os.environ.get("FOLLOW_JSON"):
        d = json.load(open(os.environ["FOLLOW_JSON"], encoding="utf8")); rows, subs = d["follows"], {s["id"]: s for s in d["subscribers"]}
    else:
        rows = sb_get("follows?select=*")
        subs = {s["id"]: s for s in sb_get("subscribers?select=*")} if rows else {}
    if not rows: print("follow_notify: no follows"); return 0
    since = str(N.TODAY - dt.timedelta(days=DAYS))
    by = lots_by_bidder(all_lots(), since)
    events, stats = {}, dict(follows=len(rows), sent=0, lots=0)
    for f in rows:
        s = subs.get(f["subscriber_id"])
        if not s or effective(s) in ("paused", "expired", "blocked"): continue
        start = max(since, str(f.get("created_at") or "")[:10])
        seen = set(f.get("seen") or [])
        new = [(L, p) for L, p in by.get(f["sid"], []) if L["d"] >= start and lot_key(L) not in seen]
        if not new: continue
        new.sort(key=lambda x: x[0]["d"], reverse=True)
        events.setdefault(s["id"], []).append((f, new))
        keep = [k for k in seen if k] + [lot_key(L) for L, _ in new]
        recent = {lot_key(L) for L, _ in by.get(f["sid"], [])}           # prune keys older than the window
        if not DRY:
            try: sb_patch(f"follows?subscriber_id=eq.{f['subscriber_id']}&sid=eq.{f['sid']}", {"seen": sorted(k for k in set(keep) if k in recent)})
            except Exception as ex: print("patch", f["sid"], ex, file=sys.stderr)
    os.makedirs("out_mail", exist_ok=True)
    for uid, items in events.items():
        s = subs[uid]; lang = lang_of(s)
        n = sum(len(x) for _, x in items); stats["lots"] += n
        h1 = t("h1", lang)
        body = shell(lang, h1, e(t("sub", lang, n=n)), "".join(card(f.get("name") or "", f["sid"], x[:15], lang) for f, x in items),
                     t("foot", lang, acc=f"{site(lang)}/account.html"))
        msgs = [tg(f.get("name") or "", f["sid"], x, lang) for f, x in items]
        subject = f"{N.BRAND} · {h1}" + (f" · {items[0][0].get('name')}" if len(items) == 1 else "")
        text = subject + "\n\n" + "\n\n".join(re.sub(r"<[^>]+>", "", m) for m in msgs) + "\n\n" + N.regards_text(lang)
        unsub = f"{site(lang)}/unsub.html?t={s.get('unsub_token', '')}"
        if DRY:
            open(os.path.join("out_mail", f"{uid}.follow.html"), "w", encoding="utf8").write(body)
            open(os.path.join("out_mail", f"{uid}.follow.tg.txt"), "w", encoding="utf8").write("\n---\n".join(msgs))
            stats["sent"] += 1; continue
        ok = True
        if s.get("email_on", True) and s.get("email"): ok = send_mail(s["email"], subject, body, text, unsub) and ok
        if s.get("telegram_chat_id") and N.TG: ok = send_tg(s["telegram_chat_id"], msgs) and ok
        stats["sent"] += 1 if ok else 0
        time.sleep(0.3)
    print("follow_notify", N.DAY, stats)
    return 0


if __name__ == "__main__":
    sys.exit(main())
