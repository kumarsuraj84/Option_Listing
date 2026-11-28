/* Files & downloads — every output file written by Modules 1-8.
   Backend: /api/files, /api/files/download/<module>/<name>, /api/files/zip (pipeline/files.py).
   Relies on escH / fmtTs from app.js. Loaded after app.js. */
(function () {
  "use strict";

  const $ = (sel, root) => (root || document).querySelector(sel);
  const esc = (s) => escH(s == null ? "" : String(s));
  const fmt = (n) => (n == null || Number.isNaN(n) ? "—" : Number(n).toLocaleString());
  const sizeStr = (b) => (b >= 1048576 ? (b / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1024)) + " KB");
  const dateStr = (d) => (d && d.length === 8 ? `${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6)}` : d || "—");

  const F = { module: "", date: "", kind: "", q: "", data: null };

  async function load() {
    const body = $("#files-body");
    body.innerHTML = `<div class="view-heading"><h1>Files &amp; downloads</h1>
      <p class="view-sub">Everything Modules 1–8 have written to the output folder. Option Listing's own pipeline files are on its own page.</p></div>
      <div id="files-content"><div class="logs-empty">Loading…</div></div>`;
    try {
      const r = await fetch("/api/files");
      if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
      F.data = await r.json();
    } catch (e) {
      $("#files-content").innerHTML = `<div class="logs-empty">Could not load: ${esc(e.message)}</div>`;
      return;
    }
    draw();
  }

  function draw() {
    const d = F.data;
    const label = Object.fromEntries(d.modules.map((m) => [m.key, m.label]));
    const rows = d.files.filter((f) =>
      (!F.module || f.module === F.module) && (!F.date || f.date === F.date) &&
      (!F.kind || f.kind === F.kind) && (!F.q || f.name.toLowerCase().includes(F.q.toLowerCase())));
    const zipQs = new URLSearchParams();
    if (F.module) zipQs.set("module", F.module);
    if (F.date) zipQs.set("date", F.date);
    if (F.kind) zipQs.set("kind", F.kind);
    const canZip = !!(F.module || F.date) && rows.length > 0;
    const mod = d.modules.find((m) => m.key === F.module);

    $("#files-content").innerHTML = `
      <div class="results-toolbar">
        <label class="results-field">Module <select id="fl-module"><option value="">All modules</option>
          ${d.modules.map((m) => `<option value="${m.key}" ${m.key === F.module ? "selected" : ""}>${esc(m.label)}</option>`).join("")}</select></label>
        <label class="results-field">Date <select id="fl-date"><option value="">All dates</option>
          ${d.dates.map((x) => `<option value="${x}" ${x === F.date ? "selected" : ""}>${dateStr(x)}</option>`).join("")}</select></label>
        <label class="results-field">Type <select id="fl-kind">
          <option value="">All files</option>
          <option value="export" ${F.kind === "export" ? "selected" : ""}>Excel exports</option>
          <option value="data" ${F.kind === "data" ? "selected" : ""}>CSV data</option></select></label>
        <label class="results-field results-search">Search <input id="fl-q" type="search" value="${esc(F.q)}" placeholder="file name…" autocomplete="off"></label>
        ${canZip ? `<a class="btn btn-primary btn-sm" href="/api/files/zip?${zipQs}">⬇ ZIP of these ${fmt(rows.length)} files</a>` : ""}
        <button type="button" class="btn btn-outline btn-sm" id="fl-refresh">↻ Refresh</button>
      </div>
      <div class="muted" style="margin:6px 0 10px">${fmt(rows.length)} of ${fmt(d.files.length)} files${mod ? ` · ${esc(mod.purpose)} · folder <code>${esc(mod.folder)}</code>` : ""}${canZip ? "" : " · pick a module or a date to get a ZIP"}</div>
      <div class="logs-tablewrap"><table class="logs-table"><thead><tr><th>File</th><th>Module</th><th>Type</th><th>Date</th><th class="right">Size</th><th>Modified</th><th></th></tr></thead><tbody>
        ${rows.map((f) => `<tr><td class="mono small">${esc(f.name)}</td><td class="small">${f.module === "0" ? "Legacy" : "M" + f.module}</td>
          <td class="small">${f.kind === "export" ? "Excel" : "CSV"}</td><td>${dateStr(f.date)}</td><td class="right">${sizeStr(f.size)}</td>
          <td class="small">${esc(fmtTs(f.mtime))}</td>
          <td><a class="file-link" href="/api/files/download/${f.module}/${encodeURIComponent(f.name)}">⬇ download</a></td></tr>`).join("") ||
        `<tr><td colspan="7" class="logs-empty">No files match.</td></tr>`}</tbody></table></div>`;

    $("#fl-module").onchange = (e) => { F.module = e.target.value; draw(); };
    $("#fl-date").onchange = (e) => { F.date = e.target.value; draw(); };
    $("#fl-kind").onchange = (e) => { F.kind = e.target.value; draw(); };
    $("#fl-q").oninput = (e) => {
      F.q = e.target.value; const pos = e.target.selectionStart; draw();
      const q = $("#fl-q"); q.focus(); q.setSelectionRange(pos, pos);
    };
    $("#fl-refresh").onclick = load;
  }

  window.filesActivate = load;
})();
