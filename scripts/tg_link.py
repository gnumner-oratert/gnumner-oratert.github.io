#!/usr/bin/env python3
"""Link Telegram chats to subscribers.

A subscriber opens t.me/<bot>?start=<tg_token> from their account page. Telegram delivers
"/start <tg_token>" to the bot; this script (run every 30 minutes by GitHub Actions) reads pending
updates, stores the chat id on the subscriber with that token and confirms in the chat.
"/stop" unlinks the chat.

Environment: TELEGRAM_BOT_TOKEN, SUPABASE_URL, SUPABASE_SERVICE_KEY, BRAND (optional)
"""
import os, re, sys
import requests

TG = os.environ.get("TELEGRAM_BOT_TOKEN", "")
SB = os.environ.get("SUPABASE_URL", "").rstrip("/")
SKEY = os.environ.get("SUPABASE_SERVICE_KEY", "")
BRAND = os.environ.get("BRAND", "") or "GnumnerAI"
H = {"apikey": SKEY, "Authorization": f"Bearer {SKEY}", "Prefer": "return=representation"}


MSG = {
    "ok": {"hy": "Պատրաստ է։ {b}-ի առավոտյան ծանուցումները կգան այստեղ։ Անջատելու համար գրեք /stop։",
           "ru": "Готово. Утренние уведомления {b} будут приходить сюда. Чтобы отключить, напишите /stop.",
           "en": "Done. {b} morning alerts will arrive here. Send /stop to turn them off."},
    "bad": "Հղումը չի գործում։ Բացեք ձեր էջը կայքում և սեղմեք «Միացնել Telegram»-ը նորից։\n"
           "Ссылка не работает. Откройте личный кабинет и снова нажмите «Подключить Telegram».\n"
           "This link doesn't work. Open your account on the site and click \"Connect Telegram\" again.",
    "stop": {"hy": "Telegram-ի ծանուցումներն անջատված են։ Կարող եք նորից միացնել ձեր էջից։",
             "ru": "Уведомления в Telegram отключены. Включить снова можно в личном кабинете.",
             "en": "Telegram alerts are off. You can turn them back on from your account."},
    "hello": "Բարև։ Սա {b}-ի բոտն է։ Միացնելու համար բացեք ձեր էջը կայքում և սեղմեք «Միացնել Telegram»։\n"
             "Здравствуйте! Это бот {b}. Чтобы подключиться, откройте личный кабинет на сайте и нажмите «Подключить Telegram».\n"
             "Hi! This is the {b} bot. To connect, open your account on the site and click \"Connect Telegram\".",
}


def say(chat, text):
    requests.post(f"https://api.telegram.org/bot{TG}/sendMessage", timeout=30, json={"chat_id": chat, "text": text})


def main():
    if not (TG and SB and SKEY):
        print("tg_link: secrets not set - skipped"); return 0
    me = requests.get(f"https://api.telegram.org/bot{TG}/getMe", timeout=30).json()
    if not me.get("ok"):   # a wrong or revoked token must fail the run, not pass silently
        print("tg_link: Telegram rejected the bot token:", me.get("description")); return 1
    print("tg_link: bot @" + me["result"].get("username", "?"))
    ups = requests.get(f"https://api.telegram.org/bot{TG}/getUpdates", params={"timeout": 0}, timeout=60).json().get("result", [])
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
            say(chat, MSG["ok"][lang].format(b=BRAND) if rows else MSG["bad"])
        elif text == "/stop":
            r = requests.patch(f"{SB}/rest/v1/subscribers?telegram_chat_id=eq.{chat}", json={"telegram_chat_id": None}, headers=H, timeout=30)
            rows = r.json() if r.ok else []
            lang = rows[0].get("lang") if rows and rows[0].get("lang") in ("hy", "ru", "en") else "hy"
            say(chat, MSG["stop"][lang])
        elif text.startswith("/start"):
            say(chat, MSG["hello"].format(b=BRAND))
    if last is not None:  # mark processed
        requests.get(f"https://api.telegram.org/bot{TG}/getUpdates", params={"offset": last + 1, "timeout": 0}, timeout=60)
    print("tg_link:", len(ups), "updates")
    return 0


if __name__ == "__main__":
    sys.exit(main())
