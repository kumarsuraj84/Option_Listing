/* Option Listing — the AW26 colour-distribution pipeline inside Allocation.
   Pages: Run pipeline · Parameters · Colour grid · Dashboard · Files · How it works.
   Backend: /api/ol/* (pipeline/option_listing.py). Relies on helpers from app.js:
   escH, fmtDur, fmtTs, activateView. Loaded after app.js. */
(function () {
  "use strict";

  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  const fmt = (n) => (n == null || Number.isNaN(n) ? "—" : Number(n).toLocaleString());
  const esc = (s) => escH(s == null ? "" : String(s));
  const sizeStr = (b) => (b >= 1048576 ? (b / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1024)) + " KB");
  const dateStr = (d) => (d && d.length === 8 ? `${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6)}` : d || "—");

  async function api(url, opts) {
    const r = await fetch(url, opts);
    let j = null;
    try { j = await r.json(); } catch (e) { /* non-JSON error page */ }
    if (!r.ok) throw new Error((j && j.error) || `${r.status} ${r.statusText}`);
    return j;
  }
  const post = (url, body) => api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });

  function head(title, sub) {
    return `<div class="view-heading"><h1>${esc(title)}</h1><p class="view-sub">${sub}</p></div>`;
  }

  // ======================================================================
  //  RUN PIPELINE
  // ======================================================================
  const RUN = {
    meta: null, since: 0, jobId: null, timer: null, logLines: 0,
    steps: new Set(["04", "05", "06"]),
    opt: { scope: "auto", days: 3, date: "", from_date: "", to_date: "", ppo: false,
           override: false, dispatch_ratio: 0.6, strategy: "", department: "" },
  };

  async function renderRun() {
    const body = $("#ol-run-body");
    if (!RUN.meta) {
      try { RUN.meta = await api("/api/ol/meta"); }
      catch (e) { body.innerHTML = `<div class="logs-empty">Could not load: ${esc(e.message)}</div>`; return; }
    }
    const m = RUN.meta;
    const stepRows = m.steps.map((s) => `
      <label class="ol-step">
        <input type="checkbox" data-step="${s.id}" ${RUN.steps.has(s.id) ? "checked" : ""}>
        <span class="ol-step-id">${s.id}</span>
        <span class="ol-step-main"><b>${esc(s.label)}</b>${s.oracle ? ' <span class="ol-badge ol-badge-db">Oracle</span>' : ""}
          <span class="ol-step-desc">${esc(s.desc)}</span></span>
        <span class="ol-step-state" data-state="${s.id}"></span>
      </label>`).join("");

    body.innerHTML = head("Option Listing — run pipeline",
      "Decides which stores get which colour of which article, and how many units, from stock that has just reached the warehouse. " +
      "Steps always run in pipeline order (00 → 02 → 03 → 07 → 08 → 04 → 05 → 06), whatever order you tick them.") + `
      <div class="ol-grid2">
        <div class="ol-card">
          <div class="ol-card-h">Steps to run</div>
          <div class="ol-presets">
            <button type="button" class="btn btn-outline btn-sm" data-preset="full">Full (00 → 06)</button>
            <button type="button" class="btn btn-outline btn-sm" data-preset="nodl">Skip Oracle (02, 03, 08, 04, 05, 06)</button>
            <button type="button" class="btn btn-outline btn-sm" data-preset="engine">Engine + reports (04 → 06)</button>
            <button type="button" class="btn btn-outline btn-sm" data-preset="none">Clear</button>
          </div>
          <div class="ol-steps">${stepRows}</div>
          <p class="ol-note">Steps 02–06 and 08 work from the CSV files already in the output folder (the latest dated file of each kind), so they need no Oracle connection.
          Step 08 also needs step 07's SellThrough file.</p>
        </div>

        <div class="ol-card">
          <div class="ol-card-h">Download scope <span class="ol-badge ol-badge-db">step 00</span></div>
          <label class="ol-field">Date scope
            <select id="olr-scope">
              <option value="auto">Auto — last working day</option>
              <option value="days">Last N days</option>
              <option value="date">One specific date</option>
              <option value="range">Date range</option>
            </select></label>
          <div class="ol-row" id="olr-scope-days"><label class="ol-field">N days <input type="number" id="olr-days" min="1" max="60"></label></div>
          <div class="ol-row" id="olr-scope-date"><label class="ol-field">Date (YYYYMMDD) <input type="text" id="olr-date" placeholder="20261003"></label></div>
          <div class="ol-row" id="olr-scope-range">
            <label class="ol-field">From <input type="date" id="olr-from"></label>
            <label class="ol-field">To <input type="date" id="olr-to"></label></div>
          <label class="ol-check"><input type="checkbox" id="olr-ppo"> Include the PPO source (<code>--ppo</code>)</label>

          <div class="ol-card-h" style="margin-top:18px">Engine options <span class="ol-badge">steps 04 · 06</span></div>
          <label class="ol-check"><input type="checkbox" id="olr-override"> Override the PLANNED dispatch ratio for this run only</label>
          <div class="ol-row" id="olr-ratio-row">
            <input type="range" id="olr-ratio" min="0.1" max="1" step="0.05">
            <b id="olr-ratio-val" class="mono"></b>
          </div>
          <label class="ol-field">Allocation strategy
            <select id="olr-strategy">
              <option value="">From Parameters (default)</option>
              <option value="concentrate">concentrate</option>
              <option value="fair_share">fair_share</option>
            </select></label>
          <label class="ol-field">Only this department (optional, exact name)
            <input type="text" id="olr-dept" placeholder="e.g. KB_T-SHIRT F/S"></label>
          <p class="ol-note">Without an override, the run uses the values on the <a href="#" data-goto="ol-params">Parameters</a> page.</p>
        </div>
      </div>

      <div class="ol-runbar">
        <button type="button" class="btn btn-primary" id="olr-run">▶ Run selected steps</button>
        <button type="button" class="btn btn-outline btn-cancel" id="olr-cancel" hidden>⛔ Cancel run</button>
        <span id="olr-status" class="ol-status"></span>
      </div>
      <div id="olr-error" class="ol-error" hidden></div>
      <div id="olr-live" hidden>
        <div class="ol-card-h">Live log <span class="muted" id="olr-elapsed"></span></div>
        <pre class="ol-log" id="olr-log"></pre>
        <div id="olr-files"></div>
      </div>`;

    // ----- wire inputs
    const o = RUN.opt;
    $$("[data-goto]", body).forEach((a) => (a.onclick = (e) => { e.preventDefault(); activateView(a.dataset.goto); }));
    $$("input[data-step]", body).forEach((cb) => (cb.onchange = () => {
      cb.checked ? RUN.steps.add(cb.dataset.step) : RUN.steps.delete(cb.dataset.step);
      refreshRunBtn();
    }));
    $$("[data-preset]", body).forEach((b) => (b.onclick = () => {
      const p = { full: ["00", "02", "03", "07", "08", "04", "05", "06"], nodl: ["02", "03", "08", "04", "05", "06"],
                  engine: ["04", "05", "06"], none: [] }[b.dataset.preset];
      RUN.steps = new Set(p);
      $$("input[data-step]", body).forEach((cb) => (cb.checked = RUN.steps.has(cb.dataset.step)));
      refreshRunBtn();
    }));
    const bind = (id, key, kind) => {
      const el = $(id, body);
      if (kind === "check") { el.checked = !!o[key]; el.onchange = () => { o[key] = el.checked; syncVis(); }; }
      else { el.value = o[key]; el.oninput = el.onchange = () => { o[key] = kind === "num" ? +el.value : el.value; syncVis(); }; }
    };
    bind("#olr-scope", "scope"); bind("#olr-days", "days", "num"); bind("#olr-date", "date");
    bind("#olr-from", "from_date"); bind("#olr-to", "to_date"); bind("#olr-ppo", "ppo", "check");
    bind("#olr-override", "override", "check"); bind("#olr-ratio", "dispatch_ratio", "num");
    bind("#olr-strategy", "strategy"); bind("#olr-dept", "department");
    function syncVis() {
      $("#olr-scope-days", body).hidden = o.scope !== "days";
      $("#olr-scope-date", body).hidden = o.scope !== "date";
      $("#olr-scope-range", body).hidden = o.scope !== "range";
      $("#olr-ratio-row", body).hidden = !o.override;
      $("#olr-ratio-val", body).textContent = (+o.dispatch_ratio).toFixed(2);
    }
    syncVis();
    $("#olr-run", body).onclick = startRun;
    $("#olr-cancel", body).onclick = async () => {
      if (!confirm("Stop the running pipeline? The current step will be killed; outputs of finished steps stay.")) return;
      await post("/api/ol/cancel");
    };
    refreshRunBtn();

    // Re-attach to a run that started earlier (page reload / navigation).
    RUN.since = 0; RUN.logLines = 0; RUN.jobId = null;
    await pollOnce(true);
  }

  function refreshRunBtn() {
    const b = $("#olr-run");
    if (!b) return;
    const ids = RUN.meta.order.filter((s) => RUN.steps.has(s));
    b.textContent = ids.length ? `▶ Run ${ids.join(" → ")}` : "▶ Run selected steps";
    b.disabled = !ids.length || RUN.running;
  }

  function buildOptions() {
    const o = RUN.opt, out = { scope: o.scope, ppo: o.ppo };
    if (o.scope === "days") out.days = o.days;
    if (o.scope === "date") out.date = o.date;
    if (o.scope === "range") { out.from_date = o.from_date; out.to_date = o.to_date; }
    if (o.override) out.dispatch_ratio = o.dispatch_ratio;
    if (o.strategy) out.strategy = o.strategy;
    if (o.department.trim()) out.department = o.department.trim();
    return out;
  }

  window.olBuildOptions = () => buildOptions();   // used by Create-allocation module 8

  async function startRun() {
    const ids = RUN.meta.order.filter((s) => RUN.steps.has(s));
    const err = $("#olr-error");
    err.hidden = true;
    const oracle = ids.filter((s) => RUN.meta.steps.find((x) => x.id === s).oracle);
    if (oracle.length && !confirm(`Steps ${oracle.join(" and ")} read from Oracle (the download can take a while). Continue?`)) return;
    if (RUN.opt.scope === "date" && !/^\d{8}$/.test(RUN.opt.date.replace(/\D/g, ""))) {
      err.hidden = false; err.textContent = "Enter the specific date as YYYYMMDD."; return;
    }
    if (RUN.opt.scope === "range" && (!RUN.opt.from_date || !RUN.opt.to_date)) {
      err.hidden = false; err.textContent = "Pick both dates for the range."; return;
    }
    try {
      const r = await post("/api/ol/run", { steps: ids, options: buildOptions() });
      RUN.since = 0; RUN.logLines = 0; RUN.jobId = r.job_id;
      $("#olr-log").textContent = "";
      await pollOnce(true);
    } catch (e) {
      err.hidden = false; err.textContent = e.message;
    }
  }

  async function pollOnce(attach) {
    clearTimeout(RUN.timer);
    if (!$("#olr-live")) return;                        // user left the page
    let d;
    try { d = await api(`/api/ol/job?since=${RUN.since}`); }
    catch (e) { RUN.timer = setTimeout(() => pollOnce(), 3000); return; }
    const job = d.job;
    if (!job) { RUN.running = false; refreshRunBtn(); return; }
    if (attach && RUN.jobId !== job.id) { RUN.jobId = job.id; RUN.since = 0; RUN.logLines = 0; $("#olr-log").textContent = ""; return pollOnce(); }
    $("#olr-live").hidden = false;

    // log: append new lines, keep the DOM bounded
    const pre = $("#olr-log");
    if (job.log.length) {
      const stick = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 40;
      pre.textContent += (pre.textContent ? "\n" : "") + job.log.join("\n");
      RUN.logLines += job.log.length;
      if (RUN.logLines > 4000) {
        const lines = pre.textContent.split("\n"); pre.textContent = lines.slice(-3000).join("\n"); RUN.logLines = 3000;
      }
      if (stick) pre.scrollTop = pre.scrollHeight;
    }
    RUN.since = job.log_total;

    // step chips
    const icon = { pending: "·", running: "⏳", done: "✔", error: "✖", cancelled: "⛔", skipped: "—" };
    $$("[data-state]").forEach((el) => (el.textContent = ""));
    job.steps.forEach((s) => {
      const el = $(`[data-state="${s.id}"]`);
      if (el) { el.textContent = `${icon[s.status] || ""} ${s.status}${s.duration != null ? " · " + fmtDur(s.duration) : ""}`; el.dataset.st = s.status; }
    });

    RUN.running = job.status === "running";
    $("#olr-elapsed").textContent = `· ${job.status} · ${fmtDur(job.elapsed)}`;
    $("#olr-cancel").hidden = !RUN.running;
    const st = $("#olr-status");
    st.className = "ol-status " + job.status;
    st.textContent = RUN.running ? "Running…" : job.status === "done" ? "✔ Finished" :
      job.status === "cancelled" ? "⛔ Cancelled" : "✖ " + (job.error || "Failed");
    refreshRunBtn();

    const filesEl = $("#olr-files");
    if (!RUN.running && job.files.length) {
      filesEl.innerHTML = `<div class="ol-card-h" style="margin-top:14px">Files written by this run</div>
        <div class="ol-filelist">${job.files.map((f) => `<a class="file-link" href="/api/ol/file/${encodeURIComponent(f.name)}">${esc(f.name)} <span class="muted">${sizeStr(f.size)}</span></a>`).join("")}</div>
        ${job.log_file ? `<p class="ol-note">Full log saved as <code>output/option_listing/logs/${esc(job.log_file)}</code></p>` : ""}`;
    } else { filesEl.innerHTML = ""; }

    if (RUN.running) RUN.timer = setTimeout(() => pollOnce(), 1000);
  }

  // ======================================================================
  //  PARAMETERS
  // ======================================================================
  const PRM = { data: null, vals: null, loaded: "" };
  const getP = (o, path) => path.split(".").reduce((a, k) => (a == null ? a : a[k]), o);
  const setP = (o, path, v) => { const k = path.split("."); const last = k.pop(); let c = o; k.forEach((x) => (c = c[x] = c[x] || {})); c[last] = v; };

  async function renderParams() {
    const body = $("#ol-params-body");
    body.innerHTML = head("Option Listing — parameters", "The business rules the pipeline reads each time a step starts. Changes apply to the <b>next run</b>; every save is written to the parameter log and shows up on <a href='#' data-goto='param-stats'>Most changed parameters</a>.") + `<div id="olp-content"><div class="logs-empty">Loading…</div></div>`;
    $$("[data-goto]", body).forEach((a) => (a.onclick = (e) => { e.preventDefault(); activateView(a.dataset.goto); }));
    try { PRM.data = await api("/api/ol/params"); }
    catch (e) { $("#olp-content").innerHTML = `<div class="logs-empty">Could not load: ${esc(e.message)}</div>`; return; }
    PRM.vals = JSON.parse(JSON.stringify(PRM.data.values));
    PRM.loaded = JSON.stringify(PRM.vals);
    drawParams();
  }

  function drawParams() {
    const root = $("#olp-content");
    const groups = [];
    PRM.data.schema.forEach((s) => { let g = groups.find((x) => x.name === s.group); if (!g) groups.push((g = { name: s.group, items: [] })); g.items.push(s); });

    const input = (s) => {
      const v = getP(PRM.vals, s.path);
      if (s.type === "bool") return `<label class="ol-switch"><input type="checkbox" data-p="${s.path}" ${v ? "checked" : ""}><span>${v ? "On" : "Off"}</span></label>`;
      if (s.type === "choice") return `<select data-p="${s.path}">${s.choices.map((c) => `<option ${c === v ? "selected" : ""}>${esc(c)}</option>`).join("")}</select>`;
      return `<input type="number" data-p="${s.path}" value="${v}" min="${s.min}" max="${s.max}" step="${s.step}">`;
    };
    const item = (s) => {
      const v = getP(PRM.vals, s.path), d = getP(PRM.data.defaults, s.path);
      const mod = JSON.stringify(v) !== JSON.stringify(d);
      return `<div class="ol-param${mod ? " mod" : ""}" data-row="${s.path}">
        <div class="ol-param-top"><span class="ol-param-label">${esc(s.label)}</span>${input(s)}</div>
        <div class="ol-param-help">${esc(s.help)}</div>
        <div class="ol-param-meta">used by step ${s.steps.join(", ")} · default <b class="mono">${esc(String(d))}</b>${mod ? ' · <span class="ol-modtag">changed from default</span>' : ""}</div></div>`;
    };
    const cards = groups.map((g) => {
      const caps = g.name.startsWith("Concept cap");
      const gh = (PRM.data.group_help || {})[g.name];
      const intro = gh ? `<p class="ol-note ol-group-help" style="margin-top:0">${esc(gh)}</p>` : "";
      return `<div class="ol-card"><div class="ol-card-h">${esc(g.name)}</div>${intro}
        ${caps ? `<div class="ol-capgrid">${g.items.map((s) => `
          <label class="ol-cap${JSON.stringify(getP(PRM.vals, s.path)) !== JSON.stringify(getP(PRM.data.defaults, s.path)) ? " mod" : ""}"><span>${esc(s.label)}</span>
            <input type="number" data-p="${s.path}" value="${getP(PRM.vals, s.path)}" min="${s.min}" max="${s.max}" step="${s.step}">
            <i class="muted">default ${getP(PRM.data.defaults, s.path)}</i></label>`).join("")}</div>`
        : g.items.map(item).join("")}</div>`;
    }).join("");

    const dirty = JSON.stringify(PRM.vals) !== PRM.loaded;
    const anyMod = JSON.stringify(PRM.vals) !== JSON.stringify(PRM.data.defaults);
    root.innerHTML = `
      <div class="ol-savebar">
        <button type="button" class="btn btn-primary" id="olp-save" ${dirty ? "" : "disabled"}>💾 Save parameters</button>
        <button type="button" class="btn btn-outline" id="olp-undo" ${dirty ? "" : "disabled"}>Undo unsaved edits</button>
        <button type="button" class="btn btn-outline" id="olp-reset" ${anyMod ? "" : "disabled"}>↺ Reset all to default</button>
        <span class="ol-status" id="olp-msg">${dirty ? "● unsaved changes" : ""}</span>
      </div>
      <div class="ol-cols">${cards}</div>
      <p class="ol-note">Still fixed in the scripts: the supply-phase order (PLANNED before READY), the pack rules (LIST = YES needs a full pack) and the engine's allocation order. Oracle queries are on the Queries page.</p>`;

    $$("[data-p]", root).forEach((el) => {
      const s = PRM.data.schema.find((x) => x.path === el.dataset.p);
      el.onchange = () => {
        let v;
        if (s.type === "bool") v = el.checked;
        else if (s.type === "choice") v = el.value;
        else { v = el.value === "" ? NaN : (s.type === "int" ? Math.trunc(+el.value) : +el.value); }
        if (typeof v === "number" && (Number.isNaN(v) || v < s.min || v > s.max)) {
          $("#olp-msg").className = "ol-status error";
          $("#olp-msg").textContent = `${s.label}: enter a number between ${s.min} and ${s.max}`;
          el.value = getP(PRM.vals, s.path); return;
        }
        setP(PRM.vals, s.path, v);
        drawParams();
      };
    });
    $("#olp-save").onclick = async () => {
      try {
        PRM.data = await post("/api/ol/params", PRM.vals);
        PRM.vals = JSON.parse(JSON.stringify(PRM.data.values)); PRM.loaded = JSON.stringify(PRM.vals);
        drawParams();
        const m = $("#olp-msg"); m.className = "ol-status done"; m.textContent = "✔ Saved — applies to the next run";
      } catch (e) { const m = $("#olp-msg"); m.className = "ol-status error"; m.textContent = "✖ " + e.message; }
    };
    $("#olp-undo").onclick = () => { PRM.vals = JSON.parse(PRM.loaded); drawParams(); };
    $("#olp-reset").onclick = async () => {
      if (!confirm("Reset every Option Listing parameter to its default value?")) return;
      try {
        PRM.data = await post("/api/ol/params/reset");
        PRM.vals = JSON.parse(JSON.stringify(PRM.data.values)); PRM.loaded = JSON.stringify(PRM.vals);
        drawParams();
        const m = $("#olp-msg"); m.className = "ol-status done"; m.textContent = "✔ Reset to defaults";
      } catch (e) { const m = $("#olp-msg"); m.className = "ol-status error"; m.textContent = "✖ " + e.message; }
    };
  }

  // ======================================================================
  //  COLOUR GRID
  // ======================================================================
  const GRID = { data: null, rows: null, loaded: "" };

  async function renderGrid() {
    const body = $("#ol-grid-body");
    body.innerHTML = head("Option Listing — colour grid",
      "Static grade-cap grid: rows are the number of colours in stock, columns are store grades, cells are the cap. Saved straight into <code>option_listing/TABLE_COLOUR_DISTRIBUTION_GRID.xlsx</code> (the previous version is kept as <code>.xlsx.bak</code>); the next step-04 run uses it.") +
      `<div id="olg-content"><div class="logs-empty">Loading…</div></div>`;
    try { GRID.data = await api("/api/ol/grid"); }
    catch (e) { $("#olg-content").innerHTML = `<div class="logs-empty">Could not load: ${esc(e.message)}</div>`; return; }
    GRID.rows = JSON.parse(JSON.stringify(GRID.data.rows)); GRID.loaded = JSON.stringify(GRID.rows);
    drawGrid();
  }

  function drawGrid() {
    const root = $("#olg-content");
    const g = GRID.data.grades;
    const max = Math.max(1, ...GRID.rows.flatMap((r) => r.slice(1)));
    const heat = (v) => { const t = Math.min(1, v / max); return `hsl(${Math.round(8 + 112 * t)} 70% ${Math.round(90 - 22 * t)}%)`; };
    const dirty = JSON.stringify(GRID.rows) !== GRID.loaded;
    root.innerHTML = `
      <div class="ol-savebar">
        <button type="button" class="btn btn-primary" id="olg-save" ${dirty ? "" : "disabled"}>💾 Save grid</button>
        <button type="button" class="btn btn-outline" id="olg-undo" ${dirty ? "" : "disabled"}>Undo unsaved edits</button>
        <button type="button" class="btn btn-outline" id="olg-add">+ Add row</button>
        <span class="ol-status" id="olg-msg">${dirty ? "● unsaved changes" : ""}</span>
      </div>
      <div class="logs-tablewrap"><table class="logs-table ol-gridtable"><thead><tr><th>Colours in stock</th>${g.map((x) => `<th>${esc(x)}</th>`).join("")}<th></th></tr></thead>
        <tbody>${GRID.rows.map((r, i) => `<tr><td><input class="ol-gl" data-r="${i}" data-c="0" value="${esc(r[0])}"></td>
          ${r.slice(1).map((v, j) => `<td style="background:${heat(v)}"><input type="number" min="0" step="1" data-r="${i}" data-c="${j + 1}" value="${v}"></td>`).join("")}
          <td><button type="button" class="ol-x" data-del="${i}" title="Delete row">✕</button></td></tr>`).join("")}</tbody></table></div>
      <p class="ol-note">A cell is the cap for a store of that grade when an article has that many colours in stock. "20+" is the row for 20 or more colours.</p>`;
    $$("input[data-r]", root).forEach((el) => (el.onchange = () => {
      const i = +el.dataset.r, c = +el.dataset.c;
      GRID.rows[i][c] = c === 0 ? el.value.trim() : (el.value === "" ? 0 : Math.trunc(+el.value));
      drawGrid();
    }));
    $$("[data-del]", root).forEach((b) => (b.onclick = () => { GRID.rows.splice(+b.dataset.del, 1); drawGrid(); }));
    $("#olg-add", root).onclick = () => { GRID.rows.push(["", ...g.map(() => 0)]); drawGrid(); };
    $("#olg-undo", root).onclick = () => { GRID.rows = JSON.parse(GRID.loaded); drawGrid(); };
    $("#olg-save", root).onclick = async () => {
      try {
        GRID.data = await post("/api/ol/grid", { rows: GRID.rows });
        GRID.rows = JSON.parse(JSON.stringify(GRID.data.rows)); GRID.loaded = JSON.stringify(GRID.rows);
        drawGrid();
        const m = $("#olg-msg"); m.className = "ol-status done"; m.textContent = "✔ Saved — the next step-04 run will use it";
      } catch (e) { const m = $("#olg-msg"); m.className = "ol-status error"; m.textContent = "✖ " + e.message; }
    };
  }

  // ======================================================================
  //  DASHBOARD
  // ======================================================================
  const DASH = { date: "" };

  async function renderDash() {
    const body = $("#ol-dash-body");
    body.innerHTML = head("Option Listing — dashboard", "Totals and breakdowns of one day's <code>ColourDist_Final</code> allocation.") +
      `<div id="old-content"><div class="logs-empty">Loading… (a full day's file is about 150 MB, the first load takes several seconds)</div></div>`;
    let d;
    try { d = await api("/api/ol/dashboard" + (DASH.date ? "?date=" + DASH.date : "")); }
    catch (e) { $("#old-content").innerHTML = `<div class="logs-empty">Could not load: ${esc(e.message)}</div>`; return; }
    drawDash(d);
  }

  const bars = (rows, valKey, labelKey, extra) => {
    const max = Math.max(1, ...rows.map((r) => r[valKey]));
    return `<div class="ol-bars">${rows.map((r) => `
      <div class="ol-bar"><span class="ol-bar-l" title="${esc(r[labelKey])}">${esc(r[labelKey])}</span>
        <span class="ol-bar-t"><i style="width:${Math.round(r[valKey] / max * 100)}%"></i></span>
        <b>${fmt(r[valKey])}</b>${extra ? `<em>${extra(r)}</em>` : ""}</div>`).join("")}</div>`;
  };

  function drawDash(d) {
    const root = $("#old-content");
    if (!d.available) { root.innerHTML = `<div class="logs-empty">${esc(d.message)}</div>`; return; }
    const k = d.kpis;
    const kp = (t, v, s) => `<div class="ol-kpi"><span>${t}</span><b>${v}</b>${s ? `<i>${s}</i>` : ""}</div>`;
    const tbl = (rows, nameHead) => `<div class="logs-tablewrap"><table class="logs-table"><thead><tr><th>${nameHead}</th><th class="right">Stores</th><th class="right">Requirement</th><th class="right">Allocated</th><th class="right">Fill %</th></tr></thead><tbody>
      ${rows.map((r) => `<tr><td>${esc(r.name)}</td><td class="right">${fmt(r.stores)}</td><td class="right">${fmt(r.req)}</td><td class="right">${fmt(r.alloc)}</td><td class="right"><span class="${r.fill_pct < d.min_fill_pct ? "ol-low" : ""}">${r.fill_pct}</span></td></tr>`).join("")}</tbody></table></div>`;
    root.innerHTML = `
      <div class="results-toolbar">
        <label class="results-field">Run date
          <select id="old-date">${d.dates.map((x) => `<option value="${x}" ${x === d.date ? "selected" : ""}>${dateStr(x)}</option>`).join("")}</select></label>
        <span class="muted">Source: <code>${esc(d.file)}</code> · ${fmt(k.rows)} rows</span>
        <button type="button" class="btn btn-outline btn-sm" id="old-refresh">↻ Refresh</button>
      </div>
      ${(d.warnings || []).map((w) => `<div class="ol-warn">⚠ ${esc(w)}</div>`).join("")}
      <div class="ol-kpis">
        ${kp("Units allocated", fmt(k.units), `of ${fmt(k.grc_units)} GRC units · ${k.utilisation_pct}% used`)}
        ${kp("Stores", fmt(k.stores))}${kp("Articles", fmt(k.articles))}${kp("Concepts", fmt(k.concepts))}
        ${kp("Listable rows (YES)", fmt(k.listed_rows), `${fmt(k.listed_units)} units`)}
        ${kp("New vs carried forward", fmt(k.new_units), `new units · ${fmt(k.frozen_units)} frozen from earlier runs`)}
      </div>
      <div class="ol-cols">
        <div class="ol-card"><div class="ol-card-h">By store grade</div>${tbl(d.by_grade, "Grade")}</div>
        <div class="ol-card"><div class="ol-card-h">By supply phase</div>${tbl(d.by_phase, "Phase")}</div>
        <div class="ol-card"><div class="ol-card-h">Top departments by units</div>${bars(d.by_department, "alloc", "name", (r) => r.fill_pct + "% fill")}</div>
        <div class="ol-card"><div class="ol-card-h">Dispatch share by colour family</div>${bars(d.by_family, "alloc", "name")}</div>
        <div class="ol-card"><div class="ol-card-h">Store fill % distribution</div>
          ${bars(d.fill_hist.map((r) => ({ name: r.bucket, v: r.stores })), "v", "name")}
          <p class="ol-note">Fill % = allocated ÷ requirement for the store. Audit threshold: ${d.min_fill_pct}%.</p></div>
        <div class="ol-card"><div class="ol-card-h">Why rows got what they got</div>
          <div class="logs-tablewrap"><table class="logs-table"><thead><tr><th>Remark (numbers shown as #)</th><th class="right">Rows</th><th class="right">Units</th></tr></thead><tbody>
          ${d.remarks.map((r) => `<tr><td class="small">${esc(r.remark)}</td><td class="right">${fmt(r.rows)}</td><td class="right">${fmt(r.units)}</td></tr>`).join("")}</tbody></table></div></div>
      </div>
      <div class="ol-card"><div class="ol-card-h">${fmt(d.below_min_total)} stores below the ${d.min_fill_pct}% fill threshold ${d.below_min_total > d.below_min.length ? `<span class="muted">(showing the worst ${d.below_min.length})</span>` : ""}</div>
        ${d.below_min.length ? `<div class="logs-tablewrap" style="max-height:340px;overflow:auto"><table class="logs-table"><thead><tr><th>Store</th><th>Grade</th><th class="right">Requirement</th><th class="right">Allocated</th><th class="right">Fill %</th></tr></thead><tbody>
          ${d.below_min.map((r) => `<tr><td>${esc(r.store)}</td><td>${esc(r.grade)}</td><td class="right">${fmt(r.req)}</td><td class="right">${fmt(r.alloc)}</td><td class="right ol-low">${r.fill_pct}</td></tr>`).join("")}</tbody></table></div>` : `<div class="logs-empty">None — every store meets the threshold.</div>`}</div>`;
    $("#old-date").onchange = (e) => { DASH.date = e.target.value; renderDash(); };
    $("#old-refresh").onclick = renderDash;
  }

  // ======================================================================
  //  FILES
  // ======================================================================
  const FIL = { date: "", step: "", q: "" };

  async function renderFiles() {
    const body = $("#ol-files-body");
    body.innerHTML = head("Option Listing — files &amp; downloads", "Everything the pipeline has written to the output folder.") + `<div id="olf-content"><div class="logs-empty">Loading…</div></div>`;
    let d;
    try { d = await api("/api/ol/files"); }
    catch (e) { $("#olf-content").innerHTML = `<div class="logs-empty">Could not load: ${esc(e.message)}</div>`; return; }
    drawFiles(d);
  }

  function drawFiles(d) {
    const root = $("#olf-content");
    const steps = ["00", "02", "03", "07", "08", "04", "05", "06"];
    const rows = d.files.filter((f) => (!FIL.date || f.date === FIL.date) && (!FIL.step || f.step === FIL.step) &&
      (!FIL.q || f.name.toLowerCase().includes(FIL.q.toLowerCase())));
    root.innerHTML = `
      ${(d.warnings || []).map((w) => `<div class="ol-warn">⚠ ${esc(w)}</div>`).join("")}
      <div class="results-toolbar">
        <label class="results-field">Date <select id="olf-date"><option value="">All dates</option>${d.dates.map((x) => `<option value="${x}" ${x === FIL.date ? "selected" : ""}>${dateStr(x)}</option>`).join("")}</select></label>
        <label class="results-field">Step <select id="olf-step"><option value="">All steps</option>${steps.map((x) => `<option value="${x}" ${x === FIL.step ? "selected" : ""}>Step ${x}</option>`).join("")}</select></label>
        <label class="results-field results-search">Search <input id="olf-q" type="search" value="${esc(FIL.q)}" placeholder="file name…" autocomplete="off"></label>
        ${FIL.date ? `<a class="btn btn-primary btn-sm" href="/api/ol/zip/${FIL.date}">⬇ ZIP of ${dateStr(FIL.date)}</a>` : ""}
        <button type="button" class="btn btn-outline btn-sm" id="olf-refresh">↻ Refresh</button>
      </div>
      <div class="muted" style="margin:6px 0 10px">${fmt(rows.length)} of ${fmt(d.files.length)} files · folder <code>${esc(d.folder)}</code>${FIL.date ? "" : " · pick a date to get a ZIP of that day"}</div>
      <div class="logs-tablewrap"><table class="logs-table"><thead><tr><th>File</th><th>Step</th><th>Date</th><th class="right">Size</th><th>Modified</th><th></th></tr></thead><tbody>
        ${rows.map((f) => `<tr><td class="mono small">${esc(f.name)}</td><td>${f.step || "—"}</td><td>${dateStr(f.date)}</td><td class="right">${sizeStr(f.size)}</td>
          <td class="small">${esc(fmtTs(f.mtime))}</td><td><a class="file-link" href="/api/ol/file/${encodeURIComponent(f.name)}">⬇ download</a></td></tr>`).join("") ||
        `<tr><td colspan="6" class="logs-empty">No files match. Run the pipeline to create some.</td></tr>`}</tbody></table></div>`;
    $("#olf-date").onchange = (e) => { FIL.date = e.target.value; drawFiles(d); };
    $("#olf-step").onchange = (e) => { FIL.step = e.target.value; drawFiles(d); };
    $("#olf-q").oninput = (e) => { FIL.q = e.target.value; const pos = e.target.selectionStart; drawFiles(d); const q = $("#olf-q"); q.focus(); q.setSelectionRange(pos, pos); };
    $("#olf-refresh").onclick = renderFiles;
  }

  // ======================================================================
  //  HOW IT WORKS
  // ======================================================================
  function renderDocs() {
    const body = $("#ol-docs-body");
    body.innerHTML = head("Option Listing — how it works", "What each step does, the business rules in force, and the open issues recorded by the previous owner. Full notes: <code>option_listing/docs/OPTION_LISTING_NOTES.md</code>.") + `
      <div class="ol-card"><div class="ol-card-h">Pipeline</div>
        <ol class="ol-doc">
          <li><b>00 Download</b> — one Oracle session pulls GRC (stock received), REQ (store requirement), sales, last-year sales, article grid, prepack, store master, colour family, MC requirement and the previous allocation (<code>T_CLR_CONCEPT_AW26_V1</code>). Note the GRC window is the last 365 days.</li>
          <li><b>02 Process GRC</b> — splits stock into dispatch / hold (PLANNED 60%, READY 100%). A report only: step 04 reads <code>GRC_RAW</code> and applies the ratio itself.</li>
          <li><b>03 Process REQ</b> — adjusted REQ = max(REQ, units sold); rebuilds the size-group demand the Oracle view omits (rows marked <code>SZ_GAP_RECON</code>, assuming zero store stock).</li>
          <li><b>07 / 08 Sell-through and eligibility</b> — last-year sell-through ≥ 60% → Y, 30–60% → CONDITIONAL, &lt; 30% → N, no history → NEW. In step 04 this only influences colour ranking; it is <i>not</i> a gate.</li>
          <li><b>04 Engine</b> — joins REQ to GRC per store × article × MRP × size group, freezes rows already listed (YES) in earlier runs, allocates PLANNED before READY, applies concept caps, min-fill top-up, pack minimums (<code>grid_pack_min</code>), then the round-robin reclaim, the last-year hold and remarks.</li>
          <li><b>05 / 06</b> — management workbook and a self-audit (A1–A9).</li>
        </ol></div>
      <div class="ol-cols">
        <div class="ol-card"><div class="ol-card-h">Rules in force</div><ul class="ol-doc">
          <li>PLANNED is allocated before READY; READY only sees REQ that PLANNED left.</li>
          <li>A row is listable (LIST_Tag = YES) only if its quantity ≥ one full display pack.</li>
          <li><code>concentrate</code> strategy serves fewer stores fully rather than many thinly.</li>
          <li>Rows already YES in an earlier run are frozen and never clawed back.</li>
          <li>Last-year hold: store × department × display with sell-through &lt; 15%, contribution &lt; 2% and colour history is zeroed (units are not redistributed).</li>
        </ul></div>
        <div class="ol-card"><div class="ol-card-h">How to read a result row</div>
          <p class="ol-note" style="margin-top:0">In <code>ColourDist_Final</code>, read in order: <code>supply_phase</code>, <code>grc_qty</code>, <code>store_MRP_req</code>, <code>grid_pack_min</code>, <code>color_rank</code>, <code>allocated</code>, <code>Is_Frozen</code>, <code>Final_allocate_qty</code>, <code>LIST_Tag</code>, <code>Alloc_Remark</code>. When <code>Is_Frozen</code> is YES the quantity is a carried-forward earlier shipment, not a new decision.</p></div>
      </div>
      <div class="ol-card"><div class="ol-card-h">Open issues from the previous owner (not changed by the merge)</div><ul class="ol-doc">
        <li><b>Stock may be double-counted.</b> Step 00 pulls 365 days of GRC, so the pool is cumulative while the engine assumes incremental stock. The owner must confirm the intended window.</li>
        <li>Audit shows A1, A4 and A9 failures on the 10-01 run.</li>
        <li>The YES-freeze changelog describes config keys that don't exist in the code.</li>
        <li>Round-robin reclaim places very little (most candidates have REQ below one pack) — a business decision.</li>
        <li>Policy choices still undecided: eligibility gate on/off, last-year hold level, full-REQ-below-pack as listable, min-fill target vs audit threshold.</li>
      </ul></div>`;
  }


  // ======================================================================
  //  QUERIES
  // ======================================================================
  const QRY = { data: null, drafts: {}, open: new Set(), previews: {} };

  async function renderQueries() {
    const body = $("#ol-queries-body");
    body.innerHTML = head("Option Listing — queries",
      "The Oracle SQL behind steps 00 (download) and 07 (sell-through). Edit, preview the first 10 rows, and save; the next run uses the saved text. Only read-only SQL is accepted. " +
      "<code>{placeholders}</code> are filled in at run time (date ranges and so on). Every save is written to the parameter log.") +
      `<div id="olq-content"><div class="logs-empty">Loading…</div></div>`;
    try { QRY.data = await api("/api/ol/queries"); }
    catch (e) { $("#olq-content").innerHTML = `<div class="logs-empty">Could not load: ${esc(e.message)}</div>`; return; }
    drawQueries();
  }

  function drawQueries() {
    const root = $("#olq-content");
    const qs = QRY.data.queries;
    const draft = (q) => (q.key in QRY.drafts ? QRY.drafts[q.key] : q.sql);
    const cards = qs.map((q) => {
      const open = QRY.open.has(q.key);
      const d = draft(q);
      const dirty = d !== q.sql;
      const pv = QRY.previews[q.key];
      return `<div class="ol-card ol-q${open ? " open" : ""}" data-q="${q.key}">
        <div class="ol-q-head" data-toggle="${q.key}">
          <span class="ol-step-id">${q.step}</span>
          <div class="ol-q-title"><b>${esc(q.label)}</b>
            <span class="ol-q-meta">→ <code>${esc(q.file)}_&lt;date&gt;.csv</code> · ${esc(q.tables)}</span></div>
          ${q.modified ? '<span class="ol-modtag">edited</span>' : ""}${dirty ? '<span class="ol-modtag">unsaved</span>' : ""}
          <span class="ol-q-caret">${open ? "▾" : "▸"}</span>
        </div>
        ${open ? `<div class="ol-q-body">
          ${q.vars.length ? `<div class="ol-note" style="margin:0 0 6px">Run-time placeholders: ${q.vars.map((v) => `<code>{${esc(v)}}</code>`).join(" ")}</div>` : ""}
          <textarea class="ol-sql" data-sql="${q.key}" spellcheck="false" rows="${Math.min(28, Math.max(6, d.split("\n").length + 1))}">${esc(d)}</textarea>
          <div class="ol-q-actions">
            <button type="button" class="btn btn-primary btn-sm" data-save="${q.key}" ${dirty ? "" : "disabled"}>💾 Save</button>
            <button type="button" class="btn btn-outline btn-sm" data-preview="${q.key}">▶ Preview 10 rows</button>
            <button type="button" class="btn btn-outline btn-sm" data-undo="${q.key}" ${dirty ? "" : "disabled"}>Undo edits</button>
            <button type="button" class="btn btn-outline btn-sm" data-reset="${q.key}" ${q.modified || dirty ? "" : "disabled"}>↺ Reset to default</button>
            <span class="ol-status" id="olq-msg-${q.key}"></span>
          </div>
          <div id="olq-pv-${q.key}">${pv ? previewTable(pv) : ""}</div>
        </div>` : ""}
      </div>`;
    }).join("");
    root.innerHTML = cards;

    $$("[data-toggle]", root).forEach((h) => (h.onclick = () => {
      const k = h.dataset.toggle; QRY.open.has(k) ? QRY.open.delete(k) : QRY.open.add(k); drawQueries();
    }));
    $$("textarea[data-sql]", root).forEach((t) => (t.oninput = () => {
      const k = t.dataset.sql, q = qs.find((x) => x.key === k);
      QRY.drafts[k] = t.value;
      const dirty = t.value !== q.sql;
      const card = t.closest(".ol-q");
      $(`[data-save="${k}"]`, card).disabled = !dirty;
      $(`[data-undo="${k}"]`, card).disabled = !dirty;
      $(`[data-reset="${k}"]`, card).disabled = !(q.modified || dirty);
    }));
    const msg = (k, text, cls) => { const m = $("#olq-msg-" + k); if (m) { m.className = "ol-status " + (cls || ""); m.textContent = text; } };
    $$("[data-save]", root).forEach((b) => (b.onclick = async () => {
      const k = b.dataset.save;
      try {
        QRY.data = await post(`/api/ol/queries/${k}`, { sql: QRY.drafts[k] });
        delete QRY.drafts[k]; drawQueries(); msg(k, "✔ Saved — applies to the next run", "done");
      } catch (e) { msg(k, "✖ " + e.message, "error"); }
    }));
    $$("[data-undo]", root).forEach((b) => (b.onclick = () => { delete QRY.drafts[b.dataset.undo]; drawQueries(); }));
    $$("[data-reset]", root).forEach((b) => (b.onclick = async () => {
      const k = b.dataset.reset;
      if (!confirm("Reset this query to the original SQL?")) return;
      try { QRY.data = await post(`/api/ol/queries/${k}/reset`); delete QRY.drafts[k]; delete QRY.previews[k]; drawQueries(); msg(k, "✔ Reset to default", "done"); }
      catch (e) { msg(k, "✖ " + e.message, "error"); }
    }));
    $$("[data-preview]", root).forEach((b) => (b.onclick = async () => {
      const k = b.dataset.preview;
      msg(k, "Running on Oracle… (large queries can take a minute)", "running"); b.disabled = true;
      try {
        const r = await post(`/api/ol/queries/${k}/preview`, { sql: draft(qs.find((x) => x.key === k)) });
        QRY.previews[k] = r;
        const pv = $("#olq-pv-" + k); if (pv) pv.innerHTML = previewTable(r);
        msg(k, `✔ ${r.rows.length} rows in ${r.seconds}s`, "done");
      } catch (e) { msg(k, "✖ " + e.message, "error"); }
      b.disabled = false;
    }));
  }

  function previewTable(r) {
    const ph = Object.entries(r.placeholders || {});
    return `${ph.length ? `<div class="ol-note">Placeholders used for this preview: ${ph.map(([k, v]) => `<code>${esc(k)}</code> = <code>${esc(v)}</code>`).join(" · ")}</div>` : ""}
      <div class="logs-tablewrap" style="max-height:320px;overflow:auto"><table class="logs-table"><thead><tr>${r.columns.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
      <tbody>${r.rows.map((row) => `<tr>${row.map((v) => `<td class="small">${esc(v)}</td>`).join("")}</tr>`).join("") || `<tr><td class="logs-empty" colspan="${r.columns.length}">No rows.</td></tr>`}</tbody></table></div>`;
  }


  // ======================================================================
  //  RESULTS · journey · parameters used · compare
  // ======================================================================
  const RES = { files: null, file: "", tab: "rows", meta: null, offset: 0, limit: 50, row: null,
                f: { q: "", store: "", department: "", tag: "", phase: "", frozen: "", allocated: "", nonzero: false },
                cmp: { base: "", dim: "DEPARTMENT" } };

  async function renderResults() {
    const body = $("#ol-results-body");
    body.innerHTML = head("Option Listing — results &amp; journey",
      "Open any run's allocation, click a row to see how it got its quantity and YES/NO, see the parameters that run used (and set them again), or compare it with the previous run.") +
      `<div id="olres-top"><div class="logs-empty">Loading…</div></div><div id="olres-main"></div>`;
    try { RES.files = (await api("/api/ol/results/files")).files; }
    catch (e) { $("#olres-top").innerHTML = `<div class="logs-empty">Could not load: ${esc(e.message)}</div>`; return; }
    if (!RES.files.length) { $("#olres-top").innerHTML = `<div class="logs-empty">No ColourDist_Final file yet — run the pipeline first.</div>`; return; }
    if (!RES.files.find((f) => f.name === RES.file)) { RES.file = RES.files[0].name; RES.meta = null; }
    drawResTop();
    await resLoadTab();
  }

  function drawResTop() {
    const f = RES.files.find((x) => x.name === RES.file);
    $("#olres-top").innerHTML = `
      <div class="results-toolbar">
        <label class="results-field">Run
          <select id="olres-file">${RES.files.map((x) => `<option value="${x.name}" ${x.name === RES.file ? "selected" : ""}>${dateStr(x.date)} · ${fmt(x.rows)} rows · ${sizeStr(x.size)}</option>`).join("")}</select></label>
        <div class="ol-tabs">
          ${[["rows", "Rows & journey"], ["params", "Parameters used"], ["compare", "Compare with previous"]].map(([k, l]) => `<button type="button" class="ol-tab${RES.tab === k ? " on" : ""}" data-tab="${k}">${l}</button>`).join("")}
        </div>
        <span class="muted">${f && f.exact_params ? "parameters recorded exactly" : "parameters rebuilt from the change log"}</span>
      </div>`;
    $("#olres-file").onchange = (e) => { RES.file = e.target.value; RES.meta = null; RES.offset = 0; RES.row = null; drawResTop(); resLoadTab(); };
    $$("[data-tab]", $("#olres-top")).forEach((b) => (b.onclick = () => { RES.tab = b.dataset.tab; drawResTop(); resLoadTab(); }));
  }

  async function resLoadTab() {
    const main = $("#olres-main");
    main.innerHTML = `<div class="logs-empty">Loading… (the first open of a file takes about 15 seconds)</div>`;
    try {
      if (RES.tab === "rows") await resRows();
      else if (RES.tab === "params") await resParams();
      else await resCompare();
    } catch (e) { main.innerHTML = `<div class="logs-empty">Could not load: ${esc(e.message)}</div>`; }
  }

  // ---- rows
  async function resRows() {
    if (!RES.meta) RES.meta = await api("/api/ol/results/meta?file=" + encodeURIComponent(RES.file));
    const m = RES.meta, f = RES.f;
    const opt = (arr, cur, all) => `<option value="">${all}</option>` + arr.map((x) => `<option ${x === cur ? "selected" : ""}>${esc(x)}</option>`).join("");
    $("#olres-main").innerHTML = `
      <div class="results-toolbar ol-filters">
        <label class="results-field results-search">Search <input id="olf2-q" type="search" value="${esc(f.q)}" placeholder="article, concept, store, remark…" autocomplete="off"></label>
        <label class="results-field">Store <select id="olf2-store">${opt(m.stores, f.store, "All")}</select></label>
        <label class="results-field">Department <select id="olf2-department">${opt(m.departments, f.department, "All")}</select></label>
        <label class="results-field">Phase <select id="olf2-phase">${opt(m.phases, f.phase, "All")}</select></label>
        <label class="results-field">LIST tag <select id="olf2-tag">${opt(["YES", "NO"], f.tag, "All")}</select></label>
        <label class="results-field">Frozen <select id="olf2-frozen">${opt(["YES", "NO"], f.frozen, "All")}</select></label>
        <label class="ol-check" style="margin:18px 0 0"><input type="checkbox" id="olf2-nonzero" ${f.nonzero ? "checked" : ""}> quantity &gt; 0 only</label>
      </div>
      <div id="olres-table"></div><div id="olres-detail"></div>`;
    let t = null;
    ["store", "department", "phase", "tag", "frozen"].forEach((k) => ($("#olf2-" + k).onchange = (e) => { f[k] = e.target.value; RES.offset = 0; resRowsLoad(); }));
    $("#olf2-nonzero").onchange = (e) => { f.nonzero = e.target.checked; RES.offset = 0; resRowsLoad(); };
    $("#olf2-q").oninput = (e) => { f.q = e.target.value; clearTimeout(t); t = setTimeout(() => { RES.offset = 0; resRowsLoad(); }, 350); };
    await resRowsLoad();
  }

  async function resRowsLoad() {
    const f = RES.f;
    const qs = new URLSearchParams({ file: RES.file, offset: RES.offset, limit: RES.limit, q: f.q, store: f.store, department: f.department,
      phase: f.phase, tag: f.tag, frozen: f.frozen, nonzero: f.nonzero ? 1 : 0 });
    const box = $("#olres-table");
    let d;
    try { d = await api("/api/ol/results/data?" + qs); }
    catch (e) { box.innerHTML = `<div class="logs-empty">${esc(e.message)}</div>`; return; }
    const cols = d.columns;
    const end = Math.min(d.total, RES.offset + RES.limit);
    box.innerHTML = `
      <div class="ol-pager"><span class="muted">${fmt(d.total)} rows${d.total ? ` · showing ${fmt(RES.offset + 1)}–${fmt(end)}` : ""}</span>
        <button type="button" class="btn btn-outline btn-sm" id="olp-prev" ${RES.offset ? "" : "disabled"}>‹ Prev</button>
        <button type="button" class="btn btn-outline btn-sm" id="olp-next" ${end < d.total ? "" : "disabled"}>Next ›</button></div>
      <div class="logs-tablewrap" style="overflow:auto"><table class="logs-table ol-rowtable"><thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>
        ${d.rows.map((r) => `<tr data-i="${r._i}" class="${RES.row === r._i ? "sel" : ""}">${cols.map((c) => `<td class="small${c === "LIST_Tag" ? " tag-" + r[c] : ""}" title="${esc(r[c])}">${esc(r[c])}</td>`).join("")}</tr>`).join("") ||
          `<tr><td class="logs-empty" colspan="${cols.length}">No rows match.</td></tr>`}</tbody></table></div>`;
    $("#olp-prev").onclick = () => { RES.offset = Math.max(0, RES.offset - RES.limit); resRowsLoad(); };
    $("#olp-next").onclick = () => { RES.offset += RES.limit; resRowsLoad(); };
    $$("tr[data-i]", box).forEach((tr) => (tr.onclick = () => { RES.row = +tr.dataset.i; $$("tr[data-i]", box).forEach((x) => x.classList.toggle("sel", x === tr)); resExplain(); }));
    if (RES.row != null) resExplain();
  }

  async function resExplain() {
    const box = $("#olres-detail");
    box.innerHTML = `<div class="logs-empty">Tracing the row…</div>`;
    let d;
    try { d = await api(`/api/ol/results/explain?file=${encodeURIComponent(RES.file)}&row=${RES.row}`); }
    catch (e) { box.innerHTML = `<div class="logs-empty">${esc(e.message)}</div>`; return; }
    const ev = d.evidence || {};
    const mini = (rows, cols) => rows && rows.length ? `<div class="logs-tablewrap"><table class="logs-table"><thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>${rows.map((r) => `<tr>${cols.map((c) => `<td class="small">${esc(r[c])}</td>`).join("")}</tr>`).join("")}</tbody></table></div>` : `<div class="muted small">nothing found</div>`;
    const r = d.row;
    box.innerHTML = `
      <div class="ol-card ol-journey">
        <div class="ol-card-h">How this row got its value <span class="muted" style="font-weight:400">${esc(r.store)} · ${esc(r.ARTICLE_NAME)} · ${esc(r.color)} · ${esc(r.SZ_GRP)}</span></div>
        <ol class="ol-jsteps">${d.steps.map((s) => `<li><b>${esc(s.title)}</b><span>${esc(s.text)}</span></li>`).join("")}</ol>
        ${d.params_exact ? "" : `<p class="ol-note">Ratios shown come from parameters rebuilt from the change log for this run.</p>`}
        <div class="ol-cols" style="margin-top:12px">
          <div><div class="ol-card-h">Requirement source (step 03)</div>${mini(ev.requirement, ["req", "req_original", "sale_sl_q", "req_source", "sz_gap_level", "mrp_pbs", "ttl_stk_q"])}</div>
          <div><div class="ol-card-h">Previous allocation of this store × concept</div>${mini(ev.previous_allocation, ["SZ_GRP", "FINAL_ALLOCATE_QTY", "LIST_TAG", "LIST_DATE", "DATA_SOURCE"])}</div>
          <div><div class="ol-card-h">Stock of this concept (step 02)</div>${mini(ev.stock, ["color_count", "colors", "total_grc_qty"])}</div>
          <div><div class="ol-card-h">Sell-through / eligibility ${ev.eligibility_exact === false ? '<span class="muted" style="font-weight:400">(store + department; this colour has no row)</span>' : ""}</div>${mini(ev.eligibility, ["DESC2", "LIST", "ST_BAND", "AVG_ST", "TOTAL_SL_Q", "REASON"])}</div>
        </div>
        <details style="margin-top:10px"><summary class="muted">All columns of this row</summary>
          <div class="logs-tablewrap"><table class="logs-table"><tbody>${Object.entries(r).map(([k, v]) => `<tr><td class="mono small"><b>${esc(k)}</b></td><td class="small">${esc(v)}</td></tr>`).join("")}</tbody></table></div></details>
      </div>`;
    box.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  // ---- parameters used
  async function resParams() {
    const d = await api("/api/ol/results/params?file=" + encodeURIComponent(RES.file));
    const when = new Date(d.when * 1000).toLocaleString();
    const gv = (path) => path.split(".").reduce((a, k) => (a == null ? a : a[k]), d.params);
    const groups = [];
    d.schema.forEach((sp) => { let g = groups.find((x) => x.n === sp.group); if (!g) groups.push((g = { n: sp.group, items: [] })); g.items.push(sp); });
    const diffMap = new Map(d.differs_from_current.map((x) => [x.path, x]));
    const pvOf = (v) => (v == null ? "—" : typeof v === "object" ? JSON.stringify(v) : String(v));
    const qchanged = d.differs_from_current.filter((x) => x.path.startsWith("option_listing_queries."));
    const gchanged = d.differs_from_current.filter((x) => x.path.startsWith("option_listing_grid."));
    const optStr = Object.entries(d.options || {}).map(([k, v]) => `${esc(k)}=${esc(pvOf(v))}`).join(", ") || "defaults";
    $("#olres-main").innerHTML = `
      <div class="ol-banner ${d.exact ? "ok" : "warn"}">${d.exact ? "✔ Exact: these values were saved when the run started." :
        "⚠ Rebuilt: this run predates parameter snapshots, so the values are rolled back from the change log (query and grid edits are included)."}
        <span class="muted"> · ${esc(when)} · run options: ${optStr}${d.steps ? " · steps " + d.steps.join(", ") : ""}</span></div>
      <div class="ol-savebar" style="position:static">
        <button type="button" class="btn btn-primary" id="olres-apply" ${d.differs_from_current.length ? "" : "disabled"}>⤺ Set these parameters as current</button>
        <span class="ol-status" id="olres-apply-msg">${d.differs_from_current.length ? `${d.differs_from_current.length} value(s) differ from the current settings` : "Current settings already match this run."}</span>
      </div>
      <div class="ol-cols">${groups.map((g) => `<div class="ol-card"><div class="ol-card-h">${esc(g.n)}</div>
        <table class="logs-table"><tbody>${g.items.map((sp) => { const df = diffMap.get("option_listing." + sp.path);
          return `<tr class="${df ? "ol-diffrow" : ""}"><td>${esc(sp.label)}</td><td class="mono right">${esc(pvOf(gv(sp.path)))}</td><td class="small muted">${df ? "now " + esc(pvOf(df.now)) : ""}</td></tr>`; }).join("")}</tbody></table></div>`).join("")}</div>
      ${qchanged.length ? `<div class="ol-card"><div class="ol-card-h">Queries that differ from now</div><div class="ol-note" style="margin:0">${qchanged.map((x) => `<code>${esc(x.path.split(".")[1])}</code>`).join(" ")} — open Queries to see the current SQL.</div></div>` : ""}
      ${gchanged.length ? `<div class="ol-card"><div class="ol-card-h">Colour-grid cells that differ from now</div><div class="ol-note" style="margin:0">${gchanged.slice(0, 40).map((x) => `<code>${esc(x.path.replace("option_listing_grid.", ""))}: ${esc(pvOf(x.then))} → ${esc(pvOf(x.now))}</code>`).join(" ")}</div></div>` : ""}`;
    const b = $("#olres-apply");
    b.onclick = async () => {
      if (!confirm("Make the current Option Listing parameters, queries and colour grid equal to this run's? (Logged as a restore.)")) return;
      try { const r = await post("/api/ol/results/params/apply", { file: RES.file }); await resParams();
        const m = $("#olres-apply-msg"); m.className = "ol-status done"; m.textContent = r.applied ? "✔ Applied — the next run uses these values" : "Nothing to change"; }
      catch (e) { const m = $("#olres-apply-msg"); m.className = "ol-status error"; m.textContent = "✖ " + e.message; }
    };
  }

  // ---- compare
  async function resCompare() {
    const c = RES.cmp;
    const d = await api(`/api/ol/results/compare?new=${encodeURIComponent(RES.file)}&base=${encodeURIComponent(c.base)}&dim=${encodeURIComponent(c.dim)}`)
      .catch((e) => ({ error: e.message }));
    if (d.error) { $("#olres-main").innerHTML = `<div class="logs-empty">${esc(d.error)}</div>`; return; }
    c.base = d.base;
    const delta = (a, b) => { const x = a - b; return `<i class="${x > 0 ? "up" : x < 0 ? "down" : ""}">${x > 0 ? "+" : ""}${fmt(Math.round(x))}</i>`; };
    const kp = (t, a, b) => `<div class="cmp-card"><span>${t}</span><b>${fmt(Math.round(a))}</b><em>was ${fmt(Math.round(b))} ${delta(a, b)}</em></div>`;
    const tn = d.totals_new, tb = d.totals_base;
    const maxd = Math.max(1, ...d.groups.map((g) => Math.abs(g.d_units)));
    const mv = (rows) => `<div class="logs-tablewrap"><table class="logs-table"><thead><tr><th>Store</th><th>Department</th><th>Article</th><th>Colour</th><th class="right">Was</th><th class="right">Now</th><th class="right">Δ</th><th>Tag</th></tr></thead><tbody>
      ${rows.map((r) => `<tr><td>${esc(r.store)}</td><td class="small">${esc(r.department)}</td><td class="small">${esc(r.article)}</td><td class="small">${esc(r.color)}</td><td class="right">${fmt(r.base)}</td><td class="right">${fmt(r.new)}</td><td class="right ${r.delta > 0 ? "ol-up" : "ol-low"}">${r.delta > 0 ? "+" : ""}${fmt(r.delta)}</td><td class="small">${esc(r.tag_base)} → ${esc(r.tag_new)}</td></tr>`).join("") || `<tr><td colspan="8" class="logs-empty">None.</td></tr>`}</tbody></table></div>`;
    $("#olres-main").innerHTML = `
      <div class="results-toolbar">
        <label class="results-field">Compare against
          <select id="olc-base">${RES.files.filter((f) => f.name !== RES.file).map((f) => `<option value="${f.name}" ${f.name === d.base ? "selected" : ""}>${dateStr(f.date)}</option>`).join("")}</select></label>
        <label class="results-field">Group by
          <select id="olc-dim">${d.dims.map((x) => `<option ${x === d.dim ? "selected" : ""}>${esc(x)}</option>`).join("")}</select></label>
      </div>
      <div class="ol-banner ${d.param_diff.length ? "warn" : "ok"}">${d.param_diff.length ? `${d.param_diff.length} parameter/query/grid value(s) differ between these runs` : "Same parameters in both runs — differences come from the data"}${d.params_exact ? "" : " (older run: rebuilt from the change log)"}</div>
      <div class="ol-kpis cmp">${kp("Units allocated", tn.units, tb.units)}${kp("YES rows", tn.yes_rows, tb.yes_rows)}${kp("YES units", tn.yes_units, tb.yes_units)}${kp("Rows", tn.rows, tb.rows)}${kp("Stores", tn.stores, tb.stores)}</div>
      <div class="ol-note">Rows compared on store + concept + size group: <b>${fmt(d.summary.changed)}</b> changed quantity · <b>${fmt(d.summary.added)}</b> new · <b>${fmt(d.summary.dropped)}</b> gone · ${fmt(d.summary.same)} unchanged ·
        YES→NO <b>${fmt(d.flips.yes_to_no)}</b> · NO→YES <b>${fmt(d.flips.no_to_yes)}</b></div>
      <div class="ol-card"><div class="ol-card-h">By ${esc(d.dim)} — biggest changes in units</div>
        <div class="logs-tablewrap"><table class="logs-table"><thead><tr><th>${esc(d.dim)}</th><th class="right">Was</th><th class="right">Now</th><th class="right">Δ units</th><th></th><th class="right">YES rows Δ</th></tr></thead><tbody>
        ${d.groups.map((g) => `<tr><td>${esc(g.name)}</td><td class="right">${fmt(Math.round(g.units_base))}</td><td class="right">${fmt(Math.round(g.units_new))}</td><td class="right ${g.d_units > 0 ? "ol-up" : g.d_units < 0 ? "ol-low" : ""}">${g.d_units > 0 ? "+" : ""}${fmt(Math.round(g.d_units))}</td>
          <td style="width:140px"><span class="ol-bar-t"><i style="width:${Math.round(Math.abs(g.d_units) / maxd * 100)}%;background:${g.d_units < 0 ? "var(--danger)" : "var(--success)"}"></i></span></td><td class="right">${g.d_yes > 0 ? "+" : ""}${fmt(g.d_yes)}</td></tr>`).join("")}</tbody></table></div></div>
      <div class="ol-cols"><div class="ol-card"><div class="ol-card-h">Biggest increases</div>${mv(d.up)}</div><div class="ol-card"><div class="ol-card-h">Biggest decreases</div>${mv(d.down)}</div></div>
      ${d.param_diff.length ? `<div class="ol-card"><div class="ol-card-h">What changed in the settings</div><div class="logs-tablewrap"><table class="logs-table"><thead><tr><th>Setting</th><th>Was</th><th>Now</th></tr></thead><tbody>
        ${d.param_diff.map((x) => `<tr><td class="mono small">${esc(x.path)}</td><td class="small">${esc(String(x.base).slice(0, 160))}</td><td class="small">${esc(String(x.new).slice(0, 160))}</td></tr>`).join("")}</tbody></table></div></div>` : ""}`;
    $("#olc-base").onchange = (e) => { c.base = e.target.value; resLoadTab(); };
    $("#olc-dim").onchange = (e) => { c.dim = e.target.value; resLoadTab(); };
  }

  // ======================================================================
  window.olActivate = function (name) {
    ({ "ol-run": renderRun, "ol-params": renderParams, "ol-grid": renderGrid,
       "ol-dash": renderDash, "ol-files": renderFiles, "ol-docs": renderDocs, "ol-queries": renderQueries, "ol-results": renderResults })[name]?.();
  };
})();
