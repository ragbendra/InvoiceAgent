// Binds the API to the Stitch screens. Repeated blocks are cloned from the design's own markup.
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const page = $("script[data-page]").dataset.page;
const id = new URLSearchParams(location.search).get("id");
const LABEL = { pending: "Processing", needs_review: "Needs review", approved: "Approved", extraction_failed: "Failed" };
const COLOR = { pending: "#2747D4", needs_review: "#D7263D", approved: "#23704A", extraction_failed: "#D7263D" };
const money = (v) => v == null ? "—" : Number(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const when = (v) => v ? v.slice(0, 16).replace("T", " ") : "—";
const text = (sel, v, root) => { const e = $(sel, root); if (e) e.textContent = v ?? "—"; };
const link = (name, invoiceId) => `/static/${name}.html?id=${invoiceId}`;
// Never resolves: the page is navigating away, so its sample data must stay hidden.
const open = (i) => {
  location.assign(link(i.status === "needs_review" ? "review" : { pending: "processing", extraction_failed: "failed" }[i.status] ?? "record", i.id));
  return new Promise(() => {});
};

async function api(url, options) {
  const response = await fetch(url, options).catch(() => { throw new Error("The service is unreachable."); });
  if (response.status === 401) location.assign("/login");
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : `Request failed (${response.status})`);
  return data;
}
function stamp(status) {
  const box = $("#rubber-stamp");
  if (!box) return;
  box.hidden = false;
  box.classList.remove("hidden", "opacity-0");
  text("#rubber-stamp-text", LABEL[status]);
  for (const e of [box, ...$$("*", box)]) e.style.color = e.style.borderColor = COLOR[status];
  box.animate([{ opacity: 0, scale: 2 }, { opacity: 1, scale: 1 }], { duration: 400, easing: "cubic-bezier(.3,1.5,.5,1)" });
}
async function health() {
  const up = await fetch("/health").then((r) => r.ok, () => false);
  text("#service-status-label", up ? "Service online" : "Service unreachable");
  const dot = $("#service-status-dot");
  if (dot) dot.style.background = up ? "#3fbf7f" : "#D7263D";
  if ($("#pdf-file-input")) $("#sample-pdf-btn").disabled = !up;
}

/** Ask before an irreversible action. Resolves true only for the confirm button; Esc cancels. */
function confirmApproval() {
  const dialog = document.createElement("dialog");
  dialog.className = "confirm-slip";
  dialog.innerHTML = `<form method="dialog"><h2>Approve this invoice?</h2>
    <p>It will be filed as approved. This cannot be undone.</p>
    <div><button value="no" autofocus>Keep editing</button><button value="yes">Approve invoice</button></div></form>`;
  document.body.append(dialog);
  dialog.showModal();
  return new Promise((resolve) => {
    dialog.onclose = () => {
      dialog.remove();
      resolve(dialog.returnValue === "yes");
    };
  });
}

async function review() {
  const slips = $$("#slip-stack button");
  const [pulled, plain] = [slips[0], slips[1]];
  const template = $("#line-items-body tr");
  const queue = await api("/invoices?status=needs_review&limit=100");
  const invoice = id ? await api(`/invoices/${id}`) : queue[0];
  text("#desk-status-summary", `${queue.length} invoices awaiting review`);
  $("#slip-stack").replaceChildren(...queue.map((entry, n) => {
    const selected = entry.id === invoice?.id;
    const slip = (selected ? pulled : plain).cloneNode(true);
    const [tag, total] = $$("div:first-child span", slip);
    tag.textContent = selected ? "Pulled" : `Slip ${n + 1}`;
    total.textContent = money(entry.total_amount);
    text("p", entry.vendor_name, slip);
    const foot = $$("div:last-child span", slip);
    foot[0].textContent = entry.invoice_number ?? "No. missing";
    slip.onclick = () => location.assign(link("review", entry.id));
    return slip;
  }));
  if (!invoice) { $("article").textContent = "The review queue is empty."; $$("aside")[1].replaceChildren(); return; }
  if (invoice.status !== "needs_review") return open(invoice);

  const fields = { vendor_name: "#field-vendor", invoice_number: "#field-invoice-number", invoice_date: "#field-invoice-date", due_date: "#field-due-date", currency: "#field-currency", total_amount: "#field-total" };
  const currency = $("#field-currency");
  if (invoice.currency && ![...currency.options].some((o) => o.value === invoice.currency)) currency.add(new Option(invoice.currency));
  for (const [key, sel] of Object.entries(fields)) $(sel).value = invoice[key] ?? "";
  $("#field-invoice-number").placeholder = "Enter invoice number";
  if (invoice.invoice_number) $("#invoice-number-highlight").className = "";
  $$("label, span, p").filter((e) => !e.children.length && e.textContent.includes("(missing)") && invoice.invoice_number).forEach((e) => (e.textContent = "Invoice number"));
  $$("p, span, div").filter((e) => !e.children.length).forEach((e) => {
    if (e.textContent.includes("Source PDF")) e.textContent = `Source PDF: ${invoice.filename}`;
    if (e.textContent.includes("Extraction confidence")) e.textContent = `Extraction confidence: ${invoice.confidence_score?.toFixed(2) ?? "—"} (rule threshold 0.85)`;
  });

  function addRow(item = {}) {
    const row = template.cloneNode(true);
    const [desc, qty, price] = $$("input", row);
    const total = price.cloneNode();
    total.className = price.className.replace("text-carbon", "text-ink");
    $("td:last-child", row).replaceChildren(total);
    desc.value = item.description ?? "";
    qty.value = item.quantity == null ? "" : Number(item.quantity);
    price.value = item.unit_price ?? "";
    total.value = item.line_total ?? "";
    qty.oninput = price.oninput = () => { if (qty.value && price.value) total.value = (qty.value * price.value).toFixed(2); };
    $("#line-items-body").append(row);
  }
  const lines = () => $$("#line-items-body tr").map((row) => $$("input", row).map((e) => e.value.trim())).filter((v) => v.some(Boolean));
  function reconcile() {
    const totals = lines().map((v) => v[3]).filter(Boolean);
    const sum = totals.reduce((a, b) => a + Number(b), 0);
    const gap = Math.abs(sum - Number($("#field-total").value));
    text("#subtotal-value", money(sum));
    text("#diff-text", `${money(gap)} difference`);
    $("#diff-badge-wrap").style.visibility = totals.length && gap > 0.05 ? "" : "hidden";
  }
  $("#line-items-body").replaceChildren();
  invoice.line_items.forEach(addRow);
  const add = Object.assign(document.createElement("button"), { type: "button", textContent: "+ Add line", className: "text-carbon underline mt-2" });
  add.onclick = () => addRow();
  $("#line-items-body").closest("table").after(add);
  $("article").addEventListener("input", reconcile);
  reconcile();

  const notes = [];
  if (!invoice.invoice_number) notes.push("No invoice number was found. Check the PDF and enter it.");
  if (!invoice.invoice_date) notes.push("No invoice date was found.");
  if (!invoice.line_items.length) notes.push("No line items were extracted.");
  if ($("#diff-badge-wrap").style.visibility !== "hidden") notes.push("Line items do not add up to the stated total.");
  const aside = $$("aside")[1];
  const paragraphs = $$("p", aside);
  paragraphs.forEach((p) => (p.parentElement.style.display = "none"));
  const note = paragraphs[0]?.parentElement;
  notes.forEach((message) => { const copy = note.cloneNode(true); copy.style.display = ""; const ps = $$("p", copy); ps[0].textContent = message; ps.slice(1).forEach((p) => p.remove()); text("span", "Rule check", copy); aside.append(copy); });

  async function approve() {
    const body = {};
    for (const [key, sel] of Object.entries(fields)) body[key] = $(sel).value.trim() || null;
    body.total_amount = body.total_amount && Number(body.total_amount);
    body.line_items = lines().map(([description, q, p, t]) => ({ description, quantity: q ? Number(q) : null, unit_price: p ? Number(p) : null, line_total: t ? Number(t) : null }));
    const badDate = [body.invoice_date, body.due_date].some((d) => d && !/^\d{4}-\d{2}-\d{2}$/.test(d));
    if (!body.vendor_name || body.total_amount == null || badDate) return text("#approval-helper", "Vendor and total are required. Dates use YYYY-MM-DD.");
    if ($(".confirm-slip") || !(await confirmApproval())) return;
    $("#approve-btn").disabled = true;
    try {
      stamp((await api(`/invoices/${invoice.id}/review`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })).status);
      text("#approval-helper", "Approved and filed.");
      const next = queue.find((entry) => entry.id !== invoice.id);
      setTimeout(() => location.assign(next ? link("review", next.id) : "/static/invoices.html"), 1200);
    } catch (error) { text("#approval-helper", error.message); $("#approve-btn").disabled = false; }
  }
  $("#approve-btn").onclick = approve;
  document.addEventListener("keydown", (e) => { if (e.ctrlKey && e.key === "Enter") approve(); });
}

function upload() {
  const input = $("#pdf-file-input"), zone = $("#in-tray-zone"), button = $("#sample-pdf-btn");
  $$("header button:not(#service-status-indicator)").forEach((b) => b.remove());
  button.textContent = "Choose PDFs";
  input.multiple = true;
  const step = (n, label) => ["read", "extract", "check"].forEach((key, k) => { $(`#step-${key} span:last-child`).textContent = k < n ? "Done" : k === n ? label : "Waiting"; });
  function fill(i) {
    for (const [slot, value] of Object.entries({ vendor: i.vendor_name, number: i.invoice_number, date: i.invoice_date, due: i.due_date, currency: i.currency, total: money(i.total_amount ?? 0) })) text(`#slot-${slot}`, value);
    const row = $("#row-1"), body = row.parentElement;
    body.replaceChildren(...(i.line_items.length ? i.line_items : [{}]).map((item, n) => {
      const copy = row.cloneNode(true);
      copy.id = `row-${n + 1}`;
      [item.description ?? "—", item.quantity == null ? "—" : Number(item.quantity), money(item.unit_price), money(item.line_total)].forEach((v, k) => (copy.cells[k].textContent = v));
      return copy;
    }));
    $$("#slot-vendor, #slot-number, #slot-date, #slot-due, #slot-currency, #slot-total").forEach((e, k) => e.animate([{ clipPath: "inset(0 100% 0 0)" }, { clipPath: "inset(0)" }], { duration: 400, delay: k * 90, fill: "backwards" }));
  }
  async function send(file, position, count) {
    $("#tray-empty-view").classList.add("hidden");
    $("#tray-file-slip").classList.remove("hidden");
    text("#tray-file-name", file.name);
    text("#tray-file-size", `${Math.ceil(file.size / 1024)} KB`);
    text("#tray-status-label", `File ${position} of ${count}`);
    text("#sheet-source-line", `Source PDF: ${file.name}`);
    $("#rubber-stamp").classList.add("hidden");
    step(0, "Working");
    const body = new FormData();
    body.append("file", file);
    let invoice = await api("/invoices", { method: "POST", body });
    const duplicate = invoice.status !== "pending";
    step(1, "Working");
    for (let n = 0; invoice.status === "pending" && n < 60; n++) {
      await new Promise((r) => setTimeout(r, 1500));
      invoice = await api(`/invoices/${invoice.id}`);
    }
    fill(invoice);
    step(invoice.status === "pending" ? 1 : 3, "Working");
    stamp(invoice.status);
    text("#sheet-eyebrow", duplicate ? "Duplicate: this file is already on record" : "Extracted invoice record");
    text("#live-margin-text", `${file.name}: ${LABEL[invoice.status]}. Click the sheet to open the record.`);
    $("article").onclick = () => open(invoice);
  }
  async function sendAll(files) {
    button.disabled = true;
    for (const [n, file] of [...files].entries()) {
      try { await send(file, n + 1, files.length); } catch (error) { text("#live-margin-text", `${file.name}: ${error.message}`); }
    }
    button.disabled = false;
  }
  button.onclick = (e) => { e.stopPropagation(); input.click(); };
  input.onclick = (e) => e.stopPropagation();
  input.onchange = () => sendAll(input.files);
  zone.ondragover = (e) => e.preventDefault();
  zone.ondrop = (e) => { e.preventDefault(); if (!button.disabled) sendAll(e.dataTransfer.files); };
}

async function invoices() {
  const body = $("#ledger-body"), rows = $$("tr", body);
  const badge = Object.fromEntries(rows.map((r) => [r.dataset.status, r.cells[r.cells.length - 1].innerHTML]));
  const template = rows[2];
  const filters = $$("section button").filter((b) => /All entries|Processing|Needs review|Approved|Failed/.test(b.textContent.trim()));
  const looks = [filters[0].className, filters[1].className];
  const [previous, next] = $$("button").filter((b) => /folio/i.test(b.textContent));
  const search = $("#vendor-search"), size = $("#rows-per-page");
  search.value = new URLSearchParams(location.search).get("vendor") ?? "";
  let status = "", offset = 0;
  async function load() {
    const limit = Number(size.value);
    const params = new URLSearchParams({ limit: Math.min(limit + 1, 100), offset });
    if (status) params.set("status", status);
    if (search.value.trim()) params.set("vendor", search.value.trim());
    const list = await api(`/invoices?${params}`);
    const shown = list.slice(0, limit);
    body.replaceChildren(...shown.map((i) => {
      const row = template.cloneNode(true);
      row.dataset.id = i.id;
      [i.filename, i.vendor_name ?? "—", i.invoice_number ?? "—", i.invoice_date ?? "—", when(i.created_at), money(i.total_amount), i.currency ?? "—", i.confidence_score?.toFixed(2) ?? "—"].forEach((v, k) => (row.cells[k].textContent = v));
      row.cells[8].innerHTML = badge[LABEL[i.status]];
      row.onclick = () => open(i);
      return row;
    }));
    $("#empty-ledger-msg").classList.toggle("hidden", shown.length > 0);
    text("#ledger-count-summary", `${shown.length} entries shown`);
    text("#ledger-footer-summary", `Showing ${shown.length} entries from ${offset + 1}`);
    previous.disabled = offset === 0;
    next.disabled = limit < 100 ? list.length <= limit : list.length < limit;
  }
  const keys = ["", "pending", "needs_review", "approved", "extraction_failed"];
  filters.forEach((b, k) => (b.onclick = () => { status = keys[k]; offset = 0; filters.forEach((f) => (f.className = looks[f === b ? 0 : 1])); load(); }));
  search.onchange = size.onchange = () => { offset = 0; load(); };
  previous.onclick = () => { offset = Math.max(0, offset - Number(size.value)); load(); };
  next.onclick = () => { offset += Number(size.value); load(); };
  await load();
}

async function spending() {
  const select = $("#spending-vendor-filter");
  const rowTemplate = $("tbody tr"), column = $(".month-amount").parentElement;
  const columns = column.parentElement;
  const all = await api("/invoices/summary");
  select.replaceChildren(new Option("All vendors", ""), ...all.by_vendor.map((v) => new Option(v.vendor_name)));
  $$("p").filter((p) => p.textContent.includes("December peak")).forEach((p) => p.parentElement.remove());
  const bar = (css) => Object.assign(document.createElement("div"), { style: `background:#2747D4;${css}` });
  async function render() {
    const data = select.value ? await api(`/invoices/summary?vendor=${encodeURIComponent(select.value)}`) : all;
    const months = data.by_month.filter((m) => m.month).slice(-6);
    const vendors = [...data.by_vendor].sort((a, b) => b.total_amount - a.total_amount);
    const max = (list) => Math.max(1, ...list.map((e) => Number(e.total_amount)));
    columns.replaceChildren(...months.map((m) => {
      const copy = column.cloneNode(true);
      text(".month-amount", money(m.total_amount), copy);
      $("svg", copy)?.replaceWith(bar(`width:22px;height:${(m.total_amount / max(months)) * 170}px`));
      $$("span", copy)[1].textContent = m.month;
      text(".month-count", `${m.invoice_count} inv.`, copy);
      return copy;
    }));
    rowTemplate.parentElement.closest("table").tBodies[0].replaceChildren(...vendors.map((v) => {
      const row = rowTemplate.cloneNode(true);
      row.cells[0].textContent = v.vendor_name;
      row.cells[1].replaceChildren(bar(`height:10px;width:${(v.total_amount / max(vendors)) * 100}%`));
      row.cells[2].textContent = v.invoice_count;
      row.cells[3].textContent = money(v.total_amount);
      row.className = "vendor-link";
      row.onclick = () => location.assign(`/static/invoices.html?vendor=${encodeURIComponent(v.vendor_name)}`);
      return row;
    }));
    const total = vendors.reduce((a, v) => a + Number(v.total_amount), 0);
    const count = vendors.reduce((a, v) => a + v.invoice_count, 0);
    text("#total-approved-spend", money(total));
    text("#spending-filter-status", `Showing ${vendors.length} vendors`);
    $$("span, p, div").filter((e) => !e.children.length).forEach((e) => {
      if (/approved invoices across/.test(e.textContent)) { e.textContent = `${count} approved invoices across ${vendors.length} vendors`; if (e.nextElementSibling) e.nextElementSibling.textContent = money(total); }
      if (/Total approved spend/.test(e.textContent)) e.textContent = "Total approved spend (all time)";
      if (/Ruled monthly columns/.test(e.textContent)) e.textContent = "Ruled monthly columns (last 6 with invoices)";
    });
  }
  select.onchange = render;
  $("#clear-vendor-filter").onclick = () => { select.value = ""; render(); };
  await render();
}

// Line-item corrections are arrays of objects; show them as text, not "[object Object]".
const readable = (stored) => {
  let value = stored;
  try {
    value = JSON.parse(stored);
  } catch {
    // Not JSON: show the stored text as it is.
  }
  if (!Array.isArray(value)) return value ?? "empty";
  return value.map((item) => `${item.description} (${money(item.line_total)})`).join(", ") || "none";
};

// The three record screens share one binder. Mock strings in the design are swapped for real data.
async function record() {
  const [i, history] = await Promise.all([api(`/invoices/${id}`), api(`/invoices/${id}/history`)]);
  const expected = { record: "approved", failed: "extraction_failed", processing: "pending" }[page];
  if (i.status !== expected) return open(i);
  const article = $("article");
  const cell = (tag, content, className = "") => Object.assign(document.createElement(tag), { textContent: content, className });
  // Overwrite the design's sample values in place, so its layout stays untouched.
  const walker = document.createTreeWalker(article, NodeFilter.SHOW_TEXT);
  const nodes = [];
  while (walker.nextNode()) if (walker.currentNode.nodeValue.trim() && !walker.currentNode.parentElement.closest("table, #rubber-stamp")) nodes.push(walker.currentNode);
  const find = (start) => nodes.findIndex((n) => n.nodeValue.trim().startsWith(start));
  const after = (label, value) => { const k = find(label); if (k >= 0 && nodes[k + 1]) nodes[k + 1].nodeValue = value ?? "—"; };
  const prefixed = (label, value) => { const k = find(label); if (k < 0) return; if (nodes[k].nodeValue.trim() === label) after(label, value); else nodes[k].nodeValue = `${label} ${value ?? "—"}`; };
  const sample = nodes[find("Vendor") + 1]?.nodeValue.replace("(from filename)", "").trim();
  after("Vendor", i.vendor_name);
  nodes.forEach((n) => { if (sample && n.nodeValue.trim() === sample) n.nodeValue = i.vendor_name ?? i.filename; });
  after("Invoice number", i.invoice_number);
  after("Invoice date", i.invoice_date);
  after("Due date", i.due_date);
  after("Currency", i.currency);
  prefixed("Filename:", i.filename);
  prefixed("Upload date:", when(i.created_at));
  prefixed("Confidence score:", i.confidence_score?.toFixed(2));
  after("Invoice total", money(i.total_amount));
  if (page === "failed") {
    const headline = nodes[find("Extraction failed")];
    if (headline) headline.nodeValue = "Extraction failed";
    after("Why this invoice", history.runs.find((r) => !r.succeeded)?.error_message ?? "The reason was not recorded. Check the server log.");
  }
  const table = $("table", article);
  const row = $("tbody tr", table);
  if (i.line_items.length) {
    table.tBodies[0].replaceChildren(...i.line_items.map((item) => {
      const copy = row.cloneNode(true);
      [item.description, item.quantity == null ? "—" : Number(item.quantity), money(item.unit_price), money(item.line_total)].forEach((v, k) => (copy.cells[k].textContent = v));
      return copy;
    }));
  } else {
    const empty = row.cloneNode(true);
    empty.replaceChildren(Object.assign(cell("td", "No line items", empty.cells[0].className), { colSpan: 4 }));
    table.tBodies[0].replaceChildren(empty);
  }
  const entries = (panel, list) => {
    const box = $(`#panel-${panel}`);
    if (!box) return;
    box.replaceChildren(cell("h3", panel === "corrections" ? "Correction history" : "Processing log", "text-lg font-semibold mb-2"),
      ...(list.length ? list : [["Nothing recorded yet", ""]]).map(([title, detail]) => { const d = cell("div", "", "py-2 border-b"); d.append(cell("p", title), cell("p", detail, "text-sm opacity-70")); return d; }));
  };
  entries("corrections", history.corrections.map((c) => [`${c.field_name} · ${when(c.corrected_at)}`, `Original: ${readable(c.original_value)} → Corrected: ${readable(c.corrected_value)}`]));
  entries("processing", history.runs.map((r) => [`${r.node_name} · ${(r.latency_ms / 1000).toFixed(2)}s · ${r.succeeded ? "Success" : "Failure"}`, r.error_message ?? "No errors"]));
  const [first, second] = $$("aside button");
  if (second) {
    const show = (name) => ["corrections", "processing"].forEach((p) => $(`#panel-${p}`).classList.toggle("hidden", p !== name));
    first.onclick = () => show("corrections");
    second.onclick = () => show("processing");
  }
  $$("p, span, dd, code").filter((e) => !e.children.length).forEach((e) => {
    if (e.textContent.includes("sha256:")) e.textContent = `sha256:${i.file_hash}`;
    if (e.textContent.includes("thr_")) e.textContent = i.thread_id;
  });
  if (page === "processing") setTimeout(() => location.reload(), 3000);
}

$$(".desk-nav a").forEach((a) => a.classList.toggle("on", a.pathname.endsWith(`/${page}.html`)));
health();
setInterval(health, 15000);
api("/invoices?status=needs_review&limit=100").then((q) => text("#queue-count", q.length), () => {});
const screens = { review, upload, invoices, spending, record, failed: record, processing: record };
// Reveal the page only after real data has replaced the sample data.
Promise.resolve(screens[page]()).then(
  () => document.body.classList.add("ready"),
  (error) => {
    $$("main > :not(header, .desk-nav)").forEach((e) => e.remove());
    $("main").append(Object.assign(document.createElement("p"), { textContent: error.message, className: "error-note" }));
    document.body.classList.add("ready");
    $("#desk-status-summary, #ledger-count-summary")?.remove();
  },
);

// Offer sign-out only when the server requires a session.
fetch("/auth/status").then((r) => r.json()).then(({ enabled }) => {
  if (!enabled) return;
  const button = Object.assign(document.createElement("button"), { type: "button", textContent: "Sign out", className: "sign-out" });
  button.onclick = async () => {
    await fetch("/auth/logout", { method: "POST" });
    location.assign("/login");
  };
  $(".desk-nav")?.append(button);
});
