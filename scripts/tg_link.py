#!/usr/bin/env python3
"""Link Telegram chats to subscribers.

A subscriber opens t.me/<bot>?start=<tg_token> from the sign-up page or their account page. Telegram delivers
"/start <tg_token>" to the bot; this script (run every 5 minutes by GitHub Actions) reads pending
updates, stores the chat id on the subscriber with that token and confirms in the chat.
"/stop" unlinks the chat.

Environment: TELEGRAM_BOT_TOKEN, SUPABASE_URL, SUPABASE_SERVICE_KEY, BRAND (optional)
"""
import base64, os, re, sys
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
    "hello": "Բարև։ Սա {b}-ի բոտն է։ Միացնելու համար բացեք Ձեր էջը կայքում և սեղմեք «Միացնել Telegram»։\n"
             "Здравствуйте! Это бот {b}. Чтобы подключиться, откройте личный кабинет на сайте и нажмите «Подключить Telegram».\n"
             "Hi! This is the {b} bot. To connect, open your account on the site and click \"Connect Telegram\".",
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


def main():
    if not (TG and SB and SKEY):
        print("tg_link: secrets not set - skipped"); return 0
    me = TGS.get(f"https://api.telegram.org/bot{TG}/getMe", timeout=30).json()
    if not me.get("ok"):   # a wrong or revoked token must fail the run, not pass silently
        print("tg_link: Telegram rejected the bot token:", me.get("description")); return 1
    print("tg_link: bot @" + me["result"].get("username", "?"))
    try: bootstrap(me["result"])
    except Exception as ex: print("tg_link: setup step failed:", type(ex).__name__, str(ex)[:150].replace(TG or "-", "***"))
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
        elif text.startswith("/start"):
            say(chat, MSG["hello"].format(b=BRAND))
    if last is not None:  # mark processed
        TGS.get(f"https://api.telegram.org/bot{TG}/getUpdates", params={"offset": last + 1, "timeout": 0}, timeout=60)
    print("tg_link:", len(ups), "updates")
    return 0


if __name__ == "__main__":
    sys.exit(main())
