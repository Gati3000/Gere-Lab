// V 0.4 Ready
const Common = (() => {
  const get = (k, d) => { try { return localStorage.getItem(k) || d; } catch (e) { return d; } };
  const put = (k, v) => { try { localStorage.setItem(k, v); } catch (e) {} };
  let lang = get("lang", "pl"), theme = get("theme", "dark");
  const dict = {};
  const native = window.fetch.bind(window);
  let pending = 0, timer = null, ring = null;
  function spin() {
    if (!pending) { clearTimeout(timer); timer = null; if (ring) ring.hidden = true; return; }
    if (timer) return;
    timer = setTimeout(() => {
      if (!ring) { ring = document.createElement("div"); ring.className = "spinner"; ring.setAttribute("role", "status"); document.body.appendChild(ring); }
      ring.hidden = false;
    }, 250);
  }
  window.fetch = (...args) => { pending++; spin(); return native(...args).finally(() => { pending--; spin(); }); };
  const t = k => (dict[lang] && dict[lang][k]) || (dict.en && dict.en[k]) || k;
  async function load(code) {
    if (dict[code]) return;
    try { const r = await fetch("/Language/" + code + ".json", { cache: "no-store" }); dict[code] = await r.json(); }
    catch (e) { dict[code] = {}; console.error("lang load failed:", code, e); }
  }
  function apply() {
    document.documentElement.setAttribute("data-theme", theme);
    document.documentElement.lang = lang;
    document.querySelectorAll("[data-i18n]").forEach(e => e.textContent = t(e.dataset.i18n));
    document.querySelectorAll("[data-i18n-ph]").forEach(e => e.placeholder = t(e.dataset.i18nPh));
    const tb = document.getElementById("themeBtn"); if (tb) tb.textContent = theme === "dark" ? t("light") : t("dark");
    const ls = document.getElementById("langSel"); if (ls) ls.value = lang;
    document.dispatchEvent(new Event("uichange"));
  }
  async function version() {
    const v = document.getElementById("ver"); if (!v) return;
    try { const r = await fetch("/api/release", { cache: "no-store" }); const d = await r.json(); v.textContent = d.version ? "V " + d.version : ""; }
    catch (e) { console.error("version load failed:", e); }
  }
  async function init() {
    document.documentElement.setAttribute("data-theme", theme);
    const tb = document.getElementById("themeBtn"), ls = document.getElementById("langSel");
    if (tb) tb.onclick = () => { theme = theme === "dark" ? "light" : "dark"; put("theme", theme); apply(); };
    if (ls) ls.onchange = async () => { lang = ls.value; put("lang", lang); await load(lang); apply(); };
    await Promise.all([load("en"), load(lang)]);
    apply();
    version();
  }
  return { t, init };
})();
