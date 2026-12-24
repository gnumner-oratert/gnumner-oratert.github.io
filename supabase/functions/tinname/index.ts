// contracts.html: the buyer types the supplier's tax ID (ՀՎՀՀ) and gets the company name.
// Sources, in order: tin_cache, our own accounts whose tax ID was checked, the state register e-register.moj.am
// (the same pages scripts/verify_tin.py reads). Signed-in users only, 60 register lookups per user per day.
// Deployed as the Supabase Edge Function "tinname" (JWT check off: the function checks the user itself). See v9v-tin-lookup.sql.
import { createClient } from "npm:@supabase/supabase-js@2";

const ORIGINS = ["https://gnumner-oratert.github.io", "https://gnumnerai.am", "https://www.gnumnerai.am"];
const REG = "https://e-register.moj.am";
const UA = { "User-Agent": "Mozilla/5.0 (GnumnerAI supplier tax-ID lookup)" };
const LIMIT = 60;

function cors(req: Request) {
  const o = req.headers.get("origin") || "";
  return { "Access-Control-Allow-Origin": ORIGINS.includes(o) ? o : ORIGINS[0], "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Access-Control-Allow-Headers": "authorization, apikey, content-type, x-client-info", "Vary": "Origin" };
}
const json = (req: Request, status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { ...cors(req), "Content-Type": "application/json" } });
const unescape = (s: string) => s.replace(/<[^>]+>/g, " ").replace(/&quot;/g, '"').replace(/&#0?39;|&apos;/g, "'").replace(/&laquo;/g, "«")
  .replace(/&raquo;/g, "»").replace(/&nbsp;/g, " ").replace(/&#(\d+);/g, (_, n) => String.fromCharCode(+n)).replace(/&amp;/g, "&").replace(/\s+/g, " ").trim();

async function get(url: string) {
  for (let i = 0; i < 2; i++) {
    try {
      const r = await fetch(url, { headers: UA, signal: AbortSignal.timeout(15000) });
      if (r.ok) return await r.text();
    } catch (_) { /* retry */ }
  }
  return null;
}
async function register(tin: string): Promise<{ found: boolean; name: string } | null> {
  const page = await get(`${REG}/hy/search/companies?query=${tin}`);
  if (page === null) return null;
  const hits = [...page.matchAll(/<a href="(\/hy\/companies\/\d+)">\s*<h4>([\s\S]*?)<\/h4>/g)].slice(0, 3);
  for (const [, href, name] of hits) {
    const card = await get(REG + href);
    if (card === null) return null;
    const m = card.match(/<dt>\s*ՀՎՀՀ\s*<\/dt>\s*<dd>\s*(\d+)\s*<\/dd>/);
    if (m && m[1] === tin) return { found: true, name: unescape(name) };
  }
  return { found: false, name: "" };
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response(null, { status: 204, headers: cors(req) });
  if (req.method !== "POST") return json(req, 405, { error: "method" });
  const jwt = (req.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
  const admin = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!);
  const { data: u } = await admin.auth.getUser(jwt);
  if (!u?.user) return json(req, 401, { error: "auth" });
  let tin = "";
  try { tin = String((await req.json()).tin || "").trim(); } catch { return json(req, 400, { error: "bad_request" }); }
  if (!/^\d{8}$/.test(tin)) return json(req, 400, { error: "bad_tin" });

  const { data: c } = await admin.from("tin_cache").select("name,found,checked_at").eq("tin", tin).maybeSingle();
  if (c && (c.found || Date.now() - Date.parse(c.checked_at) < 7 * 864e5)) return json(req, 200, { found: c.found, name: c.name, src: "cache" });

  // our own subscribers and buyers whose tax ID matched the register
  for (const t of ["subscribers", "buyers"]) {
    const { data: rows } = await admin.from(t).select("registry_name").eq("tin", tin).eq("tin_status", "ok").neq("registry_name", "").limit(1);
    if (rows && rows[0]?.registry_name) {
      await admin.from("tin_cache").upsert({ tin, name: rows[0].registry_name, found: true, checked_at: new Date().toISOString() });
      return json(req, 200, { found: true, name: rows[0].registry_name, src: "accounts" });
    }
  }

  const since = new Date(Date.now() - 864e5).toISOString();
  const { count } = await admin.from("tin_lookups").select("id", { count: "exact", head: true }).eq("user_id", u.user.id).gte("created_at", since);
  if ((count || 0) >= LIMIT) return json(req, 429, { error: "limit" });
  await admin.from("tin_lookups").insert({ user_id: u.user.id, tin });
  const r = await register(tin);
  if (r === null) return json(req, 503, { error: "register_unavailable" });
  await admin.from("tin_cache").upsert({ tin, name: r.name, found: r.found, checked_at: new Date().toISOString() });
  return json(req, 200, { ...r, src: "register" });
});
