"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const form = $("#form");
const results = $("#results");
const pill = $("#data-pill");
const statusDialog = $("#status");
let currency = "CAD";
let lastBuild = null;
let lastRequest = null;

const money = (n) => "$" + Number(n).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const money0 = (n) => "$" + Math.round(Number(n)).toLocaleString();
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const ago = (ts) => {
  if (!ts) return "never";
  const s = Date.now() / 1000 - ts;
  if (s < 90) return "just now";
  if (s < 5400) return Math.round(s / 60) + " min ago";
  if (s < 129600) return Math.round(s / 3600) + " h ago";
  return Math.round(s / 86400) + " days ago";
};

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || res.statusText);
  return data;
}

// ---------- form ----------

function readForm() {
  const fd = new FormData(form);
  return {
    budget: Number(fd.get("budget")),
    ram_gb: Number(fd.get("ram_gb")),
    storage_gb: Number(fd.get("storage_gb")),
    resolution: Number(fd.get("resolution")),
    form_factor: fd.get("form_factor"),
    case_color: fd.get("case_color"),
    case_style: fd.get("case_style"),
    case_id: fd.get("case_id") || null,
    extra_fans: Number(fd.get("extra_fans")),
    premium_fans: fd.get("premium_fans") === "on",
    gpu_vendor: fd.get("gpu_vendor"),
    cpu_vendor: fd.get("cpu_vendor"),
    platforms: fd.getAll("platforms"),
    wifi: fd.get("wifi") === "on",
    rt_weight: Number(fd.get("rt_weight")),
    nvidia_bonus: Number(fd.get("nvidia_bonus")),
    value_tolerance: Number(fd.get("value_tolerance")),
  };
}

function saveForm() {
  try { localStorage.setItem("manifest.form", JSON.stringify(readForm())); } catch (_) {}
}

function restoreForm() {
  let saved;
  try { saved = JSON.parse(localStorage.getItem("manifest.form") || "null"); } catch (_) { saved = null; }
  if (!saved) return;
  for (const [key, value] of Object.entries(saved)) {
    if (key === "platforms") {
      form.querySelectorAll('input[name="platforms"]').forEach((el) => { el.checked = value.includes(el.value); });
      continue;
    }
    const el = form.elements[key];
    if (!el || el instanceof RadioNodeList) continue;
    if (el.type === "checkbox") el.checked = !!value;
    else if (value !== null && value !== undefined) el.value = value;
  }
}

function syncOutputs() {
  $("#rt-out").textContent = Math.round(form.elements.rt_weight.value * 100) + "%";
  $("#nv-out").textContent = form.elements.nvidia_bonus.value + "%";
  $("#vt-out").textContent = form.elements.value_tolerance.value + "%";
}

// ---------- generate ----------

async function generate(extra = {}) {
  const body = { ...readForm(), ...extra };
  lastRequest = body;
  saveForm();
  const btn = form.querySelector(".go");
  btn.disabled = true;
  btn.textContent = "Computing…";
  try {
    const data = await api("/api/generate", { method: "POST", body });
    renderBuild(data, body);
  } catch (err) {
    results.innerHTML = `<p class="error">${esc(err.message)}</p>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "Generate list";
  }
}

function renderBuild(data, req) {
  const b = data.build;
  lastBuild = b;
  const frag = $("#tpl-build").content.cloneNode(true);
  const set = (attr, text) => { const el = frag.querySelector(`[${attr}]`); if (el) el.textContent = text; };

  set("data-total", money0(b.total));
  set("data-left", money0(req.budget - b.total) + " under budget");
  set("data-fps", "~" + b.fps);
  set("data-limit", b.limited_by + "-limited");
  set("data-tier", b.tier);
  set("data-res", b.resolution + "p target");
  set("data-balance", b.balance + (req.pin_cpu || req.pin_gpu ? "  (Pinned alternative. Hit Generate list to go back to the best pick.)" : ""));
  set("data-total2", money(b.total));

  const tbody = frag.querySelector("[data-parts]");
  for (const p of b.parts) {
    const tr = document.createElement("tr");
    const qty = p.qty > 1 ? ` <span class="qty">×${p.qty}</span>` : "";
    tr.innerHTML = `<td>${esc(p.role)}</td>
      <td><a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.name)}</a>${qty}<span class="why">${esc(p.note)}</span></td>
      <td class="num">${money(p.price)}</td>`;
    tbody.appendChild(tr);
  }

  const notes = frag.querySelector("[data-notes]");
  for (const n of b.notes) {
    const li = document.createElement("li");
    li.textContent = n;
    notes.appendChild(li);
  }

  const alts = frag.querySelector("[data-alts]");
  if (!data.alternatives.length) {
    alts.innerHTML = `<tr><td colspan="5" class="dim">No other CPU and GPU pairs fit the budget.</td></tr>`;
  }
  for (const a of data.alternatives) {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td>${esc(a.cpu)}</td><td>${esc(a.gpu)}</td>
      <td class="num">${a.fps} <span class="dim">(${a.relative}%)</span></td>
      <td class="num">${money0(a.total)}</td>
      <td class="num"><button type="button">View</button></td>`;
    tr.querySelector("button").addEventListener("click", () => generate({ pin_cpu: a.cpu_id, pin_gpu: a.gpu_id, value_tolerance: 0 }));
    alts.appendChild(tr);
  }

  frag.querySelector('[data-act="md"]').addEventListener("click", (e) => copy(markdown(b), e.target));
  frag.querySelector('[data-act="links"]').addEventListener("click", (e) => copy(b.parts.map((p) => `${p.role}: ${p.name} ${p.url}`).join("\n"), e.target));
  frag.querySelector('[data-act="pcpp"]').addEventListener("click", createList);

  results.innerHTML = "";
  results.appendChild(frag);
  if (window.innerWidth < 860) results.scrollIntoView({ behavior: "smooth" });
}

function markdown(b) {
  const rows = b.parts.map((p) => `**${p.role}** | [${p.name}](${p.url})${p.qty > 1 ? " ×" + p.qty : ""} | ${money(p.price)}`);
  return ["Type|Item|Price", ":----|:----|:----", ...rows, `| *Total* | | **${money(b.total)}**`,
    "", `Generated by Manifest. Estimated ~${b.fps} fps average at ${b.resolution}p.`].join("\n");
}

async function copy(text, button) {
  const old = button.textContent;
  try {
    await navigator.clipboard.writeText(text);
    button.textContent = "Copied";
  } catch (_) {
    const ta = document.createElement("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
    button.textContent = "Copied";
  }
  setTimeout(() => { button.textContent = old; }, 1400);
}

async function createList(event) {
  const button = event.target;
  const out = $("[data-list]", results);
  if (!lastBuild) return;
  const urls = [];
  for (const p of lastBuild.parts) for (let i = 0; i < p.qty; i++) urls.push(p.url);
  button.disabled = true;
  out.textContent = "Adding parts on PCPartPicker. This takes a minute…";
  try {
    const res = await api("/api/pcpp-list", { method: "POST", body: { urls } });
    if (res.permalink) {
      out.innerHTML = `List ready: <a href="${esc(res.permalink)}" target="_blank" rel="noopener">${esc(res.permalink)}</a>` +
        (res.failed.length ? ` <span class="state-warn">(${res.failed.length} part(s) couldn't be added)</span>` : "");
    } else {
      out.innerHTML = `<span class="state-warn">Parts were added but no permalink came back. Use the links instead.</span>`;
    }
  } catch (err) {
    out.innerHTML = `<span class="state-bad">${esc(err.message)}</span>`;
  } finally {
    button.disabled = false;
  }
}

// ---------- status ----------

async function refreshStatus() {
  try {
    const s = await api("/api/status");
    const live = s.categories.filter((c) => c.source === "scrape").length;
    const demo = s.categories.filter((c) => c.source === "demo").length;
    pill.classList.remove("live", "demo", "busy");
    if (s.scrape.running) {
      pill.classList.add("busy");
      pill.textContent = "scraping: " + (s.scrape.message || "…");
    } else if (demo && !live) {
      pill.classList.add("demo");
      pill.textContent = "demo prices";
    } else {
      const oldest = Math.min(...s.categories.filter((c) => c.updated_at).map((c) => c.updated_at));
      pill.classList.add(demo ? "demo" : "live");
      pill.textContent = (demo ? `${live}/${s.categories.length} live` : "live prices") + " · " + ago(oldest);
    }
    if (statusDialog.open) renderStatus(s);
    return s;
  } catch (err) {
    pill.textContent = "offline";
  }
}

async function renderStatus(s) {
  const body = $("#status-body");
  const rows = s.categories.map((c) => `<tr>
      <td class="mono">${esc(c.category)}</td>
      <td class="mono ${c.source === "scrape" ? "state-ok" : "state-warn"}">${esc(c.source || "none")}</td>
      <td class="num">${c.priced_count ?? 0}</td>
      <td class="num">${c.usable ?? 0}</td>
      <td class="mono">${ago(c.updated_at)}</td></tr>`).join("");
  const runs = s.runs.map((r) => `<tr>
      <td class="mono">${new Date(r.started_at * 1000).toLocaleString()}</td>
      <td class="mono ${r.status === "ok" ? "state-ok" : r.status === "running" ? "" : "state-bad"}">${esc(r.status)}</td>
      <td>${esc(r.message || "")}</td></tr>`).join("") || `<tr><td colspan="3" class="dim">No scrapes yet.</td></tr>`;

  body.innerHTML = `
    <p class="dim">Region <b>${esc(s.region)}</b> (${esc(s.pcpp_host)}). ${s.schedule ? "Daily scrape at " + esc(s.schedule) + "." : "Daily scrape is off."}
      ${s.scrape.running ? "<br>Running: " + esc(s.scrape.message) : ""}</p>
    <div class="status-actions">
      <button type="button" id="btn-scrape" ${s.scrape.running ? "disabled" : ""}>Scrape now</button>
      <button type="button" id="btn-demo" ${s.scrape.running ? "disabled" : ""}>Load demo prices</button>
      <button type="button" id="btn-unmatched">Show unmatched parts</button>
    </div>
    <table><thead><tr><th>Category</th><th>Source</th><th class="num">Priced</th><th class="num">Usable</th><th>Updated</th></tr></thead><tbody>${rows}</tbody></table>
    <h3>SSD spreadsheets</h3>
    <table><thead><tr><th>Sheet</th><th>Cached copy</th><th>Last download</th></tr></thead><tbody>${
      (s.ssd_sheets || []).map((x, i) => `<tr><td><a class="mono" href="${esc(x.url)}" target="_blank" rel="noopener">${i === 0 ? "current" : "archived"} (${esc(x.id.slice(0, 8))}…)</a></td>
        <td class="mono ${x.cached_at ? "state-ok" : "state-bad"}">${x.cached_at ? ago(x.cached_at) : "none"}</td>
        <td class="mono">${esc(x.last_attempt || "not this session")}</td></tr>`).join("")
    }</tbody></table>
    <h3>Recent scrapes</h3>
    <table><thead><tr><th>Started</th><th>Status</th><th>Result</th></tr></thead><tbody>${runs}</tbody></table>
    <div id="unmatched-box"></div>`;

  $("#btn-scrape").addEventListener("click", async () => {
    await api("/api/scrape", { method: "POST", body: {} });
    refreshStatus();
  });
  $("#btn-demo").addEventListener("click", async () => {
    if (!confirm("Replace the current prices with the bundled demo snapshot?")) return;
    await api("/api/demo", { method: "POST" });
    refreshStatus();
  });
  $("#btn-unmatched").addEventListener("click", showUnmatched);
}

async function showUnmatched() {
  const box = $("#unmatched-box");
  box.innerHTML = '<p class="dim">Loading…</p>';
  const data = await api("/api/unmatched");
  const label = { "cpu": "CPUs", "video-card": "GPUs", "power-supply": "Power supplies", "internal-hard-drive": "SSDs" };
  box.innerHTML = Object.entries(data).map(([cat, items]) => `
    <h3>${label[cat] || cat} not in the tier files (${items.length})</h3>
    <ul class="unmatched">${items.slice(0, 60).map((i) => `<li>${i.count}× ${esc(i.key)} <span>from ${money0(i.min_price)}</span></li>`).join("") || "<li>None</li>"}</ul>`).join("") +
    '<p class="dim">These are never picked. Add them to the YAML files in manifest/data to include them.</p>';
}

// ---------- init ----------

async function init() {
  restoreForm();
  syncOutputs();
  form.addEventListener("input", syncOutputs);
  form.addEventListener("submit", (e) => { e.preventDefault(); generate(); });
  pill.addEventListener("click", async () => {
    statusDialog.showModal();
    const s = await refreshStatus();
    if (s) renderStatus(s);
  });
  statusDialog.querySelector("[data-close]").addEventListener("click", () => statusDialog.close());

  try {
    const opts = await api("/api/options");
    currency = opts.currency;
    $("#currency").textContent = "$";
    $("#currency").title = currency;
    const select = $("#case-select");
    const saved = select.value;
    for (const c of opts.cases) {
      const o = document.createElement("option");
      o.value = c.id;
      o.textContent = `${c.name} (${c.size.toUpperCase()}, from ${money0(c.min_price)})`;
      select.appendChild(o);
    }
    restoreForm();
    if (!select.value) select.value = saved;
  } catch (_) {}

  refreshStatus();
  setInterval(refreshStatus, 15000);
}

init();
