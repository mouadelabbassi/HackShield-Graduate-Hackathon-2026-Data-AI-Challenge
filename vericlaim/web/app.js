"use strict";

// Helpers
const content = document.querySelector("#content");
const state = { info: null, dashboard: null, phase: null, signature: "", renderId: 0,
  claimTabs: new Map(), activity: { filter: "all", query: "", sort: "date", direction: -1 }, review: "awaiting" };
const phases = ["queued", "validating", "extracting", "analyzing", "deciding"];
const pending = new Set(phases);
const money = new Intl.NumberFormat("en", { style: "currency", currency: "EUR" });
const number = new Intl.NumberFormat("en");
const motion = matchMedia("(prefers-reduced-motion: reduce)");
const scheme = matchMedia("(prefers-color-scheme: dark)");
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
  form: "Form", pdf: "Document", image: "Image", contract: "Contract", valid: "Verified", invalid: "Invalid",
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
  brand: "M4 5h4l4 10 4-10h4l-8 15z", grid: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  "plus-circle": "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20ZM8 12h8m-4-4v8",
  inbox: "M3 13 6.5 5h11l3.5 8v6H3z M3 13h5l2 3h4l2-3h5",
  "bar-chart": "M4 3v17h17M8 16v-4m5 4V8m5 8V5",
  search: "M10.5 18a7.5 7.5 0 1 0 0-15 7.5 7.5 0 0 0 0 15Zm5.5-2 4.5 4.5",
  sun: "M12 3V1m0 22v-2M3 12H1m22 0h-2M5.6 5.6 4.2 4.2m15.6 15.6-1.4-1.4m0-12.8 1.4-1.4M4.2 19.8l1.4-1.4M17 12a5 5 0 1 0-10 0 5 5 0 0 0 10 0Z",
  moon: "M20.7 14.4A8.9 8.9 0 0 1 9.6 3.3 9 9 0 1 0 20.7 14.4Z",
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
  return svg("rect", { x, y, width, height, rx: Math.min(4, width / 2, height / 2), class: classes });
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
function ring(value) {
  const circle = (classes, more = {}) => svg("circle", { cx: 20, cy: 20, r: 15, fill: "none", "stroke-width": 4, class: classes, ...more });
  return chart("0 0 40 40", isNumber(value) ? percent(value) : "Ratio unavailable", [
    circle("ring-track"), ...(isNumber(value) ? [circle("ring-value", { pathLength: 100,
      "stroke-dasharray": (100 * clamp(value)) + " 100", transform: "rotate(-90 20 20)" })] : []),
  ], "ring");
}
function donut(segments, total) {
  const proposed = segments.reduce((sum, [, count]) => sum + count, 0);
  let offset = 0;
  const circles = [svg("circle", { cx: 54, cy: 54, r: 44, fill: "none", "stroke-width": 10, class: "ring-track" })];
  for (const [key, count] of segments) {
    if (!proposed || !count) continue;
    const share = 100 * count / proposed;
    circles.push(svg("circle", { cx: 54, cy: 54, r: 44, fill: "none", "stroke-width": 10, pathLength: 100,
      transform: "rotate(-90 54 54)", "stroke-dashoffset": -offset,
      "stroke-dasharray": Math.max(0.25, share - 2) + " " + (102 - share), class: "donut-" + key }));
    offset += share;
  }
  return node("div", "donut-wrap", [chart("0 0 108 108",
    [total + " total claims", ...segments.map(([key, count]) => label(key) + ": " + count)].join(", "), circles, "donut"),
    node("div", "donut-center", [node("strong", "", number.format(total)), node("small", "", "Total claims")], { "aria-hidden": "true" })]);
}
function gauge(score, threshold) {
  const arc = (classes, more = {}) => svg("path", { d: "M14 82 A66 66 0 0 1 146 82", fill: "none", "stroke-width": 9,
    "stroke-linecap": "round", class: classes, ...more });
  const shapes = [arc("ring-track")];
  if (isNumber(score) && score > 0) shapes.push(arc("ring-value", { pathLength: 100, "stroke-dasharray": (clamp(score) * 100) + " 100" }));
  if (isNumber(threshold)) {
    const angle = Math.PI * (1 - clamp(threshold));
    const point = r => [80 + r * Math.cos(angle), 82 - r * Math.sin(angle)];
    const [x1, y1] = point(58), [x2, y2] = point(74);
    shapes.push(svg("line", { x1, y1, x2, y2, class: "chart-tick" }));
  }
  return node("div", "gauge-wrap", [
    chart("0 0 160 88", "Fraud score " + (isNumber(score) ? percent(score) : "unknown") + ". Review threshold " + percent(threshold), shapes, "gauge"),
    node("strong", "gauge-value", isNumber(score) ? percent(score) : "Unknown", { "aria-hidden": "true" }),
  ]);
}

const financialFields = [["Documented repairs", "documented_repair_cents"], ["Eligible subtotal", "eligible_repair_cents"],
  ["Deductible", "deductible_cents"], ["Estimated net", "estimated_net_after_deductible_cents"]];
function waterfall(amounts) {
  const amountsList = financialFields.map(([, key]) => amounts[key]);
  const max = Math.max(1, ...amountsList.filter(isNumber));
  const [documented, eligible, deductible, net] = amountsList;
  const height = amount => 65 * Math.max(0, amount) / max;
  const shapes = [svg("line", { x1: 0, x2: 320, y1: 82, y2: 82, class: "chart-axis" })];
  amountsList.forEach((value, index) => {
    if (!isNumber(value)) return;
    const offset = index === 2 && isNumber(eligible) && isNumber(net) ? net : 0;
    const h = Math.min(height(value), height(max - offset));
    shapes.push(chartBar(15 + index * 80, 82 - height(offset) - h, 50, h, index === 2 ? "chart-deduction" : index === 3 ? "chart-accent" : "chart-secondary"));
  });
  if (isNumber(documented) && isNumber(eligible) && isNumber(deductible) && isNumber(net)) {
    [documented, eligible, net].forEach((value, i) => shapes.push(svg("line", {
      x1: 65 + i * 80, x2: 95 + i * 80, y1: 82 - height(value), y2: 82 - height(value), class: "chart-connector",
    })));
  }
  const formatted = amountsList.map(value => isNumber(value) ? money.format(value / 100) : "Unavailable");
  return [chart("0 0 320 88", financialFields.map(([key], i) => key + ": " + formatted[i]).join(", "), shapes, "waterfall"),
    node("div", "finance-grid", financialFields.map(([key], i) =>
      node("div", i === 3 ? "net" : "", [node("small", "", key), node("strong", "", formatted[i])])))];
}

// Components
const statusStyles = {
  covered: ["success", "check"], valid: ["success", "shield"], low: ["success", "minus"], completed: ["success", "check"],
  not_covered: ["danger", "x"], high: ["danger", "alert"], invalid: ["danger", "alert"], failed: ["danger", "alert"],
  human_review: ["warning", "clock"], fraud_review: ["warning", "alert"], elevated: ["warning", "alert"],
  request_information: ["warning", "file"], partial: ["warning", "alert"], missing: ["warning", "file"],
  contradiction: ["danger", "alert"], unavailable: ["neutral", "minus"], unknown: ["neutral", "minus"],
  automatic: ["neutral", "check"], established: ["neutral", "shield"], insufficient: ["warning", "info"],
};
function pill(kind, text = label(kind)) {
  const [tone, mark] = statusStyles[kind] || ["neutral", pending.has(kind) ? "clock" : "info"];
  return node("span", "pill tone-" + tone, [icon(mark), text]);
}
function chip(text) { return node("span", "chip", text); }
function heading(title, description, actions = []) {
  return node("header", "page-head", [node("div", "", [node("h1", "", title, { tabindex: "-1" }),
    description && node("p", "", description)]), actions.length > 0 && node("div", "actions", actions)]);
}
function panel(title, children, { iconName, note, actions, classes = "" } = {}) {
  return node("section", "panel " + classes, [node("header", "panel-head", [
    iconName && node("span", "panel-icon", icon(iconName)),
    node("div", "panel-heading", [node("h2", "", title), note && node("p", "", note)]), actions,
  ]), children]);
}
function emptyState(mark, title, text) {
  return node("div", "empty-state", [node("span", "empty-art", icon(mark)), node("strong", "", title), text && node("p", "", text)]);
}
function notice(text, warning = false) {
  return node("div", "notice " + (warning ? "tone-warning" : "tone-neutral"),
    [icon(warning ? "alert" : "info"), node("div", "", text)], { role: warning ? "alert" : "status" });
}
function skeleton(lines = 4) {
  return node("div", "skeleton", Array.from({ length: lines }, () => node("span")), { "aria-hidden": "true" });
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
function segmented(options, selected, callback, accessibleName, attributes = () => ({})) {
  const controls = options.map(([key, title]) => button(title, "segment", () => {
    for (const control of controls) control.setAttribute("aria-pressed", String(control.dataset.value === key));
    callback(key);
  }, { "aria-pressed": String(selected === key), "data-value": key, ...attributes(key) }));
  return node("div", "segmented", controls, { role: "group", "aria-label": accessibleName });
}
function table(columns, rows, { className = "", makeRow, caption } = {}) {
  return node("div", "table-scroll", node("table", "data-table " + className, [
    caption && node("caption", "sr-only", caption),
    node("thead", "", node("tr", "", columns.map(column => node("th", "", column.header || column.label || column,
      { scope: "col", "aria-sort": column.sort })))),
    node("tbody", "", rows.map((row, index) => {
      const element = node("tr", "", row.map((value, i) => node("td", "", value, { "data-column": columns[i].label || columns[i] })));
      if (makeRow) makeRow(element, index);
      return element;
    })),
  ]));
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
  if (!rank) return node("span", "risk risk-unknown", [icon("minus"), "Unknown"],
    { title: "The available evidence does not establish a risk level.",
      "aria-label": "Unknown risk. The available evidence does not establish a risk level." });
  const shapes = [0, 1, 2].map(i => chartBar(i * 12, 2, 9, 8, i < rank ? "risk-fill" : "chart-track"));
  return node("span", "risk risk-" + risk, [chart("0 0 33 12", label(risk) + " risk, level " + rank + " of 3", shapes, "risk-meter"), label(risk)]);
}
function modelPanel(model) {
  return panel("Vehicle damage model", [
    node("div", "model-state", [node("span", "status-dot " + (model?.status === "configured" ? "is-ready" : "is-idle")),
      node("strong", "", label(model?.status || "unavailable"))]),
    node("p", "muted", model?.message || "Model capability information is unavailable."),
    model?.revision && kv([["Model", model.model_id], ["Revision", model.revision], ["Device", model.device]]),
  ], { iconName: "cpu", classes: "capability" });
}


// Dashboard and review queue
function metric(name, value, detail, mark, graphic = null) {
  const display = node("strong", "metric-value", isNumber(value) ? number.format(value) : value);
  if (isNumber(value) && value > 0 && !motion.matches) {
    const start = performance.now();
    const animate = now => {
      if (!display.isConnected) return;
      const progress = clamp((now - start) / 280);
      display.textContent = number.format(Math.round(value * (1 - (1 - progress) ** 3)));
      if (progress < 1 && !motion.matches) requestAnimationFrame(animate);
      else display.textContent = number.format(value);
    };
    display.setAttribute("aria-label", number.format(value));
    requestAnimationFrame(animate);
  }
  return node("section", "metric", [
    node("div", "metric-heading", [node("span", "metric-icon", icon(mark)), node("h2", "", name)]),
    node("div", "metric-body", [display, graphic]), node("small", "", detail),
  ]);
}

const filters = [["all", "All"], ["covered", "Covered"], ["not_covered", "Not covered"],
  ["human_review", "Needs review"], ["processing", "Processing"]];
const riskRanks = { high: 3, elevated: 2, low: 1 };
function compareAttention(a, b) {
  return (riskRanks[b.risk] || 0) - (riskRanks[a.risk] || 0) ||
    (b.incident_date || "").localeCompare(a.incident_date || "") || a.claim_id.localeCompare(b.claim_id);
}
function reviewState(row) {
  if (row.review_outcome) return pill(row.review_outcome);
  if (row.review_pending) return pill("human_review", "Awaiting review");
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
    node("div", "claim-cell", [node("span", "claim-icon", icon("file")), node("div", "", [
      link(row.claim_id, caseHref(row.id), "claim-link"), node("small", "", [
        row.incident_date ? row.incident_date + " · " : "", row.fixture ? "Official fixture" : "Test dossier",
      ]),
    ])]), pill(row.outcome || row.phase), riskMeter(row.risk),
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
    }) : emptyState("search", "No matching claims", "Adjust the search or choose a different filter."));
    if (focusSort) filterSlot.querySelector("[data-sort='" + focusSort + "']")?.focus();
  }
  query.addEventListener("input", () => { state.activity.query = query.value; paint(); });
  paint();
  return panel("Claim activity", [
    node("div", "activity-toolbar", [segmented(filters, state.activity.filter, key => { state.activity.filter = key; paint(); }, "Filter claims by decision"),
      node("div", "input-icon", [icon("search"), query])]), filterSlot, count,
  ], { iconName: "file", classes: "activity-panel" });
}
function decisionFunnel(total, decided, automatic, manual, verified) {
  const bars = [["Total claims", total], ["Proposal issued", decided], ["Automatic", automatic],
    ["Sent to human review", manual], ["Citation-verified", verified]];
  const shapes = bars.map(([, count], index) =>
    chartBar(0, index * 18 + 4, 230 * (ratio(count, total) || 0), 8, "funnel-step step-" + index));
  const graphic = chart("0 0 230 90", bars.map(([name, count]) => name + ": " + count).join(", "), shapes, "funnel-chart");
  graphic.setAttribute("preserveAspectRatio", "none");
  return panel("Decision funnel", [
    node("div", "funnel", [node("div", "funnel-labels", bars.map(([name]) => node("span", "", name))), graphic,
      node("div", "funnel-counts", bars.map(([, count]) => node("strong", "", number.format(count))))]),
    node("p", "panel-footnote", "Automatic and human review are separate routes. Citation checks span both."),
  ], { iconName: "layers" });
}
function dashboard(data) {
  const rows = data.claims;
  const decided = rows.filter(row => row.outcome);
  const auto = decided.filter(row => row.route === "automatic").length;
  const queue = rows.filter(row => row.review_pending).sort(compareAttention);
  const verified = decided.filter(row => row.citation === "valid").length;
  const breakdown = ["covered", "not_covered", "human_review"].map(key => [key, rows.filter(row => row.outcome === key).length]);
  const counts = [
    metric("Total claims", rows.length, decided.length + " with an automated proposal", "file", ring(ratio(decided.length, rows.length))),
    metric("Automatic decisions", auto, decided.length ? percent(auto / decided.length) + " of issued proposals" : "No proposals issued", "check", ring(ratio(auto, decided.length))),
    metric("In review queue", queue.length, "Awaiting a separate reviewer outcome", "inbox", ring(ratio(queue.length, rows.length))),
    metric("Verified citations", verified, decided.length ? percent(verified / decided.length) + " of issued proposals passed checks" : "No proposals to check", "shield", ring(ratio(verified, decided.length))),
  ];
  return [heading("Claims overview", "Follow coverage decisions from the original evidence through human review.",
    [link([icon("plus-circle"), "New claim"], "#submit", "button primary")]),
  node("div", "stats", counts),
  node("div", "dashboard-grid", [
    node("div", "stack", [decisionFunnel(rows.length, decided.length, auto, breakdown[2][1], verified), activity(rows)]),
    node("aside", "stack", [
      panel("Decision breakdown", [donut(breakdown, rows.length),
        node("div", "legend", breakdown.map(([key, count]) =>
          node("div", "legend-row", [pill(key), node("strong", "", number.format(count))]))),
        decided.length !== rows.length && node("p", "panel-footnote", (rows.length - decided.length) + " without an issued proposal"),
      ], { iconName: "bar-chart" }),
      panel("Needs attention", queue.length ? node("ul", "attention", queue.map(row => node("li", "", [
        link([node("span", "", row.claim_id), riskMeter(row.risk), icon("chevron-right")], caseHref(row.id), "attention-link"),
      ]))) : emptyState("inbox", "Review queue is clear", "New review cases appear here."),
      { iconName: "inbox", actions: link("View queue", "#review") }),
      modelPanel(data.model),
    ]),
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
      node("div", "claim-cell", [node("span", "claim-icon", icon("file")), node("div", "", [
        link(row.claim_id, caseHref(row.id), "claim-link"), node("small", "", row.incident_date || "Incident date unavailable"),
      ])]), pill(row.outcome), riskMeter(row.risk), reviewState(row),
      link(["Open", icon("chevron-right")], caseHref(row.id), "button small"),
    ]))) : emptyState("inbox", key === "closed" ? "No closed reviews" : "Nothing awaiting review",
      key === "closed" ? "Completed reviewer outcomes appear here." : "Claims routed to a reviewer appear here."));
  }
  show(state.review);
  return [heading("Human review queue", "Inspect the original automated proposal and record a separate reviewer outcome.",
    [link([icon("arrow-left"), "All claims"], "#dashboard", "button")]),
    panel("Review cases", [segmented([["awaiting", "Awaiting (" + active.length + ")"], ["closed", "Closed (" + closed.length + ")"]],
      state.review, show, "Review status", key => ({ "data-review": key })), entries], { iconName: "inbox" })];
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
function attachmentsInput() {
  const input = node("input", "file-input", null, { type: "file", multiple: true, accept: ".pdf,.txt,.jpg,.jpeg,.png",
    "aria-describedby": "file-limits file-errors", "aria-label": "Choose attachments" });
  const list = node("ul", "file-list");
  const error = node("ul", "file-error field-error", null, { id: "file-errors", "aria-live": "polite" });
  const limits = node("div", "", null, { id: "file-limits" });
  const zone = node("div", "drop-zone", [icon("upload"), node("strong", "", "Drop files here or choose attachments"),
    node("small", "", "TXT, PDF, JPEG or PNG · 4 MiB per file"), input]);
  function setFiles(files) {
    const transfer = new DataTransfer();
    files.forEach(file => transfer.items.add(file));
    input.files = transfer.files;
    update();
  }
  function problems(files) {
    const size = files.reduce((sum, file) => sum + file.size, 0);
    return [files.length > 6 && "Choose up to 6 files.", size > 10 * MIB && "The combined size exceeds 10 MiB.",
      ...files.map(file => file.size === 0 ? file.name + " is empty." : file.size > 4 * MIB ? file.name + " exceeds 4 MiB." :
        !/\.(pdf|txt|jpe?g|png)$/i.test(file.name) ? file.name + " has an unsupported format." : null)].filter(Boolean);
  }
  function update() {
    const files = [...input.files];
    const size = files.reduce((sum, file) => sum + file.size, 0);
    const errors = problems(files);
    list.replaceChildren(...files.map((file, index) => node("li", "file-chip", [
      icon(/\.(png|jpe?g)$/i.test(file.name) ? "image" : "file"), node("span", "file-name", file.name),
      node("small", "muted", fileSize(file.size)), button(icon("x"), "icon-button", () => {
        setFiles(files.filter((_, current) => current !== index));
        (list.querySelectorAll("button")[Math.min(index, files.length - 2)] || input).focus();
      }, { "aria-label": "Remove " + file.name }),
    ])));
    error.replaceChildren(...errors.map(message => node("li", "", message)));
    input.setCustomValidity(errors[0] || "");
    if (errors.length) input.setAttribute("aria-invalid", "true"); else input.removeAttribute("aria-invalid");
    limits.className = "attachment-limits " + (errors.length ? "tone-danger" : files.length >= 5 || size >= 8 * MIB ? "tone-warning" : "");
    limits.replaceChildren(node("div", "limit-label", [node("span", "", files.length + "/6 files"),
      node("span", "", (size / MIB).toFixed(1) + " of 10 MiB")]),
      node("div", "limit-bars", [meter(files.length, { max: 6, description: files.length + " of 6 files" }),
        meter(size, { max: 10 * MIB, description: (size / MIB).toFixed(1) + " of 10 MiB" })]));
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
  return { input, view: node("div", "attachment-controls", [zone, limits, list, error]) };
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
  return node("section", "form-section", [node("h3", "", title), children]);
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
  const files = attachmentsInput();
  const consent = node("input", "", null, { id: "authorized", type: "checkbox", required: true, "aria-describedby": "authorized-error" });
  const status = node("div", "submit-status", "", { "aria-live": "polite" });
  const save = node("button", "button primary", ["Validate and process", icon("chevron-right")], { type: "submit" });
  const form = node("form", "dossier-form", [
    formSection("Incident", [field("Incident date", date), fieldError("incident-date"), incident]),
    formSection("Description", [field("Incident description", description), descriptionCount, fieldError("incident-description")]),
    formSection("Declared estimate", [field("Amount (optional)", node("div", "currency-field", [node("span", "", "EUR"), amount])),
      fieldError("declared-amount")]),
    formSection("Attachments", files.view),
    formSection("Confirmation", [node("label", "consent", [consent, "I confirm that this dossier contains only authorized synthetic or test data."]),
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
  return [heading("Submit a claim", "Prepare an authorized test dossier for evidence extraction and coverage review.",
    [link([icon("arrow-left"), "All claims"], "#dashboard", "button")]),
  node("div", "form-grid", [
    panel("Claim details", form, { iconName: "file", classes: "form-panel" }),
    node("aside", "stack", [panel("Local demonstration policy", [
      node("strong", "policy-id", policy.policy_id),
      kv([["Coverage", policy.coverage.map(label).join(", ")], ["Effective from", policy.effective_from],
        ["Effective to", policy.effective_to], ["Deductible", money.format(policy.deductible_eur)]]),
      notice("Missing or conflicting evidence may send the dossier to review."),
    ], { iconName: "shield", classes: "policy-ticket" }), modelPanel(state.dashboard.model)]),
  ])];
}


// Dossier evidence and sources
function references(ids, openEvidence) {
  if (!ids?.length) return null;
  return node("div", "references", ids.map(id => {
    const caption = id.length > 18 ? id.slice(0, 11) + "…" + id.slice(-4) : id;
    return [button([icon("link"), node("code", "", caption)], "proof-ref",
      () => openEvidence(id), { "aria-label": "Inspect evidence " + id, title: id }), node("code", "print-ref", id)];
  }));
}
function evidenceDetails(row) {
  const confidenceDescription = label(row.confidence_basis) + " confidence " + percent(row.confidence);
  return node("div", "evidence-detail", [
    row.claim && node("p", "evidence-statement", row.claim),
    kv([["Evidence ID", node("code", "", row.evidence_id)], ["Source reference", node("code", "", available(row.source_ref))],
      ["Method", label(row.extraction_method)], ["Confidence basis", label(row.confidence_basis)],
      ["Confidence", node("div", "confidence", [node("strong", "", percent(row.confidence)),
        meter(row.confidence, { description: confidenceDescription })])]]),
    Object.keys(row.attributes || {}).length ? node("section", "evidence-fields", [
      node("h3", "", "Structured attributes"), kv(Object.entries(row.attributes).map(([key, value]) => [label(key), value])),
      node("details", "raw-json", [node("summary", "", "View raw JSON"),
        node("pre", "pre", JSON.stringify(row.attributes, null, 2))]),
    ]) : emptyState("layers", "No structured attributes"),
  ]);
}
function evidenceList(evidence, openEvidence) {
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
            node("strong", "", Object.keys(row.attributes || {}).map(label).join(", ") || label(row.source_type)),
            node("code", "", row.evidence_id),
          ]), node("span", "evidence-confidence", [percent(row.confidence), meter(row.confidence, { description: "Confidence " + percent(row.confidence) })])]),
          evidenceDetails(row),
          button([icon("eye"), "Open evidence drawer"], "button small", () => openEvidence(row.evidence_id)),
        ], { id: row.evidence_id }))])) : [emptyState("layers", "No matching evidence", evidence.length ? "Try a different source filter or search." : "No evidence was recorded for this dossier.")]));
  }
  search.addEventListener("input", update);
  update();
  return panel("EvidenceStore", [
    node("div", "activity-toolbar", [
      segmented([["all", "All sources"], ...kinds.map(kind => [kind, label(kind)])], source, kind => { source = kind; update(); }, "Evidence source"),
      node("div", "input-icon", [icon("search"), search]),
    ]), response, results,
  ], { iconName: "layers" });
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
function decisionDetails(decision, byId, openEvidence) {
  const reasons = decision.reasons || [];
  const clauses = decision.applicable_clauses || [];
  const findings = decision.unresolved_issues || [];
  return node("div", "stack", [
    panel("Decision reasoning", reasons.length ? node("ol", "reason-chain", reasons.map((reason, i) => node("li", "", [
      node("span", "reason-number", String(i + 1).padStart(2, "0"), { "aria-hidden": "true" }),
      node("div", "", [node("p", "", reason.explanation), references(reason.evidence_ids, openEvidence)]),
    ]))) : emptyState("link", "No reasoning was recorded"), { iconName: "link" }),
    panel("Financial calculation", decision.amounts ? waterfall(decision.amounts) :
      emptyState("file", "No supported amount", "The available evidence does not establish a financial calculation."), { iconName: "bar-chart" }),
    panel("Applicable policy clauses", clauses.length ? node("div", "clause-list", clauses.map(clause => {
      const row = byId.get(clause.evidence_id);
      return node("details", "clause " + (clause.used_in_decision ? "is-cited" : ""), [
        node("summary", "", [icon("chevron-right"), node("code", "", clause.clause_id),
          node("strong", "", row?.attributes?.clause_title || label(clause.topic)),
          clause.used_in_decision && pill("valid", "Cited in decision")]),
        node("div", "clause-body", [node("p", "", row?.attributes?.clause_text || "Source text unavailable."),
          kv([["Source reference", node("code", "", available(clause.source_ref))], ["Policy version", clause.policy_version]]),
          references([clause.evidence_id], openEvidence)]),
      ], { open: clause.used_in_decision ? "" : null });
    })) : emptyState("file", "No applicable clause was established"), { iconName: "file" }),
    panel("Contradictions and missing evidence", findings.length ? node("ul", "findings", findings.map(item =>
      node("li", "finding tone-" + (statusStyles[item.kind]?.[0] || "neutral"), [pill(item.kind),
        node("strong", "", label(item.code)), references(item.evidence_ids, openEvidence)]))) :
      emptyState("check", "No unresolved finding was recorded"), { iconName: "alert" }),
  ]);
}
function fraudPanel(fraud, openEvidence) {
  return panel("Fraud assessment", fraud ? [
    node("div", "fraud-heading", [riskMeter(fraud.risk_level), node("small", "muted", label(fraud.assessment_status))]),
    gauge(fraud.decision_risk_score, fraud.review_threshold),
    node("div", "fraud-threshold", [node("span", "", "Review threshold"), node("strong", "", percent(fraud.review_threshold))]),
    node("p", "panel-footnote", "Rule-based indicators, not a calibrated probability."),
    fraud.signal_details?.length ? node("div", "fraud-signals", [node("h3", "", "Signal contributions"),
      fraud.signal_details.map(signal => node("div", "signal", [
        node("strong", "", label(signal.code)),
        meter(signal.contribution, { threshold: signal.weight,
          description: "Contribution " + percent(signal.contribution) + ". Weight " + percent(signal.weight) }),
        node("div", "signal-labels", [node("span", "", "Weight " + percent(signal.weight)),
          node("span", "", "Contribution " + percent(signal.contribution))]),
        references(signal.evidence_ids, openEvidence),
      ])),
    ]) : node("p", "panel-footnote", "No fraud signal contributions were recorded."),
    fraud.unassessed_dimensions?.length > 0 && node("div", "unassessed", [
      node("h3", "", "Unassessed"), node("div", "chip-row", fraud.unassessed_dimensions.map(key => chip(label(key)))),
    ]),
  ] : emptyState("shield", "No verified assessment"), { iconName: "shield", classes: "fraud-panel" });
}
function pipelinePanel(stages, record) {
  return panel("Pipeline stages", [
    stages.length ? node("ol", "timeline", stages.map(stage => node("li", "", [
      node("span", "timeline-icon " + (stage.status === "completed" ? "tone-success" : "tone-neutral"),
        icon(stage.specialist === "image" ? "image" : "file")),
      node("div", "", [node("div", "timeline-heading", [node("strong", "", label(stage.specialist)), pill(stage.status)]),
        stage.issues?.length > 0 && node("ul", "stage-issues", stage.issues.map(issue => node("li", "", issue.message || label(issue.code))))]),
    ]))) : emptyState("layers", "No specialist stages available"),
    node("p", "panel-footnote", (record.fixture ? "Fixture batch" : "Dossier") + " elapsed time · " + duration(record.seconds)),
  ], { iconName: "layers" });
}

function inferenceStatus(run, media) {
  if (media === "image/svg+xml") return "Synthetic illustration. No computer vision inference.";
  if (!run) return "No inference result is available for this image.";
  if (run.status === "completed" && !run.detection_count) return "No detections above the configured threshold. Damage may still be present.";
  if (run.status === "completed") return run.detection_count + " model " + (run.detection_count === 1 ? "detection" : "detections") +
    " · " + run.model_id + " · " + run.revision;
  return label(run.status) + (run.model_id ? " · " + run.model_id : "");
}
function imageView(source, predictions, openEvidence) {
  const image = node("img", "", null, { src: source.url, alt: "Source image " + source.name, loading: "lazy", decoding: "async" });
  const attrs = predictions[0]?.attributes;
  const canvas = attrs && node("canvas", "", null, { width: attrs.image_width, height: attrs.image_height, "aria-hidden": "true" });
  const frame = node("div", "image-frame", [image, canvas]);
  const viewport = node("div", "image-viewport", frame);
  let zoom = 1;
  let overlay = Boolean(canvas);
  let highlighted = -1;
  function paint() {
    if (!canvas) return;
    canvas.hidden = !overlay;
    const ctx = canvas.getContext("2d");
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
  image.addEventListener("load", paint);
  image.addEventListener("error", () => viewport.replaceChildren(notice("The original image could not be loaded.", true)));
  const zoomLabel = node("span", "zoom-value", "100%", { "aria-live": "polite" });
  function scale(value) {
    zoom = Math.min(3, Math.max(1, value));
    frame.style.setProperty("--zoom", zoom * 100 + "%");
    viewport.classList.toggle("zoomed", zoom !== 1);
    zoomLabel.textContent = percent(zoom);
  }
  return node("div", "source-image", [
    node("div", "image-controls", [
      button(icon("minus"), "icon-button", () => scale(zoom - .25), { "aria-label": "Zoom out" }), zoomLabel,
      button(icon("plus"), "icon-button", () => scale(zoom + .25), { "aria-label": "Zoom in" }),
      button("Fit", "button small", () => scale(1)), canvas && button([icon("eye"), "Overlay"], "button small",
        event => { overlay = !overlay; event.currentTarget.setAttribute("aria-pressed", String(overlay)); paint(); },
        { "aria-pressed": "true" }),
    ]), viewport,
    predictions.length > 0 && node("div", "detections", [
      node("h3", "", "Detection legend"),
      table(["Box", "Detection", "Model score", "Evidence"], predictions.map((row, i) => [
        node("span", "box-label", i + 1), label(row.attributes.damage_label), percent(row.confidence),
        button([icon("link"), "Inspect evidence"], "button small", () => openEvidence(row.evidence_id),
          { "aria-label": "Inspect detection evidence " + row.evidence_id }),
      ]), { className: "mobile-table", makeRow(element, index) {
        for (const event of ["pointerenter", "focusin"]) element.addEventListener(event, () => { highlighted = index; paint(); });
        for (const event of ["pointerleave", "focusout"]) element.addEventListener(event, () => { highlighted = -1; paint(); });
      } }),
    ]),
  ]);
}
function sourcesView(record, evidence, stages, openEvidence) {
  const viewer = node("div", "source-viewer");
  const download = node("div", "source-actions");
  const sources = record.sources || [];
  const selector = node("select", "", options([["form", "Original claim form"], ...sources.map((source, index) => [String(index), source.name])]),
    { "aria-label": "Choose original source" });
  function show() {
    viewer.replaceChildren(); download.replaceChildren();
    if (selector.value === "form") {
      viewer.append(record.form ? kv(Object.entries(record.form).map(([key, value]) => [label(key), value])) :
        emptyState("file", "Original form unavailable"));
      return;
    }
    const source = sources[Number(selector.value)];
    const records = evidence.filter(row => row.source_ref?.startsWith(source.locator + "#"));
    download.append(link([icon("download"), "Download original"], source.url + "?download=1", "button small"));
    if (source.role === "image") {
      const inference = stages.flatMap(stage => stage.inferences || []).find(item => item.source_ref === source.locator);
      const currentDigest = state.info.damage_model?.manifest_sha256 || null;
      const previousDigest = record.data?.damage_model?.manifest_sha256 || null;
      const historical = inference && (previousDigest !== currentDigest || (inference.outcome?.model_id && !currentDigest));
      const predictions = historical ? [] : records.filter(row => row.extraction_method === "vehicle_detector" &&
        Array.isArray(row.attributes?.box_xyxy) && isNumber(row.attributes.image_width) && isNumber(row.attributes.image_height));
      viewer.append(notice(source.media_type !== "image/svg+xml" && historical ?
        "Historical inference. Submit the raster again to run the current model." : inferenceStatus(inference?.outcome, source.media_type)),
        imageView(source, predictions, openEvidence));
    } else if (source.media_type === "text/plain") {
      const text = node("pre", "pre", "Loading document…");
      viewer.append(text);
      fetch(source.url).then(response => {
        if (!response.ok) throw new Error("The original could not be safely verified.");
        return response.text();
      }).then(value => { text.textContent = value.slice(0, 20000) + (value.length > 20000 ? "\nPreview truncated. Download to inspect the complete source." : ""); })
        .catch(error => { text.textContent = error.message; });
    } else {
      viewer.append(node("iframe", "pdf", null, { src: source.url, sandbox: "", title: "PDF preview " + source.name, loading: "lazy" }));
      viewer.append(node("p", "muted", "If your browser blocks the PDF preview, download the original or inspect the extracted fields below."));
    }
    if (source.role === "document" && records.length) viewer.append(node("section", "extracted-fields", [
      node("h3", "", "Extracted fields"),
      ...records.map(row => node("div", "extracted-row", [node("code", "", row.source_ref),
        kv(Object.entries(row.attributes || {}).map(([key, value]) => [label(key), value])),
        references([row.evidence_id], openEvidence)])),
    ]));
  }
  selector.addEventListener("change", show);
  show();
  return panel("Original sources", [node("div", "source-toolbar", [selector, download]), viewer], { iconName: "file" });
}

function reviewPanel(record, decision) {
  const historyBody = node("div");
  function history() {
    historyBody.replaceChildren((record.reviews || []).length ? node("ol", "history-list", record.reviews.map(item =>
      node("li", "history", [
        node("div", "history-head", [pill(item.outcome), node("time", "muted", new Date(item.recorded_at).toLocaleString(),
          { datetime: item.recorded_at }), item.reviewer && node("small", "muted", item.reviewer)]),
        node("p", "", item.justification),
      ]))) : emptyState("clock", "No reviewer outcome has been recorded"));
  }
  history();
  const historyPanel = panel("Review history", historyBody, { iconName: "clock" });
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
      status.textContent = "Reviewer outcome recorded.";
      toast("Reviewer outcome saved separately from the automated proposal.", "success");
      refreshDashboard().catch(() => toast("The review is saved. The queue count could not refresh.", "warning"));
    } catch (error) { status.replaceChildren(notice(error.message, true)); }
    finally { save.disabled = false; save.replaceChildren(icon("check"), "Record reviewer outcome"); }
  });
  return node("div", "stack", [panel("Review this claim", [
    notice("The automated proposal and evidence are preserved."),
    node("div", "chip-row", (decision.review_reasons || []).map(code => chip(label(code)))), form,
  ], { iconName: "inbox" }), historyPanel]);
}

function verdict(record, decision) {
  const report = "/api/claims/" + encodeURIComponent(record.id) + "/report";
  const [tone, mark] = statusStyles[decision.outcome] || ["neutral", "info"];
  return node("header", "verdict", [
    node("div", "verdict-meta", [
      node("div", "verdict-identity", [node("a", "icon-button back-control", icon("arrow-left"),
        { href: "#dashboard", "aria-label": "Back to claims overview" }), node("h1", "", record.claim_id, { tabindex: "-1" }),
        chip(record.fixture ? "Official fixture" : "Test dossier")]),
      node("div", "actions", [
        button([icon("copy"), node("span", "", "Copy claim ID")], "button", () => copyText(record.claim_id, "Claim ID copied."),
          { "aria-label": "Copy claim ID" }),
        link([icon("download"), "Download decision report"], report, "button primary report-link"),
      ]),
    ]),
    node("div", "verdict-band tone-" + tone, [
      node("span", "verdict-emblem", icon(mark)),
      node("div", "verdict-text", [
        node("div", "verdict-title-row", [node("h2", "verdict-title", label(decision.outcome)), pill(decision.route),
          pill(decision.decision_confidence?.level, "Confidence: " + label(decision.decision_confidence?.level))]),
        decision.explanation && node("p", "verdict-explanation", decision.explanation),
      ]),
    ]),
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
        { "aria-current": index === phaseIndex ? "step" : null }))), skeleton(3),
    ], { iconName: "layers" }) : panel("Dossier needs attention",
      [notice(caption, true), link("Return to claims overview", "#dashboard")], { iconName: "alert" }),
    record.form && panel("Submitted form", kv(Object.entries(record.form).map(([key, value]) => [label(key), value])), { iconName: "file" }),
  ];
}
function claimPage(record) {
  const root = record.data;
  if (!root?.decision) return processingPage(record);
  const decision = root.decision;
  const store = root.analysis?.validated_evidence_store;
  const evidence = (store || root.execution?.evidence_store_draft)?.evidences || [];
  const stages = root.execution?.stages || [];
  const byId = new Map(evidence.map(row => [row.evidence_id, row]));
  function openEvidence(id) {
    const row = byId.get(id);
    drawer("Evidence", row ? [
      evidenceDetails(row), button([icon("copy"), "Copy evidence ID"], "button", () => copyText(id, "Evidence ID copied.")),
    ] : [notice("This evidence ID is not present in the loaded dossier.", true), node("code", "", id)]);
  }
  const renderTab = {
    Decision: () => decisionDetails(decision, byId, openEvidence),
    Evidence: () => evidenceList(evidence, openEvidence),
    Sources: () => sourcesView(record, evidence, stages, openEvidence),
    Review: () => reviewPanel(record, decision),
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
    const control = button(name, "", () => show(name), { role: "tab", id: "tab-" + name, "aria-controls": "panel-" + name });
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
    for (const name of ["Decision", "Evidence", "Review"]) {
      const slot = panels.get(name);
      if (!slot.childElementCount) slot.append(renderTab[name]());
    }
  };
  return [verdict(record, decision), citationStrip(decision, store, openEvidence),
    root.state === "invalid_input" && notice("The dossier did not pass input validation. Review the issues below.", true),
    issues.length > 0 && node("ul", "input-issues", issues.map(issue => node("li", "", notice(issue.message || label(issue.code), true)))),
    node("div", "detail-grid", [node("div", "detail-main", [tabbar, slots]),
      node("aside", "stack", [fraudPanel(decision.fraud, openEvidence), pipelinePanel(stages, record)])]),
  ];
}


// Evaluation
const suiteNames = { official_development: "Official development", independent_synthetic: "Published synthetic",
  audit_regression: "Audit regression", fresh_synthetic: "Prior holdout", final_holdout: "Final prospective holdout",
  unlabeled_official_demo: "Official demo" };
const metricHelp = {
  "Accuracy": "Share of labeled cases whose decision matched the expected outcome.",
  "Macro F1": "Mean of the outcome classes’ F1 scores. Each class carries the same weight.",
  "Review recall": "Share of cases expected to go to human review that were routed there.",
  "Report checks": "The artifact’s semantic support field combines structured decision and citation checks. Independent semantic validation is separate.",
  "Wrong approvals / denials": "Automatic approvals or denials the benchmark classified as unsupported.",
};
function metricColumn(name) {
  return { label: name, header: metricHelp[name] ? node("span", "metric-tip", [name, icon("info")],
    { tabindex: "0", "aria-label": name + ". " + metricHelp[name], "data-tip": metricHelp[name] }) : name };
}
function heat(value) {
  const element = node("span", "heat", percent(value));
  if (isNumber(value)) element.style.setProperty("--strength", Math.round(clamp(value) * 15) + "%");
  return element;
}
function latencyRange(median, p95, max) {
  const caption = duration(median) + " median · " + duration(p95) + " p95";
  return node("div", "latency-range", [node("span", "", caption), meter(p95, { max, threshold: median, description: caption })]);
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
  const timeRange = latencies.length ? Math.min(...latencies).toFixed(2) + "–" + Math.max(...latencies).toFixed(2) + " s" : "Unavailable";
  const latencyMax = Math.max(1, ...suites.map(row => row.p95_cli_seconds).filter(isNumber));
  const estimates = labeled.some(row => isNumber(costs?.estimated_batch_eur?.[row.key]));
  const columns = ["Dataset", "n", "Accuracy", "Macro F1", "Automatic", "Review rate", "Review recall",
    "Wrong approvals / denials", "Citations", "Report checks", "Median / p95", ...(estimates ? ["Estimate"] : [])].map(metricColumn);
  const rows = labeled.map(row => [
    node("strong", "suite-name", row.name), number.format(row.labeled_claims_per_run), heat(row.metrics.accuracy),
    heat(row.metrics.macro_f1), percent(row.metrics.automatic_decision_coverage), percent(row.metrics.human_review_rate),
    heat(row.metrics.per_class?.human_review?.recall),
    isNumber(row.metrics.unsupported_approvals) && isNumber(row.metrics.unsupported_denials) ?
      row.metrics.unsupported_approvals + " / " + row.metrics.unsupported_denials : "Unavailable",
    heat(row.metrics.citation_validity_rate), percent(row.metrics.semantic_support_rate),
    latencyRange(row.median_cli_seconds, row.p95_cli_seconds, latencyMax),
    ...(estimates ? [isNumber(costs.estimated_batch_eur[row.key]) ? "€" + costs.estimated_batch_eur[row.key].toFixed(5) : "Unavailable"] : []),
  ]);
  const fraudRows = suites.filter(row => row.metrics.fraud_risk);
  const modelStats = data.model?.evaluation;
  return [heading("Evaluation", "Inspect benchmark outcomes, sample sizes, and the resources behind each run."),
    node("div", "stats evaluation-stats", [
      metric("Labeled cases evaluated", sampleCount || "Unavailable", labeled.length ? "Sum of cases across labeled suites" : "No labeled suites loaded", "layers"),
      metric("Citation validity", percent(citationRate), "Case-weighted across labeled suites", "shield", ring(citationRate)),
      metric("Wrong approvals / denials", pairs, "Sum reported by labeled suites", "alert"),
      metric("Median CLI latency", timeRange, "Range of suite medians per CLI batch", "clock"),
    ]),
    node("div", "evaluation-layout stack", [
      panel("Coverage and routing", [
        labeled.length ? table(columns, rows, { className: "mobile-table evaluation-table", caption: "Coverage and routing by labeled evaluation suite" }) :
          emptyState("bar-chart", "No labeled evaluation suites available"),
        unlabeled.length > 0 && node("div", "unlabeled", unlabeled.map(row => node("div", "", [
          node("strong", "", row.name), pill("unknown", "Unlabeled"),
          node("span", "muted", "Runtime only · " + duration(row.median_cli_seconds) + " median · " + duration(row.p95_cli_seconds) + " p95"),
        ]))),
        sizes.length > 0 && node("aside", "reading", [icon("info"), node("div", "", [
          node("strong", "", "Reading these results"), node("p", "",
            "Labeled suites contain " + Math.min(...sizes) + (Math.min(...sizes) === Math.max(...sizes) ? "" : " to " + Math.max(...sizes)) +
            " cases each. A perfect score on these samples does not establish performance on real claims."),
        ])]),
      ], { iconName: "bar-chart", note: report ? report.runs + " runs per set · " + report.revision : "No evaluation artifact loaded" }),
      node("div", "evaluation-pair", [
        panel("Fraud-risk evaluation", fraudRows.length ? [
          table(["Dataset", "Labeled observations", "Accuracy", "Macro F1"], fraudRows.map(row => [
            row.name, available(row.metrics.fraud_risk.labeled), percent(row.metrics.fraud_risk.accuracy),
            percent(row.metrics.fraud_risk.macro_f1),
          ]), { className: "mobile-table" }),
          node("div", "fraud-comparison", fraudRows.map(row => node("div", "", [
            node("div", "limit-label", [node("span", "", row.name),
              node("span", "", "Macro F1 " + percent(row.metrics.fraud_risk.macro_f1))]),
            meter(row.metrics.fraud_risk.macro_f1, { description: row.name + " fraud-risk Macro F1 " + percent(row.metrics.fraud_risk.macro_f1) }),
          ]))),
        ] : emptyState("shield", "No labeled fraud-risk results available"), { iconName: "shield" }),
        panel("Real vehicle image model", modelStats ? [
          kv([["Split", modelStats.split], ["Images", modelStats.images], ["Revision", data.model.revision]]),
          kv(Object.entries(modelStats.metrics).map(([key, value]) => [label(key), percent(value)])),
        ] : emptyState("cpu", "No verified real-image evaluation", data.model?.message), { iconName: "image" }),
      ]),
      panel("Resources and estimated cost", node("div", "resource-grid", [
        ["Image worker memory ceiling", isNumber(resources?.image_worker_memory_mib) ? resources.image_worker_memory_mib + " MiB" : null, "cpu"],
        ["Image worker deadline", isNumber(resources?.image_worker_deadline_seconds) ? resources.image_worker_deadline_seconds + " s" : null, "clock"],
        ["Arbiter deadline", isNumber(resources?.arbiter_deadline_seconds) ? resources.arbiter_deadline_seconds + " s" : null, "shield"],
        ["Specialist workers per dossier", resources?.specialist_workers_per_claim, "layers"],
        ["Local audit store", isNumber(resources?.audit_store_bytes) ? number.format(Math.round(resources.audit_store_bytes / 1024)) + " KiB" : null, "file"],
        ["External API charges", isNumber(costs?.external_api_eur) ? money.format(costs.external_api_eur) : null, "link"],
        ["Compute estimate rate", isNumber(costs?.hourly_eur) ? money.format(costs.hourly_eur) + " / hour" : "Rate unconfigured", "bar-chart"],
      ].map(([title, value, mark]) => node("div", "resource", [icon(mark), node("small", "", title), node("strong", "", available(value))]))),
      { iconName: "cpu" }),
    ])];
}

// Workspace shell and routing
const pages = [["dashboard", "Claims overview", "grid"], ["submit", "Submit a claim", "plus-circle"],
  ["review", "Human review queue", "inbox"], ["evaluation", "Evaluation", "bar-chart"]];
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
  badge.textContent = count;
  badge.setAttribute("aria-label", count + " awaiting review");
}
function applyTheme(selected) {
  const theme = selected || (scheme.matches ? "dark" : "light");
  document.documentElement.dataset.theme = theme;
  document.querySelector('meta[name="theme-color"]').content = theme === "dark" ? "#0B1020" : "#F4F6FB";
  const control = document.querySelector("#theme-toggle");
  const next = theme === "dark" ? "light" : "dark";
  control.replaceChildren(icon(theme === "dark" ? "sun" : "moon"));
  control.setAttribute("aria-label", "Switch to " + next + " theme");
  control.title = "Switch to " + next + " theme";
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
function searchClaims() {
  if (document.querySelector("dialog[open]") || !state.dashboard) return;
  const controls = node("div", "palette-results", null, { role: "listbox", id: "palette-options", "aria-label": "Search results" });
  const query = node("input", "", null, { type: "search", placeholder: "Find a page or claim…", role: "combobox",
    "aria-label": "Find a page or claim", "aria-expanded": "true", "aria-controls": controls.id, autocomplete: "off" });
  const dialog = modal("palette", "Search claims", node("div", "palette-body", [
    node("div", "input-icon", [icon("search"), query]), controls,
    node("div", "palette-help", ["Use ↑ and ↓ to move", "Enter to open", "Esc to close"].map(hint => node("span", "", hint))),
  ]), document.activeElement);
  const items = [...pages.map(([key, title, mark]) => ({ title, mark, href: "#" + key, type: "Page" })),
    ...state.dashboard.claims.map(row => ({ title: row.claim_id, mark: "file", href: caseHref(row.id), type: label(row.outcome || row.phase) }))];
  let selection = 0;
  let results = [];
  function focusOption() {
    const active = controls.children[selection];
    for (const control of controls.querySelectorAll('[role="option"]')) control.setAttribute("aria-selected", String(control === active));
    if (active?.id) {
      query.setAttribute("aria-activedescendant", active.id);
      active.scrollIntoView({ block: "nearest" });
    } else query.removeAttribute("aria-activedescendant");
  }
  function go(item) {
    dialog.close();
    if (location.hash === item.href) content.querySelector("h1")?.focus();
    else location.hash = item.href;
  }
  function filter() {
    const text = query.value.trim();
    results = items.map(item => [item, fuzzy(text, item.title + " " + item.type)])
      .filter(([, score]) => score >= 0).sort((a, b) => b[1] - a[1]).map(([item]) => item);
    selection = 0;
    controls.replaceChildren(...(results.length ? results.map((item, index) => button([
      icon(item.mark), node("span", "", item.title), node("small", "", item.type), icon("chevron-right"),
    ], "palette-option", () => go(item), { id: "search-result-" + index, role: "option", tabindex: "-1" })) :
      [emptyState("search", "No results", "Try a claim ID or page name.")]));
    focusOption();
  }
  query.addEventListener("input", filter);
  query.addEventListener("keydown", event => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (results.length) selection = (selection + results.length + (event.key === "ArrowDown" ? 1 : -1)) % results.length;
      focusOption();
    } else if (event.key === "Enter" && results[selection]) { event.preventDefault(); go(results[selection]); }
  });
  filter();
  query.focus();
}

async function render({ navigate = false, poll = false } = {}) {
  const route = currentRoute();
  const renderId = ++state.renderId;
  const isCurrent = () => renderId === state.renderId && route.hash === currentRoute().hash;
  if (navigate) {
    for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
    state.signature = "";
    state.phase = null;
    window.scrollTo(0, 0);
    content.replaceChildren(node("p", "sr-only", "Loading page", { role: "status" }), skeleton(5));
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
    const pageClass = "page route-" + route.page + (navigate ? " is-entering" : "");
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
  document.querySelectorAll("[data-icon]").forEach(control => {
    control.title = control.querySelector("span").textContent;
    control.prepend(icon(control.dataset.icon));
  });
  document.querySelectorAll(".brand-mark").forEach(mark => mark.append(icon("brand")));
  const search = document.querySelector("#claim-search");
  const isApple = /Mac|iPhone|iPad/.test(navigator.platform);
  search.append(icon("search"), node("span", "search-label", "Search claims"), node("kbd", "", isApple ? "⌘ K" : "Ctrl K"));
  search.addEventListener("click", searchClaims);
  document.addEventListener("keydown", event => {
    if (event.defaultPrevented || event.isComposing || document.querySelector("dialog[open]")) return;
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k" ||
        event.key === "/" && !event.target.closest("input, textarea, select, [contenteditable]")) {
      event.preventDefault();
      searchClaims();
    }
  });
  let preference;
  try { preference = localStorage.getItem("vericlaim-theme"); } catch { /* Storage can be disabled. */ }
  if (!["light", "dark"].includes(preference)) preference = null;
  applyTheme(preference);
  scheme.addEventListener("change", () => { if (!preference) applyTheme(); });
  document.querySelector("#theme-toggle").addEventListener("click", () => {
    preference = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    applyTheme(preference);
    try { localStorage.setItem("vericlaim-theme", preference); } catch { /* Theme still applies for this session. */ }
  });
  document.querySelector(".skip-link").addEventListener("click", event => {
    event.preventDefault();
    (content.querySelector("h1") || content).focus();
  });
  window.addEventListener("scroll", () => {
    const header = content.querySelector(".verdict");
    if (header) {
      if (window.scrollY > 175) header.classList.add("is-compact");
      if (window.scrollY < 85) header.classList.remove("is-compact");
    }
  }, { passive: true });
  let printDetails = [];
  window.addEventListener("beforeprint", () => {
    state.preparePrint?.();
    printDetails = [...content.querySelectorAll("details:not([open]):not(.raw-json)")];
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
content.replaceChildren(node("p", "sr-only", "Loading the claims workspace", { role: "status" }), skeleton(5));
start();

