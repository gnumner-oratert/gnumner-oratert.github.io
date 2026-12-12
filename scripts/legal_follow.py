#!/usr/bin/env python3
"""Stage alerts for followed drafts (table legal_follows: subscriber_id, item_id, seen).

Usage: python3 legal_follow.py [DAY]      (run after `legal.py collect`, which stores the new stages)

legal_items.stages is the history of a draft: parliament.am status changes, the moment an e-draft law draft reaches the
National Assembly, and its publication on arlis.am. Every stage entry after `seen` is sent once, as one short e-mail /
Telegram message per subscriber, then `seen` moves on. DRY_RUN=1 writes the messages to out_mail/.
"""
import os, re, sys, time
import notify as N
from notify import e, site, lang_of, effective, shell, send_mail, send_tg, sb_get, sb_patch, fmt_day, MUTE, INK, VIOLET, RULE

T = {
 "h1": {"hy": "Նոր փուլ ձեր հետևած նախագծերում", "ru": "Новый этап в законопроектах, за которыми вы следите", "en": "New stage in the drafts you follow"},
 "src": {"edraft": "Նախագիծ · e-draft.am", "parl": "Նախագիծ · Ազգային ժողով"},
 "force": {"hy": "ուժի մեջ է մտնում՝ {d}", "ru": "вступает в силу: {d}", "en": "in force from {d}"},
 "open": {"hy": "Բացել", "ru": "Открыть", "en": "Open"},
 "foot": {"hy": "Ստանում եք, որովհետև հետևում եք այս նախագծերին։ Ցուցակը և հետևելը դադարեցնելը՝ <a href=\"{acc}\">Իմ էջում</a>։",
          "ru": "Вы получили письмо, потому что следите за этими законопроектами. Список и отписка — в <a href=\"{acc}\">личном кабинете</a>.",
          "en": "You get this because you follow these drafts. The list and unfollowing are in <a href=\"{acc}\">your account</a>."},
}
def t(k, lang, **kw): return T[k][lang].format(**kw)


def stage_line(st, lang):
    s = e(st.get("s") or "")
    if st.get("f"): s += f' · {t("force", lang, d=fmt_day(st["f"], lang))}'
    if st.get("u"): s += f' <a href="{e(st["u"])}" style="color:{VIOLET}">↗</a>'
    return f'<b>{fmt_day(st["d"], lang)}</b> — {s}' if st.get("d") else s


def card(it, new, lang):
    rows = "".join(f'<li style="margin-top:4px">{stage_line(st, lang)}</li>' for st in new)
    return (f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin-top:14px;background:#ffffff;border:1px solid {RULE};border-left:4px solid {VIOLET};border-radius:10px"><tr><td style="padding:16px 18px">'
            f'<div style="font-size:12px;color:{MUTE}">{e(T["src"].get(it["source"], ""))}</div>'
            f'<a href="{e(it["url"])}" style="color:{INK};font-weight:700;font-size:15px;text-decoration:none">{e(it["title"][:300])}</a>'
            f'<ul style="margin:8px 0 0;padding-left:18px;font-size:14px;line-height:1.5">{rows}</ul></td></tr></table>')


def tg(it, new, lang):
    plain = lambda h: re.sub(r' style="[^"]*"', "", re.sub(r"<(?!/?(b|a)\b)[^>]+>", "", h))   # Telegram: <a href> only
    return (f'⚖️ <b>{e(it["title"][:200])}</b>\n' + "\n".join("• " + plain(stage_line(st, lang)) for st in new)
            + f'\n<a href="{e(it["url"])}">{t("open", lang)}</a>')


def main():
    if not (N.SB and N.SKEY): print("legal_follow: SUPABASE_URL / SUPABASE_SERVICE_KEY not set - skipped"); return 0
    rows = sb_get("legal_follows?select=*")
    if not rows: print("legal_follow: no follows"); return 0
    ids = sorted({r["item_id"] for r in rows})
    items = {i["id"]: i for i in sb_get(f"legal_items?select=id,source,url,title,stage,stages&id=in.({','.join(map(str, ids))})")}
    subs = {s["id"]: s for s in sb_get("subscribers?select=*")}
    events = {}
    for f in rows:
        it, s = items.get(f["item_id"]), subs.get(f["subscriber_id"])
        if not it or not s or effective(s) in ("paused", "expired", "blocked"): continue
        st = it.get("stages") or []
        if len(st) <= (f.get("seen") or 0): continue
        events.setdefault(s["id"], []).append((f, it, st[f.get("seen") or 0:]))
    stats = dict(follows=len(rows), subscribers=len(events), sent=0)
    os.makedirs("out_mail", exist_ok=True)
    for uid, ev in events.items():
        s = subs[uid]; lang = lang_of(s); h1 = t("h1", lang)
        body = shell(lang, h1, "", "".join(card(it, new, lang) for _, it, new in ev), t("foot", lang, acc=f"{site(lang)}/account.html"))
        msgs = [tg(it, new, lang) for _, it, new in ev]
        subject = f"{N.BRAND} · {h1}" + (f" · {ev[0][1]['title'][:70]}" if len(ev) == 1 else "")
        text = subject + "\n\n" + "\n\n".join(re.sub(r"<[^>]+>", "", m) for m in msgs) + "\n\n" + N.regards_text(lang)
        unsub = f"{site(lang)}/unsub.html?t={s.get('unsub_token', '')}"
        if N.DRY:
            open(os.path.join("out_mail", f"{uid}.lawfollow.html"), "w", encoding="utf8").write(body)
            open(os.path.join("out_mail", f"{uid}.lawfollow.tg.txt"), "w", encoding="utf8").write("\n---\n".join(msgs))
            stats["sent"] += 1; continue
        ok = True
        if s.get("email_on", True) and s.get("email"): ok = send_mail(s["email"], subject, body, text, unsub) and ok
        if s.get("telegram_chat_id") and N.TG: ok = send_tg(s["telegram_chat_id"], msgs) and ok
        if ok:
            stats["sent"] += 1
            for f, it, _ in ev:
                try: sb_patch(f"legal_follows?subscriber_id=eq.{uid}&item_id=eq.{it['id']}", {"seen": len(it.get("stages") or [])})
                except Exception as ex: print("patch", it["id"], ex, file=sys.stderr)
        time.sleep(0.3)
    print("legal_follow", stats)
    return 0


if __name__ == "__main__":
    sys.exit(main())
