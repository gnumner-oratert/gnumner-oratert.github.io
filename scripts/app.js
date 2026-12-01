// Shared helpers for every page (built per language from src/app.js)
(function () {
  const A = window.APP;
  // Monitoring plans (flagged notices only); defaults so an older config.js keeps working
  A.PRICES = Object.assign({ watch: 3000, watch_org: 9900 }, A.PRICES);
  A.LAUNCH_PRICES = A.LAUNCH_PRICES && Object.assign({ watch: 2000, watch_org: 6900 }, A.LAUNCH_PRICES);
  A.WATCH_CC = A.WATCH_CC || 5;
  const LANG = "hy";
  window.LANG = LANG;
  const LOCALE = "hy-AM";
  const configured = A.SUPABASE_URL.indexOf("YOUR-PROJECT") < 0 && A.SUPABASE_ANON_KEY.indexOf("YOUR-") < 0;
  window.sb = configured && window.supabase ? window.supabase.createClient(A.SUPABASE_URL, A.SUPABASE_ANON_KEY) : null;

  // Category ids must match scripts/categories.py
  A.CATEGORIES = [
    ["food", "Սննդամթերք և խմիչքներ"],
    ["medical", "Դեղեր և բժշկական ապրանքներ"],
    ["it", "Համակարգչային տեխնիկա և ծրագրեր"],
    ["telecom", "Կապ և ինտերնետ"],
    ["works", "Շինարարական և նորոգման աշխատանքներ"],
    ["materials", "Շինանյութեր, էլեկտրատեխնիկա, գործիքներ"],
    ["design", "Նախագծում, փորձաքննություն, տեխհսկողություն"],
    ["fuel_auto", "Վառելիք, ավտոմեքենաներ, պահեստամասեր"],
    ["transport", "Փոխադրում և տրանսպորտային ծառայություններ"],
    ["office", "Գրասենյակային ապրանքներ և կահույք"],
    ["household", "Տնտեսական ապրանքներ և մաքրման ծառայություններ"],
    ["security", "Պահնորդություն և անվտանգության համակարգեր"],
    ["engineering", "Ջեռուցում, օդորակում, ինժեներական համակարգեր"],
    ["equipment", "Սարքավորումներ և կենցաղային տեխնիկա"],
    ["events", "Միջոցառումներ, գովազդ, տպագրություն"],
    ["textile", "Հագուստ, համազգեստ, սպորտային գույք"],
    ["services", "Մասնագիտական ծառայություններ"],
    ["agro", "Գյուղատնտեսություն և կանաչապատում"],
    ["other", "Այլ (չդասակարգված)"]
  ];
  A.KINDS = [
    ["gnanshum", "Գնանշման հարցումներ"],
    ["bac", "Բաց մրցույթներ"],
    ["achurd", "Էլեկտրոնային աճուրդներ"]
  ];
  A.NOTIFY_LANGS = [["hy", "Հայերեն"], ["ru", "Русский"], ["en", "English"]];

  window.fmtNum = n => String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, LANG === "ru" ? "\u00a0" : ",");
  window.amd = n => fmtNum(n) + " դրամ";
  window.esc = s => String(s ?? "").replace(/\uf6b6/g, "«").replace(/\uf6b7/g, "»").replace(/[\u0000-\u0008\u000b-\u001f\u007f-\u009f\ue000-\uf8ff]/g, "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  window.catName = id => (A.CATEGORIES.find(c => c[0] === id) || [id, id])[1];
  // dates are formatted by hand: some browsers lack Armenian locale data and fall back to Russian
  const MONTHS = "հունվարի փետրվարի մարտի ապրիլի մայիսի հունիսի հուլիսի օգոստոսի սեպտեմբերի հոկտեմբերի նոյեմբերի դեկտեմբերի".split(" ");
  window.fmtDate = d => {
    if (!d) return "—";
    const [y, m, day] = String(d).slice(0, 10).split("-").map(Number);
    if (!y || !m || !day) return String(d);
    return `${day} ${MONTHS[m - 1]} ${y} թ.`.trim();
  };

  window.checkboxes = (el, list, name, selected) => {
    el.innerHTML = list.map(([id, label]) =>
      `<label class="chk"><input type="checkbox" name="${name}" value="${id}"${selected.includes(id) ? " checked" : ""}><span>${esc(label)}</span></label>`).join("");
  };
  window.checked = (form, name) => [...form.querySelectorAll(`input[name="${name}"]:checked`)].map(i => i.value);
  window.say = (el, text, kind) => { el.className = "msg" + (kind ? " " + kind : ""); el.textContent = text || ""; };

  window.planLabel = p => ({ month: "Ամսական", year: "Տարեկան", consult: "Խորհրդատու",
    watch: "Մոնիտորինգ (անհատ)", watch_org: "Մոնիտորինգ (կազմակերպություն)" }[p] || p);
  window.isWatch = p => p === "watch" || p === "watch_org";
  // launch price applies to subscribers who signed up among the first LAUNCH_SEATS, for 12 months
  window.hasLaunch = sub => !!(sub && sub.launch && (!sub.launch_until || sub.launch_until >= new Date().toISOString().slice(0, 10)));
  window.priceOf = (p, sub) => (hasLaunch(sub) && A.LAUNCH_PRICES ? A.LAUNCH_PRICES : A.PRICES)[p] || A.PRICES.month;
  window.planPrice = (p, sub) => `${amd(priceOf(p, sub))} (${p === "year" ? "1 տարի" : "1 ամիս"})` +
    (hasLaunch(sub) ? " — մեկնարկային գին" : "");
  // seats left at the launch price (null when unknown)
  window.launchSeats = async (watch) => { if (!sb) return null; const { data, error } = await sb.rpc(watch ? "launch_seats_left_watch" : "launch_seats_left"); return error ? null : data; };
  window.statusLabel = s => ({ trial: "Փորձաշրջան", active: "Ակտիվ",
    paused: "Դադարեցված", expired: "Ժամկետն անցել է" }[s] || s);

  window.invoiceHtml = (sub) => {
    const P = A.PAYEE;
    return `<dl class="inv">
      <dt>Ստացող</dt><dd>${esc(P.name)}</dd>
      <dt>ՀՎՀՀ</dt><dd>${esc(P.tin)}</dd>
      <dt>Բանկ</dt><dd>${esc(P.bank)}</dd>
      <dt>Հաշվեհամար</dt><dd>${esc(P.account)}</dd>
      <dt>Գումար</dt><dd>${planPrice(sub.plan, sub)}</dd>
      <dt>Նպատակ</dt><dd>${sub.tin ? "Գնումների ծանուցումներ, ՀՎՀՀ " + esc(sub.tin) : "Գնումների ծանուցումներ, " + esc(sub.email)}</dd>
    </dl>
    <p class="small muted">Փոխանցումից հետո գրեք ${esc(P.contact)}, և մեկ աշխատանքային օրվա ընթացքում կակտիվացնենք բաժանորդագրությունը։ Պաշտոնական հաշիվ-ապրանքագիր կարող ենք ուղարկել նաև էլ. փոստով։</p>`;
  };

  window.session = async () => sb ? (await sb.auth.getSession()).data.session : null;
  window.phoneOk = p => (p || "").replace(/\D/g, "").length >= 8;
  window.qs = k => new URLSearchParams(location.search).get(k) || "";
  window.notConfigured = "Գրանցումը դեռ միացված չէ։ Փորձեք ավելի ուշ կամ գրեք մեզ։";

  document.addEventListener("DOMContentLoaded", () => {
    const f = document.querySelector("footer");
    if (f) f.innerHTML = `<span>© ${new Date().getFullYear()} ${esc(A.BRAND)}</span>
      <span>Տվյալների աղբյուրը՝ gnumner.minfin.am, eauction.armeps.am</span>`;
    document.querySelectorAll("[data-brand]").forEach(e => e.textContent = A.BRAND);
    document.querySelectorAll("[data-price]").forEach(e => e.textContent = amd(A.PRICES[e.dataset.price]));
    document.querySelectorAll("[data-launch]").forEach(e => e.textContent = amd((A.LAUNCH_PRICES || A.PRICES)[e.dataset.launch]));
    document.querySelectorAll("[data-seats-total]").forEach(e => e.textContent = A.LAUNCH_SEATS || 50);
    // launch offer: show while seats are left (or when the count is unknown)
    // the main plans and the Monitoring plans have separate seat counts (data-w marks the Monitoring ones)
    for (const w of [false, true]) {
      const sel = x => `[${x}]${w ? "[data-w]" : ":not([data-w])"}`;
      if (document.querySelector(sel("data-launch-box")) && A.LAUNCH_PRICES) launchSeats(w).then(n => {
        document.querySelectorAll(sel("data-launch-box")).forEach(b => b.hidden = n === 0);
        if (n !== null) document.querySelectorAll(sel("data-seats")).forEach(e => e.textContent = n);
        document.querySelectorAll(sel("data-seats-line")).forEach(e => e.hidden = n === null);
      });
    }
    document.querySelectorAll("[data-trial]").forEach(e => e.textContent = A.TRIAL_DAYS);
    document.querySelectorAll("[data-clients]").forEach(e => e.textContent = A.CONSULT_CLIENTS);
    document.querySelectorAll("[data-contact]").forEach(e => e.textContent = A.PAYEE.contact);
    // mobile menu
    const mb = document.querySelector(".menu"), nb = document.getElementById("nav");
    if (mb) mb.onclick = () => { const o = mb.getAttribute("aria-expanded") !== "true"; mb.setAttribute("aria-expanded", o); nb.classList.toggle("open", o); };
    if (!configured && !document.body.dataset.quiet) {
      const b = document.createElement("div"); b.className = "cfg";
      b.textContent = "Գրանցումը դեռ միացված չէ. լրացրեք config.js ֆայլը (տես INTEGRATION.md)։";
      document.body.prepend(b);
    }
  });
})();
