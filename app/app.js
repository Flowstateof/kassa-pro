const API = "";
let TOKEN = localStorage.getItem("kassa_token") || "";
let ME = null;
let pinForced = false;
let VAT_P = 2;                 // kassa aparatındakı vergi faizi (serverdən gəlir)
let FIS = { mode: "off" };     // kassa aparatının son statusu

const fmt = (n) => (Math.round((n + Number.EPSILON) * 100) / 100).toFixed(2).replace(".", ",") + " ₼";
const fmtQty = (n) => n.toFixed(3).replace(".", ",");
const prodVisual = (p) => p.image ? `<img src="./${p.image}" alt="" loading="lazy">` : iconHTML(p.icon);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, m => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));

async function api(path, opts) {
  const headers = { "Content-Type": "application/json" };
  if (TOKEN) headers["X-Token"] = TOKEN;
  const res = await fetch(API + path, { ...(opts || {}), headers });
  if (res.status === 401) { forceLogout(); throw new Error("Giriş tələb olunur"); }
  if (!res.ok) {
    const e = await res.json().catch(() => ({}));
    const d = e.detail;
    const err = new Error(typeof d === "string" ? d : (d && d.message) || res.statusText);
    err.code = d && d.code; err.status = res.status;
    throw err;
  }
  return res.status === 204 ? null : res.json();
}
const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body || {}) });
const put = (path, body) => api(path, { method: "PUT", body: JSON.stringify(body || {}) });
const del = (path) => api(path, { method: "DELETE" });

function toast(msg) {
  const t = document.getElementById("toast");
  t.textContent = msg; t.classList.remove("hidden");
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.add("hidden"), 2800);
}

function tickClock() {
  const d = new Date(), p = n => String(n).padStart(2, "0");
  const cd = document.getElementById("clock-date");
  if (cd) cd.textContent =`${p(d.getDate())}.${p(d.getMonth() + 1)}.${d.getFullYear()}`;
  document.getElementById("clock").textContent = `${p(d.getHours())}:${p(d.getMinutes())}`;
}
setInterval(tickClock, 1000); tickClock();

/* ---------- PIN pad (login + admin approval) ---------- */
function buildPinKeys(el, state, onConfirm, withConfirm) {
  el.innerHTML = "";
  const keys = withConfirm ? ["1","2","3","4","5","6","7","8","9","⌫","0","✓"] : ["1","2","3","4","5","6","7","8","9","C","0","⌫"];
  keys.forEach(k => {
    const b = document.createElement("button"); b.type = "button"; b.className = "key"; b.textContent = k;
    if (k === "C") { b.title = "Hamısını sil"; b.setAttribute("aria-label", "PIN-i tam sil"); }
    b.addEventListener("click", () => {
      if (k === "⌫") state.value = state.value.slice(0, -1);
      else if (k === "C") state.value = "";
      else if (k === "✓") { if (state.value.length >= 4 && onConfirm) onConfirm(state.value); return; }
      else if (state.value.length < 6) state.value += k;
      renderPinDots(state);
    });
    el.appendChild(b);
  });
}
function renderPinDots(state) {
  const n = Math.max(4, state.value.length);
  state.dotsEl.innerHTML = Array.from({ length: n }).map((_, i) => `<span class="${i < state.value.length ? "on" : ""}"></span>`).join("");
}

/* ---------- auth / login ---------- */
async function initAuth() {
  let users = [];
  try { users = await api("/api/auth/users"); } catch (e) {}
  if (TOKEN) {
    try { const r = await api("/api/auth/me"); ME = r.user; afterLogin(r); return; } catch (e) { TOKEN = ""; localStorage.removeItem("kassa_token"); }
  }
  showLogin(users);
}
function showLogin(users) {
  document.getElementById("login").classList.remove("hidden");
  document.getElementById("login-step-pin").classList.add("hidden");
  document.getElementById("login-step-user").classList.remove("hidden");
  const el = document.getElementById("login-users"); el.innerHTML = "";
  users.forEach(u => {
    const b = document.createElement("button"); b.className = "userbtn";
    b.innerHTML = `<span class="av">${esc(u.name[0])}</span><span><b>${esc(u.name)}</b><small>${u.role === "admin" ? "Admin" : "Kassir"}</small></span>`;
    b.addEventListener("click", () => showPinStep(u));
    el.appendChild(b);
  });
}
function showPinStep(u) {
  document.getElementById("login-step-user").classList.add("hidden");
  document.getElementById("login-step-pin").classList.remove("hidden");
  document.getElementById("login-av").textContent = u.name[0];
  document.getElementById("login-name").textContent = u.name;
  document.getElementById("login-role").textContent = u.role === "admin" ? "Admin" : "Kassir";
  document.getElementById("login-err").textContent = "";
  const state = { value: "", dotsEl: document.getElementById("login-dots") };
  renderPinDots(state);
  buildPinKeys(document.getElementById("login-keys"), state, async (pin) => {
    try {
      const r = await post("/api/auth/login", { user_id: u.id, pin });
      TOKEN = r.token; localStorage.setItem("kassa_token", TOKEN);
      const me2 = await api("/api/auth/me"); afterLogin(me2);
    } catch (e) {
      document.getElementById("login-err").textContent = e.message;
      state.value = ""; renderPinDots(state);
    }
  }, true);
}
document.getElementById("login-back").addEventListener("click", () => initAuth());

function forceLogout() {
  TOKEN = ""; localStorage.removeItem("kassa_token"); ME = null; booted = false;
  document.querySelectorAll(".view").forEach(v => v.classList.add("hidden"));
  document.getElementById("hdr-el").classList.add("hidden");
  initAuth();
}
document.getElementById("lock-btn").addEventListener("click", async () => {
  try { await post("/api/auth/logout"); } catch (e) {}
  forceLogout();
});

function afterLogin(r) {
  ME = r.user;
  document.body.classList.toggle("role-admin", ME.role === "admin");
  document.getElementById("u-av").textContent = ME.name[0];
  document.getElementById("u-name").textContent = ME.name;
  document.getElementById("u-role").textContent = ME.role === "admin" ? "Admin" : "Kassir";
  document.getElementById("u-role").classList.toggle("adm", ME.role === "admin");
  if (r.shift_start) document.getElementById("shift-open").textContent = r.shift_start.slice(11, 16);
  if (r.shop) SHOP_NAME = r.shop;
  document.getElementById("login").classList.add("hidden");
  document.getElementById("hdr-el").classList.remove("hidden");
  if (ME.must_change) { openPinChange(true); return; }
  bootApp();
}
let booted = false;
function bootApp() {
  showView("kassa");
  if (!booted) { booted = true; loadCatalog(); loadParkBadge(); initCatalogSync(); refreshFiscal(); setInterval(() => refreshFiscal(), 30000); }
}

/* ---------- cross-terminal catalog sync ---------- */
let catalogVer = null;
async function initCatalogSync() {
  try { catalogVer = (await api("/api/catalog-version")).v; setTermStatus(true); } catch (e) { setTermStatus(false); }
  setInterval(pollCatalogVersion, 15000);
}
function setTermStatus(ok) {
  const dot = document.getElementById("term-dot"), txt = document.getElementById("term-text");
  if (!dot) return;
  dot.classList.toggle("bad", !ok);
  txt.textContent = ok ? "qoşulu" : "kəsilib";
}
async function pollCatalogVersion() {
  if (document.querySelectorAll(".modal:not(.hidden)").length) return;
  try {
    const r = await api("/api/catalog-version");
    setTermStatus(true);
    if (catalogVer !== null && r.v !== catalogVer) {
      catalogVer = r.v;
      await loadCatalog();
      if (!document.getElementById("view-stock").classList.contains("hidden") && editingProductId === null) {
        stockAll = await api("/api/products?all=1"); renderStockTable();
      }
    } else catalogVer = r.v;
  } catch (e) { setTermStatus(false); }
}

/* ---------- forced / voluntary PIN change ---------- */
function openPinChange(forced) {
  pinForced = forced;
  document.getElementById("modal-pin").toggleAttribute("data-forced", forced);
  document.getElementById("cp-x").classList.toggle("hidden", forced);
  document.getElementById("cp-sub").textContent = forced ? "İlk giriş — davam etmək üçün yeni PIN təyin edin" : "Təhlükəsizlik üçün öz PIN-inizi təyin edin";
  ["cp-old", "cp-new", "cp-new2"].forEach(id => document.getElementById(id).value = "");
  document.getElementById("cp-err").textContent = "";
  document.getElementById("modal-pin").classList.remove("hidden");
}
document.getElementById("cp-save").addEventListener("click", async () => {
  const old = document.getElementById("cp-old").value, n1 = document.getElementById("cp-new").value, n2 = document.getElementById("cp-new2").value;
  if (n1 !== n2) return document.getElementById("cp-err").textContent = "Yeni PIN-lər üst-üstə düşmür";
  try {
    await post("/api/auth/change-pin", { old_pin: old, new_pin: n1 });
    document.getElementById("modal-pin").removeAttribute("data-forced");
    document.getElementById("modal-pin").classList.add("hidden");
    toast("PIN dəyişdirildi");
    if (pinForced) { ME.must_change = 0; pinForced = false; bootApp(); }
  } catch (e) { document.getElementById("cp-err").textContent = e.message; }
});
document.getElementById("mypin-btn").addEventListener("click", () => openPinChange(false));

/* ---------- admin approval ---------- */
let approveState = null, approveResolve = null, approveReject = null;
function openApprove(reason, errMsg) {
  document.getElementById("ap-reason").textContent = reason;
  document.getElementById("ap-err").textContent = errMsg || "";
  approveState = { value: "", dotsEl: document.getElementById("ap-dots") };
  renderPinDots(approveState);
  buildPinKeys(document.getElementById("ap-keys"), approveState, null, false);
  document.getElementById("modal-approve").classList.remove("hidden");
  return new Promise((res, rej) => { approveResolve = res; approveReject = rej; });
}
function cancelApprove() {
  document.getElementById("modal-approve").classList.add("hidden");
  if (approveReject) approveReject(Object.assign(new Error("Ləğv edildi"), { cancelled: true }));
  approveResolve = approveReject = null;
}
document.getElementById("ap-ok").addEventListener("click", () => {
  if (!approveState || approveState.value.length < 4) { document.getElementById("ap-err").textContent = "Ən azı 4 rəqəm daxil edin"; return; }
  const pin = approveState.value;
  document.getElementById("modal-approve").classList.add("hidden");
  const r = approveResolve; approveResolve = approveReject = null; r && r(pin);
});
document.getElementById("ap-cancel").addEventListener("click", cancelApprove);
document.getElementById("ap-x").addEventListener("click", cancelApprove);

async function withApproval(reason, fn) {
  let pin = await openApprove(reason);
  for (;;) {
    try { return await fn(pin); }
    catch (e) { if (e.code === "approval") { pin = await openApprove(reason, e.message); continue; } throw e; }
  }
}

/* ---------- views ---------- */
function showView(name) {
  document.querySelectorAll(".view").forEach(v => v.classList.add("hidden"));
  document.getElementById("view-" + name).classList.remove("hidden");
  document.getElementById("back-btn").classList.toggle("hidden", name === "kassa");
  document.querySelectorAll("[data-view]").forEach(b => b.classList.toggle("on", b.dataset.view === (name === "receive" ? "stock" : name)));
  if (name === "reports") loadReports();
  if (name === "pending") loadParked();
  if (name === "credit") loadCustomers().then(renderCustList);
  if (name === "stock") loadStock();
  if (name === "returns") loadReturnsRecent();
  if (name === "receive") loadReceive();
  if (name === "admin") { if (ME.role !== "admin") { showView("kassa"); return; } loadUsers(); loadAudit(); loadFiscalSettings(); loadScaleSettings(); }
  if (name === "kassa") { const s = document.getElementById("search"); s && s.focus(); }
}
document.querySelectorAll("[data-view]").forEach(b => b.addEventListener("click", () => showView(b.dataset.view)));
document.getElementById("back-btn").addEventListener("click", () => showView("kassa"));

/* ---------- catalog ---------- */
let products = [], categories = [];
let cart = [];
let activeCategory = "Hamısı";
let payment = "nağd";
let selectedCustomerId = null;
let npProduct = null, npValue = "0";

async function loadCatalog() {
  [products, categories] = await Promise.all([api("/api/products"), api("/api/categories")]);
  api("/api/scale-config").then(c => { scaleCfg = c; }).catch(() => {});
  renderChips(); renderGrid();
}
/* Tərəzi etiketi: PP CCCCC VVVVV K (EAN-13). Mal tərəzi kodu ilə (məhsulun barkod xanası) tapılır. */
let scaleCfg = { enabled: false, prefixes: [], value: "weight" };
function ean13ok(code) {
  let s = 0; for (let i = 0; i < 12; i++) s += Number(code[i]) * (i % 2 ? 3 : 1);
  return (10 - (s % 10)) % 10 === Number(code[12]);
}
function parseScaleBarcode(q) {
  if (!scaleCfg.enabled || !/^\d{13}$/.test(q) || !scaleCfg.prefixes.includes(q.slice(0, 2)) || !ean13ok(q)) return null;
  const plu = q.slice(2, 7), val = parseInt(q.slice(7, 12), 10), strip = (s) => s.replace(/^0+/, "");
  const p = products.find(x => x.unit === "kq" && x.barcode && (x.barcode === plu || strip(x.barcode) === strip(plu)));
  if (!p || !val) return p ? { p, qty: 0 } : null;
  const qty = scaleCfg.value === "price" ? Math.round(val / 100 / p.price * 1000) / 1000 : val / 1000;
  return { p, qty };
}
function renderChips() {
  const el = document.getElementById("chips"); el.innerHTML = "";
  const mk = (label, dot) => {
    const b = document.createElement("button");
    b.className = "chip" + (activeCategory === label ? " on" : "");
    if (dot) { const d = document.createElement("span"); d.className = "chipdot"; d.style.background = dot; b.appendChild(d); }
    b.appendChild(document.createTextNode(label));
    b.addEventListener("click", () => { activeCategory = label; renderChips(); renderGrid(); });
    el.appendChild(b);
  };
  mk("Hamısı", null);
  const seen = new Set();
  products.forEach(p => { if (!seen.has(p.category)) { seen.add(p.category); mk(p.category, p.cat_color); } });
}
function prodButton(p) {
  const b = document.createElement("button");
  b.className = "prod"; b.style.setProperty("--cat", p.cat_color); b.style.setProperty("--catbg", p.cat_bg);
  if (p.stock <= 0) b.disabled = true;
  b.innerHTML = `<span class="row"><span class="ic${p.image ? " photo" : ""}">${prodVisual(p)}</span><span class="nm">${esc(p.name)}<small>${esc(p.label || p.unit)}</small></span></span>
                 <span class="pr">${fmt(p.price)}${p.unit === "kq" ? "<small>/kq</small>" : ""}</span>`;
  b.addEventListener("click", () => p.unit === "kq" ? openNumpad(p) : addToCart(p, 1));
  return b;
}
function renderGrid() {
  const el = document.getElementById("grid"); el.innerHTML = "";
  const q = document.getElementById("search").value.trim().toLowerCase();
  const filtered = products.filter(p => (activeCategory === "Hamısı" || p.category === activeCategory) &&
                       (!q || p.name.toLowerCase().includes(q) || (p.barcode || "").includes(q)));
  filtered.forEach(p => el.appendChild(prodButton(p)));
  const fv = document.getElementById("favs"); fv.innerHTML = "";
  const favs = q ? [] : products.filter(p => p.fav);
  fv.classList.toggle("hidden", !favs.length);
  if (favs.length) {
    fv.innerHTML = `<div class="favhead"><span class="favstar">★</span>Tez-tez satılanlar</div><div class="grid"></div>`;
    const row = fv.querySelector(".grid"); favs.forEach(p => row.appendChild(prodButton(p)));
  }
  return filtered;
}
document.getElementById("search").addEventListener("input", renderGrid);
document.getElementById("search").addEventListener("keydown", (e) => {
  if (e.key !== "Enter") return;
  const s = document.getElementById("search"), q = s.value.trim();
  const exact = /^\d{6,}$/.test(q) ? products.find(p => (p.barcode || "") === q) : null;
  const sc = exact ? null : parseScaleBarcode(q);
  if (sc) {
    s.value = ""; renderGrid();
    if (!sc.qty) { openNumpad(sc.p); return; }
    if (sc.p.stock < sc.qty) toast(`Diqqət: ${sc.p.name} — stokda ${fmtQty(sc.p.stock)} kq qalıb`);
    addToCart(sc.p, sc.qty); toast(`Tərəzi: ${sc.p.name} — ${fmtQty(sc.qty)} kq`); return;
  }
  const filtered = exact ? [exact] : renderGrid();
  if (filtered.length === 1) { const p = filtered[0]; p.unit === "kq" ? openNumpad(p) : addToCart(p, 1); s.value = ""; renderGrid(); }
  else if (/^\d{6,}$/.test(q) && filtered.length === 0) {
    // skaner: tapılmayan barkod — xəbər ver və növbəti oxutma köhnənin üstünə yazılsın
    s.select();
    showNewBarcodeBar(q);
  }
});

/* ---------- cart ---------- */
let lastAddedId = null;   // son vurulan mal: səbətdə görünsün və qısa yansın
function addToCart(p, qty) {
  const line = cart.find(l => l.product_id === p.id);
  if (line) line.qty = Math.round((line.qty + qty) * 1000) / 1000;
  else cart.push({ product_id: p.id, name: p.name, unit: p.unit, price: p.price, qty });
  lastAddedId = p.id;
  renderCart();
}
// Artırmaq sərbəstdir; azaltmaq / silmək / təmizləmək — admin PIN-i + jurnal
async function cartApproval(kind, reason, items) {
  try { await withApproval(reason, (pin) => post("/api/cart/remove", { kind, items, approve_pin: pin })); return true; }
  catch (e) { if (e && !e.cancelled && e.message) toast(e.message); return false; }
}
async function changeQty(pid, delta) {
  const line = cart.find(l => l.product_id === pid); if (!line) return;
  if (delta < 0) {
    const q = Math.min(-delta, line.qty);
    if (!await cartApproval("decrease", `Səbətdə say azaldılır: ${line.name}`, [{ name: line.name, qty: q, price: line.price }])) return;
  }
  line.qty = Math.round((line.qty + delta) * 1000) / 1000;
  if (line.qty <= 0) cart = cart.filter(l => l.product_id !== pid);
  renderCart();
}
async function removeLine(pid) {
  const line = cart.find(l => l.product_id === pid); if (!line) return;
  if (!await cartApproval("line", `Səbətdən silinir: ${line.name}`, [{ name: line.name, qty: line.qty, price: line.price }])) return;
  cart = cart.filter(l => l.product_id !== pid); renderCart();
}
async function clearCart() {
  if (!cart.length) return;
  if (!await cartApproval("all", `Bütün səbət silinir (${cart.length} mal)`, cart.map(l => ({ name: l.name, qty: l.qty, price: l.price })))) return;
  cart = []; renderCart();
}
function cartTotals() {
  const subtotal = cart.reduce((s, l) => s + l.price * l.qty, 0);
  const vat = subtotal * VAT_P / (100 + VAT_P);
  return { subtotal: Math.round(subtotal * 100) / 100, vat: Math.round(vat * 100) / 100 };
}
function renderCart() {
  const rows = document.getElementById("cart-rows"); rows.innerHTML = "";
  document.getElementById("cart-empty").classList.toggle("hidden", cart.length > 0);
  document.getElementById("cart-clear").hidden = cart.length < 2;
  cart.forEach(l => {
    const row = document.createElement("div"); row.className = "cartrow";
    const qtyClass = l.unit === "kq" ? "qty" : "qty tapq";
    row.innerHTML = `<span class="nm"><b>${esc(l.name)}</b><small>${fmt(l.price)} / ${l.unit}</small></span>
      <button class="qbtn">–</button><span class="${qtyClass}">${l.unit === "kq" ? fmtQty(l.qty) : l.qty}</span><button class="qbtn">+</button>
      <span class="line-total">${fmt(l.price * l.qty)}</span><button class="delbtn">×</button>`;
    const btns = row.querySelectorAll("button");
    btns[0].addEventListener("click", () => changeQty(l.product_id, l.unit === "kq" ? -0.1 : -1));
    btns[1].addEventListener("click", () => changeQty(l.product_id, l.unit === "kq" ? 0.1 : 1));
    btns[2].addEventListener("click", () => removeLine(l.product_id));
    if (l.unit !== "kq") row.querySelector(".qty").addEventListener("click", () => openQtyPad(l.product_id));
    if (l.product_id === lastAddedId) row.classList.add("justadded");
    rows.appendChild(row);
  });
  if (lastAddedId != null) {
    const hit = rows.querySelector(".justadded");
    if (hit) hit.scrollIntoView({ block: "nearest", behavior: "smooth" });
    lastAddedId = null;
  }
  const { subtotal, vat } = cartTotals();
  document.getElementById("s-sub").textContent = fmt(subtotal);
  document.getElementById("s-vat").textContent = fmt(vat);
  document.getElementById("s-total").textContent = fmt(subtotal);
  document.getElementById("btn-total").textContent = fmt(subtotal);
  document.getElementById("checkout").disabled = cart.length === 0 || (payment === "nisyə" && !selectedCustomerId);
  renderChange();
}

document.getElementById("cart-clear").addEventListener("click", clearCart);

/* ---------- payment tabs ---------- */
let customers = [];
document.querySelectorAll("[data-ptab]").forEach(b => b.addEventListener("click", () => {
  document.querySelectorAll("[data-ptab]").forEach(x => x.classList.toggle("on", x === b));
  const credit = document.getElementById("credit-card");
  if (b.dataset.ptab === "nisyə") { payment = "nisyə"; setPayActive("nisyə"); credit.classList.remove("hidden"); ensureCustomerPicked(); }
  else { payment = "nağd"; setPayActive("nağd"); credit.classList.add("hidden"); selectedCustomerId = null; }
  renderCart();
}));
function setPayActive(p) { document.querySelectorAll("[data-pay]").forEach(b => b.classList.toggle("on", b.dataset.pay === p)); renderChange(); }
document.querySelectorAll("[data-pay]").forEach(b => b.addEventListener("click", () => {
  payment = b.dataset.pay; setPayActive(payment);
  if (payment === "nisyə") { document.querySelector('[data-ptab="nisyə"]').click(); return; }
  document.getElementById("credit-card").classList.add("hidden"); selectedCustomerId = null;
  renderCart();
}));
async function ensureCustomerPicked() {
  await loadCustomers();
  if (!customers.length) { toast("Nisyə müştərisi yoxdur — əvvəlcə əlavə et"); return; }
  if (!selectedCustomerId || !customers.find(c => c.id === selectedCustomerId)) selectedCustomerId = customers[0].id;
  renderCreditCard();
}
function renderCreditCard() {
  const cu = customers.find(c => c.id === selectedCustomerId);
  const el = document.getElementById("credit-card");
  if (!cu) { el.innerHTML = ""; renderCart(); return; }
  el.innerHTML = `<span><b>${esc(cu.name)}</b><br><small>Cari borc: ${fmt(cu.debt)}</small></span><button id="chg-cust" class="wbtn">Dəyiş</button>`;
  document.getElementById("chg-cust").addEventListener("click", () => showView("credit"));
  renderCart();
}

/* ---------- change calculator ---------- */
// chosenDenom = müştərinin verdiyi ümumi məbləğ (əskinaslar toplanır, tez seç / əllə yazmaq birbaşa qoyur)
let chosenDenom = null, chgCounts = {};
const r2 = (x) => Math.round(x * 100) / 100;
function setGiven(v, counts) {
  chosenDenom = v && v > 0 ? r2(v) : null; chgCounts = counts || {};
  renderChange();
}
document.querySelectorAll(".chg").forEach(b => b.addEventListener("click", () => {
  const d = Number(b.dataset.d), counts = { ...chgCounts };
  if (!Object.keys(chgCounts).length) { chosenDenom = 0; }   // əvvəl tez seç/əllə idisə — sıfırdan başla
  counts[d] = (counts[d] || 0) + 1;
  document.getElementById("chg-input").value = "";
  setGiven((chosenDenom || 0) + d, counts);
}));
document.getElementById("chg-reset").addEventListener("click", () => { document.getElementById("chg-input").value = ""; setGiven(null); });
document.getElementById("chg-input").addEventListener("input", (e) => {
  const v = parseFloat(e.target.value.replace(",", ".").replace(/[^\d.]/g, ""));
  setGiven(isFinite(v) ? v : null);
});
document.getElementById("chg-input").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); e.target.blur(); } });
function suggestions(t) {
  if (t <= 0) return [];
  const out = [];
  for (const step of [1, 5, 10, 20, 50, 100]) {
    const v = Math.ceil((t + 1e-9) / step) * step;
    if (v > t + 1e-9 && !out.includes(v)) out.push(v);
  }
  return out.slice(0, 4);
}
function renderChange() {
  const box = document.getElementById("changebox");
  const { subtotal } = cartTotals();
  box.hidden = payment !== "nağd" || cart.length === 0;
  if (box.hidden && chosenDenom != null) { chosenDenom = null; chgCounts = {}; }
  document.querySelectorAll(".chg").forEach(x => {
    const n = chgCounts[Number(x.dataset.d)] || 0;
    x.classList.toggle("on", n > 0);
    x.innerHTML = `${x.dataset.d}${n > 1 ? `<i>×${n}</i>` : ""}`;
  });
  const sg = document.getElementById("chg-sugg");
  const exact = r2(subtotal);
  sg.innerHTML = [`<button class="chgs${chosenDenom === exact && !Object.keys(chgCounts).length ? " on" : ""}" data-v="${exact}" title="Pulu dəqiq verdi">Dəqiq</button>`]
    .concat(suggestions(subtotal).map(v => `<button class="chgs${chosenDenom === v && !Object.keys(chgCounts).length ? " on" : ""}" data-v="${v}">${v}</button>`)).join("");
  sg.querySelectorAll(".chgs").forEach(b => b.addEventListener("click", () => {
    document.getElementById("chg-input").value = "";
    const v = Number(b.dataset.v); setGiven(chosenDenom === v && !Object.keys(chgCounts).length ? null : v);
  }));
  document.getElementById("chg-reset").hidden = chosenDenom == null;
  const out = document.getElementById("change-out");
  if (chosenDenom == null || !cart.length) { out.hidden = true; return; }
  out.hidden = false;
  const diff = r2(chosenDenom - subtotal);
  out.classList.toggle("short", diff < 0);
  out.innerHTML = diff >= 0
    ? `<span>Verilən: <b>${fmt(chosenDenom)}</b></span><span>Qalıq: <b class="big">${fmt(diff)}</b></span>`
    : `<span>Verilən: <b>${fmt(chosenDenom)}</b></span><span>Çatmır: <b class="big">${fmt(-diff)}</b></span>`;
}

/* ---------- numpad (weight entry) ---------- */
function openNumpad(p) {
  npProduct = p; npValue = "0";
  document.getElementById("np-icon").innerHTML = prodVisual(p);
  document.getElementById("np-icon").classList.toggle("photo", !!p.image);
  document.getElementById("np-icon").style.background = p.cat_bg;
  document.getElementById("np-name").textContent = p.name;
  document.getElementById("np-sub").textContent = `çəkili · ${fmt(p.price)} /kq`;
  const quick = document.getElementById("np-quick"); quick.innerHTML = "";
  [0.25, 0.5, 1, 1.5, 2].forEach(w => {
    const b = document.createElement("button"); b.className = "wbtn"; b.textContent = w.toFixed(2).replace(".", ",") + " kq";
    b.addEventListener("click", () => { npValue = String(w); renderNp(); });
    quick.appendChild(b);
  });
  const keys = document.getElementById("np-keys"); keys.innerHTML = "";
  ["1","2","3","4","5","6","7","8","9",",","0","⌫"].forEach(k => {
    const b = document.createElement("button"); b.className = "key"; b.textContent = k;
    b.addEventListener("click", () => {
      if (k === "⌫") npValue = npValue.length > 1 ? npValue.slice(0, -1) : "0";
      else if (k === ",") { if (!npValue.includes(".")) npValue += "."; }
      else npValue = npValue === "0" ? k : npValue + k;
      renderNp();
    });
    keys.appendChild(b);
  });
  renderNp();
  document.getElementById("modal-numpad").classList.remove("hidden");
}
function renderNp() {
  const w = parseFloat(npValue) || 0;
  document.getElementById("np-weight").innerHTML = `${fmtQty(w)} <span>kq</span>`;
  document.getElementById("np-calc").textContent = `Məbləğ · ${fmtQty(w)} kq × ${fmt(npProduct.price)}`;
  document.getElementById("np-amount").textContent = fmt(w * npProduct.price);
}
document.getElementById("np-add").addEventListener("click", () => {
  const w = parseFloat(npValue) || 0;
  if (w > 0) addToCart(npProduct, w);
  closeModals();
});

/* ---------- quantity pad (piece-count cart lines) ---------- */
let qtyLine = null, qtyDigits = "", qtyFresh = true;
function openQtyPad(pid) {
  const line = cart.find(l => l.product_id === pid);
  if (!line || line.unit === "kq") return;
  qtyLine = line; qtyDigits = String(line.qty); qtyFresh = true;
  document.getElementById("qp-name").textContent = line.name;
  renderQtyPad();
  document.getElementById("modal-qty").classList.remove("hidden");
}
function renderQtyPad() { document.getElementById("qp-val").textContent = qtyDigits || "0"; }
document.querySelectorAll("#qp-keys .key").forEach(b => {
  b.addEventListener("click", () => {
    const k = b.dataset.k;
    if (k === "C") { qtyDigits = ""; qtyFresh = false; }
    else if (k === "⌫") { qtyDigits = qtyFresh ? "" : qtyDigits.slice(0, -1); qtyFresh = false; }
    else { qtyDigits = qtyFresh ? k : qtyDigits + k; qtyFresh = false; }
    if (qtyDigits.length > 4) qtyDigits = qtyDigits.slice(0, 4);
    renderQtyPad();
  });
});
document.getElementById("qp-ok").addEventListener("click", async () => {
  const line = qtyLine; if (!line) return;
  const newQty = parseInt(qtyDigits, 10) || 0;
  closeModals();
  if (newQty <= 0) { await removeLine(line.product_id); return; }
  if (newQty < line.qty) {
    const removed = line.qty - newQty;
    if (!await cartApproval("decrease", `Səbətdə say azaldılır: ${line.name}`, [{ name: line.name, qty: removed, price: line.price }])) return;
  }
  line.qty = newQty;
  renderCart();
});
document.addEventListener("keydown", (e) => {
  if (document.getElementById("modal-qty").classList.contains("hidden")) return;
  if (/^[0-9]$/.test(e.key)) { e.preventDefault(); e.stopImmediatePropagation(); document.querySelector(`#qp-keys .key[data-k="${e.key}"]`).click(); }
  else if (e.key === "Backspace") { e.preventDefault(); e.stopImmediatePropagation(); document.querySelector('#qp-keys .key[data-k="⌫"]').click(); }
  else if (e.key === "Delete") { e.preventDefault(); e.stopImmediatePropagation(); document.querySelector('#qp-keys .key[data-k="C"]').click(); }
  else if (e.key === "Enter") { e.preventDefault(); e.stopImmediatePropagation(); document.getElementById("qp-ok").click(); }
}, true);

/* ---------- customers / nisyə ---------- */
async function loadCustomers() { customers = await api("/api/customers"); return customers; }
function renderCustList() {
  const q = (document.getElementById("cust-search").value || "").trim().toLowerCase();
  const el = document.getElementById("cust-rows"); el.innerHTML = "";
  const list = customers.filter(cu => !q || cu.name.toLowerCase().includes(q) || (cu.phone || "").includes(q));
  list.forEach(cu => {
    const row = document.createElement("div"); row.className = "custrow" + (cu.id === selectedCustomerId ? " sel" : "");
    const age = cu.oldest_days > 30 ? `<small class="agetag${cu.oldest_days > 60 ? " old" : ""}">${cu.oldest_days} gün</small>` : "";
    row.innerHTML = `<span><b>${esc(cu.name)}</b><br><small>${esc(cu.phone || "")}</small></span><span style="text-align:right"><b class="${cu.limit_amt && cu.debt > cu.limit_amt ? "debtwarn" : ""}">${fmt(cu.debt)}</b>${age}</span>`;
    row.addEventListener("click", () => { selectedCustomerId = cu.id; renderCustList(); renderCustDetail(cu.id); });
    el.appendChild(row);
  });
  if (list.length) renderCustDetail(selectedCustomerId && list.find(c => c.id === selectedCustomerId) ? selectedCustomerId : list[0].id);
  else document.getElementById("cust-detail").innerHTML = "<small>Nəticə yoxdur</small>";
}
document.getElementById("cust-search").addEventListener("input", renderCustList);

async function renderCustDetail(cid) {
  const cu = await api(`/api/customers/${cid}`);
  const el = document.getElementById("cust-detail");
  const over = cu.limit_amt && cu.debt > cu.limit_amt;
  el.innerHTML = `
    <div style="display:flex;align-items:center;gap:12px;margin-bottom:18px">
      <span style="width:48px;height:48px;border-radius:50%;background:#1A1F2B;color:#E6B94D;display:flex;align-items:center;justify-content:center;font-size:19px;font-weight:800">${esc(cu.name[0])}</span>
      <span class="flex1"><b style="display:block;font-size:17px">${esc(cu.name)}</b><small>${esc(cu.phone || "—")}${cu.gender ? " · " + cu.gender : ""}</small></span>
      <button id="cd-wa" class="ghostbtn"><svg viewBox="0 0 24 24" width="15" height="15" style="vertical-align:-2px"><path fill="#25D366" d="M17.472 14.382c-.297-.149-1.758-.867-2.03-.967-.273-.099-.471-.148-.67.15-.197.297-.767.966-.94 1.164-.173.199-.347.223-.644.075-.297-.15-1.255-.463-2.39-1.475-.883-.788-1.48-1.761-1.653-2.059-.173-.297-.018-.458.13-.606.134-.133.298-.347.446-.52.149-.174.198-.298.298-.497.099-.198.05-.371-.025-.52-.075-.149-.669-1.612-.916-2.207-.242-.579-.487-.5-.669-.51-.173-.008-.371-.01-.57-.01-.198 0-.52.074-.792.372-.272.297-1.04 1.016-1.04 2.479 0 1.462 1.065 2.875 1.213 3.074.149.198 2.096 3.2 5.077 4.487.709.306 1.262.489 1.694.625.712.227 1.36.195 1.871.118.571-.085 1.758-.719 2.006-1.413.248-.694.248-1.289.173-1.413-.074-.124-.272-.198-.57-.347m-5.421 7.403h-.004a9.87 9.87 0 01-5.031-1.378l-.361-.214-3.741.982.998-3.648-.235-.374a9.86 9.86 0 01-1.51-5.26c.001-5.45 4.436-9.884 9.888-9.884 2.64 0 5.122 1.03 6.988 2.898a9.825 9.825 0 012.893 6.994c-.003 5.45-4.437 9.884-9.885 9.884m8.413-18.297A11.815 11.815 0 0012.05 0C5.495 0 .16 5.335.157 11.892c0 2.096.547 4.142 1.588 5.945L.057 24l6.305-1.654a11.882 11.882 0 005.683 1.448h.005c6.554 0 11.89-5.335 11.893-11.893a11.821 11.821 0 00-3.48-8.413z"/></svg> WhatsApp</button>
    </div>
    <div style="background:${over ? "#FDEDEA" : "#F4EFE0"};border-radius:14px;padding:16px 18px;margin-bottom:16px">
      <small style="color:${over ? "#C4453A" : "#9A7417"};font-weight:700">Cari ümumi borc${cu.limit_amt ? " · limit " + fmt(cu.limit_amt) : ""}</small>
      <div style="font-size:28px;font-weight:800">${fmt(cu.debt)}</div>
      ${cu.debt > 0 ? `<div class="aging">${[["0–30 gün", cu.aging.d0], ["31–60", cu.aging.d30], ["61–90", cu.aging.d60], ["90+ gün", cu.aging.d90]]
        .map(([l, v], i) => `<span class="ag${v > 0 && i >= 2 ? " old" : ""}"><small>${l}</small><b>${fmt(v)}</b></span>`).join("")}</div>` : ""}
    </div>
    <button id="cd-stmt" class="ghostbtn wide" style="margin:-4px 0 14px">📄 Hesab çıxarışı (çap / PDF)</button>
    <b style="font-size:13.5px">Son hərəkətlər</b>
    <div style="margin:8px 0 16px;max-height:220px;overflow:auto">${cu.history.map(h => `<div style="display:flex;justify-content:space-between;font-size:13px;padding:6px 0;border-bottom:1px solid #F0EDE6">
        <span>${h.ts.slice(0,16)} — ${esc(h.note || h.kind_az)}</span>
        <b style="color:${h.amount<0?'#2E9A63':'#1A1F2B'}">${h.amount<0?'':'+'}${fmt(h.amount)}</b></div>`).join("") || "<small>Hərəkət yoxdur</small>"}</div>
    <label>Ödəniş qəbulu (₼)<input id="pay-amount" type="text" value="20"></label>
    <div class="seg small" id="pay-method" style="margin:8px 0"><button data-m="nağd" class="on">Nağd</button><button data-m="kart">Kart</button></div>
    <button id="pay-submit" class="btn dark" style="margin-top:4px">Ödənişi qeydə al</button>
    <button id="wo-open" class="ghostbtn wide">Nisyə borcunu sil</button>`;
  let payMethod = "nağd";
  document.querySelectorAll("#pay-method button").forEach(b => b.addEventListener("click", () => {
    payMethod = b.dataset.m; document.querySelectorAll("#pay-method button").forEach(x => x.classList.toggle("on", x === b));
  }));
  document.getElementById("pay-submit").addEventListener("click", async () => {
    const amt = parseFloat((document.getElementById("pay-amount").value || "0").replace(",", "."));
    if (!(amt > 0)) return toast("Düzgün məbləğ daxil et");
    try { await post(`/api/customers/${cid}/payment`, { amount: amt, method: payMethod }); toast("Ödəniş qeydə alındı"); await loadCustomers(); renderCustList(); }
    catch (e) { toast(e.message); }
  });
  document.getElementById("cd-wa").addEventListener("click", () => openWaModal(cu));
  document.getElementById("cd-stmt").addEventListener("click", () => printStatement(cid));
  document.getElementById("wo-open").addEventListener("click", () => openWriteoff(cu));
}

/* Hesab çıxarışı: ayrıca pəncərədə A4 səhifə → çap və ya "PDF kimi saxla" */
async function printStatement(cid) {
  const w = window.open("", "_blank");
  if (!w) return toast("Brauzer yeni pəncərəni bloklayıb — icazə verin");
  w.document.write("<p style='font-family:sans-serif'>Hazırlanır…</p>");
  try {
    const s = await api(`/api/customers/${cid}/statement`);
    const cu = s.customer, title = `${cu.name}${cu.gender ? " " + cu.gender : ""}`;
    const rows = s.rows.map(r => `<tr><td>${r.ts.slice(0, 16)}</td><td>${esc(r.kind_az)}</td><td>${esc(r.note || "")}</td>
      <td class="r">${r.amount > 0 ? fmt(r.amount) : ""}</td><td class="r">${r.amount < 0 ? fmt(-r.amount) : ""}</td><td class="r b">${fmt(r.balance)}</td></tr>`).join("");
    const ag = s.aging;
    w.document.open();
    w.document.write(`<!doctype html><html lang="az"><head><meta charset="utf-8"><title>Hesab çıxarışı — ${esc(cu.name)}</title>
<style>body{font-family:"Segoe UI",Arial,sans-serif;color:#1A1F2B;margin:28px;font-size:12.5px}
h1{font-size:19px;margin:0}.sub{color:#5B6472;margin:3px 0 18px}.box{display:flex;flex-wrap:wrap;gap:12px;margin-bottom:16px}
.box div{border:1px solid #DDD6C6;border-radius:8px;padding:10px 14px}.box b{display:block;font-size:17px}
table{width:100%;border-collapse:collapse}th,td{padding:6px 8px;border-bottom:1px solid #E8E3D8;text-align:left}
th{background:#F4EFE0;font-size:11.5px}.r{text-align:right;font-variant-numeric:tabular-nums}.b{font-weight:700}
.foot{margin-top:22px;color:#5B6472;font-size:11.5px}@media print{body{margin:12mm}button{display:none}}</style></head><body>
<button onclick="print()" style="float:right;padding:8px 16px;font-weight:700">Çap et / PDF</button>
<h1>Hesab çıxarışı — ${esc(title)}</h1>
<div class="sub">${esc(s.shop)} · tel: ${esc(cu.phone || "—")} · tarix: ${s.generated.slice(0, 16)}</div>
<div class="box"><div>Cari borc<b>${fmt(s.debt)}</b></div>${cu.limit_amt ? `<div>Limit<b>${fmt(cu.limit_amt)}</b></div>` : ""}
<div>0–30 gün<b>${fmt(ag.d0)}</b></div><div>31–60 gün<b>${fmt(ag.d30)}</b></div><div>61–90 gün<b>${fmt(ag.d60)}</b></div><div>90+ gün<b>${fmt(ag.d90)}</b></div></div>
<table><thead><tr><th>Tarix</th><th>Əməliyyat</th><th>Qeyd</th><th class="r">Borc artdı</th><th class="r">Ödənildi / azaldı</th><th class="r">Qalıq</th></tr></thead>
<tbody>${rows || "<tr><td colspan=6>Hərəkət yoxdur</td></tr>"}</tbody></table>
<div class="foot">Bu çıxarış Kassa Pro proqramından avtomatik hazırlanıb. Qalıq hər əməliyyatdan sonrakı ümumi borcu göstərir.</div>
</body></html>`);
    w.document.close();
  } catch (e) { w.close(); toast(e.message); }
}

document.getElementById("newcust-btn").addEventListener("click", () => {
  ["nc-name","nc-phone","nc-note"].forEach(id => document.getElementById(id).value = "");
  document.getElementById("nc-limit").value = "500"; document.getElementById("nc-start").value = "0";
  document.querySelectorAll("#nc-gender button").forEach(b => b.classList.remove("on"));
  document.getElementById("modal-newcust").classList.remove("hidden");
});
document.querySelectorAll("#nc-gender button").forEach(b => b.addEventListener("click", () => {
  document.querySelectorAll("#nc-gender button").forEach(x => x.classList.toggle("on", x === b));
}));
document.getElementById("nc-save").addEventListener("click", async () => {
  const name = document.getElementById("nc-name").value.trim();
  if (!name) return toast("Ad və Soyad lazımdır");
  const g = document.querySelector("#nc-gender button.on");
  try {
    const cu = await post("/api/customers", {
      name, gender: g ? g.dataset.g : "", phone: document.getElementById("nc-phone").value.trim(),
      limit_amt: parseFloat(document.getElementById("nc-limit").value || "0"),
      start_debt: parseFloat(document.getElementById("nc-start").value || "0"),
      note: document.getElementById("nc-note").value.trim(),
    });
    closeModals(); await loadCustomers(); selectedCustomerId = cu.id; renderCustList();
    toast("Müştəri əlavə olundu");
  } catch (e) { toast(e.message); }
});

/* ---------- writeoff ---------- */
let woCustomer = null;
function openWriteoff(cu) {
  woCustomer = cu;
  document.getElementById("wo-sub").textContent = `${cu.name} · cari borc ${fmt(cu.debt)}`;
  document.getElementById("wo-amount").value = ""; document.getElementById("wo-note").value = "";
  document.getElementById("modal-writeoff").classList.remove("hidden");
}
document.getElementById("wo-save").addEventListener("click", async () => {
  const amt = parseFloat((document.getElementById("wo-amount").value || "0").replace(",", "."));
  const note = document.getElementById("wo-note").value.trim();
  if (!(amt > 0)) return toast("Düzgün məbləğ daxil et");
  if (!note) return toast("Səbəb yazılmalıdır");
  try {
    await withApproval("Nisyə borcunun silinməsi", (pin) => post(`/api/customers/${woCustomer.id}/writeoff`, { amount: amt, note, approve_pin: pin }));
    closeModals(); toast("Borc silindi"); await loadCustomers(); renderCustList();
  } catch (e) { if (!e.cancelled) toast(e.message); }
});

/* ---------- WhatsApp reminder ---------- */
function openWaModal(cu) {
  document.getElementById("wa-body").innerHTML = `
    <div style="padding:20px 24px 4px;display:flex;align-items:center;justify-content:space-between">
      <span style="display:flex;align-items:center;gap:12px">
        <span style="width:46px;height:46px;border-radius:50%;background:#1A1F2B;color:#E6B94D;display:flex;align-items:center;justify-content:center;font-size:18px;font-weight:800">${esc(cu.name[0])}</span>
        <span><b style="display:block;font-size:16px">${esc(cu.name)}</b><small>${esc(cu.phone || "—")}</small></span>
      </span>
      <span style="text-align:right"><b style="font-size:22px;display:block">Cari borc: ${fmt(cu.debt)}</b>
        <small>${cu.last_debt_ts ? "Son borclanma: " + cu.last_debt_ts.slice(0, 10) : ""}</small></span>
    </div>
    <div style="padding:18px 24px 4px">
      <b style="font-size:14px;display:block;margin-bottom:6px">Son borc və ödəniş tarixçəsi</b>
      ${cu.history.slice(0, 5).map(h => `<div class="histrow"><span>${h.ts.slice(0,16)} — ${esc(h.note || h.kind_az)}</span>
        <span style="display:flex;align-items:center;gap:10px"><b style="color:${h.amount<0?'#2E9A63':'#1A1F2B'}">${h.amount<0?'':'+'}${fmt(h.amount)}</b></span></div>`).join("") || "<small>Hərəkət yoxdur</small>"}
    </div>
    <div style="padding:18px 24px 0">
      <b style="font-size:14px;display:block;margin-bottom:10px">WhatsApp xatırlatma mətni</b>
      <div class="wabox">Hörmətli ${esc(cu.name)}${cu.gender ? " " + cu.gender : ""},<br>
        ${esc(SHOP_NAME)} mağazasında cari nisyə borcunuz <b>${fmt(cu.debt)}</b> təşkil edir. Zəhmət olmasa ödənişi yaxın günlərdə həyata keçirəsiniz. Təşəkkür edirik!<br>
        Hörmətlə, ${esc(SHOP_NAME)}</div>
    </div>
    <div class="wafoot">
      <button id="wa-close" class="btn ghost">Bağla<span class="kbd">Esc</span></button>
      <button id="wa-send" class="btn dark"><svg viewBox="0 0 24 24" width="15" height="15" style="vertical-align:-2px"><path fill="#25D366" d="M17.472 14.382c-.297-.149-1.758-.867-2.03-.967-.273-.099-.471-.148-.67.15-.197.297-.767.966-.94 1.164-.173.199-.347.223-.644.075-.297-.15-1.255-.463-2.39-1.475-.883-.788-1.48-1.761-1.653-2.059-.173-.297-.018-.458.13-.606.134-.133.298-.347.446-.52.149-.174.198-.298.298-.497.099-.198.05-.371-.025-.52-.075-.149-.669-1.612-.916-2.207-.242-.579-.487-.5-.669-.51-.173-.008-.371-.01-.57-.01-.198 0-.52.074-.792.372-.272.297-1.04 1.016-1.04 2.479 0 1.462 1.065 2.875 1.213 3.074.149.198 2.096 3.2 5.077 4.487.709.306 1.262.489 1.694.625.712.227 1.36.195 1.871.118.571-.085 1.758-.719 2.006-1.413.248-.694.248-1.289.173-1.413-.074-.124-.272-.198-.57-.347m-5.421 7.403h-.004a9.87 9.87 0 01-5.031-1.378l-.361-.214-3.741.982.998-3.648-.235-.374a9.86 9.86 0 01-1.51-5.26c.001-5.45 4.436-9.884 9.888-9.884 2.64 0 5.122 1.03 6.988 2.898a9.825 9.825 0 012.893 6.994c-.003 5.45-4.437 9.884-9.885 9.884m8.413-18.297A11.815 11.815 0 0012.05 0C5.495 0 .16 5.335.157 11.892c0 2.096.547 4.142 1.588 5.945L.057 24l6.305-1.654a11.882 11.882 0 005.683 1.448h.005c6.554 0 11.89-5.335 11.893-11.893a11.821 11.821 0 00-3.48-8.413z"/></svg> WhatsApp ilə göndər</button>
    </div>`;
  document.getElementById("wa-close").addEventListener("click", closeModals);
  document.getElementById("wa-send").addEventListener("click", async () => {
    const txt = `Hörmətli ${cu.name}${cu.gender ? " " + cu.gender : ""}, ${SHOP_NAME} mağazasında cari nisyə borcunuz ${fmt(cu.debt)} təşkil edir. Zəhmət olmasa ödənişi yaxın günlərdə həyata keçirəsiniz. Təşəkkür edirik! Hörmətlə, ${SHOP_NAME}`;
    const phone = (cu.phone || "").replace(/[^\d]/g, "");
    if (phone) window.open(`https://wa.me/${phone}?text=${encodeURIComponent(txt)}`, "_blank");
    else toast("Bu müştərinin telefonu yoxdur");
    try { await post(`/api/customers/${cu.id}/reminder-log`); } catch (e) {}
    closeModals();
  });
  document.getElementById("modal-wa").classList.remove("hidden");
}
let SHOP_NAME = "Qardaşlar Mağazası";

/* ---------- checkout ---------- */
document.getElementById("checkout").addEventListener("click", doCheckout);
async function doCheckout() {
  if (!cart.length) return;
  if (payment === "nisyə" && !selectedCustomerId) return toast("Nisyə üçün müştəri seç");
  const payload = { items: cart.map(l => ({ product_id: l.product_id, qty: l.qty })), payment, customer_id: payment === "nisyə" ? selectedCustomerId : null,
                    cash_given: payment === "nağd" ? chosenDenom : null };
  const btn = document.getElementById("checkout");
  if (btn.dataset.busy) return;
  btn.dataset.busy = "1"; btn.disabled = true;
  const prevTxt = btn.innerHTML;
  if (FIS.mode !== "off" && payment !== "nisyə") btn.innerHTML = payment === "kart" && FIS.mode === "live" ? "Kart terminalda gözlənilir…" : "Kassa aparatında çek vurulur…";
  try {
    let sale;
    try { sale = await post("/api/sales", payload); }
    catch (e) {
      if (e.status === 409 && e.code === "limit") sale = await withApproval(e.message, (pin) => post("/api/sales", { ...payload, approve_pin: pin }));
      else throw e;
    }
    showSaleModal(sale);
    cart = []; chosenDenom = null;
    await loadCatalog();
    if (payment === "nisyə" && selectedCustomerId) { await loadCustomers(); renderCreditCard(); }
    document.getElementById("last-receipt").textContent = `Son çek: #${sale.no} · ${sale.ts.slice(11,16)}` + (sale.fiscal && sale.fiscal.no ? ` · aparat №${sale.fiscal.no}` : "");
    refreshFiscal(true);
  } catch (e) { if (!e.cancelled) toast(e.message); }
  finally { btn.innerHTML = prevTxt; delete btn.dataset.busy; renderCart(); }
}
// 2% = sadələşdirilmiş vergi (ƏDV deyil), 18% = ƏDV
function taxLabel(p) { p = Number(p); return p === 2 ? "Sadələşdirilmiş vergi 2% (daxil)" : p === 0 ? "Vergidən azad (0%)" : `ƏDV ${p}% (daxil)`; }
function fiscalLine(f) {
  if (!f) return "";
  if (f.no) return `<div class="r"><span>Kassa aparatı:</span><b>№ ${f.no} · ${esc(f.short || "")}${f.mode === "test" ? ' <span class="tag">test serveri</span>' : ""}</b></div>`;
  if (f.note) return `<div class="r"><span>Kassa aparatı:</span><b style="color:#B7791F">${esc(f.note)}</b></div>`;
  return "";
}
function showSaleModal(sale) {
  document.getElementById("sale-sub").textContent = `Çek № ${sale.no} · ${sale.ts}` + (sale.fiscal && sale.fiscal.no ? " · aparatda çap olundu" : "");
  document.getElementById("sale-box").innerHTML = `
    <div class="r"><span>Ödəniş növü:</span><b>${sale.payment}${sale.customer_name ? " (" + esc(sale.customer_name) + ")" : ""}</b></div>
    <div class="r"><span>Məbləğ:</span><b>${fmt(sale.total)}</b></div>
    ${sale.new_debt != null ? `<div class="r"><span>Cari borc:</span><b style="color:#E8734A">${fmt(sale.new_debt)}</b></div>` : ""}
    <div class="r"><span>Kassir:</span><b>${esc(sale.cashier)}</b></div>${fiscalLine(sale.fiscal)}`;
  const waBtn = document.getElementById("sale-wa");
  waBtn.hidden = sale.payment !== "nisyə";
  waBtn.onclick = async () => { closeModals(); openWaModal(await api(`/api/customers/${sale.customer_id}`)); };
  const r = document.getElementById("receipt");
  const fh = sale.fiscal && sale.fiscal.no ? sale.fiscal.header : null;
  const head = fh ? `
    <div style="text-align:center;margin-bottom:10px;font-size:11px;line-height:1.45">
      ${sale.fiscal.mode === "test" ? `<div style="display:inline-block;font-size:10px;font-weight:800;color:#B4532A;border:1px solid #E8B9A3;border-radius:6px;padding:2px 8px;margin-bottom:6px">TEST SERVERİ — real çek deyil</div>` : ""}
      <div style="font-weight:800;font-size:13px">${esc(fh.object_name || "")}</div>
      <div>${esc(fh.company_name || "")}</div>
      <div>VÖEN: ${esc(fh.company_tax_number || "")} · Obyekt: ${esc(fh.object_tax_number || "")}</div>
      <div>${esc(fh.object_address || "")}</div>
      <div style="color:#5a6472">Kassa: ${esc(fh.cashbox_tax_number || "")}</div>
    </div>` : `
    <div style="text-align:center;margin-bottom:10px">
      <div style="font-weight:800;font-size:15px;letter-spacing:.5px">KASSA PRO</div>
      <div style="font-size:12px;font-weight:700;margin-top:6px">${esc(sale.shop)}</div>
    </div>`;
  r.innerHTML = head + `
    <div style="text-align:center;font-size:12.5px;font-weight:700;margin:14px 0 4px">${sale.fiscal && sale.fiscal.no ? "SATIŞ ÇEKİ" : "SATIŞ QƏBZİ (qeyri-fiskal)"} № ${sale.no}</div>
    <div style="text-align:center;font-size:11px;color:#5a6472;margin-bottom:12px">Tarix: ${sale.ts}<br>Kassir: ${esc(sale.cashier)}</div>
    <div style="border-top:1px dashed #646D79;border-bottom:1px dashed #646D79;padding:10px 0;margin-bottom:10px">
      ${sale.items.map(i => `<div class="rline"><span>${esc(i.name)}</span></div><div class="rline" style="color:#5a6472;font-size:11.5px"><span>${i.unit==='kq'?fmtQty(i.qty):i.qty} × ${fmt(i.price)}</span><span>${fmt(i.line_total)}</span></div>`).join("")}
    </div>
    <div class="rline"><span>Ara cəm:</span><span>${fmt(sale.subtotal)}</span></div>
    <div class="rline"><span>${taxLabel(sale.vat_percent ?? VAT_P)}:</span><span>${fmt(sale.vat)}</span></div>
    ${sale.fiscal && sale.fiscal.no ? `<div class="rline" style="font-size:11px;color:#5a6472"><span>Aparat çeki № ${sale.fiscal.no}</span><span>${esc(sale.fiscal.short || "")}</span></div>` : ""}
    <div class="rline" style="font-size:14px;font-weight:800;padding:8px 0;border-top:1px solid #1A1F2B;margin-top:6px"><span>CƏMİ:</span><span>${fmt(sale.total)}</span></div>
    ${sale.new_debt != null ? `<div style="font-size:11px;color:#5a6472;margin-top:10px">Ödəniş növü: Nisyə (${esc(sale.customer_name)})<br>Cari qalıq borc: ${fmt(sale.new_debt)}</div>` : ""}
    ${fh ? `<div style="text-align:center;font-size:10.5px;color:#5a6472;margin-top:12px;line-height:1.5">Fiskal ID: <b style="color:#1A1F2B">${esc(sale.fiscal.short || "")}</b><br>Çeki yoxla: monitoring.e-kassa.az</div>` : ""}
    <div style="text-align:center;font-size:11px;margin-top:14px">Təşəkkür edirik! Yenə gözləyirik.</div>`;
  document.getElementById("modal-sale").classList.remove("hidden");
}
document.getElementById("sale-new").addEventListener("click", closeModals);
document.getElementById("sale-print").addEventListener("click", () => window.print());

/* ---------- park (gözləyən çek) ---------- */
document.getElementById("park").addEventListener("click", async () => {
  if (!cart.length) return toast("Səbət boşdur");
  try {
    const r = await post("/api/parked", { items: cart.map(l => ({ product_id: l.product_id, qty: l.qty })), customer_id: selectedCustomerId });
    toast(`Çek saxlanıldı: #${r.no}`); cart = []; renderCart(); loadParkBadge();
  } catch (e) { toast(e.message); }
});
async function loadParked() {
  const list = await api("/api/parked");
  const el = document.getElementById("pending-list"); el.innerHTML = "";
  if (!list.length) el.innerHTML = "<small>Gözləyən çek yoxdur</small>";
  list.forEach(p => {
    const row = document.createElement("div"); row.className = "ticket";
    row.innerHTML = `<span class="nm"><b>#${esc(p.no)}</b> <small>${p.ts.slice(0,16)}</small><br><small>${esc(p.customer_name || "Nağd")} · ${p.items.length} məhsul</small></span>
      <b>${fmt(p.subtotal)}</b><button class="restorebtn">🛒 Səbətə qaytar</button><button class="unparkbtn">🗑 Sil</button>`;
    row.querySelector(".restorebtn").addEventListener("click", async () => {
      cart = p.items.map(i => ({ product_id: i.product_id, name: i.name, unit: i.unit, price: i.price, qty: i.qty }));
      await del(`/api/parked/${p.id}`); showView("kassa"); renderCart(); loadParkBadge();
    });
    row.querySelector(".unparkbtn").addEventListener("click", async () => {
      try { await withApproval("Gözləyən çek silinir", (pin) => post(`/api/parked/${p.id}/discard`, { approve_pin: pin })); }
      catch (e) { if (!e.cancelled) toast(e.message); return; }
      loadParked(); loadParkBadge();
    });
    el.appendChild(row);
  });
}
async function loadParkBadge() {
  const list = await api("/api/parked");
  const b = document.getElementById("park-badge");
  if (list.length) { b.hidden = false; b.textContent = list.length; } else b.hidden = true;
}

/* ===================== STOK ===================== */
let stockAll = [], stockCat = "Hamısı", stockPage = 1, editingProductId = null, pfImageB64 = null;
const STOCK_PAGE_SIZE = 8;

async function loadStock() {
  stockAll = await api("/api/products?all=1");
  if (!STD_CATS.length) { try { STD_CATS = await api("/api/categories/standard"); } catch (e) {} }
  const dl = document.getElementById("cat-list"); dl.innerHTML = [...new Set([...STD_CATS, ...stockAll.map(p => p.category)])].map(c => `<option value="${esc(c)}">`).join("");
  renderStockChips(); stockPage = 1; renderStockTable(); resetProductForm(); updatePhotoBtn();
}
/* Şəkli olmayan mallar: barkoda görə şəkli bazadan (əvvəl yerli kataloq, sonra internet) yüklə */
const noPhoto = () => stockAll.filter(p => !p.image && /^\d{8,14}$/.test(p.barcode || ""));
function updatePhotoBtn() {
  const b = document.getElementById("stock-photos"), n = noPhoto().length;
  b.classList.toggle("hidden", !(ME.role === "admin" && n)); b.textContent = `🖼 Şəkilsiz mallar (${n})`;
}
document.getElementById("stock-photos").addEventListener("click", async (e) => {
  const btn = e.currentTarget, list = noPhoto(); if (!list.length) return;
  btn.disabled = true; let ok = 0; const fail = [];
  for (let i = 0; i < list.length; i++) {
    btn.textContent = `🖼 Yüklənir ${i + 1}/${list.length}…`;
    try { await post(`/api/products/${list[i].id}/fetch-image`); ok++; }
    catch (err) { fail.push(`${list[i].name}: ${err.message}`); }
  }
  btn.disabled = false;
  toast(`Şəkil yükləndi: ${ok}` + (fail.length ? ` · alınmadı: ${fail.length} (${fail[0]})` : ""));
  await loadStock(); loadCatalog();
});
document.getElementById("pf-photo").addEventListener("click", async (e) => {
  const code = document.getElementById("pf-barcode").value.trim(), btn = e.currentTarget;
  if (!/^\d{8,14}$/.test(code)) return toast("Əvvəlcə malın barkodunu yazın (8–14 rəqəm)");
  btn.disabled = true; btn.textContent = "Axtarılır…";
  try {
    const r = await api(`/api/barcode-photo/${code}`);
    pfImageB64 = r.image_b64; const box = document.getElementById("pf-img");
    box.innerHTML = `<img src="${r.image_b64}">`; box.classList.add("photo");
    toast("Şəkil tapıldı — yadda saxlamaq üçün «Məhsulu yenilə» basın");
  } catch (err) { toast(err.message); }
  finally { btn.disabled = false; btn.textContent = "🖼 Bazadan şəkil"; }
});
function renderStockChips() {
  const el = document.getElementById("stock-chips"); el.innerHTML = "";
  const cats = ["Hamısı", ...new Set(stockAll.map(p => p.category))];
  cats.forEach(c => {
    const b = document.createElement("button"); b.className = "chip" + (stockCat === c ? " on" : ""); b.textContent = c;
    b.addEventListener("click", () => { stockCat = c; stockPage = 1; renderStockChips(); renderStockTable(); });
    el.appendChild(b);
  });
}
function stockFiltered() {
  const q = (document.getElementById("stock-search").value || "").trim().toLowerCase();
  return stockAll.filter(p => (stockCat === "Hamısı" || p.category === stockCat) && (!q || p.name.toLowerCase().includes(q) || (p.barcode || "").includes(q)));
}
function renderStockTable() {
  const list = stockFiltered();
  document.getElementById("stock-count").textContent = `Cəmi: ${stockAll.length} məhsul`;
  const pages = Math.max(1, Math.ceil(list.length / STOCK_PAGE_SIZE));
  stockPage = Math.min(stockPage, pages);
  const pageItems = list.slice((stockPage - 1) * STOCK_PAGE_SIZE, stockPage * STOCK_PAGE_SIZE);
  document.getElementById("stock-body").innerHTML = pageItems.map(p => `
    <tr${p.active ? "" : ' style="opacity:.5"'}>
      <td><span class="pname"><span class="pic" style="background:${p.image ? "#EDEAE3" : p.cat_bg}">${prodVisual(p)}</span>
        <span><b style="display:block">${esc(p.name)}</b>${p.label ? `<small>${esc(p.label)}</small>` : ""}</span></span></td>
      <td class="muted">${esc(p.barcode || "—")}</td>
      <td>${esc(p.category)}</td>
      <td>${p.unit === "kq" ? "Çəkili /kq" : "Ədəd"}</td>
      <td class="tabular" style="font-weight:700">${fmt(p.price)}${p.unit === "kq" ? " /kq" : ""}</td>
      <td class="tabular" style="font-weight:700">${p.stock.toFixed(p.unit === "kq" ? 2 : 0)} ${p.unit}
        ${p.min_stock && p.stock <= p.min_stock ? `<small class="lowstock">Az qalıb: ${p.min_stock.toFixed(p.unit === "kq" ? 2 : 0)} ${p.unit}</small>` : ""}</td>
      <td><button class="starbtn${p.fav ? " on" : ""}" data-id="${p.id}" title="${p.fav ? "Tez-tez satılanlardan çıxar" : "Tez-tez satılanlara əlavə et"}">★</button><button class="editbtn" data-id="${p.id}">Düzəliş et</button></td>
    </tr>`).join("") || `<tr><td colspan="7"><small>Nəticə yoxdur</small></td></tr>`;
  document.querySelectorAll("#stock-body .editbtn").forEach(b => b.addEventListener("click", () => loadProductForm(Number(b.dataset.id))));
  document.querySelectorAll("#stock-body .starbtn").forEach(b => b.addEventListener("click", async () => {
    const id = Number(b.dataset.id), p = stockAll.find(x => x.id === id); if (!p) return;
    try {
      await withApproval("Tez-tez satılanlar", (pin) => put(`/api/products/${id}`, { fav: p.fav ? 0 : 1, approve_pin: pin }));
      toast(p.fav ? "Sıradan çıxarıldı" : "Tez-tez satılanlara əlavə olundu");
      await loadStock(); await loadCatalog();
    } catch (e) { if (!e.cancelled) toast(e.message); }
  }));
  document.getElementById("stock-page").textContent = `Səhifə: ${stockPage} / ${pages}`;
  const pb = document.getElementById("stock-pages"); pb.innerHTML = "";
  const prev = document.createElement("button"); prev.className = "nav"; prev.textContent = "‹ Əvvəlki"; prev.disabled = stockPage <= 1;
  prev.addEventListener("click", () => { stockPage--; renderStockTable(); }); pb.appendChild(prev);
  for (let i = 1; i <= pages; i++) {
    const n = document.createElement("button"); n.textContent = i; n.className = i === stockPage ? "on" : "";
    n.addEventListener("click", () => { stockPage = i; renderStockTable(); }); pb.appendChild(n);
  }
  const next = document.createElement("button"); next.className = "nav"; next.textContent = "Növbəti ›"; next.disabled = stockPage >= pages;
  next.addEventListener("click", () => { stockPage++; renderStockTable(); }); pb.appendChild(next);
}
document.getElementById("stock-search").addEventListener("input", () => { stockPage = 1; renderStockTable(); });

function resetProductForm() {
  editingProductId = null; pfImageB64 = null;
  document.getElementById("pf-title").textContent = "Yeni məhsul əlavə et";
  document.getElementById("pf-sub").textContent = "Məhsul məlumatlarını və stok miqdarını daxil edin";
  document.getElementById("pf-stock-lbl").textContent = "İlkin stok miqdarı";
  ["pf-name","pf-cat","pf-label","pf-price","pf-cost","pf-barcode","pf-stock","pf-min"].forEach(id => document.getElementById(id).value = "");
  document.getElementById("pf-img").innerHTML = "📦"; document.getElementById("pf-img").classList.remove("photo");
  setUnit("ədəd"); setActive(1);
  document.getElementById("pf-active-wrap").classList.add("hidden");
  document.getElementById("pf-save").textContent = "Məhsulu yadda saxla";
  document.getElementById("pf-cancel").classList.add("hidden");
}
function setUnit(u) { document.querySelectorAll("#pf-unit button").forEach(b => b.classList.toggle("on", b.dataset.u === u)); document.getElementById("pf-stock-lbl").textContent = editingProductId ? "Stok miqdarı" : "İlkin stok miqdarı"; }
function setActive(v) { document.querySelectorAll("#pf-active button").forEach(b => b.classList.toggle("on", Number(b.dataset.a) === v)); }
document.querySelectorAll("#pf-unit button").forEach(b => b.addEventListener("click", () => setUnit(b.dataset.u)));
document.querySelectorAll("#pf-active button").forEach(b => b.addEventListener("click", () => setActive(Number(b.dataset.a))));

function loadProductForm(id) {
  const p = stockAll.find(x => x.id === id); if (!p) return;
  editingProductId = id; pfImageB64 = null;
  document.getElementById("pf-title").textContent = "Məhsulu düzəlt";
  document.getElementById("pf-sub").textContent = p.name;
  document.getElementById("pf-name").value = p.name;
  document.getElementById("pf-cat").value = p.category;
  document.getElementById("pf-label").value = p.label || "";
  setUnit(p.unit);
  document.getElementById("pf-price").value = p.price.toFixed(2).replace(".", ",");
  document.getElementById("pf-cost").value = p.cost != null ? p.cost.toFixed(2).replace(".", ",") : "";
  document.getElementById("pf-barcode").value = p.barcode || "";
  document.getElementById("pf-stock").value = String(p.stock).replace(".", ",");
  document.getElementById("pf-min").value = String(p.min_stock).replace(".", ",");
  document.getElementById("pf-img").innerHTML = prodVisual(p); document.getElementById("pf-img").classList.toggle("photo", !!p.image);
  document.getElementById("pf-active-wrap").classList.remove("hidden"); setActive(p.active);
  document.getElementById("pf-save").textContent = "Məhsulu yenilə";
  document.getElementById("pf-cancel").classList.remove("hidden");
  document.getElementById("pform").scrollIntoView({ behavior: "smooth", block: "nearest" });
}
/* barkod → beynəlxalq açıq baza: ad, bölmə, ölçü, şəkil */
let STD_CATS = [];
async function fillFromBarcode(code, quiet) {
  code = (code || "").trim();
  if (!/^\d{8,14}$/.test(code)) { if (!quiet) toast("Barkod 8–14 rəqəm olmalıdır"); return false; }
  const btn = document.getElementById("pf-lookup"); btn.disabled = true; btn.textContent = "Axtarılır…";
  try {
    const r = await api(`/api/barcode-lookup/${code}`);
    if (r.local) { toast(`Bu barkod artıq var: ${r.name}`); loadProductForm(r.id); return true; }
    if (!r.found) { toast("Bu barkod beynəlxalq bazada tapılmadı — adı əllə yazın"); document.getElementById("pf-name").focus(); return false; }
    document.getElementById("pf-name").value = r.name;
    if (r.category) document.getElementById("pf-cat").value = r.category;
    if (r.label) document.getElementById("pf-label").value = r.label;
    toast(`Tapıldı: ${r.name} — qiyməti yazın`);
    if (r.has_image) {
      const box = document.getElementById("pf-img"); box.innerHTML = `<small style="font-size:10px">şəkil yüklənir…</small>`;
      api(`/api/barcode-image/${code}`).then(im => {
        if (document.getElementById("pf-barcode").value.trim() !== code) return;   // forma artıq başqa maldadır
        pfImageB64 = im.image_b64; box.innerHTML = `<img src="${im.image_b64}">`; box.classList.add("photo");
      }).catch(() => { if (document.getElementById("pf-barcode").value.trim() === code) box.innerHTML = "📦"; });
    }
    document.getElementById("pf-price").focus();
    return true;
  } catch (e) { toast(e.message); return false; }
  finally { btn.disabled = false; btn.textContent = "🔎 Bazadan doldur"; }
}
document.getElementById("pf-lookup").addEventListener("click", () => fillFromBarcode(document.getElementById("pf-barcode").value));
document.getElementById("pf-barcode").addEventListener("keydown", (e) => {
  if (e.key !== "Enter") return; e.preventDefault();
  if (!editingProductId && !document.getElementById("pf-name").value.trim()) fillFromBarcode(e.target.value);
});
let nbTimer = null;
function showNewBarcodeBar(code) {
  const bar = document.getElementById("newbc");
  document.getElementById("newbc-code").textContent = code;
  bar.classList.remove("hidden");
  document.getElementById("newbc-add").onclick = () => { bar.classList.add("hidden"); newProductFromScan(code); };
  clearTimeout(nbTimer); nbTimer = setTimeout(() => bar.classList.add("hidden"), 9000);
}
document.getElementById("newbc-x").addEventListener("click", () => document.getElementById("newbc").classList.add("hidden"));
async function newProductFromScan(code) {
  showView("stock");
  await new Promise(r => setTimeout(r, 300));
  resetProductForm();
  document.getElementById("pf-barcode").value = code;
  document.getElementById("pform").scrollIntoView({ behavior: "smooth", block: "nearest" });
  fillFromBarcode(code, true);
}
document.getElementById("stock-new").addEventListener("click", () => {
  // forma həmişə sağdadır — basılanda təmizlənir, görünən yerə gəlir, qısa yanır və ad xanası seçilir
  resetProductForm();
  const f = document.getElementById("pform");
  f.scrollIntoView({ behavior: "smooth", block: "start" });
  f.classList.remove("flash"); void f.offsetWidth; f.classList.add("flash");
  setTimeout(() => document.getElementById("pf-name").focus(), 250);
});
document.getElementById("stock-receive").addEventListener("click", () => showView("receive"));
document.getElementById("rc-back").addEventListener("click", () => showView("stock"));
document.getElementById("pf-cancel").addEventListener("click", resetProductForm);
document.getElementById("pf-file").addEventListener("change", (e) => {
  const f = e.target.files[0]; if (!f) return;
  const reader = new FileReader();
  reader.onload = () => { pfImageB64 = reader.result; document.getElementById("pf-img").innerHTML = `<img src="${reader.result}">`; document.getElementById("pf-img").classList.add("photo"); };
  reader.readAsDataURL(f);
});
document.getElementById("pf-save").addEventListener("click", async () => {
  const payload = {
    name: document.getElementById("pf-name").value.trim(),
    category: document.getElementById("pf-cat").value.trim(),
    label: document.getElementById("pf-label").value.trim(),
    unit: document.querySelector("#pf-unit button.on").dataset.u,
    price: (document.getElementById("pf-price").value || "").replace(",", "."),
    barcode: document.getElementById("pf-barcode").value.trim(),
    stock: (document.getElementById("pf-stock").value || "0").replace(",", "."),
    min_stock: (document.getElementById("pf-min").value || "0").replace(",", "."),
  };
  if (ME.role === "admin") payload.cost = (document.getElementById("pf-cost").value || "").replace(",", ".") || null;
  if (editingProductId && ME.role === "admin") payload.active = Number(document.querySelector("#pf-active button.on").dataset.a);
  if (pfImageB64) payload.image_b64 = pfImageB64;
  if (!payload.name) return toast("Məhsulun adı lazımdır");
  try {
    const reason = editingProductId ? "Stok düzəlişi" : "Yeni məhsul";
    await withApproval(reason, (pin) => editingProductId ? put(`/api/products/${editingProductId}`, { ...payload, approve_pin: pin }) : post("/api/products", { ...payload, approve_pin: pin }));
    toast(editingProductId ? "Məhsul yeniləndi" : "Məhsul əlavə olundu");
    await loadStock(); await loadCatalog();
  } catch (e) { if (!e.cancelled) toast(e.message); }
});

/* ===================== İADƏ ===================== */
let retSale = null, retSelected = {};
document.getElementById("ret-search").addEventListener("keydown", async (e) => {
  if (e.key !== "Enter") return;
  const q = document.getElementById("ret-search").value.trim(); if (!q) return;
  try {
    retSale = await api(`/api/sales/by-no/${encodeURIComponent(q)}`); retSelected = {};
    // qaytarış üsulu default olaraq satışın ödəniş üsulu ilə eyni olsun
    retMethod = retSale.payment; // qaytarış yalnız satışın ödəniş üsulu ilə olur
    renderRetSale();
  }
  catch (e2) { toast(e2.message); document.getElementById("ret-sale").innerHTML = ""; document.getElementById("ret-summary").innerHTML = ""; }
});
function renderRetSale() {
  const s = retSale;
  const el = document.getElementById("ret-sale");
  el.innerHTML = `<div class="saleticket">
    <div class="stline"><span><span class="tag">Çek #${s.no}</span>
      <span style="display:block;font-size:13px;margin-top:6px"><b>${s.customer_name ? "Müştəri: " + esc(s.customer_name) : "Nağd müştəri"}</b> · ${esc(s.payment)}</span></span>
      <span style="text-align:right"><small>${s.ts}</small><b style="display:block;font-size:16px">Cəmi: ${fmt(s.total)}</b></span></div>
    <div class="retfis">
      <small>${s.fiscal_no ? `Kassa aparatı: çek № ${s.fiscal_no} · ${esc(s.fiscal_short || "")}${s.fiscal_mode === "test" ? " · test serveri" : ""}` : esc(s.fiscal_note || "Kassa aparatından keçməyib")}</small>
      <span class="flex1"></span>
      ${s.fiscal_no ? `<button id="ret-copy" class="minibtn">🖨 Surəti aparatda çap et</button>` : ""}
      ${s.z_id == null && !(s.returns || []).length ? `<button id="ret-void" class="minibtn danger">Çeki ləğv et (storno)</button>` : ""}
    </div>
    <div id="ret-items"></div>
  </div>`;
  const cp = document.getElementById("ret-copy");
  if (cp) cp.addEventListener("click", async () => {
    try { const r = await post(`/api/fiscal/copy/${s.id}`); toast(r.printed ? "Surət aparatda çap olundu" : "Sənəd tapıldı, amma çap alınmadı (kağız?)"); }
    catch (e) { toast(e.message); }
  });
  const vb = document.getElementById("ret-void");
  if (vb) vb.addEventListener("click", async () => {
    try {
      const r = await withApproval(`Çek #${s.no} tam ləğv olunur`, (pin) => post(`/api/sales/${s.id}/void`, { approve_pin: pin }));
      toast(`Çek #${r.no} ləğv edildi` + (r.fiscal && r.fiscal.no ? ` · aparat №${r.fiscal.no}` : ""));
      retSale = null; retSelected = {}; document.getElementById("ret-sale").innerHTML = ""; document.getElementById("ret-summary").innerHTML = "";
      await loadCatalog(); refreshFiscal(true);
    } catch (e) { if (!e.cancelled) toast(e.message); }
  });
  const items = document.getElementById("ret-items");
  items.innerHTML = s.items.map(i => {
    const left = round2(i.qty - i.returned); const sel = retSelected[i.id] || 0;
    return `<div class="ritem${left <= 0 ? " done" : ""}">
      <span class="flex1"><b style="display:block;font-size:14.5px">${esc(i.name)}</b><small>${fmt(i.price)} / ${i.unit}${i.returned ? ` · artıq ${fmtNum(i.returned,i.unit)} qaytarılıb` : ""}</small></span>
      <b class="tabular">${fmt(i.line_total)}</b>
      <span style="display:flex;align-items:center;gap:8px">
        <button class="rqbtn" data-id="${i.id}" data-d="-1">–</button><b class="qty" data-qty="${i.id}">${fmtNum(sel,i.unit)}</b><button class="rqbtn" data-id="${i.id}" data-d="1">+</button>
      </span></div>`;
  }).join("");
  function round2(x) { return Math.round((x + 1e-9) * 1000) / 1000; }
  items.querySelectorAll(".rqbtn").forEach(b => b.addEventListener("click", () => {
    const id = Number(b.dataset.id); const it = s.items.find(x => x.id === id); const left = round2(it.qty - it.returned);
    const step = it.unit === "kq" ? 0.1 : 1; let v = (retSelected[id] || 0) + step * Number(b.dataset.d);
    v = Math.max(0, Math.min(left, Math.round(v * 1000) / 1000));
    retSelected[id] = v; renderRetSale();
  }));
  renderRetSummary();
}
function fmtNum(n, unit) { return unit === "kq" ? fmtQty(n) : String(n); }
function renderRetSummary() {
  const s = retSale; const el = document.getElementById("ret-summary");
  const lines = Object.entries(retSelected).filter(([, q]) => q > 0).map(([id, q]) => {
    const it = s.items.find(x => x.id === Number(id)); return { it, q, lt: Math.round(q * it.price * 100) / 100 };
  });
  const total = Math.round(lines.reduce((a, l) => a + l.lt, 0) * 100) / 100;
  const debt = s.customer_debt;
  const method = retMethod || "nağd";
  // istisna: kart çekinə nağd; borcu tam ödənmiş nisyə çekinə nağd — admin PIN + qeyd məcburi
  const cashExc = s.payment === "kart" || (s.payment === "nisyə" && s.customer_id && debt <= 0.004);
  const keepReason = document.getElementById("ret-reason")?.value, keepNote = document.getElementById("ret-note")?.value;
  el.innerHTML = `<b class="h3" style="margin-bottom:14px">İadə xülasəsi — #${s.no}</b>
    ${lines.length ? lines.map(l => `<div style="display:flex;justify-content:space-between;align-items:baseline;margin-bottom:10px">
        <span><b style="display:block;font-size:14.5px">${esc(l.it.name)}</b><small>${fmtNum(l.q,l.it.unit)} ${l.it.unit} × ${fmt(l.it.price)}</small></span>
        <b class="tabular" style="font-size:15px">${fmt(l.lt)}</b></div>`).join("") : `<div class="rethint">Qaytarılan malın sayını soldakı <b>+</b> düyməsi ilə seçin</div>`}
    <label class="lbl" style="margin-top:10px">Qaytarılma səbəbi</label>
    <select id="ret-reason" class="plaininput" style="width:100%;margin-bottom:12px">
      <option>Keyfiyyət / Uyğunsuzluq</option><option>Səhv məhsul verilib</option><option>Müştəri fikrini dəyişdi</option><option>Qüsurlu / vaxtı keçib</option><option>Digər</option>
    </select>
    <input id="ret-note" class="plaininput" style="width:100%;margin-bottom:16px" placeholder="Qeyd (könüllü)">
    <label class="lbl">Qaytarılma üsulu</label>
    <div class="row2" style="grid-template-columns:${s.customer_id ? "1fr 1fr 1fr" : "1fr 1fr"};margin-bottom:6px">
      ${s.customer_id ? `<button class="method${method === "nisyə" ? " on" : ""}" data-m="nisyə" ${s.payment !== "nisyə" ? "disabled" : ""}>Nisyə borcundan silinəcək${method === "nisyə" ? `<b style="display:block;font-size:13.5px;margin-top:2px">-${fmt(total)}</b>` : ""}</button>` : ""}
      <button class="method${method === "nağd" ? " on" : ""}${cashExc ? " exc" : ""}" data-m="nağd" ${s.payment !== "nağd" && !cashExc ? "disabled" : ""}>Nağd qaytarış${cashExc ? `<small style="display:block;font-weight:600">istisna · admin icazəsi</small>` : ""}</button>
      <button class="method${method === "kart" ? " on" : ""}" data-m="kart" ${s.payment !== "kart" ? "disabled" : ""}>Kart (POS)</button>
    </div>
    ${method !== s.payment
      ? `<div class="excwarn">İstisna: ${s.payment === "kart" ? "kart çekinə nağd pul verilir (POS-dan qaytarmaq mümkün deyil)" : "müştərinin borcu tam ödənilib, pul nağd verilir"}. Səbəbi <b>Qeyd</b> xanasına yazın — admin PIN-i ilə təsdiqlənir və jurnala «İSTİSNA» kimi yazılır.</div>`
      : `<small class="sub" style="display:block;margin-bottom:16px">Çek ${esc(s.payment)} ilə ödənilib — pul ${s.payment === "nisyə" ? "borcdan silinməklə" : s.payment === "kart" ? "karta" : "nağd"} qaytarılır.${cashExc ? " İstisna hallarda admin icazəsi ilə nağd verilə bilər." : ""}</small>`}
    <div class="sumrow"><span>Qaytarılacaq məbləğ</span><b class="tabular">${fmt(total)}</b></div>
    ${s.customer_id ? `<div class="sumrow div"><span>Müştərinin cari borcu</span><b class="tabular">${fmt(debt)}</b></div>
       <div class="sumrow tot"><b>${method !== "nisyə" ? "Borc dəyişmir" : debt - total < -0.004 ? "İadədən sonra müştərinin avansı" : "İadədən sonra borc"}</b><b class="tabular">${fmt(method === "nisyə" ? Math.abs(debt - total) : debt)}</b></div>` : ""}
    <button id="ret-submit" class="checkout" style="width:100%">${lines.length ? `İadəni rəsmiləşdir — ${fmt(total)}` : "Əvvəlcə malın sayını seçin (+)"}</button>`;
  if (keepReason) document.getElementById("ret-reason").value = keepReason;
  if (keepNote) document.getElementById("ret-note").value = keepNote;
  document.querySelectorAll('#ret-items .rqbtn[data-d="1"]').forEach(b => b.classList.toggle("hint", !lines.length && !b.closest(".ritem.done")));
  el.querySelectorAll(".method").forEach(b => b.addEventListener("click", () => { retMethod = b.dataset.m; renderRetSummary(); }));
  const btn = document.getElementById("ret-submit"); if (btn) { btn.disabled = !lines.length; btn.addEventListener("click", submitReturn); }
}
let retMethod = "nağd";
async function submitReturn() {
  const lines = Object.entries(retSelected).filter(([, q]) => q > 0).map(([id, q]) => ({ sale_item_id: Number(id), qty: q }));
  if (!lines.length) return;
  const reason = document.getElementById("ret-reason").value;
  const note = document.getElementById("ret-note").value.trim();
  const isExc = retMethod !== retSale.payment;
  if (isExc && !note) { toast("İstisna qaytarış: səbəbi «Qeyd» xanasına yazın"); document.getElementById("ret-note").focus(); return; }
  try {
    const r = await withApproval(isExc ? "İadə — İSTİSNA: nağd qaytarış" : "İadə", (pin) => post("/api/returns", { sale_id: retSale.id, items: lines, method: retMethod, reason, note, approve_pin: pin }));
    toast(`İadə rəsmiləşdirildi: ${r.no}` + (r.fiscal && r.fiscal.no ? ` · aparat №${r.fiscal.no}` : (r.fiscal && r.fiscal.note ? ` · ${r.fiscal.note}` : "")));
    refreshFiscal(true);
    retSale = null; retSelected = {}; document.getElementById("ret-sale").innerHTML = ""; document.getElementById("ret-summary").innerHTML = ""; document.getElementById("ret-search").value = "";
    await loadCatalog(); loadReturnsRecent();
  } catch (e) { if (!e.cancelled) toast(e.message); }
}
async function loadReturnsRecent() {
  const list = await api("/api/returns?limit=10");
  document.getElementById("ret-recent").innerHTML = `<b class="h3" style="display:block;margin-bottom:10px">Son iadələr</b>` +
    (list.length ? `<table class="tbl"><thead><tr><th>№</th><th>Çek</th><th>Üsul</th><th class="r">Məbləğ</th></tr></thead><tbody>${list.map(r =>
      `<tr><td>${r.no}</td><td>#${String(r.sale_no).padStart(6,"0")}</td><td>${esc(r.method)}</td><td class="r tabular">${fmt(r.total)}</td></tr>`).join("")}</tbody></table>` : "<small>İadə yoxdur</small>");
}

/* ===================== HESABAT ===================== */
async function loadReports() {
  const d = await api("/api/reports/current");
  document.getElementById("rep-shift").textContent = `Növbə başlanğıcı: ${d.shift_start}`;
  document.getElementById("kpis").innerHTML = `
    <div class="kpi"><small>Ümumi satış</small><b class="tabular">${fmt(d.gross)}</b></div>
    <div class="kpi"><small>Nağd kassa</small><b class="tabular">${fmt(d.sales["nağd"])}</b></div>
    <div class="kpi"><small>Kart (POS)</small><b class="tabular">${fmt(d.sales["kart"])}</b></div>
    <div class="kpi"><small>Nisyə satış</small><b class="tabular">${fmt(d.sales["nisyə"])}</b></div>
    <div class="kpi"><small>Çek sayı / Orta çek</small><b class="tabular">${d.count}</b><small style="display:block;margin-top:4px">Orta çek: ${fmt(d.avg)}</small></div>`;
  document.getElementById("kpis2").innerHTML = `
    <div class="kpi${d.returns_total ? " warn" : ""}"><small>İadələr (${d.returns_count})</small><b class="tabular">${fmt(d.returns_total)}</b></div>
    <div class="kpi"><small>Nağd gözlənilən kassa</small><b class="tabular">${fmt(d.cash_expected)}</b></div>
    <div class="kpi"><small>Borc ödənişləri (${d.payments_count})</small><b class="tabular">${fmt(d.debt_payments["nağd"] + d.debt_payments["kart"])}</b></div>
    <div class="kpi"><small>Xalis satış</small><b class="tabular">${fmt(d.net)}</b></div>`;
  document.getElementById("chart-sub").textContent = `Bu növbə · ${d.shift_start.slice(0, 10)}`;
  document.getElementById("chart").innerHTML = buildChart(d.hourly);
  document.getElementById("top").innerHTML = d.top.length ? "Ən çox satılan: " + d.top.map(t => `<b>${esc(t.name)}</b> (${fmtNum(t.qty, t.unit)} ${t.unit})`).join(" · ") : "";
  const sales = await api("/api/sales?limit=12");
  document.getElementById("recent-body").innerHTML = sales.map(s => `<tr><td>#${String(s.no).padStart(6,"0")}</td><td>${s.ts.slice(11,16)}</td>
    <td>${esc(s.customer_name || "Nağd müştəri")} <span class="tag">${esc(s.payment)}</span>${s.fiscal_no ? ` <span class="tag fis">aparat №${s.fiscal_no}</span>` : ""}</td><td class="r tabular">${fmt(s.total)}</td></tr>`).join("") || `<tr><td colspan="4"><small>Satış yoxdur</small></td></tr>`;
  const zs = await api("/api/reports/z?limit=20");
  document.getElementById("z-body").innerHTML = zs.map(z => `<tr><td>${z.no}</td><td>${z.opened.slice(0,16)} → ${z.closed.slice(0,16)}</td>
    <td>${esc(z.user_name)}${z.approver ? " / " + esc(z.approver) : ""}</td><td class="r">${z.data.count}</td>
    <td class="r tabular">${fmt(z.data.net)}</td><td class="r tabular">${fmt(z.data.cash_expected)}</td></tr>`).join("") || `<tr><td colspan="6"><small>Hələ Z-hesabat yoxdur</small></td></tr>`;
}
function buildChart(hourly) {
  if (!hourly.length) return `<small>Bu növbədə hələ satış yoxdur</small>`;
  const max = Math.max(...hourly.map(h => h.total), 1); const h = 200, padL = 46, padB = 24, barW = 28, gap = 16;
  const chartW = Math.max(560, padL + hourly.length * (barW + gap) + 20);
  let bars = "", labels = "";
  hourly.forEach((pt, i) => {
    const x = padL + i * (barW + gap); const bh = Math.round((pt.total / max) * (h - padB - 20)); const y = h - padB - bh;
    bars += `<rect x="${x}" y="${y}" width="${barW}" height="${bh}" fill="#11161F" rx="3"></rect>`;
    labels += `<text x="${x + barW / 2}" y="${h - 6}" font-size="10.5" fill="#646D79" text-anchor="middle">${esc(pt.h)}:00</text>`;
  });
  return `<svg viewBox="0 0 ${chartW} ${h}" width="100%" height="200" role="img" aria-label="Saatlıq satış qrafiki">
    <line x1="${padL}" y1="10" x2="${padL}" y2="${h - padB}" stroke="#ECE9E1"/><line x1="${padL}" y1="${h - padB}" x2="${chartW - 10}" y2="${h - padB}" stroke="#ECE9E1"/>
    <text x="${padL - 6}" y="16" font-size="10" fill="#646D79" text-anchor="end">${fmt(max)}</text>
    <text x="${padL - 6}" y="${h - padB}" font-size="10" fill="#646D79" text-anchor="end">0 ₼</text>
    ${bars}${labels}</svg>`;
}
document.getElementById("x-btn").addEventListener("click", async () => {
  const d = await api("/api/reports/current");
  if (FIS.mode !== "off") {
    try { const fx = await api("/api/fiscal/x-report"); if (fx.shift_open) d.fiscal = fx; else d.fiscal_closed = true; }
    catch (e) { d.fiscal_err = e.message; }
  }
  document.getElementById("z-title").textContent = "X-Hesabat (Aralıq)";
  document.getElementById("z-sub").textContent = "Növbə bağlanmır — sadəcə önbaxışdır";
  renderZContent(d, null, null);
  document.getElementById("modal-z").classList.remove("hidden");
});
let cashKind = "deposit";
function openCash(kind) {
  cashKind = kind;
  document.getElementById("cash-title").textContent = kind === "deposit" ? "Kassaya mədaxil" : "Kassadan məxaric";
  document.getElementById("cash-sub").textContent = FIS.mode === "off" ? "Yalnız Kassa Pro-da qeyd olunur (aparat söndürülüb)"
    : (kind === "deposit" ? "Aparatda mədaxil çeki vurulacaq" : "Aparatda məxaric çeki vurulacaq");
  document.getElementById("cash-amount").value = ""; document.getElementById("cash-note").value = "";
  document.getElementById("modal-cash").classList.remove("hidden");
  setTimeout(() => document.getElementById("cash-amount").focus(), 50);
}
document.getElementById("cashin-btn").addEventListener("click", () => openCash("deposit"));
document.getElementById("cashout-btn").addEventListener("click", () => openCash("withdraw"));
document.getElementById("cash-ok").addEventListener("click", async () => {
  const amount = (document.getElementById("cash-amount").value || "").replace(",", ".");
  const note = document.getElementById("cash-note").value.trim();
  if (!(Number(amount) > 0)) return toast("Məbləği yazın");
  try {
    const r = await withApproval(cashKind === "deposit" ? "Kassaya mədaxil" : "Kassadan məxaric",
      (pin) => post("/api/fiscal/cash", { kind: cashKind, amount, note, approve_pin: pin }));
    closeModals(); toast((cashKind === "deposit" ? "Mədaxil" : "Məxaric") + " rəsmiləşdi" + (r.fiscal_no ? ` · aparat №${r.fiscal_no}` : ""));
    loadReports(); refreshFiscal(true);
  } catch (e) { if (!e.cancelled) toast(e.message); }
});
document.getElementById("z-btn").addEventListener("click", async () => {
  try {
    const r = await withApproval("Z-Hesabat (növbənin bağlanması)", (pin) => post("/api/reports/z", { approve_pin: pin }));
    document.getElementById("z-title").textContent = `${r.no} bağlandı`;
    document.getElementById("z-sub").textContent = `${r.opened.slice(0,16)} → ${r.closed.slice(0,16)} · bağladı: ${r.user_name} · təsdiq: ${r.approver}`;
    renderZContent(r.data, r.user_name, r.approver);
    document.getElementById("modal-z").classList.remove("hidden");
    loadReports(); refreshFiscal(true);
  } catch (e) { if (!e.cancelled) toast(e.message); }
});
function renderZContent(d) {
  document.getElementById("z-content").innerHTML = `
    <div class="zrow"><span>Ümumi satış (brüt)</span><b class="tabular">${fmt(d.gross)}</b></div>
    <div class="zrow"><span>Nağd / Kart / Nisyə</span><b class="tabular">${fmt(d.sales["nağd"])} / ${fmt(d.sales["kart"])} / ${fmt(d.sales["nisyə"])}</b></div>
    <div class="zrow"><span>İadələr (${d.returns_count})</span><b class="tabular">-${fmt(d.returns_total)}</b></div>
    <div class="zrow"><span>Nisyə ödənişləri (${d.payments_count})</span><b class="tabular">${fmt(d.debt_payments["nağd"] + d.debt_payments["kart"])}</b></div>
    <div class="zrow"><span>Xalis satış</span><b class="tabular">${fmt(d.net)}</b></div>
    <div class="zrow"><span>Çek sayı / Orta çek</span><b class="tabular">${d.count} / ${fmt(d.avg)}</b></div>
    ${d.cash_in || d.cash_out ? `<div class="zrow"><span>Mədaxil / Məxaric</span><b class="tabular">+${fmt(d.cash_in || 0)} / −${fmt(d.cash_out || 0)}</b></div>` : ""}
    <div class="zrow" style="border-top:1px solid #1A1F2B;margin-top:6px;padding-top:10px"><span><b>Kassada olmalı nağd</b></span><b class="tabular" style="font-size:17px">${fmt(d.cash_expected)}</b></div>
    ${fiscalBlock(d)}`;
}
function fiscalBlock(d) {
  if (d.fiscal_err) return `<div class="fisz err">Kassa aparatı: ${esc(d.fiscal_err)}</div>`;
  if (d.fiscal_closed) return `<div class="fisz">Kassa aparatında növbə hazırda bağlıdır</div>`;
  const f = d.fiscal; if (!f) return "";
  return `<div class="fisz"><b>Kassa aparatı${f.mode === "test" ? " (test serveri)" : ""}${f.report_no ? ` · hesabat № ${f.report_no}` : ""}</b>
    <div class="zrow"><span>Satış (${f.sale_count})</span><b class="tabular">${fmt(f.sale_sum)}</b></div>
    <div class="zrow"><span>Nağd / Kart</span><b class="tabular">${fmt(f.sale_cash)} / ${fmt(f.sale_card)}</b></div>
    <div class="zrow"><span>Qaytarma (${f.refund_count}) / Ləğv (${f.void_count})</span><b class="tabular">−${fmt(f.refund_sum)} / −${fmt(f.void_sum)}</b></div>
    <div class="zrow"><span>Mədaxil / Məxaric</span><b class="tabular">+${fmt(f.deposit_sum)} / −${fmt(f.withdraw_sum)}</b></div>
    <div class="zrow"><span>Sənəd nömrələri</span><b class="tabular">${f.first_doc ?? "—"} – ${f.last_doc ?? "—"}${f.unsent ? ` · göndərilməmiş: ${f.unsent}` : ""}</b></div></div>`;
}

/* ===================== KASSA APARATI (eKassam) ===================== */
const FIS_MODE_AZ = { off: "söndürülüb", test: "test serveri", live: "real terminal" };
async function refreshFiscal(force) {
  try { FIS = await api("/api/fiscal/status" + (force ? "?force=1" : "")); } catch (e) { return; }
  VAT_P = Number(FIS.vat ?? 2);
  const lbl = document.getElementById("s-vat-lbl"); if (lbl) lbl.textContent = taxLabel(VAT_P);
  const dot = document.getElementById("fis-dot"), txt = document.getElementById("fis-text");
  dot.className = "dot " + (FIS.mode === "off" ? "off" : FIS.error ? "bad" : FIS.mode === "test" ? "test" : "");
  txt.textContent = FIS.mode === "off" ? "söndürülüb" : FIS.error ? "xəta" : (FIS.mode === "test" ? "test" : "real") + (FIS.shift_open ? " · növbə açıq" : " · növbə bağlı");
  document.getElementById("fis-pill").title = FIS.error || `Kassa aparatı: ${FIS_MODE_AZ[FIS.mode]}`;
  if (cart && cart.length) renderCart();
  renderFiscalInfo();
}
document.getElementById("fis-pill").addEventListener("click", () => {
  if (ME && ME.role === "admin") showView("admin");
  else toast(FIS.error || `Kassa aparatı: ${FIS_MODE_AZ[FIS.mode]}${FIS.mode !== "off" ? (FIS.shift_open ? " · növbə açıq" : " · növbə bağlı") : ""}`);
});
let fisForm = { mode: "test", bank: true };
async function loadFiscalSettings() {
  let s; try { s = await api("/api/fiscal/settings"); } catch (e) { return; }
  fisForm = { mode: s.mode, bank: s.bank };
  document.getElementById("fis-host").value = s.host ? s.host.replace(/^https?:\/\//, "").replace(/:9876\/api\/v1$/, "").replace(/\/api\/v1$/, "") : "";
  document.getElementById("fis-key").value = "";
  document.getElementById("fis-key").placeholder = s.key_set ? `yazılıb (${s.key_source}) — dəyişmək üçün yazın` : "terminaldakı açarı yazın";
  document.getElementById("fis-vat").value = String(Math.round(s.vat));
  renderFisForm();
  refreshFiscal(true);
}
function renderFisForm() {
  document.querySelectorAll("#fis-mode button").forEach(b => b.classList.toggle("on", b.dataset.m === fisForm.mode));
  document.querySelectorAll("#fis-bank button").forEach(b => b.classList.toggle("on", (b.dataset.b === "1") === fisForm.bank));
  document.getElementById("fis-mode-hint").textContent = {
    off: "Çeklər kassa aparatına göndərilmir — yalnız Kassa Pro-da qeyd olunur.",
    test: "Firmanın rəsmi test serveri (Cybernet test kassası). Vergiyə heç nə düşmür — sınaq üçün.",
    live: "Mağazadakı real terminal. Hər satış rəsmi fiskal çekdir və vergi uçotuna düşür!",
  }[fisForm.mode];
  document.getElementById("fis-mode-hint").classList.toggle("warn", fisForm.mode === "live");
}
document.querySelectorAll("#fis-mode button").forEach(b => b.addEventListener("click", () => { fisForm.mode = b.dataset.m; renderFisForm(); }));
document.querySelectorAll("#fis-bank button").forEach(b => b.addEventListener("click", () => { fisForm.bank = b.dataset.b === "1"; renderFisForm(); }));
function renderFiscalInfo() {
  const el = document.getElementById("fis-info"), st = document.getElementById("fis-state");
  if (!el) return;
  st.innerHTML = `<span class="dot ${FIS.mode === "off" ? "off" : FIS.error ? "bad" : FIS.mode === "test" ? "test" : ""}"></span>${FIS_MODE_AZ[FIS.mode] || ""}`;
  if (FIS.mode === "off") { el.innerHTML = ""; return; }
  if (FIS.error) { el.innerHTML = `<div class="fisrow err">${esc(FIS.error)}</div>`; return; }
  const d = FIS.device || {};
  el.innerHTML = `
    <div class="fisrow"><span>Bağlantı</span><b>qoşulu</b></div>
    <div class="fisrow"><span>Növbə</span><b>${FIS.shift_open ? "açıq · " + esc((FIS.shift_open_time || "").replace("T", " ").replace("Z", " UTC")) : "bağlı"}</b></div>
    ${d.object_name ? `<div class="fisrow"><span>Obyekt</span><b>${esc(d.object_name)}</b></div>
    <div class="fisrow"><span>Aparat</span><b>${esc(d.cashregister_model || "")} · ${esc(d.cashregister_factory_number || "")}</b></div>
    <div class="fisrow"><span>Son sənəd №</span><b>${esc(d.last_doc_number ?? "")}</b></div>` : ""}`;
}
document.getElementById("fis-save").addEventListener("click", async () => {
  const body = { mode: fisForm.mode, bank: fisForm.bank, vat: document.getElementById("fis-vat").value,
                 host: document.getElementById("fis-host").value.trim() };
  const key = document.getElementById("fis-key").value.trim(); if (key) body.key = key;
  if (fisForm.mode === "live" && FIS.mode !== "live") {
    toast("Diqqət: real rejimdə hər satış rəsmi fiskal çekdir");
  }
  try {
    await withApproval("Kassa aparatı ayarları", (pin) => put("/api/fiscal/settings", { ...body, approve_pin: pin }));
    toast("Kassa aparatı ayarları saxlanıldı"); loadFiscalSettings();
  } catch (e) { if (!e.cancelled) toast(e.message); }
});
document.getElementById("fis-check").addEventListener("click", async () => { await refreshFiscal(true); toast(FIS.error ? FIS.error : "Aparatla bağlantı var"); });
document.getElementById("fis-open").addEventListener("click", async () => {
  try { const r = await post("/api/fiscal/shift/open"); toast(r.already ? "Növbə artıq açıqdır" : "Aparatda növbə açıldı"); refreshFiscal(true); }
  catch (e) { toast(e.message); }
});

/* ===================== TƏRƏZİ ETİKETİ + KATALOQ ===================== */
async function loadScaleSettings() {
  try {
    const [c, ci] = await Promise.all([api("/api/scale-config"), api("/api/catalog/info")]);
    scaleCfg = c;
    document.getElementById("sc-on").checked = !!c.enabled;
    document.getElementById("sc-pref").value = c.prefixes.join(", ");
    document.getElementById("sc-val").value = c.value;
    document.getElementById("cat-info").textContent = ci.count
      ? `Yerli barkod kataloqu: ${ci.count.toLocaleString("az")} mal (${ci.built}). Bu mallar internetsiz və dərhal tanınır; qalanlar internetdən axtarılır.`
      : "Yerli barkod kataloqu yüklənməyib — barkodlar yalnız internetdən axtarılır.";
  } catch (e) { toast(e.message); }
}
document.getElementById("sc-save").addEventListener("click", async () => {
  const body = { enabled: document.getElementById("sc-on").checked, prefixes: document.getElementById("sc-pref").value,
                 value: document.getElementById("sc-val").value };
  try { scaleCfg = await withApproval("Tərəzi barkodu ayarı", (pin) => post("/api/scale-config", { ...body, approve_pin: pin })); toast("Tərəzi ayarı yadda saxlandı"); }
  catch (e) { if (!e.cancelled) toast(e.message); }
});

/* ===================== İDARƏETMƏ ===================== */
async function loadUsers() {
  const list = await api("/api/users");
  document.getElementById("users-list").innerHTML = list.map(u => `
    <div class="urow">
      <span class="av">${esc(u.name[0])}</span>
      <span class="nm"><b>${esc(u.name)}<span class="rolepill${u.role === "admin" ? " adm" : ""}">${u.role}</span>${!u.active ? '<span class="rolepill">deaktiv</span>' : ""}</b>
        <small>${u.must_change ? "PIN dəyişdirilməlidir" : ""}${u.locked ? " · <span class=\"lockpill\">kilidli</span>" : ""}</small></span>
      <span class="act">
        <button class="minibtn" data-act="pin" data-id="${u.id}">PIN sıfırla</button>
        ${u.locked ? `<button class="minibtn" data-act="unlock" data-id="${u.id}">Kiliddən çıxar</button>` : ""}
        <button class="minibtn" data-act="toggle" data-id="${u.id}" data-active="${u.active}">${u.active ? "Deaktiv et" : "Aktiv et"}</button>
      </span></div>`).join("");
  document.querySelectorAll("#users-list [data-act]").forEach(b => b.addEventListener("click", () => userAction(b.dataset.act, Number(b.dataset.id), b.dataset.active)));
}
async function userAction(act, id, activeStr) {
  try {
    if (act === "pin") {
      const pin = prompt("Yeni PIN (4–6 rəqəm):"); if (!pin) return;
      await withApproval("İstifadəçi PIN sıfırlanması", (apin) => put(`/api/users/${id}`, { pin, approve_pin: apin }));
      toast("PIN sıfırlandı — istifadəçi növbəti girişdə dəyişməlidir");
    } else if (act === "unlock") {
      await withApproval("Hesabın kiliddən çıxarılması", (apin) => put(`/api/users/${id}`, { unlock: true, approve_pin: apin }));
      toast("Kilid açıldı");
    } else if (act === "toggle") {
      const makeActive = activeStr === "0";
      await withApproval(makeActive ? "İstifadəçini aktivləşdir" : "İstifadəçini deaktiv et", (apin) => put(`/api/users/${id}`, { active: makeActive, approve_pin: apin }));
      toast(makeActive ? "Aktiv edildi" : "Deaktiv edildi");
    }
    loadUsers();
  } catch (e) { if (!e.cancelled) toast(e.message); }
}
document.getElementById("nu-add").addEventListener("click", async () => {
  const name = document.getElementById("nu-name").value.trim();
  const role = document.getElementById("nu-role").value;
  const pin = document.getElementById("nu-pin").value.trim();
  if (!name) return toast("Ad lazımdır");
  if (!/^\d{4,6}$/.test(pin)) return toast("PIN 4–6 rəqəm olmalıdır");
  try {
    await withApproval("Yeni istifadəçi", (apin) => post("/api/users", { name, role, pin, approve_pin: apin }));
    toast("İstifadəçi əlavə olundu"); ["nu-name","nu-pin"].forEach(id => document.getElementById(id).value = ""); loadUsers();
  } catch (e) { if (!e.cancelled) toast(e.message); }
});
let auditTimer = null;
document.getElementById("audit-q").addEventListener("input", () => { clearTimeout(auditTimer); auditTimer = setTimeout(loadAudit, 250); });
async function loadAudit() {
  const q = document.getElementById("audit-q").value.trim();
  const list = await api(`/api/audit?limit=300&q=${encodeURIComponent(q)}`);
  document.getElementById("audit-body").innerHTML = list.map(a => `<tr><td class="muted">${a.ts.slice(5,16)}</td>
    <td>${esc(a.user_name)}${a.user_role ? `<span class="rolepill${a.user_role==="admin"?" adm":""}">${esc(a.user_role)}</span>` : ""}</td>
    <td>${esc(a.action)}</td><td class="muted">${esc(a.detail)}</td><td class="muted">${esc(a.approver || "—")}</td></tr>`).join("") || `<tr><td colspan="5"><small>Qeyd yoxdur</small></td></tr>`;
}

/* ---------- modals / keyboard ---------- */
function closeModals() { document.querySelectorAll(".modal").forEach(m => { if (!m.dataset.forced) m.classList.add("hidden"); }); }
document.querySelectorAll("[data-close]").forEach(b => b.addEventListener("click", closeModals));
document.querySelectorAll(".modal").forEach(m => m.addEventListener("click", e => { if (e.target === m && !m.dataset.forced) closeModals(); }));

document.addEventListener("keydown", (e) => {
  const tag = (e.target.tagName || "").toLowerCase();
  if (document.getElementById("login") && !document.getElementById("login").classList.contains("hidden")) return;
  if (tag === "input" || tag === "select") { if (e.key === "Escape") closeModals(); return; }
  if (e.key === "F2") { e.preventDefault(); const vis = (v) => !document.getElementById(v).classList.contains("hidden");
    const s = document.getElementById(vis("view-stock") ? "stock-search" : vis("view-receive") ? "rc-scan" : "search"); s && s.focus(); }
  if (!document.getElementById("view-kassa").classList.contains("hidden")) {
    if (e.key === "F8") { e.preventDefault(); document.querySelector('[data-pay="nağd"]').click(); }
    if (e.key === "F9") { e.preventDefault(); document.querySelector('[data-pay="kart"]').click(); }
    if (e.key === "F10") { e.preventDefault(); document.querySelector('[data-pay="nisyə"]').click(); }
    if (e.key === "Enter" && document.querySelectorAll(".modal:not(.hidden)").length === 0) doCheckout();
  }
  if (e.key === "F4") {
    e.preventDefault();
    if (!document.getElementById("view-stock").classList.contains("hidden")) document.getElementById("stock-new").click();
    else if (!document.getElementById("view-credit").classList.contains("hidden")) document.getElementById("newcust-btn").click();
  }
  if (e.key === "F6" && !document.getElementById("view-reports").classList.contains("hidden")) { e.preventDefault(); document.getElementById("x-btn").click(); }
  if (e.key === "F12" && !document.getElementById("view-reports").classList.contains("hidden")) { e.preventDefault(); document.getElementById("z-btn").click(); }
  if (e.key === "Escape") {
    if (document.querySelectorAll(".modal:not(.hidden)").length) closeModals();
    else if (document.getElementById("back-btn").classList.contains("hidden") === false) showView("kassa");
  }
});

/* ---------- init ---------- */
initAuth();

/* ================= MAL QƏBULU ================= */
const RC_KEY = "kassa_rcv_draft";
let RC = { items: [], source: "əl ilə" }, rcProducts = [], rcSeq = 0;
const rcNum = (v) => { const x = parseFloat(String(v ?? "").replace(",", ".").replace(/[^\d.]/g, "")); return isFinite(x) ? x : null; };
const rcFmtIn = (v) => v == null || v === "" ? "" : String(v).replace(".", ",");

function rcSave() {
  try { localStorage.setItem(RC_KEY, JSON.stringify({ ...RC, items: RC.items.map(({ image_b64, ...r }) => r),
    supplier: document.getElementById("rc-supplier").value, invoice: document.getElementById("rc-invoice").value })); } catch (e) {}
}
function rcLoadDraft() {
  try {
    const d = JSON.parse(localStorage.getItem(RC_KEY) || "null"); if (!d) return;
    RC.items = d.items || []; RC.source = d.source || "əl ilə"; rcSeq = RC.items.reduce((m, r) => Math.max(m, r.key || 0), 0);
    document.getElementById("rc-supplier").value = d.supplier || ""; document.getElementById("rc-invoice").value = d.invoice || "";
    // qaralamada şəkillər saxlanmır — yeni malların şəklini yenidən gətir
    RC.items.filter(it => it.is_new && /^\d{8,14}$/.test(it.barcode || "")).forEach(it =>
      api(`/api/barcode-lookup/${it.barcode}`).then(r => r.has_image ? api(`/api/barcode-image/${it.barcode}`) : null)
        .then(im => { if (im) { it.image_b64 = im.image_b64; rcRender(); } }).catch(() => {}));
  } catch (e) {}
}
async function loadReceive() {
  const dt = document.getElementById("rc-date"); if (!dt.value) dt.value = new Date().toLocaleDateString("sv-SE");
  if (!RC.items.length) rcLoadDraft();
  try { rcProducts = await api("/api/products?all=1"); } catch (e) { rcProducts = products.slice(); }
  if (!STD_CATS.length) { try { STD_CATS = await api("/api/categories/standard"); } catch (e) {} }
  document.getElementById("cat-list").innerHTML = [...new Set([...STD_CATS, ...rcProducts.map(p => p.category)])].map(c => `<option value="${esc(c)}">`).join("");
  api("/api/suppliers").then(l => { document.getElementById("rc-sup-list").innerHTML = l.map(s => `<option value="${esc(s)}">`).join(""); }).catch(() => {});
  rcRender(); rcLoadHistory();
  setTimeout(() => document.getElementById("rc-scan").focus(), 50);
}

function rcValidate(it) {
  const e = [];
  if (!(it.qty > 0)) e.push("say");
  else if (it.unit === "ədəd" && it.qty !== Math.floor(it.qty)) e.push("say tam olmalıdır");
  if (it.cost != null && it.cost < 0) e.push("alış");
  if (it.is_new) {
    if (!it.name || !it.name.trim()) e.push("ad");
    if (!(it.price > 0)) e.push("satış qiyməti");
    if (it.lookup === "loading") e.push("axtarılır…");
  }
  it.errors = e; return e;
}
function rcFindExisting(it) {
  return RC.items.find(r => (it.product_id && r.product_id === it.product_id) || (!it.product_id && !r.product_id && it.barcode && r.barcode === it.barcode));
}
function rcAdd(it, opts = {}) {
  const ex = rcFindExisting(it);
  if (ex) {
    if (opts.merge !== false) ex.qty = Math.round(((ex.qty || 0) + (it.qty || 0)) * 1000) / 1000;
    if (it.cost != null) ex.cost = it.cost; if (it.price) ex.price = it.price;
    ex.flash = true; return ex;
  }
  it.key = ++rcSeq; it.flash = true; RC.items.push(it); return it;
}
function rcFromProduct(p, qty) {
  return { product_id: p.id, name: p.name, barcode: p.barcode || "", unit: p.unit, category: p.category, label: p.label || "",
           qty, cost: p.cost ?? null, price: p.price, cur_price: p.price, cur_stock: p.stock, is_new: false, image: p.image, icon: p.icon };
}
async function rcAddProduct(p) {
  const kq = p.unit === "kq";
  const it = rcAdd(rcFromProduct(p, kq ? null : 1), { merge: !kq });
  if (it.cost == null) {
    api(`/api/receipts/last-cost/${p.id}`).then(r => { if (r.cost != null && it.cost == null) { it.cost = r.cost; rcRender(); } }).catch(() => {});
  }
  rcRender(); rcSave();
  if (kq || !it.qty) rcFocus(it.key, "qty");
}
async function rcAddUnknownBarcode(code) {
  const it = rcAdd({ product_id: null, name: "", barcode: code, unit: "ədəd", category: "", label: "", qty: 1, cost: null, price: null,
                     is_new: true, lookup: "loading" });
  rcRender();
  try {
    const r = await api(`/api/barcode-lookup/${code}`);
    if (r.found && !r.local) {
      it.name = it.name || r.name; it.category = it.category || r.category || ""; it.label = it.label || r.label || "";
      if (r.has_image) api(`/api/barcode-image/${code}`).then(im => { it.image_b64 = im.image_b64; rcRender(); }).catch(() => {});
      toast(`Yeni mal tapıldı: ${r.name} — satış qiymətini yazın`);
    } else toast("Yeni barkod — malın adını və satış qiymətini yazın");
  } catch (e) { toast("Yeni barkod — malın adını və satış qiymətini yazın"); }
  it.lookup = null; rcRender(); rcSave();
  rcFocus(it.key, it.name ? "price" : "name");
}
function rcFocus(key, field) {
  setTimeout(() => { const el = document.querySelector(`#rc-body tr[data-k="${key}"] [data-f="${field}"]`); if (el) { el.focus(); el.select && el.select(); el.closest("tr").scrollIntoView({ block: "nearest" }); } }, 30);
}

function rcRowHTML(it) {
  const errs = rcValidate(it), bad = (f) => errs.some(e => e.startsWith(f)) ? " bad" : "";
  const vis = it.image_b64 ? `<img src="${it.image_b64}" alt="">` : it.image ? `<img src="./${it.image}" alt="" loading="lazy">` : (it.is_new ? "🆕" : esc(it.icon || "📦"));
  const priceChanged = !it.is_new && it.price != null && it.cur_price != null && Math.abs(it.price - it.cur_price) > 0.0049;
  const sum = (it.cost || 0) * (it.qty || 0);
  const nameCell = it.is_new
    ? `<div class="rcnew"><input data-f="name" class="rcin wide${bad("ad")}" value="${esc(it.name)}" placeholder="${it.lookup === "loading" ? "bazada axtarılır…" : "Malın adı"}" maxlength="80">
         <span class="rcnewrow"><input data-f="category" class="rcin" list="cat-list" value="${esc(it.category)}" placeholder="Bölmə" maxlength="40">
         <select data-f="unit" class="rcin sel"><option value="ədəd"${it.unit === "ədəd" ? " selected" : ""}>ədəd</option><option value="kq"${it.unit === "kq" ? " selected" : ""}>kq</option></select>
         <input data-f="label" class="rcin sm" value="${esc(it.label)}" placeholder="Ölçü" maxlength="30"></span></div>`
    : `<b>${esc(it.name)}</b>`;
  const meta = [it.is_new ? `<span class="tag new">YENİ MAL</span>` : "", it.barcode ? `<span class="mono">${esc(it.barcode)}</span>` : "",
                !it.is_new ? `qalıq ${it.unit === "kq" ? fmtQty(it.cur_stock || 0) + " kq" : (it.cur_stock || 0) + " əd"}` : "",
                it.row ? `Excel sətri ${it.row}` : ""].filter(Boolean).join(" · ");
  const warn = (it.warnings || []).length ? `<div class="rcwarn">⚠ ${esc(it.warnings.join("; "))}</div>` : "";
  return `<tr data-k="${it.key}" class="${errs.length ? "rowbad" : ""}${it.flash ? " justadded" : ""}">
    <td><div class="rcmal"><span class="ic${it.image || it.image_b64 ? " photo" : ""}">${vis}</span><div class="rcname">${nameCell}<small>${meta}</small>${warn}</div></div></td>
    <td class="num"><input data-f="qty" class="rcin num${bad("say")}" inputmode="decimal" value="${rcFmtIn(it.qty)}" placeholder="${it.unit === "kq" ? "kq" : "əd"}"></td>
    <td class="num"><input data-f="cost" class="rcin num${bad("alış")}" inputmode="decimal" value="${rcFmtIn(it.cost)}" placeholder="0,00"></td>
    <td class="num"><input data-f="price" class="rcin num${bad("satış")}${priceChanged ? " changed" : ""}" inputmode="decimal" value="${rcFmtIn(it.price)}" placeholder="${it.is_new ? "lazımdır" : ""}">
        ${priceChanged ? `<small class="rcold">köhnə ${fmt(it.cur_price)}</small>` : ""}</td>
    <td class="num rcsum">${fmt(sum)}</td>
    <td><button class="delbtn" data-del title="Sətri sil">×</button></td></tr>`;
}
function rcRender() {
  const body = document.getElementById("rc-body");
  body.innerHTML = RC.items.map(rcRowHTML).join("");
  RC.items.forEach(it => it.flash = false);
  document.getElementById("rc-empty").hidden = RC.items.length > 0;
  const flash = body.querySelector(".justadded"); if (flash) flash.scrollIntoView({ block: "nearest" });
  rcFooter();
}
function rcFooter() {
  const n = RC.items.length, bad = RC.items.filter(it => rcValidate(it).length).length, nw = RC.items.filter(it => it.is_new).length;
  const total = RC.items.reduce((s, it) => s + (it.cost || 0) * (it.qty || 0), 0);
  const noCost = RC.items.filter(it => it.cost == null).length;
  document.getElementById("rc-summary").innerHTML = n ? `<b>${n}</b> mal${nw ? ` · <b>${nw}</b> yeni` : ""} · alış cəmi <b>${fmt(total)}</b>`
    + (bad ? ` · <span class="rcbadtxt">${bad} sətirdə səhv var</span>` : "") + (noCost && !bad ? ` · <span class="rcwarntxt">${noCost} malın alış qiyməti yazılmayıb</span>` : "") : "";
  const btn = document.getElementById("rc-save"); btn.disabled = !n || bad > 0;
}
document.getElementById("rc-body").addEventListener("input", (e) => {
  const f = e.target.dataset.f; if (!f) return;
  const tr = e.target.closest("tr"), it = RC.items.find(r => r.key === Number(tr.dataset.k)); if (!it) return;
  if (["qty", "cost", "price"].includes(f)) it[f] = e.target.value.trim() === "" ? null : rcNum(e.target.value);
  else it[f] = e.target.value;
  const errs = rcValidate(it);
  tr.classList.toggle("rowbad", errs.length > 0);
  tr.querySelector(".rcsum").textContent = fmt((it.cost || 0) * (it.qty || 0));
  [["qty", "say"], ["cost", "alış"], ["price", "satış"], ["name", "ad"]].forEach(([ff, k]) => {
    const el = tr.querySelector(`[data-f="${ff}"]`); if (el) el.classList.toggle("bad", errs.some(x => x.startsWith(k)));
  });
  rcFooter(); rcSave();
});
document.getElementById("rc-body").addEventListener("change", (e) => { if (e.target.dataset.f === "price" || e.target.dataset.f === "unit") rcRender(); });
document.getElementById("rc-body").addEventListener("keydown", (e) => {
  if (e.key !== "Enter" || !e.target.dataset.f) return;
  e.preventDefault();
  const order = ["name", "qty", "cost", "price"], tr = e.target.closest("tr");
  const i = order.indexOf(e.target.dataset.f);
  const next = order.slice(i + 1).map(f => tr.querySelector(`[data-f="${f}"]`)).find(Boolean);
  if (next) { next.focus(); next.select(); } else document.getElementById("rc-scan").focus();
});
document.getElementById("rc-body").addEventListener("click", (e) => {
  if (!e.target.closest("[data-del]")) return;
  const k = Number(e.target.closest("tr").dataset.k);
  RC.items = RC.items.filter(r => r.key !== k); rcRender(); rcSave();
});

/* skaner / axtarış */
const rcScan = document.getElementById("rc-scan"), rcSug = document.getElementById("rc-suggest");
function rcSuggest() {
  const q = rcScan.value.trim().toLowerCase();
  if (q.length < 2 || /^\d{6,}$/.test(q)) { rcSug.hidden = true; return; }
  const hits = rcProducts.filter(p => p.name.toLowerCase().includes(q) || (p.barcode || "").includes(q)).slice(0, 8);
  rcSug.innerHTML = hits.map(p => `<button type="button" data-pid="${p.id}"><span>${esc(p.name)}${p.active ? "" : " <small>(satışdan çıxarılıb)</small>"}</span><small>${esc(p.barcode || "")} · qalıq ${p.unit === "kq" ? fmtQty(p.stock) : p.stock}</small></button>`).join("")
    + `<button type="button" data-newname="1" class="rcnewbtn"><span>+ «${esc(rcScan.value.trim())}» adlı yeni mal</span><small>barkodsuz</small></button>`;
  rcSug.hidden = false;
}
rcScan.addEventListener("input", rcSuggest);
rcScan.addEventListener("keydown", (e) => {
  if (e.key === "Escape") { rcSug.hidden = true; return; }
  if (e.key !== "Enter") return;
  e.preventDefault();
  const q = rcScan.value.trim(); if (!q) return;
  if (/^[0-9A-Za-z\-]{6,32}$/.test(q) && /\d{6,}/.test(q)) {
    const p = rcProducts.find(x => (x.barcode || "") === q);
    rcScan.value = ""; rcSug.hidden = true;
    if (p) rcAddProduct(p); else rcAddUnknownBarcode(q);
    return;
  }
  const first = rcSug.querySelector("[data-pid]"); if (first) first.click();
});
rcSug.addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  if (b.dataset.pid) rcAddProduct(rcProducts.find(p => p.id === Number(b.dataset.pid)));
  else if (b.dataset.newname) {
    const it = rcAdd({ product_id: null, name: rcScan.value.trim(), barcode: "", unit: "ədəd", category: "", label: "", qty: 1, cost: null, price: null, is_new: true });
    rcRender(); rcSave(); rcFocus(it.key, "price");
  }
  rcScan.value = ""; rcSug.hidden = true; if (!b.dataset.newname) rcScan.focus();
});
document.addEventListener("click", (e) => { if (!e.target.closest("#rc-suggest") && e.target !== rcScan) rcSug.hidden = true; });

/* Excel / CSV */
document.getElementById("rc-file").addEventListener("change", async (e) => {
  const f = e.target.files[0]; e.target.value = ""; if (!f) return;
  if (f.size > 10_000_000) return toast("Fayl 10 MB-dan böyükdür");
  const b64 = await new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = rej; r.readAsDataURL(f); });
  const box = document.getElementById("rc-issues");
  box.hidden = false; box.className = "rcvissues"; box.textContent = `«${f.name}» oxunur…`;
  try {
    const r = await post("/api/receipts/parse-file", { filename: f.name, b64 });
    let added = 0, nw = 0, bad = 0;
    r.rows.forEach(row => {
      const it = row.product_id
        ? { ...rcFromProduct(rcProducts.find(p => p.id === row.product_id) || { id: row.product_id, name: row.name, unit: row.unit, price: row.cur_price, stock: row.cur_stock }, row.qty),
            cost: row.cost, price: row.price ?? row.cur_price }
        : { product_id: null, name: row.name, barcode: row.barcode, unit: row.unit, category: row.category, label: row.label, qty: row.qty,
            cost: row.cost, price: row.price, is_new: true };
      it.row = row.row; it.warnings = row.warnings.filter(w => !w.includes("eyni mal"));
      const x = rcAdd(it); if (rcValidate(x).length) bad++; if (x.is_new) nw++; added++;
    });
    RC.source = "excel";
    box.className = "rcvissues " + (bad ? "bad" : "ok");
    box.innerHTML = `<b>${esc(f.name)}</b>: ${added} sətir oxundu${nw ? ` · ${nw} yeni mal` : ""}`
      + (bad ? ` · <b>${bad} sətirdə səhv var</b> — qırmızı xanaları düzəldin və ya sətri silin` : " · hamısı qaydasındadır — yoxlayıb təsdiqləyin")
      + `<small>Tanınan sütunlar: ${Object.values(r.columns).map(esc).join(", ")}</small>`;
    rcRender(); rcSave();
  } catch (err) { box.className = "rcvissues bad"; box.textContent = err.message; }
});
document.getElementById("rc-template").addEventListener("click", async () => {
  try {
    const res = await fetch("/api/receipts/template", { headers: { "X-Token": TOKEN } });
    if (!res.ok) throw new Error("Şablon yüklənmədi");
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement("a"); a.href = url; a.download = "mal-qebulu-sablon.xlsx"; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  } catch (e) { toast(e.message); }
});

/* təmizlə / təsdiqlə */
document.getElementById("rc-clear").addEventListener("click", () => {
  if (!RC.items.length) return;
  if (document.getElementById("rc-clear").dataset.armed !== "1") {
    const b = document.getElementById("rc-clear"); b.dataset.armed = "1"; b.textContent = "Əminsiniz? Yenə basın";
    setTimeout(() => { b.dataset.armed = ""; b.textContent = "Təmizlə"; }, 3000); return;
  }
  rcReset();
});
function rcReset() {
  RC = { items: [], source: "əl ilə" };
  ["rc-supplier", "rc-invoice"].forEach(id => document.getElementById(id).value = "");
  const b = document.getElementById("rc-clear"); b.dataset.armed = ""; b.textContent = "Təmizlə";
  document.getElementById("rc-issues").hidden = true;
  try { localStorage.removeItem(RC_KEY); } catch (e) {}
  rcRender();
}
["rc-supplier", "rc-invoice"].forEach(id => document.getElementById(id).addEventListener("input", rcSave));
document.getElementById("rc-save").addEventListener("click", async () => {
  if (RC.items.some(it => rcValidate(it).length)) return toast("Qırmızı xanaları düzəldin");
  const total = RC.items.reduce((s, it) => s + (it.cost || 0) * (it.qty || 0), 0);
  const body = { supplier: document.getElementById("rc-supplier").value, invoice_no: document.getElementById("rc-invoice").value,
                 doc_date: document.getElementById("rc-date").value, source: RC.source,
                 items: RC.items.map(it => ({ product_id: it.product_id, name: it.name, barcode: it.barcode, category: it.category, label: it.label,
                                              unit: it.unit, qty: it.qty, cost: it.cost, price: it.price, image_b64: it.is_new ? it.image_b64 : undefined })) };
  const btn = document.getElementById("rc-save"); btn.disabled = true;
  try {
    const r = await withApproval(`Mal qəbulu — ${RC.items.length} mal, ${fmt(total)}`, (pin) => post("/api/receipts", { ...body, approve_pin: pin }));
    toast(`Qəbul #${r.no} yazıldı: ${r.items} mal, ${fmt(r.total)}` + (r.new_products ? ` · ${r.new_products} yeni mal` : ""));
    rcReset(); rcLoadHistory();
    rcProducts = await api("/api/products?all=1"); loadCatalog && loadCatalog();
  } catch (e) { if (!e.cancelled) toast(e.message); }
  finally { rcFooter(); }
});

/* tarixçə */
async function rcLoadHistory() {
  const el = document.getElementById("rc-history");
  try {
    const l = await api("/api/receipts?limit=15");
    el.innerHTML = l.length ? l.map(r => `<button class="rchist" data-id="${r.id}"><span><b>#${String(r.no).padStart(4, "0")}</b> · ${esc(r.doc_date || r.ts.slice(0, 10))}<small>${esc(r.supplier || "təchizatçı yazılmayıb")}${r.invoice_no ? " · qaimə " + esc(r.invoice_no) : ""}</small></span>
        <span class="r"><b>${fmt(r.total)}</b><small>${r.items_count} mal${r.new_products ? ` · ${r.new_products} yeni` : ""} · ${esc(r.source)}</small></span></button>`).join("")
      : `<small class="muted">Hələ qəbul yoxdur</small>`;
  } catch (e) { el.innerHTML = `<small class="muted">${esc(e.message)}</small>`; }
}
document.getElementById("rc-history").addEventListener("click", async (e) => {
  const b = e.target.closest(".rchist"); if (!b) return;
  const r = await api(`/api/receipts/${b.dataset.id}`);
  document.getElementById("rcd-title").textContent = `Qəbul #${String(r.no).padStart(4, "0")} · ${r.doc_date}`;
  document.getElementById("rcd-sub").textContent = `${r.supplier || "təchizatçı yazılmayıb"}${r.invoice_no ? " · qaimə " + r.invoice_no : ""} · ${r.user_name} · təsdiq: ${r.approver} · ${fmt(r.total)}`;
  document.getElementById("rcd-body").innerHTML = r.items.map(x => `<tr><td>${esc(x.name)}<small class="mono"> ${esc(x.barcode || "")}</small></td>
    <td class="num">${x.unit === "kq" ? fmtQty(x.qty) + " kq" : x.qty}</td><td class="num">${x.cost != null ? fmt(x.cost) : "—"}</td><td class="num">${fmt(x.line_total)}</td>
    <td>${x.is_new ? `<span class="tag new">yeni mal</span> satış ${fmt(x.price_after)}` : (x.price_before !== x.price_after ? `satış ${fmt(x.price_before)} → ${fmt(x.price_after)}` : "")}</td></tr>`).join("");
  document.getElementById("modal-rcv").classList.remove("hidden");
});
