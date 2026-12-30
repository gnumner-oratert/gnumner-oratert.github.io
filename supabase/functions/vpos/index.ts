// Card payments through Ameriabank vPOS (REST, api/VPOS/<Method>). Called with the user's session from account.html
// (config, init, verify) and admin.html (refund, cancel). Tables and DB functions: supabase/v10h-vpos.sql.
//
// The bank's credentials live only in this function's secrets: VPOS_CLIENT_ID, VPOS_USERNAME, VPOS_PASSWORD, and VPOS_ENV
// ("test" or "prod"). Never in the site, the repository or the browser.
//   test: the bank's test environment (servicestest): only admins see and use it, 10 AMD, OrderID from the range the
//         bank gave (4929001-4930000), nothing is extended. The bank wants 5 successful payments, a refund and a cancel.
//   prod: switched on later, together with the server-side price of each plan; until then init refuses.
// A payment is "paid" only after GetPaymentDetails from the bank says so: the return to BackURL is not signed.
import { createClient } from "npm:@supabase/supabase-js@2";

const ORIGINS = ["https://gnumner-oratert.github.io", "https://gnumnerai.am", "https://www.gnumnerai.am"];
const SITE = "https://gnumnerai.am";
const ENV = (Deno.env.get("VPOS_ENV") || "").trim().toLowerCase() === "prod" ? "prod" : "test";
const BASE = ENV === "prod" ? "https://services.ameriabank.am/VPOS" : "https://servicestest.ameriabank.am/VPOS";
const CID = (Deno.env.get("VPOS_CLIENT_ID") || "").trim();
const USR = (Deno.env.get("VPOS_USERNAME") || "").trim();
const PWD = (Deno.env.get("VPOS_PASSWORD") || "").trim();
const READY = !!(CID && USR && PWD);
const TEST_AMOUNT = 10;
const PATH: Record<string, string> = { hy: "", ru: "/ru", en: "/en" };
const BANK_LANG: Record<string, string> = { hy: "am", ru: "ru", en: "en" };

function cors(req: Request) {
  const o = req.headers.get("origin") || "";
  return {
    "Access-Control-Allow-Origin": ORIGINS.includes(o) ? o : ORIGINS[1],
    "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Access-Control-Allow-Headers": "authorization, apikey, content-type, x-client-info",
    "Vary": "Origin",
  };
}
const json = (req: Request, status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { ...cors(req), "Content-Type": "application/json" } });

type Bank = Record<string, unknown>;
async function bank(method: string, body: Bank): Promise<Bank> {
  const r = await fetch(`${BASE}/api/VPOS/${method}`, {
    method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify(body), signal: AbortSignal.timeout(30000),
  });
  const text = await r.text();
  try { return JSON.parse(text) as Bank; } catch { throw new Error(`bank ${method}: HTTP ${r.status}`); }
}
const s = (v: unknown) => (v === null || v === undefined ? "" : String(v)).trim();
// what we keep of the bank's answer: no credentials ever, the card number only as the bank masks it
const keep = (d: Bank) => {
  const o: Bank = {};
  for (const k of ["ResponseCode", "ResponseMessage", "OrderStatus", "PaymentState", "Amount", "ApprovedAmount", "DepositedAmount",
    "RefundedAmount", "Currency", "DateTime", "OrderID", "CardNumber", "TrxnDescription", "Description", "ActionCode", "PrimaryRC", "rrn"]) {
    if (d[k] !== undefined && d[k] !== null && d[k] !== "") o[k] = d[k];
  }
  return o;
};
// one-stage payment done: approved and money taken (deposited)
const paid = (d: Bank) => s(d.ResponseCode) === "00" && (s(d.OrderStatus) === "2" || s(d.PaymentState).toLowerCase() === "payment_deposited");
const declined = (d: Bank) => s(d.OrderStatus) === "6" || /declin|reject/i.test(s(d.PaymentState));
const why = (d: Bank) => s(d.TrxnDescription) || s(d.ResponseMessage) || s(d.Description) || (s(d.ActionCode) ? `կոդ ${s(d.ActionCode)}` : "");

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response(null, { status: 204, headers: cors(req) });
  if (req.method !== "POST") return json(req, 405, { error: "method" });
  const jwt = (req.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
  const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
  const { data: u } = await db.auth.getUser(jwt);
  if (!u?.user) return json(req, 401, { error: "auth" });
  const asUser = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_ANON_KEY")!, { global: { headers: { Authorization: `Bearer ${jwt}` } }, auth: { persistSession: false } });
  const { data: isAdmin } = await asUser.rpc("is_admin");

  let p: { action?: string; lang?: string; order_id?: number | string; id?: number | string } = {};
  try { p = await req.json(); } catch { return json(req, 400, { error: "bad_request" }); }
  const lang = PATH[p.lang || ""] !== undefined ? (p.lang as string) : "hy";

  if (p.action === "config") {
    // test: admins only; prod: shown once init knows each plan's price (not yet)
    return json(req, 200, { env: ENV, ready: READY, show: READY && ENV === "test" && !!isAdmin, amount: TEST_AMOUNT });
  }
  if (!READY) return json(req, 200, { error: "Քարտով վճարումը դեռ միացված չէ։" });

  try {
    if (p.action === "init") {
      if (ENV !== "test") return json(req, 200, { error: "Քարտով վճարումը դեռ միացված չէ։" });
      if (!isAdmin) return json(req, 403, { error: "Թեստային ռեժիմում քարտով վճարումը հասանելի է միայն ադմիններին։" });
      const { data: sub } = await db.from("subscribers").select("id,plan").eq("id", u.user.id).maybeSingle();
      if (!sub) return json(req, 200, { error: "Բաժանորդային հաշիվը չգտնվեց։" });
      const months = sub.plan === "year" || String(sub.plan || "").endsWith("_y") ? 12 : 1;
      const { data: row, error } = await db.rpc("vpos_new_payment", { p_sub: sub.id, p_env: ENV, p_amount: TEST_AMOUNT, p_plan: sub.plan, p_months: months, p_by: u.user.id }).single();
      if (error || !row) return json(req, 200, { error: error?.message === "test_range_used" ? "Թեստային պատվերների համարները սպառվել են։" : "Չհաջողվեց սկսել վճարումը։" });
      const r = row as { id: number; order_id: number };
      const d = await bank("InitPayment", {
        ClientID: CID, Username: USR, Password: PWD, Amount: TEST_AMOUNT, OrderID: r.order_id, Currency: "051",
        BackURL: `${SITE}${PATH[lang]}/account.html`, Description: `GnumnerAI #${r.order_id}`, Opaque: String(r.id),   // Latin only: the bank page shows Armenian as ????
      });
      const pid = s(d.PaymentID);
      if (s(d.ResponseCode) !== "1" || !pid) {
        await db.from("vpos_payments").update({ status: "failed", reason: (s(d.ResponseMessage) || `InitPayment ${s(d.ResponseCode)}`).slice(0, 300), details: { init: keep(d) }, updated_at: new Date().toISOString() }).eq("id", r.id);
        return json(req, 200, { error: `Բանկը չբացեց վճարումը${s(d.ResponseMessage) ? "՝ " + s(d.ResponseMessage) : ""}։` });
      }
      await db.from("vpos_payments").update({ payment_id: pid, details: { init: keep(d) }, updated_at: new Date().toISOString() }).eq("id", r.id);
      return json(req, 200, { url: `${BASE}/Payments/Pay?id=${encodeURIComponent(pid)}&lang=${BANK_LANG[lang]}`, order_id: r.order_id });
    }

    if (p.action === "verify") {
      const order = Number(p.order_id);
      if (!Number.isFinite(order)) return json(req, 200, { error: "bad_order" });
      const { data: r } = await db.from("vpos_payments").select("*").eq("env", ENV).eq("order_id", order).maybeSingle();
      if (!r || (r.subscriber_id !== u.user.id && !isAdmin)) return json(req, 200, { status: "failed", reason: "Վճարումը չգտնվեց" });
      const done = { env: r.env, amount: Number(r.amount) };
      if (r.status === "paid") {
        const { data: sb } = await db.from("subscribers").select("paid_until").eq("id", r.subscriber_id).maybeSingle();
        return json(req, 200, { status: "paid", ...done, paid_until: r.env === "prod" ? sb?.paid_until : null });
      }
      if (r.status === "refunded" || r.status === "cancelled") return json(req, 200, { status: r.status, ...done });
      if (!r.payment_id) return json(req, 200, { status: "failed", reason: r.reason || "Վճարումը չի սկսվել" });
      const d = await bank("GetPaymentDetails", { PaymentID: r.payment_id, Username: USR, Password: PWD });
      const det = { ...(r.details || {}), check: keep(d) };
      const sameOrder = !s(d.OrderID) || s(d.OrderID) === String(r.order_id);
      const sameAmount = !s(d.Amount) || Number(d.Amount) === Number(r.amount);
      if (paid(d) && sameOrder && sameAmount) {
        const { data: until, error } = await db.rpc("vpos_mark_paid", { p_id: r.id, p_details: det });
        if (error) return json(req, 200, { status: "pending", reason: "Վճարումը ստացվել է, բայց չհաջողվեց գրանցել։ Կապվեք մեզ հետ։" });
        return json(req, 200, { status: "paid", ...done, paid_until: until });
      }
      if (paid(d)) {   // paid, but not what we asked for: keep it for the admins, do not extend
        await db.from("vpos_payments").update({ reason: "Գումարը կամ պատվերը չի համընկնում", details: det, updated_at: new Date().toISOString() }).eq("id", r.id);
        return json(req, 200, { status: "pending", reason: "Վճարումը ստուգվում է։ Կապվեք մեզ հետ, եթե գումարը գանձվել է։" });
      }
      if (declined(d)) {
        const reason = why(d).slice(0, 300) || "Բանկը մերժեց";
        await db.from("vpos_payments").update({ status: "failed", reason, details: det, updated_at: new Date().toISOString() }).eq("id", r.id);
        return json(req, 200, { status: "failed", reason });
      }
      await db.from("vpos_payments").update({ details: det, updated_at: new Date().toISOString() }).eq("id", r.id);
      return json(req, 200, { status: "pending", reason: "Վճարումը դեռ ավարտված չէ" });
    }

    if (p.action === "refund" || p.action === "cancel") {
      if (!isAdmin) return json(req, 403, { error: "Միայն ադմինների համար։" });
      const { data: r } = await db.from("vpos_payments").select("*").eq("id", Number(p.id)).maybeSingle();
      if (!r) return json(req, 200, { error: "Վճարումը չգտնվեց։" });
      if (r.env !== ENV) return json(req, 200, { error: "Այս վճարումը մեկ այլ միջավայրից է։" });
      if (r.status !== "paid" || !r.payment_id) return json(req, 200, { error: "Կարելի է միայն վճարված գործարքի համար։" });
      const refund = p.action === "refund";
      const d = refund
        ? await bank("RefundPayment", { PaymentID: r.payment_id, Username: USR, Password: PWD, Amount: Number(r.amount) })
        : await bank("CancelPayment", { PaymentID: r.payment_id, Username: USR, Password: PWD });
      const det = { ...(r.details || {}), [p.action]: keep(d) };
      if (s(d.ResponseCode) !== "00") {
        await db.from("vpos_payments").update({ details: det, updated_at: new Date().toISOString() }).eq("id", r.id);
        return json(req, 200, { error: `Բանկը մերժեց՝ ${s(d.ResponseMessage) || s(d.ResponseCode) || "անհայտ պատճառ"}` });
      }
      await db.from("vpos_payments").update({
        status: refund ? "refunded" : "cancelled", refunded_amount: refund ? Number(r.amount) : null, details: det, updated_at: new Date().toISOString(),
      }).eq("id", r.id);
      return json(req, 200, { ok: true });
    }
    return json(req, 400, { error: "bad_action" });
  } catch (e) {
    console.error("vpos", p.action, e instanceof Error ? e.message : e);
    return json(req, 200, { error: "Բանկի հետ կապը չստացվեց։ Փորձեք մի փոքր հետո։" });
  }
});
