// ============================================================
//  Module 1 — individual datasets panel (run one requirement / table)
//  Needs buildPayload() and runModule() from app.js (loaded before this file).
// ============================================================
(function () {
  const toggle = document.getElementById("m1-toggle");
  const panel = document.getElementById("m1-panel");
  if (!toggle || !panel) return;
  const openGroups = new Set();
  let busy = false;
  const fmtSize = (b) => b == null ? "" : b > 1048576 ? (b / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1024)) + " KB";
  const esc = (t) => String(t).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  async function load() {
    const r = await fetch("/api/module1/datasets");
    const j = await r.json();
    render(j.groups || []);
  }

  function runOnly(names) {
    if (busy || !names.length) return;
    busy = true;
    panel.querySelectorAll("button").forEach((b) => (b.disabled = true));
    const p = buildPayload("1");
    p.only = names;
    p.source = "db";          // single-table runs always fetch fresh from Oracle
    p.reuse_cache = false;   // ...and never reuse the cached CSV
    runModule("1", p).then(() => { busy = false; load(); });
    const sec = document.querySelector('.module[data-module="1"] .steps');
    if (sec) sec.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  async function preview(file, holder) {
    holder.innerHTML = '<div class="m1-note">Loading…</div>';
    try {
      const r = await fetch("/api/module1/preview/" + encodeURIComponent(file));
      const j = await r.json();
      if (j.error) { holder.innerHTML = '<div class="m1-note">' + esc(j.error) + "</div>"; return; }
      let h = '<div class="m1-sum"><b>' + esc(j.file) + "</b> — " + j.rows.toLocaleString() + " rows";
      Object.entries(j.totals || {}).forEach(([c, t]) => {
        h += " · " + esc(c) + ": sum " + Math.round(t.sum).toLocaleString() + ", " + t.positive.toLocaleString() + " rows > 0, " + t.blank.toLocaleString() + " blank";
      });
      h += "</div>";
      if (!j.rows) h += '<div class="m1-note">The file has no data rows (header only).</div>';
      else {
        h += "<table><thead><tr>" + j.columns.map((c) => "<th>" + esc(c) + "</th>").join("") + "</tr></thead><tbody>";
        j.sample.forEach((row) => { h += "<tr>" + row.map((v) => "<td>" + esc(v) + "</td>").join("") + "</tr>"; });
        h += "</tbody></table>";
      }
      holder.innerHTML = h;
    } catch (e) { holder.innerHTML = '<div class="m1-note">' + esc(String(e)) + "</div>"; }
  }

  function render(groups) {
    panel.innerHTML = "";
    groups.forEach((g) => {
      const active = g.datasets.filter((d) => d.active);
      const isReq = g.id.endsWith("_req");
      const el = document.createElement("div");
      el.className = "m1-group" + (openGroups.has(g.id) ? " open" : "");
      const head = document.createElement("div");
      head.className = "m1-group-head";
      head.innerHTML = '<span class="m1-caret">▸</span><span class="m1-gname">' + esc(g.label) + '</span><span class="m1-gcount">' + active.length + " tables</span>";
      const runG = document.createElement("button");
      runG.className = "m1-btn primary";
      runG.textContent = isReq ? "Run & compute" : "Run all tables";
      runG.title = "Fetch from Oracle every active table of this group" + (isReq ? " and rebuild the requirement file" : "");
      runG.disabled = !active.length;
      runG.onclick = (e) => { e.stopPropagation(); runOnly(active.map((d) => d.name)); };
      head.appendChild(runG);
      head.onclick = () => {
        el.classList.toggle("open");
        if (el.classList.contains("open")) openGroups.add(g.id); else openGroups.delete(g.id);
      };
      el.appendChild(head);

      const tbl = document.createElement("div");
      tbl.className = "m1-table";
      if (isReq) {
        const n = document.createElement("div");
        n.className = "m1-note";
        n.textContent = "“Run & compute” fetches these tables and rebuilds the requirement file. A single-table Run only refreshes that table and uses the other tables already on disk. Preview the requirement file (the first row of the list) to see the result.";
        tbl.appendChild(n);
      }
      g.datasets.forEach((d) => {
        const row = document.createElement("div");
        row.className = "m1-row" + (d.active ? "" : " inactive");
        const meta = d.exists ? esc(d.modified) + " · " + fmtSize(d.size) : "not fetched yet";
        row.innerHTML = '<span class="m1-name">' + esc(d.name) + '</span><span class="m1-meta">' + (d.active ? meta : (d.name === g.id ? (d.exists ? meta + " · computed in Python" : "computed in Python") : "off in current settings")) + "</span>";
        const pv = document.createElement("button");
        pv.className = "m1-btn"; pv.textContent = "Preview"; pv.disabled = !d.exists;
        const run = document.createElement("button");
        run.className = "m1-btn"; run.textContent = "Run"; run.disabled = !d.active;
        run.onclick = () => runOnly([d.name]);
        row.appendChild(pv); row.appendChild(run);
        tbl.appendChild(row);
        const holder = document.createElement("div");
        holder.className = "m1-preview"; holder.hidden = true;
        pv.onclick = () => { holder.hidden = !holder.hidden; if (!holder.hidden) preview(d.file, holder); };
        tbl.appendChild(holder);
      });
      el.appendChild(tbl);
      panel.appendChild(el);
    });
  }

  toggle.onclick = () => {
    const open = panel.hidden;
    panel.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
    if (open) load();
  };
})();
