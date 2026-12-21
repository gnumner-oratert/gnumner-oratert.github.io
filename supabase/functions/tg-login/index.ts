// One-tap sign-in from Telegram. The bot's "Open GnumnerAI" button opens tg.html inside Telegram as a Mini App;
// Telegram gives that page a signed description of who opened it (initData). This function checks Telegram's
// Ed25519 signature (no bot token needed: the bot id comes from app_config, Telegram's public key is fixed),
// finds the subscriber whose linked Telegram chat is that user, and returns a one-time sign-in token for them.
// With link_token (the tg_token a new subscriber's sign-up set, see v9q-signup-tg-claim.sql) it instead links that
// subscriber to this Telegram user, so someone who signs up inside the Mini App gets alerts in Telegram at once.
// Deployed as the Supabase Edge Function "tg-login" (JWT check off). Uses the built-in SUPABASE_URL and
// SUPABASE_SERVICE_ROLE_KEY; no other secrets.
import { createClient } from "npm:@supabase/supabase-js@2";

const ORIGINS = ["https://gnumnerai.am", "https://www.gnumnerai.am", "https://gnumner-oratert.github.io"];
const TG_PUBLIC_KEY = "e7bf03a2fa4602af4580703d88dda5bb59f32ed8b02a56c187fe7d34caed242d";   // Telegram production key
const MAX_AGE = 24 * 3600;   // initData older than a day is refused

function cors(req: Request) {
  const o = req.headers.get("origin") || "";
  return {
    "Access-Control-Allow-Origin": ORIGINS.includes(o) ? o : ORIGINS[0],
    "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Access-Control-Allow-Headers": "authorization, apikey, content-type, x-client-info",
    "Vary": "Origin",
  };
}
const json = (req: Request, body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { ...cors(req), "Content-Type": "application/json" } });

const hex = (s: string) => new Uint8Array(s.match(/../g)!.map((b) => parseInt(b, 16)));
function b64url(s: string) {
  s = s.replace(/-/g, "+").replace(/_/g, "/"); while (s.length % 4) s += "=";
  return Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
}

async function verify(initData: string, botId: string) {
  const p = new URLSearchParams(initData);
  const sig = p.get("signature");
  if (!sig) return null;
  const dcs = `${botId}:WebAppData\n` + [...p.entries()]
    .filter(([k]) => k !== "hash" && k !== "signature")
    .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
    .map(([k, v]) => `${k}=${v}`).join("\n");
  const key = await crypto.subtle.importKey("raw", hex(TG_PUBLIC_KEY), { name: "Ed25519" }, false, ["verify"]);
  const ok = await crypto.subtle.verify({ name: "Ed25519" }, key, b64url(sig), new TextEncoder().encode(dcs));
  if (!ok) return null;
  const age = Date.now() / 1000 - Number(p.get("auth_date") || 0);
  if (!(age >= -300 && age < MAX_AGE)) return null;
  try { return JSON.parse(p.get("user") || "null"); } catch { return null; }
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response(null, { status: 204, headers: cors(req) });
  if (req.method !== "POST") return json(req, { error: "method" }, 405);
  let initData = "", linkToken = "";
  try { const b = await req.json(); initData = String(b.initData || ""); linkToken = String(b.link_token || ""); } catch { /* empty */ }
  if (!initData || initData.length > 4096) return json(req, { error: "bad_request" }, 400);

  const sb = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
  const { data: cfg } = await sb.from("app_config").select("value").eq("key", "tg_bot_id").maybeSingle();
  if (!cfg?.value) return json(req, { error: "not_ready" }, 503);

  let user: { id?: number; allows_write_to_pm?: boolean } | null = null;
  try { user = await verify(initData, cfg.value); } catch { user = null; }
  if (!user?.id) return json(req, { error: "bad_signature" }, 401);

  // In a private chat with the bot the chat id equals the Telegram user id.
  if (linkToken) {
    if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(linkToken)) return json(req, { error: "bad_request" }, 400);
    if (!user.allows_write_to_pm) return json(req, { error: "no_write" }, 409);   // the bot may not write to them yet: they press Start
    const { data: other } = await sb.from("subscribers").select("id").eq("telegram_chat_id", user.id).limit(1);
    if (other && other.length) return json(req, { error: "chat_in_use" }, 409);
    const { data: done, error: e1 } = await sb.from("subscribers").update({ telegram_chat_id: user.id })
      .eq("tg_token", linkToken).is("telegram_chat_id", null).select("id");
    if (e1 || !done || done.length !== 1) return json(req, { error: "not_found" }, 404);
    return json(req, { linked: true });
  }
  const { data: subs } = await sb.from("subscribers").select("id,email").eq("telegram_chat_id", user.id).limit(2);
  if (!subs || subs.length !== 1 || !subs[0].email) return json(req, { error: "not_linked" }, 404);

  const { data, error } = await sb.auth.admin.generateLink({ type: "magiclink", email: subs[0].email });
  const token = data?.properties?.hashed_token;
  if (error || !token) return json(req, { error: "link_failed" }, 500);
  return json(req, { token_hash: token });
});
