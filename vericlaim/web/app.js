"use strict";

// Helpers
const content = document.querySelector("#content");
const state = { info: null, dashboard: null, phase: null, signature: "", renderId: 0,
  claimTabs: new Map(), activity: { filter: "all", query: "", sort: "date", direction: -1 }, review: "awaiting" };
const phases = ["queued", "validating", "extracting", "analyzing", "deciding"];
const pending = new Set(phases);
const money = new Intl.NumberFormat("en", { style: "currency", currency: "EUR" });
const number = new Intl.NumberFormat("en");
const svgNS = "http://www.w3.org/2000/svg";
const isNumber = value => typeof value === "number" && Number.isFinite(value);
const ratio = (part, total) => total ? part / total : null;
const clamp = value => Math.min(1, Math.max(0, value));
const percent = value => isNumber(value) ? number.format(Math.round(value * 1000) / 10) + "%" : "Unavailable";
const duration = value => isNumber(value) ? value.toFixed(2) + " s" : "Unavailable";
const available = value => value != null && value !== "" ? value : "Unavailable";
const label = value => ({
  covered: "Covered", not_covered: "Not covered", human_review: "Human review", fraud_review: "Fraud review",
  request_information: "Information requested", automatic: "Automatic", established: "Established", insufficient: "Insufficient",
  unknown: "Unknown", low: "Low", elevated: "Elevated", high: "High", unavailable: "Unavailable", configured: "Bundle configured",
  completed: "Completed", invalid_output: "Invalid output", inference_failed: "Inference failed", input_rejected: "Image rejected",
  queued: "Queued", validating: "Validating", extracting: "Extracting", analyzing: "Analyzing", deciding: "Deciding",
  form: "Form", pdf: "Document", image: "Image", audio: "Audio", contract: "Contract", valid: "Verified", invalid: "Invalid",
  failed: "Failed", contradiction: "Contradiction", missing: "Missing evidence", uncertain: "Uncertain",
})[value] || (typeof value === "string" && value ? value[0].toUpperCase() + value.slice(1).replaceAll("_", " ") : "Unavailable");

function node(name, classes, children, attributes = {}) {
  const element = document.createElement(name);
  if (classes) element.className = classes;
  for (const [key, value] of Object.entries(attributes)) if (value != null) element.setAttribute(key, String(value));
  for (const child of [children].flat(Infinity)) if (child != null && child !== false) element.append(child);
  return element;
}

function svg(name, attributes, children = []) {
  const element = document.createElementNS(svgNS, name);
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, String(value));
  for (const child of children) element.append(child);
  return element;
}

function link(text, href, classes = "text-link") { return node("a", classes, text, { href }); }
function button(text, classes, action, attributes = {}) {
  const element = node("button", classes, text, { type: "button", ...attributes });
  element.addEventListener("click", action);
  return element;
}
function caseHref(id) { return "#claim/" + encodeURIComponent(id); }

async function request(url, body) {
  const settings = body === undefined ? {} : { method: "POST", headers: {
    "Content-Type": "application/json", "X-VeriClaim-Token": state.info.token,
  }, body: JSON.stringify(body) };
  const response = await fetch(url, settings);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "The local request could not finish.");
  return data;
}

async function copyText(value, message) {
  try { await navigator.clipboard.writeText(value); toast(message, "success"); }
  catch { toast("Clipboard unavailable. Select and copy the identifier manually.", "warning"); }
}

// Icons
const paths = {
  brand: "m5 6 7 12 7-12M5 6h3m8 0h3",
  menu: "M4 7h16M4 12h16M4 17h16",
  "arrow-right": "M3 12h17m-7-7 7 7-7 7",
  inbox: "M3 13 6.5 5h11l3.5 8v6H3z M3 13h5l2 3h4l2-3h5",
  "bar-chart": "M4 3v17h17M8 16v-4m5 4V8m5 8V5",
  search: "M10.5 18a7.5 7.5 0 1 0 0-15 7.5 7.5 0 0 0 0 15Zm5.5-2 4.5 4.5",
  check: "m5 12 4 4L19 6", x: "m6 6 12 12M6 18 18 6", minus: "M6 12h12",
  alert: "M12 4 2.8 20h18.4ZM12 10v4m0 3h.01", clock: "M22 12a10 10 0 1 0-20 0 10 10 0 0 0 20 0ZM12 6v6l4 2",
  file: "M5 3h9l5 5v13H5ZM14 3v6h5M8 13h8m-8 4h8", image: "M3 4h18v16H3zM3 16l5-5 4 4 3-3 6 6M15.5 9h.01",
  link: "m10 13 4-4m-6 7-1.5 1.5a3 3 0 0 1-4.2-4.2L7 8.6a3 3 0 0 1 4.2 0m4.8-.6 1.5-1.5a3 3 0 0 1 4.2 4.2L17 15.4a3 3 0 0 1-4.2 0",
  copy: "M8 8h12v12H8ZM16 5V4H4v12h1",
  download: "M12 3v12m-4-4 4 4 4-4m-11 6v4h14v-4", upload: "M12 15V3m-4 4 4-4 4 4M5 16v5h14v-5",
  "chevron-right": "m9 5 7 7-7 7", "chevron-down": "m5 9 7 7 7-7", "arrow-left": "m10 5-7 7 7 7m-7-7h18",
  sort: "m8 9 4-4 4 4m-8 6 4 4 4-4", shield: "m12 2 8 4v5c0 5-3 8-8 11-5-3-8-6-8-11V6Zm-4 10 3 3 5-6",
  layers: "m12 3 9 5-9 5-9-5Zm-9 9 9 5 9-5m-18 4 9 5 9-5",
  cpu: "M6 6h12v12H6zM10 10h4v4h-4zM9 3v3m6-3v3m-6 12v3m6-3v3m3-12h3m-3 6h3M3 9h3m-3 6h3",
  info: "M22 12a10 10 0 1 0-20 0 10 10 0 0 0 20 0ZM12 11v6m0-10h.01",
  eye: "M2 12s4-7 10-7 10 7 10 7-4 7-10 7-10-7-10-7Zm13 0a3 3 0 1 0-6 0 3 3 0 0 0 6 0Z",
  plus: "M12 5v14M5 12h14",
};

function icon(name) {
  return svg("svg", { viewBox: "0 0 24 24", class: "icon", fill: "none", stroke: "currentColor", "stroke-width": 1.75,
    "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true", focusable: "false" },
  [svg("path", { d: paths[name] || paths.info })]);
}

// Charts
function chart(box, description, shapes, classes) {
  return svg("svg", { viewBox: box, role: "img", "aria-label": description, class: classes }, shapes);
}
function chartBar(x, y, width, height, classes) {
  return svg("rect", { x, y, width, height, class: classes });
}
function meter(value, { max = 1, threshold, description } = {}) {
  const extent = max > 0 && isNumber(value) ? clamp(value / max) : 0;
  const shapes = [chartBar(0, 2, 160, 6, "chart-track")];
  if (isNumber(value)) shapes.push(chartBar(0, 2, 160 * extent, 6, "chart-accent"));
  if (max > 0 && isNumber(threshold)) {
    const x = 1 + 158 * clamp(threshold / max);
    shapes.push(svg("line", { x1: x, x2: x, y1: 0, y2: 10, class: "chart-tick" }));
  }
  const result = chart("0 0 160 10", description || (isNumber(value) ? value + " of " + max : "Value unavailable"), shapes, "meter");
  result.setAttribute("preserveAspectRatio", "none");
  return result;
}
const financialFields = [["Documented repairs", "documented_repair_cents"], ["Eligible repair subtotal", "eligible_repair_cents"],
  ["Deductible", "deductible_cents"], ["Estimated net", "estimated_net_after_deductible_cents"]];
function settlementStatement(amounts) {
  return node("table", "settlement", node("tbody", "", financialFields.map(([title, key]) =>
    node("tr", key === "estimated_net_after_deductible_cents" ? "net" : "", [
      node("th", "", title, { scope: "row" }),
      node("td", "", isNumber(amounts[key]) ? money.format(amounts[key] / 100) : "Unavailable"),
    ]))));
}

// Components
const statusTone = {
  covered: "success", valid: "success", low: "success", completed: "success",
  not_covered: "danger", high: "danger", invalid: "danger", failed: "danger", contradiction: "danger",
  human_review: "warning", fraud_review: "warning", elevated: "warning", request_information: "warning",
  partial: "warning", missing: "warning", insufficient: "warning",
};
function statusText(kind, text = label(kind)) {
  return node("span", "status-text tone-" + (statusTone[kind] || "neutral"), text);
}
function chip(text) { return node("span", "chip", text); }
function heading(title, description, actions = []) {
  return node("header", "page-head", [node("div", "", [node("h1", "", title, { tabindex: "-1" }),
    description && node("p", "", description)]), actions.length > 0 && node("div", "actions", actions)]);
}
function panel(title, children, { note, actions, classes = "" } = {}) {
  return node("section", "panel " + classes, [node("header", "panel-head", [
    node("div", "panel-heading", [node("h2", "", title), note && node("p", "", note)]), actions,
  ]), children]);
}
function emptyState(title, text) {
  return node("div", "empty-state", [node("strong", "", title), text && node("p", "", text)]);
}
function notice(text, warning = false) {
  return node("div", "notice " + (warning ? "tone-warning" : "tone-neutral"),
    [icon(warning ? "alert" : "info"), node("div", "", text)], { role: warning ? "alert" : "status" });
}
function toast(message, kind = "info") {
  const element = node("div", "toast tone-" + (kind === "info" ? "neutral" : kind), [
    icon(kind === "success" ? "check" : kind === "warning" ? "alert" : "info"), node("span", "", message),
  ]);
  element.append(button(icon("x"), "icon-button", () => element.remove(), { "aria-label": "Dismiss message" }));
  document.querySelector("#toasts").append(element);
  setTimeout(() => element.remove(), 5200);
}
function formatValue(value) {
  if (value == null || value === "") return "Unavailable";
  if (Array.isArray(value) && value.every(item => item == null || typeof item !== "object")) return value.map(formatValue).join(", ") || "None";
  if (typeof value === "object") return node("ul", "value-list", Object.entries(value).map(([key, item]) =>
    node("li", "", [Array.isArray(value) ? null : node("strong", "", label(key) + " "), formatValue(item)])));
  if (typeof value === "boolean") return value ? "Yes" : "No";
  return String(value);
}
function kv(rows) {
  return node("dl", "kv", rows.map(([key, value]) => node("div", "", [node("dt", "", key),
    node("dd", "", value instanceof Node ? value : formatValue(value))])));
}
function filterTabs(options, selected, callback, accessibleName) {
  const controls = options.map(([key, title]) => button(title, "filter-tab", () => {
    for (const control of controls) control.setAttribute("aria-pressed", String(control.dataset.value === key));
    callback(key);
  }, { "aria-pressed": String(selected === key), "data-value": key }));
  return node("div", "filter-tabs", controls, { role: "group", "aria-label": accessibleName });
}
function table(columns, rows, { className = "", makeRow, caption } = {}) {
  return node("div", "table-scroll", node("table", "data-table " + className, [
    caption && node("caption", "sr-only", caption),
    node("thead", "", node("tr", "", columns.map(column => node("th", "", column.header || column.label || column,
      { scope: "col", "aria-sort": column.sort, "aria-label": column.label, role: "columnheader" })), { role: "row" }), { role: "rowgroup" }),
    node("tbody", "", rows.map((row, index) => {
      const element = node("tr", "", row.map((value, i) => node("td", "", value,
        { "data-column": columns[i].label || columns[i], role: "cell" })), { role: "row" });
      if (makeRow) makeRow(element, index);
      return element;
    }), { role: "rowgroup" }),
  ], { role: "table" }));
}
function modal(classes, title, contentNode, opener) {
  const dialog = node("dialog", classes, [
    node("header", "dialog-head", [node("h2", "drawer-title", title, { id: "dialog-title" }),
      button(icon("x"), "icon-button", () => dialog.close(), { "aria-label": "Close " + title })]), contentNode,
  ], { "aria-labelledby": "dialog-title" });
  dialog.addEventListener("click", event => { if (event.target === dialog) {
    const box = dialog.getBoundingClientRect();
    if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) dialog.close();
  } });
  dialog.addEventListener("keydown", event => {
    if (event.key === "Escape") { event.preventDefault(); dialog.close(); return; }
    if (event.key !== "Tab") return;
    const controls = [...dialog.querySelectorAll("button:not([disabled]),input,a[href],summary,select,textarea,[tabindex='0']")]
      .filter(control => control.tabIndex >= 0 && control.getClientRects().length);
    if (!controls.length) return;
    if (event.shiftKey && document.activeElement === controls[0]) { event.preventDefault(); controls.at(-1).focus(); }
    if (!event.shiftKey && document.activeElement === controls.at(-1)) { event.preventDefault(); controls[0].focus(); }
  });
  dialog.addEventListener("close", () => {
    dialog.remove();
    if (opener?.isConnected) opener.focus({ preventScroll: true });
  }, { once: true });
  document.body.append(dialog);
  dialog.showModal();
  return dialog;
}
function drawer(title, children) {
  return modal("drawer", title, node("div", "drawer-body", children), document.activeElement);
}

function riskMeter(risk) {
  const rank = { low: 1, elevated: 2, high: 3 }[risk];
  const shapes = [0, 1, 2].map(i => chartBar(i * 12, 2, 9, 8, i < rank ? "risk-fill" : "chart-track"));
  const graphic = svg("svg", { viewBox: "0 0 33 12", class: "risk-meter", "aria-hidden": "true" }, shapes);
  return node("span", "risk risk-" + (rank ? risk : "unknown"), [graphic, label(rank ? risk : "unknown")]);
}
function modelPanel(model) {
  const displayStatus = model?.status === "configured" ? "Enabled" :
    model?.configuration === "verification_failed" ? "Bundle verification failed" : "Unavailable";
  return panel("Vehicle damage model", [
    statusText(model?.status === "configured" ? "valid" :
      model?.configuration === "verification_failed" ? "invalid" : "unavailable", displayStatus),
    node("p", "muted", model?.message || "Model capability information is unavailable."),
    model?.revision && kv([["Model", model.model_id], ["Revision", model.revision], ["Device", model.device]]),
  ], { classes: "capability" });
}


// Dashboard and review queue
function figures(values, classes) {
  return node("dl", classes, values.map(([title, value]) => node("div", "", [
    node("dt", "", title), node("dd", "figure", isNumber(value) ? number.format(value) : value),
  ])));
}

const filters = [["all", "All"], ["covered", "Covered"], ["not_covered", "Not covered"],
  ["human_review", "Needs review"], ["processing", "Processing"]];
const riskRanks = { high: 3, elevated: 2, low: 1 };
function compareAttention(a, b) {
  return (riskRanks[b.risk] || 0) - (riskRanks[a.risk] || 0) ||
    (b.incident_date || "").localeCompare(a.incident_date || "") || a.claim_id.localeCompare(b.claim_id);
}
function reviewState(row) {
  if (row.review_outcome) return statusText(row.review_outcome);
  if (row.review_pending) return statusText("human_review", "Awaiting review");
  return node("span", "muted", row.outcome ? "Not required" : "Pending proposal");
}
function claimTable(rows, onSort) {
  const sortKeys = [["claim_id", "Claim"], ["outcome", "Decision"], ["risk", "Fraud risk"], ["route", "Route"], ["review", "Review"]];
  const columns = sortKeys.map(([key, caption]) => ({
    label: caption,
    header: onSort ? button([caption, icon(state.activity.sort === key ? "chevron-down" : "sort")], "sort-control",
      () => onSort(key), { "data-sort": key, "data-direction": state.activity.direction }) : caption,
    sort: onSort ? state.activity.sort === key ? state.activity.direction === 1 ? "ascending" : "descending" : "none" : null,
  }));
  columns.push({ label: "Open", header: node("span", "sr-only", "Open claim") });
  return table(columns, rows.map(row => [
    node("div", "claim-cell", [link(row.claim_id, caseHref(row.id), "claim-link"),
      node("small", "", [row.incident_date, row.fixture ? "Official fixture" : "Test dossier"].filter(Boolean).join(" / "))]),
    statusText(row.outcome || row.phase), riskMeter(row.risk),
    node("span", "muted", row.route ? label(row.route) : "Pending proposal"), reviewState(row),
    node("span", "row-arrow", icon("chevron-right"), { "aria-hidden": "true" }),
  ]), { caption: "Claim activity", className: "mobile-table activity-table", makeRow(element, index) {
    element.classList.add("clickable");
    element.addEventListener("click", event => {
      if (!event.target.closest("a") && !window.getSelection()?.toString()) location.hash = caseHref(rows[index].id);
    });
  } });
}
function activity(rows) {
  const query = node("input", "", null, { type: "search", placeholder: "Find a claim…", "aria-label": "Filter claim activity", value: state.activity.query });
  const filterSlot = node("div", "activity-results");
  const count = node("p", "result-count", "", { "aria-live": "polite" });
  function paint(focusSort) {
    const { filter, query: term, sort, direction } = state.activity;
    const selected = rows.filter(row => {
      const matches = filter === "all" || (filter === "processing" ? pending.has(row.phase) : row.outcome === filter);
      return matches && (row.claim_id + " " + (row.incident_date || "")).toLowerCase().includes(term.trim().toLowerCase());
    });
    const value = row => sort === "risk" ? riskRanks[row.risk] || 0 : sort === "review" ? row.review_outcome || (row.review_pending ? "Awaiting" : "") :
      sort === "date" ? row.incident_date || "" : row[sort] || "";
    selected.sort((a, b) => {
      const first = value(a), second = value(b);
      return (typeof first === "number" ? first - second : String(first).localeCompare(String(second))) * direction ||
        a.claim_id.localeCompare(b.claim_id);
    });
    count.textContent = selected.length + " of " + rows.length + " claims";
    filterSlot.replaceChildren(selected.length ? claimTable(selected, key => {
      state.activity.direction = sort === key ? -direction : 1;
      state.activity.sort = key;
      paint(key);
    }) : emptyState("No matching claims", "Adjust the search or choose a different filter."));
    if (focusSort) filterSlot.querySelector("[data-sort='" + focusSort + "']")?.focus();
  }
  query.addEventListener("input", () => { state.activity.query = query.value; paint(); });
  paint();
  return panel("Claim activity", [
    node("div", "activity-toolbar", [filterTabs(filters, state.activity.filter, key => { state.activity.filter = key; paint(); }, "Filter claims by decision"),
      node("div", "input-icon", [icon("search"), query])]), filterSlot, count,
  ], { classes: "activity-panel" });
}
function decisionBreakdown(rows, decided, verified) {
  const keys = ["covered", "not_covered", "human_review"];
  const segments = keys.map(key => [key, decided.filter(row => row.outcome === key).length]);
  let position = 0;
  const bars = segments.map(([key, count]) => {
    const width = 100 * (ratio(count, decided.length) || 0);
    const bar = chartBar(position, 0, width, 8, "breakdown-" + key);
    position += width;
    return bar;
  });
  return panel("Decision breakdown", [
    decided.length ? [
      svg("svg", { viewBox: "0 0 100 8", preserveAspectRatio: "none", class: "breakdown-bar", "aria-hidden": "true" }, bars),
      node("ul", "legend", segments.map(([key, count]) => node("li", "", [
        statusText(key), node("strong", "", number.format(count)), node("span", "muted", percent(count / decided.length)),
      ]))),
      node("p", "panel-footnote", verified + " of " + decided.length + " proposals passed citation checks."),
    ] : emptyState("No proposals issued"),
    decided.length !== rows.length && node("p", "panel-footnote", (rows.length - decided.length) + " claims without an issued proposal."),
  ]);
}
function dashboard(data) {
  const rows = data.claims;
  const decided = rows.filter(row => row.outcome);
  const auto = decided.filter(row => row.route === "automatic").length;
  const queue = rows.filter(row => row.review_pending).length;
  const verified = decided.filter(row => row.citation === "valid").length;
  return [node("header", "overview-hero", [
    node("div", "hero-copy", [node("h1", "", "Claims overview", { tabindex: "-1" }),
      node("p", "", "Review claim activity or submit an authorized test dossier."),
      link(["New claim", icon("arrow-right")], "#submit", "button hero-action")]),
    figures([["Total claims", rows.length], ["Automatic decisions", auto], ["In review queue", queue]], "hero-figures"),
  ]),
  node("div", "dashboard-grid", [
    activity(rows),
    node("aside", "stack", [decisionBreakdown(rows, decided, verified), modelPanel(data.model)]),
  ])];
}
function reviewQueue(data) {
  const active = data.claims.filter(row => row.review_pending).sort(compareAttention);
  const closed = data.claims.filter(row => row.outcome === "human_review" && !row.review_pending && row.review_outcome).sort(compareAttention);
  const entries = node("div", "queue-entries");
  function show(key) {
    state.review = key;
    const claims = key === "closed" ? closed : active;
    entries.replaceChildren(claims.length ? node("ul", "queue-list", claims.map(row => node("li", "queue-row", [
      node("div", "claim-cell", [
        link(row.claim_id, caseHref(row.id), "claim-link"), node("small", "", row.incident_date || "Incident date unavailable"),
      ]), statusText(row.outcome), riskMeter(row.risk), reviewState(row),
      link(["Open claim", icon("chevron-right")], caseHref(row.id)),
    ]))) : emptyState(key === "closed" ? "No closed reviews" : "Nothing awaiting review",
      key === "closed" ? "Completed reviewer outcomes appear here." : "Claims routed to a reviewer appear here."));
  }
  show(state.review);
  return [heading("Human review queue"),
    node("section", "queue-section", [filterTabs([["awaiting", "Awaiting (" + active.length + ")"], ["closed", "Closed (" + closed.length + ")"]],
      state.review, show, "Review status"), entries])];
}

// Claim submission
function field(title, control, detail) {
  return node("label", "field", [node("span", "field-label", title), control, detail && node("small", "muted", detail)]);
}
function options(values) {
  return values.map(([key, caption]) => node("option", "", caption, { value: key }));
}
function radioCards(name, choices, group, help) {
  return node("fieldset", "radio-fieldset", [node("legend", "", group),
    node("div", "radio-cards", choices.map(([value, title], index) => node("label", "radio-card", [
      node("input", "", null, { type: "radio", name, value, checked: index === 0 ? "" : null }),
      node("span", "", title),
    ]))), help && node("p", "muted", help)]);
}
function counter(control, limit) {
  const value = node("span", "char-count", "0 / " + number.format(limit), { id: control.id + "-count" });
  control.setAttribute("aria-describedby", value.id);
  control.addEventListener("input", () => { value.textContent = number.format(control.value.length) + " / " + number.format(limit); });
  return value;
}
async function toBase64(file) {
  const bytes = new Uint8Array(await file.arrayBuffer());
  const chunks = [];
  for (let i = 0; i < bytes.length; i += 8192) chunks.push(String.fromCharCode(...bytes.subarray(i, i + 8192)));
  return btoa(chunks.join(""));
}

const MIB = 1024 ** 2;
function fileSize(bytes) {
  return bytes >= MIB ? (bytes / MIB).toFixed(1) + " MiB" : number.format(Math.ceil(bytes / 1024)) + " KiB";
}
function attachmentsInput(audioStatus) {
  const audioEnabled = audioStatus === "configured";
  const audioHelp = {
    configured: "Attach a PCM WAV up to 60 seconds to generate a transcript.",
    verification_failed: "The local speech model failed verification. You can attach a PCM WAV for the reviewer to listen to.",
    runtime_unavailable: "The local speech runtime is missing. You can attach a PCM WAV for the reviewer to listen to.",
  }[audioStatus] || "Attach a PCM WAV up to 60 seconds for the reviewer to listen to. Automated transcription is off for this session.";
  const input = node("input", "file-input", null, { type: "file", multiple: true, accept: ".pdf,.txt,.jpg,.jpeg,.png,.wav",
    "aria-describedby": "file-limits file-errors", "aria-label": "Choose attachments" });
  const list = node("ul", "file-list");
  const error = node("ul", "file-error field-error", null, { id: "file-errors", "aria-live": "polite" });
  const limits = node("div", "", null, { id: "file-limits" });
  const zone = node("div", "drop-zone", [icon("upload"), node("strong", "", "Drop files here or choose attachments"),
    node("small", "", "TXT, PDF, JPEG, PNG or PCM WAV · 4 MiB per file"), input]);
  const recording = node("input", "", null, { type: "file", accept: ".wav", hidden: "" });
  recording.addEventListener("change", () => {
    if (recording.files.length) setFiles([...input.files, ...recording.files]);
    recording.value = "";
  });
  const audioInput = node("div", "audio-attachment", [
    node("div", "", [node("strong", "", "Audio statement"),
      statusText(audioEnabled ? "completed" : "unknown", audioEnabled ? "Transcription on" : "Transcription off"),
      node("p", "muted", audioHelp)]),
    button("Choose recording", "button small", () => recording.click()), recording,
  ]);
  function setFiles(files) {
    const transfer = new DataTransfer();
    files.forEach(file => transfer.items.add(file));
    input.files = transfer.files;
    update();
  }
  function fileProblem(file, files) {
    const name = file.name;
    if (!/\.(pdf|txt|jpe?g|png|wav)$/i.test(name)) return name + " has an unsupported format.";
    if (!/^[a-z0-9][a-z0-9_. -]{0,99}\.(pdf|txt|jpe?g|png|wav)$/i.test(name) ||
        name.includes("..") || /^(con|prn|aux|nul|com[1-9]|lpt[1-9])$/i.test(name.split(".")[0].trim())) {
      return name + " needs a supported local filename.";
    }
    if (files.filter(item => item.name.toLowerCase() === name.toLowerCase()).length > 1) return name + " is duplicated.";
    if (file.size === 0) return name + " is empty.";
    if (file.size > 4 * MIB) return name + " exceeds 4 MiB.";
    return "";
  }
  function update() {
    const files = [...input.files];
    const size = files.reduce((sum, file) => sum + file.size, 0);
    const problems = files.map(file => fileProblem(file, files));
    const errors = [files.length > 6 && "Choose up to 6 files.", size > 10 * MIB && "The combined size exceeds 10 MiB.", ...problems]
      .filter(Boolean);
    list.replaceChildren(...files.map((file, index) => node("li", "file-chip", [
      icon(/\.(png|jpe?g)$/i.test(file.name) ? "image" : "file"), node("span", "file-name", file.name),
      node("small", problems[index] ? "field-error" : "muted",
        problems[index] ? "Rejected" : fileSize(file.size) + " / Ready"), button("Remove", "text-button", () => {
        setFiles(files.filter((_, current) => current !== index));
        (list.querySelectorAll("button")[Math.min(index, files.length - 2)] || input).focus();
      }, { "aria-label": "Remove " + file.name }),
    ])));
    error.replaceChildren(...errors.map(message => node("li", "", message)));
    input.setCustomValidity(errors[0] || "");
    if (errors.length) input.setAttribute("aria-invalid", "true"); else input.removeAttribute("aria-invalid");
    limits.className = "attachment-limits";
    limits.replaceChildren(node("span", files.length > 6 ? "over-limit" : "", files.length + " of 6 files"),
      ", ", node("span", size > 10 * MIB ? "over-limit" : "", (size / MIB).toFixed(1) + " of 10 MiB"));
  }
  input.addEventListener("change", update);
  zone.addEventListener("dragover", event => { event.preventDefault(); zone.classList.add("is-drag"); });
  zone.addEventListener("dragleave", event => { if (!zone.contains(event.relatedTarget)) zone.classList.remove("is-drag"); });
  zone.addEventListener("drop", event => {
    event.preventDefault();
    zone.classList.remove("is-drag");
    setFiles([...input.files, ...event.dataTransfer.files]);
  });
  update();
  return { input, view: node("div", "attachment-controls", [zone, audioInput, limits, list, error]) };
}
function fieldValidation(form) {
  form.addEventListener("invalid", event => {
    const target = event.target;
    const help = target.id && form.querySelector("[data-error-for='" + target.id + "']");
    if (help) { help.textContent = target.validationMessage; target.setAttribute("aria-invalid", "true"); }
  }, true);
  for (const type of ["change", "input"]) form.addEventListener(type, event => {
    const target = event.target;
    const help = target.id && form.querySelector("[data-error-for='" + target.id + "']");
    if (help) { help.textContent = ""; target.removeAttribute("aria-invalid"); }
  });
}
function fieldError(id) {
  return node("small", "field-error", "", { "data-error-for": id, id: id + "-error", "aria-live": "polite" });
}
function formSection(title, children) {
  return node("section", "form-section", [title && node("h3", "", title), children]);
}
function submission() {
  const date = node("input", "", null, { id: "incident-date", type: "date", required: true, "aria-describedby": "incident-date-error" });
  const incident = radioCards("incident-type", [["collision", "Collision"], ["mechanical_failure", "Mechanical failure"],
    ["other", "Other / uncertain"]], "Incident type");
  const description = node("textarea", "", null, { id: "incident-description", required: true, maxlength: 2000,
    placeholder: "Describe what happened and identify the affected parts." });
  const descriptionCount = counter(description, 2000);
  description.setAttribute("aria-describedby", "incident-description-count incident-description-error");
  const amount = node("input", "", null, { id: "declared-amount", type: "number", min: 0, max: "999999999.99", step: "0.01",
    inputmode: "decimal", placeholder: "0.00", "aria-describedby": "declared-amount-error" });
  const files = attachmentsInput(state.info.audio_status || (state.info.audio_model ? "configured" : "not_configured"));
  const consent = node("input", "", null, { id: "authorized", type: "checkbox", required: true, "aria-describedby": "authorized-error" });
  const status = node("div", "submit-status", "", { "aria-live": "polite" });
  const save = node("button", "button primary", ["Validate and process", icon("chevron-right")], { type: "submit" });
  const form = node("form", "dossier-form", [
    formSection(null, [field("Incident date", date), fieldError("incident-date"), incident]),
    formSection(null, [field("Incident description", description), descriptionCount, fieldError("incident-description")]),
    formSection(null, [field("Declared estimate (optional)", node("div", "currency-field", [node("span", "", "EUR"), amount])),
      fieldError("declared-amount")]),
    formSection("Attachments", files.view),
    formSection(null, [node("label", "consent", [consent, "I confirm that this dossier contains only authorized synthetic or test data."]),
      fieldError("authorized")]),
    node("div", "form-actions", [status, save]),
  ]);
  fieldValidation(form);
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (save.disabled || !form.reportValidity()) return;
    save.disabled = true;
    save.replaceChildren(icon("clock"), "Submitting…");
    status.textContent = "Reading and validating attachments.";
    try {
      const attachments = await Promise.all([...files.input.files].map(async file => ({ name: file.name, data: await toBase64(file) })));
      const result = await request("/api/claims", { authorized_test_data: consent.checked, files: attachments,
        claim: { incident: { date: date.value, type: form.elements["incident-type"].value, description: description.value },
          estimated_amount_eur: amount.value === "" ? null : Number(amount.value) } });
      toast("Dossier submitted for processing.", "success");
      location.hash = caseHref(result.id);
      refreshDashboard().catch(() => {});
    } catch (error) { status.replaceChildren(notice(error.message, true)); }
    finally { save.disabled = false; save.replaceChildren("Validate and process", icon("chevron-right")); }
  });
  const policy = state.info.demo_policy;
  return [heading("Submit a claim"),
  node("div", "form-grid", [
    panel("Claim details", form, { classes: "form-panel" }),
    node("aside", "stack", [panel("Fictional demo policy (EUR)", [
      node("strong", "policy-id", policy.policy_id),
      kv([["Currency", policy.currency || "EUR"], ["Coverage", policy.coverage.map(label).join(", ")], ["Effective from", policy.effective_from],
        ["Effective to", policy.effective_to], ["Deductible", money.format(policy.deductible_eur)]]),
    ], { classes: "policy-ticket" }), modelPanel(state.dashboard.model)]),
  ])];
}


// Dossier evidence and sources
function references(ids, openEvidence) {
  if (!ids?.length) return null;
  return node("div", "references", ids.map(id => {
    return [button([icon("link"), "Inspect evidence"], "proof-ref",
      () => openEvidence(id))];
  }));
}
function evidenceDetails(row) {
  const confidenceDescription = label(row.confidence_basis) + " confidence " + percent(row.confidence);
  return node("div", "evidence-detail", [
    row.claim && node("p", "evidence-statement", row.claim),
    kv([["Evidence ID", node("code", "", row.evidence_id)], ["Source reference", node("code", "", available(row.source_ref))],
      ["Producer", label(row.producer)], ["Attachment SHA-256", row.attachment_sha256],
      ["Method", label(row.extraction_method)], ["Confidence basis", label(row.confidence_basis)],
      ["Confidence", node("div", "confidence", [node("strong", "", percent(row.confidence)),
        meter(row.confidence, { description: confidenceDescription })])]]),
    Object.keys(row.attributes || {}).length ? node("section", "evidence-fields", [
      node("h3", "", "Structured attributes"), kv(Object.entries(row.attributes).map(([key, value]) => [label(key), value])),
      node("details", "raw-json", [node("summary", "", "View raw evidence JSON"),
        node("pre", "pre", JSON.stringify(row, null, 2))]),
    ]) : emptyState("No structured attributes"),
  ]);
}
function evidenceList(evidence, openEvidence, sourceLabel) {
  const kinds = [...new Set(evidence.map(row => row.source_type))];
  const search = node("input", "", null, { type: "search", "aria-label": "Search evidence", placeholder: "Search IDs, facts or sources…" });
  const results = node("div", "evidence-results");
  const response = node("p", "result-count", "", { "aria-live": "polite" });
  const index = evidence.map(row => [row, [row.evidence_id, row.claim, row.source_ref, row.extraction_method,
    JSON.stringify(row.attributes || {})].join(" ").toLowerCase()]);
  let source = "all";
  function update() {
    const filtered = index.filter(([row, text]) => (source === "all" || row.source_type === source) &&
      text.includes(search.value.trim().toLowerCase())).map(([row]) => row);
    response.textContent = filtered.length + " of " + evidence.length + " observations";
    results.replaceChildren(...(filtered.length ? kinds.filter(kind => filtered.some(row => row.source_type === kind))
      .map(kind => node("section", "evidence-group", [node("h3", "", [icon(kind === "image" ? "image" : "file"), label(kind)]),
        filtered.filter(row => row.source_type === kind).map(row => node("details", "evidence-entry", [
          node("summary", "", [icon("chevron-right"), node("span", "evidence-summary", [
            node("strong", "", evidenceStatement(row)), node("small", "", sourceLabel(row)),
          ])]),
          button([icon("eye"), "Inspect source and evidence"], "button small", () => openEvidence(row.evidence_id)),
        ], { id: row.evidence_id }))])) : [emptyState("No matching evidence", evidence.length ? "Try a different source filter or search." : "No evidence was recorded for this dossier.")]));
  }
  search.addEventListener("input", update);
  update();
  return panel("EvidenceStore", [
    node("div", "activity-toolbar", [
      filterTabs([["all", "All sources"], ...kinds.map(kind => [kind, label(kind)])], source, kind => { source = kind; update(); }, "Evidence source"),
      node("div", "input-icon", [icon("search"), search]),
    ]), response, results,
  ]);
}
function citationStrip(decision, store, openEvidence) {
  if (!store) return notice("The validated EvidenceStore is unavailable for a client-side citation cross-check.", true);
  const refs = new Set([
    ...(decision.reasons || []).flatMap(reason => reason.evidence_ids || []),
    ...(decision.applicable_clauses || []).map(clause => clause.evidence_id),
    ...(decision.fraud?.signal_details || []).flatMap(signal => signal.evidence_ids || []),
  ].filter(id => typeof id === "string"));
  const evidenceIds = new Set((store.evidences || []).map(row => row.evidence_id));
  const missing = [...refs].filter(id => !evidenceIds.has(id));
  const resolved = refs.size - missing.length;
  return node("section", "citation-strip " + (missing.length ? "tone-warning" : ""), [
    node("span", "trace-icon", icon(missing.length ? "alert" : "shield")),
    node("div", "", [node("strong", "", refs.size ? refs.size + " citations · " + resolved + " resolve to the EvidenceStore" : "No citations recorded"),
      node("small", "", "Client-side cross-check of unique evidence IDs across reasons, clauses, and fraud signals."),
      missing.length > 0 && node("p", "", missing.length + " referenced " + (missing.length === 1 ? "ID is" : "IDs are") + " missing from the loaded EvidenceStore."),
      references(missing, openEvidence)]),
  ], { role: missing.length ? "alert" : "status" });
}
function decisionDetails(decision, byId, sourceReferences, financial, findings) {
  const reasons = decision.reasons || [];
  const clauses = decision.applicable_clauses || [];
  return node("div", "stack", [
    financial,
    findings,
    panel("Decision reasoning", reasons.length ? node("ol", "reason-chain", reasons.map((reason, i) => node("li", "", [
      node("span", "reason-number", String(i + 1) + ".", { "aria-hidden": "true" }),
      node("div", "", [node("p", "", reason.explanation), sourceReferences(reason.evidence_ids)]),
    ]))) : emptyState("No reasoning was recorded")),
    panel("Applicable policy clauses", clauses.length ? node("div", "clause-list", clauses.map(clause => {
      const row = byId.get(clause.evidence_id);
      return node("details", "clause " + (clause.used_in_decision ? "is-cited" : ""), [
        node("summary", "", [icon("chevron-right"), node("code", "", clause.clause_id),
          node("strong", "", row?.attributes?.clause_title || label(clause.topic)),
          clause.used_in_decision && statusText("valid", "Cited in decision")]),
        node("div", "clause-body", [node("p", "", row?.attributes?.clause_text || "Source text unavailable."),
          sourceReferences([clause.evidence_id]),
          node("details", "technical-details", [node("summary", "", "Technical details"),
            kv([["Policy version", clause.policy_version], ["Source location", clause.source_ref]])])]),
      ], { open: clause.used_in_decision ? "" : null });
    })) : emptyState("No applicable clause was established")),
  ]);
}
function fraudPanel(fraud, sourceReferences) {
  const hasScore = isNumber(fraud?.decision_risk_score);
  const missingQuoteChecks = ["amount", "chronology"].some(key => fraud?.unassessed_dimensions?.includes(key));
  const signalText = {
    amount_discrepancy: "The quoted and declared amounts differ.",
    estimate_precedes_incident: "The estimate is dated before the reported incident.",
    declared_before_incident: "The form date comes before the reported incident.",
    damage_zone_conflict: "The sources identify different areas of damage.",
    event_narrative_conflict: "The incident type and claimant statement disagree.",
    potential_document_reuse: "Separate evidence supports possible reuse of a relevant document.",
  };
  return panel("Fraud assessment", fraud ? [
    node("div", "fraud-heading", [statusText(fraud.risk_level, label(fraud.risk_level) + " risk"),
      node("small", "muted", label(fraud.assessment_status))]),
    node("div", "risk-score", [
      node("div", "signal-labels", [node("span", "", "Risk score"), hasScore && node("span", "", "Review threshold " + percent(fraud.review_threshold))]),
      node("strong", "figure", hasScore ? percent(fraud.decision_risk_score) : "Unknown"),
      hasScore && meter(fraud.decision_risk_score, { threshold: fraud.review_threshold,
        description: "Risk score " + percent(fraud.decision_risk_score) + ". Review threshold " + percent(fraud.review_threshold) }),
      hasScore ? node("div", "signal-labels", [node("span", "", "0%"), node("span", "", "100%")]) :
        node("p", "muted", missingQuoteChecks ? "A dated estimate linked to the reported damage is needed to assess amounts and chronology." :
          "The available evidence does not establish a risk score."),
    ]),
    node("p", "panel-footnote", "Rule-based indicators, not a calibrated probability."),
    fraud.signal_details?.length ? node("div", "fraud-signals", [node("h3", "", "Why this was flagged"),
      fraud.signal_details.map(signal => node("div", "signal", [
        node("strong", "", signalText[signal.code] || label(signal.code)),
        node("small", "signal-code", label(signal.code)),
        node("div", "signal-labels", [node("span", "", "Weight " + percent(signal.weight)),
          node("span", "", "Contribution " + percent(signal.contribution))]),
        meter(signal.contribution, { threshold: signal.weight,
          description: "Contribution " + percent(signal.contribution) + ". Weight " + percent(signal.weight) }),
        sourceReferences(signal.evidence_ids),
      ])),
    ]) : hasScore && node("p", "panel-footnote", "No fraud indicators were flagged in the completed checks."),
    fraud.unassessed_dimensions?.length > 0 && node("details", "technical-details", [
      node("summary", "", "Unassessed dimensions"),
      node("p", "", fraud.unassessed_dimensions.map(label).join(", ")),
    ]),
  ] : emptyState("No verified assessment"), { classes: "fraud-panel" });
}
function pipelinePanel(stages, record) {
  const trace = record.data?.telemetry;
  const classification = record.data?.domain_classification;
  const advisor = record.data?.advisor;
  return panel("Observability", [
    classification && kv([["Declared domain", label(classification.declared)], ["Suggested domain", label(classification.predicted)],
      ["Classification", label(classification.status)]]),
    advisor && kv([["Advisor", label(advisor.status)], ["Advisor time", duration(advisor.seconds)], ["Attempts", advisor.attempts]]),
    trace && kv([["Run ID", node("code", "", trace.run_id)], ["Intake", duration(trace.intake_seconds)],
      ["Analysis", duration(trace.analysis_seconds)], ["Decision", duration(trace.decision_seconds)],
      ["Citation validation", label(trace.citation_validation)], ["Valid references", trace.valid_reference_count],
      ["Missing references", trace.missing_reference_count], ["Fallback", trace.fallback],
      ["Compute estimate", isNumber(trace.compute_cost_eur) ? "€" + trace.compute_cost_eur.toFixed(8) : null]]),
    stages.length ? node("ol", "timeline", stages.map(stage => node("li", "", [
      node("span", "timeline-icon " + (stage.status === "completed" ? "tone-success" : "tone-neutral"),
        icon(stage.specialist === "image" ? "image" : "file")),
      node("div", "", [node("div", "timeline-heading", [node("strong", "", label(stage.specialist)), statusText(stage.status)]),
        stage.issues?.length > 0 && node("ul", "stage-issues", stage.issues.map(issue => node("li", "", issue.message || label(issue.code))))]),
      trace && node("small", "muted", duration(trace.stages.find(item => item.stage === stage.specialist)?.seconds) + " / " + stage.evidence_count + " evidence"),
    ]))) : emptyState("No specialist stages available"),
    node("p", "panel-footnote", (record.fixture ? "Fixture batch" : "Dossier") + " elapsed time · " + duration(record.seconds)),
  ]);
}

function sourceLabels(sources) {
  const isQuote = source => source.role === "document" && /estimate|devis|quote/i.test(source.name);
  const multipleQuotes = sources.filter(isQuote).length > 1;
  let photos = 0, illustrations = 0, documents = 0, quotes = 0;
  return sources.map(source => {
    if (source.media_type === "image/svg+xml") return "Synthetic illustration " + (++illustrations);
    if (source.role === "image") return "Photo " + (++photos);
    if (isQuote(source)) return "Repair estimate" + (multipleQuotes ? " " + (++quotes) : "");
    return "Document " + (++documents);
  });
}
function sourceIndex(row, sources) {
  return sources.findIndex(source => row.source_ref === source.locator || row.source_ref?.startsWith(source.locator + "#"));
}
function componentWording(text) {
  const translated = text.replace(/\b(porti[eè]re|aile) (avant|arri[eè]re) (gauche|droit[e]?)\b/gi,
    (_, part, position, side) => (side.toLowerCase() === "gauche" ? "left" : "right") + " " +
      (position.toLowerCase() === "avant" ? "front" : "rear") + " " +
      (part.toLowerCase() === "aile" ? "fender" : "door"));
  return translated === text ? text : translated.replace(/\bet\b/g, "and");
}
function evidenceStatement(row) {
  const attrs = row.attributes || {};
  if (attrs.incident_description) return "The claimant reported: “" + attrs.incident_description + "”";
  if (row.extraction_method === "whisper_segment") return (attrs.uncertain ? "Uncertain transcription: “" : "Transcribed statement: “") + attrs.text + "”";
  if (attrs.damage_label) return "The model marked a possible " + label(attrs.damage_label).toLowerCase() + ".";
  if (attrs.svg_caption) return "The supplied synthetic illustration marks: " +
    componentWording(attrs.svg_caption.replace(/^zone a analyser\s*:\s*/i, "")) + ".";
  if (attrs.svg_description) return "The synthetic illustration description reads: “" + componentWording(attrs.svg_description) + "”";
  if (attrs.repair_scope) return "The quote lists this repair scope: " + componentWording(attrs.repair_scope) + ".";
  if (attrs.repair_item) return "Priced line: “" + attrs.repair_item.replace(" | ", " / ") + "”.";
  if (attrs.repair_total_eur != null) return "The quoted total is " + money.format(Number(attrs.repair_total_eur)) + ".";
  if (attrs.estimate_date) return "The estimate is dated " + attrs.estimate_date + ".";
  if (attrs.clause_text) return attrs.clause_text;
  if (attrs.policy_field && attrs.policy_value != null) {
    const value = Array.isArray(attrs.policy_value) ? attrs.policy_value.map(label).join(", ") : attrs.policy_value;
    return label(attrs.policy_field) + ": " + (attrs.policy_field === "deductible_eur" ? money.format(Number(value)) : value) + ".";
  }
  const fields = [["incident_date", "Reported incident date"], ["incident_type", "Reported incident type"],
    ["declared_amount_eur", "Declared amount in EUR"]];
  const field = fields.find(([key]) => attrs[key] != null);
  if (field) return field[1] + ": " + attrs[field[0]] + ".";
  return row.claim || label(Object.keys(attrs)[0] || row.source_type);
}

function photoResult(source, record, evidence, stages) {
  if (source.media_type === "image/svg+xml") return { caption: inferenceStatus(null, source.media_type), predictions: [] };
  const stage = stages.find(item => item.specialist === "image");
  const run = stage?.inferences?.find(item => item.source_ref === source.locator)?.outcome;
  const previous = record.data?.damage_model?.manifest_sha256 || null;
  const current = state.info.damage_model?.manifest_sha256 || null;
  if (run?.model_id && (!current || previous !== current || run.model_id !== state.info.damage_model?.model_id ||
      run.revision !== state.info.damage_model?.revision)) {
    return { caption: "Historical inference. Model suggestions are hidden. The original is still available.", predictions: [] };
  }
  const candidates = run?.status === "completed" && run.detection_count > 0 ? evidence.filter(row =>
    row.extraction_method === "vehicle_detector" && row.source_ref?.startsWith(source.locator + "#")) : [];
  const digest = record.data?.claim?.attachments?.[record.sources?.indexOf(source)]?.sha256;
  const firstGeometry = candidates[0]?.attributes;
  const predictions = candidates.filter(row => {
    const attrs = row.attributes || {};
    return digest && row.attachment_sha256 === digest && attrs.model_id === run.model_id && attrs.model_revision === run.revision &&
      Array.isArray(attrs.box_xyxy) && isNumber(attrs.image_width) && isNumber(attrs.image_height) &&
      attrs.image_width === firstGeometry?.image_width && attrs.image_height === firstGeometry?.image_height;
  });
  if (run?.status === "completed" && run.detection_count !== predictions.length) {
    return { caption: "Model suggestions could not be verified against this original.", predictions: [] };
  }
  const issue = stage?.issues?.find(item => item.field === source.locator || item.field?.startsWith(source.locator + "#"));
  return { caption: run ? inferenceStatus(run, source.media_type) :
    issue?.message || (stage?.status === "failed" ? "Image processing failed." : inferenceStatus(null, source.media_type)), predictions };
}

function inferenceStatus(run, media) {
  if (media === "image/svg+xml") return "Synthetic illustration. No computer vision inference.";
  if (!run) return "No inference result is available for this image.";
  if (run.status === "completed" && run.detection_count === 0) return "The model did not flag damage in this photo. Damage may still be present.";
  if (run.status === "completed") return run.detection_count + " model " +
    (run.detection_count === 1 ? "suggestion" : "suggestions") + " · Model revision " + run.revision;
  if (run.status === "unavailable") return "The damage model was unavailable for this photo.";
  if (run.status === "input_rejected") return "The image could not be processed safely.";
  if (run.status === "worker_timeout") return "Image analysis reached its time limit.";
  if (run.status === "inference_failed" || run.status === "extraction_failed" || run.status === "worker_resource_or_crash") {
    return "Photo analysis failed.";
  }
  if (run.status === "invalid_output") return "The model returned an invalid result.";
  return label(run.status) + (run.model_id ? " · " + run.model_id : "");
}
function imageView(source, predictions, openEvidence) {
  const image = node("img", "", null, { src: source.url, alt: "Source image " + source.name, loading: "lazy", decoding: "async" });
  const attrs = predictions[0]?.attributes;
  const canvas = attrs && node("canvas", "", null, { width: attrs.image_width, height: attrs.image_height, "aria-hidden": "true" });
  const frame = node("div", "image-frame", [image, canvas]);
  const viewport = node("div", "image-viewport", frame);
  let zoom = 1;
  let overlay = false;
  let highlighted = -1;
  function paint() {
    if (!canvas) return;
    canvas.hidden = !overlay;
    const ctx = canvas.getContext("2d");
    if (!ctx) { canvas.hidden = true; return; }
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    if (!overlay) return;
    predictions.forEach((row, index) => {
      const [x1, y1, x2, y2] = row.attributes.box_xyxy;
      const active = index === highlighted;
      ctx.lineWidth = Math.max(active ? 4 : 2, attrs.image_width / (active ? 115 : 200));
      ctx.strokeStyle = active ? "#fff0a0" : "#43e6b6";
      ctx.fillStyle = active ? "#ffd66075" : "#18b78e42";
      ctx.setLineDash(highlighted !== -1 && !active ? [8, 6] : []);
      const polygon = row.attributes.polygon_xy;
      if (polygon?.length) {
        ctx.beginPath();
        ctx.moveTo(...polygon[0]);
        polygon.slice(1).forEach(point => ctx.lineTo(...point));
        ctx.closePath();
        ctx.fill();
        ctx.stroke();
      }
      ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);
      ctx.setLineDash([]);
      ctx.font = Math.max(14, attrs.image_width / 60) + "px system-ui";
      const id = String(index + 1);
      const y = Math.max(22, y1);
      const w = ctx.measureText(id).width + 12;
      ctx.fillStyle = "#0A1033";
      ctx.fillRect(x1, y - 22, w, 22);
      ctx.fillStyle = "#ffffff";
      ctx.fillText(id, x1 + 6, y - 6);
    });
  }
  if (canvas) canvas.hidden = true;
  image.addEventListener("load", () => {
    if (canvas && (image.naturalWidth !== canvas.width || image.naturalHeight !== canvas.height)) {
      canvas.remove();
      toggle.remove();
      detections?.remove();
      overlayNotice.replaceChildren(notice("Model suggestions cannot be aligned to this original.", true));
      return;
    }
    if (toggle) toggle.disabled = false;
    paint();
  });
  image.addEventListener("error", () => {
    viewport.replaceChildren(notice("The original image could not be loaded.", true));
    toggle?.remove();
    detections?.remove();
  });
  const zoomLabel = node("span", "zoom-value", "100%", { "aria-live": "polite" });
  function scale(value) {
    zoom = Math.min(3, Math.max(1, value));
    frame.style.setProperty("--zoom", zoom * 100 + "%");
    viewport.classList.toggle("zoomed", zoom !== 1);
    zoomLabel.textContent = percent(zoom);
  }
  const toggle = canvas && button([icon("eye"), "Show model suggestions"], "button small",
    event => {
      overlay = !overlay;
      event.currentTarget.setAttribute("aria-pressed", String(overlay));
      event.currentTarget.replaceChildren(icon("eye"), overlay ? "Hide model suggestions" : "Show model suggestions");
      paint();
    }, { "aria-pressed": "false", disabled: true });
  const overlayNotice = node("div");
  const detections = predictions.length ? node("div", "detections", [
    node("h3", "", "Model suggestions"),
    node("p", "muted", "Suggestions do not establish when or how damage occurred."),
    table(["Box", "Possible damage", "Model score", "Evidence"], predictions.map((row, i) => [
      node("span", "box-label", i + 1), label(row.attributes.damage_label), percent(row.confidence),
      button([icon("link"), "Inspect evidence"], "button small", () => openEvidence(row.evidence_id),
        { "aria-label": "Inspect detection evidence " + row.evidence_id }),
    ]), { className: "mobile-table", makeRow(element, index) {
      for (const event of ["pointerenter", "focusin"]) element.addEventListener(event, () => { highlighted = index; paint(); });
      for (const event of ["pointerleave", "focusout"]) element.addEventListener(event, () => { highlighted = -1; paint(); });
    } }),
  ]) : null;
  return node("div", "source-image", [
    node("div", "image-controls", [
      button(icon("minus"), "icon-button", () => scale(zoom - .25), { "aria-label": "Zoom out" }), zoomLabel,
      button(icon("plus"), "icon-button", () => scale(zoom + .25), { "aria-label": "Zoom in" }),
      button("Fit", "button small", () => scale(1)), toggle,
    ]), viewport, overlayNotice,
    detections,
  ]);
}
function originalForm(form) {
  if (!form) return emptyState("Original form unavailable");
  const incident = form.incident || {};
  const amount = form.estimated_amount_eur ?? incident.estimated_amount_eur;
  const fields = [["Claim", form.claim_id], ["Incident date", incident.date], ["Reported incident type", label(incident.type)],
    ["Claimant’s statement", incident.description], ["Reported location", incident.location], ["Submitted at", form.declared_at],
    ["Declared estimate", isNumber(amount) ? money.format(amount) : amount], ["Stated policy", form.policy_id ?? form.policy?.policy_id]];
  return node("div", "", [kv(fields.filter(([, value]) => value != null)),
    node("details", "technical-details", [node("summary", "", "Technical details"),
      node("pre", "pre", JSON.stringify(form, null, 2))])]);
}
function sourcesView(record, evidence, stages, openEvidence, labels) {
  const viewer = node("div", "source-viewer");
  const download = node("div", "source-actions");
  const sources = record.sources || [];
  const selector = node("select", "", options([["form", "Original claim form"], ...sources.map((source, index) =>
    [String(index), labels[index] + " · " + source.name])]),
    { "aria-label": "Choose original source" });
  function show(location = "") {
    viewer.replaceChildren(); download.replaceChildren();
    if (selector.value === "form") {
      viewer.append(originalForm(record.form));
      return;
    }
    const source = sources[Number(selector.value)];
    const records = evidence.filter(row => row.source_ref?.startsWith(source.locator + "#"));
    download.append(link([icon("download"), "Download original"], source.url + "?download=1", "button small"));
    if (source.role === "image") {
      const result = photoResult(source, record, evidence, stages);
      viewer.append(notice(result.caption), imageView(source, result.predictions, openEvidence));
    } else if (source.role === "audio") {
      const audio = node("audio", "", null, { controls: "", preload: "metadata", src: source.url, "aria-label": "Play original recording" });
      const stage = stages.find(item => item.specialist === "audio");
      if (stage) for (const issue of stage.issues || []) {
        if (issue.field === source.locator || issue.field?.startsWith(source.locator + "#")) viewer.append(notice(issue.message, true));
      }
      if (location.startsWith("ms=")) audio.addEventListener("loadedmetadata", () => {
        const start = Number(location.slice(3).split("-")[0]) / 1000;
        if (Number.isFinite(start) && start >= 0 && start < audio.duration) audio.currentTime = start;
      }, { once: true });
      viewer.append(audio, node("p", "muted", "A transcription is a version of the claimant’s statement."));
      for (const row of records) {
        const attrs = row.attributes;
        const time = (attrs.start_ms / 1000).toFixed(2) + "–" + (attrs.end_ms / 1000).toFixed(2) + " s";
        viewer.append(node("section", "extracted-row", [node("strong", "", time + " · " + attrs.language),
          node("p", "", evidenceStatement(row)), references([row.evidence_id], openEvidence)]));
      }
    } else if (source.media_type === "text/plain") {
      const text = node("pre", "pre", "Loading document…");
      viewer.append(text);
      fetch(source.url).then(response => {
        if (!response.ok) throw new Error("The original could not be safely verified.");
        return response.text();
      }).then(value => {
        const preview = value.slice(0, 20000);
        const lines = preview.split(/\r?\n/);
        const line = Number(location.match(/^line=(\d+)$/)?.[1]);
        if (line >= 1 && line <= lines.length) {
          const target = node("mark", "source-target", lines[line - 1]);
          text.replaceChildren(lines.slice(0, line - 1).join("\n"), line === 1 ? "" : "\n", target, "\n", lines.slice(line).join("\n"));
          target.scrollIntoView({ block: "nearest" });
        } else {
          text.textContent = preview;
        }
        if (value.length > 20000) text.append("\nPreview truncated. Download to inspect the complete source.");
      })
        .catch(error => { text.textContent = error.message; });
    } else {
      const page = location.match(/^page=(\d+)/)?.[1];
      viewer.append(node("iframe", "pdf", null, { src: source.url + (page ? "#page=" + page : ""),
        sandbox: "", title: "PDF preview " + source.name, loading: "lazy" }));
      viewer.append(node("p", "muted", "If your browser blocks the PDF preview, download the original or inspect the extracted fields below."));
    }
    if (source.role === "document" && records.length) viewer.append(node("section", "extracted-fields", [
      node("h3", "", "Extracted fields"),
      ...records.map(row => node("div", "extracted-row", [node("p", "", evidenceStatement(row)),
        references([row.evidence_id], openEvidence)])),
    ]));
  }
  selector.addEventListener("change", () => show());
  show();
  return { panel: panel("Original sources", [node("div", "source-toolbar", [selector, download]), viewer, stages
    .flatMap(stage => stage.issues || []).filter(issue => /attachment|decode|format/i.test(issue.code || ""))
    .map(issue => notice(issue.message || label(issue.code), true))]),
  select(index, location) { selector.value = index; show(location); selector.focus(); } };
}

function sourceCards(rows, sourceLabel, inspect) {
  return node("div", "source-cards", rows.map(row => node("section", "source-card", [
    node("strong", "", sourceLabel(row)),
    node("p", "", evidenceStatement(row)),
    button([icon("eye"), "Open source"], "button small", () => inspect(row), { "aria-label": "Open " + sourceLabel(row) }),
  ])));
}

function claimRecordings(sources, evidence, openSource) {
  const recordings = sources.flatMap((source, index) => {
    if (source.role !== "audio") return [];
    const segments = evidence.filter(row => row.source_ref?.startsWith(source.locator + "#ms="));
    return [node("section", "source-card", [
      node("strong", "", source.name),
      node("span", "muted", segments.length ? "Transcript available" : "Original recording available"),
      button(segments.length ? "Listen and view transcript" : "Listen to original", "button small", () => openSource(index)),
    ])];
  });
  return recordings.length ? panel("Audio statements", node("div", "source-cards", recordings)) : null;
}

function claimPhotos(record, evidence, stages, labels, openSource) {
  const photos = (record.sources || []).map((source, index) => ({ source, index }))
    .filter(({ source }) => source.role === "image");
  const buttons = photos.map(({ source, index }, item) => {
    const title = labels[index];
    const image = node("img", "", null, { src: source.url, alt: "", loading: "lazy", decoding: "async" });
    const caption = node("small", "", photoResult(source, record, evidence, stages).caption);
    const preview = node("span", "photo-thumbnail", image);
    image.addEventListener("error", () => {
      preview.replaceChildren(icon("image"));
      caption.textContent += " The original could not be opened.";
    });
    const control = button([preview, node("strong", "", title), caption], "photo-button",
      () => openSource(String(index)), { "aria-label": "Open " + title });
    control.addEventListener("keydown", event => {
      const next = { ArrowLeft: item - 1, ArrowRight: item + 1, Home: 0, End: photos.length - 1 }[event.key];
      if (next != null && buttons[next]) { event.preventDefault(); buttons[next].focus(); }
    });
    return control;
  });
  return panel("Photos and illustrations", photos.length ? [
    node("div", "photo-gallery", buttons),
    node("p", "panel-footnote", "An attachment alone does not establish its date, cause or authenticity."),
  ] : node("p", "muted", "No accepted photos or illustrations are attached to this dossier."));
}

function findingsPanel(decision, analysis, rowsFor, sourceLabel, inspect) {
  const findings = [...(analysis?.decision_context?.consistency?.findings || []), ...(decision.unresolved_issues || [])];
  const seen = new Set();
  const unresolved = findings.filter(item => ["contradiction", "uncertain", "missing"].includes(item.kind));
  const unique = unresolved.filter(item => {
    const key = JSON.stringify([item.code, item.evidence_ids]);
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  }).sort((first, second) => Number(Boolean(second.material)) - Number(Boolean(first.material)));
  const descriptions = {
    damage_zone_conflict: "The cited sources identify different areas of damage.",
    event_narrative_conflict: "The reported incident type and claimant’s account disagree.",
    synthetic_image_metadata: "The illustration comes from the synthetic dataset.",
    damage_inference_unavailable: "The image does not provide a verified damage observation.",
    missing_relevant_estimate: "No quote was linked to the reported damage.",
    estimate_incident_link_unverified: "The quote does not establish which repairs belong to the reported incident.",
    audio_event_conflict: "The recording and written statement disagree on whether there was a collision.",
    audio_date_conflict: "The recording and form give different incident dates.",
    audio_quote_chronology_conflict: "The estimate predates the incident date reported in the recording.",
    audio_extraction_incomplete: "An attached recording needs to be checked by a reviewer.",
    uncertain_transcription: "The transcription needs a reviewer to listen to the original.",
  };
  return panel("Contradictions and missing evidence", unique.length ? node("ul", "findings", unique.map(item => {
    const rows = rowsFor(item.evidence_ids);
    const omitted = item.code === "quote_priced_component_unlisted" ?
      rows.filter(row => row.attributes?.repair_item).map(row => "“" + row.attributes.repair_item.split(" | ")[0] + "”") : [];
    const summary = omitted.length ? "The declared repair scope is missing the priced repair " + omitted.join(", ") + "." :
      item.explanation || item.message || descriptions[item.code] || label(item.code);
    return node("li", "finding tone-" + (statusTone[item.kind] || "neutral"), [
      statusText(item.kind), node("strong", "", summary), sourceCards(rows, sourceLabel, inspect),
    ]);
  })) : emptyState("No unresolved finding was recorded"));
}

const reviewGuidance = [
  ["unsupported_event", "The form and available evidence do not establish a supported vehicle incident type.",
    "Confirm the incident type and describe what struck the vehicle, which part was affected, and when it happened."],
  ["quote_priced_component_unlisted", "A priced repair is missing from the declared repair scope.",
    "Ask for a corrected quote that lists and prices every repair component."],
  ["quote_declared_scope_unpriced", "The quote declares repairs that its priced lines do not establish.",
    "Ask for an itemized quote covering every declared repair component."],
  ["quote_items_total_mismatch", "The priced lines do not add up to the quote total.", "Ask for a quote with a reconciled total."],
  ["estimate_incident_link_unverified", "The quote does not establish which repairs belong to the reported incident.",
    "Request an itemized quote and evidence linking each repair component to the reported incident."],
  ["missing_relevant_estimate", "No quote was linked to the reported damage.",
    "Request a dated, itemized estimate for the parts damaged in the reported incident."],
];
function claimGuidance(decision, analysis) {
  if (decision.outcome === "covered") return [decision.explanation, "Check the cited quote and policy before processing the estimated payment."];
  if (decision.outcome === "not_covered") return [decision.explanation, "Check the cited policy clause and claimant statement before communicating the decision."];
  if (decision.route === "fraud_review") return ["The sources contain discrepancies that need review.",
    "Check the cited originals and ask the claimant to explain the discrepancies shown in the fraud assessment."];
  const codes = new Set([...(decision.review_reasons || []), ...(decision.reasons || []).map(reason => reason.code),
    ...(analysis?.decision_context?.consistency?.findings || decision.unresolved_issues || []).map(item => item.code)]);
  if (codes.has("contradictory_evidence")) return [
    codes.has("damage_zone_conflict") ? "The cited sources identify different areas of damage." : "Material source evidence disagrees.",
    "Compare the conflicting sources and ask for evidence that resolves the disagreement.",
  ];
  const match = reviewGuidance.find(([code]) => codes.has(code));
  return match ? match.slice(1) : [decision.explanation,
    "Open the cited sources, then request any missing information before recording a decision."];
}

function repairPanel(decision, context, rowsFor, sourceReferences) {
  const reason = decision.reasons?.find(item => item.code === "estimate_less_deductible");
  const rows = rowsFor(reason?.evidence_ids);
  const total = rows.find(row => row.attributes?.repair_total_eur != null);
  const proof = context?.repair_proofs?.[total?.attachment_sha256];
  const components = [...new Map((proof?.components || []).map(item => [item.evidence_id, item])).values()];
  return panel("Financial calculation", decision.amounts ? [
    settlementStatement(decision.amounts),
    components.length > 0 && node("ul", "payment-items", components.map(item => {
      const row = rowsFor([item.evidence_id])[0];
      const name = row?.attributes?.repair_item?.split(" | ")[0] || row?.attributes?.repair_scope;
      return name && node("li", "", [
        node("strong", "", name + (Number.isInteger(item.amount_cents) ? " · " + money.format(item.amount_cents / 100) : "")),
        node("p", "", item.incident_relationship === "matched" ? "Eligible · Linked to the reported incident." :
          "Excluded · The repair scope is unrelated to the reported damage."),
        sourceReferences([item.evidence_id]),
      ]);
    })),
    sourceReferences(reason?.evidence_ids),
  ] : node("p", "unestimated", decision.outcome === "not_covered" ?
    "The contractual decision requires no payment calculation." : "Cannot be estimated from the available evidence."));
}

function reviewPanel(record, decision, refreshVerdict) {
  const historyBody = node("div");
  function history() {
    historyBody.replaceChildren((record.reviews || []).length ? node("ol", "history-list", record.reviews.map(item =>
      node("li", "history", [
        node("div", "history-head", [statusText(item.outcome), node("time", "muted", new Date(item.recorded_at).toLocaleString(),
          { datetime: item.recorded_at }), item.reviewer && node("small", "muted", item.reviewer)]),
        node("p", "", item.justification),
      ]))) : emptyState("No reviewer outcome has been recorded"));
  }
  history();
  const historyPanel = panel("Review history", historyBody);
  if (decision.outcome !== "human_review") return historyPanel;
  const actions = radioCards("review-action", [["request_information", "Request information"],
    ["covered", "Covered"], ["not_covered", "Not covered"]], "Reviewer outcome");
  const rationale = node("textarea", "", null, { id: "review-note", minlength: 10, maxlength: 1500, required: true,
    placeholder: "Explain the finding and any evidence still needed." });
  const length = counter(rationale, 1500);
  rationale.setAttribute("aria-describedby", "review-note-count review-note-error");
  const status = node("div", "submit-status", "", { "aria-live": "polite" });
  const save = node("button", "button primary", [icon("check"), "Record reviewer outcome"], { type: "submit" });
  const form = node("form", "review-editor", [actions,
    field("Justification", rationale, "10–1,500 characters"), length, fieldError("review-note"), node("div", "form-actions", [status, save]),
  ]);
  fieldValidation(form);
  rationale.addEventListener("input", () => rationale.setCustomValidity(rationale.value.trim().length < 10 ?
    "Enter at least 10 characters of justification." : ""));
  form.addEventListener("reset", () => { rationale.setCustomValidity(""); length.textContent = "0 / 1,500"; });
  form.addEventListener("submit", async event => {
    event.preventDefault();
    rationale.setCustomValidity(rationale.value.trim().length < 10 ? "Enter at least 10 characters of justification." : "");
    if (!form.reportValidity() || save.disabled) return;
    save.disabled = true;
    save.replaceChildren(icon("clock"), "Recording…");
    status.textContent = "Saving to the audit history.";
    try {
      const updated = await request("/api/claims/" + encodeURIComponent(record.id) + "/reviews",
        { outcome: form.elements["review-action"].value, justification: rationale.value });
      record.reviews = updated.reviews;
      form.reset();
      history();
      refreshVerdict();
      status.textContent = "Reviewer outcome recorded.";
      toast("Reviewer outcome saved separately from the automated proposal.", "success");
      refreshDashboard().catch(() => toast("The review is saved. The queue count could not refresh.", "warning"));
    } catch (error) { status.replaceChildren(notice(error.message, true)); }
    finally { save.disabled = false; save.replaceChildren(icon("check"), "Record reviewer outcome"); }
  });
  return node("div", "stack", [panel("Review this claim", [
    notice("The automated proposal and evidence are preserved."),
    node("div", "chip-row", (decision.review_reasons || []).map(code => chip(label(code)))), form,
  ]), historyPanel]);
}

function verdict(record, decision, mainReason, nextAction, reviewerOutcome, printDossier) {
  const report = "/api/claims/" + encodeURIComponent(record.id) + "/report";
  const letter = report.replace(/report$/, "letter/");
  const tone = statusTone[decision.outcome] || "neutral";
  return node("header", "verdict tone-" + tone, [
    link([icon("arrow-left"), "Back to overview"], "#dashboard", "text-link back-control"),
    node("div", "verdict-meta", [
      node("div", "verdict-identity", [node("h1", "", record.claim_id, { tabindex: "-1" }),
        chip(record.fixture ? "Official fixture" : "Test dossier")]),
      node("div", "actions", [
        button([icon("copy"), node("span", "", "Copy claim ID")], "button", () => copyText(record.claim_id, "Claim ID copied."),
          { "aria-label": "Copy claim ID" }),
        button("Print summary", "button", printDossier),
        link([icon("download"), "Download decision report"], report, "button primary report-link"),
        state.info.letters_available && node("details", "letter-links", [
          node("summary", "", "Draft letter"),
          node("div", "", [link("English PDF", letter + "en"), link("Français (PDF)", letter + "fr")]),
        ]),
      ]),
    ]),
    node("div", "verdict-band", [
      node("div", "verdict-text", [
        node("small", "verdict-label", "Automated recommendation"),
        node("div", "verdict-title-row", [node("h2", "verdict-title", label(decision.outcome)), statusText(decision.route, "Route: " + label(decision.route)),
          statusText(decision.decision_confidence?.level, "Confidence: " + label(decision.decision_confidence?.level))]),
        mainReason && node("p", "verdict-explanation", mainReason),
      ]),
    ]),
    node("p", "next-action", [node("strong", "", "Next step  "), nextAction]),
    reviewerOutcome,
  ]);
}
function processingPage(record) {
  const phaseIndex = phases.indexOf(record.phase);
  const caption = phaseIndex >= 0 ? "Current stage: " + label(record.phase) : record.error || "The dossier could not be processed.";
  return [
    heading(record.claim_id, record.fixture ? "Official fixture" : "Test dossier", [link([icon("arrow-left"), "All claims"], "#dashboard", "button")]),
    phaseIndex >= 0 ? panel("Processing dossier", [
      node("p", "muted", caption, { role: "status" }),
      node("ol", "process-steps", phases.map((phase, index) => node("li", index === phaseIndex ? "active" : index < phaseIndex ? "done" : "",
        [node("span", "", icon(index < phaseIndex ? "check" : index === phaseIndex ? "clock" : "minus")), node("strong", "", label(phase))],
        { "aria-current": index === phaseIndex ? "step" : null }))),
    ]) : panel("Dossier needs attention",
      [notice(caption, true), link("Return to claims overview", "#dashboard")]),
    record.form && panel("Submitted form", kv(Object.entries(record.form).map(([key, value]) => [label(key), value]))),
  ];
}
function claimPage(record) {
  const root = record.data;
  if (!root?.decision) return processingPage(record);
  const decision = root.decision;
  const store = root.analysis?.validated_evidence_store;
  const evidence = (store || root.execution?.evidence_store_draft)?.evidences || [];
  const stages = root.execution?.stages || [];
  const sources = record.sources || [];
  const labels = sourceLabels(sources);
  const context = root.analysis?.decision_context;
  const byId = new Map(evidence.map(row => [row.evidence_id, row]));
  const rowsFor = ids => [...new Set(ids || [])].map(id => byId.get(id)).filter(Boolean);
  function sourceLabel(row) {
    const attrs = row.attributes || {};
    if (attrs.clause_id) return "Policy clause " + attrs.clause_id;
    if (attrs.policy_field) return "Policy record · " + label(attrs.policy_field);
    if (row.source_type === "form") {
      return attrs.incident_description ? "Claimant’s statement" : "Claim form · " + label(Object.keys(attrs)[0] || "submitted fields");
    }
    const index = sourceIndex(row, sources);
    if (index < 0) return row.source_type === "contract" ? "Policy record" : label(row.source_type);
    const page = row.source_ref.match(/#page=(\d+)/)?.[1];
    const line = row.source_ref.match(/#line=(\d+)/)?.[1];
    const estimate = Object.keys(attrs).some(key => key.startsWith("repair_"));
    if (row.source_type === "audio" && Number.isFinite(attrs.start_ms)) return "Recording at " + (attrs.start_ms / 1000).toFixed(2) + " s";
    const name = estimate && !labels[index].startsWith("Repair estimate") ? "Repair estimate · " + labels[index] : labels[index];
    return name + (page ? ", page " + page : line ? ", line " + line : "");
  }
  function inspect(row) {
    const index = sourceIndex(row, sources);
    if (index >= 0) { openSource(String(index), row.source_ref.slice(sources[index].locator.length + 1)); return; }
    openEvidence(row.evidence_id);
  }
  function sourceReferences(ids) {
    const rows = rowsFor(ids);
    if (!rows.length) return null;
    return node("div", "references", rows.map(row => {
      const caption = sourceLabel(row);
      const clauseId = row.attributes?.clause_id;
      const reference = clauseId ? ["Policy clause ", node("code", "", clauseId)] : caption;
      return [button([icon("link"), node("span", "", reference)], "proof-ref", () => inspect(row)),
        node("span", "print-ref", caption)];
    }));
  }
  function openEvidence(id) {
    const row = byId.get(id);
    if (!row) { drawer("Evidence unavailable", notice("This evidence is missing from the loaded dossier.", true)); return; }
    const index = sourceIndex(row, sources);
    const dialog = drawer(sourceLabel(row), [
      node("p", "", evidenceStatement(row)),
      (index >= 0 || row.source_type === "form") && button("Open original source", "button", () => {
        dialog.close();
        if (index >= 0) inspect(row);
        else openSource("form");
      }),
      node("details", "technical-details", [node("summary", "", "Technical details"),
        evidenceDetails(row), button([icon("copy"), "Copy evidence ID"], "button", () => copyText(id, "Evidence ID copied."))]),
    ]);
  }
  const reviewerOutcome = node("div", "reviewer-outcome");
  function refreshVerdict() {
    const latest = record.reviews?.at(-1);
    reviewerOutcome.replaceChildren(node("strong", "", "Human reviewer outcome"),
      latest ? statusText(latest.outcome) : node("span", "muted", "No decision recorded"),
      latest?.justification ? node("p", "", latest.justification) : "");
  }
  refreshVerdict();
  let originalSources;
  function openSource(index, location) {
    show("Sources");
    originalSources.select(index, location);
  }
  function overview() {
    const statement = evidence.find(row => row.attributes?.incident_description);
    const illustrations = sources.filter(source => source.media_type === "image/svg+xml").map(source => {
      const records = evidence.filter(row => row.source_ref?.startsWith(source.locator + "#"));
      return records.find(row => /^zone a analyser\s*:/i.test(row.attributes?.svg_caption || "")) ||
        records.find(row => row.attributes?.svg_description) || records.find(row => row.attributes?.svg_caption);
    }).filter(Boolean);
    const quote = sources.map(source => {
      const records = evidence.filter(row => row.source_ref?.startsWith(source.locator + "#"));
      const totals = records.filter(row => row.attributes?.repair_total_eur != null);
      const scopes = records.filter(row => row.attributes?.repair_scope);
      if (!totals.length && !scopes.length) return null;
      const itemized = records.some(row => row.attributes?.repair_item);
      return node("section", "readable-quote", [
        totals.length === 1 && scopes.length === 1 && !itemized ? node("p", "", "The estimate lists " +
          componentWording(scopes[0].attributes.repair_scope) + ". The extracted quote shows a combined total of " +
          money.format(Number(totals[0].attributes.repair_total_eur)) + ".") :
          [...scopes, ...totals].map(row => node("p", "", evidenceStatement(row))),
        sourceReferences([...scopes, ...totals].map(row => row.evidence_id)),
      ]);
    });
    return node("div", "stack", [
      panel("What happened", statement ? sourceCards([statement], sourceLabel, inspect) :
        node("p", "", record.form?.incident?.description || "No claimant statement is available.")),
      (illustrations.length > 0 || quote.some(Boolean)) && panel("What the sources show", [
        sourceCards(illustrations, sourceLabel, inspect), quote,
      ]),
      claimPhotos(record, evidence, stages, labels, openSource),
      claimRecordings(sources, evidence, openSource),
      decisionDetails(decision, byId, sourceReferences,
        repairPanel(decision, context, rowsFor, sourceReferences),
        findingsPanel(decision, root.analysis, rowsFor, sourceLabel, inspect)),
    ]);
  }
  const renderTab = {
    Decision: overview,
    Evidence: () => evidenceList(evidence, openEvidence, sourceLabel),
    Sources: () => {
      originalSources = sourcesView(record, evidence, stages, openEvidence, labels);
      return originalSources.panel;
    },
    Review: () => reviewPanel(record, decision, refreshVerdict),
  };
  const names = Object.keys(renderTab);
  const tabbar = node("div", "tabbar", null, { role: "tablist", "aria-label": "Dossier details" });
  const slots = node("div", "tab-content");
  const controls = new Map();
  const panels = new Map();
  function show(name, moveFocus = false) {
    state.claimTabs.set(record.id, name);
    for (const [tab, control] of controls) {
      const selected = name === tab;
      control.setAttribute("aria-selected", String(selected));
      control.tabIndex = selected ? 0 : -1;
      panels.get(tab).hidden = !selected;
    }
    const current = panels.get(name);
    if (!current.childElementCount) current.append(renderTab[name]());
    if (moveFocus) controls.get(name).focus();
  }
  names.forEach((name, i) => {
    const control = button(name === "Decision" ? "Overview" : name, "", () => show(name),
      { role: "tab", id: "tab-" + name, "aria-controls": "panel-" + name });
    const slot = node("div", "", null, { role: "tabpanel", id: "panel-" + name, "aria-labelledby": control.id, tabindex: "0" });
    control.addEventListener("keydown", event => {
      const destination = { ArrowRight: (i + 1) % names.length, ArrowLeft: (i + names.length - 1) % names.length,
        Home: 0, End: names.length - 1 }[event.key];
      if (destination != null) { event.preventDefault(); show(names[destination], true); }
    });
    controls.set(name, control);
    panels.set(name, slot);
    tabbar.append(control);
    slots.append(slot);
  });
  show(state.claimTabs.get(record.id) || "Decision");
  const issues = [...(root.issues || []), ...(root.analysis?.issues || [])];
  state.preparePrint = () => {
    for (const name of ["Decision", "Review"]) {
      const slot = panels.get(name);
      if (!slot.childElementCount) slot.append(renderTab[name]());
    }
  };
  const [mainReason, nextAction] = claimGuidance(decision, root.analysis);
  return [verdict(record, decision, mainReason, nextAction, reviewerOutcome, () => window.print()),
    root.state === "invalid_input" && notice("The dossier did not pass input validation. Review the issues below.", true),
    issues.length > 0 && node("ul", "input-issues", issues.map(issue => node("li", "", notice(issue.message || label(issue.code), true)))),
    node("div", "detail-grid", [node("div", "detail-main", [tabbar, slots]),
      node("aside", "stack", [fraudPanel(decision.fraud, sourceReferences),
        node("details", "technical-details dossier-technical", [node("summary", "", "Technical details"),
          citationStrip(decision, store, openEvidence), pipelinePanel(stages, record)]),
      ])]),
  ];
}


// Evaluation
const suiteNames = { official_development: "Official development", independent_synthetic: "Published synthetic",
  audit_regression: "Audit regression", fresh_synthetic: "Prior holdout", final_holdout: "Final prospective holdout",
  semantic_stress: "Semantic stress replay", semantic_controls: "Semantic controls",
  release_audit: "Release audit regressions", release_holdout: "Frozen release challenge", payment_regressions: "Payment reconciliation regressions",
  unlabeled_official_demo: "Official demo" };
const metricHelp = {
  "Accuracy": "Share of labeled cases whose decision matched the expected outcome.",
  "Macro F1": "Mean of the outcome classes’ F1 scores. Each class carries the same weight.",
  "Review recall": "Share of cases expected to go to human review that were routed there.",
  "Automatic precision": "Share of automatic decisions that matched their expected outcome.",
  "Citation checks": "Checks evidence identifiers, claim ownership, policy references, and report validation status.",
  "Report checks": "Checks routing, amounts, confidence, and agreement with expected labels where available.",
  "Wrong approvals / denials": "Automatic approvals or denials the benchmark classified as unsupported.",
};
function metricColumn(name) {
  return { label: name, header: metricHelp[name] ? node("span", "metric-tip", [name, icon("info")],
    { tabindex: "0", "aria-label": name + ". " + metricHelp[name], "data-tip": metricHelp[name] }) : name };
}
function latencyRange(median, p95, max) {
  const caption = duration(median) + " / " + duration(p95);
  return node("div", "latency-range", [node("span", "", caption), meter(p95, { max, threshold: median,
    description: "Median " + duration(median) + ". 95th percentile " + duration(p95) })]);
}
function evaluationPage(data) {
  const report = data.evaluation;
  const costs = data.cost;
  const resources = data.resources;
  const suites = Object.entries(report?.suites || {}).map(([key, row]) => ({ ...row, key, name: suiteNames[key] || label(key) }));
  const labeled = suites.filter(row => row.labeled_claims_per_run > 0);
  const unlabeled = suites.filter(row => !(row.labeled_claims_per_run > 0));
  const sizes = labeled.map(row => row.labeled_claims_per_run);
  const sampleCount = sizes.reduce((sum, size) => sum + size, 0);
  const citationRows = labeled.filter(row => isNumber(row.metrics.citation_validity_rate));
  const citationRate = ratio(citationRows.reduce((sum, row) => sum + row.metrics.citation_validity_rate * row.labeled_claims_per_run, 0),
    citationRows.reduce((sum, row) => sum + row.labeled_claims_per_run, 0));
  const errorRows = labeled.filter(row => isNumber(row.metrics.unsupported_approvals) && isNumber(row.metrics.unsupported_denials));
  const errorTotal = key => errorRows.reduce((sum, row) => sum + row.metrics[key], 0);
  const pairs = errorRows.length ? errorTotal("unsupported_approvals") + " / " + errorTotal("unsupported_denials") : "Unavailable";
  const latencies = suites.map(row => row.median_cli_seconds).filter(isNumber);
  const timeRange = latencies.length ? Math.min(...latencies).toFixed(2) + " to " + Math.max(...latencies).toFixed(2) + " s" : "Unavailable";
  const latencyMax = Math.max(1, ...suites.map(row => row.p95_cli_seconds).filter(isNumber));
  const estimates = labeled.some(row => isNumber(costs?.estimated_batch_eur?.[row.key]));
  const columns = ["Dataset", "n", "Accuracy", "Macro F1", "Automatic", "Automatic precision", "Review rate", "Review recall",
    "Wrong approvals / denials", "Citation checks", "Report checks", "Median / p95", ...(estimates ? ["Estimate"] : [])].map(metricColumn);
  const rows = labeled.map(row => [
    node("strong", "suite-name", row.name), number.format(row.labeled_claims_per_run), percent(row.metrics.accuracy),
    percent(row.metrics.macro_f1), percent(row.metrics.automatic_decision_coverage), percent(row.metrics.automatic_decision_accuracy),
    percent(row.metrics.human_review_rate),
    percent(row.metrics.per_class?.human_review?.recall),
    isNumber(row.metrics.unsupported_approvals) && isNumber(row.metrics.unsupported_denials) ?
      row.metrics.unsupported_approvals + " / " + row.metrics.unsupported_denials : "Unavailable",
    percent(row.metrics.citation_validity_rate), percent(row.metrics.report_checks_pass_rate ?? row.metrics.semantic_support_rate),
    latencyRange(row.median_cli_seconds, row.p95_cli_seconds, latencyMax),
    ...(estimates ? [isNumber(costs.estimated_batch_eur[row.key]) ? "€" + costs.estimated_batch_eur[row.key].toFixed(5) : "Unavailable"] : []),
  ]);
  const fraudRows = suites.filter(row => row.metrics.fraud_risk);
  const modelStats = data.model?.evaluation;
  const holdout = report?.extensions?.holdout;
  const speech = report?.extensions?.speech;
  return [heading("Evaluation"),
    figures([["Labeled cases", sampleCount || "Unavailable"], ["Weighted citation checks", percent(citationRate)],
      ["Wrong approvals / denials", pairs], ["Range of median batch times", timeRange]], "evaluation-figures"),
    node("div", "evaluation-layout stack", [
      panel("Coverage and routing", [
        labeled.length ? table(columns, rows, { className: "mobile-table evaluation-table", caption: "Coverage and routing by labeled evaluation suite" }) :
          emptyState("No labeled evaluation suites available"),
        unlabeled.length > 0 && node("div", "unlabeled", unlabeled.map(row => node("div", "", [
          node("strong", "", row.name), statusText("unknown", "Unlabeled"),
          node("span", "muted", "Median / p95: " + duration(row.median_cli_seconds) + " / " + duration(row.p95_cli_seconds)),
        ]))),
        sizes.length > 0 && node("p", "panel-footnote",
          "These synthetic suites contain " + Math.min(...sizes) + (Math.min(...sizes) === Math.max(...sizes) ? "" : " to " + Math.max(...sizes)) +
          " cases each. Source-level citation review is reported separately."),
        node("details", "metric-definitions", [node("summary", "", "Metric definitions"), kv(Object.entries(metricHelp))]),
      ], { note: report ? report.runs + " runs per set · " + report.revision : "No evaluation artifact loaded" }),
      holdout && panel("Frozen synthetic holdout", [
        kv([["Dossiers", holdout.count], ["Accuracy", percent(holdout.accuracy)], ["Macro F1", percent(holdout.macro_f1)],
          ["Automatic coverage", percent(holdout.automatic_coverage)], ["Automatic precision", percent(holdout.automatic_precision)],
          ["Review rate", percent(holdout.review_rate)], ["Review recall", percent(holdout.review_recall)],
          ["Unsupported automatic approvals / denials", holdout.unsupported_approvals + " / " + holdout.unsupported_denials]]),
        node("p", "panel-footnote", "Developer-authored synthetic dossiers. Citation checks passed for " + holdout.citations_valid +
          " of " + holdout.citations_applicable + " dossiers with an EvidenceStore. " + (holdout.count - holdout.citations_applicable) +
          " dossiers stopped at intake. Independent semantic support was not annotated."),
      ]),
      speech && panel("Whisper transcription integration", [
        kv([["Synthetic recordings", speech.count], ["Word error rate", percent(speech.WER)],
          ["Character error rate", percent(speech.CER)], ["Incident assertion accuracy", percent(speech.assertion_accuracy)],
          ["Median transcription time", duration(speech.median_seconds)]]),
        node("p", "panel-footnote", "English and French synthesized speech."),
      ]),
      node("div", "evaluation-pair", [
        panel("Fraud-risk evaluation", fraudRows.length ? [
          table(["Dataset", "Labeled observations", "Accuracy", "Macro F1"], fraudRows.map(row => [
            row.name, available(row.metrics.fraud_risk.labeled), percent(row.metrics.fraud_risk.accuracy),
            percent(row.metrics.fraud_risk.macro_f1),
          ]), { className: "mobile-table" }),
        ] : emptyState("No labeled fraud-risk results available")),
        panel("Real vehicle image model", modelStats ? [
          kv([["Split", modelStats.split], ["Images", modelStats.images], ["Revision", data.model.revision],
            ["Runtime format", data.model.format?.toUpperCase()],
            ["Development precision/recall gate", typeof modelStats.development_gate_passed === "boolean" ?
              (modelStats.development_gate_passed ? "Passed" : "Failed") : null],
            ["Excluded holdout images", modelStats.excluded], ["Residual near-duplicate flags", modelStats.near_duplicate_screen_count]]),
          kv(Object.entries(modelStats.metrics).map(([key, value]) => [label(key), percent(value)])),
          node("p", "panel-footnote", "Detection and segmentation results on VehiDE. Model output is advisory, and damage may be present even when no instance is detected."),
        ] : emptyState("No verified real-image evaluation", data.model?.message)),
      ]),
      panel("Resources and estimated cost", node("div", "resource-grid", [
        ["Image worker memory ceiling", isNumber(resources?.image_worker_memory_mib) ? resources.image_worker_memory_mib + " MiB" : null],
        ["Image worker deadline", isNumber(resources?.image_worker_deadline_seconds) ? resources.image_worker_deadline_seconds + " s" : null],
        ["Arbiter deadline", isNumber(resources?.arbiter_deadline_seconds) ? resources.arbiter_deadline_seconds + " s" : null],
        ["Specialist workers per dossier", resources?.specialist_workers_per_claim],
        ["Local audit store", isNumber(resources?.audit_store_bytes) ? number.format(Math.round(resources.audit_store_bytes / 1024)) + " KiB" : null],
        ["External API charges", isNumber(costs?.external_api_eur) ? money.format(costs.external_api_eur) : null],
        ["Compute estimate rate", isNumber(costs?.hourly_eur) ? money.format(costs.hourly_eur) + " / hour" : "Rate unconfigured"],
      ].map(([title, value]) => node("div", "resource", [node("small", "", title), node("strong", "", available(value))])))),
    ])];
}

// Workspace shell and routing
const pages = [["dashboard", "Claims overview"], ["submit", "Submit a claim"],
  ["review", "Human review queue"], ["evaluation", "Evaluation"]];
function currentRoute() {
  const hash = location.hash || "#dashboard";
  const [page, id] = hash.slice(1).split("/");
  if (page === "claim" && /^[a-z0-9-]{1,48}$/.test(id || "")) return { hash, page, id };
  return { hash, page: pages.some(([key]) => key === page) ? page : "dashboard" };
}
function updateCrumb(page, claimId) {
  const crumb = document.querySelector("#breadcrumb");
  const place = page === "claim" ? claimId || "Dossier" : pages.find(([key]) => key === page)?.[1];
  crumb.replaceChildren(link("Claims workspace", "#dashboard", "crumb-link"), icon("chevron-right"),
    node("span", "crumb-current", place, { "aria-current": "page" }));
}
async function refreshDashboard() {
  const dashboard = await request("/api/dashboard");
  state.dashboard = dashboard;
  const count = state.dashboard.claims.filter(row => row.review_pending).length;
  const badge = document.querySelector("#queue-count");
  badge.textContent = " (" + count + ")";
  badge.setAttribute("aria-label", count + " awaiting review");
}
function fuzzy(query, value) {
  const needle = query.toLowerCase();
  const haystack = value.toLowerCase();
  if (!needle) return 0;
  const exact = haystack.indexOf(needle);
  if (exact !== -1) return 100 - exact;
  let cursor = -1, distance = 0;
  for (const character of needle) {
    const next = haystack.indexOf(character, cursor + 1);
    if (next === -1) return -1;
    distance += next - cursor - 1;
    cursor = next;
  }
  return Math.max(1, 50 - distance);
}
function initSearch() {
  const search = document.querySelector(".site-search");
  const query = document.querySelector("#claim-search");
  const list = document.querySelector("#search-results");
  const dropdown = document.querySelector(".search-results");
  const empty = document.querySelector("#search-empty");
  let results = [];
  let selected = -1;
  function close() {
    dropdown.hidden = true;
    query.setAttribute("aria-expanded", "false");
    query.removeAttribute("aria-activedescendant");
  }
  function select(index) {
    selected = index;
    for (const [i, option] of [...list.children].entries()) option.setAttribute("aria-selected", String(i === index));
    const option = list.children[index];
    if (!option) { query.removeAttribute("aria-activedescendant"); return; }
    query.setAttribute("aria-activedescendant", option.id);
    option.scrollIntoView({ block: "nearest" });
  }
  function go(item) {
    close();
    if (location.hash === item.href) content.querySelector("h1")?.focus();
    else location.hash = item.href;
  }
  function filter() {
    if (!state.dashboard) return;
    const items = [...pages.map(([key, title]) => ({ title, href: "#" + key, type: "Page" })),
      ...state.dashboard.claims.map(row => ({ title: row.claim_id, href: caseHref(row.id), type: label(row.outcome || row.phase) }))];
    results = items.map(item => [item, fuzzy(query.value.trim(), item.title + " " + item.type)])
      .filter(([, score]) => score >= 0).sort((a, b) => b[1] - a[1]).map(([item]) => item);
    list.replaceChildren(...results.map((item, index) => {
      const option = node("a", "search-result", [node("span", "", item.title), node("small", "", item.type)],
        { href: item.href, id: "search-result-" + index, role: "option", tabindex: "-1" });
      option.addEventListener("pointerdown", event => event.preventDefault());
      option.addEventListener("click", event => { event.preventDefault(); go(item); });
      return option;
    }));
    empty.hidden = results.length > 0;
    dropdown.hidden = false;
    query.setAttribute("aria-expanded", "true");
    select(-1);
  }
  query.addEventListener("input", filter);
  query.addEventListener("focus", filter);
  query.addEventListener("click", () => { if (dropdown.hidden) filter(); });
  query.addEventListener("blur", close);
  query.addEventListener("keydown", event => {
    const key = event.key;
    if (key === "Escape" && !dropdown.hidden) { event.preventDefault(); close(); }
    if (key === "ArrowDown" || key === "ArrowUp") {
      event.preventDefault();
      if (dropdown.hidden) filter();
      if (results.length) select((selected + results.length + (key === "ArrowDown" ? 1 : selected < 0 ? 0 : -1)) % results.length);
    } else if (key === "Enter" && !dropdown.hidden && results[Math.max(0, selected)]) {
      event.preventDefault();
      go(results[Math.max(0, selected)]);
    }
  });
  document.addEventListener("keydown", event => {
    if (event.defaultPrevented || event.isComposing || document.querySelector("dialog[open]")) return;
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k" ||
        event.key === "/" && !event.target.closest("input, textarea, select, [contenteditable]")) {
      event.preventDefault();
      query.focus();
      query.select();
      if (dropdown.hidden) filter();
    }
  });
  window.addEventListener("hashchange", close);
}

async function render({ navigate = false, poll = false } = {}) {
  const route = currentRoute();
  const renderId = ++state.renderId;
  const isCurrent = () => renderId === state.renderId && route.hash === currentRoute().hash;
  if (navigate) {
    for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
    state.signature = "";
    state.phase = null;
    document.querySelector("#new-claim").hidden = route.page === "submit";
    window.scrollTo(0, 0);
    content.replaceChildren(node("p", "loading", "Loading page…", { role: "status" }));
    content.setAttribute("aria-busy", "true");
    for (const control of document.querySelectorAll("[data-nav]")) {
      if (control.dataset.nav === (route.page === "claim" ? "dashboard" : route.page)) control.setAttribute("aria-current", "page");
      else control.removeAttribute("aria-current");
    }
    updateCrumb(route.page);
  }
  try {
    let page;
    if (route.page === "claim") {
      const record = await request("/api/claims/" + encodeURIComponent(route.id));
      if (!isCurrent()) return;
      const signature = JSON.stringify([record.phase, record.error, record.data, record.reviews]);
      if (poll && signature === state.signature) return;
      state.signature = signature;
      state.phase = record.phase;
      state.preparePrint = null;
      page = claimPage(record);
      updateCrumb(route.page, record.claim_id);
    } else {
      if (navigate) await refreshDashboard();
      if (!isCurrent()) return;
      const signature = JSON.stringify(state.dashboard.claims);
      if (poll && signature === state.signature) return;
      state.signature = signature;
      state.preparePrint = null;
      const renderPage = { submit: submission, review: reviewQueue, evaluation: evaluationPage, dashboard };
      page = renderPage[route.page](state.dashboard);
    }
    const pageClass = "page route-" + route.page;
    content.replaceChildren(node("div", pageClass, page));
    const title = content.querySelector("h1");
    if (navigate && title) {
      title.focus({ preventScroll: true });
      document.querySelector("#announcer").textContent = title.textContent;
    }
  } catch (error) {
    if (!isCurrent()) return;
    if (poll) toast("The workspace could not refresh. Retrying on the next poll.", "warning");
    else {
      content.replaceChildren(...heading("Workspace unavailable", error.message), button("Retry", "button", () => render({ navigate: true })),
        link("Return to claims overview", "#dashboard"));
      content.querySelector("h1")?.focus();
    }
  } finally {
    if (isCurrent()) content.setAttribute("aria-busy", "false");
  }
}
let polling = false;
async function poll() {
  if (polling || content.getAttribute("aria-busy") === "true") return;
  if (!pending.has(state.phase) && !state.dashboard?.claims.some(row => pending.has(row.phase))) return;
  polling = true;
  try {
    await refreshDashboard();
    const page = currentRoute().page;
    if (pending.has(state.phase) && page === "claim" || page === "dashboard" || page === "review") await render({ poll: true });
  } catch {
    if (pending.has(state.phase) && !document.querySelector(".toast")) toast("The workspace could not refresh.", "warning");
  } finally { polling = false; }
}

function initShell() {
  document.querySelector(".brand-mark").append(icon("brand"));
  document.querySelector("#new-claim").prepend(icon("plus"));
  const menu = document.querySelector("#menu-toggle");
  const navigation = document.querySelector("#workspace-nav");
  menu.append(icon("menu"));
  function setMenu(open) {
    menu.setAttribute("aria-expanded", String(open));
    navigation.toggleAttribute("data-open", open);
  }
  menu.addEventListener("click", () => setMenu(menu.getAttribute("aria-expanded") !== "true"));
  navigation.addEventListener("click", event => {
    const entry = event.target.closest("a");
    if (!entry) return;
    setMenu(false);
    if (entry.hash === currentRoute().hash) content.querySelector("h1")?.focus();
  });
  document.querySelector(".nav-card").addEventListener("keydown", event => {
    if (event.key === "Escape" && menu.getAttribute("aria-expanded") === "true") {
      setMenu(false);
      menu.focus();
    }
  });
  window.addEventListener("hashchange", () => setMenu(false));
  initSearch();
  document.querySelector(".skip-link").addEventListener("click", event => {
    event.preventDefault();
    (content.querySelector("h1") || content).focus();
  });
  let printDetails = [];
  window.addEventListener("beforeprint", () => {
    state.preparePrint?.();
    printDetails = [...content.querySelectorAll("details.clause:not([open])")];
    printDetails.forEach(details => { details.open = true; });
  });
  window.addEventListener("afterprint", () => printDetails.forEach(details => { details.open = false; }));
}

async function start() {
  try {
    state.info = await request("/api/info");
    if (currentRoute().page === "claim") await refreshDashboard();
    await render({ navigate: true });
    window.addEventListener("hashchange", () => render({ navigate: true }));
    setInterval(poll, 1800);
  } catch (error) {
    content.replaceChildren(...heading("Workspace unavailable", error.message), button("Retry", "button", start));
    content.setAttribute("aria-busy", "false");
    content.querySelector("h1")?.focus();
  }
}

initShell();
content.replaceChildren(node("p", "loading", "Loading the claims workspace…", { role: "status" }));
start();

