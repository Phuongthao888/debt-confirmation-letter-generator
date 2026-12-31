"use strict";
const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const PAGE = 50;
const S = { me: null, page: "letters", customers: null, error: "", prefs: null, picks: { vi: new Set(), en: new Set() }, form: null,
  filter: { q: "", company: "", owing: true }, pageNo: 1, version: null };

// ------------------------------------------------------------------ gọi API, thông báo, hộp thoại
async function api(path, method = "GET", data) {
  const form = data instanceof FormData;
  let res, json;
  try {
    res = await fetch("/api/" + path, { method, headers: { "X-App": "1", ...(data && !form ? { "Content-Type": "application/json" } : {}) },
      body: data ? (form ? data : JSON.stringify(data)) : undefined });
    json = await res.json();
  } catch { throw new Error("App không phản hồi. Hãy đóng và mở lại app."); }
  if (!res.ok) {
    if (json.login && S.me) { S.me = null; showLogin(json.error); }
    throw new Error(json.error || "Có lỗi xảy ra");
  }
  return json;
}
let toastTimer;
function toast(text) {
  const t = $("#toast");
  t.textContent = text; t.classList.add("on");
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove("on"), 5000);
}
const attempt = (fn) => async (...a) => { try { await fn(...a); } catch (e) { toast(e.message); } };
function dialog(html, { onSubmit, locked } = {}) {
  const d = $("#dialog");
  d.innerHTML = `<form method="dialog">${html}</form>`;
  d.oncancel = (e) => { if (locked) e.preventDefault(); };
  $$("[data-close]", d).forEach((b) => b.onclick = () => d.close());
  $("form", d).onsubmit = async (e) => {
    e.preventDefault();
    if (!onSubmit) return d.close();
    const btn = $("button[type=submit]", d);
    btn.disabled = true;
    try { await onSubmit(Object.fromEntries(new FormData(e.target))); }
    catch (err) { const box = $(".alert", d); if (box) { box.textContent = err.message; box.hidden = false; } else toast(err.message); }
    btn.disabled = false;
  };
  if (!d.open) d.showModal();
  return d;
}
const alertBox = '<div class="alert error mt" role="alert" hidden></div>';
const field = (label, name, value = "", attrs = "", hint = "") =>
  `<label class="field"><span>${label}</span><input name="${name}" value="${esc(value)}" ${attrs}>${hint ? `<small>${hint}</small>` : ""}</label>`;
const viDate = (iso) => (/^\d{4}-\d\d-\d\d$/.test(iso || "") ? iso.split("-").reverse().join("/") : "");
const money = (v, cur) => (v ? new Intl.NumberFormat("vi-VN", cur === "VND" ? { maximumFractionDigits: 0 } : { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(v) : "-");
const plain = (s) => String(s).toLowerCase().replace(/đ/g, "d").normalize("NFD").replace(/[\u0300-\u036f]/g, "");
const can = (p) => S.me.permissions.includes(p);

// ------------------------------------------------------------------ thiết lập lần đầu, đăng nhập
function gate(html, onSubmit) {
  $("#shell").hidden = true;
  const g = $("#gate");
  g.hidden = false;
  g.innerHTML = `<form class="card">${html}</form>`;
  $("form", g).onsubmit = async (e) => {
    e.preventDefault();
    const btn = $("button[type=submit]", g), box = $(".alert", g);
    btn.disabled = true; box.hidden = true;
    try { await onSubmit(new FormData(e.target)); } catch (err) { box.textContent = err.message; box.hidden = false; }
    btn.disabled = false;
  };
  $("input", g)?.focus();
}
function showSetup(reason, canBack) {
  gate(`<h2>Nhập file cấu hình</h2><p class="muted">Chọn file .zip do IT gửi. Chỉ cần làm một lần trên máy này.</p>
    ${reason ? `<div class="alert">${esc(reason)}</div>` : ""}
    <label class="field"><span>File cấu hình</span><input type="file" name="file" accept=".zip" required></label>
    ${field("Mật khẩu file", "password", "", 'type="password" autocomplete="off"', "Để trống nếu IT không đặt mật khẩu")}
    ${alertBox}<button class="btn primary" type="submit">Nhập cấu hình</button>
    ${canBack ? '<button class="link" type="button" id="back">Quay lại đăng nhập</button>' : ""}`,
  async (f) => { await api("setup", "POST", f); showLogin(); });
  if (canBack) $("#back").onclick = () => showLogin();
}
function showLogin(message = "") {
  $("#dialog").close();
  gate(`<h2>Đăng nhập</h2>${field("Tên đăng nhập", "username", "", 'required autocomplete="username"')}
    ${field("Mật khẩu", "password", "", 'type="password" required autocomplete="current-password"')}
    ${alertBox}<button class="btn primary" type="submit">Đăng nhập</button>
    <button class="link muted" type="button" id="resetup">Nhập lại file cấu hình</button>`,
  async (f) => { S.me = (await api("login", "POST", Object.fromEntries(f))).user; await enter(); });
  $("#resetup").onclick = () => showSetup("", true);
  if (message) { const b = $("#gate .alert"); b.textContent = message; b.hidden = false; }
}
function passwordDialog(forced) {
  dialog(`<h3>Đổi mật khẩu</h3>${forced ? '<p class="muted">Đây là mật khẩu tạm. Hãy đặt mật khẩu riêng của bạn để tiếp tục.</p>' : ""}
    <div class="grid two mt">${field("Mật khẩu hiện tại", "current", "", 'type="password" required autocomplete="current-password"')}
    ${field("Mật khẩu mới", "new", "", 'type="password" required minlength="8" autocomplete="new-password"', "Ít nhất 8 ký tự")}</div>${alertBox}
    <div class="actions">${forced ? "" : '<button class="btn" type="button" data-close>Huỷ</button>'}<button class="btn primary" type="submit">Đổi mật khẩu</button></div>`,
  { locked: forced, onSubmit: async (f) => {
    await api("password", "POST", f);
    $("#dialog").close(); toast("Đã đổi mật khẩu");
    if (forced) { S.me.must_change = false; await enter(); }
  } });
}

// ------------------------------------------------------------------ khung app
const PAGES = { letters: ["Tạo thư", renderLetters], customers: ["Khách hàng", renderCustomers],
  users: ["Người dùng", renderUsers, "admin"], version: ["Phiên bản", renderVersion] };
async function enter() {
  if (S.me.must_change) return passwordDialog(true);
  $("#gate").hidden = true; $("#shell").hidden = false;
  $("#me-name").textContent = S.me.full_name; $("#me-role").textContent = S.me.role_label;
  $("#nav").innerHTML = Object.entries(PAGES).filter(([, p]) => !p[2] || p[2] === S.me.role)
    .map(([k, p]) => `<button data-page="${k}">${p[0]}</button>`).join("");
  $$("#nav button").forEach((b) => b.onclick = () => go(b.dataset.page));
  S.prefs = await api("prefs");
  S.form = { cutoff: S.prefs.cutoff, sent: S.prefs.sent, deadline: S.prefs.deadline, withPrior: false, prior: S.prefs.prior_default, folder: S.prefs.folder,
    reply: { own_address: true, attention: "Phòng Kế toán", attention_en: "Accounting Department", phone: "", email: "", address: "", address_en: "", ...S.prefs.reply } };
  S.customers = null; S.picks.vi.clear(); S.picks.en.clear();
  go("letters");
  loadCustomers();
  checkVersion();
}
function go(page) {
  S.page = page; S.pageNo = 1;
  $$("#nav button").forEach((b) => (b.dataset.page === page ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current")));
  PAGES[page][1]();
}
async function loadCustomers() {
  S.error = "";
  try { const d = await api("customers"); S.customers = d.customers; S.contacts = d.contacts; showContacts(); } catch (e) { S.error = e.message; S.customers = S.customers || []; }
  if (S.page === "letters" || S.page === "customers") refreshTable();
}
async function runJob(title, start) {
  await start();
  dialog(`<h3>${title}</h3><progress></progress><p class="muted mt" id="job-text">Vui lòng không đóng app.</p>`, { locked: true });
  for (;;) {
    await new Promise((r) => setTimeout(r, 500));
    let j;
    try { j = await api("job"); } catch (e) { $("#dialog").close(); throw e; }
    if (j.state === "running") {
      if (j.total) { const p = $("#dialog progress"); p.max = j.total; p.value = j.done; $("#job-text").textContent = `Đã tạo ${j.done}/${j.total} thư`; }
      continue;
    }
    $("#dialog").close();
    if (j.state === "error") throw new Error(j.message);
    return j.result;
  }
}
const syncNow = async () => {
  const f = S.form;
  let r;
  try {
    r = await runJob("Đang đồng bộ SAP IMV, GHA, VHA", () => api("customers/sync", "POST", { cutoff: f.cutoff, prior: f.withPrior ? f.prior : null }));
  } catch (e) {
    return void dialog(`<h3>Đồng bộ không thành công</h3><p>${esc(e.message)}</p><p class="muted mt">Danh sách trên sheet chưa bị thay đổi nếu lỗi xảy ra khi đọc SAP.</p>
      <div class="actions"><button class="btn primary" type="submit">Đóng</button></div>`);
  }
  await loadCustomers();
  dialog(`<h3>Đã đồng bộ số dư đến ${viDate(f.cutoff)}</h3>
    <p>${r.total} khách hàng trên SAP, ${r.changed} khách được cập nhật, ${r.added.length} khách mới.</p>
    ${r.added.length ? `<p class="mt"><strong>Khách mới đã thêm vào sheet</strong></p><ul>${r.added.map((a) => `<li>${esc(a.code)} ${esc(a.name)} (${esc(a.company)})</li>`).join("")}</ul>` : ""}
    <div class="actions"><button class="btn primary" type="submit">Đóng</button></div>`);
};

// ------------------------------------------------------------------ bảng khách hàng dùng chung
function filtered() {
  const { q, company, owing } = S.filter, words = plain(q).split(/\s+/).filter(Boolean);
  return (S.customers || []).filter((c) => (!company || c.company === company)
    && (S.page !== "letters" || !owing || c.VND || c.USD || c.EUR || c.note.includes("Còn số dư"))
    && words.every((w) => plain(`${c.code} ${c.name} ${c.name_en} ${c.tax_code}`).includes(w)));
}
const toolbar = (extra = "") => `<div class="toolbar">
  <input type="search" id="q" placeholder="Tìm mã, tên, mã số thuế" aria-label="Tìm khách hàng" value="${esc(S.filter.q)}">
  <select id="company" aria-label="Lọc phân loại"><option value="">Tất cả công ty</option>${["IMV", "GHA", "VHA"].map((c) => `<option ${S.filter.company === c ? "selected" : ""}>${c}</option>`).join("")}</select>
  ${extra}</div>`;
function bindToolbar() {
  let timer;
  $("#q").oninput = (e) => { clearTimeout(timer); timer = setTimeout(() => { S.filter.q = e.target.value; S.pageNo = 1; refreshTable(); }, 200); };
  $("#company").onchange = (e) => { S.filter.company = e.target.value; S.pageNo = 1; refreshTable(); };
}
function refreshTable() {
  const box = $("#table");
  if (!box) return;
  if (!S.customers) { box.innerHTML = '<div class="empty" aria-busy="true">Đang đọc danh sách từ Google Sheet</div>'; return updateFoot(); }
  if (S.error) {
    box.innerHTML = `<div class="alert error">${esc(S.error)} <button class="link" id="retry">Thử lại</button></div>`;
    $("#retry").onclick = () => { S.customers = null; refreshTable(); loadCustomers(); };
    return updateFoot();
  }
  const rows = filtered(), pages = Math.max(1, Math.ceil(rows.length / PAGE));
  S.pageNo = Math.min(S.pageNo, pages);
  const view = rows.slice((S.pageNo - 1) * PAGE, S.pageNo * PAGE);
  if (!rows.length) {
    box.innerHTML = S.customers.length ? '<div class="empty"><strong>Không có khách hàng phù hợp</strong>Đổi từ khoá hoặc bộ lọc.</div>'
      : '<div class="empty"><strong>Sheet chưa có khách hàng</strong>Bấm Đồng bộ SAP để lấy danh sách.</div>';
    return updateFoot();
  }
  box.innerHTML = `<div class="table">${S.page === "letters" ? letterTable(view, rows) : customerTable(view)}</div>
    <div class="pager"><span class="muted">${rows.length} khách hàng, trang ${S.pageNo}/${pages}</span>
    <button class="btn small" id="prev" ${S.pageNo === 1 ? "disabled" : ""}>Trước</button><button class="btn small" id="next" ${S.pageNo === pages ? "disabled" : ""}>Sau</button></div>`;
  $("#prev").onclick = () => { S.pageNo--; refreshTable(); };
  $("#next").onclick = () => { S.pageNo++; refreshTable(); };
  (S.page === "letters" ? bindLetterTable : bindCustomerTable)(rows);
  updateFoot();
}

// ------------------------------------------------------------------ Tạo thư
function problem(c) {
  const f = S.form;
  if (!["IMV", "GHA", "VHA"].includes(c.company)) return "Chưa phân loại công ty";
  if (c.balance_date !== f.cutoff) return `Số dư ${c.balance_date ? "đang ở ngày " + viDate(c.balance_date) : "chưa có"}, cần đồng bộ`;
  if (c.balance_company !== c.company) return `Số dư ${c.balance_company ? "đang là của " + c.balance_company : "chưa có"}, cần đồng bộ lại theo ${c.company}`;
  if (f.withPrior && c.prior_date !== f.prior) return "Số dư kỳ trước cần đồng bộ";
  const v = [c.VND, c.USD, c.EUR, ...(f.withPrior ? [c.prior_VND, c.prior_USD, c.prior_EUR] : [])];
  return Math.min(...v) < 0 ? "Số dư âm (khách trả trước), mẫu thư không áp dụng" : "";
}
const longDate = (iso) => { const [y, m, d] = (iso || "").split("-"); return d ? `Ngày ${d} tháng ${m} năm ${y}` : "Chưa chọn ngày"; };
function renderLetters() {
  const f = S.form, r = f.reply;
  $("#page").innerHTML = `<div class="head"><div><h2>Tạo thư xác nhận công nợ</h2><p class="muted">Đồng bộ số dư, tick bản tiếng Việt hoặc tiếng Anh cho từng khách, rồi tạo file Word.</p></div>
    ${can("sync") ? '<button class="btn" id="sync">Đồng bộ SAP</button>' : ""}</div>
  <div class="pair"><section class="card"><h3>Kỳ xác nhận và thời hạn</h3><div class="grid">
    ${field("Ngày chốt số dư", "cutoff", f.cutoff, 'type="date"', longDate(f.cutoff))}
    ${field("Ngày gửi thư", "sent", f.sent, 'type="date"', longDate(f.sent))}
    ${field("Hạn phản hồi", "deadline", f.deadline, 'type="date"', longDate(f.deadline) + "<br>Nên để 10–15 ngày")}</div>
    <div class="row mt"><label class="check"><input type="checkbox" id="with-prior" ${f.withPrior ? "checked" : ""}>In thêm số dư kỳ trước để đối chiếu hai thời điểm</label></div>
    <div class="grid mt" id="prior-box" ${f.withPrior ? "" : "hidden"}>${field("Ngày chốt kỳ trước", "prior", f.prior, 'type="date"', longDate(f.prior))}</div></section>
  <section class="card" id="reply"><h3>Nơi nhận thư phản hồi</h3>
    <label class="check"><input type="checkbox" id="own" ${r.own_address ? "checked" : ""}>Gửi về chính địa chỉ đơn vị gửi thư</label>
    <div class="grid two mt" id="addr-box" ${r.own_address ? "hidden" : ""}>${field("Địa chỉ nhận", "address", r.address)}${field("Địa chỉ nhận (bản tiếng Anh)", "address_en", r.address_en, 'placeholder="Trống: dùng địa chỉ bên trái"')}</div>
    <div class="grid two mt">${field("Người, bộ phận nhận", "attention", r.attention)}${field("Người, bộ phận nhận (bản tiếng Anh)", "attention_en", r.attention_en)}
    ${field("Điện thoại liên hệ", "phone", r.phone, 'placeholder="Trống: số đơn vị"', " ")}${field("Email liên hệ", "email", r.email, 'type="email" placeholder="Trống: email đơn vị"', " ")}</div></section></div>
  <section class="card"><h3>Khách hàng cần tạo thư</h3>
    ${toolbar(`<label class="check"><input type="checkbox" id="owing" ${S.filter.owing ? "checked" : ""}>Chỉ khách còn số dư</label>
      <button class="btn small end" id="clear">Bỏ chọn tất cả</button>`)}<div id="table"></div></section>
  <div class="footbar"><strong id="count"></strong><span class="path muted" id="folder"></span>
    <button class="btn" id="pick-folder">Chọn thư mục</button><button class="btn primary" id="create">Tạo file Word</button></div>`;
  ["cutoff", "sent", "deadline", "prior"].forEach((n) => $(`[name=${n}]`).onchange = (e) => {
    f[n] = e.target.value;
    e.target.nextElementSibling.innerHTML = longDate(f[n]) + (n === "deadline" ? "<br>Nên để 10–15 ngày" : "");
    if (n === "cutoff" || n === "prior") refreshTable();
  });
  $("#with-prior").onchange = (e) => { f.withPrior = e.target.checked; $("#prior-box").hidden = !f.withPrior; refreshTable(); };
  $("#own").onchange = (e) => { r.own_address = e.target.checked; $("#addr-box").hidden = r.own_address; };
  $$("#reply input[name]").forEach((i) => i.oninput = () => (r[i.name] = i.value));
  $("#owing").onchange = (e) => { S.filter.owing = e.target.checked; S.pageNo = 1; refreshTable(); };
  $("#clear").onclick = () => { S.picks.vi.clear(); S.picks.en.clear(); refreshTable(); };
  if ($("#sync")) $("#sync").onclick = attempt(syncNow);
  $("#pick-folder").onclick = attempt(pickFolder);
  $("#create").onclick = attempt(createLetters);
  bindToolbar(); refreshTable(); showContacts();
}
// Cho thấy "Trống" sẽ in ra gì, và công ty nào chưa có thông tin
function showContacts() {
  if (S.page !== "letters" || !S.contacts) return;
  ["phone", "email"].forEach((k) => {
    $(`#reply [name=${k}]`).nextElementSibling.innerHTML = ["IMV", "GHA", "VHA"].map((c) => `${c}: ${esc(S.contacts[c]?.[k] || "chưa có")}`).join("<br>");
  });
}
function letterTable(view, rows) {
  const ok = rows.filter((c) => !problem(c));
  const all = (l, text) => `<th class="pick"><label>${text}<input type="checkbox" data-all="${l}" ${ok.length && ok.every((c) => S.picks[l].has(c.code)) ? "checked" : ""} ${ok.length ? "" : "disabled"} aria-label="Chọn tất cả bản ${text}"></label></th>`;
  return `<table><thead><tr>${all("vi", "Tất cả tiếng Việt")}${all("en", "Tất cả tiếng Anh")}<th>Khách hàng</th><th>Phân loại</th><th class="num">VND</th><th class="num">USD</th><th class="num">EUR</th></tr></thead><tbody>
  ${view.map((c) => {
    const p = problem(c), box = (l, t) => `<td class="pick"><input type="checkbox" data-lang="${l}" data-code="${esc(c.code)}" ${S.picks[l].has(c.code) && !p ? "checked" : ""} ${p ? "disabled" : ""} aria-label="${t} cho ${esc(c.name)}"></td>`;
    return `<tr>${box("vi", "Bản tiếng Việt")}${box("en", "Bản tiếng Anh")}<td>${esc(c.name)}<span class="sub">${esc(c.code)}</span>${p ? `<span class="warn">${esc(p)}</span>` : ""}${c.note ? `<span class="warn">${esc(c.note)}</span>` : ""}
      ${!p && S.picks.en.has(c.code) && !c.name_en ? '<span class="warn">Chưa có tên tiếng Anh, thư tiếng Anh sẽ dùng tên tiếng Việt</span>' : ""}</td>
      <td>${c.company ? `<span class="tag">${esc(c.company)}</span>` : "-"}</td>${["VND", "USD", "EUR"].map((x) => `<td class="num">${money(c[x], x)}</td>`).join("")}</tr>`;
  }).join("")}</tbody></table>`;
}
function bindLetterTable(rows) {
  const keep = (fn) => { const top = $(".table").scrollTop; fn(); refreshTable(); $(".table").scrollTop = top; };
  $$("[data-lang]").forEach((i) => i.onchange = () => {
    S.picks[i.dataset.lang][i.checked ? "add" : "delete"](i.dataset.code);
    keep(() => {});
    $(`[data-lang=${i.dataset.lang}][data-code="${CSS.escape(i.dataset.code)}"]`)?.focus();
  });
  // Chọn tất cả: áp dụng cho mọi trang của danh sách đang lọc
  $$("[data-all]").forEach((i) => i.onchange = () => keep(() => rows.filter((c) => !problem(c))
    .forEach((c) => S.picks[i.dataset.all][i.checked ? "add" : "delete"](c.code))));
}
function selected() {
  return (S.customers || []).filter((c) => !problem(c)).map((c) => ({ code: c.code, langs: ["vi", "en"].filter((l) => S.picks[l].has(c.code)) })).filter((i) => i.langs.length);
}
function updateFoot() {
  if (!$("#count")) return;
  const items = selected(), n = items.reduce((a, i) => a + i.langs.length, 0);
  $("#count").textContent = n ? `${n} thư cho ${items.length} khách` : "Chưa chọn thư nào";
  $("#folder").textContent = `Lưu vào một thư mục mới trong ${S.form.folder}`; $("#folder").title = S.form.folder;
  $("#create").disabled = !n || !can("letters");
}
async function pickFolder() {
  let path;
  if (window.pywebview?.api) path = await window.pywebview.api.choose_folder(S.form.folder);
  else path = prompt("Đường dẫn thư mục lưu", S.form.folder);
  if (path) { S.form.folder = path; updateFoot(); }
}
async function createLetters() {
  const f = S.form;
  api("prefs", "PUT", { folder: f.folder, reply: f.reply }).catch(() => {});
  const r = await runJob("Đang tạo thư", () => api("letters", "POST", { ...f, prior: f.withPrior ? f.prior : null, items: selected(),
    reply: { ...f.reply, ...(f.reply.own_address ? { address: "", address_en: "" } : {}) } }));
  const d = dialog(`<h3>${r.created ? `Đã tạo ${r.created} thư cho ${r.customers} khách` : "Chưa tạo được thư nào"}</h3>
    ${r.created ? `<p class="muted">Lưu tại ${esc(r.folder)}</p>` : ""}
    ${r.skipped.length ? `<p class="mt"><strong>${r.skipped.length} khách không tạo được</strong></p><ul>${r.skipped.map((s) => `<li>${esc(s.code)} ${esc(s.name)}: ${esc(s.reason)}</li>`).join("")}</ul>` : ""}
    <div class="actions">${r.created ? '<button class="btn" type="button" id="open">Mở thư mục</button>' : ""}<button class="btn primary" type="submit">Đóng</button></div>`);
  if (r.created) $("#open", d).onclick = attempt(() => api("open-folder", "POST", { folder: r.folder }));
}

// ------------------------------------------------------------------ Khách hàng
function renderCustomers() {
  $("#page").innerHTML = `<div class="head"><div><h2>Khách hàng</h2><p class="muted">Danh sách trên Google Sheet của kế toán. Khách mới trên SAP được thêm vào sheet khi đồng bộ.</p></div>
    ${can("sync") ? '<button class="btn primary" id="sync">Đồng bộ SAP</button>' : ""}</div>
    <section class="card">${toolbar('<button class="btn small end" id="reload">Đọc lại sheet</button>')}<div id="table"></div></section>`;
  if ($("#sync")) $("#sync").onclick = attempt(syncNow);
  $("#reload").onclick = () => { S.customers = null; refreshTable(); loadCustomers(); };
  bindToolbar(); refreshTable();
}
const customerTable = (view) => `<table><thead><tr><th>Khách hàng</th><th>Phân loại</th><th>Địa chỉ</th><th>Liên hệ</th><th>Số dư đến ngày</th><th></th></tr></thead><tbody>
  ${view.map((c) => `<tr><td>${esc(c.name)}<span class="sub">${esc(c.name_en)}</span><span class="sub">${esc(c.code)}${c.tax_code ? ", MST " + esc(c.tax_code) : ""}</span>${c.note ? `<span class="warn">${esc(c.note)}</span>` : ""}</td>
    <td>${c.company ? `<span class="tag">${esc(c.company)}</span>` : "-"}</td><td>${esc(c.address) || "-"}<span class="sub">${esc(c.address_en)}</span></td>
    <td>${esc(c.attention) || "-"}<span class="sub">${esc(c.phone)}</span><span class="sub">${esc(c.email)}</span></td><td>${viDate(c.balance_date) || "-"}</td>
    <td>${can("customers") ? `<button class="btn small" data-edit="${esc(c.code)}">Sửa</button>` : ""}</td></tr>`).join("")}</tbody></table>`;
function bindCustomerTable() {
  $$("[data-edit]").forEach((b) => b.onclick = () => {
    const c = S.customers.find((x) => x.code === b.dataset.edit);
    dialog(`<h3>${esc(c.code)}</h3><div class="grid two">${field("Tên khách hàng", "name", c.name, "required")}${field("Tên tiếng Anh", "name_en", c.name_en)}
      ${field("Địa chỉ", "address", c.address)}${field("Địa chỉ tiếng Anh", "address_en", c.address_en)}${field("Người nhận", "attention", c.attention)}${field("Điện thoại", "phone", c.phone)}
      ${field("Email", "email", c.email, 'type="email"')}
      <label class="field"><span>Phân loại</span><select name="company">${["IMV", "GHA", "VHA"].map((x) => `<option ${x === c.company ? "selected" : ""}>${x}</option>`).join("")}</select><small>Đổi phân loại thì đồng bộ lại để lấy số dư của công ty mới</small></label></div>${alertBox}
      <div class="actions"><button class="btn" type="button" data-close>Huỷ</button><button class="btn primary" type="submit">Lưu vào sheet</button></div>`,
    { onSubmit: async (f) => { await api("customers/" + encodeURIComponent(c.code), "PUT", f); $("#dialog").close(); toast("Đã lưu vào sheet"); await loadCustomers(); } });
  });
}

// ------------------------------------------------------------------ Người dùng
async function renderUsers() {
  $("#page").innerHTML = `<div class="head"><div><h2>Người dùng và vai trò</h2><p class="muted">Mỗi người dùng có một vai trò. Vai trò quyết định họ được làm gì.</p></div></div>
    <section class="card" id="users"><div class="empty">Đang tải</div></section><section class="card" id="roles" hidden></section>`;
  let data;
  try { data = await api("users"); } catch (e) { if ($("#users")) $("#users").innerHTML = `<div class="alert error">${esc(e.message)}</div>`; return; }
  if (S.page !== "users") return;
  const perms = Object.entries(data.permissions);
  $("#users").innerHTML = `<div class="head"><h3>Người dùng</h3><button class="btn primary small" id="add">Thêm người dùng</button></div>
    <div class="table"><table><thead><tr><th>Tên đăng nhập</th><th>Họ tên</th><th>Vai trò</th><th>Trạng thái</th><th></th></tr></thead><tbody>
    ${data.users.map((u, i) => `<tr><td>${esc(u.username)}</td><td>${esc(u.full_name)}</td>
    <td><select data-role="${i}" aria-label="Vai trò của ${esc(u.username)}">${roleOptions(u.role)}</select></td><td><span class="tag ${u.active ? "" : "off"}">${u.active ? "Hoạt động" : "Đã khoá"}</span></td>
    <td><button class="btn small" data-user="${i}">Sửa</button></td></tr>`).join("")}</tbody></table></div>`;
  $("#roles").hidden = false;
  $("#roles").innerHTML = `<div class="head"><h3>Vai trò và quyền</h3><button class="btn small" id="add-role">Thêm vai trò</button></div>
    <div class="table"><table><thead><tr><th>Vai trò</th><th class="pick">Xem danh sách</th>${perms.map(([, l]) => `<th class="pick">${esc(l)}</th>`).join("")}<th class="pick">Người dùng, phiên bản</th><th class="num">Số người</th><th></th></tr></thead><tbody>
    ${data.roles.map((r, i) => { const mark = (on) => `<td class="pick">${on ? "Có" : '<span class="muted">Không</span>'}</td>`;
      return `<tr><td>${esc(r.name)}</td>${mark(true)}${perms.map(([k]) => mark(r.permissions.includes(k))).join("")}${mark(r.id === "admin")}<td class="num">${r.users}</td>
      <td>${r.id === "admin" ? '<span class="muted">Cố định</span>' : `<button class="btn small" data-edit-role="${i}">Sửa</button>`}</td></tr>`; }).join("")}</tbody></table></div>`;
  function roleOptions(id) { return data.roles.map((r) => `<option value="${esc(r.id)}" ${r.id === id ? "selected" : ""}>${esc(r.name)}</option>`).join(""); }
  const saved = async (text) => { $("#dialog").close(); toast(text); await renderUsers(); };
  const edit = (u) => dialog(`<h3>${u ? "Sửa người dùng" : "Thêm người dùng"}</h3><div class="grid two">
    ${field("Tên đăng nhập", "username", u?.username, u ? "readonly" : 'required autocomplete="off"')}${field("Họ tên", "full_name", u?.full_name, "required")}
    <label class="field"><span>Vai trò</span><select name="role">${roleOptions(u?.role || "accountant")}</select></label>
    ${field(u ? "Đặt lại mật khẩu" : "Mật khẩu tạm", "password", "", `type="password" minlength="8" autocomplete="new-password" ${u ? "" : "required"}`, u ? "Để trống nếu không đổi" : "Người dùng phải đổi khi đăng nhập lần đầu")}</div>
    <label class="check mt"><input type="checkbox" name="active" ${!u || u.active ? "checked" : ""}>Cho phép đăng nhập</label>${alertBox}
    <div class="actions"><button class="btn" type="button" data-close>Huỷ</button><button class="btn primary" type="submit">Lưu</button></div>`,
  { onSubmit: async (f) => { await api("users", "POST", { ...f, active: f.active === "on", new: !u }); await saved("Đã lưu người dùng"); } });
  const editRole = (r) => {
    dialog(`<h3>${r ? "Sửa vai trò" : "Thêm vai trò"}</h3>${field("Tên vai trò", "name", r?.name, "required maxlength=40")}
      <div class="stack mt">${perms.map(([k, l]) => `<label class="check"><input type="checkbox" name="p_${k}" ${r?.permissions.includes(k) ? "checked" : ""}>${esc(l)}</label>`).join("")}</div>
      <p class="muted mt">Vai trò nào cũng xem được danh sách khách hàng.</p>${alertBox}
      <div class="actions">${r ? '<button class="btn danger" type="button" id="del-role">Xoá vai trò</button>' : ""}<button class="btn" type="button" data-close>Huỷ</button><button class="btn primary" type="submit">Lưu</button></div>`,
    { onSubmit: async (f) => { await api("roles", "POST", { id: r?.id, name: f.name, permissions: perms.map(([k]) => k).filter((k) => f["p_" + k]) }); await saved("Đã lưu vai trò"); } });
    if (r) $("#del-role").onclick = attempt(async () => { await api("roles/" + encodeURIComponent(r.id), "DELETE"); await saved("Đã xoá vai trò"); });
  };
  $("#add").onclick = () => edit(null);
  $("#add-role").onclick = () => editRole(null);
  $$("[data-user]").forEach((b) => b.onclick = () => edit(data.users[b.dataset.user]));
  $$("[data-edit-role]").forEach((b) => b.onclick = () => editRole(data.roles[b.dataset.editRole]));
  $$("[data-role]").forEach((s) => s.onchange = async () => {
    const u = data.users[s.dataset.role];
    s.disabled = true;
    try { await api("users", "POST", { username: u.username, full_name: u.full_name, active: u.active, role: s.value }); await saved(`Đã đổi vai trò của ${u.username}`); }
    catch (e) { toast(e.message); s.value = u.role; s.disabled = false; }
  });
}

// ------------------------------------------------------------------ Phiên bản
async function checkVersion(force) {
  try { S.version = { ...(await api("version" + (force ? "?force=1" : ""))), error: "" }; }
  catch (e) { S.version = { ...(S.version || {}), error: e.message }; }
  const v = S.version, b = $("#banner");
  b.hidden = !v.update;
  if (v.update) { b.innerHTML = `<span>Đã có phiên bản ${esc(v.stable.version)}.</span><button class="btn small primary">Cập nhật</button>`; $("button", b).onclick = attempt(() => install("stable")); }
  if (S.page === "version") renderVersion();
}
async function install(channel) {
  await api("version/update", "POST", { channel });
  dialog('<h3>Đang cập nhật</h3><progress max="100" value="0"></progress><p class="muted mt" id="up"></p>', { locked: true });
  for (;;) {
    await new Promise((r) => setTimeout(r, 500));
    let p;
    try { p = await api("version/progress"); } catch { return; } // app đang đóng để cài
    $("#dialog progress").value = p.progress; $("#up").textContent = p.message;
    if (p.state === "error") { $("#dialog").close(); throw new Error(p.message); }
  }
}
function renderVersion() {
  const v = S.version, admin = S.me.role === "admin";
  const notes = (r) => (r?.notes ? `<pre class="notes muted">${esc(r.notes)}</pre>` : "");
  $("#page").innerHTML = `<div class="head"><div><h2>Phiên bản</h2><p class="muted">Đang dùng ${esc(v?.current || "")}</p></div><button class="btn" id="check">Kiểm tra cập nhật</button></div>
    ${v?.error ? `<div class="alert error">${esc(v.error)}</div>` : ""}
    <section class="card"><h3>Bản chính thức</h3>${!v ? "Đang kiểm tra" : v.update ? `<p>Có phiên bản ${esc(v.stable.version)}.</p>${notes(v.stable)}<button class="btn primary mt" id="up-stable">Cập nhật</button>`
    : v.stable ? `<p>Bạn đang dùng bản mới nhất. Bản phát hành gần nhất: ${esc(v.stable.version)}.</p>` : "<p>Chưa phát hành phiên bản nào.</p>"}</section>
    ${admin ? `<section class="card"><h3>Bản thử nghiệm</h3><p class="muted">Chỉ quản trị thấy phần này. Dùng thử thấy ổn thì phát hành cho mọi người.</p>
      ${v?.beta ? `<p class="mt">Phiên bản ${esc(v.beta.version)}${v.can_promote ? ", máy này đang chạy thử" : ""}.</p>${notes(v.beta)}` : '<p class="mt">Không có bản thử nghiệm nào mới hơn bản chính thức.</p>'}
      <div class="row mt">${v?.beta_update ? '<button class="btn primary" id="up-beta">Tải phiên bản thử nghiệm</button>' : ""}${v?.can_promote ? '<button class="btn primary" id="promote">Phát hành</button>' : ""}</div></section>
      <section class="card"><h3>Token phát hành</h3><p class="muted">Cần để nút Phát hành gọi được GitHub. Chỉ lưu trên máy này, đã mã hoá. ${v?.has_token ? "Đã có token." : "Chưa có token."}</p>
      <form class="row mt" id="token"><div class="grow"><input type="password" name="token" aria-label="Token GitHub" placeholder="github_pat_..." autocomplete="off" required></div><button class="btn" type="submit">Lưu token</button></form></section>` : ""}`;
  $("#check").onclick = attempt(async () => { $("#check").disabled = true; await checkVersion(true); });
  if ($("#up-stable")) $("#up-stable").onclick = attempt(() => install("stable"));
  if ($("#up-beta")) $("#up-beta").onclick = attempt(() => install("beta"));
  if ($("#promote")) $("#promote").onclick = () => dialog(`<h3>Phát hành ${esc(v.beta.version)}?</h3><p>Mọi máy đang dùng app sẽ thấy nút Cập nhật sau vài phút.</p>${alertBox}
    <div class="actions"><button class="btn" type="button" data-close>Huỷ</button><button class="btn primary" type="submit">Phát hành</button></div>`,
  { onSubmit: async () => { await api("version/promote", "POST", { version: v.beta.version }); $("#dialog").close(); toast("Đã gửi yêu cầu phát hành. GitHub cần 1–2 phút."); } });
  if ($("#token")) $("#token").onsubmit = async (e) => {
    e.preventDefault();
    try { await api("version/token", "POST", Object.fromEntries(new FormData(e.target))); toast("Đã lưu token"); await checkVersion(true); } catch (err) { toast(err.message); }
  };
}

// ------------------------------------------------------------------ khởi động
$("#btn-logout").onclick = attempt(async () => { await api("logout", "POST"); S.me = null; showLogin(); });
$("#btn-password").onclick = () => passwordDialog(false);
setInterval(() => S.me && !S.me.must_change && checkVersion(), 2 * 3600 * 1000);
(async () => {
  try {
    const me = await api("me");
    if (!me.ready) return showSetup(me.setup_error);
    S.me = me.user;
    if (S.me) await enter(); else showLogin();
  } catch (e) { showLogin(e.message); }
})();
