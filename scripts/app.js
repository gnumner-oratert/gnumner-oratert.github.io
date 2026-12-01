// Shared helpers for every page (built per language from src/app.js)
(function () {
  const A = window.APP;
  // Monitoring plans (flagged notices only); defaults so an older config.js keeps working
  A.PRICES = Object.assign({ watch: 3000, watch_org: 9900 }, A.PRICES);
  A.LAUNCH_PRICES = A.LAUNCH_PRICES && Object.assign({ watch: 2000, watch_org: 6900 }, A.LAUNCH_PRICES);
  A.WATCH_CC = A.WATCH_CC || 5;
  const LANG = "ru";
  window.LANG = LANG;
  const LOCALE = "ru-RU";
  const configured = A.SUPABASE_URL.indexOf("YOUR-PROJECT") < 0 && A.SUPABASE_ANON_KEY.indexOf("YOUR-") < 0;
  window.sb = configured && window.supabase ? window.supabase.createClient(A.SUPABASE_URL, A.SUPABASE_ANON_KEY) : null;

  // Category ids must match scripts/categories.py
  A.CATEGORIES = [
    ["food", "Продукты питания и напитки"],
    ["medical", "Лекарства и медицинские товары"],
    ["it", "Компьютерная техника и ПО"],
    ["telecom", "Связь и интернет"],
    ["works", "Строительные и ремонтные работы"],
    ["materials", "Стройматериалы, электротехника, инструменты"],
    ["design", "Проектирование, экспертиза, технадзор"],
    ["fuel_auto", "Топливо, автомобили, запчасти"],
    ["transport", "Перевозки и транспортные услуги"],
    ["office", "Канцтовары и мебель"],
    ["household", "Хозтовары и клининг"],
    ["security", "Охрана и системы безопасности"],
    ["engineering", "Отопление, кондиционирование, инженерные системы"],
    ["equipment", "Оборудование и бытовая техника"],
    ["events", "Мероприятия, реклама, полиграфия"],
    ["textile", "Одежда, униформа, спортинвентарь"],
    ["services", "Профессиональные услуги"],
    ["agro", "Сельское хозяйство и озеленение"],
    ["other", "Прочее (без категории)"]
  ];
  A.KINDS = [
    ["gnanshum", "Запросы котировок"],
    ["bac", "Открытые конкурсы"],
    ["achurd", "Электронные аукционы"]
  ];
  A.NOTIFY_LANGS = [["hy", "Հայերեն"], ["ru", "Русский"], ["en", "English"]];

  window.fmtNum = n => String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, LANG === "ru" ? "\u00a0" : ",");
  window.amd = n => fmtNum(n) + " драм";
  window.esc = s => String(s ?? "").replace(/\uf6b6/g, "«").replace(/\uf6b7/g, "»").replace(/[\u0000-\u0008\u000b-\u001f\u007f-\u009f\ue000-\uf8ff]/g, "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  window.catName = id => (A.CATEGORIES.find(c => c[0] === id) || [id, id])[1];
  // dates are formatted by hand: some browsers lack Armenian locale data and fall back to Russian
  const MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split(" ");
  window.fmtDate = d => {
    if (!d) return "—";
    const [y, m, day] = String(d).slice(0, 10).split("-").map(Number);
    if (!y || !m || !day) return String(d);
    return `${day} ${MONTHS[m - 1]} ${y} г.`.trim();
  };

  window.checkboxes = (el, list, name, selected) => {
    el.innerHTML = list.map(([id, label]) =>
      `<label class="chk"><input type="checkbox" name="${name}" value="${id}"${selected.includes(id) ? " checked" : ""}><span>${esc(label)}</span></label>`).join("");
  };
  window.checked = (form, name) => [...form.querySelectorAll(`input[name="${name}"]:checked`)].map(i => i.value);
  window.say = (el, text, kind) => { el.className = "msg" + (kind ? " " + kind : ""); el.textContent = text || ""; };

  window.planLabel = p => ({ month: "Месячный", year: "Годовой", consult: "Консультант",
    watch: "Мониторинг (частное лицо)", watch_org: "Мониторинг (организация)" }[p] || p);
  window.isWatch = p => p === "watch" || p === "watch_org";
  // launch price applies to subscribers who signed up among the first LAUNCH_SEATS, for 12 months
  window.hasLaunch = sub => !!(sub && sub.launch && (!sub.launch_until || sub.launch_until >= new Date().toISOString().slice(0, 10)));
  window.priceOf = (p, sub) => (hasLaunch(sub) && A.LAUNCH_PRICES ? A.LAUNCH_PRICES : A.PRICES)[p] || A.PRICES.month;
  window.planPrice = (p, sub) => `${amd(priceOf(p, sub))} (${p === "year" ? "1 год" : "1 месяц"})` +
    (hasLaunch(sub) ? " — стартовая цена" : "");
  // seats left at the launch price (null when unknown)
  window.launchSeats = async (watch) => { if (!sb) return null; const { data, error } = await sb.rpc(watch ? "launch_seats_left_watch" : "launch_seats_left"); return error ? null : data; };
  window.statusLabel = s => ({ trial: "Пробный период", active: "Активна",
    paused: "Приостановлена", expired: "Срок истёк" }[s] || s);

  window.invoiceHtml = (sub) => {
    const P = A.PAYEE;
    return `<dl class="inv">
      <dt>Получатель</dt><dd>${esc(P.name)}</dd>
      <dt>ИНН (ՀՎՀՀ)</dt><dd>${esc(P.tin)}</dd>
      <dt>Банк</dt><dd>${esc(P.bank)}</dd>
      <dt>Счёт</dt><dd>${esc(P.account)}</dd>
      <dt>Сумма</dt><dd>${planPrice(sub.plan, sub)}</dd>
      <dt>Назначение</dt><dd>${sub.tin ? "Уведомления о закупках, ИНН " + esc(sub.tin) : "Уведомления о закупках, " + esc(sub.email)}</dd>
    </dl>
    <p class="small muted">После перевода напишите на ${esc(P.contact)}, и мы активируем подписку в течение одного рабочего дня. Официальный счёт можем отправить по почте.</p>`;
  };

  window.session = async () => sb ? (await sb.auth.getSession()).data.session : null;
  window.phoneOk = p => (p || "").replace(/\D/g, "").length >= 8;
  window.qs = k => new URLSearchParams(location.search).get(k) || "";
  window.notConfigured = "Регистрация пока не подключена. Попробуйте позже или напишите нам.";

  document.addEventListener("DOMContentLoaded", () => {
    const f = document.querySelector("footer");
    if (f) f.innerHTML = `<span>© ${new Date().getFullYear()} ${esc(A.BRAND)}</span>
      <span>Источник данных: gnumner.minfin.am, eauction.armeps.am</span>`;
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
      b.textContent = "Регистрация ещё не подключена: заполните config.js (см. INTEGRATION.md).";
      document.body.prepend(b);
    }
  });
})();
