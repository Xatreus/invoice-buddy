const $ = (id) => document.getElementById(id);
const icons = {
  arrow: "M4 12h16m-6-6 6 6-6 6",
  grid: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  file: "M5 2h9l5 5v15H5z M14 2v6h5 M9 12h6 M9 16h4",
  stars: "M10 4q1 8 8 9-7 1-8 9-1-8-8-9 7-1 8-9z M19 2v6 M16 5h6",
  alert: "M12 3 2 21h20L12 3z M12 10v4 M12 17v.2",
  plus: "M5 12h14 M12 5v14",
  close: "M6 6l12 12 M18 6 6 18",
  lock: "M5 10h14v11H5z M8 10V7a4 4 0 0 1 8 0v3 M12 14v3",
  chart: "M3 20V4 M3 20h18 M7 15l5-6 3 3 6-8",
  wallet: "M4 7h16v13H4a2 2 0 0 1-2-2V7q0-2 2-2l13-2v4 M20 11h-6v5h6",
  upload: "M12 16V3m-5 5 5-5 5 5 M4 15v6h16v-6",
  forward: "M9 6l6 6-6 6",
};
const icon = (name) =>
  `<i aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${icons[name]}"/></svg></i>`;
document
  .querySelectorAll("[data-icon]")
  .forEach((el) => (el.outerHTML = icon(el.dataset.icon)));
const esc = (value) =>
  String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
const colors = ["#3366ed", "#00a68b", "#8b66d6", "#e39235", "#e06482"];
const initials = (name) =>
  esc(
    name
      .trim()
      .split(/\s+/)
      .slice(0, 2)
      .map((v) => v[0])
      .join("")
      .toUpperCase(),
  );
const avatar = (name, i) =>
  `<span class="avatar" style="--avatar:${colors[i % 5]}">${initials(name)}</span>`;
const monthName = (s, short = false) =>
  new Date(s + "-01T00:00:00").toLocaleDateString("en", {
    month: "short",
    year: short ? undefined : "numeric",
  });
const day = (s) =>
  s
    ? new Date(s + "T00:00:00").toLocaleDateString("en-GB", {
        day: "numeric",
        month: "short",
        year: "numeric",
      })
    : "—";
let key = "",
  page = "overview",
  group = null,
  offset = 0,
  vendor = "",
  mode = "total",
  listVersion = 0,
  reportVersion = 0,
  chat = null,
  chatVersion = 0;
const money = (v, c = $("currency").value) =>
  new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: c || "USD",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(v);
const params = () => ({
  ...($("year").value ? { year: +$("year").value } : {}),
  ...($("currency").value ? { currency: $("currency").value } : {}),
});
const qs = (data) => new URLSearchParams(data).toString();
function showError(err) {
  $("error").textContent = err.message;
}
async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { "X-API-Key": key, ...options.headers },
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(
      typeof data.detail === "string"
        ? data.detail
        : "Request failed. Check your settings and try again.",
    );
    error.status = response.status;
    throw error;
  }
  return data;
}

$("signin").onsubmit = async (event) => {
  event.preventDefault();
  key = $("key").value.trim();
  const button = event.currentTarget.querySelector("button");
  button.disabled = true;
  $("signError").textContent = "";
  try {
    await refresh();
    $("key").value = "";
    $("gate").hidden = true;
    $("workspace").hidden = false;
    navigate("overview");
  } catch (err) {
    key = "";
    $("signError").textContent = err.message;
  } finally {
    button.disabled = false;
  }
};
$("lock").onclick = () => {
  key = "";
  location.reload();
};
const nav = [...document.querySelectorAll("[data-page]")];
nav.forEach((btn) => (btn.onclick = () => navigate(btn.dataset.page)));
function navigate(to, filter = "") {
  page = to;
  $("error").textContent = "";
  nav.forEach((btn) =>
    btn.setAttribute(
      "aria-current",
      btn.dataset.page === page ? "page" : "false",
    ),
  );
  $("heading").textContent = nav.find(
    (b) => b.dataset.page === page,
  ).textContent;
  for (const id of ["overview", "assistant", "review"])
    $(id).hidden = page !== id;
  $("year").hidden = $("currency").hidden = page === "review";
  $("ledger").hidden =
    !["overview", "invoices"].includes(page) || (page === "overview" && !group);
  $("listTitle").textContent =
    page === "invoices" ? "Invoice register" : "Recent invoices";
  $("all").hidden = page !== "overview";
  $("tools").hidden = $("pager").hidden = page !== "invoices";
  vendor = filter;
  offset = 0;
  $("query").value = "";
  $("sort").value = "recent";
  if (page === "overview") draw();
  if (!$("ledger").hidden) list();
  if (page === "assistant") $("question").focus();
  if (page === "review") review();
  window.scrollTo(0, 0);
}
$("all").onclick = () => navigate("invoices");
$("year").onchange = $("currency").onchange = () => {
  offset = 0;
  vendor = "";
  resetChat();
  refresh().catch(showError);
};
function selectOptions(id, items, initial) {
  const input = $(id),
    previous = input.value;
  input.replaceChildren(...items.map((i) => new Option(String(i), String(i))));
  if (initial) input.prepend(new Option(initial, ""));
  input.value = items.map(String).includes(previous)
    ? previous
    : initial
      ? ""
      : items[0] || "";
}
async function refresh() {
  const version = ++reportVersion;
  const options = params();
  const data = await api("/dashboard?" + qs(options));
  if (version !== reportVersion) return;
  selectOptions("year", data.years, "All years");
  selectOptions("currency", data.currencies);
  group = data.groups.find((g) => g.currency === $("currency").value);
  $("error").textContent = "";
  $("scope").textContent = [
    $("currency").value,
    $("year").value || "All years",
    "Chat providers receive up to four recent exchanges. Verify figures against the sources.",
  ]
    .filter(Boolean)
    .join(" · ");
  if (!$("workspace").hidden) {
    $("ledger").hidden =
      !["overview", "invoices"].includes(page) ||
      (page === "overview" && !group);
    if (page === "overview") draw();
    if (!$("ledger").hidden) list();
  }
}
function draw() {
  $("empty").hidden = !!group;
  $("panels").hidden = $("metrics").hidden = !group;
  if (!group) {
    $("empty").innerHTML =
      icon("file") +
      "<h2>No invoices here yet</h2><p>Import PDF invoices or change the selected filters.</p><button class='primary'>Choose PDFs</button>";
    $("empty").querySelector("button").onclick = openImports;
    return;
  }
  const g = group,
    f = g.forecast;
  const metric = (title, symbol, value, caption, action = false) =>
    `<div class="metric"><div class="row">${title}${icon(symbol)}</div>${action ? `<button class="value" id="largest">${value}</button>` : `<div class="value">${value}</div>`}<small title="${esc(caption)}">${esc(caption)}</small></div>`;
  $("metrics").innerHTML =
    metric(
      "Total spend",
      "wallet",
      money(g.total),
      money(g.tax) + " included tax",
    ) +
    metric(
      "Invoices",
      "file",
      g.count.toLocaleString(),
      money(g.average) + " average",
    ) +
    metric(
      "Largest invoice",
      "chart",
      money(g.largest.total),
      g.largest.vendor,
      true,
    ) +
    metric(
      f ? monthName(f.period) + " est." : "Next month",
      "stars",
      f ? money(f.estimate) : "—",
      f
        ? f.observations + "-month trailing average"
        : "Needs consecutive months",
    );
  $("largest").onclick = () => details(g.largest.id);
  $("vendorCount").textContent = g.vendors.length + " total";
  $("vendors").innerHTML = g.vendors
    .slice(0, 5)
    .map(
      (v, i) =>
        `<button class="vendor">${avatar(v.name, i)}<div><div class="amountline"><span>${esc(v.name)}</span><span>${money(v.total)}</span></div><div class="track"><div style="width:${(100 * v.total) / (+g.vendors[0].total || 1)}%;background:${colors[i]}"></div></div></div></button>`,
    )
    .join("");
  [...$("vendors").children].forEach(
    (btn, i) => (btn.onclick = () => navigate("invoices", g.vendors[i].name)),
  );
  drawChart();
}

function drawChart() {
  const wrap = $("chart"),
    w = wrap.clientWidth,
    h = 222;
  if (!group || !w) return;
  const rows = group.monthly.slice(-12);
  const peak = Math.max(...rows.map((m) => +m[mode]), 1);
  const step = 10 ** Math.floor(Math.log10(peak));
  const top = (Math.ceil((peak / step) * 2) * step) / 2;
  const left = 52,
    right = w - 26,
    bottom = h - 32;
  const x = (i) =>
    rows.length === 1
      ? (right + left) / 2
      : left + ((right - left) * i) / (rows.length - 1);
  const y = (v) => bottom - ((bottom - 14) * v) / top;
  const label = (m) =>
    mode === "count" ? m.count + " invoices" : money(m.total);
  const tick = (v) =>
    Intl.NumberFormat("en", {
      notation: "compact",
      maximumFractionDigits: 1,
    }).format(v);
  let svg = `<svg viewBox="0 0 ${w} ${h}" role="group" aria-label="Last ${rows.length} recorded months"><defs><linearGradient id="shade" x2="0" y2="1"><stop stop-color="#3366ed" stop-opacity=".2"/><stop offset="1" stop-color="#3366ed" stop-opacity=".01"/></linearGradient></defs>`;
  for (let i = 0; i <= 4; i++) {
    const value = (top * i) / 4,
      py = y(value);
    svg += `<path stroke="#dfe6f1" stroke-dasharray="4 4" d="M${left} ${py}H${right}"/><text x="${left - 10}" y="${py + 4}" text-anchor="end">${tick(value)}</text>`;
  }
  const points = rows.map((m, i) => `${x(i)} ${y(m[mode])}`).join(" L");
  svg += `<path fill="url(#shade)" d="M${points} V${bottom} H${x(0)} Z"/><path stroke="#285def" stroke-width="3" stroke-linejoin="round" fill="none" d="M${points}"/>`;
  rows.forEach((m, i) => {
    const px = x(i),
      py = y(m[mode]);
    const skip = Math.ceil(
      rows.length / Math.max(2, Math.floor((right - left) / 40)),
    );
    if (i % skip === 0)
      svg += `<text x="${px}" y="${h - 5}" text-anchor="middle">${monthName(m.period, true)}</text>`;
    svg += `<g class="target" tabindex="0" role="img" aria-label="${monthName(m.period)}, ${label(m)}"><circle cx="${px}" cy="${py}" r="4"/><rect fill="transparent" x="${px - 11}" width="22" height="${bottom}"/></g>`;
  });
  wrap.innerHTML =
    svg +
    "</svg><div class='tooltip' hidden></div><small>" +
    monthName(rows[0].period) +
    " – " +
    monthName(rows.at(-1).period) +
    " · Recorded months only</small>";
  const tip = wrap.querySelector(".tooltip");
  wrap.querySelectorAll(".target").forEach((el, i) => {
    el.onfocus = el.onpointerenter = () => {
      tip.textContent = monthName(rows[i].period) + " · " + label(rows[i]);
      tip.hidden = false;
      tip.style.left =
        Math.max(0, Math.min(w - tip.offsetWidth, x(i) - tip.offsetWidth / 2)) +
        "px";
      tip.style.top = Math.max(-15, y(rows[i][mode]) - 46) + "px";
    };
    el.onblur = el.onpointerleave = () => (tip.hidden = true);
  });
}
new ResizeObserver(drawChart).observe($("chart"));
for (const id of ["amount", "volume"])
  $(id).onclick = () => {
    mode = id === "amount" ? "total" : "count";
    $("amount").setAttribute("aria-pressed", id === "amount");
    $("volume").setAttribute("aria-pressed", id === "volume");
    drawChart();
  };
async function list() {
  const version = ++listVersion,
    limit = page === "invoices" ? 15 : 5;
  $("selection").hidden = !vendor;
  $("selection").textContent = vendor + " ×";
  const query = qs({
    ...params(),
    q: $("query").value,
    sort: $("sort").value,
    limit,
    offset,
    ...(vendor ? { vendor } : {}),
  });
  try {
    const data = await api("/invoices?" + query);
    if (version !== listVersion) return;
    $("rows").innerHTML =
      data.items
        .map(
          (inv, i) =>
            `<tr><td><button class="name">${avatar(inv.vendor, i)}<span>${esc(inv.vendor)}</span></button></td><td>${esc(inv.invoice_number)}</td><td>${day(inv.invoice_date)}</td><td>${day(inv.due_date)}</td><td>${money(inv.total, inv.currency)}</td><td>${icon("forward")}</td></tr>`,
        )
        .join("") ||
      '<tr><td colspan="6" class="blank">No matching invoices</td></tr>';
    [...$("rows").children].forEach((row, i) => {
      if (data.items[i]) row.onclick = () => details(data.items[i].id);
    });
    $("range").textContent =
      `${data.count ? offset + 1 : 0}–${offset + data.count} of ${data.total_count}`;
    $("back").disabled = offset === 0;
    $("next").disabled = offset + data.count >= data.total_count;
  } catch (err) {
    showError(err);
  }
}
let debounce;
$("query").oninput = $("sort").onchange = () => {
  clearTimeout(debounce);
  offset = 0;
  debounce = setTimeout(list, 180);
};
$("back").onclick = () => {
  offset = Math.max(0, offset - 15);
  list();
};
$("next").onclick = () => {
  offset += 15;
  list();
};
$("selection").onclick = () => {
  vendor = "";
  offset = 0;
  list();
};
const pair = (name, value) =>
  `<div class="amountline"><span>${esc(name)}</span><span>${esc(value)}</span></div>`;
async function details(id, source) {
  $("title").textContent = "Invoice details";
  $("detail").textContent = "Loading…";
  $("modal").showModal();
  try {
    const inv = await api("/invoices/" + id);
    $("title").textContent = inv.invoice_number;
    const amount = (v) => money(v, inv.currency);
    $("detail").innerHTML =
      `<h2>${esc(inv.vendor)}</h2><p>Issued ${day(inv.invoice_date)} · Due ${day(inv.due_date)}</p>` +
      inv.line_items
        .map((l) => pair(+l.quantity + " × " + l.description, amount(l.amount)))
        .join("") +
      pair("Subtotal", amount(inv.subtotal)) +
      pair("Tax", amount(inv.tax)) +
      pair("Total · " + inv.currency, amount(inv.total)) +
      (source
        ? `<details open><summary>Source · page ${source.page}</summary><pre>${esc(source.excerpt)}</pre></details>`
        : "") +
      inv.chunks
        .map(
          (c) =>
            `<details><summary>PDF text · page ${c.page}</summary><pre>${esc(c.content)}</pre></details>`,
        )
        .join("");
  } catch (err) {
    $("detail").textContent = err.message;
  }
}
document
  .querySelectorAll(".close")
  .forEach((b) => (b.onclick = () => b.closest("dialog").close()));
async function review(run = false) {
  $("scan").disabled = true;
  try {
    if (run) await api("/monitor", { method: "POST" });
    const data = await api("/anomalies");
    $("alerts").innerHTML =
      data.map((a) => `<button>${esc(a.message)}</button>`).join("") ||
      '<div class="blank">No unresolved alerts</div>';
    [...$("alerts").querySelectorAll("button")].forEach(
      (el, i) => (el.onclick = () => details(data[i].invoice_id)),
    );
  } catch (err) {
    showError(err);
  } finally {
    $("scan").disabled = false;
  }
}
$("scan").onclick = () => review(true);
$("conversation").innerHTML =
  `<div class="intro">${icon("stars")}<h2>Ask about your invoices</h2><p>Explore recorded spending or check the original wording on a PDF page.</p></div>`;
for (const question of [
  "What is our yearly cost?",
  "Which invoice cost the most?",
  "Estimate next month’s spend.",
]) {
  const btn = document.createElement("button");
  btn.className = "chip";
  btn.textContent = question;
  btn.onclick = () => {
    $("question").value = question;
    $("ask").requestSubmit();
  };
  $("prompts").append(btn);
}
function bubble(text, cls = "") {
  const el = document.createElement("div");
  el.className = "bubble " + cls;
  el.textContent = text;
  $("conversation").append(el);
  return el;
}
function resetChat() {
  ++chatVersion;
  if (chat) api("/ask/forget", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ conversation_id: chat }),
  }).catch(showError);
  chat = null;
  $("conversation").replaceChildren();
  $("question").value = "";
}
$("new-chat").onclick = resetChat;
$("ask").onsubmit = async (event) => {
  event.preventDefault();
  const question = $("question").value.trim();
  if (!question || $("question").disabled) return;
  const filters = params();
  const version = chatVersion;
  $("conversation").querySelector(".intro")?.remove();
  $("question").value = "";
  $("question").disabled = $("ask").querySelector("button").disabled = true;
  $("prompts").hidden = true;
  bubble(question, "user");
  const out = bubble("Checking your invoices…");
  $("ask").scrollIntoView({ block: "nearest" });
  try {
    const result = await api("/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, ...filters, remember: true, conversation_id: chat }),
    });
    if (version !== chatVersion) return;
    chat = result.conversation_id || null;
    out.textContent = result.answer;
    const meta = document.createElement("small");
    meta.textContent = [
      result.provider,
      filters.year || "All years",
      filters.currency,
    ]
      .filter(Boolean)
      .join(" · ");
    out.append(meta);
    if (result.ledger.length) {
      const evidence = document.createElement("details");
      evidence.innerHTML =
        "<summary>Check the figures</summary>" +
        result.ledger
          .map(
            (g) =>
              pair(
                "Total · " + g.count + " invoices",
                money(g.total, g.currency),
              ) +
              Object.entries(g.yearly)
                .map(([year, cost]) => pair(year, money(cost, g.currency)))
                .join("") +
              pair(
                "Largest · " + g.largest.invoice_number,
                money(g.largest.total, g.currency),
              ) +
              (g.forecast
                ? pair(
                    monthName(g.forecast.period) + " estimate",
                    money(g.forecast.estimate, g.currency),
                  )
                : ""),
          )
          .join("");
      out.append(evidence);
    }
    if (result.sources.length) {
      const sources = document.createElement("details");
      sources.innerHTML = `<summary>Retrieved pages (${result.sources.length})</summary>`;
      for (const hit of result.sources) {
        const btn = document.createElement("button");
        btn.className = "source";
        btn.innerHTML = `${esc(hit.vendor)} · ${esc(hit.invoice_number)} · p. ${hit.page}<span>${esc(hit.excerpt.slice(0, 240))}${hit.excerpt.length > 240 ? "…" : ""}</span>`;
        btn.onclick = () => details(hit.invoice_id, hit);
        sources.append(btn);
      }
      out.append(sources);
    }
  } catch (err) {
    if (version !== chatVersion) return;
    out.textContent = err.message;
    out.classList.add("error");
    $("question").value = question;
  } finally {
    $("question").disabled = $("ask").querySelector("button").disabled = false;
    $("prompts").hidden = false;
    if (page === "assistant") $("question").focus();
  }
};

let queue = [],
  paused = false,
  working = 0,
  dirty = false;
function openImports() {
  $("imports").showModal();
}
$("upload").onclick = openImports;
$("drop").onclick = () => $("files").click();
$("drop").ondragover = (e) => {
  e.preventDefault();
  $("drop").classList.add("drag");
};
$("drop").ondragleave = () => $("drop").classList.remove("drag");
$("drop").ondrop = (e) => {
  e.preventDefault();
  $("drop").classList.remove("drag");
  enqueue([...e.dataTransfer.files]);
};
$("files").onchange = () => {
  enqueue([...$("files").files]);
  $("files").value = "";
};
function enqueue(files) {
  if (working || queue.some(item => item.status === "pending")) return;
  if (!files.length || files.length > 1000) {
    $("uploadError").textContent = "Select between 1 and 1,000 PDFs.";
    return;
  }
  $("uploadError").textContent = "";
  queue = files.map((file) => ({ file, status: "pending" }));
  paused = false;
  $("issues").replaceChildren();
  $("progress").hidden = false;
  pump();
}
function progress() {
  const done = queue.filter((item) => item.status === "ok").length;
  const failed = queue.filter((item) => item.status === "failed").length;
  const skipped = queue.filter((item) => item.status === "duplicate").length;
  const completed = done + failed + skipped;
  const active = completed < queue.length;
  $("bar").max = queue.length;
  $("bar").value = completed;
  $("status").textContent =
    `${done} imported · ${skipped} duplicates · ${failed} failed · ${queue.length - completed} remaining`;
  $("pause").hidden = !active;
  $("pause").textContent = paused ? "Resume" : "Pause";
  $("drop").disabled = active;
  $("retry").hidden = active || !failed;
  $("upload").querySelector("span").textContent = active
    ? `${completed} / ${queue.length}`
    : "Import PDFs";
  window.onbeforeunload = active
    ? (event) => {
        event.preventDefault();
        event.returnValue = "";
      }
    : null;
  if (!active && dirty) {
    dirty = false;
    resetChat();
    offset = 0;
    refresh().catch(showError);
  }
}
function pump() {
  while (!paused && working < 3) {
    const item = queue.find((i) => i.status === "pending");
    if (!item) break;
    item.status = "running";
    working++;
    uploadFile(item).finally(() => {
      working--;
      pump();
    });
  }
  progress();
}
async function uploadFile(item) {
  const file = item.file;
  try {
    if (!file.name.toLowerCase().endsWith(".pdf") || file.size > 10485760)
      throw new Error("Choose a PDF up to 10 MB.");
    const form = new FormData();
    form.append("file", file);
    await api("/invoices/upload", { method: "POST", body: form });
    item.status = "ok";
    dirty = true;
  } catch (err) {
    item.status = err.status === 409 ? "duplicate" : "failed";
    const line = document.createElement("div");
    line.textContent = file.name + " — " + err.message;
    $("issues").append(line);
  }
}
$("pause").onclick = () => {
  paused = !paused;
  pump();
};
$("retry").onclick = () => {
  for (const item of queue)
    if (item.status === "failed") item.status = "pending";
  $("issues").replaceChildren();
  paused = false;
  pump();
};
