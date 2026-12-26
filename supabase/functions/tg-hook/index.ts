// Telegram webhook: the bot's messages arrive here the moment they are sent, so "Start" from the sign-up page or the
// account page links the chat within seconds instead of waiting for the next GitHub run of scripts/tg_link.py.
// Same rules and texts as tg_link.py: "/start <tg_token>" links the chat, "/stop" unlinks it, a bare "/start" says hello
// (or, to a chat that is already connected, that it is connected). Anything else a connected subscriber writes (a reply to
// an admin's message, e.g. «այո») is kept in tg_replies for admin.html and gets a short "passed to the team" answer; the
// table's trigger starts the GitHub run that tells the admins (v10e-admin-messages.sql). Other commands and strangers: no answer.
// The answer goes back in the webhook response itself (Telegram then sends it), so this function needs no bot token.
// Telegram signs every call with the secret_token tg_link.py chose (app_secrets.tg_hook_secret); anything else gets 401.
// tg_link.py turns the webhook on only after this function answers, and turns it off again if deliveries keep failing.
// Deployed as the Supabase Edge Function "tg-hook" (JWT check off: Telegram cannot send one).
import { createClient } from "npm:@supabase/supabase-js@2";

const SITE = "https://gnumnerai.am";
const BRAND = "GnumnerAI";
const PATH: Record<string, string> = { hy: "", ru: "/ru", en: "/en" };
const APP: Record<string, string> = { hy: "📲 Բացել GnumnerAI", ru: "📲 Открыть GnumnerAI", en: "📲 Open GnumnerAI" };
const MSG = {
  ok: {
    hy: "Պատրաստ է։ {b}-ի առավոտյան ծանուցումները կգան այստեղ։ Անջատելու համար գրեք /stop։",
    ru: "Готово. Утренние уведомления {b} будут приходить сюда. Чтобы отключить, напишите /stop.",
    en: "Done. {b} morning alerts will arrive here. Send /stop to turn them off.",
  } as Record<string, string>,
  bad: "Հղումը չի գործում։ Բացեք Ձեր էջը կայքում և սեղմեք «Միացնել Telegram»-ը նորից։\n" +
    "Ссылка не работает. Откройте личный кабинет и снова нажмите «Подключить Telegram».\n" +
    "This link doesn't work. Open your account on the site and click \"Connect Telegram\" again.",
  stop: {
    hy: "Telegram-ի ծանուցումներն անջատված են։ Կարող եք նորից միացնել Ձեր էջից։",
    ru: "Уведомления в Telegram отключены. Включить снова можно в личном кабинете.",
    en: "Telegram alerts are off. You can turn them back on from your account.",
  } as Record<string, string>,
  linked: {
    hy: "Ձեր Telegram-ն արդեն միացված է {b}-ին։ Առավոտյան ծանուցումները կգան այստեղ։ Անջատելու համար գրեք /stop։",
    ru: "Ваш Telegram уже подключён к {b}. Утренние уведомления будут приходить сюда. Чтобы отключить, напишите /stop.",
    en: "Your Telegram is already connected to {b}. Morning alerts will arrive here. Send /stop to turn them off.",
  } as Record<string, string>,
  hello: "Բարև։ Սա {b}-ի բոտն է։ Միացնելու համար բացեք Ձեր էջը կայքում և սեղմեք «Միացնել Telegram»։\n" +
    "Здравствуйте! Это бот {b}. Чтобы подключиться, откройте личный кабинет на сайте и нажмите «Подключить Telegram».\n" +
    "Hi! This is the {b} bot. To connect, open your account on the site and click \"Connect Telegram\".",
  thanks: {
    hy: "Շնորհակալություն։ Ձեր հաղորդագրությունը փոխանցվեց {b}-ի թիմին։",
    ru: "Спасибо! Ваше сообщение передано команде {b}.",
    en: "Thank you! Your message has been passed to the {b} team.",
  } as Record<string, string>,
};

const sb = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });

let secret = "", secretAt = 0;   // cached for a minute so a flood of bad calls does not hit the database
async function hookSecret() {
  if (Date.now() - secretAt > 60_000) {
    const { data } = await sb.from("app_secrets").select("value").eq("key", "tg_hook_secret").maybeSingle();
    secret = data?.value || "";
    secretAt = Date.now();
  }
  return secret;
}

function same(a: string, b: string) {   // constant-time comparison
  if (!a || a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}

const lang = (rows: { lang?: string }[] | null) => {
  const l = rows && rows[0] && rows[0].lang;
  return l === "hy" || l === "ru" || l === "en" ? l : "hy";
};
const reply = (chat: number, text: string, l?: string) => {
  const body: Record<string, unknown> = { method: "sendMessage", chat_id: chat, text };
  // linked chat: a button that opens the site inside Telegram, already signed in
  if (l) body.reply_markup = { inline_keyboard: [[{ text: APP[l], web_app: { url: `${SITE}${PATH[l]}/tg.html` } }]] };
  return new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
};
const done = () => new Response("ok");
const fail = () => new Response("retry", { status: 500 });   // Telegram keeps the message and tries again

Deno.serve(async (req) => {
  if (req.method !== "POST") return new Response("method", { status: 405 });
  const want = await hookSecret();
  if (!want || !same(req.headers.get("x-telegram-bot-api-secret-token") || "", want)) return new Response("forbidden", { status: 401 });

  let u: { message?: { chat?: { id?: number; type?: string }; text?: string; caption?: string } } = {};
  try { u = await req.json(); } catch { return done(); }
  const m = u.message || {};
  const chat = m.chat?.id;
  const text = (m.text || "").trim();
  if (!chat || m.chat?.type !== "private") return done();

  const tok = text.match(/^\/start\s+([0-9a-f-]{36})$/);
  if (tok) {
    const { data, error } = await sb.from("subscribers").update({ telegram_chat_id: chat }).eq("tg_token", tok[1]).select("lang");
    if (error) return fail();
    if (!data || !data.length) return reply(chat, MSG.bad);
    const l = lang(data);
    return reply(chat, MSG.ok[l].replace("{b}", BRAND), l);
  }
  if (text === "/stop") {
    const { data, error } = await sb.from("subscribers").update({ telegram_chat_id: null }).eq("telegram_chat_id", chat).select("lang");
    if (error) return fail();
    return reply(chat, MSG.stop[lang(data)]);
  }
  if (text.startsWith("/start")) {   // a bare /start: someone already connected is told so, anyone else how to connect
    const { data } = await sb.from("subscribers").select("lang").eq("telegram_chat_id", chat).limit(1);
    if (data && data.length) { const l = lang(data); return reply(chat, MSG.linked[l].replace("{b}", BRAND), l); }
    return reply(chat, MSG.hello.replaceAll("{b}", BRAND));
  }
  if (text.startsWith("/")) return done();
  const { data: subs, error } = await sb.from("subscribers").select("id,lang").eq("telegram_chat_id", chat)
    .order("created_at", { ascending: false }).limit(1);
  if (error) return fail();
  if (!subs || !subs.length) return done();
  const body = (text || (m.caption || "").trim() || "(առանց տեքստի՝ նկար, ֆայլ կամ սթիքեր)").slice(0, 4000);
  const { error: e2 } = await sb.from("tg_replies").insert({ subscriber_id: subs[0].id, chat_id: chat, body });
  if (e2) return fail();
  return reply(chat, MSG.thanks[lang(subs)].replace("{b}", BRAND));
});
