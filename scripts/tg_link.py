#!/usr/bin/env python3
"""Link Telegram chats to subscribers.

A subscriber opens t.me/<bot>?start=<tg_token> from the sign-up page or their account page. Telegram delivers
"/start <tg_token>" to the bot. Normally Telegram hands it at once to the Supabase Edge Function tg-hook (a webhook),
which links the chat within seconds. This script (run by GitHub Actions, in practice about once an hour) switches that
webhook on once tg-hook answers, and while it is off it does the same work itself: reads pending updates, stores the
chat id on the subscriber with that token and confirms in the chat. "/stop" unlinks the chat.
If webhook deliveries keep failing, it switches the webhook off and polls instead for 6 hours, then tries again.

Environment: TELEGRAM_BOT_TOKEN, SUPABASE_URL, SUPABASE_SERVICE_KEY, BRAND (optional)
"""
import base64, os, re, secrets, sys, time
import requests

TG = os.environ.get("TELEGRAM_BOT_TOKEN", "")
SB = os.environ.get("SUPABASE_URL", "").rstrip("/")
SKEY = os.environ.get("SUPABASE_SERVICE_KEY", "")
BRAND = os.environ.get("BRAND", "") or "GnumnerAI"
H = {"apikey": SKEY, "Authorization": f"Bearer {SKEY}", "Prefer": "return=representation"}
SITE = (os.environ.get("SITE_URL", "") or "https://gnumnerai.am").rstrip("/")
# Telegram reads (getMe, getUpdates, ...) are retried a few times: a brief network hiccup should not fail the run.
# Messages (POST) are not retried, so nobody gets the same message twice.
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
TGS = requests.Session()
TGS.mount("https://api.telegram.org", HTTPAdapter(max_retries=Retry(
    total=3, connect=3, read=3, backoff_factor=3, status_forcelist=(429, 500, 502, 503, 504), allowed_methods=("GET",))))
PATH = {"hy": "", "ru": "/ru", "en": "/en"}
HOOK = f"{SB}/functions/v1/tg-hook"   # the Edge Function that takes Telegram's messages as they come
COOL = 6 * 3600                        # after failing deliveries, poll for this long before trying the webhook again
APP = {"hy": "📲 Բացել GnumnerAI", "ru": "📲 Открыть GnumnerAI", "en": "📲 Open GnumnerAI"}


MSG = {
    "ok": {"hy": "Պատրաստ է։ {b}-ի առավոտյան ծանուցումները կգան այստեղ։ Անջատելու համար գրեք /stop։",
           "ru": "Готово. Утренние уведомления {b} будут приходить сюда. Чтобы отключить, напишите /stop.",
           "en": "Done. {b} morning alerts will arrive here. Send /stop to turn them off."},
    "bad": "Հղումը չի գործում։ Բացեք Ձեր էջը կայքում և սեղմեք «Միացնել Telegram»-ը նորից։\n"
           "Ссылка не работает. Откройте личный кабинет и снова нажмите «Подключить Telegram».\n"
           "This link doesn't work. Open your account on the site and click \"Connect Telegram\" again.",
    "stop": {"hy": "Telegram-ի ծանուցումներն անջատված են։ Կարող եք նորից միացնել Ձեր էջից։",
             "ru": "Уведомления в Telegram отключены. Включить снова можно в личном кабинете.",
             "en": "Telegram alerts are off. You can turn them back on from your account."},
    "linked": {"hy": "Ձեր Telegram-ն արդեն միացված է {b}-ին։ Առավոտյան ծանուցումները կգան այստեղ։ Անջատելու համար գրեք /stop։",
               "ru": "Ваш Telegram уже подключён к {b}. Утренние уведомления будут приходить сюда. Чтобы отключить, напишите /stop.",
               "en": "Your Telegram is already connected to {b}. Morning alerts will arrive here. Send /stop to turn them off."},
    "hello": "Բարև։ Սա {b}-ի բոտն է։ Միացնելու համար բացեք Ձեր էջը կայքում և սեղմեք «Միացնել Telegram»։\n"
             "Здравствуйте! Это бот {b}. Чтобы подключиться, откройте личный кабинет на сайте и нажмите «Подключить Telegram».\n"
             "Hi! This is the {b} bot. To connect, open your account on the site and click \"Connect Telegram\".",
    "thanks": {"hy": "Շնորհակալություն։ Ձեր հաղորդագրությունը փոխանցվեց {b}-ի թիմին։",
               "ru": "Спасибо! Ваше сообщение передано команде {b}.",
               "en": "Thank you! Your message has been passed to the {b} team."},
}


def say(chat, text, lang=None):
    body = {"chat_id": chat, "text": text}
    if lang:   # linked chat: a button that opens the site inside Telegram, already signed in
        body["reply_markup"] = {"inline_keyboard": [[{"text": APP[lang], "web_app": {"url": f"{SITE}{PATH[lang]}/tg.html"}}]]}
    r = requests.post(f"https://api.telegram.org/bot{TG}/sendMessage", timeout=30, json=body)
    if lang and r.status_code == 400: say(chat, text)   # button refused: send the text alone


def upsert(table, key, value):
    return requests.post(f"{SB}/rest/v1/{table}?on_conflict=key", json={"key": key, "value": str(value)}, timeout=30,
                         headers={**H, "Prefer": "resolution=merge-duplicates,return=minimal"})


def bootstrap(me):
    """Settings for one-tap Telegram sign-in and phone notifications. Each step is skipped once done."""
    cfg = requests.get(f"{SB}/rest/v1/app_config?select=key,value", headers=H, timeout=30)
    if not cfg.ok:
        print("tg_link: app_config not ready (run supabase/v9p-push-tg.sql)"); return
    have = {r["key"]: r["value"] for r in cfg.json()}
    if have.get("tg_bot_id") != str(me["id"]):
        upsert("app_config", "tg_bot_id", me["id"])
    if not have.get("vapid_public"):
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives import serialization
        k = ec.generate_private_key(ec.SECP256R1())
        b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
        priv = b64(k.private_numbers().private_value.to_bytes(32, "big"))
        pub = b64(k.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
        if upsert("app_secrets", "vapid_private", priv).ok and upsert("app_config", "vapid_public", pub).ok:
            print("tg_link: push keys created")
    # the menu button next to the message field opens the site inside Telegram
    mb = TGS.get(f"https://api.telegram.org/bot{TG}/getChatMenuButton", timeout=30).json().get("result", {})
    if mb.get("type") != "web_app":
        requests.post(f"https://api.telegram.org/bot{TG}/setChatMenuButton", timeout=30, json={"menu_button": {
            "type": "web_app", "text": "GnumnerAI", "web_app": {"url": f"{SITE}/tg.html"}}})


def tg(method, **body):
    return requests.post(f"https://api.telegram.org/bot{TG}/{method}", json=body, timeout=30).json()


def app_value(table, key):
    """The stored value, "" when there is none, None when the database did not answer."""
    r = requests.get(f"{SB}/rest/v1/{table}?key=eq.{key}&select=value", headers=H, timeout=30)
    if not r.ok: return None
    rows = r.json()
    return rows[0]["value"] if rows else ""


def webhook_on():
    """True when Telegram delivers to tg-hook and deliveries work, so there is nothing to poll."""
    info = TGS.get(f"https://api.telegram.org/bot{TG}/getWebhookInfo", timeout=30).json().get("result") or {}
    url, pending = info.get("url", ""), info.get("pending_update_count", 0)
    if not url: return False
    if url != HOOK:   # someone set a different webhook on purpose: polling would only get errors
        print("tg_link: the bot has another webhook - left alone"); return True
    if pending and time.time() - info.get("last_error_date", 0) < 3600:
        print("tg_link: webhook deliveries fail (" + str(info.get("last_error_message", ""))[:120] + ") - polling for the next 6 hours")
        tg("deleteWebhook", drop_pending_updates=False)   # the waiting messages are picked up by polling below
        upsert("app_config", "tg_hook_off_until", int(time.time() + COOL))
        return False
    print("tg_link: webhook on, messages are handled by tg-hook as they come (waiting now:", pending, ")")
    return True


def webhook_start():
    """Switch the webhook on, but only once tg-hook is deployed and knows the secret Telegram will send."""
    until = app_value("app_config", "tg_hook_off_until")
    if until and until.isdigit() and time.time() < int(until):
        print("tg_link: webhook paused after failures - polling continues"); return
    sec = app_value("app_secrets", "tg_hook_secret")
    if sec is None: return
    if not sec:
        sec = secrets.token_urlsafe(32)
        if not upsert("app_secrets", "tg_hook_secret", sec).ok: return
    good = requests.post(HOOK, json={"update_id": 0}, headers={"X-Telegram-Bot-Api-Secret-Token": sec}, timeout=30)
    stranger = requests.post(HOOK, json={"update_id": 0}, timeout=30)
    if good.status_code != 200 or stranger.status_code != 401:
        print("tg_link: tg-hook not ready (" + str(good.status_code) + "/" + str(stranger.status_code) + ") - polling continues"); return
    r = tg("setWebhook", url=HOOK, secret_token=sec, allowed_updates=["message"], max_connections=10)
    print("tg_link: webhook " + ("on: Telegram now hands messages to tg-hook at once" if r.get("ok") else "refused: " + str(r.get("description"))))


def main():
    if not (TG and SB and SKEY):
        print("tg_link: secrets not set - skipped"); return 0
    me = TGS.get(f"https://api.telegram.org/bot{TG}/getMe", timeout=30).json()
    if not me.get("ok"):   # a wrong or revoked token must fail the run, not pass silently
        print("tg_link: Telegram rejected the bot token:", me.get("description")); return 1
    print("tg_link: bot @" + me["result"].get("username", "?"))
    try: bootstrap(me["result"])
    except Exception as ex: print("tg_link: setup step failed:", type(ex).__name__, str(ex)[:150].replace(TG or "-", "***"))
    try:
        if webhook_on(): return 0
    except Exception as ex: print("tg_link: webhook check failed:", type(ex).__name__, str(ex)[:150].replace(TG or "-", "***"))
    ups = TGS.get(f"https://api.telegram.org/bot{TG}/getUpdates", params={"timeout": 0}, timeout=60).json().get("result", [])
    last = None
    for u in ups:
        last = u["update_id"]
        m = u.get("message") or {}
        chat, text = m.get("chat", {}).get("id"), (m.get("text") or "").strip()
        if not chat: continue
        tok = re.match(r"/start\s+([0-9a-f-]{36})$", text)
        if tok:
            r = requests.patch(f"{SB}/rest/v1/subscribers?tg_token=eq.{tok.group(1)}", json={"telegram_chat_id": chat}, headers=H, timeout=30)
            rows = r.json() if r.ok else []
            lang = rows[0].get("lang") if rows and rows[0].get("lang") in ("hy", "ru", "en") else "hy"
            if rows: say(chat, MSG["ok"][lang].format(b=BRAND), lang)
            else: say(chat, MSG["bad"])
        elif text == "/stop":
            r = requests.patch(f"{SB}/rest/v1/subscribers?telegram_chat_id=eq.{chat}", json={"telegram_chat_id": None}, headers=H, timeout=30)
            rows = r.json() if r.ok else []
            lang = rows[0].get("lang") if rows and rows[0].get("lang") in ("hy", "ru", "en") else "hy"
            say(chat, MSG["stop"][lang])
        elif text.startswith("/start"):   # already connected: say so; anyone else: how to connect
            r = requests.get(f"{SB}/rest/v1/subscribers?telegram_chat_id=eq.{chat}&select=lang&limit=1", headers=H, timeout=30)
            rows = r.json() if r.ok else []
            if rows:
                lang = rows[0].get("lang") if rows[0].get("lang") in ("hy", "ru", "en") else "hy"
                say(chat, MSG["linked"][lang].format(b=BRAND), lang)
            else: say(chat, MSG["hello"].format(b=BRAND))
        elif not text.startswith("/") and m.get("chat", {}).get("type") == "private":   # a reply to us: same as tg-hook
            r = requests.get(f"{SB}/rest/v1/subscribers?telegram_chat_id=eq.{chat}&select=id,lang&order=created_at.desc&limit=1", headers=H, timeout=30)
            rows = r.json() if r.ok else []
            if rows:
                body = (text or (m.get("caption") or "").strip() or "(առանց տեքստի՝ նկար, ֆայլ կամ սթիքեր)")[:4000]
                ins = requests.post(f"{SB}/rest/v1/tg_replies", json={"subscriber_id": rows[0]["id"], "chat_id": chat, "body": body}, headers=H, timeout=30)
                lang = rows[0].get("lang") if rows[0].get("lang") in ("hy", "ru", "en") else "hy"
                if ins.ok: say(chat, MSG["thanks"][lang].format(b=BRAND))
                else: print("tg_link: reply not saved:", ins.status_code, ins.text[:150])
    if last is not None:  # mark processed
        TGS.get(f"https://api.telegram.org/bot{TG}/getUpdates", params={"offset": last + 1, "timeout": 0}, timeout=60)
    print("tg_link:", len(ups), "updates")
    try: webhook_start()
    except Exception as ex: print("tg_link: webhook setup failed:", type(ex).__name__, str(ex)[:150].replace(TG or "-", "***"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
