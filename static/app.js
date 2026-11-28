// ============================================================
//  Module 4 manual filter — dynamic-column table
// ============================================================
const headerEl = document.querySelector("#manual-header");
const bodyEl = document.querySelector("#manual-filters tbody");
const pickerSel = document.querySelector("#col-picker-select");
const addColBtn = document.querySelector("#add-col-btn");
const addRowBtn = document.querySelector("#add-row");

const activeCols = [];

function rebuildPickerOptions() {
  pickerSel.innerHTML = "";
  const blank = document.createElement("option");
  blank.value = "";
  blank.textContent = "— pick a column —";
  pickerSel.appendChild(blank);
  window.FILTER_COLUMNS.filter((c) => !activeCols.includes(c)).forEach((c) => {
    const o = document.createElement("option");
    o.value = c;
    o.textContent = c;
    pickerSel.appendChild(o);
  });
}

function renderHeader() {
  headerEl.innerHTML = "";
  activeCols.forEach((c) => {
    const th = document.createElement("th");
    const label = document.createElement("span");
    label.textContent = c;
    const rm = document.createElement("button");
    rm.type = "button";
    rm.className = "remove-x";
    rm.title = "Remove column";
    rm.textContent = "×";
    rm.onclick = () => removeColumn(c);
    th.appendChild(label);
    th.appendChild(rm);
    headerEl.appendChild(th);
  });
  const th = document.createElement("th");
  th.textContent = "";
  th.style.width = "32px";
  headerEl.appendChild(th);
}

function renderRow(existingValues = {}) {
  const tr = document.createElement("tr");
  activeCols.forEach((c) => {
    const td = document.createElement("td");
    const inp = document.createElement("input");
    inp.type = "text";
    inp.dataset.col = c;
    inp.value = existingValues[c] || "";
    inp.placeholder = "any";
    td.appendChild(inp);
    tr.appendChild(td);
  });
  const tdX = document.createElement("td");
  const rm = document.createElement("button");
  rm.type = "button";
  rm.className = "remove-x";
  rm.title = "Remove row";
  rm.textContent = "×";
  rm.onclick = () => tr.remove();
  tdX.appendChild(rm);
  tr.appendChild(tdX);
  return tr;
}

function snapshotBody() {
  return Array.from(bodyEl.querySelectorAll("tr")).map((tr) => {
    const v = {};
    tr.querySelectorAll("input").forEach((i) => (v[i.dataset.col] = i.value));
    return v;
  });
}

function redrawBody(rowValues = []) {
  bodyEl.innerHTML = "";
  rowValues.forEach((v) => bodyEl.appendChild(renderRow(v)));
}

function addColumn(name) {
  if (!name || activeCols.includes(name)) return;
  const existing = snapshotBody();
  activeCols.push(name);
  renderHeader();
  redrawBody(existing);
  rebuildPickerOptions();
}

function removeColumn(name) {
  const i = activeCols.indexOf(name);
  if (i < 0) return;
  const existing = snapshotBody();
  activeCols.splice(i, 1);
  renderHeader();
  redrawBody(existing);
  rebuildPickerOptions();
}

addColBtn.onclick = () => {
  if (!pickerSel.value) return;
  addColumn(pickerSel.value);
  pickerSel.value = "";
};

addRowBtn.onclick = () => {
  if (activeCols.length === 0) { alert("Add at least one column first."); return; }
  bodyEl.appendChild(renderRow());
};

function collectManualFilters() {
  const rules = [];
  bodyEl.querySelectorAll("tr").forEach((tr) => {
    const rule = {};
    tr.querySelectorAll("input").forEach((inp) => {
      const v = inp.value.trim();
      if (v) rule[inp.dataset.col] = v;
    });
    if (Object.keys(rule).length > 0) rules.push(rule);
  });
  return rules;
}

(window.DEFAULT_COLUMNS || []).forEach(addColumn);


// ============================================================
//  Flow-strip sync — mirrors each module's status onto the
//  overview nodes + connectors at the top of the page
// ============================================================
function setFlowNodeStatus(modId, status, subtitle) {
  const node = document.querySelector(`.flow-node[data-node="${modId}"]`);
  if (!node) return;
  node.classList.remove("pending", "running", "done", "error");
  node.classList.add(status);
  const sub = node.querySelector(`[data-sub="${modId}"]`);
  if (sub && subtitle) sub.textContent = subtitle;

  // mark the connector leading OUT of this node as done once it finishes
  const conn = document.querySelector(`.flow-connector[data-connector="${modId}-${Number(modId) + 1}"]`);
  if (conn) conn.classList.toggle("done", status === "done");
}

// ============================================================
//  Core: run one module, stream its progress, resolve when done
// ============================================================
function runModule(modId, payload) {
  const section = document.querySelector(`.module[data-module="${modId}"]`);
  const btn = section.querySelector(".run-btn");
  const stepsEl = section.querySelector(".steps");
  const filesEl = section.querySelector(".files");
  const errorEl = section.querySelector(".error");

  stepsEl.innerHTML = "";
  filesEl.innerHTML = "";
  errorEl.hidden = true;
  section.classList.remove("finished", "errored");
  section.classList.add("busy");
  btn.disabled = true;
  setFlowNodeStatus(modId, "running", "Running…");

  return new Promise((resolve) => {
    fetch(`/module/${modId}/run`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload || {}),
    })
      .then((r) => r.json())
      .then((j) => {
        if (!j.job_id) {
          errorEl.hidden = false;
          errorEl.textContent = JSON.stringify(j);
          section.classList.remove("busy");
          section.classList.add("errored");
          btn.disabled = false;
          setFlowNodeStatus(modId, "error", "Failed to start");
          resolve(false);
          return;
        }

        const cancelBtn = attachCancelButton(btn, j.job_id);
        const es = new EventSource(`/stream/${j.job_id}`);
        es.onmessage = (m) => {
          const evt = JSON.parse(m.data);
          if (evt.event === "start") return;

          if (evt.status === "finished") {
            detachCancelButton(cancelBtn);
            filesEl.innerHTML = "";
            (evt.files || []).forEach((f) => {
              const a = document.createElement("a");
              a.href = f.download;
              a.textContent = f.name + (f.rows != null ? ` (${f.rows.toLocaleString()} rows)` : "");
              a.className = "file-link";
              filesEl.appendChild(a);
            });
            section.classList.remove("busy");
            section.classList.add("finished");
            btn.disabled = false;
            const rowsNote = (evt.files || [])[0]?.rows;
            setFlowNodeStatus(modId, "done", rowsNote != null ? `${rowsNote.toLocaleString()} rows` : "Done");
            resolve(true);
            return;
          }
          if (evt.status === "cancelled") {
            detachCancelButton(cancelBtn);
            errorEl.hidden = false;
            errorEl.textContent = "⛔ Cancelled by user" + (evt.message ? ` — ${evt.message}` : "");
            section.classList.remove("busy");
            section.classList.add("errored");
            btn.disabled = false;
            stepsEl.querySelectorAll("li.running").forEach((li) => (li.className = "error"));
            setFlowNodeStatus(modId, "error", "Cancelled");
            resolve(false);
            return;
          }
          if (evt.status === "error") {
            detachCancelButton(cancelBtn);
            errorEl.hidden = false;
            errorEl.textContent = evt.traceback || evt.message;
            section.classList.remove("busy");
            section.classList.add("errored");
            btn.disabled = false;
            stepsEl.querySelectorAll("li.running").forEach((li) => (li.className = "error"));
            setFlowNodeStatus(modId, "error", "Failed");
            resolve(false);
            return;
          }
          if (evt.status === "closed") { detachCancelButton(cancelBtn); es.close(); return; }
          if (typeof evt.step === "number") upsertStep(stepsEl, evt);
        };
        es.onerror = () => {
          detachCancelButton(cancelBtn);
          es.close();
          btn.disabled = false;
          section.classList.remove("busy");
          resolve(false);
        };
      })
      .catch((err) => {
        errorEl.hidden = false;
        errorEl.textContent = String(err);
        section.classList.remove("busy");
        section.classList.add("errored");
        btn.disabled = false;
        setFlowNodeStatus(modId, "error", "Failed");
        resolve(false);
      });
  });
}

// Shared cancel-button helper. Call attachCancelButton(runBtn, jobId) when a
// job starts; it inserts a red "Cancel" sibling. detachCancelButton(ref)
// removes it on finish/error/cancel/stream close.
function attachCancelButton(runBtn, jobId, opts) {
  const parent = (opts && opts.container) || (runBtn && runBtn.parentNode);
  if (!parent) return null;
  const b = document.createElement("button");
  b.type = "button";
  b.className = "btn btn-cancel cancel-run-btn";
  b.textContent = "⛔ Cancel";
  b.title = "Stop this run at the next step";
  b.dataset.jobId = jobId;
  b.onclick = async () => {
    b.disabled = true;
    b.textContent = "Cancelling…";
    try {
      await fetch(`/job/${jobId}/cancel`, { method: "POST" });
    } catch (_) { /* SSE handler will surface the actual cancel event */ }
  };
  // Place right after the Run button for module cards; or at the end of the
  // modal title row for the engine overlay.
  if (runBtn && runBtn.nextSibling) parent.insertBefore(b, runBtn.nextSibling);
  else parent.appendChild(b);
  return b;
}
function detachCancelButton(ref) {
  if (ref && ref.parentNode) ref.parentNode.removeChild(ref);
}

function upsertStep(stepsEl, evt) {
  let li = stepsEl.querySelector(`li[data-step="${evt.step}"]`);
  if (!li) {
    li = document.createElement("li");
    li.dataset.step = evt.step;
    li.innerHTML = `<span class="icon"></span><span class="name"></span><span class="detail"></span>`;
    stepsEl.appendChild(li);
  }
  li.className = evt.status;
  li.querySelector(".name").textContent = `${evt.name}`;
  const bits = [];
  if (typeof evt.rows === "number") bits.push(`${evt.rows.toLocaleString()} rows`);
  if (evt.detail) bits.push(evt.detail);
  li.querySelector(".detail").textContent = bits.join(" · ");
}

function buildPayload(modId) {
  const payload = {};
  if (modId === "1") {
    const src = document.querySelector('input[name="source"]:checked');
    payload.source = src ? src.value : "csv";
    const reuse = document.getElementById("reuse-cache");
    payload.reuse_cache = !!(reuse && reuse.checked);
  }
  if (modId === "4") {
    payload.manual_filters = collectManualFilters();
  }
  if (modId === "9") {
    const ol = document.getElementById("use-option-listing");
    payload.use_option_listing = !ol || ol.checked;
  }
  if (modId === "8") {
    const src = document.querySelector('input[name="source"]:checked');
    payload.source = src ? src.value : "csv";
    payload.steps = Array.from(document.querySelectorAll("#ol-mod-steps input:checked")).map((c) => c.value);
    payload.options = window.olBuildOptions ? window.olBuildOptions() : {};
  }
  return payload;
}

// ============================================================
//  Wire up individual "Run module" buttons
// ============================================================
document.querySelectorAll(".module").forEach((section) => {
  const modId = section.dataset.module;
  section.querySelector(".run-btn").onclick = () => runModule(modId, buildPayload(modId));
});

// scroll to a module when its flow-strip node is clicked
document.querySelectorAll(".flow-node").forEach((node) => {
  node.style.cursor = "pointer";
  node.addEventListener("click", () => {
    const target = document.querySelector(`.module[data-module="${node.dataset.node}"]`);
    if (target) target.scrollIntoView({ behavior: "smooth", block: "center" });
  });
});

// fallback chip highlight for browsers without :has() support
function syncChips() {
  document.querySelectorAll(".chip").forEach((chip) => {
    chip.classList.toggle("chip-checked", chip.querySelector("input").checked);
  });
}
document.querySelectorAll('.source-toggle input[type="radio"]').forEach((r) => {
  r.addEventListener("change", syncChips);
});
syncChips();

// ============================================================
//  Settings modal — edit queries / CSV names / filter match
//  columns / enabled flags. Backed by /api/config.
// ============================================================
const settingsBtn = document.querySelector("#settings-btn");
const settingsOverlay = document.querySelector("#settings-overlay");
const settingsClose = document.querySelector("#settings-close");
const settingsSave = document.querySelector("#settings-save");
const settingsReset = document.querySelector("#settings-reset");
const settingsStatus = document.querySelector("#settings-status");
const sourcesList = document.querySelector("#sources-list");
const filtersList = document.querySelector("#filters-list");

let currentConfig = null;

const DATASET_LABELS = {
  grc: "GRC",
  store_master: "Store master",
  item_master: "Item master",
  cat6_filter: "CAT6 filter table",
  mc_listing_filter: "MC listing filter table",
  block_filter: "Store-item block filter table",
  clr_concept_filter: "CLR concept filter table",
};

function renderSources(cfg) {
  sourcesList.innerHTML = "";
  Object.keys(cfg.queries).forEach((key) => {
    const tableName = extractTableName(cfg.queries[key]);
    const row = document.createElement("div");
    row.className = "source-row";
    row.dataset.key = key;
    row.innerHTML = `
      <div class="source-row-head">
        ${DATASET_LABELS[key] || key}
        ${tableName ? `<span class="table-name-badge">${escapeHtml(tableName)}</span>` : ""}
      </div>
      <label class="field-label">CSV filename (sample-data mode)
        <input type="text" class="csv-input" value="${escapeHtml(cfg.csv_files[key] || "")}">
      </label>
      <label class="field-label">SQL query (Oracle DB mode) — change the table/view name here
        <textarea class="sql-input" rows="2">${escapeHtml(cfg.queries[key] || "")}</textarea>
      </label>`;
    sourcesList.appendChild(row);
  });
}

// which Module-1 dataset key backs each filter's reference table
const FILTER_DATASET_KEY = {
  cat6: "cat6_filter",
  mc_listing: "mc_listing_filter",
  clr_concept: "clr_concept_filter",
};

// best-effort table/view name out of a SQL query, for the label
function extractTableName(sql) {
  if (!sql) return null;
  const m = sql.match(/\bFROM\s+([A-Za-z0-9_.$]+)/i);
  return m ? m[1] : null;
}

function buildSelect(className, options, currentValue) {
  const sel = document.createElement("select");
  sel.className = className;
  const all = [...options];
  if (currentValue && !all.includes(currentValue)) all.unshift(currentValue);
  if (!currentValue) {
    const blank = document.createElement("option");
    blank.value = "";
    blank.textContent = "— choose column —";
    sel.appendChild(blank);
  }
  all.forEach((c) => {
    const o = document.createElement("option");
    o.value = c;
    o.textContent = c + (c === currentValue && !options.includes(c) ? "  (not found — check table)" : "");
    if (c === currentValue) o.selected = true;
    sel.appendChild(o);
  });
  return sel;
}

function renderMatchPairs(container, pairs, gridCols, refCols) {
  container.innerHTML = "";
  (pairs || []).forEach((p) => container.appendChild(renderMatchPairRow(p, gridCols, refCols)));
}

function renderMatchPairRow(pair = {}, gridCols = [], refCols = []) {
  const row = document.createElement("div");
  row.className = "match-pair-row";

  const gridSel = buildSelect("grid-col-input", gridCols, pair.grid_col || "");
  const refSel = buildSelect("ref-col-input", refCols, pair.ref_col || "");

  const eq = document.createElement("span");
  eq.className = "eq";
  eq.textContent = "=";

  row.appendChild(gridSel);
  row.appendChild(eq);
  row.appendChild(refSel);

  const rm = document.createElement("button");
  rm.type = "button";
  rm.className = "remove-x";
  rm.textContent = "×";
  rm.title = "Remove match column";
  rm.onclick = () => row.remove();
  row.appendChild(rm);
  return row;
}

async function fetchDatasetColumns(key) {
  try {
    const r = await fetch(`/api/dataset-columns/${key}`);
    return await r.json();
  } catch (e) {
    return { key, columns: [], csv_file: null, query: null };
  }
}

async function renderFilters(cfg) {
  filtersList.innerHTML = "";
  const order = ["cat6", "mc_listing", "clr_concept", "block"];

  // fetch real column lists for the 3 filter tables in parallel
  const datasetInfo = {};
  await Promise.all(
    Object.entries(FILTER_DATASET_KEY).map(async ([filterKey, datasetKey]) => {
      datasetInfo[filterKey] = await fetchDatasetColumns(datasetKey);
    })
  );

  order.forEach((key) => {
    const spec = cfg.filters[key];
    const row = document.createElement("div");
    row.className = "filter-row";
    row.dataset.filter = key;

    const head = document.createElement("div");
    head.className = "filter-row-head";
    head.innerHTML = `
      <label class="toggle">
        <input type="checkbox" class="enabled-input" ${spec.enabled ? "checked" : ""}>
        <span class="toggle-track"><span class="toggle-thumb"></span></span>
      </label>
      <strong>${escapeHtml(spec.label || key)}</strong>
      <span class="enabled-badge ${spec.enabled ? "on" : "off"}">${spec.enabled ? "Enabled" : "Disabled"}</span>`;
    row.appendChild(head);

    const enabledInput = head.querySelector(".enabled-input");
    const badge = head.querySelector(".enabled-badge");
    enabledInput.addEventListener("change", () => {
      badge.textContent = enabledInput.checked ? "Enabled" : "Disabled";
      badge.className = "enabled-badge " + (enabledInput.checked ? "on" : "off");
    });

    if (key === "block") {
      const note = document.createElement("p");
      note.className = "hint";
      note.style.marginTop = "8px";
      note.textContent = "No match-column editor — each block rule already carries its own field list (HOLD_FIELDS) from the block table itself.";
      row.appendChild(note);
    } else {
      const info = datasetInfo[key] || {};
      const tableName = extractTableName(info.query);

      const sourceLabel = document.createElement("div");
      sourceLabel.className = "match-source-label";
      sourceLabel.innerHTML = `Matching against <code>${escapeHtml(info.csv_file || FILTER_DATASET_KEY[key])}</code>` +
        (tableName ? ` &nbsp;·&nbsp; DB table/view: <code>${escapeHtml(tableName)}</code>` : "") +
        ` &nbsp;<span class="muted">(edit source in the "Data sources" tab)</span>`;
      row.appendChild(sourceLabel);

      const colHeads = document.createElement("div");
      colHeads.className = "match-col-heads";
      colHeads.innerHTML = `<span>GRID COLUMN</span><span></span><span>${escapeHtml(info.csv_file || "FILTER TABLE")} COLUMN</span><span></span>`;
      row.appendChild(colHeads);

      const pairsWrap = document.createElement("div");
      pairsWrap.className = "match-pairs";
      renderMatchPairs(pairsWrap, spec.match, window.FILTER_COLUMNS, info.columns || []);
      row.appendChild(pairsWrap);

      const addBtn = document.createElement("button");
      addBtn.type = "button";
      addBtn.className = "btn btn-outline btn-sm";
      addBtn.textContent = "+ Add match column";
      addBtn.onclick = () => pairsWrap.appendChild(renderMatchPairRow({}, window.FILTER_COLUMNS, info.columns || []));
      row.appendChild(addBtn);

      const extra = document.createElement("div");
      extra.className = "filter-extra";
      extra.innerHTML = `
        <label class="field-label">Value column (on ${escapeHtml(info.csv_file || "filter table")})
        </label>
        <label class="field-label">Pass values (comma-separated)
          <input type="text" class="pass-values-input" value="${escapeHtml((spec.pass_values || []).join(", "))}">
        </label>
        <label class="field-label">Default when no match found
          <input type="text" class="default-value-input" value="${escapeHtml(spec.default_value || "")}">
        </label>`;
      const valueColLabel = extra.querySelector(".field-label");
      const valueColSelect = buildSelect("value-col-input", info.columns || [], spec.value_col || "");
      valueColLabel.appendChild(valueColSelect);
      row.appendChild(extra);
    }

    filtersList.appendChild(row);
  });
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

function collectConfigFromForm() {
  const cfg = { queries: {}, csv_files: {}, filters: {} };

  sourcesList.querySelectorAll(".source-row").forEach((row) => {
    const key = row.dataset.key;
    cfg.csv_files[key] = row.querySelector(".csv-input").value.trim();
    cfg.queries[key] = row.querySelector(".sql-input").value.trim();
  });

  filtersList.querySelectorAll(".filter-row").forEach((row) => {
    const key = row.dataset.filter;
    const enabled = row.querySelector(".enabled-input").checked;
    if (key === "block") {
      cfg.filters[key] = { ...currentConfig.filters[key], enabled };
      return;
    }
    const match = Array.from(row.querySelectorAll(".match-pair-row")).map((r) => ({
      grid_col: r.querySelector(".grid-col-input").value.trim().toUpperCase(),
      ref_col: r.querySelector(".ref-col-input").value.trim().toUpperCase(),
    })).filter((m) => m.grid_col && m.ref_col);
    const passValues = row.querySelector(".pass-values-input").value
      .split(",").map((s) => s.trim().toUpperCase()).filter(Boolean);
    cfg.filters[key] = {
      ...currentConfig.filters[key],
      enabled,
      match,
      value_col: row.querySelector(".value-col-input").value.trim().toUpperCase(),
      pass_values: passValues,
      default_value: row.querySelector(".default-value-input").value.trim().toUpperCase(),
    };
  });

  return cfg;
}

async function openSettings() {
  settingsStatus.textContent = "Loading…";
  settingsOverlay.hidden = false;
  try {
    const r = await fetch("/api/config");
    currentConfig = await r.json();
    renderSources(currentConfig);
    await renderFilters(currentConfig);
    settingsStatus.textContent = "";
  } catch (e) {
    settingsStatus.textContent = "Failed to load config: " + e;
  }
}

function closeSettings() {
  settingsOverlay.hidden = true;
}

settingsBtn.onclick = openSettings;
settingsClose.onclick = closeSettings;
settingsOverlay.addEventListener("click", (e) => {
  if (e.target === settingsOverlay) closeSettings();
});

document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.onclick = () => {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    const tab = btn.dataset.tab;
    document.querySelectorAll(".tab-pane").forEach((p) => {
      p.hidden = p.dataset.pane !== tab;
    });
  };
});

settingsSave.onclick = async () => {
  const cfg = collectConfigFromForm();
  settingsStatus.textContent = "Saving…";
  settingsSave.disabled = true;
  try {
    const r = await fetch("/api/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(cfg),
    });
    const j = await r.json();
    if (!r.ok) {
      settingsStatus.textContent = "Error: " + (j.error || "save failed");
    } else {
      currentConfig = j.config;
      settingsStatus.textContent = "Saved ✓ — takes effect on next module run";
      setTimeout(() => { settingsStatus.textContent = ""; }, 4000);
    }
  } catch (e) {
    settingsStatus.textContent = "Error: " + e;
  } finally {
    settingsSave.disabled = false;
  }
};

settingsReset.onclick = async () => {
  if (!confirm("Reset all queries, CSV filenames, and filter settings back to defaults?")) return;
  settingsStatus.textContent = "Resetting…";
  try {
    const r = await fetch("/api/config/reset", { method: "POST" });
    currentConfig = await r.json();
    renderSources(currentConfig);
    await renderFilters(currentConfig);
    settingsStatus.textContent = "Reset to defaults";
    setTimeout(() => { settingsStatus.textContent = ""; }, 3000);
  } catch (e) {
    settingsStatus.textContent = "Error: " + e;
  }
};

// ============================================================
//  "Run all modules" — sequential chain, stop on first failure
// ============================================================
const runAllBtn = document.querySelector("#run-all-btn");
runAllBtn.onclick = async () => {
  runAllBtn.disabled = true;
  runAllBtn.textContent = "Running…";
  try {
    const withOL = document.getElementById("use-option-listing");
    const useOL = !withOL || withOL.checked;
    for (const modId of ["1", "2", "3", "4", "5", "6", "8", "9"]) {
      if (modId === "8" && !useOL) continue;           // option listing switched off
      const ok = await runModule(modId, buildPayload(modId));
      if (!ok) {
        runAllBtn.textContent = `Stopped at module ${modId}`;
        return;
      }
    }
    runAllBtn.textContent = "All modules complete";
  } finally {
    runAllBtn.disabled = false;
    setTimeout(() => {
      runAllBtn.innerHTML = '<span class="btn-icon">▶</span> Run all modules';
    }, 3000);
  }
};

// ============================================================
//  Drawer navigation — switch between views
// ============================================================
const drawerItems  = document.querySelectorAll(".drawer-item[data-view]");
const views        = document.querySelectorAll(".workspace .view");
const querySubList = document.querySelector('.drawer-subitems[data-subitems="queries"]');
let gridColumnsCache = null;
let configCache      = null;

async function loadGridColumns() {
  if (gridColumnsCache) return gridColumnsCache;
  const r = await fetch("/api/grid-columns");
  const d = await r.json();
  gridColumnsCache = d.columns || [];
  return gridColumnsCache;
}
// When an inline-embedded rule editor is being rendered on top of the
// current page, we don't want its own loadConfig(true) call to fetch a
// fresh cfg from the server — that would replace the shared configCache
// object and wipe any unsaved edits the outer page is holding. This flag
// is set by renderRuleEmbedded and consulted here.
let _suppressCfgReload = false;
async function loadConfig(force = false) {
  if (_suppressCfgReload) force = false;
  if (configCache && !force) return configCache;
  const r = await fetch("/api/config");
  configCache = await r.json();
  return configCache;
}
async function saveConfig(cfg) {
  const r = await fetch("/api/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(cfg),
  });
  const d = await r.json();
  if (!r.ok) throw new Error(d.error || "save failed");
  configCache = cfg;
  return d;
}
async function loadDatasetColumns(key) {
  const r = await fetch(`/api/dataset-columns/${key}`);
  const d = await r.json();
  return d.columns || [];
}

function activateView(name) {
  views.forEach((v) => {
    const active = v.dataset.view === name;
    v.classList.toggle("active", active);
    v.hidden = !active;
  });
  drawerItems.forEach((it) => {
    it.classList.toggle("active", it.dataset.view === name);
  });
  // If the newly-active nav item lives inside a collapsed drawer group
  // (Rules / Base views / Queries), auto-expand that group so jumping here
  // via a flow-strip pill or a doc "Edit rules →" button doesn't land you
  // on a page whose own nav entry is hidden away.
  const activeItem = document.querySelector(`.drawer-item[data-view="${name}"]`);
  const subitemsGroup = activeItem?.closest(".drawer-subitems");
  if (subitemsGroup) {
    subitemsGroup.hidden = false;
    subitemsGroup.previousElementSibling?.classList.add("expanded");
  }
  if (name.startsWith("ol-") && window.olActivate) window.olActivate(name);
  if (name === "files" && window.filesActivate) window.filesActivate();
  // Lazy-render module editor views on first activation.
  if (name.startsWith("module-") && !document.getElementById(`${name}-body`).dataset.rendered) {
    renderModuleView(name.replace("module-", ""));
  }
  // View-key → (engine_key for the fast-rerun bar, async render function).
  // After the render finishes, the bar is injected at the top of the body
  // so every rules editor gets the ⚡ Re-run shortcut without touching each
  // of the 8 individual render functions.
  const RULES_VIEWS = {
    "cat6-rules":    ["cat6_rules",    renderCat6RulesView],
    "sparky-rules":  ["sparky_rules",  renderSparkyRulesView],
    "barcode-rules": ["barcode_rules", renderBarcodeRulesView],
    "mc-rules":      ["mc_rules",      renderMcRulesView],
    "option-rules":  ["option_rules",  renderOptionRulesView],
    "art-rules":     ["art_rules",     renderArtRulesView],
    "mrp-rules":     ["mrp_rules",     renderMrpRulesView],
    "sz-rules":      ["sz_rules",      renderSzRulesView],
  };
  const rv = RULES_VIEWS[name];
  if (rv) {
    const [engineKey, renderFn] = rv;
    (async () => {
      await renderFn();
      // Inject the fast re-run bar near the top of the editor body (just
      // after the h1 — before the first editor-card).
      const body = document.getElementById(`${name}-body`);
      if (!body || body.querySelector(".rerun-bar")) return;
      const bar = rerunEngineBar(engineKey, async () => {
        // Save latest config (configCache has the live edits made in the
        // editor; saveConfig persists them).
        if (configCache) await saveConfig(configCache);
      });
      const h1 = body.querySelector("h1");
      const desc = h1?.nextElementSibling;
      if (desc && desc.classList.contains("view-desc")) desc.after(bar);
      else if (h1) h1.after(bar);
      else body.insertBefore(bar, body.firstChild);
    })();
  }
  if (name === "grc-rules") {
    renderBaseRulesView(BASE_RULES_DEFS.grc);
  }
  if (name === "alloc-rules") {
    renderBaseRulesView(BASE_RULES_DEFS.alloc);
  }
  if (name === "wh-stock-rules") {
    renderBaseRulesView(BASE_RULES_DEFS.whStock);
  }
  if (name === "wk-sl-icode-rules") {
    renderBaseRulesView(BASE_RULES_DEFS.wkSlIcode);
  }
  if (name === "block-list-rules") {
    renderBaseRulesView(BASE_RULES_DEFS.blockList);
  }
  if (name === "alloc-level-rules") {
    renderBaseRulesView(BASE_RULES_DEFS.allocLevel);
  }
  if (name === "art2-rules") {
    renderArt2RulesView();
  }
  if (name === "mc2-rules") {
    renderMc2RulesView();
  }
  if (name === "mrp2-rules") {
    renderMrp2RulesView();
  }
  if (name === "results") {
    renderResultsView();
  }
  if (name === "logs") {
    renderLogsView();
  }
  if (name === "param-stats") {
    renderParamStatsView();
  }
  if (name === "docs") {
    renderDocsView();
  }
  if (name === "schema-map") {
    renderSchemaMapView();
  }
  if (name === "all-knobs") {
    renderAllKnobsView();
  }
  if (name === "query") {
    // Editor is populated by openQuery(); nothing to lazy-init here.
  }
}

drawerItems.forEach((it) => {
  it.addEventListener("click", (e) => {
    e.preventDefault();
    activateView(it.dataset.view);
  });
});

// "Configure →" links from Create Allocation cards
document.querySelectorAll("[data-goto]").forEach((a) => {
  a.addEventListener("click", (e) => {
    e.preventDefault();
    activateView(a.dataset.goto);
  });
});

// Expandable "Queries" group in the drawer
const queriesExpander = document.querySelector('.drawer-expander[data-expand="queries"]');
const queriesSectionTitle = queriesExpander?.closest(".drawer-section-title");
queriesExpander?.addEventListener("click", () => {
  const expanded = queriesSectionTitle.classList.toggle("expanded");
  querySubList.hidden = !expanded;
});

// Expandable "Rules" and "Base views" groups in the drawer — same
// collapse/expand pattern as Queries, just with statically-rendered items
// instead of a dynamically-built list.
["rules", "base-views", "option-listing"].forEach((key) => {
  const expander = document.querySelector(`.drawer-expander[data-expand="${key}"]`);
  const sectionTitle = expander?.closest(".drawer-section-title");
  const subitems = document.querySelector(`.drawer-subitems[data-subitems="${key}"]`);
  expander?.addEventListener("click", () => {
    const expanded = sectionTitle.classList.toggle("expanded");
    subitems.hidden = !expanded;
  });
});

// ============================================================
//  Editor field helpers
// ============================================================
function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "className") el.className = v;
    else if (k === "onclick") el.onclick = v;
    else if (k === "onchange") el.onchange = v;
    else if (k === "onInput") el.oninput = v;
    else if (v === true) el.setAttribute(k, "");
    else if (v === false || v == null) {}
    else el.setAttribute(k, v);
  }
  for (const c of children.flat()) {
    if (c == null || c === false) continue;
    el.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
  }
  return el;
}

function selectField(options, current, extraAttrs = {}) {
  const sel = h("select", { className: "editor-select", ...extraAttrs });
  const uniq = Array.from(new Set([current, ...options].filter((v) => v != null)));
  uniq.forEach((v) => {
    const o = document.createElement("option");
    o.value = v; o.textContent = v;
    if (v === current) o.selected = true;
    sel.appendChild(o);
  });
  return sel;
}

function toggle(checked, onchange, labelText) {
  const wrap = h("label", { className: "toggle-inline" });
  const inp = document.createElement("input");
  inp.type = "checkbox";
  inp.checked = !!checked;
  inp.onchange = () => {
    lbl.textContent = inp.checked ? "Enabled" : "Disabled";
    onchange?.(inp.checked);
  };
  const track = h("span", { className: "toggle-track-sm" }, h("span", { className: "toggle-thumb-sm" }));
  const lbl = h("span", { className: "toggle-state-text" }, inp.checked ? "Enabled" : "Disabled");
  wrap.appendChild(inp); wrap.appendChild(track); wrap.appendChild(lbl);
  if (labelText) wrap.appendChild(document.createTextNode(" " + labelText));
  return wrap;
}

// names = { grid: "module2/grid.csv", ref: "clr_concept_filter.csv" } — shown above the two dropdown columns.
function matchPairEditor(pairs, gridCols, refCols, onChange, names) {
  const container = h("div", { className: "match-grid" });
  function draw() {
    container.innerHTML = "";
    if (names) {
      container.appendChild(h("div", { className: "match-pair match-head" },
        h("span", { className: "match-table" }, h("small", {}, "Grid table"), h("code", {}, names.grid)),
        h("span", {}),
        h("span", { className: "match-table" }, h("small", {}, "Reference table"), h("code", {}, names.ref)),
        h("span", {})));
    }
    pairs.forEach((p, i) => {
      const row = h("div", { className: "match-pair" });
      const left = selectField(gridCols, p.grid_col);
      left.onchange = () => { p.grid_col = left.value; onChange?.(); };
      const right = selectField(refCols, p.ref_col);
      right.onchange = () => { p.ref_col = right.value; onChange?.(); };
      const rm = h("button", { type: "button", className: "match-remove", title: "Remove", onclick: () => {
        pairs.splice(i, 1); draw(); onChange?.();
      } }, "×");
      row.appendChild(left);
      row.appendChild(h("span", { className: "eq" }, "="));
      row.appendChild(right);
      row.appendChild(rm);
      container.appendChild(row);
    });
    const add = h("button", { type: "button", className: "btn btn-outline btn-sm match-add", onclick: () => {
      pairs.push({ grid_col: gridCols[0] || "", ref_col: refCols[0] || "" }); draw(); onChange?.();
    } }, "+ Add match pair");
    container.appendChild(add);
  }
  draw();
  return container;
}

function editorRow(labelText, hintText, control) {
  const row = h("div", { className: "editor-row" });
  const label = h("div", { className: "editor-row-label" });
  label.appendChild(document.createTextNode(labelText));
  if (hintText) label.appendChild(h("div", { className: "editor-row-hint" }, hintText));
  row.appendChild(label);
  row.appendChild(control);
  return row;
}

function statusChip(text = "") {
  return h("span", { className: "editor-status" }, text);
}

// ============================================================
//  Module editor views — rendered lazily per module
// ============================================================
async function renderModuleView(modId) {
  const meta = window.MODULE_META[modId];
  const body = document.getElementById(`module-${modId}-body`);
  if (!meta || !body) return;
  body.dataset.rendered = "1";

  const cfg = await loadConfig();
  const gridCols = await loadGridColumns();

  body.innerHTML = "";
  body.appendChild(h("h1", {}, meta.title));
  body.appendChild(h("p", { className: "view-desc" }, meta.desc));

  for (const sec of meta.sections) {
    if (sec.kind === "datasets")       body.appendChild(await datasetsCard(cfg));
    else if (sec.kind === "enrichment") body.appendChild(await enrichmentCard(cfg, sec.key, gridCols));
    else if (sec.kind === "filter")     body.appendChild(await filterCard(cfg, sec.key, gridCols, sec.noMatch));
    else if (sec.kind === "manual_filters") body.appendChild(manualFiltersInfoCard());
    else if (sec.kind === "requirement") body.appendChild(await requirementCard(cfg, sec.key, gridCols));
    else if (sec.kind === "eligible_qty") body.appendChild(eligibleQtyCard(cfg, gridCols));
    else if (sec.kind === "sorting")      body.appendChild(sortingCard(cfg, gridCols));
  }

  body.appendChild(runPanel(modId));
}

// ------- M1: per-dataset config -------
async function datasetsCard(cfg) {
  const card = h("section", { className: "editor-card" });
  card.appendChild(h("div", { className: "editor-card-head" },
    h("div", {},
      h("h3", {}, "Datasets · 16 tables fetched by Module 1"),
      h("div", { className: "subtitle" }, "Per-dataset source override, SQL query, and CSV filename. Save applies to the next run.")
    ),
    saveButton(async () => { await saveConfig(cfg); }, card),
  ));

  Object.keys(cfg.queries).forEach((key) => {
    const q = cfg.queries[key];
    const tableName = (q.match(/from\s+([\w.]+)/i) || [])[1] || "";
    const row = h("div", { className: "editor-row" });
    const left = h("div", { className: "editor-row-label" });
    left.appendChild(document.createTextNode(key));
    left.appendChild(h("div", { className: "editor-row-hint" }, tableName ? `DB table: ${tableName}` : "no table detected"));
    row.appendChild(left);

    const right = h("div", {});
    // Source pills
    const pills = h("div", { className: "source-pills" });
    ["inherit","db","csv"].forEach((mode) => {
      const lbl = h("label", {});
      const inp = document.createElement("input");
      inp.type = "radio"; inp.name = `src-${key}`; inp.value = mode;
      inp.checked = (cfg.source_mode?.[key] || "inherit") === mode;
      if (inp.checked) lbl.classList.add("active");
      inp.onchange = () => {
        cfg.source_mode = cfg.source_mode || {};
        cfg.source_mode[key] = mode;
        pills.querySelectorAll("label").forEach((l) => l.classList.remove("active"));
        lbl.classList.add("active");
      };
      lbl.appendChild(inp);
      lbl.appendChild(h("span", {}, mode));
      pills.appendChild(lbl);
    });
    right.appendChild(pills);

    // Filename input (small)
    const fn = h("input", { className: "editor-input", type: "text", value: cfg.csv_files[key] || "" });
    fn.style.marginTop = "8px";
    fn.oninput = () => { cfg.csv_files[key] = fn.value; };
    right.appendChild(h("div", { className: "editor-row-hint" }, "CSV filename"));
    right.appendChild(fn);

    // Open query editor button
    const btn = h("button", { type: "button", className: "btn btn-outline btn-sm", onclick: () => openQuery(key) }, "Edit SQL query →");
    btn.style.marginTop = "8px";
    right.appendChild(btn);

    row.appendChild(right);
    card.appendChild(row);
  });
  return card;
}

// ------- M2 enrichment -------
async function enrichmentCard(cfg, key, gridCols) {
  const spec = cfg.enrichments[key];
  const card = h("section", { className: "editor-card" });
  card.appendChild(h("div", { className: "editor-card-head" },
    h("div", {},
      h("h3", {}, spec.label || key),
      h("div", { className: "subtitle" }, key === "allocation_option" ? "Formula: resolve column names in source_col to their row values, join with separator" : `Left-join enrichment — adds ${(spec.add_cols || []).join(", ")}`)
    ),
    saveButton(async () => { await saveConfig(cfg); }, card),
  ));
  card.appendChild(editorRow("Enabled", "Disabled = pass-through", toggle(spec.enabled, (v) => { spec.enabled = v; })));

  if (key === "allocation_option") {
    const src = selectField(gridCols, spec.source_col);
    src.onchange = () => { spec.source_col = src.value; };
    card.appendChild(editorRow("Source column", "Column containing comma-separated column names to resolve", src));

    const out = h("input", { className: "editor-input", type: "text", value: spec.out_col });
    out.oninput = () => { spec.out_col = out.value; };
    card.appendChild(editorRow("Output column", "Name of the new column added to grid", out));

    const sep = h("input", { className: "editor-input", type: "text", value: spec.separator });
    sep.oninput = () => { spec.separator = sep.value; };
    card.appendChild(editorRow("Separator", "String used to join resolved values", sep));

    const aliasArea = h("textarea", { className: "editor-textarea" }, JSON.stringify(spec.aliases || {}, null, 2));
    aliasArea.oninput = () => {
      try { spec.aliases = JSON.parse(aliasArea.value); aliasArea.style.borderColor = ""; }
      catch { aliasArea.style.borderColor = "var(--danger)"; }
    };
    card.appendChild(editorRow("Aliases (JSON)", 'e.g. {"MC": "DEPARTMENT"} — remap tokens to real columns', aliasArea));
  } else {
    // Lifecycle / article_grid: match pairs + add_cols + defaults
    const refCols = await loadDatasetColumns(key === "lifecycle" ? "lifecycle" : "article_grid");
    card.appendChild(editorRow("Match columns", "grid_col = ref_col — join keys for the left-join",
      matchPairEditor(spec.match, gridCols, refCols, undefined,
        { grid: "grid (being built in Module 2)", ref: (key === "lifecycle" ? "lifecycle" : "article_grid") + ".csv" })));

    const addWrap = h("input", { className: "editor-input", type: "text", value: (spec.add_cols || []).join(", ") });
    addWrap.oninput = () => { spec.add_cols = addWrap.value.split(",").map(s => s.trim()).filter(Boolean); };
    card.appendChild(editorRow("Add columns", "Comma-separated. These columns are pulled from the ref table.", addWrap));

    if (spec.defaults) {
      const defArea = h("textarea", { className: "editor-textarea" }, JSON.stringify(spec.defaults, null, 2));
      defArea.oninput = () => {
        try { spec.defaults = JSON.parse(defArea.value); defArea.style.borderColor = ""; }
        catch { defArea.style.borderColor = "var(--danger)"; }
      };
      card.appendChild(editorRow("Default values (JSON)", "Applied when a grid row has no lifecycle match", defArea));
    }
  }
  return card;
}

// ------- M3 filter -------
async function filterCard(cfg, key, gridCols, noMatch) {
  const spec = cfg.filters[key];
  const card = h("section", { className: "editor-card" });
  card.appendChild(h("div", { className: "editor-card-head" },
    h("div", {},
      h("h3", {}, spec.label || key),
      h("div", { className: "subtitle" }, noMatch ? "Block list drives its own match keys per row (HOLD_FIELDS)" : "Configure join columns and pass values")
    ),
    saveButton(async () => { await saveConfig(cfg); }, card),
  ));
  card.appendChild(editorRow("Enabled", "Disabled = pass-through (all rows treated as pass)", toggle(spec.enabled, (v) => { spec.enabled = v; })));

  if (!noMatch) {
    const refKey = { cat6: "cat6_filter", mc_listing: "mc_listing_filter", clr_concept: "clr_concept_filter" }[key];
    const refCols = refKey ? await loadDatasetColumns(refKey) : [];

    card.appendChild(editorRow("Match columns", "grid_col = ref_col",
      matchPairEditor(spec.match, gridCols, refCols, undefined,
        { grid: "module2/grid.csv", ref: refKey ? `${refKey}.csv` : "(reference table)" })));

    const out = h("input", { className: "editor-input", type: "text", value: spec.out_col });
    out.oninput = () => { spec.out_col = out.value; };
    card.appendChild(editorRow("Output column", "Y/N annotation added to grid", out));

    const val = selectField(refCols, spec.value_col);
    val.onchange = () => { spec.value_col = val.value; };
    card.appendChild(editorRow("Value column", "Column on the ref table copied into the output", val));

    const pass = h("input", { className: "editor-input", type: "text", value: (spec.pass_values || []).join(", ") });
    pass.oninput = () => { spec.pass_values = pass.value.split(",").map(s => s.trim()).filter(Boolean); };
    card.appendChild(editorRow("Pass values", "Comma-separated. Row passes if value column matches any", pass));

    const def = h("input", { className: "editor-input", type: "text", value: spec.default_value || "" });
    def.oninput = () => { spec.default_value = def.value; };
    card.appendChild(editorRow("Default", "Fallback value when no match on ref table", def));
  }
  return card;
}

// ------- M4 info -------
function manualFiltersInfoCard() {
  const card = h("section", { className: "editor-card" });
  card.appendChild(h("div", { className: "editor-card-head" },
    h("div", {},
      h("h3", {}, "Manual filter builder"),
      h("div", { className: "subtitle" }, "The interactive table lives on the Create Allocation view — this module reads it live.")
    ),
  ));
  const link = h("button", { type: "button", className: "btn btn-primary", onclick: () => activateView("create") }, "Open builder on Create Allocation →");
  card.appendChild(link);
  return card;
}

// ------- M5 requirement -------
async function requirementCard(cfg, key, gridCols) {
  const spec = cfg.requirements[key];
  const refCols = await loadDatasetColumns(key);
  const card = h("section", { className: "editor-card" });
  card.appendChild(h("div", { className: "editor-card-head" },
    h("div", {},
      h("h3", {}, spec.label || key),
      h("div", { className: "subtitle" }, `Adds column ${spec.out_col} from ref column ${spec.req_col}`)
    ),
    saveButton(async () => { await saveConfig(cfg); }, card),
  ));
  card.appendChild(editorRow("Enabled", "Disabled = adds blank column, no join", toggle(spec.enabled, (v) => { spec.enabled = v; })));
  card.appendChild(editorRow("Match columns", "grid_col = ref_col",
    matchPairEditor(spec.match, gridCols, refCols, undefined, { grid: "module4/base.csv", ref: `${key}.csv` })));

  const out = h("input", { className: "editor-input", type: "text", value: spec.out_col });
  out.oninput = () => { spec.out_col = out.value; };
  card.appendChild(editorRow("Output column", "Name of new column added to grid", out));

  const rc = selectField(refCols, spec.req_col);
  rc.onchange = () => { spec.req_col = rc.value; };
  card.appendChild(editorRow("Ref value column", "Column on ref table holding the REQ value", rc));

  return card;
}

// ------- M6 eligible qty -------
const ELIGIBLE_REQ_COLS = ["BAR_REQ","MC_REQ","ARTICLE_REQ","MRP_REQ","OPTION_REQ","SPARKY_REQ","SZ_REQ","TABLE_REQ"];
const ELIGIBLE_WHEN_OPS = ["in", "eq", "nonblank"];

// ============================================================
//  Module 7 — Sort editor card
// ============================================================
function sortingCard(cfg, gridCols) {
  cfg.sorting = cfg.sorting || { enabled: true, keys: [] };
  const spec = cfg.sorting;
  spec.keys  = spec.keys || [];

  const card = h("section", { className: "editor-card" });
  card.appendChild(h("div", { className: "editor-card-head" },
    h("div", {},
      h("h3", {}, "Sort keys"),
      h("div", { className: "subtitle" },
        "Keys are applied top to bottom — first key is the primary sort, each row below breaks ties. " +
        "Numeric columns (ELIGIBLE_QTY, REQ values) sort as numbers. Text sorts case-insensitively."
      ),
    ),
    saveButton(async () => { await saveConfig(cfg); }, card),
  ));

  // Enable/disable toggle
  const toggleRow = h("div", { className: "editor-row", style: "margin-bottom:8px" });
  toggleRow.appendChild(h("div", { className: "editor-row-label" }, "Sorting"));
  toggleRow.appendChild(toggle(spec.enabled !== false, (v) => { spec.enabled = v; }));
  card.appendChild(toggleRow);

  // Sort key list
  const list = h("div", { className: "sort-key-list" });

  // Which rows have their custom-priority panel expanded. Seeded once so
  // any key that already has a custom order is visible without an extra click.
  const openPriority = new Set();
  spec.keys.forEach((k, i) => { if ((k.priority || []).length > 0) openPriority.add(i); });

  function redraw() {
    list.innerHTML = "";
    spec.keys.forEach((k, i) => {
      const item = h("div", { className: "sort-key-item" });
      const row = h("div", { className: "sort-key-row" });

      // Priority badge
      row.appendChild(h("span", { className: "sort-key-num" }, String(i + 1)));

      // Column selector
      const colSel = selectField(gridCols, k.col);
      colSel.className = "editor-select sort-key-col";
      colSel.onchange = () => { k.col = colSel.value; };
      row.appendChild(colSel);

      // Asc / Desc toggle buttons
      const orderWrap = h("div", { className: "sort-order-toggle" });
      ["asc", "desc"].forEach((ord) => {
        const btn = h("button", {
          type: "button",
          className: "sort-order-btn" + (k.order === ord ? " active" : ""),
          onclick: () => {
            k.order = ord;
            orderWrap.querySelectorAll(".sort-order-btn").forEach((b) =>
              b.classList.toggle("active", b.dataset.ord === ord));
          },
        }, ord === "asc" ? "↑ Asc" : "↓ Desc");
        btn.dataset.ord = ord;
        orderWrap.appendChild(btn);
      });
      row.appendChild(orderWrap);

      // Custom priority order toggle
      const hasPriority = (k.priority || []).length > 0;
      const priBtn = h("button", {
        type: "button",
        className: "sort-priority-btn" + (hasPriority ? " active" : ""),
        title: "Sort this column's values in a custom priority order instead of A-Z / numeric",
        onclick: () => {
          if (openPriority.has(i)) openPriority.delete(i); else openPriority.add(i);
          redraw();
        },
      }, hasPriority ? `⚙ Custom order (${k.priority.length})` : "⚙ Custom order");
      row.appendChild(priBtn);

      // Reorder ↑ ↓
      const up = h("button", {
        type: "button", className: "rule-move", title: "Move up", disabled: i === 0,
        onclick: () => { spec.keys.splice(i - 1, 0, spec.keys.splice(i, 1)[0]); redraw(); },
      }, "↑");
      const dn = h("button", {
        type: "button", className: "rule-move", title: "Move down",
        disabled: i === spec.keys.length - 1,
        onclick: () => { spec.keys.splice(i + 1, 0, spec.keys.splice(i, 1)[0]); redraw(); },
      }, "↓");
      row.appendChild(up);
      row.appendChild(dn);

      // Delete
      row.appendChild(h("button", {
        type: "button", className: "rule-delete", title: "Remove",
        onclick: () => { spec.keys.splice(i, 1); redraw(); },
      }, "×"));

      item.appendChild(row);

      // Custom-priority-order panel
      if (openPriority.has(i)) {
        const panel = h("div", { className: "sort-priority-panel" });
        panel.appendChild(h("div", { className: "editor-row-hint" },
          `One value per line, in the order you want them to sort. Any ${k.col} value not listed here always sorts AFTER every listed value. "Desc" reverses the order of the listed values (unlisted still stay last).`));
        const ta = h("textarea", {
          className: "editor-input sort-priority-textarea",
          rows: 5,
          placeholder: "e.g.\nML_JEANS\nLW_L_JEANS\nML_CASUAL TROUSER",
        });
        ta.value = (k.priority || []).join("\n");
        ta.oninput = () => {
          k.priority = ta.value.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
        };
        panel.appendChild(ta);
        panel.appendChild(h("button", {
          type: "button", className: "btn btn-outline btn-sm", style: "margin-top:6px",
          onclick: () => { k.priority = []; redraw(); },
        }, "Clear custom order"));
        item.appendChild(panel);
      }

      list.appendChild(item);
    });

    // Add key button
    const addBtn = h("button", {
      type: "button", className: "btn btn-outline btn-sm",
      style: "margin-top:8px",
      onclick: () => {
        spec.keys.push({ col: gridCols[0] || "DEPARTMENT", order: "asc", priority: [] });
        redraw();
      },
    }, "+ Add sort key");
    list.appendChild(addBtn);
  }

  redraw();
  card.appendChild(list);
  return card;
}

function eligibleQtyCard(cfg, gridCols) {
  const spec = cfg.eligible_qty;
  spec.priority_rules = spec.priority_rules || [];
  const card = h("section", { className: "editor-card" });
  card.appendChild(h("div", { className: "editor-card-head" },
    h("div", {},
      h("h3", {}, spec.label || "Compute ELIGIBLE_QTY"),
      h("div", { className: "subtitle" }, "ELIGIBLE_QTY = min(fixed_reqs…, third req). Priority rules are checked top→bottom — the first match picks the third req; default_req is the fallback.")
    ),
    saveButton(async () => { await saveConfig(cfg); }, card),
  ));
  card.appendChild(editorRow("Enabled", "Disabled = blank column", toggle(spec.enabled, (v) => { spec.enabled = v; })));

  const out = h("input", { className: "editor-input", type: "text", value: spec.out_col });
  out.oninput = () => { spec.out_col = out.value; };
  card.appendChild(editorRow("Output column", "Column added to grid", out));

  // Fixed reqs — multi-select via checkboxes
  const fixed = h("div", { className: "chip-list" });
  ELIGIBLE_REQ_COLS.forEach((rc) => {
    const lbl = h("label", { className: "chip", style: "margin-right:6px" });
    const inp = document.createElement("input");
    inp.type = "checkbox";
    inp.checked = (spec.fixed_reqs || []).includes(rc);
    inp.onchange = () => {
      spec.fixed_reqs = ELIGIBLE_REQ_COLS.filter((c) =>
        Array.from(fixed.querySelectorAll("input")).find((i) => i.dataset.rc === c && i.checked));
    };
    inp.dataset.rc = rc;
    lbl.appendChild(inp);
    lbl.appendChild(h("span", {}, rc));
    fixed.appendChild(lbl);
  });
  card.appendChild(editorRow("Fixed REQ columns", "Always included in the min() — e.g. BAR_REQ, MC_REQ", fixed));

  // Priority rules — ordered list, first match per row wins.
  const rulesWrap = h("div", { className: "match-grid" });
  function drawRules() {
    rulesWrap.innerHTML = "";
    spec.priority_rules.forEach((rule, i) => {
      rule.when = rule.when || { col: gridCols[0] || "", op: "in", values: [] };
      const row = h("div", { style: "border:1px solid var(--border); border-radius:8px; padding:10px; display:flex; flex-direction:column; gap:8px;" });

      const top = h("div", { style: "display:grid; grid-template-columns:28px 1fr auto auto; gap:8px; align-items:center;" });
      top.appendChild(h("span", { className: "rule-num" }, "#" + (i + 1)));
      const labelInput = h("input", { className: "editor-input", type: "text", value: rule.label || "", placeholder: "Rule label" });
      labelInput.oninput = () => { rule.label = labelInput.value; };
      top.appendChild(labelInput);
      const up = h("button", { type: "button", className: "match-remove", title: "Move up", onclick: () => {
        if (i === 0) return;
        [spec.priority_rules[i - 1], spec.priority_rules[i]] = [spec.priority_rules[i], spec.priority_rules[i - 1]];
        drawRules();
      } }, "↑");
      const down = h("button", { type: "button", className: "match-remove", title: "Move down", onclick: () => {
        if (i === spec.priority_rules.length - 1) return;
        [spec.priority_rules[i + 1], spec.priority_rules[i]] = [spec.priority_rules[i], spec.priority_rules[i + 1]];
        drawRules();
      } }, "↓");
      top.appendChild(up);
      top.appendChild(down);
      row.appendChild(top);

      const condRow = h("div", { style: "display:grid; grid-template-columns:1fr 120px 1fr 140px 32px; gap:8px; align-items:center;" });
      const colSel = selectField(gridCols, rule.when.col);
      colSel.onchange = () => { rule.when.col = colSel.value; };
      const opSel = selectField(ELIGIBLE_WHEN_OPS, rule.when.op || "in");
      opSel.onchange = () => {
        rule.when.op = opSel.value;
        if (opSel.value === "in") { rule.when.values = rule.when.values || (rule.when.value ? [rule.when.value] : []); delete rule.when.value; }
        else if (opSel.value === "eq") { rule.when.value = rule.when.value != null ? rule.when.value : (rule.when.values || [])[0] || ""; delete rule.when.values; }
        else { delete rule.when.value; delete rule.when.values; }
        drawRules();
      };
      let valueEl;
      if ((rule.when.op || "in") === "in") {
        valueEl = h("input", { className: "editor-input", type: "text",
          value: (rule.when.values || []).join(", "), placeholder: "comma-separated values" });
        valueEl.oninput = () => { rule.when.values = valueEl.value.split(",").map((s) => s.trim()).filter(Boolean); };
      } else if ((rule.when.op || "in") === "eq") {
        valueEl = h("input", { className: "editor-input", type: "text",
          value: rule.when.value || "", placeholder: "value" });
        valueEl.oninput = () => { rule.when.value = valueEl.value; };
      } else {
        valueEl = h("div", { className: "editor-row-hint" }, "matches when the column is present & not blank");
      }
      const reqSel = selectField(ELIGIBLE_REQ_COLS, rule.req_col);
      reqSel.onchange = () => { rule.req_col = reqSel.value; };
      const rm = h("button", { type: "button", className: "match-remove", title: "Delete rule", onclick: () => {
        spec.priority_rules.splice(i, 1); drawRules();
      } }, "×");
      condRow.appendChild(colSel);
      condRow.appendChild(opSel);
      condRow.appendChild(valueEl);
      condRow.appendChild(reqSel);
      condRow.appendChild(rm);
      row.appendChild(condRow);

      rulesWrap.appendChild(row);
    });
    const add = h("button", { type: "button", className: "btn btn-outline btn-sm match-add", onclick: () => {
      spec.priority_rules.push({ label: "New rule", when: { col: gridCols[0] || "", op: "in", values: [] }, req_col: ELIGIBLE_REQ_COLS[0] });
      drawRules();
    } }, "+ Add priority rule");
    rulesWrap.appendChild(add);
  }
  drawRules();
  card.appendChild(editorRow("Priority rules", "Checked top → bottom per row; first match picks the third REQ. Use ↑/↓ to reorder.", rulesWrap));

  const def = selectField(ELIGIBLE_REQ_COLS, spec.default_req);
  def.onchange = () => { spec.default_req = def.value; };
  card.appendChild(editorRow("Default REQ", "Used when no priority rule matches the row", def));

  return card;
}

// ------- Save button helper -------
function saveButton(onclick, cardEl) {
  const status = statusChip("");
  const btn = h("button", { type: "button", className: "btn btn-primary btn-sm" }, "Save");
  btn.onclick = async () => {
    btn.disabled = true;
    status.textContent = "Saving…";
    status.className = "editor-status";
    try {
      await onclick();
      status.textContent = "Saved · will apply on next run";
      status.className = "editor-status ok";
    } catch (e) {
      status.textContent = "Error: " + (e.message || e);
      status.className = "editor-status err";
    } finally {
      btn.disabled = false;
      setTimeout(() => { if (status.textContent.startsWith("Saved")) status.textContent = ""; }, 3500);
    }
  };
  return h("div", { className: "editor-actions" }, status, btn);
}

// ------- "Run this module" panel embedded in editor views -------
function runPanel(modId) {
  const panel = h("div", { className: "editor-run-panel" });
  panel.appendChild(h("h4", {}, `Run module ${modId} now`));
  panel.appendChild(h("p", { className: "editor-row-hint" },
    "Re-runs on the Create Allocation view — jump there to watch progress."));
  const btn = h("button", { type: "button", className: "btn btn-primary" }, `▶ Run module ${modId}`);
  btn.onclick = () => {
    activateView("create");
    runModule(modId, buildPayload(modId));
  };
  panel.appendChild(btn);
  return panel;
}

// ============================================================
//  Query editor view — SQL editor + Test run + Save
// ============================================================
async function renderQueriesDrawer() {
  const cfg = await loadConfig();
  querySubList.innerHTML = "";
  Object.keys(cfg.queries).forEach((key) => {
    const a = h("a", { className: "drawer-item drawer-sub", href: "#" }, key);
    a.dataset.querykey = key;
    a.onclick = (e) => { e.preventDefault(); openQuery(key); };
    querySubList.appendChild(a);
  });
}

async function openQuery(key) {
  const cfg = await loadConfig();
  const body = document.getElementById("query-body");
  body.innerHTML = "";
  const q = cfg.queries[key] || "";
  const tableName = (q.match(/from\s+([\w.]+)/i) || [])[1] || "";

  body.appendChild(h("h1", {}, `Query · ${key}`));
  body.appendChild(h("p", { className: "view-desc" },
    `${tableName ? "DB table/view: " + tableName + " · " : ""}CSV fallback: ${cfg.csv_files[key] || "—"}`));

  const card = h("section", { className: "editor-card" });
  card.appendChild(h("div", { className: "editor-card-head" },
    h("div", {},
      h("h3", {}, "SQL query"),
      h("div", { className: "subtitle" }, "Used in Oracle DB source mode. Save writes to pipeline_config.json.")
    ),
  ));
  const ta = h("textarea", { className: "editor-textarea" });
  ta.style.minHeight = "180px";
  ta.value = q;
  card.appendChild(ta);

  const status = statusChip("");
  const saveBtn = h("button", { type: "button", className: "btn btn-primary" }, "Save query");
  saveBtn.onclick = async () => {
    cfg.queries[key] = ta.value;
    saveBtn.disabled = true;
    status.textContent = "Saving…";
    status.className = "editor-status";
    try {
      await saveConfig(cfg);
      status.textContent = "Saved";
      status.className = "editor-status ok";
    } catch (e) {
      status.textContent = "Error: " + (e.message || e);
      status.className = "editor-status err";
    } finally {
      saveBtn.disabled = false;
    }
  };
  const testBtn = h("button", { type: "button", className: "btn btn-outline" }, "Test run (first 10 rows)");
  const previewWrap = h("div", { className: "preview-wrap" });
  previewWrap.style.marginTop = "12px";
  previewWrap.style.display = "none";
  testBtn.onclick = async () => {
    testBtn.disabled = true;
    status.textContent = "Running…";
    status.className = "editor-status";
    try {
      const r = await fetch("/api/query/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sql: ta.value, key }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || "preview failed");
      renderPreviewTable(previewWrap, d);
      status.textContent = `Preview (source=${d.source}, ${d.row_count} rows)`;
      status.className = "editor-status ok";
    } catch (e) {
      status.textContent = "Error: " + (e.message || e);
      status.className = "editor-status err";
    } finally {
      testBtn.disabled = false;
    }
  };

  card.appendChild(h("div", { className: "editor-actions" }, status, testBtn, saveBtn));
  card.appendChild(previewWrap);

  body.appendChild(card);
  activateView("query");
  // Mark this query as active in the drawer sub-list
  querySubList.querySelectorAll(".drawer-item").forEach((a) => {
    a.classList.toggle("active", a.dataset.querykey === key);
  });
  // Auto-expand the Queries section
  if (queriesSectionTitle && !queriesSectionTitle.classList.contains("expanded")) {
    queriesExpander.click();
  }
}

function renderPreviewTable(wrap, data) {
  wrap.style.display = "";
  wrap.innerHTML = "";
  if (!data.rows?.length) {
    wrap.textContent = "(no rows)";
    return;
  }
  const tbl = h("table", { className: "preview-table" });
  const thead = h("thead", {}, h("tr", {}, ...data.columns.map((c) => h("th", {}, c))));
  const tbody = h("tbody", {}, ...data.rows.map((r) => h("tr", {}, ...r.map((c) => h("td", {}, c)))));
  tbl.appendChild(thead);
  tbl.appendChild(tbody);
  wrap.appendChild(tbl);
}

// ============================================================
//  CAT6 Rules view — visual editor for the rules engine that
//  replaces the V_CAT6_LIST CASE statement.
// ============================================================
const CAT6_STORE_COLS = ["STORE_GRADE", "DISTRICT", "STATE", "CLUSTER_TYPE",
                         "STORE_NAME", "FESTIVAL_GROUPING", "SITE_CODE"];
const OP_LABELS = { eq: "equals", in: "in list", like: "matches like" };

// Shared by the CAT6 rules editor and the Documentation view.
function summariseWhen(when_any) {
  if (!when_any || !when_any.length) return "(unconditional)";
  const parts = when_any.map((c) => {
    const op = c.op || "eq";
    const val = op === "in" ? (c.values || []).join(",")
                            : (c.value || "");
    const opText = op === "eq" ? "=" : op === "in" ? "∈" : "~";
    return `${c.col || "?"} ${opText} ${val}`;
  });
  let txt = parts.join(" OR ");
  if (txt.length > 80) txt = txt.slice(0, 80) + "…";
  return txt;
}

// ============================================================
//  Rules-page cross-links — every rules page shows which OTHER rules
//  pages its own raw inputs come from ("depends on") and which ones
//  consume its output ("feeds into"), each with a live ON/OFF badge and
//  a one-click jump. Tuning an engine's full real-world behavior often
//  means visiting more than one page (e.g. MRP_REQ's own formula lives
//  on "MRP_REQ rules", but its raw feeder views live on "MRP base views
//  (feed)") — this makes that chain visible right where you're editing,
//  instead of having to look it up in the Schema map first.
// ============================================================
const RULES_PAGE_META = {
  grc_rules:         { view: "grc-rules",         label: "V_GRC rules" },
  option_listing:    { view: "ol-params",         label: "Option Listing" },
  option_listing_queries: { view: "ol-queries", label: "Option Listing queries" },
  option_listing_grid:    { view: "ol-grid",    label: "Option Listing colour grid" },
  cat6_rules:        { view: "cat6-rules",        label: "CAT6 rules" },
  sparky_rules:      { view: "sparky-rules",      label: "SPARKY_REQ rules" },
  barcode_rules:     { view: "barcode-rules",     label: "BARCODE_REQ rules" },
  mc_rules:          { view: "mc-rules",          label: "MC_REQ rules" },
  option_rules:      { view: "option-rules",      label: "OPTION_REQ rules" },
  art_rules:         { view: "art-rules",         label: "ARTICLE_REQ rules" },
  mrp_rules:         { view: "mrp-rules",         label: "MRP_REQ rules" },
  sz_rules:          { view: "sz-rules",          label: "SZ_REQ rules" },
  alloc_rules:       { view: "alloc-rules",       label: "V_ALLOCATION rules" },
  wh_stock_rules:    { view: "wh-stock-rules",    label: "V_WH_STOCK rules" },
  wk_sl_icode_rules: { view: "wk-sl-icode-rules", label: "V_LAST_4WK_SL_ST_ICODE rules" },
  block_list_rules:  { view: "block-list-rules",  label: "V_STORE_ICODE_BLOCK_LIST rules" },
  alloc_level_rules: { view: "alloc-level-rules", label: "V_ALLOCATION_LEVEL rules" },
  art2_rules:        { view: "art2-rules",        label: "ART base views (feed)" },
  mc2_rules:         { view: "mc2-rules",         label: "MC base views (feed)" },
  mrp2_rules:        { view: "mrp2-rules",        label: "MRP base views (feed)" },
};

// cfgKey -> the cfgKeys its own raw inputs come from. "Feeds into" (the
// reverse direction) is derived automatically right below — one edge per
// relationship, not two to keep in sync by hand.
const RULES_UPSTREAM = {
  mrp_rules:     ["mrp2_rules"],
  mc_rules:      ["mc2_rules"],
  art_rules:     ["art2_rules"],
  barcode_rules: ["alloc_rules", "wh_stock_rules", "wk_sl_icode_rules", "block_list_rules", "cat6_rules"],
  sparky_rules:  ["alloc_rules"],
  option_rules:  ["alloc_level_rules"],
  // Not another Oracle-view feeder chain — SZ_REQ reads article_req.csv
  // straight off disk, whichever way ARTICLE_REQ itself produced it (view
  // or Python), every run. Still a real cross-engine dependency worth
  // showing here.
  sz_rules:      ["art_rules"],
};
const RULES_DOWNSTREAM = {};
Object.entries(RULES_UPSTREAM).forEach(([key, ups]) => {
  ups.forEach((u) => { (RULES_DOWNSTREAM[u] = RULES_DOWNSTREAM[u] || []).push(key); });
});

// Views inside a chain that are permanently NOT editable anywhere in the
// app — bypassed straight to a base table, verified against the live
// queries (same facts as the Schema map's SCHEMA_BYPASS_NOTES).
const RULES_UNCONVERTIBLE_NOTE = {
  art2_rules: "V_SALE (feeds V_SL_TGT_ART) is always read live from MISRETAIL.T_CUSTOM_COGS directly — bypassed, nothing to tune.",
  mc2_rules:  "V_SALE (feeds V_SL_TGT_MC) is always read live from MISRETAIL.T_CUSTOM_COGS directly — bypassed, nothing to tune.",
  mrp2_rules: "V_SALE (feeds V_SL_TGT_MRP) is always read live from MISRETAIL.T_CUSTOM_COGS directly — bypassed, nothing to tune.",
};

// Renders the flow strip pinned at the TOP of a rules page — a compact
// breadcrumb row: [upstream pill(s)] → THIS PAGE → [downstream pill(s)].
// Every pill except "this page" jumps straight to that rules page, and
// because the exact same strip renders at the top of every page in the
// chain, clicking through never dead-ends: whichever page you land on
// shows its own strip with a pill leading right back to where you came
// from. Returns null when this engine has nothing upstream/downstream/
// unconvertible to show (nothing currently qualifies — every rules page
// has at least one edge).
// Banner telling which Oracle view version an engine now follows, and which of the editable
// parameters below still apply (the rules pages predate the Nov-2026 view changes).
const RULES_VERSION_BANNER = {
  art_rules:     { legacy: "v1", dflt: "v2", view: "V_ART_REQ_APPS_2",
                   text: "Achievement multiplier now comes from REPORT.T_ACHIV_GRID (per attribute x store tag x grade), PROJ_2..6 are scaled by the winter surge, and FNL_PBS = LEAST(PBS_ACHV, PBS) (store BWR also floors at MAX_SLQ/7 x 45). The achv_* floor/cap fields and pbs_fill_threshold below apply to the legacy v1 only; still used: bucket_days, nso_months, default_v3_surge, default_aw_surge, special_store, special_store_days." },
  mrp_rules:     { legacy: "v1", dflt: "v2", view: "V_MRP_REQ_APPS_2",
                   text: "Flat achievement clamp (floor achv_floor_v2, cap achv_cap_v2) and no grade/WINTER branches. The achv_* grade fields and pbs_fill_threshold below apply to the legacy v1 only; still used: bucket_days, nso_months, sales_lookback_cap_days, new_store_scale_days, steady_state_scale_days." },
  mc_rules:      { legacy: "v1", dflt: "v2", view: "V_MC_REQ_APPS",
                   text: "Grid-driven achievement (T_ACHIV_GRID) with an MDQ cap and, for winter MCs with MDQ, a sales-rate floor (ROS_Q x 2 for UP/CH/MP/BIHAR else x 4). The achv_* / pbs_fill_threshold / new_store_days fields below apply to the legacy v1 only; still used: bucket_days, nso_months, mdq_cap_multiplier, mdq_cap_multiplier_other, ros_mult_*." },
  barcode_rules: { legacy: "v2", dflt: "v3", view: "V_BARCODE_REQ_APPS_GRC_V3",
                   text: "Stock is today's GRC receipts only (no GRC today = no BAR_REQ), with the big-size list as an extra hold and the v3 grid (REGULAR = grid x3, A/A+/B+ non-winter = grid + 3). grid_summer_multiplier / grid_regular_multiplier / grid_bplus_addend below apply to the legacy v2 only." },
  sparky_rules:  { legacy: "v1", dflt: "v2", view: "V_SPARKY_PBS_REQ_NEW",
                   text: "SPARKY_REQ = article PBS (V_ART_REQ_APPS) x size share x sparky share (own or reference store) - sparky stock. lookback_weeks / pbs_multiplier / sales_window_days below apply to the legacy v1 only." },
};

function renderRulesFlowStrip(cfg, cfgKey) {
  const base = renderRulesFlowStripBase(cfg, cfgKey);
  const meta = RULES_VERSION_BANNER[cfgKey];
  if (!meta) return base;
  const spec = cfg[cfgKey] || {};
  const ver = String(spec.view_version || meta.dflt).toLowerCase();
  const legacy = ver === meta.legacy;
  const banner = h("section", { className: "flow-strip", style: "margin-bottom:10px;border-left:4px solid " + (legacy ? "#b58900" : "#2a9d8f") },
    h("div", { className: "flow-strip-eyebrow" }, legacy ? "Legacy view version " + ver : "View version " + ver + " · " + meta.view),
    h("div", { style: "font-size:12.5px;line-height:1.5;padding:2px 0 4px" },
      legacy ? "This engine is set to its older replica (view_version = " + ver + "). Set view_version to \"" + meta.dflt + "\" in pipeline_config.json to follow " + meta.view + "." : meta.text));
  const wrap = h("div", {});
  wrap.appendChild(banner);
  if (base) wrap.appendChild(base);
  return wrap;
}

function renderRulesFlowStripBase(cfg, cfgKey) {
  const ups = RULES_UPSTREAM[cfgKey] || [];
  const downs = RULES_DOWNSTREAM[cfgKey] || [];
  const note = RULES_UNCONVERTIBLE_NOTE[cfgKey];
  if (!ups.length && !downs.length && !note) return null;

  // Container that holds both the pill breadcrumb AND the inline-editor
  // panels for the parent/child rules — one DOM subtree so we can return
  // it as a single node from the render functions that use us.
  const wrap = h("div", { className: "flow-wrap" });

  const strip = h("section", { className: "flow-strip" });
  strip.appendChild(h("div", { className: "flow-strip-eyebrow" }, "⛓ Dependency flow"));
  const row = h("div", { className: "flow-strip-row" });

  // Toggle map: cfgKey -> the embed panel below (or null if it's the current
  // page). Populated as we build the pills; clicking a non-current pill
  // toggles its panel expanded/collapsed and scrolls to it — no navigation.
  const panels = {};

  const pill = (key, isCurrent) => {
    const meta = RULES_PAGE_META[key];
    if (!meta) return null;
    const on = !!(cfg[key] && cfg[key].enabled);
    const el = h("div", {
      className: "flow-pill" + (on ? " on" : " off") + (isCurrent ? " current" : ""),
      title: isCurrent ? "You're here" : `Edit ${meta.label} inline (click) — no page change`,
    },
      h("span", { className: "flow-pill-dot" }),
      h("span", { className: "flow-pill-label" }, meta.label));
    if (!isCurrent) {
      el.onclick = () => toggleEmbeddedRule(key);
    }
    return el;
  };
  const arrow = () => h("span", { className: "flow-arrow" }, "→");

  const chain = [...ups, cfgKey, ...downs];
  chain.forEach((key, i) => {
    if (i > 0) row.appendChild(arrow());
    const el = pill(key, key === cfgKey);
    if (el) row.appendChild(el);
  });
  strip.appendChild(row);

  // Helper caption + shortcut to expand every related editor at once
  const neighbors = [...ups, ...downs];
  if (neighbors.length) {
    const controls = h("div", { className: "flow-strip-controls" });
    controls.appendChild(h("span", { className: "flow-strip-hint" },
      "Click a pill above to edit that rule inline below — no page change."));
    const expandAll = h("button", { type: "button", className: "btn btn-outline btn-sm",
      onclick: async () => {
        for (const k of neighbors) await ensureEmbeddedOpen(k);
      } }, "Expand all");
    const collapseAll = h("button", { type: "button", className: "btn btn-outline btn-sm",
      onclick: () => { neighbors.forEach((k) => ensureEmbeddedClosed(k)); } }, "Collapse all");
    controls.appendChild(expandAll);
    controls.appendChild(collapseAll);
    strip.appendChild(controls);
  }

  if (note) strip.appendChild(h("div", { className: "flow-strip-note" }, "ⓘ  " + note));
  wrap.appendChild(strip);

  // Build one embed panel per neighbor (collapsed by default). Contents are
  // rendered lazily on first expand — cheap until then.
  const embedZone = h("div", { className: "flow-embed-zone" });
  neighbors.forEach((key) => {
    const meta = RULES_PAGE_META[key];
    if (!meta) return;
    const panel = h("section", { className: "flow-embed" });
    const rel = ups.includes(key) ? "parent (feeds this rule)" : "child (uses this rule)";
    const on = !!(cfg[key] && cfg[key].enabled);
    const head = h("div", { className: "flow-embed-head" },
      h("div", { className: "flow-embed-title" },
        h("span", { className: "flow-embed-rel" }, rel),
        h("span", { className: "flow-embed-label" }, meta.label),
        h("span", { className: "flow-embed-status " + (on ? "on" : "off") }, on ? "ON" : "OFF")),
      h("span", { className: "flow-embed-caret" }, "▾"));
    const bodySlot = h("div", { className: "flow-embed-body" });
    head.onclick = () => toggleEmbeddedRule(key);
    panel.appendChild(head);
    panel.appendChild(bodySlot);
    embedZone.appendChild(panel);
    panels[key] = { panel, bodySlot, rendered: false };
  });
  wrap.appendChild(embedZone);

  async function ensureEmbeddedOpen(key) {
    const p = panels[key]; if (!p) return;
    if (p.panel.classList.contains("open")) return;
    p.panel.classList.add("open");
    if (!p.rendered) {
      p.rendered = true;
      await renderRuleEmbedded(key, p.bodySlot);
    }
    // Reflect current on/off in the header pill (may have flipped inside the embed)
    syncEmbedStatus(key);
  }
  function ensureEmbeddedClosed(key) {
    const p = panels[key]; if (!p) return;
    p.panel.classList.remove("open");
  }
  async function toggleEmbeddedRule(key) {
    const p = panels[key]; if (!p) return;
    if (p.panel.classList.contains("open")) {
      ensureEmbeddedClosed(key);
    } else {
      await ensureEmbeddedOpen(key);
      p.panel.scrollIntoView({ behavior: "smooth", block: "start" });
    }
    // Mirror open/closed onto the pill for visual affordance
    const pillEl = row.querySelector(`.flow-pill[data-key="${key}"]`);
    if (pillEl) pillEl.classList.toggle("expanded", p.panel.classList.contains("open"));
  }
  function syncEmbedStatus(key) {
    const p = panels[key]; if (!p) return;
    const on = !!(cfg[key] && cfg[key].enabled);
    const badge = p.panel.querySelector(".flow-embed-status");
    if (badge) {
      badge.className = "flow-embed-status " + (on ? "on" : "off");
      badge.textContent = on ? "ON" : "OFF";
    }
    const pillEl = row.querySelector(`.flow-pill[data-key="${key}"]`);
    if (pillEl) {
      pillEl.classList.toggle("on", on);
      pillEl.classList.toggle("off", !on);
    }
  }

  // Tag pills with their cfgKey so we can find them again for status/expand mirroring
  Array.from(row.querySelectorAll(".flow-pill")).forEach((el, i) => {
    el.dataset.key = chain[i];
  });

  return wrap;
}

// cfgKey -> the render function that draws it. Built once, used by both
// activateView (whole-page) and renderRuleEmbedded (inline into any
// element). Kept as thunks so any lazy setup inside the render functions
// still happens on demand — no side-effects at map creation time.
const RULES_RENDERERS = {
  cat6_rules:        () => renderCat6RulesView(),
  sparky_rules:      () => renderSparkyRulesView(),
  barcode_rules:     () => renderBarcodeRulesView(),
  mc_rules:          () => renderMcRulesView(),
  option_rules:      () => renderOptionRulesView(),
  art_rules:         () => renderArtRulesView(),
  mrp_rules:         () => renderMrpRulesView(),
  sz_rules:          () => renderSzRulesView(),
  grc_rules:         () => renderBaseRulesView(BASE_RULES_DEFS.grc),
  alloc_rules:       () => renderBaseRulesView(BASE_RULES_DEFS.alloc),
  wh_stock_rules:    () => renderBaseRulesView(BASE_RULES_DEFS.whStock),
  wk_sl_icode_rules: () => renderBaseRulesView(BASE_RULES_DEFS.wkSlIcode),
  block_list_rules:  () => renderBaseRulesView(BASE_RULES_DEFS.blockList),
  alloc_level_rules: () => renderBaseRulesView(BASE_RULES_DEFS.allocLevel),
  art2_rules:        () => renderArt2RulesView(),
  mc2_rules:         () => renderMc2RulesView(),
  mrp2_rules:        () => renderMrp2RulesView(),
};

// Renders a rule page's editor INTO an arbitrary element (not into its own
// standalone view). We reuse every existing render function verbatim by
// temporarily reassigning the target element's id to the id the render
// function looks up — no per-page changes needed. After it finishes, we
// strip the header content that only belongs on a standalone page (the
// H1, its description paragraph, and any nested flow-strip that would
// duplicate the outer one).
async function renderRuleEmbedded(cfgKey, target) {
  const meta = RULES_PAGE_META[cfgKey];
  const renderer = RULES_RENDERERS[cfgKey];
  if (!meta || !renderer) {
    target.textContent = `No renderer registered for ${cfgKey}`;
    return;
  }
  const bodyId = meta.view + "-body";
  const original = document.getElementById(bodyId);
  const parkedId = "__parked_" + bodyId;
  const originalTargetId = target.id;
  if (original && original !== target) original.id = parkedId;
  target.id = bodyId;

  const wasSuppressing = _suppressCfgReload;
  _suppressCfgReload = true;
  try {
    await renderer();
  } catch (err) {
    target.appendChild(h("div", { className: "doc-note" }, "Failed to render inline: " + (err.message || err)));
  } finally {
    _suppressCfgReload = wasSuppressing;
    target.id = originalTargetId;
    if (original && original !== target) original.id = bodyId;
  }

  // Strip standalone-page furniture: nested flow-strip (would duplicate
  // the outer one), the H1, and its description paragraph.
  target.querySelector(".flow-wrap")?.remove();
  target.querySelector(".flow-strip")?.remove();
  const h1 = target.querySelector(":scope > h1");
  const desc = h1?.nextElementSibling;
  if (desc && desc.classList && desc.classList.contains("view-desc")) desc.remove();
  h1?.remove();
}

async function renderCat6RulesView() {
  const cfg = await loadConfig(true);   // always reload — this section evolves
  const body = document.getElementById("cat6-rules-body");
  const rulesCfg = cfg.cat6_rules || { enabled: true, default: "N", rules: [] };
  cfg.cat6_rules = rulesCfg;

  body.innerHTML = "";
  const flowStrip = renderRulesFlowStrip(cfg, "cat6_rules");
  if (flowStrip) body.appendChild(flowStrip);
  body.appendChild(h("h1", {}, "CAT6 filter rules"));
  body.appendChild(h("p", { className: "view-desc" },
    "Replaces the CASE statement in V_CAT6_LIST. Each rule fires when the CAT6 tag is in its list AND any of the store conditions match. Rules with no conditions fire on CAT6 match alone. Rows unmatched by every rule get the default."));

  // Header controls: enabled toggle, default, save
  const head = h("section", { className: "editor-card" });
  head.appendChild(h("div", { className: "editor-card-head" },
    h("div", {},
      h("h3", {}, "Rules engine"),
      h("div", { className: "subtitle" },
        `${rulesCfg.rules.length} rules · default when no rule fires: ${rulesCfg.default || "N"}`)
    ),
    saveButton(async () => { await saveConfig(cfg); }, head),
  ));
  head.appendChild(editorRow(
    "Enabled",
    "Off = fall back to the Oracle view (fetches cat6_filter directly)",
    toggle(rulesCfg.enabled, (v) => { rulesCfg.enabled = v; })
  ));
  const def = h("input", { className: "editor-input", type: "text", value: rulesCfg.default || "N" });
  def.style.maxWidth = "120px";
  def.oninput = () => { rulesCfg.default = def.value; };
  head.appendChild(editorRow("Default value", "Emitted when no rule fires (usually N)", def));
  body.appendChild(head);

  // Rules list — compact one-line rows, expandable on click.
  const list = h("div", { className: "rules-list" });
  const expanded = new Set();
  function drawRules() {
    list.innerHTML = "";

    // Toolbar: filter + add
    const toolbar = h("div", { className: "rules-toolbar" });
    const filter = h("input", { className: "editor-input", type: "text",
      placeholder: "Filter rules by label or CAT6 value…" });
    filter.style.maxWidth = "320px";
    filter.oninput = () => {
      const q = filter.value.trim().toLowerCase();
      Array.from(list.querySelectorAll(".rule-row")).forEach((row) => {
        const t = row.dataset.searchText || "";
        row.style.display = !q || t.includes(q) ? "" : "none";
      });
    };
    toolbar.appendChild(filter);
    const expandAll = h("button", { type: "button", className: "btn btn-outline btn-sm",
      onclick: () => { rulesCfg.rules.forEach((_, i) => expanded.add(i)); drawRules(); } },
      "Expand all");
    const collapseAll = h("button", { type: "button", className: "btn btn-outline btn-sm",
      onclick: () => { expanded.clear(); drawRules(); } }, "Collapse all");
    const add = h("button", { type: "button", className: "btn btn-primary btn-sm", onclick: () => {
      rulesCfg.rules.push({ label: "New rule", cat6_in: [], when_any: [], result: "Y" });
      expanded.add(rulesCfg.rules.length - 1);
      drawRules();
    } }, "+ Add rule");
    toolbar.appendChild(expandAll);
    toolbar.appendChild(collapseAll);
    toolbar.appendChild(add);
    list.appendChild(toolbar);

    rulesCfg.rules.forEach((rule, idx) => list.appendChild(ruleRow(rule, idx, drawRules)));
  }
  drawRules();
  body.appendChild(list);

  // ---- One row per rule (compact) + inline expand editor ----
  function ruleRow(rule, idx, redraw) {
    const isOpen = expanded.has(idx);
    const wrap = h("div", { className: "rule-row" + (isOpen ? " open" : "") });
    const catText = (rule.cat6_in || []).join(", ");
    const condText = summariseWhen(rule.when_any);
    wrap.dataset.searchText = ((rule.label || "") + " " + catText).toLowerCase();

    // Summary line
    const summary = h("div", { className: "rule-summary" });
    const num = h("span", { className: "rule-num" }, "#" + (idx + 1));
    const caret = h("span", { className: "rule-caret" }, isOpen ? "▾" : "▸");
    const label = h("span", { className: "rule-label" }, rule.label || "(unnamed rule)");
    const catInfo = h("span", { className: "rule-info" },
      h("span", { className: "rule-info-key" }, "CAT6:"),
      " ", catText.length > 60 ? catText.slice(0, 60) + "…" : catText || "(none)");
    const condInfo = h("span", { className: "rule-info" },
      h("span", { className: "rule-info-key" }, "when:"),
      " ", condText);
    const result = h("span", { className: "rule-result rule-result-" + (rule.result || "Y").toLowerCase() },
      rule.result || "Y");
    const rmBtn = h("button", { type: "button", className: "match-remove", title: "Delete rule",
      onclick: (e) => {
        e.stopPropagation();
        if (confirm("Delete rule #" + (idx + 1) + "?")) {
          rulesCfg.rules.splice(idx, 1);
          expanded.delete(idx);
          redraw();
        }
      } }, "×");
    summary.appendChild(caret);
    summary.appendChild(num);
    summary.appendChild(label);
    summary.appendChild(catInfo);
    summary.appendChild(condInfo);
    summary.appendChild(result);
    summary.appendChild(rmBtn);
    summary.onclick = () => {
      if (isOpen) expanded.delete(idx); else expanded.add(idx);
      redraw();
    };
    wrap.appendChild(summary);

    // Expanded editor
    if (isOpen) wrap.appendChild(ruleEditor(rule, idx, redraw));
    return wrap;
  }

  // The former ruleCard, now used inline when a row is expanded.
  function ruleEditor(rule, idx, redraw) {
    const box = h("div", { className: "rule-editor" });

    // Label + result inputs
    const topRow = h("div", { className: "rule-edit-top" });
    const labelInput = h("input", { className: "editor-input", type: "text",
      value: rule.label || "", placeholder: "Rule label" });
    labelInput.oninput = () => { rule.label = labelInput.value; };
    labelInput.onblur = redraw;
    const resultSel = selectField(["Y", "N"], rule.result || "Y");
    resultSel.onchange = () => { rule.result = resultSel.value; redraw(); };
    topRow.appendChild(h("span", { className: "editor-row-label" }, "Label"));
    topRow.appendChild(labelInput);
    topRow.appendChild(h("span", { className: "editor-row-label" }, "Result"));
    topRow.appendChild(resultSel);
    box.appendChild(topRow);

    // CAT6 in — comma-separated textarea (much shorter than N inputs)
    const catWrap = h("div", {});
    catWrap.appendChild(h("div", { className: "editor-row-label" }, "CAT6 in "));
    catWrap.appendChild(h("div", { className: "editor-row-hint" },
      "Comma-separated. The rule targets rows whose CAT6 matches any of these values."));
    const catArea = h("textarea", { className: "editor-textarea" });
    catArea.style.minHeight = "60px";
    catArea.value = (rule.cat6_in || []).join(", ");
    catArea.oninput = () => {
      rule.cat6_in = catArea.value.split(",").map((s) => s.trim()).filter(Boolean);
    };
    catArea.onblur = redraw;
    catWrap.appendChild(catArea);
    box.appendChild(catWrap);

    // Conditions
    const condWrap = h("div", {});
    condWrap.appendChild(h("div", { className: "editor-row-label" }, "When any (OR)"));
    condWrap.appendChild(h("div", { className: "editor-row-hint" },
      "Store-side conditions — any one match fires the rule. Leave empty to fire on CAT6 match alone."));
    const condList = h("div", { className: "match-grid" });
    function drawConds() {
      condList.innerHTML = "";
      (rule.when_any || []).forEach((c, i) => {
        const row = h("div", { style: "display:grid;grid-template-columns:170px 100px 1fr 32px;gap:6px;align-items:center;" });
        const colSel = selectField(CAT6_STORE_COLS, c.col || CAT6_STORE_COLS[0]);
        colSel.onchange = () => { c.col = colSel.value; };
        const opSel = selectField(["eq", "in", "like"], c.op || "eq");
        opSel.onchange = () => {
          c.op = opSel.value;
          if (opSel.value === "in") { c.values = c.values || (c.value ? [c.value] : []); delete c.value; }
          else { c.value = (c.value != null ? c.value : (c.values || [])[0]) || ""; delete c.values; }
          drawConds();
        };
        let valueEl;
        if ((c.op || "eq") === "in") {
          valueEl = h("input", { className: "editor-input", type: "text",
            value: (c.values || []).join(", "),
            placeholder: "comma-separated" });
          valueEl.oninput = () => { c.values = valueEl.value.split(",").map((s) => s.trim()).filter(Boolean); };
          valueEl.onblur = redraw;
        } else {
          valueEl = h("input", { className: "editor-input", type: "text",
            value: c.value || "",
            placeholder: c.op === "like" ? "%pattern%" : "value" });
          valueEl.oninput = () => { c.value = valueEl.value; };
          valueEl.onblur = redraw;
        }
        const rm = h("button", { type: "button", className: "match-remove",
          onclick: () => { rule.when_any.splice(i, 1); drawConds(); redraw(); } }, "×");
        row.appendChild(colSel);
        row.appendChild(opSel);
        row.appendChild(valueEl);
        row.appendChild(rm);
        condList.appendChild(row);
      });
      const addC = h("button", { type: "button", className: "btn btn-outline btn-sm match-add",
        onclick: () => {
          rule.when_any = rule.when_any || [];
          rule.when_any.push({ col: CAT6_STORE_COLS[0], op: "eq", value: "" });
          drawConds(); redraw();
        } }, "+ Add condition");
      condList.appendChild(addC);
    }
    drawConds();
    condWrap.appendChild(condList);
    box.appendChild(condWrap);

    return box;
  }

  // Global save at the bottom
  const foot = h("div", { className: "editor-actions" });
  const status = statusChip("");
  const saveAll = h("button", { type: "button", className: "btn btn-primary" }, "Save all rules");
  saveAll.onclick = async () => {
    saveAll.disabled = true;
    status.className = "editor-status";
    status.textContent = "Saving…";
    try {
      await saveConfig(cfg);
      status.className = "editor-status ok";
      status.textContent = "Saved · will apply on next Module 1 run";
    } catch (e) {
      status.className = "editor-status err";
      status.textContent = "Error: " + (e.message || e);
    } finally { saveAll.disabled = false; }
  };
  foot.appendChild(status);
  foot.appendChild(saveAll);
  body.appendChild(foot);

}

// ============================================================
//  SPARKY_REQ rules — Python recompute of V_SPARKY_PBS_REQ.
//  Unlike CAT6 there's no rule list here, just an on/off toggle and
//  3 formula constants (see pipeline_config.py "sparky_rules" for the math).
// ============================================================

// The Oracle view's hardcoded values — fixed reference, shown read-only
// alongside each editable field so it's always clear what's being changed
// from what. These never change; only `spec.*` (the editable side) does.
const SPARKY_VIEW_DEFAULTS = { lookback_weeks: 4, pbs_multiplier: 45, sales_window_days: 30 };

// One labeled row with two side-by-side boxes: "Original (view)" — a
// disabled input showing the Oracle view's fixed constant — and "Your
// value" — the live editable input. `hint` may be a string or a DOM node
// (pass a node when the caller needs to keep updating it live, e.g. windowHint).
function fixedVsEditableRow(labelText, hint, fixedValue, editableInput) {
  const row = h("div", { className: "editor-row" });
  const label = h("div", { className: "editor-row-label" });
  label.appendChild(document.createTextNode(labelText));
  if (hint) {
    if (typeof hint === "string") label.appendChild(h("div", { className: "editor-row-hint" }, hint));
    else label.appendChild(hint);
  }
  row.appendChild(label);

  const compare = h("div", { className: "fixed-vs-editable" });

  const fixedWrap = h("div", { className: "fixed-value-wrap" });
  fixedWrap.appendChild(h("div", { className: "fixed-value-tag" }, "Original (view)"));
  const fixedInput = h("input", { className: "editor-input fixed-value-input", type: "text",
    value: fixedValue, disabled: true, readOnly: true });
  fixedWrap.appendChild(fixedInput);
  compare.appendChild(fixedWrap);

  const editWrap = h("div", { className: "fixed-value-wrap" });
  editWrap.appendChild(h("div", { className: "fixed-value-tag" }, "Your value"));
  const editInputRow = h("div", { className: "fixed-value-input-row" });
  const resetBtn = h("button", {
    type: "button", className: "fixed-value-reset", title: `Reset to the view's value (${fixedValue})`,
    onclick: () => { editableInput.value = fixedValue; editableInput.dispatchEvent(new Event("input", { bubbles: true })); },
  }, "↺");
  editInputRow.appendChild(editableInput);
  editInputRow.appendChild(resetBtn);
  editWrap.appendChild(editInputRow);
  compare.appendChild(editWrap);

  row.appendChild(compare);
  return row;
}

async function renderSparkyRulesView() {
  const cfg = await loadConfig(true);   // always reload — this section evolves
  const body = document.getElementById("sparky-rules-body");
  const spec = cfg.sparky_rules || {
    enabled: false, lookback_weeks: 4, pbs_multiplier: 45, sales_window_days: 30,
  };
  cfg.sparky_rules = spec;

  body.innerHTML = "";
  const flowStrip = renderRulesFlowStrip(cfg, "sparky_rules");
  if (flowStrip) body.appendChild(flowStrip);
  body.appendChild(h("h1", {}, "SPARKY_REQ rules"));
  body.appendChild(h("p", { className: "view-desc" },
    "Replaces the Oracle view CK_A2166.V_SPARKY_PBS_REQ with a Python recomputation from 3 raw tables (sales, stock, item attributes). " +
    "For each STORE × DEPARTMENT × ARTICLE × CAT4: bucket the last N weeks of sales into WK1..WKn (WK1 = most recent 7 days); " +
    "if the store had no sales this month, borrow its REF_STORE's weekly figures instead. " +
    "SPARKY_PBS = round(max(WK1..WKn) / 7 × multiplier). SPARKY_REQ = round(max(SPARKY_PBS − stock, 0))."));

  const card = h("section", { className: "editor-card" });
  const subtitleEl = h("div", { className: "subtitle" },
    spec.enabled
      ? "ENABLED — Module 1 fetches sparky_sales_raw / sparky_stock / sparky_item_mv and computes SPARKY_REQ in Python."
      : "DISABLED — Module 1 fetches sparky_req directly from the Oracle view (default, unverified path not yet exercised).");
  card.appendChild(h("div", { className: "editor-card-head" },
    h("div", {}, h("h3", {}, "Rules engine"), subtitleEl),
    saveButton(async () => { await saveConfig(cfg); }, card),
  ));

  card.appendChild(editorRow(
    "Enabled",
    "Off = fetch the Oracle view directly (current default). On = recompute from raw tables in Python.",
    toggle(spec.enabled, (v) => {
      spec.enabled = v;
      subtitleEl.textContent = v
        ? "ENABLED — Module 1 fetches sparky_sales_raw / sparky_stock / sparky_item_mv and computes SPARKY_REQ in Python."
        : "DISABLED — Module 1 fetches sparky_req directly from the Oracle view (default, unverified path not yet exercised).";
    })
  ));

  const weeksInput = h("input", { className: "editor-input", type: "number", min: "1", max: "12",
    value: spec.lookback_weeks ?? 4 });
  weeksInput.style.maxWidth = "120px";
  const multInput = h("input", { className: "editor-input", type: "number", min: "1", step: "0.5",
    value: spec.pbs_multiplier ?? 45 });
  multInput.style.maxWidth = "120px";
  const windowInput = h("input", { className: "editor-input", type: "number", min: "1",
    value: spec.sales_window_days ?? 30 });
  windowInput.style.maxWidth = "120px";
  const windowHint = h("div", { className: "editor-row-hint" });

  function refreshWindowHint() {
    windowHint.textContent = `Raw sales are trimmed to this many trailing days before bucketing. Keep this ≥ lookback weeks × 7 (currently ${(spec.lookback_weeks || 4) * 7}) or recent weeks will be short on data.`;
  }

  // ---- Two-way sync between the 3 fields, the step-by-step logic, and the SQL preview ----
  const flow = h("div", { className: "doc-flow" });
  const sqlBox = h("textarea", { className: "editor-input sql-preview", spellcheck: "false" });
  let sqlStatus; // assigned once the SQL card is built, below

  function refreshLogic() {
    flow.innerHTML = "";
    sparkyLogicSteps(spec).forEach((s) => flow.appendChild(s));
  }
  function refreshSql() {
    sqlBox.value = genSparkySql(spec);
  }
  function fieldsChanged() {
    // A field was edited directly — regenerate everything downstream of spec.
    refreshWindowHint();
    refreshLogic();
    refreshSql();
  }
  function applySqlChanges() {
    const parsed = parseSparkySql(sqlBox.value);
    if (!parsed) {
      sqlStatus.textContent = "Couldn't find recognizable lookback/multiplier/window values in that SQL — no changes applied.";
      sqlStatus.style.color = "var(--danger)";
      return;
    }
    Object.assign(spec, parsed);
    weeksInput.value = spec.lookback_weeks;
    multInput.value = spec.pbs_multiplier;
    windowInput.value = spec.sales_window_days;
    refreshWindowHint();
    refreshLogic();
    refreshSql();
    sqlStatus.textContent = `Applied: lookback=${spec.lookback_weeks} weeks, multiplier=${spec.pbs_multiplier}, window=${spec.sales_window_days} days. Click Save above to persist.`;
    sqlStatus.style.color = "var(--primary)";
  }

  weeksInput.oninput = () => { spec.lookback_weeks = parseInt(weeksInput.value, 10) || 4; fieldsChanged(); };
  multInput.oninput = () => { spec.pbs_multiplier = parseFloat(multInput.value) || 45; fieldsChanged(); };
  windowInput.oninput = () => { spec.sales_window_days = parseInt(windowInput.value, 10) || 30; fieldsChanged(); };

  refreshWindowHint();
  card.appendChild(fixedVsEditableRow("Lookback weeks",
    "Number of weekly sales buckets (WK1..WKn) to compare.",
    SPARKY_VIEW_DEFAULTS.lookback_weeks, weeksInput));
  card.appendChild(fixedVsEditableRow("PBS multiplier",
    "SPARKY_PBS = max weekly sales ÷ 7 × this.",
    SPARKY_VIEW_DEFAULTS.pbs_multiplier, multInput));
  // Built via the same helper, but the hint node (windowHint) is a live-updating
  // element passed in directly instead of static text.
  card.appendChild(fixedVsEditableRow("Sales window (days)",
    windowHint, SPARKY_VIEW_DEFAULTS.sales_window_days, windowInput));
  body.appendChild(card);

  // ---- Complete step-by-step logic, mapped 1:1 from V_SPARKY_PBS_REQ's CTE chain ----
  body.appendChild(makeDocLogicH2());
  body.appendChild(h("p", { className: "view-desc" },
    "Every stage of CK_A2166.V_SPARKY_PBS_REQ, mapped to how compute_sparky_req() runs it in Python. Updates live as you edit the fields above or the SQL below."));
  refreshLogic();
  body.appendChild(flow);

  // ---- Generated SQL, editable — edits sync back into the 3 fields above ----
  body.appendChild(h("h2", { style: "margin-top:28px;" }, "Generated SQL — review & edit"));
  body.appendChild(h("p", { className: "view-desc" },
    "The real V_SPARKY_PBS_REQ SQL with your current settings substituted in, for review against the actual Oracle view. " +
    "Edit the CONNECT BY LEVEL, BILLDATE window, or × multiplier values and click \"Apply SQL changes\" to sync them back into the fields (and the step-by-step logic) above — this does not run the SQL anywhere, it only edits the 3 settings."));
  const sqlCard = h("section", { className: "editor-card" });
  refreshSql();
  sqlBox.rows = 26;
  sqlBox.style.width = "100%";
  sqlStatus = h("div", { className: "editor-row-hint", style: "margin-top:8px;" });
  const applyBtn = h("button", { type: "button", className: "btn btn-outline btn-sm", style: "margin-top:8px;",
    onclick: applySqlChanges }, "Apply SQL changes");
  sqlCard.appendChild(sqlBox);
  sqlCard.appendChild(applyBtn);
  sqlCard.appendChild(sqlStatus);
  body.appendChild(sqlCard);
}

// Builds an annotated near-verbatim copy of CK_A2166.V_SPARKY_PBS_REQ with the
// 3 tunable constants substituted from `spec`. Round-trips with parseSparkySql().
function genSparkySql(spec) {
  const weeks = spec.lookback_weeks || 4;
  const mult  = spec.pbs_multiplier || 45;
  const win   = spec.sales_window_days || 30;
  const wkCols = Array.from({ length: weeks }, (_, i) => `WK${i + 1}`).join(",");
  const wkSums = Array.from({ length: weeks }, (_, i) =>
    `            SUM(CASE WHEN WK_NM = 'WK${i + 1}' THEN SALE_QTY ELSE 0 END) WK${i + 1}`).join(",\n");
  const wkNvls = Array.from({ length: weeks }, (_, i) => `NVL(A.WK${i + 1},0) WK${i + 1}`).join(", ");
  const wkCase = Array.from({ length: weeks }, (_, i) =>
    `CASE WHEN A.MTD_SL_Q > 0 THEN A.WK${i + 1} ELSE NVL(R.WK${i + 1},0) END WK${i + 1}`).join(",\n");

  return `-- Generated preview — mirrors CK_A2166.V_SPARKY_PBS_REQ with your 3 settings
-- substituted in. Editable: change the numbers below and click "Apply SQL
-- changes" to sync them back into the Lookback weeks / PBS multiplier /
-- Sales window fields above (and the step-by-step logic). Nothing here runs
-- against Oracle — it's a review/edit surface for the 3 constants only.

WITH DATE_FILTER AS (
  SELECT 'WK'||LEVEL AS WK_NM, TRUNC(SYSDATE) - (7 * LEVEL) AS START_DATE,
         TRUNC(SYSDATE) - (7 * (LEVEL - 1)) - 1 AS END_DATE
  FROM DUAL
  CONNECT BY LEVEL <= ${weeks}                          -- ← Lookback weeks
)
,STORE_MSTR AS ( SELECT * FROM MISRETAIL.T_STORE_OPENING_DATE
  WHERE STORE_STATUS IN ('ACTIVE','UPCOMING_STORE') )
,BASE_DATA AS ( SELECT DF.WK_NM, SL.BILLDATE, SL.SITECODE, D.STORE_NAME,
    C.DEPARTMENT, C.ARTICLE_NAME, C.CAT4, SL.CUSTOM_SL_Q SALE_QTY
  FROM MISRETAIL.T_CUSTOM_COGS SL
  JOIN SSRK.ITEM_MV C ON C.ICODE = SL.BARCODE
  JOIN MISRETAIL.T_STORE_OPENING_DATE D ON D.SITE_CODE = SL.SITECODE
  JOIN DATE_FILTER DF ON SL.BILLDATE BETWEEN DF.START_DATE AND DF.END_DATE
  WHERE C.DIVISION = 'MENS' AND C.CAT2 = 'SPARKY'
    AND SL.BILLDATE >= TRUNC(SYSDATE) - ${win}            -- ← Sales window (days)
)
,AGG AS ( SELECT STORE_NAME, DEPARTMENT, ARTICLE_NAME, CAT4,
${wkSums}
  FROM BASE_DATA GROUP BY STORE_NAME, DEPARTMENT, ARTICLE_NAME, CAT4 )
,ARTICLE_MSTR AS ( SELECT DISTINCT DEPARTMENT, ARTICLE_NAME, CAT4 FROM BASE_DATA )
,STORE_ARTICLE AS ( SELECT S.STORE_NAME, S.REF_STORE, A.DEPARTMENT, A.ARTICLE_NAME, A.CAT4
  FROM STORE_MSTR S CROSS JOIN ARTICLE_MSTR A )
,SPARKY_STK AS ( SELECT STORE_NAME, DEPARTMENT, ARTICLE_NAME, CAT4,
    SUM(LM_SL_Q) LM_SL_Q, SUM(MTD_SL_Q) MTD_SL_Q, SUM(TTL_STK_Q) TTL_STK_Q, SUM(TO_Q) TO_Q
  FROM V_ALLOCATION WHERE DIVISION = 'MENS' AND CAT2 = 'SPARKY'
  GROUP BY STORE_NAME, DEPARTMENT, ARTICLE_NAME, CAT4 )
,STORE_ARTICLE_SALE AS ( SELECT SA.STORE_NAME, SA.REF_STORE, SA.DEPARTMENT, SA.ARTICLE_NAME, SA.CAT4,
  ${wkNvls},
  NVL(S.LM_SL_Q,0) LM_SL_Q, NVL(S.MTD_SL_Q,0) MTD_SL_Q, NVL(S.TTL_STK_Q,0) TTL_STK_Q, NVL(S.TO_Q,0) TO_Q
  FROM STORE_ARTICLE SA
  LEFT JOIN AGG A ON SA.STORE_NAME=A.STORE_NAME AND SA.DEPARTMENT=A.DEPARTMENT
           AND SA.ARTICLE_NAME=A.ARTICLE_NAME AND SA.CAT4=A.CAT4
  LEFT JOIN SPARKY_STK S ON SA.STORE_NAME=S.STORE_NAME AND SA.DEPARTMENT=S.DEPARTMENT
           AND SA.ARTICLE_NAME=S.ARTICLE_NAME AND SA.CAT4=S.CAT4 )
,SPARKY_BASE AS ( SELECT A.STORE_NAME, A.DEPARTMENT, A.ARTICLE_NAME, A.CAT4,
${wkCase},
  A.LM_SL_Q, A.MTD_SL_Q, A.TTL_STK_Q, A.TO_Q,
  CASE WHEN A.MTD_SL_Q > 0 THEN 'SELF' ELSE 'REF_STORE' END PBS_SOURCE, A.REF_STORE
  FROM STORE_ARTICLE_SALE A
  LEFT JOIN AGG R ON A.REF_STORE=R.STORE_NAME AND A.DEPARTMENT=R.DEPARTMENT
           AND A.ARTICLE_NAME=R.ARTICLE_NAME AND A.CAT4=R.CAT4 )

SELECT STORE_NAME, DEPARTMENT, ARTICLE_NAME, CAT4, ${wkCols},
  GREATEST(${wkCols}) MAX_SLQ,
  LM_SL_Q, MTD_SL_Q, TTL_STK_Q, TO_Q, REF_STORE, PBS_SOURCE,
  ROUND( GREATEST( (GREATEST(${wkCols}) / 7) * ${mult}, 0 ), 0 ) AS SPARKY_PBS,     -- ← PBS multiplier
  ROUND( GREATEST( ((GREATEST(${wkCols}) / 7) * ${mult}) - TTL_STK_Q, 0 ), 0 ) AS SPARKY_REQ
FROM SPARKY_BASE;
`;
}

// Parses the 3 tunable constants back out of an edited SQL block. Tolerant of
// whitespace/formatting changes since the user may reformat freely; returns
// null if none of the 3 patterns can be found (so the caller can warn instead
// of silently applying nothing).
function parseSparkySql(text) {
  const weeksMatch = text.match(/CONNECT\s+BY\s+LEVEL\s*<=\s*(\d+)/i);
  const winMatch = text.match(/BILLDATE\s*>=\s*TRUNC\s*\(\s*SYSDATE\s*\)\s*-\s*(\d+)/i);
  const multMatch = text.match(/\/\s*7\s*\)\s*\*\s*([\d.]+)/i);
  if (!weeksMatch && !winMatch && !multMatch) return null;
  const out = {};
  if (weeksMatch) out.lookback_weeks = parseInt(weeksMatch[1], 10);
  if (winMatch) out.sales_window_days = parseInt(winMatch[1], 10);
  if (multMatch) out.pbs_multiplier = parseFloat(multMatch[1]);
  return out;
}

function sparkyLogicSteps(spec) {
  const weeks = spec.lookback_weeks || 4;
  const mult  = spec.pbs_multiplier || 45;
  const win   = spec.sales_window_days || 30;
  const wkList = Array.from({ length: weeks }, (_, i) => `WK${i + 1}`);
  const p = (t) => h("p", { className: "doc-text" }, t);
  const n = (t) => h("p", { className: "doc-note" }, t);

  const steps = [];

  steps.push(docStep("1", "Build week buckets (DATE_FILTER)", [
    p(`Defines ${weeks} rolling 7-day windows ending today: WK1 = last 7 days, WK2 = the 7 days before that, … up to WK${weeks} — going back ${weeks * 7} days total.`),
    n("Python: for each sale row, days_ago = today − BILLDATE; WK_NM = 'WK' + (days_ago ÷ 7 + 1), dropping anything beyond WK" + weeks + "."),
  ]));

  steps.push(docStep("2", "Active store universe (STORE_MSTR)", [
    p("Every store with STORE_STATUS = ACTIVE or UPCOMING_STORE, carrying its REF_STORE (a twin/reference store used later as a sales fallback)."),
    n("Source: store_master.csv, filtered the same way active_stores() filters it elsewhere in the pipeline."),
  ]));

  steps.push(docStep("3", "Raw sales, filtered to SPARKY (BASE_DATA)", [
    p(`Joins raw sales (sparky_sales_raw ← T_CUSTOM_COGS) to item attributes (sparky_item_mv ← SSRK.ITEM_MV, pre-filtered to DIVISION=MENS, CAT2=SPARKY) and to the store name (via SITECODE). Trimmed to the trailing ${win} sales-window days, then further cut to whichever rows land in WK1..WK${weeks} from step 1.`),
  ]));

  steps.push(docStep("4", "Weekly sales totals (AGG)", [
    p(`Sums sale quantities per STORE_NAME × DEPARTMENT × ARTICLE_NAME × CAT4, spread across the ${weeks} week buckets: one column per week (${wkList.join(", ")}).`),
  ]));

  steps.push(docStep("5", "Store × article cross-join (ARTICLE_MSTR / STORE_ARTICLE)", [
    p("Every active store is crossed with every distinct DEPARTMENT/ARTICLE_NAME/CAT4 combo seen in step 3's sales — so a store with zero sales for an article still gets a row (needed for the REF_STORE fallback in step 8, and so SPARKY_REQ can be joined onto every store/article pair in Module 5)."),
  ]));

  steps.push(docStep("6", "Stock snapshot (SPARKY_STK)", [
    p("Aggregates sparky_stock (← CK_A2166.V_ALLOCATION, pre-filtered to DIVISION=MENS, CAT2=SPARKY) to the same STORE_NAME × DEPARTMENT × ARTICLE_NAME × CAT4 grain: LM_SL_Q, MTD_SL_Q, TTL_STK_Q, TO_Q."),
  ]));

  steps.push(docStep("7", "Combine sales + stock (STORE_ARTICLE_SALE)", [
    p("Left-joins step 4's weekly sales and step 6's stock figures onto every row of step 5's cross-join. Missing matches become 0 (a store/article with no sales or no stock record still gets a full row instead of dropping out)."),
  ]));

  steps.push(docStep("8", "REF_STORE fallback (SPARKY_BASE)", [
    p("If a store had ANY sales this month (MTD_SL_Q > 0), its own WK1..WK" + weeks + " figures are used and PBS_SOURCE = SELF. If MTD_SL_Q = 0 (no sales this month — usually a new or dormant store), its REF_STORE's WK1..WK" + weeks + " figures are borrowed instead and PBS_SOURCE = REF_STORE."),
    n("This is the one branch that reaches back into a different store's row — implemented as a self-join of step 4's weekly totals, keyed on REF_STORE = STORE_NAME."),
  ]));

  steps.push(docStep("9", "Final PBS & REQ", [
    p(`MAX_SLQ = the largest of WK1..WK${weeks} (after the step 8 fallback). MAX_WEEK = the first week column that hit that max (WK1 checked first, matching the view's CASE chain).`),
    p(`SPARKY_PBS = round( max( MAX_SLQ ÷ 7 × ${mult}, 0 ) )  — the best week's daily sale rate, projected out ${mult} days.`),
    p("SPARKY_REQ = round( max( SPARKY_PBS − TTL_STK_Q, 0 ) )  — how much more stock is needed to cover that projection, never negative."),
    n("This SPARKY_REQ value is what Module 5's sparky_req join reads, and what ELIGIBLE_QTY's priority rule picks up for CAT2 = SPARKY rows."),
  ]));

  return steps;
}

// ============================================================
//  BARCODE_REQ rules — Python recompute of V_BARCODE_REQ_APPS_GRC_V2.
//  12 tunable constants (vs SPARKY's 3), grouped into "PBS bucket days" and
//  "MAX_GRID multipliers". The generated SQL below uses inline /*marker*/
//  comments after each constant so edits round-trip reliably regardless of
//  how the rest of the SQL gets reformatted.
// ============================================================
const BARCODE_VIEW_DEFAULTS = {
  size_bucket_days: 12, ready_bucket_multiplier: 4, inner_bucket_days: 72,
  lower_bucket_days: 12, default_bucket_days: 48, sl_pbs_multiplier: 30,
  grid_ready_fixed: 4, grid_summer_multiplier: 3, grid_regular_multiplier: 2,
  grid_bplus_addend: 3, grid_default_addend: 2, default_max_value: 2,
};

const BARCODE_FIELD_DEFS = [
  { key: "size_bucket_days", label: "Size CAT4 bucket (days)", group: "pbs",
    hint: "PBS bucket when CAT4 is a size code (26, 28, …, XXL, etc)." },
  { key: "ready_bucket_multiplier", label: "READY bucket multiplier", group: "pbs",
    hint: "PBS bucket = DESC4 × this, when DESC6 = READY." },
  { key: "inner_bucket_days", label: "INNER section bucket (days)", group: "pbs",
    hint: "PBS bucket when SECTION contains INNER." },
  { key: "lower_bucket_days", label: "Lower-body bucket (days)", group: "pbs",
    hint: "PBS bucket when SECTION = M_LOWER or DEPARTMENT is LW_L_JEANS / LW_L_TROUSER." },
  { key: "default_bucket_days", label: "Default bucket (days)", group: "pbs",
    hint: "PBS bucket for everything else." },
  { key: "sl_pbs_multiplier", label: "Sales-rate multiplier", group: "pbs",
    hint: "Used for SL_PBS and inside the PBS floor: last-4wk sales ÷ 7 × this." },
  { key: "grid_ready_fixed", label: "READY MAX_GRID (fixed)", group: "grid",
    hint: "MAX_GRID is fixed at this value when DESC6 = READY (ignores the article grid)." },
  { key: "grid_summer_multiplier", label: "A/A+ SUMMER multiplier", group: "grid",
    hint: "MAX_GRID = article-grid value × this, for A/A+ stores with ATTRIBUTE1 = SUMMER." },
  { key: "grid_regular_multiplier", label: "A/A+ REGULAR multiplier", group: "grid",
    hint: "MAX_GRID = article-grid value × this, for A/A+ stores with ATTRIBUTE1 = REGULAR." },
  { key: "grid_bplus_addend", label: "B+ addend", group: "grid",
    hint: "MAX_GRID = article-grid value + this, for B+ grade stores." },
  { key: "grid_default_addend", label: "Non-winter addend", group: "grid",
    hint: "MAX_GRID = article-grid value + this, for any other non-winter item." },
  { key: "default_max_value", label: "Article-grid fallback", group: "grid",
    hint: "Used whenever no article_grid row matches (department/article/display-type/grade miss)." },
];

async function renderBarcodeRulesView() {
  const cfg = await loadConfig(true);
  const body = document.getElementById("barcode-rules-body");
  const spec = cfg.barcode_rules || { enabled: false, ...BARCODE_VIEW_DEFAULTS };
  cfg.barcode_rules = spec;

  body.innerHTML = "";
  const flowStrip = renderRulesFlowStrip(cfg, "barcode_rules");
  if (flowStrip) body.appendChild(flowStrip);
  body.appendChild(h("h1", {}, "BARCODE_REQ rules"));
  body.appendChild(h("p", { className: "view-desc" },
    "Replaces the Oracle view CK_A2166.V_BARCODE_REQ_APPS_GRC_V2 with a Python recomputation. 4 new raw tables are fetched " +
    "(stock, allocation, last-4wk-sales, SKU-block) plus 4 tables already fetched elsewhere in Module 1 are reused as-is " +
    "(block/MC-listing/CAT6/article-grid filters). A SKU is eligible (FNL_LIST=Y) when its store is upcoming, or when it's " +
    "not SKU-blocked, not item-blocked, MC-listed, and CAT6-listed. BAR_REQ = eligible ? max(PBS − stock, 0) : 0."));

  const card = h("section", { className: "editor-card" });
  const subtitleEl = h("div", { className: "subtitle" },
    spec.enabled
      ? "ENABLED — Module 1 fetches the 4 new raw tables (reusing 4 more) and computes BAR_REQ in Python."
      : "DISABLED — Module 1 fetches barcode_req directly from the Oracle view (default, unverified path not yet exercised).");
  card.appendChild(h("div", { className: "editor-card-head" },
    h("div", {}, h("h3", {}, "Rules engine"), subtitleEl),
    saveButton(async () => { await saveConfig(cfg); }, card),
  ));
  card.appendChild(editorRow(
    "Enabled",
    "Off = fetch the Oracle view directly (current default). On = recompute from raw + reused tables in Python.",
    toggle(spec.enabled, (v) => {
      spec.enabled = v;
      subtitleEl.textContent = v
        ? "ENABLED — Module 1 fetches the 4 new raw tables (reusing 4 more) and computes BAR_REQ in Python."
        : "DISABLED — Module 1 fetches barcode_req directly from the Oracle view (default, unverified path not yet exercised).";
    })
  ));
  body.appendChild(card);

  // ---- Two-way sync scaffolding (shared by every field + the SQL preview) ----
  const flow = h("div", { className: "doc-flow" });
  const sqlBox = h("textarea", { className: "editor-input sql-preview", spellcheck: "false" });
  const fieldInputs = {};
  let sqlStatus;

  function refreshLogic() {
    flow.innerHTML = "";
    barcodeLogicSteps(spec).forEach((s) => flow.appendChild(s));
  }
  function refreshSql() { sqlBox.value = genBarcodeSql(spec); }
  function fieldsChanged() { refreshLogic(); refreshSql(); }
  function applySqlChanges() {
    const parsed = parseBarcodeSql(sqlBox.value);
    if (!parsed) {
      sqlStatus.textContent = "Couldn't find any recognized /*marker*/ constants in that SQL — no changes applied.";
      sqlStatus.style.color = "var(--danger)";
      return;
    }
    Object.assign(spec, parsed);
    Object.keys(fieldInputs).forEach((k) => { if (k in parsed) fieldInputs[k].value = spec[k]; });
    fieldsChanged();
    const n = Object.keys(parsed).length;
    sqlStatus.textContent = `Applied ${n} value${n > 1 ? "s" : ""} from SQL. Click Save above to persist.`;
    sqlStatus.style.color = "var(--primary)";
  }

  // ---- Grouped fixed-vs-editable fields ----
  function fieldGroup(title, groupKey) {
    const groupCard = h("section", { className: "editor-card" });
    groupCard.appendChild(h("h3", {}, title));
    BARCODE_FIELD_DEFS.filter((f) => f.group === groupKey).forEach((f) => {
      const input = h("input", { className: "editor-input", type: "number", step: "0.5",
        value: spec[f.key] ?? BARCODE_VIEW_DEFAULTS[f.key] });
      input.style.maxWidth = "120px";
      input.oninput = () => { spec[f.key] = parseFloat(input.value); if (Number.isNaN(spec[f.key])) spec[f.key] = BARCODE_VIEW_DEFAULTS[f.key]; fieldsChanged(); };
      fieldInputs[f.key] = input;
      groupCard.appendChild(fixedVsEditableRow(f.label, f.hint, BARCODE_VIEW_DEFAULTS[f.key], input));
    });
    return groupCard;
  }
  body.appendChild(fieldGroup("PBS bucket days", "pbs"));
  body.appendChild(fieldGroup("MAX_GRID multipliers", "grid"));

  // ---- Complete step-by-step logic ----
  body.appendChild(makeDocLogicH2());
  body.appendChild(h("p", { className: "view-desc" },
    "Every stage of CK_A2166.V_BARCODE_REQ_APPS_GRC_V2, mapped to how compute_barcode_req() runs it in Python. Updates live as you edit the fields above or the SQL below."));
  refreshLogic();
  body.appendChild(flow);

  // ---- Generated SQL, editable — edits sync back into the fields above ----
  body.appendChild(h("h2", { style: "margin-top:28px;" }, "Generated SQL — review & edit"));
  body.appendChild(h("p", { className: "view-desc" },
    "The real V_BARCODE_REQ_APPS_GRC_V2 SQL with your current settings substituted in, each tagged with an inline /*marker*/ comment " +
    "so edits round-trip reliably. Edit a number just before its marker and click \"Apply SQL changes\" to sync it back into the fields " +
    "(and the step-by-step logic) above — this does not run the SQL anywhere, it only edits these 12 settings."));
  const sqlCard = h("section", { className: "editor-card" });
  refreshSql();
  sqlBox.rows = 34;
  sqlBox.style.width = "100%";
  sqlStatus = h("div", { className: "editor-row-hint", style: "margin-top:8px;" });
  const applyBtn = h("button", { type: "button", className: "btn btn-outline btn-sm", style: "margin-top:8px;",
    onclick: applySqlChanges }, "Apply SQL changes");
  sqlCard.appendChild(sqlBox);
  sqlCard.appendChild(applyBtn);
  sqlCard.appendChild(sqlStatus);
  body.appendChild(sqlCard);
}

function barcodeLogicSteps(spec) {
  const s = { ...BARCODE_VIEW_DEFAULTS, ...spec };
  const p = (t) => h("p", { className: "doc-text" }, t);
  const n = (t) => h("p", { className: "doc-note" }, t);
  const steps = [];

  steps.push(docStep("1", "Stock feed + active stores (T_WMS_STK / T_STORE / T_BASE)", [
    p("barcode_stock_raw (← V_WH_STOCK, CAT='APPS' AND GRC_Q>0) gives the item-level stock feed. Cross-joined with every store that is ACTIVE or UPCOMING_STORE and has a real grade (STORE_GRADE ≠ '-')."),
  ]));

  steps.push(docStep("2", "Eligibility joins (T_SKU_HOLD / T_ITEM_HOLD / T_ST_MC_HOLD / T_CAT6_HOLD)", [
    p("Left-joins 4 hold/listing tables onto every stock × store row: barcode_sku_hold (← V_STORE_ICODE_BLOCK_LIST, per SKU+store), block_filter reused as the item-hold table (5-way OR match on CAT3/ARTICLE_NAME/CAT5/DESC2/DESC3 — first matching field wins), mc_listing_filter reused for MC_LISTING, and cat6_filter reused for CAT6_LIST."),
  ]));

  steps.push(docStep("3", "FNL_LIST eligibility", [
    p("Y if the store is UPCOMING_STORE (always allowed), OR if the SKU is NOT sku-blocked, NOT item-blocked, MC_LISTING='Y' AND CAT6_LIST='Y'. Otherwise N — and a blocked row's REQ is forced to 0 regardless of its PBS."),
  ]));

  steps.push(docStep("4", "Stock, article grid & last-4wk sales (T_MAIN)", [
    p("Left-joins barcode_alloc_raw (← V_ALLOCATION, per SKU+store) for TTL_STK_Q and friends (NVL to 0), article_grid reused for the article's MAX_VALUE (grade+article+display-type match, default " + s.default_max_value + " on a miss), and barcode_last_wk_sl (← V_LAST_4WK_SL_ST_ICODE) for LAST_WK_SL (default 0)."),
  ]));

  steps.push(docStep("5", "MAX_GRID — first match wins", [
    p(`DESC6='READY' → fixed at ${s.grid_ready_fixed}. ATTRIBUTE1='OCCASIONAL' → article-grid value as-is. A/A+ grade + SUMMER → grid × ${s.grid_summer_multiplier}. A/A+ grade + REGULAR → grid × ${s.grid_regular_multiplier}. B+ grade → grid + ${s.grid_bplus_addend} (both the view's winter/non-winter B+ branches collapse to this same addend). Any other non-winter item → grid + ${s.grid_default_addend}. Anything else → grid value unchanged.`),
  ]));

  steps.push(docStep("6", "SL_PBS & PBS bucket — first match wins", [
    p(`SL_PBS = round(LAST_WK_SL ÷ 7 × ${s.sl_pbs_multiplier}).`),
    p(`PBS bucket (days): CAT4 is a size code → ${s.size_bucket_days}. DESC6='READY' → DESC4 × ${s.ready_bucket_multiplier}. SECTION contains INNER → ${s.inner_bucket_days}. SECTION=M_LOWER or DEPARTMENT is LW_L_JEANS/LW_L_TROUSER → ${s.lower_bucket_days}. Else → ${s.default_bucket_days}.`),
    p(`PBS = round( min( bucket days, max( MAX_GRID × DESC4, LAST_WK_SL ÷ 7 × ${s.sl_pbs_multiplier} ) ) ).`),
  ]));

  steps.push(docStep("7", "Final REQ", [
    p("REQ = FNL_LIST='Y' ? max(PBS − TTL_STK_Q, 0) : 0."),
    n("This REQ value is what Module 5's barcode_req join reads as BAR_REQ, and it's one of the two always-fixed reqs in ELIGIBLE_QTY's min()."),
  ]));

  return steps;
}

// Generates a near-verbatim copy of V_BARCODE_REQ_APPS_GRC_V2 with all 12
// tunable constants substituted from `spec`, each tagged with an inline
// /*marker*/ comment right after its value for reliable round-trip parsing.
function genBarcodeSql(spec) {
  const s = { ...BARCODE_VIEW_DEFAULTS, ...spec };
  const m = (key) => `/*${key}*/`;
  return `-- Generated preview — mirrors CK_A2166.V_BARCODE_REQ_APPS_GRC_V2 with your
-- 12 settings substituted in, each tagged /*like_this*/ right after its value.
-- Editable: change a number just before its marker and click "Apply SQL
-- changes" to sync it back into the fields above (and the step-by-step
-- logic). Nothing here runs against Oracle — review/edit surface only.

WITH T_WMS_STK AS (
  SELECT ICODE, ATTRIBUTE1, CAT, DIVISION, SECTION, DEPARTMENT, DISPLAY_TYPE, ARTICLE_NAME, MRP,
         CAT2, CAT4, CAT6, CAT3, CAT5, CAT1, DESC1, DESC2, DESC3, DESC5, DESC6,
         SEASON, CONCEPT, COLOR, DESC4, GRC_Q
  FROM CK_A2166.V_WH_STOCK WHERE CAT = 'APPS' AND GRC_Q > 0
)
,T_STORE AS (
  SELECT STORE_NAME, STORE_GRADE, STATE, DISTRICT, STORE_STATUS
  FROM MISRETAIL.T_STORE_OPENING_DATE
  WHERE STORE_STATUS IN ('ACTIVE','UPCOMING_STORE') AND STORE_GRADE <> '-'
)
,T_BASE AS ( SELECT * FROM T_WMS_STK CROSS JOIN T_STORE )
,T_SKU_HOLD AS ( SELECT STORE, ICODE, ST_SKU_LIST FROM CK_A2166.V_STORE_ICODE_BLOCK_LIST )
,T_ITEM_HOLD AS ( SELECT DISTINCT ST_NM, DEPARTMENT, HOLD_ITEM, HOLD_FIELDS, HOLD_KEYS, HOLD_LIST
  FROM REPORT.T_STORE_ITEM_BLOCK_LIST )
,T_ST_MC_HOLD AS ( SELECT STORE_NAME, DEPARTMENT, MC_LISTING FROM MISRETAIL.T_STORE_MC_LISTING )
,T_CAT6_HOLD AS ( SELECT CAT6, STORE_NAME, CAT6_LIST FROM CK_A2166.V_CAT6_LIST )
,T_BASE_LIST AS (
  SELECT A.*, NVL(B.ST_SKU_LIST,'Y') LIST, NVL(C.HOLD_LIST,'Y') IMV_LIST, D.MC_LISTING, E.CAT6_LIST,
      CASE WHEN STORE_STATUS ='UPCOMING_STORE' THEN 'Y'
      WHEN B.ST_SKU_LIST IS NULL AND C.HOLD_LIST IS NULL AND D.MC_LISTING='Y' AND E.CAT6_LIST='Y'
           THEN 'Y' ELSE 'N' END AS FNL_LIST
  FROM T_BASE A
  LEFT JOIN T_SKU_HOLD B ON A.ICODE=B.ICODE AND A.STORE_NAME=B.STORE
  LEFT JOIN T_ITEM_HOLD C ON A.STORE_NAME=C.ST_NM AND A.DEPARTMENT=C.DEPARTMENT
    AND ( (C.HOLD_FIELDS='DEPARTMENT,CAT3' AND A.CAT3 = C.HOLD_KEYS)
       OR (C.HOLD_FIELDS='DEPARTMENT,ARTICLE_NAME' AND A.ARTICLE_NAME = C.HOLD_KEYS)
       OR (C.HOLD_FIELDS='DEPARTMENT,CAT5' AND A.CAT5 = C.HOLD_KEYS)
       OR (C.HOLD_FIELDS='DEPARTMENT,DESC2' AND A.DESC2 = C.HOLD_KEYS)
       OR (C.HOLD_FIELDS='DEPARTMENT,DESC3' AND A.DESC3 = C.HOLD_KEYS) )
  LEFT JOIN T_ST_MC_HOLD D ON A.STORE_NAME=D.STORE_NAME AND A.DEPARTMENT=D.DEPARTMENT
  LEFT JOIN T_CAT6_HOLD E ON A.STORE_NAME=E.STORE_NAME AND A.CAT6=E.CAT6
)
,T_GRID AS ( SELECT DEPARTMENT, ARTICLE_NAME, DISPLAY_TYPE, GRADE, MAX_VALUE FROM REPORT.T_ARTICLE_GRID_LXMI )
,T_LAST_WK_SL AS ( SELECT STORE_NAME, BARCODE, MAX_SLQ MAX_WK FROM CK_A2166.V_LAST_4WK_SL_ST_ICODE )
,T_MAIN AS (
  SELECT A.*,
      NVL(B.STK_Q,0) AS STK_Q, NVL(B.INTR_Q,0) AS INTR_Q, NVL(B.PRD_Q,0) AS PRD_Q, NVL(B.TO_Q,0) AS TO_Q,
      NVL(B.TD_TO_Q,0) AS TD_TO_Q, NVL(B.TTL_STK_Q,0) AS TTL_STK_Q,
      NVL(B.LM_SL_Q,0) AS LM_SL_Q, NVL(B.MTD_SL_Q,0) AS MTD_SL_Q,
      NVL(D.MAX_WK,0) AS LAST_WK_SL, NVL(G.MAX_VALUE,${s.default_max_value}${m("default_max_value")}) ART_GRID,
      CASE
          WHEN A.DESC6 = 'READY' THEN ${s.grid_ready_fixed}${m("grid_ready_fixed")}
          WHEN A.ATTRIBUTE1 = 'OCCASIONAL' THEN NVL(G.MAX_VALUE,${s.default_max_value})
          WHEN A.STORE_GRADE IN ('A+', 'A') AND A.ATTRIBUTE1 = 'SUMMER'  THEN NVL(G.MAX_VALUE,${s.default_max_value}) * ${s.grid_summer_multiplier}${m("grid_summer_multiplier")}
          WHEN A.STORE_GRADE IN ('A+', 'A') AND A.ATTRIBUTE1 = 'REGULAR' THEN NVL(G.MAX_VALUE,${s.default_max_value}) * ${s.grid_regular_multiplier}${m("grid_regular_multiplier")}
          WHEN A.STORE_GRADE IN ('B+') AND A.ATTRIBUTE1 NOT LIKE '%WINTER%' THEN NVL(G.MAX_VALUE,${s.default_max_value}) + ${s.grid_bplus_addend}${m("grid_bplus_addend")}
          WHEN A.STORE_GRADE IN ('B+') THEN NVL(G.MAX_VALUE,${s.default_max_value}) + ${s.grid_bplus_addend}
          WHEN A.ATTRIBUTE1 NOT LIKE '%WINTER%' THEN NVL(G.MAX_VALUE,${s.default_max_value}) + ${s.grid_default_addend}${m("grid_default_addend")}
          ELSE NVL(G.MAX_VALUE,${s.default_max_value})
      END AS MAX_GRID
  FROM T_BASE_LIST A
  LEFT JOIN CK_A2166.V_ALLOCATION B ON A.STORE_NAME = B.STORE_NAME AND A.ICODE = B.BARCODE
  LEFT JOIN T_GRID G ON A.STORE_GRADE = G.GRADE AND A.ARTICLE_NAME = G.ARTICLE_NAME AND A.DISPLAY_TYPE = G.DISPLAY_TYPE
  LEFT JOIN T_LAST_WK_SL D ON A.STORE_NAME = D.STORE_NAME AND A.ICODE = D.BARCODE
)
,T_BARCODE_PBS AS (
  SELECT M.*, TO_NUMBER(TO_CHAR(SYSDATE - 1, 'DD')) AS MTD_SL_DAYS,
      ROUND(M.LAST_WK_SL / 7 * ${s.sl_pbs_multiplier}${m("sl_pbs_multiplier")}, 0) AS SL_PBS,
      ROUND(LEAST(
          CASE WHEN CAT4 IN ('26','28','30','32','34','36','38','40','42','80','85','90','95','100','2XL','3XL','4XL','5XL','L','M','S','XL','XS','XXL')
                    THEN ${s.size_bucket_days}${m("size_bucket_days")}
               WHEN DESC6 = 'READY' THEN TO_NUMBER(DESC4)*${s.ready_bucket_multiplier}${m("ready_bucket_multiplier")}
               WHEN SECTION LIKE '%INNER%' THEN ${s.inner_bucket_days}${m("inner_bucket_days")}
               WHEN (SECTION LIKE 'M_LOWER' OR DEPARTMENT IN ('LW_L_JEANS', 'LW_L_TROUSER')) THEN ${s.lower_bucket_days}${m("lower_bucket_days")}
               ELSE ${s.default_bucket_days}${m("default_bucket_days")} END,
          GREATEST(MAX_GRID * DESC4, LAST_WK_SL/7 * ${s.sl_pbs_multiplier})
      ), 0) AS PBS
  FROM T_MAIN M
)
SELECT ICODE, STORE_NAME, FNL_LIST, TTL_STK_Q, LAST_WK_SL, MAX_GRID, SL_PBS, PBS,
    CASE WHEN FNL_LIST = 'Y' THEN GREATEST(PBS - TTL_STK_Q, 0) ELSE 0 END AS REQ
FROM T_BARCODE_PBS;
`;
}

// Parses all 12 tunable constants back out of an edited SQL block using the
// /*marker*/ comments — 100% reliable regardless of surrounding reformatting,
// unlike bare-keyword matching (which the SPARKY view uses, since it only has
// 3 constants each with a naturally distinctive SQL pattern).
function parseBarcodeSql(text) {
  const out = {};
  BARCODE_FIELD_DEFS.forEach((f) => {
    // No leading "-?": none of these constants are ever meant to be negative,
    // and an optional minus here would wrongly swallow an unrelated literal
    // minus sign that happens to sit right before the marker in the SQL
    // (e.g. ADD_MONTHS(..., -2/*nso_months*/) — the "-" belongs to ADD_MONTHS,
    // not to the value 2).
    const re = new RegExp("([\\d.]+)\\s*/\\*" + f.key + "\\*/");
    const match = text.match(re);
    if (match) out[f.key] = parseFloat(match[1]);
  });
  return Object.keys(out).length ? out : null;
}

// ============================================================
//  MC_REQ rules — Python recompute of V_MC_REQ_APPS_2. The most intricate of
//  the 3 replicated views: a 6-month projection weighted by MC_STR days, an
//  achievement-ratio clamp with date-conditional branches, and a 4-branch
//  FNL_PBS CASE with an MDQ cap. 9 tunable constants, grouped the same way
//  as BARCODE_REQ (fixed-vs-editable + step-by-step + editable/synced SQL).
// ============================================================
const MC_VIEW_DEFAULTS = {
  pbs_fill_threshold: 0.85, achv_floor_pbs_fill: 0.7, achv_floor_default: 1.0,
  achv_cap_a_grade: 1.25, achv_cap_other: 1.50, nso_months: 2,
  bucket_days: 30, new_store_days: 60, mdq_cap_multiplier: 2,
};

const MC_FIELD_DEFS = [
  { key: "pbs_fill_threshold", label: "High-fill threshold", group: "achv",
    hint: "PBS_FILL (stock ÷ PBS) above this switches the achievement clamp to the high-fill branch." },
  { key: "achv_floor_pbs_fill", label: "High-fill achv floor", group: "achv",
    hint: "Achievement ratio floor used when PBS_FILL is above the threshold." },
  { key: "achv_floor_default", label: "Steady-state achv floor", group: "achv",
    hint: "Achievement ratio floor used otherwise (steady-state)." },
  { key: "achv_cap_a_grade", label: "A/A+ grade ceiling", group: "achv",
    hint: "Achievement ratio ceiling for A/A+ grade stores (also used for a recently-opened store under the high-fill branch)." },
  { key: "achv_cap_other", label: "Other grade ceiling", group: "achv",
    hint: "Achievement ratio ceiling for every other store grade." },
  { key: "nso_months", label: "New-store-opening window (months)", group: "achv",
    hint: "A store opened within this many months of the current month's start gets the A/A+ ceiling regardless of grade — high-fill branch only." },
  { key: "bucket_days", label: "Projection month length (days)", group: "projection",
    hint: "Width of each of the 6 monthly projection buckets (PROJ_1..PROJ_6) and the spacing between their MC_STR offsets." },
  { key: "new_store_days", label: "New-store threshold (days)", group: "projection",
    hint: "FNL_PBS uses the new-store branch when days since opening is below this." },
  { key: "mdq_cap_multiplier", label: "MDQ cap multiplier", group: "projection",
    hint: "Steady-state FNL_PBS is capped at MDQ × this, when MDQ > 0." },
];

async function renderMcRulesView() {
  const cfg = await loadConfig(true);
  const body = document.getElementById("mc-rules-body");
  const spec = cfg.mc_rules || { enabled: false, ...MC_VIEW_DEFAULTS };
  cfg.mc_rules = spec;

  body.innerHTML = "";
  const flowStrip = renderRulesFlowStrip(cfg, "mc_rules");
  if (flowStrip) body.appendChild(flowStrip);
  body.appendChild(h("h1", {}, "MC_REQ rules"));
  body.appendChild(h("p", { className: "view-desc" },
    "Replaces the Oracle view CK_A2166.V_MC_REQ_APPS_2 with a Python recomputation. 7 new raw tables are fetched " +
    "(MC allocation, week structure, peak-summer overrides, sales targets, last-4wk sales, MDQ, surge factors). " +
    "The achievement ratio only affects the first month's projection; FNL_PBS then picks one of 4 branches " +
    "(peak-summer / zero-recent-sales / new-store / steady-state with an MDQ cap). REQ = max(FNL_PBS − stock, 0)."));

  const card = h("section", { className: "editor-card" });
  const subtitleEl = h("div", { className: "subtitle" },
    spec.enabled
      ? "ENABLED — Module 1 fetches the 7 new raw tables and computes MC_REQ in Python."
      : "DISABLED — Module 1 fetches mc_req directly from the Oracle view (default, unverified path not yet exercised).");
  card.appendChild(h("div", { className: "editor-card-head" },
    h("div", {}, h("h3", {}, "Rules engine"), subtitleEl),
    saveButton(async () => { await saveConfig(cfg); }, card),
  ));
  card.appendChild(editorRow(
    "Enabled",
    "Off = fetch the Oracle view directly (current default). On = recompute from raw tables in Python.",
    toggle(spec.enabled, (v) => {
      spec.enabled = v;
      subtitleEl.textContent = v
        ? "ENABLED — Module 1 fetches the 7 new raw tables and computes MC_REQ in Python."
        : "DISABLED — Module 1 fetches mc_req directly from the Oracle view (default, unverified path not yet exercised).";
    })
  ));
  body.appendChild(card);

  const flow = h("div", { className: "doc-flow" });
  const sqlBox = h("textarea", { className: "editor-input sql-preview", spellcheck: "false" });
  const fieldInputs = {};
  let sqlStatus;

  function refreshLogic() {
    flow.innerHTML = "";
    mcLogicSteps(spec).forEach((s) => flow.appendChild(s));
  }
  function refreshSql() { sqlBox.value = genMcSql(spec); }
  function fieldsChanged() { refreshLogic(); refreshSql(); }
  function applySqlChanges() {
    const parsed = parseMcSql(sqlBox.value);
    if (!parsed) {
      sqlStatus.textContent = "Couldn't find any recognized /*marker*/ constants in that SQL — no changes applied.";
      sqlStatus.style.color = "var(--danger)";
      return;
    }
    Object.assign(spec, parsed);
    Object.keys(fieldInputs).forEach((k) => { if (k in parsed) fieldInputs[k].value = spec[k]; });
    fieldsChanged();
    const n = Object.keys(parsed).length;
    sqlStatus.textContent = `Applied ${n} value${n > 1 ? "s" : ""} from SQL. Click Save above to persist.`;
    sqlStatus.style.color = "var(--primary)";
  }

  function fieldGroup(title, groupKey) {
    const groupCard = h("section", { className: "editor-card" });
    groupCard.appendChild(h("h3", {}, title));
    MC_FIELD_DEFS.filter((f) => f.group === groupKey).forEach((f) => {
      const input = h("input", { className: "editor-input", type: "number", step: "0.05",
        value: spec[f.key] ?? MC_VIEW_DEFAULTS[f.key] });
      input.style.maxWidth = "120px";
      input.oninput = () => { spec[f.key] = parseFloat(input.value); if (Number.isNaN(spec[f.key])) spec[f.key] = MC_VIEW_DEFAULTS[f.key]; fieldsChanged(); };
      fieldInputs[f.key] = input;
      groupCard.appendChild(fixedVsEditableRow(f.label, f.hint, MC_VIEW_DEFAULTS[f.key], input));
    });
    return groupCard;
  }
  body.appendChild(fieldGroup("Achievement ratio", "achv"));
  body.appendChild(fieldGroup("Projection & new-store", "projection"));

  body.appendChild(makeDocLogicH2());
  body.appendChild(h("p", { className: "view-desc" },
    "Every stage of CK_A2166.V_MC_REQ_APPS_2, mapped to how compute_mc_req() runs it in Python. Updates live as you edit the fields above or the SQL below."));
  refreshLogic();
  body.appendChild(flow);

  body.appendChild(h("h2", { style: "margin-top:28px;" }, "Generated SQL — review & edit"));
  body.appendChild(h("p", { className: "view-desc" },
    "The real V_MC_REQ_APPS_2 SQL with your current settings substituted in, each tagged with an inline /*marker*/ comment " +
    "so edits round-trip reliably. Edit a number just before its marker and click \"Apply SQL changes\" to sync it back into the fields " +
    "(and the step-by-step logic) above — this does not run the SQL anywhere, it only edits these 9 settings."));
  const sqlCard = h("section", { className: "editor-card" });
  refreshSql();
  sqlBox.rows = 34;
  sqlBox.style.width = "100%";
  sqlStatus = h("div", { className: "editor-row-hint", style: "margin-top:8px;" });
  const applyBtn = h("button", { type: "button", className: "btn btn-outline btn-sm", style: "margin-top:8px;",
    onclick: applySqlChanges }, "Apply SQL changes");
  sqlCard.appendChild(sqlBox);
  sqlCard.appendChild(applyBtn);
  sqlCard.appendChild(sqlStatus);
  body.appendChild(sqlCard);
}

function mcLogicSteps(spec) {
  const s = { ...MC_VIEW_DEFAULTS, ...spec };
  const p = (t) => h("p", { className: "doc-text" }, t);
  const n = (t) => h("p", { className: "doc-note" }, t);
  const steps = [];

  steps.push(docStep("1", "Base allocation + store lookups (T_BASE)", [
    p("mc_alloc_raw (← V_MC_ALLOCATION, pre-filtered to DIVISION IN MENS/LADIES/KIDS) gives PROJ_1..PROJ_6, MC_STR, PBS and stock per store × department × display-type. Left-joined to store_master for OPENING_DATE, STORE_GRADE and DISTRICT (used as ZONE below)."),
  ]));

  steps.push(docStep("2", "Peak-summer override, surge factor, sales target flag", [
    p("mc_peak_summer (← t_peak_summer_mc) is collapsed to one ATTRIBUTE1 per DEPARTMENT — any department with a PEAK_SUMMER row anywhere wins; otherwise the department's plain max ATTRIBUTE1 is kept. A match overrides V_MC_ALLOCATION's own ATTRIBUTE1; a miss keeps it as-is."),
    p("mc_v3_surge (← T_V3_SURGE) gives a per store/department/display-type surge multiplier (default 1 on a miss). mc_sl_tgt (← v_sl_tgt_mc) only matters as a match flag — the view hardcodes ACHV_PER=1 for any matched row, 0 otherwise."),
  ]));

  steps.push(docStep("3", "Recent sales & MDQ (T_4WK_SL / T_MDQ / T_WK_STR)", [
    p("mc_last_4wk_sl (← V_LAST_4WK_SL_ST_MC) gives SL_7D_Q = max(WK1, WK2, WK3). mc_mdq (← V_MDQ_STR) gives the minimum-display-quantity cap. mc_wk_str (← T_WEEK_STR) gives MIN_WK_STR/MAX_WK_STR, matched on (ATTRIBUTE1, ZONE=DISTRICT, STORE_GRADE)."),
  ]));

  steps.push(docStep("4", "Achievement multiplier — applies ONLY to the 1st projection month", [
    p("Opening date null/epoch, OR ATTRIBUTE1 contains WINTER → multiplier = 1 (no clamp)."),
    p(`Otherwise, if PBS_FILL (stock ÷ PBS) > ${s.pbs_fill_threshold}: multiplier = min(max(ACHV_PER, ${s.achv_floor_pbs_fill}), ceiling), where ceiling = ${s.achv_cap_a_grade} if the store is A/A+ grade OR opened within ${s.nso_months} month(s) of this month's start, else ${s.achv_cap_other}.`),
    p(`Otherwise (steady-state): multiplier = min(max(ACHV_PER, ${s.achv_floor_default}), ${s.achv_cap_a_grade} if A/A+ grade else ${s.achv_cap_other}).`),
    n("PROJ_2..PROJ_6 are surge-adjusted only — this achievement clamp never touches them, just PROJ_1."),
  ]));

  steps.push(docStep("5", "PBS_ACHV — the 6-month weighted projection", [
    p(`Each month's bucket weight = min(max(MC_STR − offset, 0), ${s.bucket_days}), with offsets 0, ${s.bucket_days}, ${s.bucket_days*2}, ${s.bucket_days*3}, ${s.bucket_days*4}, ${s.bucket_days*5} for PROJ_1..PROJ_6 respectively — how many days of that month fall inside the store's current MC_STR cycle.`),
    p(`PBS_ACHV = round( (PROJ_1×surge×achv_multiplier×bucket(0) + PROJ_2×surge×bucket(${s.bucket_days}) + … + PROJ_6×surge×bucket(${s.bucket_days*5})) ÷ ${s.bucket_days} ).`),
  ]));

  steps.push(docStep("6", "FNL_PBS — first match wins", [
    p("ATTRIBUTE1 = PEAK_SUMMER → max(PBS, PBS_ACHV)."),
    p("SL_7D_Q = 0 (no sales in the last 7 days) → PBS as-is."),
    p(`Opened less than ${s.new_store_days} days ago → max(PBS_ACHV, SL_7D_Q ÷ 7 × MIN_WK_STR).`),
    p(`Otherwise (steady-state) → max(min(SL_7D_Q÷7×MIN_WK_STR, SL_7D_Q÷7×MAX_WK_STR), PBS_ACHV), capped at MDQ × ${s.mdq_cap_multiplier} when MDQ > 0.`),
  ]));

  steps.push(docStep("7", "Final REQ & FILL_RATE", [
    p("REQ = max(FNL_PBS − ADJ_TTL_STK_Q, 0)."),
    p("FILL_RATE = ADJ_TTL_STK_Q ÷ FNL_PBS, rounded to 2dp — 0 when FNL_PBS = 0."),
    n("This REQ is what Module 5's mc_req join reads as MC_REQ (a fixed req in ELIGIBLE_QTY's min()); FILL_RATE is carried through as an extra column on the same join."),
  ]));

  return steps;
}

// Generates a near-verbatim copy of V_MC_REQ_APPS_2 with all 9 tunable
// constants substituted from `spec`, each tagged with an inline /*marker*/
// comment (same technique as BARCODE_REQ's generator) for reliable parsing.
function genMcSql(spec) {
  const s = { ...MC_VIEW_DEFAULTS, ...spec };
  return `-- Generated preview — mirrors CK_A2166.V_MC_REQ_APPS_2 with your 9
-- settings substituted in, each tagged /*like_this*/ right after its value.
-- Editable: change a number just before its marker and click "Apply SQL
-- changes" to sync it back into the fields above (and the step-by-step
-- logic). Nothing here runs against Oracle — review/edit surface only.
-- NOTE: cosmetic-only output columns (FRESH_TTL_STK_Q, SS_AW25_CONSIDER,
-- TOP_MC_FILTER, USE_ACH, FILL_RATE_RANK/BUCKET) are omitted — REQ and
-- FILL_RATE don't depend on them.

WITH T_BASE AS ( SELECT B.STORE_GRADE, A.SHRTNAME, B.DISTRICT, A.ATTRIBUTE1, A.DIVISION, A.DEPARTMENT,
    A.DISPLAYTPE, PROJ_1, PROJ_2, PROJ_3, PROJ_4, PROJ_5, PROJ_6, MC_STR, PBS, ADJ_TTL_STK_Q, B.OPENING_DATE
  FROM V_MC_ALLOCATION A
  LEFT JOIN MISRETAIL.T_STORE_OPENING_DATE B ON A.SHRTNAME = B.STORE_NAME
  WHERE DIVISION IN ('MENS','LADIES','KIDS')
)
,T_WK_STR AS ( SELECT ATTRIBUTE1, ZONE, STORE_GRADE, MIN_WK_STR, MAX_WK_STR FROM REPORT.T_WEEK_STR )
,T_PEAK_SUMMER AS ( SELECT DEPARTMENT, MAX(CASE WHEN ATTRIBUTE1 = 'PEAK_SUMMER' THEN 'PEAK_SUMMER' ELSE ATTRIBUTE1 END) AS ATTRIBUTE1
  FROM REPORT.t_peak_summer_mc GROUP BY DEPARTMENT )
,T_AOP_TGT AS ( SELECT STORE_NAME, DEPARTMENT, DISPLAY_TYPE, 1 ACHV_PER FROM CK_A2166.v_sl_tgt_mc )
,T_4WK_SL AS ( SELECT STORE_NAME, DEPARTMENT, DISPLAY_TYPE, WK1, WK2, WK3 FROM CK_A2166.V_LAST_4WK_SL_ST_MC )
,T_MDQ AS ( SELECT STORE_NAME, DEPARTMENT, DISPLAY_TYPE, MDQ FROM CK_A2166.V_MDQ_STR )
,T_MC_BASE AS ( SELECT A.SHRTNAME STORE_NAME, A.STORE_GRADE, A.DISTRICT ZONE, H.ATTRIBUTE1, A.DEPARTMENT,
    A.DISPLAYTPE DISPLAY_TYPE, A.MC_STR, A.PBS, A.OPENING_DATE,
    NVL(A.PROJ_1 * NVL(B.V3_SURGE,1),0) PROJ_1_SURGE, NVL(A.PROJ_2 * NVL(B.V3_SURGE,1),0) PROJ_2_SURGE,
    NVL(A.PROJ_3 * NVL(B.V3_SURGE,1),0) PROJ_3_SURGE, NVL(A.PROJ_4 * NVL(B.V3_SURGE,1),0) PROJ_4_SURGE,
    NVL(A.PROJ_5 * NVL(B.V3_SURGE,1),0) PROJ_5_SURGE, NVL(A.PROJ_6 * NVL(B.V3_SURGE,1),0) PROJ_6_SURGE,
    CASE WHEN PBS = 0 THEN 0 ELSE NVL(A.ADJ_TTL_STK_Q / A.PBS, 0) END AS PBS_FILL,
    ROUND( (NVL((NVL(A.PROJ_1 * NVL(B.V3_SURGE,1),0) * CASE
        WHEN A.OPENING_DATE IS NULL OR A.OPENING_DATE = DATE '2000-01-01' THEN 1
        WHEN H.ATTRIBUTE1 LIKE '%WINTER%' THEN 1
        WHEN (CASE WHEN PBS = 0 THEN 0 ELSE NVL(A.ADJ_TTL_STK_Q / A.PBS, 0) END) > ${s.pbs_fill_threshold}${"/*pbs_fill_threshold*/"} THEN
          LEAST(GREATEST(ACHV_PER, ${s.achv_floor_pbs_fill}${"/*achv_floor_pbs_fill*/"}),
            (CASE WHEN OPENING_DATE >= ADD_MONTHS(TRUNC(SYSDATE,'MM'), -${s.nso_months}${"/*nso_months*/"}) OR A.STORE_GRADE IN ('A','A+')
                  THEN ${s.achv_cap_a_grade}${"/*achv_cap_a_grade*/"} ELSE ${s.achv_cap_other}${"/*achv_cap_other*/"} END))
        ELSE LEAST(GREATEST(ACHV_PER, ${s.achv_floor_default}${"/*achv_floor_default*/"}),
            (CASE WHEN A.STORE_GRADE IN ('A','A+') THEN ${s.achv_cap_a_grade} ELSE ${s.achv_cap_other} END))
        END), 0) * LEAST(GREATEST(A.MC_STR - 0, 0), ${s.bucket_days}${"/*bucket_days*/"})
      + NVL(A.PROJ_2 * NVL(B.V3_SURGE,1),0) * LEAST(GREATEST(A.MC_STR - ${s.bucket_days}, 0), ${s.bucket_days})
      + NVL(A.PROJ_3 * NVL(B.V3_SURGE,1),0) * LEAST(GREATEST(A.MC_STR - ${s.bucket_days*2}, 0), ${s.bucket_days})
      + NVL(A.PROJ_4 * NVL(B.V3_SURGE,1),0) * LEAST(GREATEST(A.MC_STR - ${s.bucket_days*3}, 0), ${s.bucket_days})
      + NVL(A.PROJ_5 * NVL(B.V3_SURGE,1),0) * LEAST(GREATEST(A.MC_STR - ${s.bucket_days*4}, 0), ${s.bucket_days})
      + NVL(A.PROJ_6 * NVL(B.V3_SURGE,1),0) * LEAST(GREATEST(A.MC_STR - ${s.bucket_days*5}, 0), ${s.bucket_days})
    ) / ${s.bucket_days}, 0) AS PBS_ACHV,
    NVL(M.MDQ,0) MDQ,
    GREATEST(NVL(E.WK1,0), NVL(E.WK2,0), NVL(E.WK3,0)) AS SL_7D_Q,
    NVL(D.ACHV_PER,0) ACHV_PER,
    NVL(B.V3_SURGE,1) V3_SURGE, NVL(I.MIN_WK_STR,0) MIN_WK_STR, NVL(I.MAX_WK_STR,0) MAX_WK_STR
  FROM T_BASE A
  LEFT JOIN (SELECT DEPARTMENT, DISPLAY_TYPE, STORE_NAME, V3_SURGE FROM REPORT.T_V3_SURGE) B
    ON A.SHRTNAME = B.STORE_NAME AND A.DEPARTMENT = B.DEPARTMENT AND A.DISPLAYTPE = B.DISPLAY_TYPE
  LEFT JOIN T_AOP_TGT D ON A.SHRTNAME = D.STORE_NAME AND A.DEPARTMENT = D.DEPARTMENT AND A.DISPLAYTPE = D.DISPLAY_TYPE
  LEFT JOIN T_4WK_SL E ON A.SHRTNAME = E.STORE_NAME AND A.DEPARTMENT = E.DEPARTMENT AND A.DISPLAYTPE = E.DISPLAY_TYPE
  LEFT JOIN T_MDQ M ON A.SHRTNAME = M.STORE_NAME AND A.DEPARTMENT = M.DEPARTMENT AND A.DISPLAYTPE = M.DISPLAY_TYPE
  LEFT JOIN T_PEAK_SUMMER H ON A.DEPARTMENT = H.DEPARTMENT
  LEFT JOIN T_WK_STR I ON H.ATTRIBUTE1 = I.ATTRIBUTE1 AND A.DISTRICT = I.ZONE AND A.STORE_GRADE = I.STORE_GRADE
)
,T_BASE_4 AS ( SELECT A.*, CASE
    WHEN ATTRIBUTE1 = 'PEAK_SUMMER' THEN GREATEST(NVL(PBS,0), NVL(PBS_ACHV,0))
    WHEN SL_7D_Q = 0 THEN PBS
    WHEN TRUNC(SYSDATE) - TRUNC(OPENING_DATE) < ${s.new_store_days}${"/*new_store_days*/"}
      THEN GREATEST(PBS_ACHV, (NVL(SL_7D_Q,0) / 7) * MIN_WK_STR)
    ELSE CASE WHEN NVL(MDQ,0) = 0
      THEN GREATEST(LEAST((NVL(SL_7D_Q,0)/7)*MIN_WK_STR, (NVL(SL_7D_Q,0)/7)*MAX_WK_STR), NVL(PBS_ACHV,0))
      ELSE LEAST(GREATEST(LEAST((NVL(SL_7D_Q,0)/7)*MIN_WK_STR, (NVL(SL_7D_Q,0)/7)*MAX_WK_STR), NVL(PBS_ACHV,0)),
                 MDQ * ${s.mdq_cap_multiplier}${"/*mdq_cap_multiplier*/"})
    END END AS FNL_PBS
  FROM T_MC_BASE A
)
SELECT STORE_NAME, DEPARTMENT, DISPLAY_TYPE, MC_STR, PBS, PBS_FILL, PBS_ACHV, SL_7D_Q, MDQ, FNL_PBS,
    GREATEST(NVL(FNL_PBS,0) - NVL(ADJ_TTL_STK_Q,0), 0) AS REQ,
    ROUND(NVL(ADJ_TTL_STK_Q / NULLIF(FNL_PBS,0), 0), 2) AS FILL_RATE
FROM T_BASE_4;
`;
}

// Parses all 9 tunable constants back out of an edited SQL block using the
// /*marker*/ comments — same reliable technique as BARCODE_REQ.
function parseMcSql(text) {
  const out = {};
  MC_FIELD_DEFS.forEach((f) => {
    // No leading "-?": none of these constants are ever meant to be negative,
    // and an optional minus here would wrongly swallow an unrelated literal
    // minus sign that happens to sit right before the marker in the SQL
    // (e.g. ADD_MONTHS(..., -2/*nso_months*/) — the "-" belongs to ADD_MONTHS,
    // not to the value 2).
    const re = new RegExp("([\\d.]+)\\s*/\\*" + f.key + "\\*/");
    const match = text.match(re);
    if (match) out[f.key] = parseFloat(match[1]);
  });
  return Object.keys(out).length ? out : null;
}

// ============================================================
//  OPTION_REQ rules — Python recompute of V_OPTION_REQ_APPS. Two chains
//  combine: a PO/GRC percentage-contribution chain (store-independent — see
//  compute_option_req's note on the view's own tautological join) and a
//  sales-plan PBS projection (same 6-bucket shape as MC_REQ, no achievement
//  clamp). Only one tunable constant (bucket_days) — season/site/store/grade
//  filters are fixed Python constants, same treatment as BARCODE_REQ's
//  size-CAT4 list, so this page is simpler than BARCODE/MC.
// ============================================================
const OPTION_VIEW_DEFAULTS = { bucket_days: 30 };

async function renderOptionRulesView() {
  const cfg = await loadConfig(true);
  const body = document.getElementById("option-rules-body");
  const spec = cfg.option_rules || { enabled: false, ...OPTION_VIEW_DEFAULTS };
  cfg.option_rules = spec;

  body.innerHTML = "";
  const flowStrip = renderRulesFlowStrip(cfg, "option_rules");
  if (flowStrip) body.appendChild(flowStrip);
  body.appendChild(h("h1", {}, "OPTION_REQ rules"));
  body.appendChild(h("p", { className: "view-desc" },
    "Replaces the Oracle view CK_A2166.V_OPTION_REQ_APPS with a Python recomputation. 7 new raw tables are fetched " +
    "(item-level allocation attrs, pending POs, warehouse receipts, item master, MC_STR source, last-year sales plan, stock/sales). " +
    "Two independent chains combine: a PO/GRC percentage-contribution per ALLOCATION_OPTION (store-independent — the real view's own join makes it so), " +
    "and a 6-month sales-plan PBS projection. OPTION_REQ = max(PBS × PO_PRCT − stock, 0)."));

  const card = h("section", { className: "editor-card" });
  const subtitleEl = h("div", { className: "subtitle" },
    spec.enabled
      ? "ENABLED — Module 1 fetches the 7 new raw tables and computes OPTION_REQ in Python."
      : "DISABLED — Module 1 fetches option_req directly from the Oracle view (default, unverified path not yet exercised).");
  card.appendChild(h("div", { className: "editor-card-head" },
    h("div", {}, h("h3", {}, "Rules engine"), subtitleEl),
    saveButton(async () => { await saveConfig(cfg); }, card),
  ));
  card.appendChild(editorRow(
    "Enabled",
    "Off = fetch the Oracle view directly (current default). On = recompute from raw tables in Python.",
    toggle(spec.enabled, (v) => {
      spec.enabled = v;
      subtitleEl.textContent = v
        ? "ENABLED — Module 1 fetches the 7 new raw tables and computes OPTION_REQ in Python."
        : "DISABLED — Module 1 fetches option_req directly from the Oracle view (default, unverified path not yet exercised).";
    })
  ));

  const flow = h("div", { className: "doc-flow" });
  const sqlBox = h("textarea", { className: "editor-input sql-preview", spellcheck: "false" });
  let sqlStatus;

  function refreshLogic() {
    flow.innerHTML = "";
    optionLogicSteps(spec).forEach((s) => flow.appendChild(s));
  }
  function refreshSql() { sqlBox.value = genOptionSql(spec); }
  function fieldsChanged() { refreshLogic(); refreshSql(); }
  function applySqlChanges() {
    const parsed = parseOptionSql(sqlBox.value);
    if (!parsed) {
      sqlStatus.textContent = "Couldn't find the /*bucket_days*/ marker in that SQL — no changes applied.";
      sqlStatus.style.color = "var(--danger)";
      return;
    }
    Object.assign(spec, parsed);
    bucketInput.value = spec.bucket_days;
    fieldsChanged();
    sqlStatus.textContent = `Applied bucket_days=${spec.bucket_days}. Click Save above to persist.`;
    sqlStatus.style.color = "var(--primary)";
  }

  const bucketInput = h("input", { className: "editor-input", type: "number", min: "1",
    value: spec.bucket_days ?? 30 });
  bucketInput.style.maxWidth = "120px";
  bucketInput.oninput = () => { spec.bucket_days = parseFloat(bucketInput.value) || 30; fieldsChanged(); };
  card.appendChild(fixedVsEditableRow(
    "Projection month length (days)",
    "Width of each of the 6 monthly sales-plan buckets, and the spacing between their MC_STR offsets — same shape as MC_REQ's bucket.",
    OPTION_VIEW_DEFAULTS.bucket_days, bucketInput));
  body.appendChild(card);

  body.appendChild(makeDocLogicH2());
  body.appendChild(h("p", { className: "view-desc" },
    "Every stage of CK_A2166.V_OPTION_REQ_APPS, mapped to how compute_option_req() runs it in Python. Updates live as you edit the field above or the SQL below."));
  refreshLogic();
  body.appendChild(flow);

  body.appendChild(h("h2", { style: "margin-top:28px;" }, "Generated SQL — review & edit"));
  body.appendChild(h("p", { className: "view-desc" },
    "The real V_OPTION_REQ_APPS SQL with your current setting substituted in, tagged with an inline /*bucket_days*/ comment " +
    "so an edit round-trips reliably. This does not run the SQL anywhere, it only edits that 1 setting."));
  const sqlCard = h("section", { className: "editor-card" });
  refreshSql();
  sqlBox.rows = 34;
  sqlBox.style.width = "100%";
  sqlStatus = h("div", { className: "editor-row-hint", style: "margin-top:8px;" });
  const applyBtn = h("button", { type: "button", className: "btn btn-outline btn-sm", style: "margin-top:8px;",
    onclick: applySqlChanges }, "Apply SQL changes");
  sqlCard.appendChild(sqlBox);
  sqlCard.appendChild(applyBtn);
  sqlCard.appendChild(sqlStatus);
  body.appendChild(sqlCard);
}

function optionLogicSteps(spec) {
  const s = { ...OPTION_VIEW_DEFAULTS, ...spec };
  const p = (t) => h("p", { className: "doc-text" }, t);
  const n = (t) => h("p", { className: "doc-note" }, t);
  const steps = [];

  steps.push(docStep("1", "Item-level allocation attrs (T_ALLOCATION_LVL / T_ITEM)", [
    p("option_alloc_level (← V_ALLOCATION_LEVEL) gives ICODE-level ATTRIBUTE1/DIVISION/SECTION/DISPLAY_TYPE/DEPARTMENT/MRP/SEASON plus the OPTION_LEVEL and ALLOCATION_OPTION grouping every ICODE belongs to."),
  ]));

  steps.push(docStep("2", "Pending POs + warehouse receipts, season-filtered (T_PPO_Q / T_GRC_Q / T_PO_GRC_Q)", [
    p("option_ppo_raw (← CUBE$ORDSTAT, PO_ANA cube) and option_grc_raw (← CUBE$PURCHASE at the warehouse site) are each summed per ICODE, restricted to SEASON in SS26/AW26/AW25, then combined into one PPO_GRC_QTY per ICODE."),
  ]));

  steps.push(docStep("3", "PO% contribution per option (T_MRP_PO_Q / T_OPTION_PO_Q / T_PO_CONTRI_OPTION_LVL)", [
    p("PPO_GRC_QTY is grouped to the MRP grain (the denominator — total pending PO+GRC for that display-type/department/MRP) and to the finer option grain (the numerator — this option's share). PO_PRCT = option qty ÷ MRP-grain qty."),
    n("The view's own join for this step reads \"A.STORE_NAME=B.STORE_NAME\" (B, not the PO_PRCT table) — already tautologically true from an earlier join — so PO_PRCT never actually varies by store. Replicated faithfully: every store gets the same PO_PRCT for a given option."),
  ]));

  steps.push(docStep("4", "Store & item universe (STORE_BASE / ITEM_GRAIN / STORE_ITEM_BASE)", [
    p("option_item_mv (← MISRETAIL.ITEM_MV, DIVISION IN MENS/LADIES/KIDS) derives DISPLAY_TYPE as TABLE/NON_TABLE from INVITEM_UDFSTRING06, then collapses to distinct (attribute/division/section/display/department/MRP) combos. Crossed with active/upcoming stores, excluding grade=CLS and stores AMB/LMN."),
  ]));

  steps.push(docStep("5", "Sales-plan PBS projection (SALES_PLAN_MRP / T_STR / T_PBS)", [
    p("option_ly_sales (← T_ALLOCATION_LY_SL_Q_NEW) is aggregated to the item/store grain across 6 half-month columns (MONTH_1, MONTH_1A, MONTH_2, MONTH_2A, MONTH_3, MONTH_3A → renamed M1..M6). option_mc_str (← T_AUTO_MC_STR_DEPT) supplies MC_STR per store/department/display_type."),
    p(`PBS = round( Σ Mᵢ × min(max(MC_STR − (i-1)×${s.bucket_days}, 0), ${s.bucket_days}) ÷ ${s.bucket_days} ) for i=1..6 — the same weighted-bucket shape as MC_REQ's PBS_ACHV, just without an achievement clamp on month 1.`),
  ]));

  steps.push(docStep("6", "Combine: OPTION_PBS (T_OPTION_PBS)", [
    p("Every (store × option) row from step 4 is joined to step 5's PBS (by store/display_type/department/MRP) and step 3's PO_PRCT (by MRP/display_type/department/option_level/allocation_option — store-independent, per step 3's note)."),
    p("OPTION_PBS = round(PBS × PO_PRCT)."),
  ]));

  steps.push(docStep("7", "Stock & final REQ (T_STK_ALLOC_OPTION / T_FNL_OPTION_REQ)", [
    p("option_alloc_all (← t_allocation_for_all_division) is joined to step 1's ICODE grouping (for DISPLAY_TYPE/OPTION_LEVEL/ALLOCATION_OPTION only — DIVISION/SECTION/DEPARTMENT/MRP/STORE_NAME come from option_alloc_all itself) and aggregated to the full option grain: TTL_STK_Q = ADJ_STK_Q+PACK_PEND_Q+TO_Q; TTL_STK_Q_ADJ = STK_Q+ADJ_IN_TRANSIT_Q+ADJ_PACK_PEND_Q+ADJ_TO_Q."),
    p("OPTION_REQ = max(OPTION_PBS − TTL_STK_Q_ADJ, 0)."),
    n("This OPTION_REQ is what Module 5's option_req join reads, matched on DISPLAY_TYPE/DEPARTMENT/STORE_NAME/MRP/ALLOCATION_OPTION."),
  ]));

  return steps;
}

// Generates a near-verbatim copy of V_OPTION_REQ_APPS with bucket_days
// substituted from `spec`, tagged with an inline /*marker*/ comment.
function genOptionSql(spec) {
  const s = { ...OPTION_VIEW_DEFAULTS, ...spec };
  return `-- Generated preview — mirrors CK_A2166.V_OPTION_REQ_APPS with your
-- setting substituted in, tagged /*bucket_days*/ right after its value.
-- Editable: change the number just before the marker and click "Apply SQL
-- changes" to sync it back into the field above (and the step-by-step
-- logic). Nothing here runs against Oracle — review/edit surface only.
-- NOTE: season filter (SS26/AW26/AW25), warehouse site alias, excluded
-- stores (AMB/LMN) and excluded grade (CLS) are fixed in compute_option_req()
-- — not editable from this page (same treatment as BARCODE_REQ's CAT4 list).

WITH T_ALLOCATION_LVL AS (SELECT * FROM CK_A2166.V_ALLOCATION_LEVEL)
,T_ITEM AS (SELECT ICODE, ATTRIBUTE1, DIVISION, SECTION, DISPLAY_TYPE, DEPARTMENT, MRP, SEASON,
    OPTION_LEVEL, ALLOCATION_OPTION FROM T_ALLOCATION_LVL)
,T_PPO_Q AS ( SELECT ICODE, SUM(O.PENDING_ON_AMENDED_QTY) AS PPO_Q, 0 AS GRC_Q
  FROM MISRETAIL.CUBE\$ORDSTAT O JOIN T_ITEM I ON O.BARCODE = I.ICODE
  WHERE O.CUBENAME = 'PO_ANA' AND O.PENDING_ON_AMENDED_QTY > 0 AND SEASON IN ('SS26','AW26','AW25')
  GROUP BY ICODE)
,T_GRC_Q AS ( SELECT ICODE, 0 AS PPO_Q, SUM(P.ENTRY_QTY) AS GRC_Q
  FROM MISRETAIL."CUBE\$PURCHASE" P JOIN T_ITEM I ON P.BARCODE = I.ICODE
  JOIN MISRETAIL.SITE_MASTER S ON S.SITECODE = P.SITECODE AND S.SITEALIAS IN ('CKSPL-WH-KHETAWAS','CKSPL-WH-FARUKHNAGAR')
  AND SEASON IN ('SS26','AW26','AW25') GROUP BY ICODE)
,T_PO_GRC_Q AS (SELECT 'WH' STORE_NAME, ICODE, SUM(PPO_Q) PPO_Q, SUM(GRC_Q) GRC_Q, SUM(PPO_Q+GRC_Q) PPO_GRC_QTY
  FROM (SELECT ICODE, PPO_Q, 0 GRC_Q FROM T_PPO_Q UNION ALL SELECT ICODE, 0 PPO_Q, GRC_Q FROM T_GRC_Q)
  GROUP BY ICODE)
,T_MRP_PO_Q AS (SELECT ATTRIBUTE1, DIVISION, SECTION, DISPLAY_TYPE, DEPARTMENT, MRP, STORE_NAME,
    SUM(PPO_GRC_QTY) MRP_PO_GRC_Q FROM T_PO_GRC_Q A LEFT JOIN T_ALLOCATION_LVL B ON A.ICODE=B.ICODE
  GROUP BY ATTRIBUTE1, DIVISION, SECTION, DISPLAY_TYPE, DEPARTMENT, MRP, STORE_NAME)
,T_OPTION_PO_Q AS (SELECT ATTRIBUTE1, DIVISION, SECTION, DISPLAY_TYPE, DEPARTMENT, MRP, OPTION_LEVEL,
    ALLOCATION_OPTION, STORE_NAME, SUM(PPO_GRC_QTY) PPO_GRC_QTY FROM T_PO_GRC_Q A LEFT JOIN T_ALLOCATION_LVL B ON A.ICODE=B.ICODE
  GROUP BY ATTRIBUTE1, DIVISION, SECTION, DISPLAY_TYPE, DEPARTMENT, MRP, OPTION_LEVEL, ALLOCATION_OPTION, STORE_NAME)
,T_PO_CONTRI_OPTION_LVL AS (SELECT A.*, ROUND(A.PPO_GRC_QTY/NULLIF(B.MRP_PO_GRC_Q,0),2) PO_PRCT
  FROM T_OPTION_PO_Q A LEFT JOIN T_MRP_PO_Q B ON A.DISPLAY_TYPE=B.DISPLAY_TYPE AND A.DEPARTMENT=B.DEPARTMENT
  AND A.MRP=B.MRP AND A.STORE_NAME=B.STORE_NAME)

,ITEM_BASE AS (SELECT ICODE, ATTRIBUTE1, DIVISION, SECTION,
    CASE WHEN INVITEM_UDFSTRING06='TABLE' THEN 'TABLE' ELSE 'NON_TABLE' END DISPLAY_TYPE, DEPARTMENT, MRP
  FROM MISRETAIL.ITEM_MV WHERE DIVISION IN ('MENS','LADIES','KIDS'))
,STORE_BASE AS (SELECT STORE_NAME, STORE_GRADE FROM MISRETAIL.T_STORE_OPENING_DATE
  WHERE STORE_STATUS IN ('ACTIVE','UPCOMING_STORE') AND STORE_GRADE <> 'CLS' AND STORE_NAME NOT IN ('AMB','LMN'))
,T_STR AS (SELECT STORE_NAME, DIVISION, DEPT DEPARTMENT, NEW_BGT_STR MC_STR, TABLE_TYPE DISPLAY_TYPE
  FROM MISRETAIL.T_AUTO_MC_STR_DEPT)
,SALES_PLAN_MRP AS (SELECT B.ATTRIBUTE1, B.DIVISION, B.SECTION, B.DISPLAY_TYPE, B.DEPARTMENT, B.MRP, A.STORE,
    ROUND(SUM(NVL(A.MONTH_1,0)),0) M1, ROUND(SUM(NVL(A.MONTH_1A,0)),0) M2,
    ROUND(SUM(NVL(A.MONTH_2,0)),0) M3, ROUND(SUM(NVL(A.MONTH_2A,0)),0) M4,
    ROUND(SUM(NVL(A.MONTH_3,0)),0) M5, ROUND(SUM(NVL(A.MONTH_3A,0)),0) M6
  FROM MISRETAIL.T_ALLOCATION_LY_SL_Q_NEW A JOIN ITEM_BASE B ON A.BARCODE = B.ICODE
  GROUP BY B.ATTRIBUTE1, B.DIVISION, B.SECTION, B.DISPLAY_TYPE, B.DEPARTMENT, B.MRP, A.STORE)
,T_PBS AS (SELECT A.*, ROUND(
    (NVL(M1,0)*LEAST(GREATEST(MC_STR-0,0),${s.bucket_days}${"/*bucket_days*/"})
    +NVL(M2,0)*LEAST(GREATEST(MC_STR-${s.bucket_days},0),${s.bucket_days})
    +NVL(M3,0)*LEAST(GREATEST(MC_STR-${s.bucket_days*2},0),${s.bucket_days})
    +NVL(M4,0)*LEAST(GREATEST(MC_STR-${s.bucket_days*3},0),${s.bucket_days})
    +NVL(M5,0)*LEAST(GREATEST(MC_STR-${s.bucket_days*4},0),${s.bucket_days})
    +NVL(M6,0)*LEAST(GREATEST(MC_STR-${s.bucket_days*5},0),${s.bucket_days})
    ) / ${s.bucket_days}, 0) PBS
  FROM (SELECT I.ATTRIBUTE1,I.DIVISION,I.SECTION,I.DISPLAY_TYPE,I.DEPARTMENT,I.MRP,S.STORE_NAME,S.STORE_GRADE
        FROM (SELECT DISTINCT ATTRIBUTE1,DIVISION,SECTION,DISPLAY_TYPE,DEPARTMENT,MRP FROM ITEM_BASE) I
        CROSS JOIN STORE_BASE S) A
  LEFT JOIN SALES_PLAN_MRP P ON A.ATTRIBUTE1=P.ATTRIBUTE1 AND A.DIVISION=P.DIVISION AND A.SECTION=P.SECTION
    AND A.DISPLAY_TYPE=P.DISPLAY_TYPE AND A.DEPARTMENT=P.DEPARTMENT AND A.MRP=P.MRP AND A.STORE_NAME=P.STORE
  LEFT JOIN T_STR M ON A.STORE_NAME=M.STORE_NAME AND A.DIVISION=M.DIVISION AND A.DEPARTMENT=M.DEPARTMENT AND A.DISPLAY_TYPE=M.DISPLAY_TYPE)

,T_BASE_OPTION AS (SELECT * FROM
  (SELECT DISTINCT ATTRIBUTE1, DIVISION, SECTION, DISPLAY_TYPE, DEPARTMENT, MRP, OPTION_LEVEL, ALLOCATION_OPTION
   FROM T_PO_CONTRI_OPTION_LVL)
  CROSS JOIN (SELECT STORE_NAME FROM MISRETAIL.T_STORE_OPENING_DATE WHERE STORE_STATUS IN ('ACTIVE','UPCOMING_STORE')))

,T_OPTION_PBS AS (
  SELECT A.ATTRIBUTE1, A.DIVISION, A.SECTION, A.DISPLAY_TYPE, A.DEPARTMENT, A.MRP, A.OPTION_LEVEL, A.ALLOCATION_OPTION,
      A.STORE_NAME, B.MC_STR, B.PBS, C.PO_PRCT, ROUND(B.PBS*C.PO_PRCT,0) OPTION_PBS
  FROM T_BASE_OPTION A
  LEFT JOIN (SELECT DISPLAY_TYPE, DEPARTMENT, MRP, STORE_NAME, MC_STR, PBS FROM T_PBS) B
    ON A.STORE_NAME=B.STORE_NAME AND A.DISPLAY_TYPE=B.DISPLAY_TYPE AND A.DEPARTMENT=B.DEPARTMENT AND A.MRP=B.MRP
  -- NOTE (see step 3 above): this condition reads "A.STORE_NAME=B.STORE_NAME" — B, not C —
  -- which the join right above this one already guarantees true, so C.STORE_NAME (always 'WH')
  -- is never actually compared. PO_PRCT ends up store-independent as a result.
  LEFT JOIN T_PO_CONTRI_OPTION_LVL C ON A.MRP=C.MRP AND A.DISPLAY_TYPE=C.DISPLAY_TYPE AND A.DEPARTMENT=C.DEPARTMENT
    AND A.STORE_NAME=B.STORE_NAME AND A.OPTION_LEVEL=C.OPTION_LEVEL AND A.ALLOCATION_OPTION=C.ALLOCATION_OPTION
)

,T_STK_ALLOC_OPTION AS (SELECT STORE_NAME, DIVISION, SECTION, DEPARTMENT, DISPLAY_TYPE, MRP, OPTION_LEVEL, ALLOCATION_OPTION,
    SUM(LM_SL_Q) LM_SL_Q, SUM(MTD_SL_Q) MTD_SL_Q,
    SUM(ADJ_STK_Q+PACK_PEND_Q+TO_Q) TTL_STK_Q, SUM(STK_Q+ADJ_IN_TRANSIT_Q+ADJ_PACK_PEND_Q+ADJ_TO_Q) TTL_STK_Q_ADJ
  FROM MISRETAIL.t_allocation_for_all_division A LEFT JOIN T_ALLOCATION_LVL B ON A.BARCODE=B.ICODE
  GROUP BY STORE_NAME, DIVISION, SECTION, DEPARTMENT, DISPLAY_TYPE, MRP, OPTION_LEVEL, ALLOCATION_OPTION)

SELECT A.STORE_NAME, A.DEPARTMENT, A.DISPLAY_TYPE, A.MRP, A.OPTION_LEVEL, A.ALLOCATION_OPTION, A.PBS, A.PO_PRCT, A.OPTION_PBS,
    NVL(B.TTL_STK_Q,0) TTL_STK_Q, NVL(B.TTL_STK_Q_ADJ,0) TTL_STK_Q_ADJ,
    GREATEST(NVL(A.OPTION_PBS,0) - NVL(B.TTL_STK_Q_ADJ,0), 0) AS OPTION_REQ
FROM T_OPTION_PBS A
LEFT JOIN T_STK_ALLOC_OPTION B ON A.STORE_NAME=B.STORE_NAME AND A.DEPARTMENT=B.DEPARTMENT AND A.DISPLAY_TYPE=B.DISPLAY_TYPE
  AND A.MRP=B.MRP AND A.OPTION_LEVEL=B.OPTION_LEVEL AND A.ALLOCATION_OPTION=B.ALLOCATION_OPTION;
`;
}

// Parses bucket_days back out of an edited SQL block using the /*marker*/
// comment — same technique as BARCODE_REQ/MC_REQ.
function parseOptionSql(text) {
  const match = text.match(/([\d.]+)\s*\/\*bucket_days\*\//);
  return match ? { bucket_days: parseFloat(match[1]) } : null;
}

// ============================================================
//  Flow documentation view — read-only, step-by-step writeup of
//  the whole pipeline, generated straight from the live
//  pipeline_config.json on every visit. Edit anything in the
//  module views / rules view / query editor, come back here,
//  and the doc reflects it — nothing here is hand-written.
// ============================================================
async function renderDocsView() {
  const cfg = await loadConfig(true);   // force reload — always show the latest saved config
  const body = document.getElementById("docs-body");
  body.innerHTML = "";

  body.appendChild(h("h1", {}, "Pipeline documentation"));
  body.appendChild(h("p", { className: "view-desc" },
    "Auto-generated from the live pipeline_config.json — this is not a static writeup. Every query, join, filter, formula and CAT6 rule shown below is read straight from the current saved config, so a change made anywhere in this app (Module editors, CAT6 rules, Query editor, Settings) shows up here the next time this page is opened."));

  const flow = h("div", { className: "doc-flow" });
  flow.appendChild(docStep("1", "Fetch raw data", fmtDatasetsDoc(cfg)));
  flow.appendChild(docStep("2", "Build grid + enrichments", fmtEnrichmentsDoc(cfg)));
  flow.appendChild(docStep("3", "System filters", fmtFiltersDoc(cfg)));
  flow.appendChild(docStep("4", "Manual filters", fmtManualDoc()));
  flow.appendChild(docStep("5", "Join requirements", fmtRequirementsDoc(cfg)));
  flow.appendChild(docStep("6", "Eligible qty + export", fmtEligibleQtyDoc(cfg)));
  flow.appendChild(docStep("7", "Sort + export", fmtSortingDoc(cfg)));
  flow.appendChild(docStep("9", "Final allocation", fmtAllocationDoc(cfg)));
  flow.appendChild(docStep("★", "CAT6 rules engine (used by Module 1)", fmtCat6RulesDoc(cfg)));
  flow.appendChild(docStep("★", "SPARKY_REQ rules engine (used by Module 1)", fmtSparkyRulesDoc(cfg)));
  flow.appendChild(docStep("★", "BARCODE_REQ rules engine (used by Module 1)", fmtBarcodeRulesDoc(cfg)));
  flow.appendChild(docStep("★", "MC_REQ rules engine (used by Module 1)", fmtMcRulesDoc(cfg)));
  flow.appendChild(docStep("★", "OPTION_REQ rules engine (used by Module 1)", fmtOptionRulesDoc(cfg)));
  flow.appendChild(docStep("★", "ARTICLE_REQ rules engine (used by Module 1)", fmtArtRulesDoc(cfg)));
  flow.appendChild(docStep("★", "MRP_REQ rules engine (used by Module 1)", fmtMrpRulesDoc(cfg)));
  flow.appendChild(docStep("★", "SZ_REQ rules engine (used by Module 1)", fmtSzRulesDoc(cfg)));
  flow.appendChild(docStep("★", "V_ALLOCATION rules engine (used by Module 1)", fmtBaseRulesDoc(BASE_RULES_DEFS.alloc, cfg)));
  flow.appendChild(docStep("★", "V_WH_STOCK rules engine (used by Module 1)", fmtBaseRulesDoc(BASE_RULES_DEFS.whStock, cfg)));
  flow.appendChild(docStep("★", "V_LAST_4WK_SL_ST_ICODE rules engine (used by Module 1)", fmtBaseRulesDoc(BASE_RULES_DEFS.wkSlIcode, cfg)));
  flow.appendChild(docStep("★", "V_STORE_ICODE_BLOCK_LIST rules engine (used by Module 1)", fmtBaseRulesDoc(BASE_RULES_DEFS.blockList, cfg)));
  flow.appendChild(docStep("★", "V_ALLOCATION_LEVEL rules engine (used by Module 1)", fmtBaseRulesDoc(BASE_RULES_DEFS.allocLevel, cfg)));
  flow.appendChild(docStep("★", "ART chain-2 rules engine (used by Module 1)", fmtArt2RulesDoc(cfg)));
  flow.appendChild(docStep("★", "MC chain-2 rules engine (used by Module 1)", fmtMc2RulesDoc(cfg)));
  flow.appendChild(docStep("★", "MRP chain-2 rules engine (used by Module 1)", fmtMrp2RulesDoc(cfg)));
  body.appendChild(flow);

  const refresh = h("button", { type: "button", className: "btn btn-outline btn-sm", onclick: renderDocsView });
  refresh.style.marginTop = "16px";
  refresh.textContent = "↻ Refresh from latest config";
  body.appendChild(refresh);
}

// "Complete logic — step by step" is a big section on every rules page —
// heavy, dense, and something the user rarely opens on arrival. So we
// hide the whole section by default behind a click-to-expand H2. This
// helper produces the H2 with the collapsed-by-default toggle affordance;
// a single delegated click handler further down flips the class on the
// H2 AND collapses/reveals every subsequent sibling up to the next H2 or
// end of the .view-body (so the description paragraph AND the doc-flow
// itself hide/show together — no need to touch either at the call site).
function makeDocLogicH2() {
  const h2 = h("h2", {
    style: "margin-top:28px;",
    className: "doc-logic-h2",
    title: "Click to expand / collapse",
  },
    h("span", { className: "doc-logic-h2-caret" }, "▸"),
    h("span", {}, "Complete logic — step by step"),
    h("span", { className: "doc-logic-h2-hint" }, "(click to expand)"));
  // Defer sibling-collapse until after the current render function has
  // finished appending its subsequent nodes (view-desc paragraph, doc-flow,
  // etc.) — rAF fires after this sync tick's DOM work is done.
  requestAnimationFrame(() => {
    if (!h2.isConnected || h2.classList.contains("open")) return;
    let sib = h2.nextElementSibling;
    while (sib && sib.tagName !== "H2") {
      sib.hidden = true;
      sib = sib.nextElementSibling;
    }
  });
  return h2;
}
// One global delegated handler — attached once at bottom of file so every
// current + future doc-logic-h2 element picks it up automatically without
// per-render wiring.
document.addEventListener("click", (e) => {
  const h2 = e.target.closest(".doc-logic-h2");
  if (!h2) return;
  const open = !h2.classList.contains("open");
  h2.classList.toggle("open", open);
  const hint = h2.querySelector(".doc-logic-h2-hint");
  if (hint) hint.textContent = open ? "(click to collapse)" : "(click to expand)";
  // Toggle every sibling up to (but not including) the next H2
  let sib = h2.nextElementSibling;
  while (sib && sib.tagName !== "H2") {
    sib.hidden = !open;
    sib = sib.nextElementSibling;
  }
});

// Collapsible accordion step: click the header to expand/collapse. The
// first step in any sequence (num === "1") starts open so a page never
// looks empty on arrival; every other step starts collapsed, which is
// what turns a long "step by step" writeup into a scannable outline
// instead of a wall of text.
function docStep(num, title, contentEls) {
  const isFirst = String(num) === "1";
  const step = h("div", { className: "doc-step" + (isFirst ? " open" : "") });
  step.appendChild(h("div", { className: "doc-step-num" }, num));

  const right = h("div", { className: "doc-step-body" });
  const inner = h("div", { className: "doc-step-content-inner" });
  contentEls.forEach((el) => el && inner.appendChild(el));
  const content = h("div", { className: "doc-step-content" }, inner);
  const head = h("div", { className: "doc-step-head" },
    h("h3", {}, title),
    h("span", { className: "doc-step-caret" }, "▾"));
  head.onclick = () => step.classList.toggle("open");
  right.appendChild(head);
  right.appendChild(content);

  step.appendChild(right);
  return step;
}

function docSub(title, enabled, text) {
  const wrap = h("div", { className: "doc-sub" });
  wrap.appendChild(h("div", { className: "doc-sub-head" },
    h("strong", {}, title),
    h("span", { className: "enabled-badge " + (enabled ? "on" : "off") }, enabled ? "Enabled" : "Disabled")));
  wrap.appendChild(h("p", { className: "doc-text" }, text));
  return wrap;
}

function fmtMatch(pairs) {
  return (pairs || []).map((p) => `${p.grid_col} = ${p.ref_col}`).join("  AND  ") || "(none)";
}

// ---- Step 1 ----
function fmtDatasetsDoc(cfg) {
  const out = [];
  out.push(h("p", { className: "doc-text" },
    "Pulls every master/filter table needed downstream. Each dataset's source is \"inherit\" by default (follows the Sample CSVs / Oracle DB toggle at the top), or can be pinned to db/csv independently."));

  const rows = Object.keys(cfg.queries).map((key) => {
    const mode = cfg.source_mode?.[key] || "inherit";
    const table = (cfg.queries[key].match(/from\s+([\w.$]+)/i) || [])[1] || "—";
    return h("tr", {},
      h("td", {}, h("code", {}, key)),
      h("td", {}, mode),
      h("td", { className: "doc-mono" }, table),
      h("td", { className: "doc-mono" }, cfg.csv_files[key] || "—"));
  });
  out.push(h("table", { className: "doc-table" },
    h("thead", {}, h("tr", {}, h("th", {}, "Dataset"), h("th", {}, "Source"), h("th", {}, "DB table/view"), h("th", {}, "CSV file"))),
    h("tbody", {}, ...rows)));

  const rulesOn = cfg.cat6_rules?.enabled;
  out.push(h("p", { className: "doc-note" },
    rulesOn
      ? "CAT6 rules engine is ON — Module 1 fetches cat6_rule_base (a simple CAT6 × active-store cross-join) instead of cat6_filter, then evaluates the CAT6 rules below in Python to build CAT6/STORE_NAME/CAT6_LIST. This replaces the V_CAT6_LIST CASE statement."
      : "CAT6 rules engine is OFF — Module 1 fetches cat6_filter directly from the Oracle view (or its CSV)."));
  return out;
}

// ---- Step 2 ----
function fmtEnrichmentsDoc(cfg) {
  const out = [];
  out.push(h("p", { className: "doc-text" },
    "Builds the BARCODE × STORE grid (GRC + item master, cross-joined with active stores), then left-joins these enrichments in order:"));

  const lc = cfg.enrichments.lifecycle;
  out.push(docSub("① Lifecycle", lc.enabled,
    `Match: ${fmtMatch(lc.match)} → adds ${(lc.add_cols || []).join(", ")}. Default when no lifecycle row matches: ${JSON.stringify(lc.defaults || {})}.`));

  const ao = cfg.enrichments.allocation_option;
  out.push(docSub("② " + ao.out_col + " formula", ao.enabled,
    `Reads comma-separated tokens from ${ao.source_col}. For each token, resolve it via aliases ${JSON.stringify(ao.aliases || {})} to a real grid column, read that row's value, then join all resolved values with "${ao.separator}". Output → ${ao.out_col}.`));

  const ag = cfg.enrichments.article_grid;
  out.push(docSub("③ Article grid", ag.enabled,
    `Match: ${fmtMatch(ag.match)} → adds ${(ag.add_cols || []).join(", ")}.`));

  out.push(h("p", { className: "doc-note" },
    "OPTION_LEVEL is sourced from lifecycle (T_ALLOCATION_LEVEL), per DEPARTMENT × DISPLAY_TYPE — deliberately, not from item_master. item_master carries its own precomputed ALLOCATION_OPTION and the two disagree on most dept×display-type combos; lifecycle is the newer intended override. Oracle's v_option_req_apps still builds from item_master, so the OPTION_REQ join in Module 5 matches only a small fraction of rows — expected, not a bug."));
  return out;
}

// ---- Step 3 ----
function fmtFiltersDoc(cfg) {
  const out = [];
  out.push(h("p", { className: "doc-text" },
    "Each filter annotates a Y/N column onto every grid row — nothing is dropped yet (that happens in Module 4)."));
  ["cat6", "mc_listing", "clr_concept", "block"].forEach((key) => {
    const spec = cfg.filters[key];
    const text = key === "block"
      ? "Row-level block list — each block rule carries its own field list (HOLD_FIELDS) straight from the block table, so there's no fixed match-column set."
      : `Match: ${fmtMatch(spec.match)} → looks up ${spec.value_col}; row passes if that value is one of [${(spec.pass_values || []).join(", ")}], else falls back to "${spec.default_value}". Output column: ${spec.out_col}.`;
    out.push(docSub(spec.label || key, spec.enabled, text));
  });
  return out;
}

// ---- Step 4 ----
function fmtManualDoc() {
  return [h("p", { className: "doc-text" },
    "User-defined exclusion rules entered in the filter builder on the Create Allocation view (supplied per run, not stored in pipeline_config.json). Each row is one rule: every filled-in column on that row must match (AND); multiple rows are OR'd together. A blank cell means \"any value\". A row matching a rule gets MANUAL_EXCLUDE = Y and is dropped from base.csv / full_grid.csv.")];
}

// ---- Step 5 ----
function fmtRequirementsDoc(cfg) {
  const out = [];
  const n = Object.keys(cfg.requirements).length;
  out.push(h("p", { className: "doc-text" },
    `Left-joins ${n} requirement tables onto the base rows (one row per barcode × store). Each join can be disabled independently — disabled just adds a blank column, no lookup.`));
  Object.values(cfg.requirements).forEach((spec) => {
    out.push(docSub(spec.label || spec.out_col, spec.enabled,
      `Match: ${fmtMatch(spec.match)} → reads ${spec.req_col} → ${spec.out_col}.`));
  });
  out.push(h("p", { className: "doc-note" },
    "OPTION_REQ's low match rate (~1%) is expected — see the OPTION_LEVEL note under Module 2. SPARKY_REQ can show 0% on the sample CSVs simply because the sample data doesn't overlap; Module 5 flags any join under 5% with a ⚠ warning so a real regression doesn't go unnoticed."));
  return out;
}

// ---- Step 6 ----
function fmtWhenClause(when) {
  if (!when) return "?";
  const op = when.op || "in";
  if (op === "nonblank") return `${when.col} is present (non-blank)`;
  if (op === "eq") return `${when.col} = ${when.value || ""}`;
  return `${when.col} ∈ [${(when.values || []).join(", ")}]`;
}

function fmtEligibleQtyDoc(cfg) {
  const spec = cfg.eligible_qty;
  const fixed = (spec.fixed_reqs || []).join(", ") || "(none)";
  const rules = spec.priority_rules || [];
  const out = [
    h("p", { className: "doc-text" },
      `${spec.out_col} = min( ${fixed}, <third req> ). The third req is chosen per row by checking these priority rules top → bottom — the first match wins:`),
  ];

  const rows = rules.map((r, i) => h("tr", {},
    h("td", {}, "#" + (i + 1)),
    h("td", {}, r.label || "(unnamed)"),
    h("td", { className: "doc-mono" }, fmtWhenClause(r.when)),
    h("td", { className: "doc-mono" }, "→ " + r.req_col)));
  rows.push(h("tr", {},
    h("td", {}, "—"),
    h("td", {}, h("em", {}, "no rule matched")),
    h("td", { className: "doc-mono" }, "(fallback)"),
    h("td", { className: "doc-mono" }, "→ " + (spec.default_req || "(blank)"))));
  out.push(h("table", { className: "doc-table" },
    h("thead", {}, h("tr", {}, h("th", {}, "#"), h("th", {}, "Rule"), h("th", {}, "When"), h("th", {}, "Uses"))),
    h("tbody", {}, ...rows)));

  out.push(h("p", { className: "doc-text" },
    "If any of the three values (the fixed reqs or the resolved third req) is missing or non-numeric, the row is left blank. Every numeric column is then rounded to 2 decimal places before the final Excel export."));
  if (!spec.enabled) out.push(h("p", { className: "doc-note" }, "Currently DISABLED — every row gets a blank " + spec.out_col + "."));
  return out;
}

// ---- Module 9: final allocation doc ----
function fmtAllocationDoc(cfg) {
  const a = cfg.allocation || {};
  const e = cfg.eligible_qty || {};
  const out = [];
  const tbl = (head, rows) => h("table", { className: "doc-table" },
    h("thead", {}, h("tr", {}, ...head.map((x) => h("th", {}, x)))),
    h("tbody", {}, ...rows.map((r) => h("tr", {}, ...r.map((c, i) =>
      h("td", i === 0 ? {} : {}, typeof c === "string" && c.startsWith("`") ? h("code", {}, c.slice(1)) : c)))))
  );
  const clause = (c) => (typeof fmtWhenClause === "function" ? fmtWhenClause(c) : JSON.stringify(c));

  out.push(h("p", { className: "doc-text" },
    "Decides how many pieces each BARCODE × STORE row receives. Reads Module 8's for_allocation.csv. Stock comes from the barcode's GRC pool; demand is limited by the requirements the row's ELIGIBLE_QTY formula uses. Code: pipeline/allocation.py."));
  if (a.enabled === false) out.push(h("p", { className: "doc-note" }, "Currently DISABLED — Module 9 allocates nothing."));

  out.push(h("p", { className: "doc-text" }, h("strong", {}, "Flow")));
  out.push(tbl(["Step", "What happens"], [
    ["1  Select rows", `Option tag is one of [${(a.include_option_tags || []).map((t) => t === "" ? "(blank)" : t).join(", ")}], the row is not excluded, and ${a.pack_col}, ${a.min_col} and ${a.max_col} are present. Other rows get nothing and a remark.`],
    ["2  Set up balances", `One GRC pool per ${a.barcode_col} (from ${a.grc_col}, negative = 0) and one balance per requirement per key. The key is the same join key Module 5 uses (BAR_REQ per barcode + store, MC_REQ per store + dept + display type, ARTICLE_REQ per … + article, and so on).`],
    ["3  Order groups", `Groups = ${(a.group_cols || []).join(" × ")}. Sorted by ${a.order_col} ${a.order === "desc" ? "high → low" : "low → high"}, once; the order is the same in every round.`],
    ["4  Round loop", `Up to ${a.max_rounds} rounds, in group order. Round 1 gives each row its MIN packs; later rounds top up toward MAX packs. The run stops early when a round gives 0 pieces.`],
    ["5  Inside a group", "Rows are taken by eligible quantity left, highest first (barcode breaks a tie)."],
    ["6  Write results", "ALLOC_QTY, ALLOC_R1…R3, ALLOC_PACKS, ALLOC_REMARK, GRC_LEFT and a <REQ>_LEFT column per requirement. Extra sheets: barcode_summary and summary."],
  ]));

  out.push(h("p", { className: "doc-text" }, h("strong", {}, "Decision for one row")));
  out.push(tbl(["Check", "Rule"], [
    ["1  Room this round", `cap = (round 1: MIN packs, later: MAX packs) × ${a.pack_col} − qty already given. Cap 0 or less → skip.`],
    ["2  Eligible now", `Smallest value left in the requirements the row uses (below). Blank value → ${a.blank_req_policy === "ignore" ? "that requirement is left out of the minimum" : "row is skipped"}.`],
    ["3  Round to the pack", `want = MROUND(eligible, ${a.pack_col}): nearest multiple, halves go up. It can exceed the eligible quantity by less than half a pack.`],
    ["4  MIN check", "A row with nothing yet must reach MIN packs, otherwise it is skipped."],
    ["5  GRC check", "qty = smaller of want and cap. If the pool has fewer whole packs, step down to what is left; a row that cannot reach MIN is skipped."],
    ["6  Give it", "Subtract qty from the barcode's GRC pool and from every requirement the row uses, each at its own key. Later rows see the reduced balances."],
  ]));

  out.push(h("p", { className: "doc-text" },
    `Requirements used per row (same formula as Module 6): min( ${(e.fixed_reqs || []).join(", ")}, <third req> ), the third req picked by the first matching rule:`));
  const rules = (e.priority_rules || []).map((r, i) => [`#${i + 1}  ${r.label || ""}`, clause(r.when), "→ " + r.req_col]);
  rules.push(["—  no rule matched", "(fallback)", "→ " + (e.default_req || "(blank)")]);
  out.push(tbl(["Rule", "When", "Uses"], rules));
  (e.extra_rules || []).forEach((r) => out.push(h("p", { className: "doc-text" },
    `Extra: when ${clause(r.when)}, also include ${(r.add_reqs || []).join(", ")} in the minimum.`)));

  out.push(h("p", { className: "doc-text" }, h("strong", {}, "Settings (config.allocation)")));
  out.push(tbl(["Setting", "Value"], [
    ["Group order", `${(a.group_cols || []).join(" × ")} by ${a.order_col} (${a.order})`],
    ["Option tags that take part", (a.include_option_tags || []).map((t) => t === "" ? "(blank)" : t).join(", ")],
    ["Excluded when", (a.exclude_when || []).map(clause).join("  OR  ") || "(none)"],
    ["Pack / MIN / MAX / GRC columns", `${a.pack_col} / ${a.min_col} (packs) / ${a.max_col} (packs) / ${a.grc_col}`],
    ["Max rounds", String(a.max_rounds)],
    ["Blank requirement", a.blank_req_policy === "ignore" ? "ignore — leave it out of the minimum" : "skip — the row gets nothing"],
  ]));
  out.push(h("p", { className: "doc-note" },
    "Round 3 normally gives nothing: stock and requirements only go down, so a row skipped earlier stays skipped. The fill-rate order is fixed and is not recalculated as stock goes out. With no GRC received that day, BAR_REQ is blank and the default policy allocates nothing."));
  return out;
}

// ---- Module 7: sorting doc ----
function fmtSortingDoc(cfg) {
  const spec = cfg.sorting || { enabled: true, keys: [] };
  const keys = spec.keys || [];
  const out  = [];

  if (!spec.enabled) {
    out.push(h("p", { className: "doc-note" }, "Sorting is DISABLED — the output order is unchanged from Module 6."));
    return out;
  }

  if (keys.length === 0) {
    out.push(h("p", { className: "doc-note" }, "No sort keys configured — output order is unchanged from Module 6."));
    return out;
  }

  out.push(h("p", { className: "doc-text" },
    `Reads Module 6's unsorted grid and sorts by ${keys.length} key${keys.length > 1 ? "s" : ""} before exporting the final sorted Excel. ` +
    "A key with a custom order ranks its listed values in that sequence (anything unlisted sorts last); otherwise numeric columns sort as numbers and text sorts case-insensitively."));

  const rows = keys.map((k, i) => {
    const priority = k.priority || [];
    const orderCell = priority.length > 0
      ? h("div", {},
          h("div", {}, `Custom order (${k.order === "desc" ? "reversed" : "as listed"})`),
          h("div", { className: "doc-mono", style: "color:var(--text-muted); font-size:11px; margin-top:2px;" },
            priority.join(" → ") + " → (everything else)"),
        )
      : (k.order === "desc" ? "↓ Descending" : "↑ Ascending");
    return h("tr", {},
      h("td", {}, String(i + 1)),
      h("td", { className: "doc-mono" }, k.col),
      h("td", {}, orderCell),
    );
  });
  const tbl = h("table", { className: "doc-table" },
    h("thead", {}, h("tr", {},
      h("th", {}, "#"), h("th", {}, "Column"), h("th", {}, "Order"))),
    h("tbody", {}, ...rows),
  );
  out.push(tbl);
  return out;
}

// ---- SPARKY_REQ rules appendix ----
function fmtSparkyRulesDoc(cfg) {
  const spec = cfg.sparky_rules || { enabled: false, lookback_weeks: 4, pbs_multiplier: 45, sales_window_days: 30 };
  const out = [];
  if (!spec.enabled) {
    out.push(h("p", { className: "doc-note" },
      "DISABLED — Module 1 fetches sparky_req directly from CK_A2166.V_SPARKY_PBS_REQ (current default)."));
    return out;
  }
  out.push(h("p", { className: "doc-text" },
    `ENABLED — Module 1 fetches 3 raw tables (sparky_sales_raw, sparky_stock, sparky_item_mv) instead of the view, and recomputes SPARKY_REQ in Python. ` +
    `For each STORE × DEPARTMENT × ARTICLE × CAT4: bucket the last ${spec.lookback_weeks} weeks of sales into WK1..WK${spec.lookback_weeks} (WK1 = most recent 7 days, sales trimmed to the trailing ${spec.sales_window_days} days). ` +
    `If the store had no sales this month (MTD_SL_Q = 0), its REF_STORE's weekly figures are used instead. ` +
    `SPARKY_PBS = round(max(WK1..WK${spec.lookback_weeks}) ÷ 7 × ${spec.pbs_multiplier}). SPARKY_REQ = round(max(SPARKY_PBS − TTL_STK_Q, 0)).`));
  const goto = h("button", { type: "button", className: "btn btn-outline btn-sm", onclick: () => activateView("sparky-rules") }, "Edit rules →");
  goto.style.marginTop = "10px";
  out.push(goto);
  return out;
}

// ---- BARCODE_REQ rules appendix ----
function fmtBarcodeRulesDoc(cfg) {
  const spec = cfg.barcode_rules || { enabled: false, ...BARCODE_VIEW_DEFAULTS };
  const out = [];
  if (!spec.enabled) {
    out.push(h("p", { className: "doc-note" },
      "DISABLED — Module 1 fetches barcode_req directly from CK_A2166.V_BARCODE_REQ_APPS_GRC_V2 (current default)."));
    return out;
  }
  const s = { ...BARCODE_VIEW_DEFAULTS, ...spec };
  out.push(h("p", { className: "doc-text" },
    `ENABLED — Module 1 fetches 4 new raw tables (barcode_stock_raw, barcode_alloc_raw, barcode_last_wk_sl, barcode_sku_hold), reuses 4 more (block_filter, mc_listing_filter, cat6_filter, article_grid), and recomputes BAR_REQ in Python. ` +
    `A SKU is eligible when its store is upcoming, or when it's not SKU/item-blocked, MC-listed, and CAT6-listed. ` +
    `PBS = min(bucket days [size=${s.size_bucket_days}, READY=DESC4×${s.ready_bucket_multiplier}, INNER=${s.inner_bucket_days}, lower-body=${s.lower_bucket_days}, default=${s.default_bucket_days}], max(MAX_GRID×DESC4, last-4wk-sales÷7×${s.sl_pbs_multiplier})). ` +
    `BAR_REQ = eligible ? max(PBS − stock, 0) : 0.`));
  const goto = h("button", { type: "button", className: "btn btn-outline btn-sm", onclick: () => activateView("barcode-rules") }, "Edit rules →");
  goto.style.marginTop = "10px";
  out.push(goto);
  return out;
}

// ---- OPTION_REQ rules appendix ----
function fmtOptionRulesDoc(cfg) {
  const spec = cfg.option_rules || { enabled: false, ...OPTION_VIEW_DEFAULTS };
  const out = [];
  if (!spec.enabled) {
    out.push(h("p", { className: "doc-note" },
      "DISABLED — Module 1 fetches option_req directly from CK_A2166.V_OPTION_REQ_APPS (current default)."));
    return out;
  }
  const s = { ...OPTION_VIEW_DEFAULTS, ...spec };
  out.push(h("p", { className: "doc-text" },
    `ENABLED — Module 1 fetches 7 new raw tables (option_alloc_level, option_ppo_raw, option_grc_raw, option_item_mv, option_mc_str, option_ly_sales, option_alloc_all) and recomputes OPTION_REQ in Python. ` +
    `PO_PRCT (a store-independent % of pending PO+GRC per option) combines with a ${s.bucket_days}-day-bucket sales-plan PBS projection: OPTION_PBS = round(PBS × PO_PRCT). ` +
    `OPTION_REQ = max(OPTION_PBS − stock, 0).`));
  const goto = h("button", { type: "button", className: "btn btn-outline btn-sm", onclick: () => activateView("option-rules") }, "Edit rules →");
  goto.style.marginTop = "10px";
  out.push(goto);
  return out;
}

// ============================================================
//  ARTICLE_REQ rules — Python recompute of V_ART_REQ_APPS. Article-level
//  sibling of MC_REQ (same 6-bucket weighted PBS projection shape), but its
//  own FNL_PBS is a simpler 2-branch CASE (no MDQ cap, no peak-summer/new-
//  store override) and its achievement clamp has no separate WINTER branch.
//  One fixed business rule (store 'KDP' uses WK2/WK3 instead of WK1/WK2 for
//  SL_7D_Q) is not exposed here — same treatment as OPTION_REQ's excluded-
//  store list.
// ============================================================
const ART_VIEW_DEFAULTS = {
  pbs_fill_threshold: 0.85, achv_floor_pbs_fill: 0.7, achv_floor_default: 1.0,
  achv_cap_a_grade: 1.25, achv_cap_other: 1.50, nso_months: 2,
  bucket_days: 30, default_v3_surge: 1,
};

const ART_FIELD_DEFS = [
  { key: "pbs_fill_threshold", label: "High-fill threshold", group: "achv",
    hint: "PBS_FILL (stock ÷ PBS) above this switches the achievement clamp to the high-fill branch." },
  { key: "achv_floor_pbs_fill", label: "High-fill achv floor", group: "achv",
    hint: "Achievement ratio floor used when PBS_FILL is above the threshold." },
  { key: "achv_floor_default", label: "Steady-state achv floor", group: "achv",
    hint: "Achievement ratio floor used otherwise (steady-state)." },
  { key: "achv_cap_a_grade", label: "A/A+ grade ceiling", group: "achv",
    hint: "Achievement ratio ceiling for A/A+ grade stores (also used for a recently-opened store under the high-fill branch)." },
  { key: "achv_cap_other", label: "Other grade ceiling", group: "achv",
    hint: "Achievement ratio ceiling for every other store grade." },
  { key: "nso_months", label: "New-store-opening window (months)", group: "achv",
    hint: "A store opened within this many months of the current month's start gets the A/A+ ceiling regardless of grade — high-fill branch only." },
  { key: "bucket_days", label: "Projection month length (days)", group: "projection",
    hint: "Width of each of the 6 monthly projection buckets (PROJ_1..PROJ_6) and the spacing between their MC_STR offsets." },
];

async function renderArtRulesView() {
  const cfg = await loadConfig(true);
  const body = document.getElementById("art-rules-body");
  const spec = cfg.art_rules || { enabled: false, ...ART_VIEW_DEFAULTS };
  cfg.art_rules = spec;

  body.innerHTML = "";
  const flowStrip = renderRulesFlowStrip(cfg, "art_rules");
  if (flowStrip) body.appendChild(flowStrip);
  body.appendChild(h("h1", {}, "ARTICLE_REQ rules"));
  body.appendChild(h("p", { className: "view-desc" },
    "Replaces the Oracle view CK_A2166.V_ART_REQ_APPS with a Python recomputation, keyed by store × department × " +
    "display type × article. 6 new raw tables are fetched (article allocation, week structure, peak-summer overrides, " +
    "sales targets, last-4wk sales, surge factors). Simpler than MC_REQ: FNL_PBS is only 2 branches — zero recent " +
    "sales → PBS, else max(PBS_ACHV, sales-plan projection). REQ = max(FNL_PBS − stock, 0)."));

  const card = h("section", { className: "editor-card" });
  const subtitleEl = h("div", { className: "subtitle" },
    spec.enabled
      ? "ENABLED — Module 1 fetches the 6 new raw tables and computes ARTICLE_REQ in Python."
      : "DISABLED — Module 1 fetches article_req directly from the Oracle view (default, unverified path not yet exercised).");
  card.appendChild(h("div", { className: "editor-card-head" },
    h("div", {}, h("h3", {}, "Rules engine"), subtitleEl),
    saveButton(async () => { await saveConfig(cfg); }, card),
  ));
  card.appendChild(editorRow(
    "Enabled",
    "Off = fetch the Oracle view directly (current default). On = recompute from raw tables in Python.",
    toggle(spec.enabled, (v) => {
      spec.enabled = v;
      subtitleEl.textContent = v
        ? "ENABLED — Module 1 fetches the 6 new raw tables and computes ARTICLE_REQ in Python."
        : "DISABLED — Module 1 fetches article_req directly from the Oracle view (default, unverified path not yet exercised).";
    })
  ));
  body.appendChild(card);

  const flow = h("div", { className: "doc-flow" });
  const sqlBox = h("textarea", { className: "editor-input sql-preview", spellcheck: "false" });
  const fieldInputs = {};
  let sqlStatus;

  function refreshLogic() {
    flow.innerHTML = "";
    artLogicSteps(spec).forEach((s) => flow.appendChild(s));
  }
  function refreshSql() { sqlBox.value = genArtSql(spec); }
  function fieldsChanged() { refreshLogic(); refreshSql(); }
  function applySqlChanges() {
    const parsed = parseArtSql(sqlBox.value);
    if (!parsed) {
      sqlStatus.textContent = "Couldn't find any recognized /*marker*/ constants in that SQL — no changes applied.";
      sqlStatus.style.color = "var(--danger)";
      return;
    }
    Object.assign(spec, parsed);
    Object.keys(fieldInputs).forEach((k) => { if (k in parsed) fieldInputs[k].value = spec[k]; });
    fieldsChanged();
    const n = Object.keys(parsed).length;
    sqlStatus.textContent = `Applied ${n} value${n > 1 ? "s" : ""} from SQL. Click Save above to persist.`;
    sqlStatus.style.color = "var(--primary)";
  }

  function fieldGroup(title, groupKey) {
    const groupCard = h("section", { className: "editor-card" });
    groupCard.appendChild(h("h3", {}, title));
    ART_FIELD_DEFS.filter((f) => f.group === groupKey).forEach((f) => {
      const input = h("input", { className: "editor-input", type: "number", step: "0.05",
        value: spec[f.key] ?? ART_VIEW_DEFAULTS[f.key] });
      input.style.maxWidth = "120px";
      input.oninput = () => { spec[f.key] = parseFloat(input.value); if (Number.isNaN(spec[f.key])) spec[f.key] = ART_VIEW_DEFAULTS[f.key]; fieldsChanged(); };
      fieldInputs[f.key] = input;
      groupCard.appendChild(fixedVsEditableRow(f.label, f.hint, ART_VIEW_DEFAULTS[f.key], input));
    });
    return groupCard;
  }
  body.appendChild(fieldGroup("Achievement ratio", "achv"));
  body.appendChild(fieldGroup("Projection", "projection"));

  body.appendChild(makeDocLogicH2());
  body.appendChild(h("p", { className: "view-desc" },
    "Every stage of CK_A2166.V_ART_REQ_APPS, mapped to how compute_art_req() runs it in Python. Updates live as you edit the fields above or the SQL below."));
  refreshLogic();
  body.appendChild(flow);

  body.appendChild(h("h2", { style: "margin-top:28px;" }, "Generated SQL — review & edit"));
  body.appendChild(h("p", { className: "view-desc" },
    "The real V_ART_REQ_APPS SQL with your current settings substituted in, each tagged with an inline /*marker*/ comment " +
    "so edits round-trip reliably. Edit a number just before its marker and click \"Apply SQL changes\" to sync it back into the fields " +
    "(and the step-by-step logic) above — this does not run the SQL anywhere, it only edits these 7 settings."));
  const sqlCard = h("section", { className: "editor-card" });
  refreshSql();
  sqlBox.rows = 30;
  sqlBox.style.width = "100%";
  sqlStatus = h("div", { className: "editor-row-hint", style: "margin-top:8px;" });
  const applyBtn = h("button", { type: "button", className: "btn btn-outline btn-sm", style: "margin-top:8px;",
    onclick: applySqlChanges }, "Apply SQL changes");
  sqlCard.appendChild(sqlBox);
  sqlCard.appendChild(applyBtn);
  sqlCard.appendChild(sqlStatus);
  body.appendChild(sqlCard);
}

function artLogicSteps(spec) {
  const s = { ...ART_VIEW_DEFAULTS, ...spec };
  const p = (t) => h("p", { className: "doc-text" }, t);
  const steps = [];

  steps.push(docStep("1", "Base allocation + store lookups (T_BASE)", [
    p("art_alloc_raw (← V_ART_ALLOCATION, pre-filtered to DIVISION IN MENS/LADIES/KIDS) gives PROJ_1..PROJ_6, MC_STR, PBS and stock per store × department × display-type × article. Left-joined to store_master for OPENING_DATE, STORE_GRADE and DISTRICT. PBS itself is floored at 0 (GREATEST(PBS,0))."),
  ]));

  steps.push(docStep("2", "Peak-summer override + surge factor", [
    p("art_peak_summer (← t_peak_summer_mc) is collapsed to one ATTRIBUTE1 per DEPARTMENT, same as MC_REQ — but unlike MC_REQ, a department with NO row in this table goes to NULL here (the view's own T_ART_BASE selects plain F.ATTRIBUTE1, no NVL fallback to the original value)."),
    p("art_v3_surge (← REPORT.T_V3_SURGE) gives a per store/department/display-type surge multiplier applied to every PROJ_1..PROJ_6 (default " + s.default_v3_surge + " on a miss). art_sl_tgt (← v_sl_tgt_art) only matters as a match flag — the view hardcodes ACHV_PER=1 for any matched row (STORE_NAME, DEPARTMENT, DISPLAY_TYPE, ARTICLE_NAME), 0 otherwise."),
  ]));

  steps.push(docStep("3", "Recent sales — with the KDP exception (T_WK_SL)", [
    p("art_last_4wk_sl (← V_LAST_4WK_SL_ST_ART) gives SL_7D_Q = max(WK1, WK2) for every store — except store 'KDP', which uses max(WK2, WK3) instead. This is a fixed rule in the view (CASE WHEN SHRTNAME='KDP'), not exposed as a setting here."),
  ]));

  steps.push(docStep("4", "Week-structure bounds (T_WK_STR)", [
    p("art_wk_str (← REPORT.T_WEEK_STR) gives MIN_WK_STR/MAX_WK_STR, matched on (ATTRIBUTE1, ZONE=DISTRICT, STORE_GRADE) — the sales-plan projection's floor and ceiling."),
  ]));

  steps.push(docStep("5", "PBS_ACHV — 6-month weighted projection", [
    p(`PBS_FILL = ADJ_TTL_STK_Q ÷ PBS (0 if PBS=0). PROJ_1's achievement multiplier: a NULL/epoch open date → 1; otherwise PBS_FILL > ${s.pbs_fill_threshold} clamps ACHV_PER(=1) into [${s.achv_floor_pbs_fill}, ${s.achv_cap_a_grade} if (new-store-within-${s.nso_months}mo OR A/A+ grade) else ${s.achv_cap_other}]; else it clamps into [${s.achv_floor_default}, ${s.achv_cap_a_grade} if A/A+ grade else ${s.achv_cap_other}]. Unlike MC_REQ, there is no separate WINTER branch here.`),
    p(`Each of PROJ_1..PROJ_6 (surge-adjusted) is weighted by how many of its ${s.bucket_days} days fall inside the store's current MC_STR cycle, PROJ_1 additionally scaled by the achievement multiplier above. PBS_ACHV = round(sum ÷ ${s.bucket_days}).`),
  ]));

  steps.push(docStep("6", "FNL_PBS — the simple 2-branch CASE", [
    p("Zero recent sales (SL_7D_Q ≤ 0) → FNL_PBS = PBS. Otherwise → FNL_PBS = max(PBS_ACHV, min(SL_7D_Q÷7 × MIN_WK_STR, SL_7D_Q÷7 × MAX_WK_STR)). No MDQ cap, no peak-summer or new-store override branch — V_ART_REQ_APPS doesn't join an MDQ table at all."),
  ]));

  steps.push(docStep("7", "REQ + FILL_RATE", [
    p("REQ = max(FNL_PBS − ADJ_TTL_STK_Q, 0). FILL_RATE = ADJ_TTL_STK_Q ÷ FNL_PBS, rounded to 2dp (0 when FNL_PBS = 0). The view's own USE_ACH and FILL_RATE_RANK columns are computed but never read downstream of REQ/FILL_RATE — not replicated, same precedent as MC_REQ's USE_ACH."),
  ]));

  return steps;
}

function genArtSql(spec) {
  const s = { ...ART_VIEW_DEFAULTS, ...spec };
  return `-- Generated preview — mirrors CK_A2166.V_ART_REQ_APPS with your 7
-- settings substituted in, each tagged /*like_this*/ right after its value.
-- Editable: change a number just before its marker and click "Apply SQL
-- changes" to sync it back into the fields above (and the step-by-step
-- logic). Nothing here runs against Oracle — review/edit surface only.
-- NOTE: the view's own dead output column USE_ACH is omitted — REQ and
-- FILL_RATE don't depend on it. Store 'KDP' gets GREATEST(WK2,WK3) for
-- SL_7D_Q instead of GREATEST(WK1,WK2) — fixed rule, not a setting.

WITH T_BASE AS ( SELECT B.STORE_GRADE, A.SHRTNAME, B.DISTRICT, A.ATTRIBUTE1, A.DIVISION, A.DEPARTMENT,
    A.DISPLAYTPE, A.ARTICLE_NAME, PROJ_1, PROJ_2, PROJ_3, PROJ_4, PROJ_5, PROJ_6, MC_STR,
    GREATEST(PBS, 0) AS PBS, ADJ_TTL_STK_Q, B.OPENING_DATE
  FROM V_ART_ALLOCATION A
  LEFT JOIN MISRETAIL.T_STORE_OPENING_DATE B ON A.SHRTNAME = B.STORE_NAME
  WHERE DIVISION IN ('MENS','LADIES','KIDS')
)
,T_WK_STR AS ( SELECT ATTRIBUTE1, ZONE, STORE_GRADE, MIN_WK_STR, MAX_WK_STR FROM REPORT.T_WEEK_STR )
,T_PEAK_SUMMER AS ( SELECT DEPARTMENT, MAX(CASE WHEN ATTRIBUTE1 = 'PEAK_SUMMER' THEN 'PEAK_SUMMER' ELSE ATTRIBUTE1 END) AS ATTRIBUTE1
  FROM REPORT.t_peak_summer_mc GROUP BY DEPARTMENT )
,T_AOP_TGT AS ( SELECT STORE_NAME, DEPARTMENT, DISPLAY_TYPE, ARTICLE_NAME, 1 ACHV_PER FROM CK_A2166.v_sl_tgt_art )
,T_WK_SL AS ( SELECT STORE_NAME, DEPARTMENT, ARTICLE_NAME, DISPLAY_TYPE, WK1, WK2, WK3 FROM CK_A2166.V_LAST_4WK_SL_ST_ART )
,T_ART_BASE AS ( SELECT A.SHRTNAME STORE_NAME, A.STORE_GRADE, A.DISTRICT ZONE, F.ATTRIBUTE1, A.DEPARTMENT,
    A.DISPLAYTPE DISPLAY_TYPE, A.ARTICLE_NAME, A.MC_STR, A.PBS, A.OPENING_DATE,
    CASE WHEN PBS = 0 THEN 0 ELSE NVL(A.ADJ_TTL_STK_Q / A.PBS, 0) END AS PBS_FILL,
    ROUND( (NVL((NVL(A.PROJ_1 * NVL(B.V3_SURGE,${s.default_v3_surge}),0) * CASE
        WHEN A.OPENING_DATE IS NULL OR A.OPENING_DATE = DATE '2000-01-01' THEN 1
        WHEN (CASE WHEN PBS = 0 THEN 0 ELSE NVL(A.ADJ_TTL_STK_Q / A.PBS, 0) END) > ${s.pbs_fill_threshold}${"/*pbs_fill_threshold*/"} THEN
          LEAST(GREATEST(ACHV_PER, ${s.achv_floor_pbs_fill}${"/*achv_floor_pbs_fill*/"}),
            (CASE WHEN OPENING_DATE >= ADD_MONTHS(TRUNC(SYSDATE,'MM'), -${s.nso_months}${"/*nso_months*/"}) OR A.STORE_GRADE IN ('A','A+')
                  THEN ${s.achv_cap_a_grade}${"/*achv_cap_a_grade*/"} ELSE ${s.achv_cap_other}${"/*achv_cap_other*/"} END))
        ELSE LEAST(GREATEST(ACHV_PER, ${s.achv_floor_default}${"/*achv_floor_default*/"}),
            (CASE WHEN A.STORE_GRADE IN ('A','A+') THEN ${s.achv_cap_a_grade} ELSE ${s.achv_cap_other} END))
        END), 0) * LEAST(GREATEST(A.MC_STR - 0, 0), ${s.bucket_days}${"/*bucket_days*/"})
      + NVL(A.PROJ_2 * NVL(B.V3_SURGE,${s.default_v3_surge}),0) * LEAST(GREATEST(A.MC_STR - ${s.bucket_days}, 0), ${s.bucket_days})
      + NVL(A.PROJ_3 * NVL(B.V3_SURGE,${s.default_v3_surge}),0) * LEAST(GREATEST(A.MC_STR - ${s.bucket_days*2}, 0), ${s.bucket_days})
      + NVL(A.PROJ_4 * NVL(B.V3_SURGE,${s.default_v3_surge}),0) * LEAST(GREATEST(A.MC_STR - ${s.bucket_days*3}, 0), ${s.bucket_days})
      + NVL(A.PROJ_5 * NVL(B.V3_SURGE,${s.default_v3_surge}),0) * LEAST(GREATEST(A.MC_STR - ${s.bucket_days*4}, 0), ${s.bucket_days})
      + NVL(A.PROJ_6 * NVL(B.V3_SURGE,${s.default_v3_surge}),0) * LEAST(GREATEST(A.MC_STR - ${s.bucket_days*5}, 0), ${s.bucket_days})
    ) / ${s.bucket_days}, 0) AS PBS_ACHV,
    CASE WHEN A.SHRTNAME = 'KDP' THEN GREATEST(NVL(E.WK2,0), NVL(E.WK3,0)) ELSE GREATEST(NVL(E.WK1,0), NVL(E.WK2,0)) END AS SL_7D_Q,
    NVL(D.ACHV_PER,0) ACHV_PER,
    NVL(I.MIN_WK_STR,0) MIN_WK_STR, NVL(I.MAX_WK_STR,0) MAX_WK_STR
  FROM T_BASE A
  LEFT JOIN T_AOP_TGT D ON A.SHRTNAME = D.STORE_NAME AND A.DEPARTMENT = D.DEPARTMENT AND A.DISPLAYTPE = D.DISPLAY_TYPE AND A.ARTICLE_NAME = D.ARTICLE_NAME
  LEFT JOIN T_WK_SL E ON A.SHRTNAME = E.STORE_NAME AND A.DEPARTMENT = E.DEPARTMENT AND A.DISPLAYTPE = E.DISPLAY_TYPE AND A.ARTICLE_NAME = E.ARTICLE_NAME
  LEFT JOIN T_PEAK_SUMMER F ON A.DEPARTMENT = F.DEPARTMENT
  LEFT JOIN T_WK_STR I ON F.ATTRIBUTE1 = I.ATTRIBUTE1 AND A.DISTRICT = I.ZONE AND A.STORE_GRADE = I.STORE_GRADE
  LEFT JOIN (SELECT DEPARTMENT, DISPLAY_TYPE, STORE_NAME, V3_SURGE FROM REPORT.T_V3_SURGE) B
    ON A.SHRTNAME = B.STORE_NAME AND A.DEPARTMENT = B.DEPARTMENT AND A.DISPLAYTPE = B.DISPLAY_TYPE
)
,T_BASE_2 AS ( SELECT A.*, CASE
    WHEN NVL(SL_7D_Q,0) <= 0 THEN PBS
    ELSE GREATEST( PBS_ACHV, LEAST( (NVL(SL_7D_Q,0)/7)*MIN_WK_STR, (NVL(SL_7D_Q,0)/7)*MAX_WK_STR ) )
  END AS FNL_PBS
  FROM T_ART_BASE A
)
SELECT STORE_NAME, DEPARTMENT, DISPLAY_TYPE, ARTICLE_NAME, MC_STR, PBS, PBS_FILL, PBS_ACHV, SL_7D_Q, FNL_PBS,
    GREATEST(NVL(FNL_PBS,0) - NVL(ADJ_TTL_STK_Q,0), 0) AS REQ,
    ROUND(NVL(ADJ_TTL_STK_Q / NULLIF(FNL_PBS,0), 0), 2) AS FILL_RATE
FROM T_BASE_2;
`;
}

// Parses all 7 tunable constants back out of an edited SQL block using the
// /*marker*/ comments — same reliable technique as MC_REQ.
function parseArtSql(text) {
  const out = {};
  ART_FIELD_DEFS.forEach((f) => {
    const re = new RegExp("([\\d.]+)\\s*/\\*" + f.key + "\\*/");
    const match = text.match(re);
    if (match) out[f.key] = parseFloat(match[1]);
  });
  return Object.keys(out).length ? out : null;
}

// ---- ARTICLE_REQ rules appendix ----
function fmtArtRulesDoc(cfg) {
  const spec = cfg.art_rules || { enabled: false, ...ART_VIEW_DEFAULTS };
  const out = [];
  if (!spec.enabled) {
    out.push(h("p", { className: "doc-note" },
      "DISABLED — Module 1 fetches article_req directly from CK_A2166.V_ART_REQ_APPS (current default)."));
    return out;
  }
  const s = { ...ART_VIEW_DEFAULTS, ...spec };
  out.push(h("p", { className: "doc-text" },
    `ENABLED — Module 1 fetches 6 new raw tables (art_alloc_raw, art_wk_str, art_peak_summer, art_sl_tgt, art_last_4wk_sl, art_v3_surge) and recomputes ARTICLE_REQ + FILL_RATE in Python. ` +
    `Achievement multiplier (first month only): high-fill (>${s.pbs_fill_threshold}) clamps to [${s.achv_floor_pbs_fill}, ${s.achv_cap_a_grade}/${s.achv_cap_other}]; steady-state clamps to [${s.achv_floor_default}, ${s.achv_cap_a_grade}/${s.achv_cap_other}]. ` +
    `PBS_ACHV projects PROJ_1..PROJ_6 over ${s.bucket_days}-day buckets. FNL_PBS: zero-sales → PBS; else max(PBS_ACHV, sales-plan projection) — no MDQ cap, no peak-summer/new-store override (unlike MC_REQ). Store 'KDP' uses WK2/WK3 instead of WK1/WK2 for SL_7D_Q. ` +
    `ARTICLE_REQ = max(FNL_PBS − stock, 0).`));
  const goto = h("button", { type: "button", className: "btn btn-outline btn-sm", onclick: () => activateView("art-rules") }, "Edit rules →");
  goto.style.marginTop = "10px";
  out.push(goto);
  return out;
}

// ============================================================
//  MRP_REQ rules — Python recompute of V_MRP_REQ_APPS. One grain finer than
//  ART_REQ (adds MRP to the key) and the simplest of the 5 rules engines: no
//  peak-summer join, no V3_SURGE join, and the view's own T_WK_STR CTE
//  (MIN_WK_STR/MAX_WK_STR) is defined but never actually joined anywhere
//  downstream — genuinely dead, not fetched. Unlike ART_REQ, the WINTER
//  check here IS live in PBS_ACHV's own achievement clamp.
// ============================================================
const MRP_VIEW_DEFAULTS = {
  pbs_fill_threshold: 0.85, achv_floor_pbs_fill: 0.7, achv_floor_default: 1.0,
  achv_cap_a_grade: 1.25, achv_cap_other: 1.50, nso_months: 2, bucket_days: 30,
  sales_lookback_cap_days: 7, new_store_scale_days: 60, steady_state_scale_days: 90,
};

const MRP_FIELD_DEFS = [
  { key: "pbs_fill_threshold", label: "High-fill threshold", group: "achv",
    hint: "PBS_FILL (stock ÷ PBS) above this switches the achievement clamp to the high-fill branch." },
  { key: "achv_floor_pbs_fill", label: "High-fill achv floor", group: "achv",
    hint: "Achievement ratio floor used when PBS_FILL is above the threshold." },
  { key: "achv_floor_default", label: "Steady-state achv floor", group: "achv",
    hint: "Achievement ratio floor used otherwise (steady-state)." },
  { key: "achv_cap_a_grade", label: "A/A+ grade ceiling", group: "achv",
    hint: "Achievement ratio ceiling for A/A+ grade stores (also used for a new store under the high-fill branch)." },
  { key: "achv_cap_other", label: "Other grade ceiling", group: "achv",
    hint: "Achievement ratio ceiling for every other store grade." },
  { key: "nso_months", label: "New-store-opening window (months)", group: "achv",
    hint: "Shared cutoff: gives the achievement clamp its A/A+ ceiling (high-fill branch) AND decides FNL_PBS's new-store branch below." },
  { key: "bucket_days", label: "Projection month length (days)", group: "projection",
    hint: "Width of each of the 6 monthly projection buckets (PROJ_1..PROJ_6) and the spacing between their MC_STR offsets." },
  { key: "sales_lookback_cap_days", label: "Sales lookback cap (days)", group: "projection",
    hint: "Days-since-open is capped at this many days before dividing recent sales into a daily rate." },
  { key: "new_store_scale_days", label: "New-store projection scale (days)", group: "projection",
    hint: "Daily sales rate × this = the new-store / high branch of FNL_PBS's sales-plan projection." },
  { key: "steady_state_scale_days", label: "Steady-state projection scale (days)", group: "projection",
    hint: "SL_2W_Q ÷ 7 × this = the steady-state ceiling FNL_PBS's projection is capped against." },
];

async function renderMrpRulesView() {
  const cfg = await loadConfig(true);
  const body = document.getElementById("mrp-rules-body");
  const spec = cfg.mrp_rules || { enabled: false, ...MRP_VIEW_DEFAULTS };
  cfg.mrp_rules = spec;

  body.innerHTML = "";
  const flowStrip = renderRulesFlowStrip(cfg, "mrp_rules");
  if (flowStrip) body.appendChild(flowStrip);
  body.appendChild(h("h1", {}, "MRP_REQ rules"));
  body.appendChild(h("p", { className: "view-desc" },
    "Replaces the Oracle view CK_A2166.V_MRP_REQ_APPS with a Python recomputation, keyed by store × department × " +
    "display type × article × MRP — one level finer than ARTICLE_REQ. Only 3 new raw tables are fetched (MRP " +
    "allocation, sales targets, last-4wk sales) — the simplest rules engine yet: no peak-summer join, no surge " +
    "factors, and the view's own week-structure join is dead code. REQ = max(FNL_PBS − stock, 0)."));

  const card = h("section", { className: "editor-card" });
  const subtitleEl = h("div", { className: "subtitle" },
    spec.enabled
      ? "ENABLED — Module 1 fetches the 3 new raw tables and computes MRP_REQ in Python."
      : "DISABLED — Module 1 fetches mrp_req directly from the Oracle view (default, unverified path not yet exercised).");
  card.appendChild(h("div", { className: "editor-card-head" },
    h("div", {}, h("h3", {}, "Rules engine"), subtitleEl),
    saveButton(async () => { await saveConfig(cfg); }, card),
  ));
  card.appendChild(editorRow(
    "Enabled",
    "Off = fetch the Oracle view directly (current default). On = recompute from raw tables in Python.",
    toggle(spec.enabled, (v) => {
      spec.enabled = v;
      subtitleEl.textContent = v
        ? "ENABLED — Module 1 fetches the 3 new raw tables and computes MRP_REQ in Python."
        : "DISABLED — Module 1 fetches mrp_req directly from the Oracle view (default, unverified path not yet exercised).";
    })
  ));
  body.appendChild(card);

  const flow = h("div", { className: "doc-flow" });
  const sqlBox = h("textarea", { className: "editor-input sql-preview", spellcheck: "false" });
  const fieldInputs = {};
  let sqlStatus;

  function refreshLogic() {
    flow.innerHTML = "";
    mrpLogicSteps(spec).forEach((s) => flow.appendChild(s));
  }
  function refreshSql() { sqlBox.value = genMrpSql(spec); }
  function fieldsChanged() { refreshLogic(); refreshSql(); }
  function applySqlChanges() {
    const parsed = parseMrpSql(sqlBox.value);
    if (!parsed) {
      sqlStatus.textContent = "Couldn't find any recognized /*marker*/ constants in that SQL — no changes applied.";
      sqlStatus.style.color = "var(--danger)";
      return;
    }
    Object.assign(spec, parsed);
    Object.keys(fieldInputs).forEach((k) => { if (k in parsed) fieldInputs[k].value = spec[k]; });
    fieldsChanged();
    const n = Object.keys(parsed).length;
    sqlStatus.textContent = `Applied ${n} value${n > 1 ? "s" : ""} from SQL. Click Save above to persist.`;
    sqlStatus.style.color = "var(--primary)";
  }

  function fieldGroup(title, groupKey) {
    const groupCard = h("section", { className: "editor-card" });
    groupCard.appendChild(h("h3", {}, title));
    MRP_FIELD_DEFS.filter((f) => f.group === groupKey).forEach((f) => {
      const input = h("input", { className: "editor-input", type: "number", step: "0.05",
        value: spec[f.key] ?? MRP_VIEW_DEFAULTS[f.key] });
      input.style.maxWidth = "120px";
      input.oninput = () => { spec[f.key] = parseFloat(input.value); if (Number.isNaN(spec[f.key])) spec[f.key] = MRP_VIEW_DEFAULTS[f.key]; fieldsChanged(); };
      fieldInputs[f.key] = input;
      groupCard.appendChild(fixedVsEditableRow(f.label, f.hint, MRP_VIEW_DEFAULTS[f.key], input));
    });
    return groupCard;
  }
  body.appendChild(fieldGroup("Achievement ratio", "achv"));
  body.appendChild(fieldGroup("Projection", "projection"));

  body.appendChild(makeDocLogicH2());
  body.appendChild(h("p", { className: "view-desc" },
    "Every stage of CK_A2166.V_MRP_REQ_APPS, mapped to how compute_mrp_req() runs it in Python. Updates live as you edit the fields above or the SQL below."));
  refreshLogic();
  body.appendChild(flow);

  body.appendChild(h("h2", { style: "margin-top:28px;" }, "Generated SQL — review & edit"));
  body.appendChild(h("p", { className: "view-desc" },
    "The real V_MRP_REQ_APPS SQL with your current settings substituted in, each tagged with an inline /*marker*/ comment " +
    "so edits round-trip reliably. Edit a number just before its marker and click \"Apply SQL changes\" to sync it back into the fields " +
    "(and the step-by-step logic) above — this does not run the SQL anywhere, it only edits these 10 settings."));
  const sqlCard = h("section", { className: "editor-card" });
  refreshSql();
  sqlBox.rows = 32;
  sqlBox.style.width = "100%";
  sqlStatus = h("div", { className: "editor-row-hint", style: "margin-top:8px;" });
  const applyBtn = h("button", { type: "button", className: "btn btn-outline btn-sm", style: "margin-top:8px;",
    onclick: applySqlChanges }, "Apply SQL changes");
  sqlCard.appendChild(sqlBox);
  sqlCard.appendChild(applyBtn);
  sqlCard.appendChild(sqlStatus);
  body.appendChild(sqlCard);
}

function mrpLogicSteps(spec) {
  const s = { ...MRP_VIEW_DEFAULTS, ...spec };
  const p = (t) => h("p", { className: "doc-text" }, t);
  const steps = [];

  steps.push(docStep("1", "Base allocation + store lookups (T_BASE)", [
    p("mrp_alloc_raw (← V_MRP_ALLOCATION, pre-filtered to DIVISION IN MENS/LADIES/KIDS) gives PROJ_1..PROJ_6, MC_STR, PBS and stock per store × department × display-type × article × MRP. Left-joined to store_master for OPENING_DATE, STORE_GRADE and DISTRICT. PBS itself is floored at 0 (GREATEST(PBS,0)). No peak-summer override and no surge join here — ATTRIBUTE1 and PROJ_1..PROJ_6 are used exactly as V_MRP_ALLOCATION returns them."),
  ]));

  steps.push(docStep("2", "Sales target flag (T_SL_TGT)", [
    p("mrp_sl_tgt (← V_SL_TGT_MRP) only matters as a match flag — the view hardcodes ACHV_PER=1 for any matched row (STORE_NAME, DEPARTMENT, DISPLAY_TYPE, ARTICLE_NAME, MRP), 0 otherwise."),
  ]));

  steps.push(docStep("3", "Recent sales — 4-week and 3-week maxes (T_WK_SL)", [
    p("mrp_last_4wk_sl (← V_LAST_4WK_SL_ST_MRP) gives SL_7D_Q = max(WK1, WK2, WK3, WK4) — the view's own MAX_SLQ column, which excludes WK5 — and SL_2W_Q = max(WK1, WK2, WK3), a 3-week max used only in the steady-state branch below."),
  ]));

  steps.push(docStep("4", "PBS_ACHV — 6-month weighted projection, with a live WINTER branch", [
    p(`PBS_FILL = ADJ_TTL_STK_Q ÷ PBS (0 if PBS=0). PROJ_1's achievement multiplier: ATTRIBUTE1 ending in " WINTER", OR a NULL/epoch open date, forces it to 1 — unlike ARTICLE_REQ, where the WINTER check only feeds a dead column. Otherwise PBS_FILL > ${s.pbs_fill_threshold} clamps ACHV_PER(=1) into [${s.achv_floor_pbs_fill}, ${s.achv_cap_a_grade} if (opened within ${s.nso_months}mo OR A/A+ grade) else ${s.achv_cap_other}]; else it clamps into [${s.achv_floor_default}, ${s.achv_cap_a_grade} if A/A+ grade else ${s.achv_cap_other}].`),
    p(`PROJ_1..PROJ_6 are NOT surge-adjusted here (no V3_SURGE join). Each is weighted by how many of its ${s.bucket_days} days fall inside the store's current MC_STR cycle, PROJ_1 additionally scaled by the achievement multiplier above. PBS_ACHV = round(sum ÷ ${s.bucket_days}).`),
  ]));

  steps.push(docStep("5", "FNL_PBS — 3-branch CASE, reusing the achievement clamp's new-store cutoff", [
    p(`Zero recent sales (SL_7D_Q = 0) → FNL_PBS = PBS. Otherwise, a daily sales rate is computed as SL_7D_Q ÷ min(days-since-open, ${s.sales_lookback_cap_days}). A store opened within the last ${s.nso_months} months (same cutoff as the achievement clamp, not a separate constant) → FNL_PBS = max(PBS_ACHV, daily-rate × ${s.new_store_scale_days}). Otherwise (steady-state) → FNL_PBS = max(PBS_ACHV, min(daily-rate × ${s.new_store_scale_days}, SL_2W_Q ÷ 7 × ${s.steady_state_scale_days})).`),
    p("Edge case, replicated faithfully: a row with a genuinely NULL (not epoch-placeholder) OPENING_DATE and non-zero SL_7D_Q divides by a NULL days-since-open — FNL_PBS (and REQ) come out blank for that row, exactly like the real view's NULL propagation. FILL_RATE still resolves to 0 via its own fallback."),
  ]));

  steps.push(docStep("6", "REQ + FILL_RATE", [
    p("REQ = max(FNL_PBS − ADJ_TTL_STK_Q, 0). FILL_RATE = ADJ_TTL_STK_Q ÷ FNL_PBS, rounded to 2dp (0 when FNL_PBS = 0 or blank). The view's own USE_ACH, FILL_RATE_RANK and FILL_RATE_BUCKET columns are computed but never read downstream of REQ/FILL_RATE — not replicated. The T_WK_STR CTE (MIN_WK_STR/MAX_WK_STR) is defined in the view but never joined anywhere — dead code, not fetched at all."),
  ]));

  return steps;
}

function genMrpSql(spec) {
  const s = { ...MRP_VIEW_DEFAULTS, ...spec };
  return `-- Generated preview — mirrors CK_A2166.V_MRP_REQ_APPS with your 10
-- settings substituted in, each tagged /*like_this*/ right after its value.
-- Editable: change a number just before its marker and click "Apply SQL
-- changes" to sync it back into the fields above (and the step-by-step
-- logic). Nothing here runs against Oracle — review/edit surface only.
-- NOTE: the view's own T_WK_STR CTE (MIN_WK_STR/MAX_WK_STR) is defined but
-- never joined anywhere downstream — omitted here as genuinely dead code.
-- USE_ACH / FILL_RATE_RANK / FILL_RATE_BUCKET are also omitted — REQ and
-- FILL_RATE don't depend on them.

WITH T_BASE AS ( SELECT B.STORE_GRADE, A.SHRTNAME, B.DISTRICT, A.ATTRIBUTE1, A.DIVISION, A.DEPARTMENT,
    A.DISPLAYTPE, A.ARTICLE_NAME, A.MRP, PROJ_1, PROJ_2, PROJ_3, PROJ_4, PROJ_5, PROJ_6, MC_STR,
    GREATEST(PBS, 0) AS PBS, ADJ_TTL_STK_Q, B.OPENING_DATE
  FROM V_MRP_ALLOCATION A
  LEFT JOIN MISRETAIL.T_STORE_OPENING_DATE B ON A.SHRTNAME = B.STORE_NAME
  WHERE DIVISION IN ('MENS','LADIES','KIDS')
)
,T_SL_TGT AS ( SELECT STORE_NAME, DEPARTMENT, ARTICLE_NAME, DISPLAY_TYPE, MRP, 1 ACHV_PER FROM CK_A2166.V_SL_TGT_MRP )
,T_WK_SL AS ( SELECT STORE_NAME, DEPARTMENT, ARTICLE_NAME, MRP, DISPLAY_TYPE, WK1, WK2, WK3, WK4,
    GREATEST(WK1,WK2,WK3,WK4) AS SL_7D_Q, GREATEST(WK1,WK2,WK3) AS SL_2W_Q
  FROM CK_A2166.V_LAST_4WK_SL_ST_MRP )
,T_MRP_BASE AS ( SELECT A.SHRTNAME STORE_NAME, A.STORE_GRADE, A.DISTRICT ZONE, A.ATTRIBUTE1, A.DEPARTMENT,
    A.DISPLAYTPE DISPLAY_TYPE, A.ARTICLE_NAME, A.MRP, A.MC_STR, A.PBS, A.OPENING_DATE,
    CASE WHEN PBS = 0 THEN 0 ELSE NVL(A.ADJ_TTL_STK_Q / A.PBS, 0) END AS PBS_FILL,
    ROUND( (NVL((A.PROJ_1 * CASE
        WHEN A.ATTRIBUTE1 LIKE '% WINTER' THEN 1
        WHEN A.OPENING_DATE IS NULL OR A.OPENING_DATE = DATE '2000-01-01' THEN 1
        WHEN (CASE WHEN PBS = 0 THEN 0 ELSE NVL(A.ADJ_TTL_STK_Q / A.PBS, 0) END) > ${s.pbs_fill_threshold}${"/*pbs_fill_threshold*/"} THEN
          LEAST(GREATEST(ACHV_PER, ${s.achv_floor_pbs_fill}${"/*achv_floor_pbs_fill*/"}),
            (CASE WHEN A.OPENING_DATE >= ADD_MONTHS(TRUNC(SYSDATE,'MM'), -${s.nso_months}${"/*nso_months*/"}) OR A.STORE_GRADE IN ('A','A+')
                  THEN ${s.achv_cap_a_grade}${"/*achv_cap_a_grade*/"} ELSE ${s.achv_cap_other}${"/*achv_cap_other*/"} END))
        ELSE LEAST(GREATEST(ACHV_PER, ${s.achv_floor_default}${"/*achv_floor_default*/"}),
            (CASE WHEN A.STORE_GRADE IN ('A','A+') THEN ${s.achv_cap_a_grade} ELSE ${s.achv_cap_other} END))
        END), 0) * LEAST(GREATEST(A.MC_STR - 0, 0), ${s.bucket_days}${"/*bucket_days*/"})
      + NVL(A.PROJ_2, 0) * LEAST(GREATEST(A.MC_STR - ${s.bucket_days}, 0), ${s.bucket_days})
      + NVL(A.PROJ_3, 0) * LEAST(GREATEST(A.MC_STR - ${s.bucket_days*2}, 0), ${s.bucket_days})
      + NVL(A.PROJ_4, 0) * LEAST(GREATEST(A.MC_STR - ${s.bucket_days*3}, 0), ${s.bucket_days})
      + NVL(A.PROJ_5, 0) * LEAST(GREATEST(A.MC_STR - ${s.bucket_days*4}, 0), ${s.bucket_days})
      + NVL(A.PROJ_6, 0) * LEAST(GREATEST(A.MC_STR - ${s.bucket_days*5}, 0), ${s.bucket_days})
    ) / ${s.bucket_days}, 0) AS PBS_ACHV,
    NVL(D.ACHV_PER,0) ACHV_PER, NVL(E.SL_7D_Q,0) SL_7D_Q, NVL(E.SL_2W_Q,0) SL_2W_Q
  FROM T_BASE A
  LEFT JOIN T_SL_TGT D ON A.SHRTNAME = D.STORE_NAME AND A.DEPARTMENT = D.DEPARTMENT AND A.DISPLAYTPE = D.DISPLAY_TYPE AND A.ARTICLE_NAME = D.ARTICLE_NAME AND A.MRP = D.MRP
  LEFT JOIN T_WK_SL E ON A.SHRTNAME = E.STORE_NAME AND A.DEPARTMENT = E.DEPARTMENT AND A.DISPLAYTPE = E.DISPLAY_TYPE AND A.ARTICLE_NAME = E.ARTICLE_NAME AND A.MRP = E.MRP
)
,T_BASE_2 AS ( SELECT A.*, CASE
    WHEN SL_7D_Q = 0 THEN PBS
    WHEN TRUNC(OPENING_DATE) >= ADD_MONTHS(TRUNC(SYSDATE,'MM'), -${s.nso_months}) THEN
      GREATEST( PBS_ACHV, (NVL(SL_7D_Q,0) / NULLIF(LEAST(TRUNC(SYSDATE) - TRUNC(OPENING_DATE), ${s.sales_lookback_cap_days}${"/*sales_lookback_cap_days*/"}), 0)) * ${s.new_store_scale_days}${"/*new_store_scale_days*/"} )
    ELSE
      GREATEST( LEAST( (NVL(SL_7D_Q,0) / NULLIF(LEAST(TRUNC(SYSDATE) - TRUNC(OPENING_DATE), ${s.sales_lookback_cap_days}), 0)) * ${s.new_store_scale_days},
                        (SL_2W_Q / 7) * ${s.steady_state_scale_days}${"/*steady_state_scale_days*/"} ), PBS_ACHV )
  END AS FNL_PBS
  FROM T_MRP_BASE A
)
SELECT STORE_NAME, DEPARTMENT, DISPLAY_TYPE, ARTICLE_NAME, MRP, MC_STR, PBS, PBS_FILL, PBS_ACHV, SL_7D_Q, SL_2W_Q, FNL_PBS,
    GREATEST(NVL(FNL_PBS,0) - NVL(ADJ_TTL_STK_Q,0), 0) AS REQ,
    ROUND(NVL(ADJ_TTL_STK_Q / NULLIF(FNL_PBS,0), 0), 2) AS FILL_RATE
FROM T_BASE_2;
`;
}

// Parses all 10 tunable constants back out of an edited SQL block using the
// /*marker*/ comments — same reliable technique as ART_REQ/MC_REQ.
function parseMrpSql(text) {
  const out = {};
  MRP_FIELD_DEFS.forEach((f) => {
    const re = new RegExp("([\\d.]+)\\s*/\\*" + f.key + "\\*/");
    const match = text.match(re);
    if (match) out[f.key] = parseFloat(match[1]);
  });
  return Object.keys(out).length ? out : null;
}

// ---- MRP_REQ rules appendix ----
function fmtMrpRulesDoc(cfg) {
  const spec = cfg.mrp_rules || { enabled: false, ...MRP_VIEW_DEFAULTS };
  const out = [];
  if (!spec.enabled) {
    out.push(h("p", { className: "doc-note" },
      "DISABLED — Module 1 fetches mrp_req directly from CK_A2166.V_MRP_REQ_APPS (current default)."));
    return out;
  }
  const s = { ...MRP_VIEW_DEFAULTS, ...spec };
  out.push(h("p", { className: "doc-text" },
    `ENABLED — Module 1 fetches 3 new raw tables (mrp_alloc_raw, mrp_sl_tgt, mrp_last_4wk_sl) and recomputes MRP_REQ + FILL_RATE in Python. No peak-summer join, no surge factors — the simplest of the 5 rules engines. ` +
    `Achievement multiplier (first month only, forced to 1 for a WINTER attribute or a NULL/epoch open date): high-fill (>${s.pbs_fill_threshold}) clamps to [${s.achv_floor_pbs_fill}, ${s.achv_cap_a_grade}/${s.achv_cap_other}]; steady-state clamps to [${s.achv_floor_default}, ${s.achv_cap_a_grade}/${s.achv_cap_other}]. ` +
    `PBS_ACHV projects PROJ_1..PROJ_6 over ${s.bucket_days}-day buckets. FNL_PBS: zero-sales → PBS; new store (within ${s.nso_months}mo, same cutoff as the achv clamp) → max(PBS_ACHV, daily-rate×${s.new_store_scale_days}); else steady-state → max(PBS_ACHV, min(daily-rate×${s.new_store_scale_days}, SL_2W_Q/7×${s.steady_state_scale_days})). ` +
    `MRP_REQ = max(FNL_PBS − stock, 0).`));
  const goto = h("button", { type: "button", className: "btn btn-outline btn-sm", onclick: () => activateView("mrp-rules") }, "Edit rules →");
  goto.style.marginTop = "10px";
  out.push(goto);
  return out;
}

// ============================================================
//  SZ_REQ rules — Python recompute of V_SZ_REQ_APPS. The only rules engine
//  with NO formula constants to tune: it's a straight stock aggregation
//  joined to a size-contribution table and to ARTICLE_REQ's own FNL_PBS
//  (read from article_req.csv, already computed earlier in the same Module 1
//  run — not re-derived here). Because there's nothing to tune, the SQL
//  preview below is read-only reference material, not an editable/two-way-
//  synced textarea like every other rules page.
// ============================================================
async function renderSzRulesView() {
  const cfg = await loadConfig(true);
  const body = document.getElementById("sz-rules-body");
  const spec = cfg.sz_rules || { enabled: false };
  cfg.sz_rules = spec;

  body.innerHTML = "";
  const flowStrip = renderRulesFlowStrip(cfg, "sz_rules");
  if (flowStrip) body.appendChild(flowStrip);
  body.appendChild(h("h1", {}, "SZ_REQ rules"));
  body.appendChild(h("p", { className: "view-desc" },
    "Replaces the Oracle view CK_A2166.V_SZ_REQ_APPS with a Python recomputation, keyed by store × article × " +
    "display type × size (CAT4) × department. Unlike every other rules page here, there is nothing to tune — " +
    "SZ_REQ is a plain stock aggregation joined to a size-contribution table and to ARTICLE_REQ's own FNL_PBS. " +
    "3 new raw tables are fetched; the 4th input is article_req.csv, already sitting on disk from earlier in the " +
    "same Module 1 run. REQ = max(FNL_PBS × MC_CONTRIBUTION − stock, 0)."));

  const card = h("section", { className: "editor-card" });
  const subtitleEl = h("div", { className: "subtitle" },
    spec.enabled
      ? "ENABLED — Module 1 fetches the 3 new raw tables and computes SZ_REQ in Python."
      : "DISABLED — Module 1 fetches size_req directly from the Oracle view (default, unverified path not yet exercised).");
  card.appendChild(h("div", { className: "editor-card-head" },
    h("div", {}, h("h3", {}, "Rules engine"), subtitleEl),
    saveButton(async () => { await saveConfig(cfg); }, card),
  ));
  card.appendChild(editorRow(
    "Enabled",
    "Off = fetch the Oracle view directly (current default). On = recompute from raw tables + article_req.csv in Python.",
    toggle(spec.enabled, (v) => {
      spec.enabled = v;
      subtitleEl.textContent = v
        ? "ENABLED — Module 1 fetches the 3 new raw tables and computes SZ_REQ in Python."
        : "DISABLED — Module 1 fetches size_req directly from the Oracle view (default, unverified path not yet exercised).";
    })
  ));
  body.appendChild(card);

  body.appendChild(makeDocLogicH2());
  body.appendChild(h("p", { className: "view-desc" },
    "Every stage of CK_A2166.V_SZ_REQ_APPS, mapped to how compute_sz_req() runs it in Python."));
  const flow = h("div", { className: "doc-flow" });
  szLogicSteps().forEach((s) => flow.appendChild(s));
  body.appendChild(flow);

  body.appendChild(h("h2", { style: "margin-top:28px;" }, "Reference SQL"));
  body.appendChild(h("p", { className: "view-desc" },
    "The real V_SZ_REQ_APPS SQL, for reference only — there are no tunable constants here, so unlike every other " +
    "rules page this preview is read-only (no /*marker*/ round-trip, nothing to apply back)."));
  const sqlCard = h("section", { className: "editor-card" });
  const sqlBox = h("textarea", { className: "editor-input sql-preview", spellcheck: "false", readOnly: true });
  sqlBox.value = SZ_REFERENCE_SQL;
  sqlBox.rows = 26;
  sqlBox.style.width = "100%";
  sqlCard.appendChild(sqlBox);
  body.appendChild(sqlCard);
}

function szLogicSteps() {
  const p = (t) => h("p", { className: "doc-text" }, t);
  const steps = [];

  steps.push(docStep("1", "Stock aggregation (ALLOC_SUMMARY)", [
    p("sz_alloc_summary (← MISRETAIL.T_ALLOCATION_FOR_ALL_DIVISION JOIN ITEM_MV, pre-aggregated in SQL) sums STK_Q, ADJ_STK_Q, PACK_PEND_Q, TO_Q, IN_TRANSIT_Q (and their total, TOTAL_Q) plus MTD/LM sales, grouped to store × article × display-type × CAT4 (size)."),
  ]));

  steps.push(docStep("2", "Store × size universe (ST_SZ_BASE / BASE_SZ)", [
    p("sz_store_base (← DISTINCT rows of ST_SZ_MSTR) is the full store × article × display-type × CAT4 universe — every size a store should be evaluated for, whether or not it currently has stock. Left-joined to the stock aggregation above (a miss NVLs every stock/sales column to 0)."),
  ]));

  steps.push(docStep("3", "Article-level PBS, restricted to size-relevant departments (FINAL_S)", [
    p("article_req.csv — already computed earlier in this Module 1 run, whichever path produced it (the Oracle view or ARTICLE_REQ's own rules engine) — is filtered down to SECTION IN ('M_LOWER','M_SHIRTS') OR DEPARTMENT IN ('LW_L_JEANS','LW_L_TROUSER'), a fixed set (SZ_ELIGIBLE_SECTIONS / SZ_ELIGIBLE_DEPARTMENTS in steps.py), then joined onto the store × size grain on (ARTICLE_NAME, DISPLAY_TYPE, STORE_NAME, DEPARTMENT). A store/article/department combination outside that fixed set never gets an article-level FNL_PBS at all — it falls back to 0."),
  ]));

  steps.push(docStep("4", "Size contribution + final REQ (SIZE_PBS)", [
    p("sz_size_grid (← MISRETAIL.T_SANTOSH_SIZE_GRID) gives MC_CONTRIBUTION — this size's share of the article's total demand — matched on (ARTICLE_NAME, DISPLAY_TYPE, STORE_NAME, CAT4, DEPARTMENT). A miss defaults to 0."),
    p("SZ_PBS = article-level FNL_PBS × MC_CONTRIBUTION. SZ_REQ = max(SZ_PBS − TTL stock, 0). Both fall back to 0 whenever the article-level join in step 3 didn't match — matching the real view's NVL(...,0) wrapping."),
  ]));

  return steps;
}

const SZ_REFERENCE_SQL = `WITH ALLOC_SUMMARY AS (
  SELECT A.STORE_NAME, I.ATTRIBUTE1, I.DIVISION, I.SECTION, I.DEPARTMENT, I.ARTICLE_NAME,
      I.INVITEM_UDFSTRING06 DISPLAY_TYPE, I.CAT4,
      SUM(A.STK_Q) AS STK_Q, SUM(A.ADJ_STK_Q) AS ADJ_STK_Q,
      SUM(A.PACK_PEND_Q) AS PACK_PEND_Q, SUM(A.TO_Q) AS TO_Q, SUM(A.IN_TRANSIT_Q) AS IN_TRANSIT_Q,
      SUM(A.STK_Q + A.PACK_PEND_Q + A.TO_Q + A.IN_TRANSIT_Q) AS TOTAL_Q,
      SUM(A.MTD_SL_Q) AS MTD_SL_Q, SUM(A.LM_SL_Q) AS LM_SL_Q
  FROM MISRETAIL.T_ALLOCATION_FOR_ALL_DIVISION A
  JOIN ssrk.ITEM_MV I ON I.ICODE = A.BARCODE
  GROUP BY A.STORE_NAME, I.ATTRIBUTE1, I.DIVISION, I.SECTION, I.DEPARTMENT, I.ARTICLE_NAME, I.INVITEM_UDFSTRING06, I.CAT4
)
,ST_SZ_BASE AS ( SELECT DISTINCT ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, ARTICLE_NAME, DISPLAY_TYPE, CAT4,
    STORE_NAME, OPENING_DATE, STATE, STORE_STATUS, DISTRICT, AREA, STORE_GRADE, MC_LISTING FROM ST_SZ_MSTR )
,BASE_SZ AS ( SELECT C.*, NVL(A.MTD_SL_Q,0) AS MTD, NVL(A.LM_SL_Q,0) AS LM,
    NVL(A.STK_Q,0) AS STK, NVL(A.ADJ_STK_Q,0) AS ADJ_STK, NVL(A.PACK_PEND_Q,0) AS PRD, NVL(A.TO_Q,0) AS STO,
    NVL(A.IN_TRANSIT_Q,0) AS INTR, NVL(A.TOTAL_Q,0) AS TTL
  FROM ST_SZ_BASE C LEFT JOIN ALLOC_SUMMARY A
    ON A.STORE_NAME=C.STORE_NAME AND A.ARTICLE_NAME=C.ARTICLE_NAME AND A.DISPLAY_TYPE=C.DISPLAY_TYPE AND A.CAT4=C.CAT4
)
,FINAL_S AS ( SELECT * FROM CK_A2166.V_ART_REQ_APPS
    WHERE (SECTION IN ('M_LOWER','M_SHIRTS') OR DEPARTMENT IN ('LW_L_JEANS','LW_L_TROUSER')) )
,SIZE_PBS AS ( SELECT A.*, B.MC_STR AS ART_STR, B.PBS, ROUND(NVL(B.FNL_PBS,0),0) AS FNL_PBS,
    NVL(C.MC_CONTRIBUTION,0) AS MC_CONTRIBUTION,
    NVL(ROUND(B.FNL_PBS * NVL(C.MC_CONTRIBUTION,0), 2), 0) AS SZ_PBS,
    NVL(ROUND(GREATEST(B.FNL_PBS * NVL(C.MC_CONTRIBUTION,0) - NVL(A.TTL,0), 0), 2), 0) AS SZ_REQ
  FROM BASE_SZ A
  LEFT JOIN FINAL_S B ON B.ARTICLE_NAME=A.ARTICLE_NAME AND B.DISPLAY_TYPE=A.DISPLAY_TYPE AND B.STORE_NAME=A.STORE_NAME AND B.DEPARTMENT=A.DEPARTMENT
  LEFT JOIN MISRETAIL.T_SANTOSH_SIZE_GRID C ON C.ARTICLE_NAME=A.ARTICLE_NAME AND C.DISPLAY_TYPE=A.DISPLAY_TYPE AND C.STORE_NAME=A.STORE_NAME AND C.CAT4=A.CAT4 AND C.DEPARTMENT=A.DEPARTMENT
)
SELECT ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, ARTICLE_NAME, DISPLAY_TYPE, CAT4, STORE_NAME, OPENING_DATE,
    STATE, STORE_STATUS, DISTRICT, AREA, STORE_GRADE, MC_LISTING, MTD, LM, STK, ADJ_STK, PRD, STO, INTR, TTL,
    ART_STR, PBS, FNL_PBS, MC_CONTRIBUTION, SZ_PBS, SZ_REQ
FROM SIZE_PBS;
`;

// ---- SZ_REQ rules appendix ----
function fmtSzRulesDoc(cfg) {
  const spec = cfg.sz_rules || { enabled: false };
  const out = [];
  if (!spec.enabled) {
    out.push(h("p", { className: "doc-note" },
      "DISABLED — Module 1 fetches size_req directly from CK_A2166.V_SZ_REQ_APPS (current default)."));
    return out;
  }
  out.push(h("p", { className: "doc-text" },
    "ENABLED — Module 1 fetches 3 new raw tables (sz_alloc_summary, sz_store_base, sz_size_grid) and recomputes SZ_REQ in Python, composed on top of article_req.csv (already computed earlier in this run). No tunable constants — the only rules engine without any. " +
    "ARTICLE_REQ rows are restricted to SECTION IN ('M_LOWER','M_SHIRTS') OR DEPARTMENT IN ('LW_L_JEANS','LW_L_TROUSER') before joining. " +
    "SZ_PBS = FNL_PBS × MC_CONTRIBUTION (a size's share of the article's demand). SZ_REQ = max(SZ_PBS − stock, 0)."));
  const goto = h("button", { type: "button", className: "btn btn-outline btn-sm", onclick: () => activateView("sz-rules") }, "Edit rules →");
  goto.style.marginTop = "10px";
  out.push(goto);
  return out;
}

// ============================================================
//  Base-view rules engines — V_GRC / V_ALLOCATION / V_WH_STOCK /
//  V_LAST_4WK_SL_ST_ICODE / V_STORE_ICODE_BLOCK_LIST. None of these have
//  formula constants — same read-only-SQL treatment as SZ_REQ, driven off
//  one shared def object per view instead of near-identical copy-pasted
//  render functions.
// ============================================================
const BASE_RULES_DEFS = {
  grc: {
    view: "grc-rules", bodyId: "grc-rules-body", cfgKey: "grc_rules",
    title: "V_GRC rules", viewSql: "CK_A2166.V_GRC",
    feeds: "Module 2's grid-building step",
    outFile: "grc.csv", tableCount: 1,
    rawList: "grc2_raw",
    summary: "Replaces CK_A2166.V_GRC with a direct read of its own base table. Only 1 new raw table. The app's \"grc\" " +
      "query only ever selects BARCODE and GRC_Q — both of which the view takes straight from its own base table with " +
      "no transformation, so bypassing the view changes nothing. The view's LEFT JOINs to ITEM_MV and SITE_MASTER " +
      "contribute zero columns this app reads and are dropped entirely, not replicated.",
    steps: () => [
      docStep("1", "One filtered SELECT off the base table (no joins needed)", [
        h("p", { className: "doc-text" }, "grc2_raw reads MISRETAIL.\"CUBE$PURCHASE\" directly: WHERE CUBENAME='GRC_ANA' AND SITECODE=123 AND ENTRY_DATE ≥ today−2 — the view's own WHERE plus the app's own date filter, combined into one query. BARCODE and ENTRY_QTY (aliased GRC_Q) are selected as-is."),
      ]),
      docStep("2", "The view's ITEM_MV / SITE_MASTER joins — verified dead for this app", [
        h("p", { className: "doc-text" }, "V_GRC LEFT JOINs ssrk.ITEM_MV (for ATTRIBUTE1/DIVISION/.../CAT1-6/etc.) and MISRETAIL.SITE_MASTER (joined on SITECODE, no columns from it even selected in the view's own final SELECT). The app's \"grc\" query never selects any of the ITEM_MV columns either — only BARCODE and GRC_Q — so neither join changes this dataset's output and both are skipped."),
      ]),
      docStep("3", "Straight through as grc.csv", [
        h("p", { className: "doc-text" }, "No Python transform needed — grc2_raw's 2 columns already match what grc.csv needs, so it's written through unchanged."),
      ]),
    ],
    referenceSql: `-- The real CK_A2166.V_GRC (for reference — this app only ever needs
-- BARCODE and GRC_Q from it, both sourced from P alone):
SELECT P.SITECODE, P.ENTRY_NO GRC_NO, P.ENTRY_DATE GRC_DATE, P.GATE_ENTRY_NO, P.GATE_ENTRY_DATE,
    P.ORDER_NO PO_NO, P.ORDER_DATE PO_DATE, P.STOCK_POINT,
    I.ATTRIBUTE1, I.DIVISION, I.SECTION, I.DEPARTMENT, I.ARTICLE_NAME, I.MRP, I.CAT1, I.CAT2, I.CAT3, I.CAT4, I.CAT5, I.CAT6,
    I.LAST_IN_RATE, I.DESC1, I.DESC2, I.DESC3, I.DESC4, I.DESC5, I.DESC6, I.INVITEM_UDFSTRING06 DISPLAY_TYPE, I.INVITEM_UDFSTRING03 SEASON,
    P.BARCODE, P.ENTRY_QTY AS GRC_Q, GRSAMT, CHGAMT, NETAMT, CHGAMT_INCLUDEDINCOST, EFFAMT_INCLUDEDINCOST
FROM MISRETAIL."CUBE$PURCHASE" P
LEFT JOIN ssrk.ITEM_MV I ON P.BARCODE = I.ICODE
LEFT JOIN MISRETAIL.SITE_MASTER S ON S.SITECODE = P.SITECODE
WHERE CUBENAME='GRC_ANA' AND P.SITECODE=123;

-- What this app actually runs today (view-based):
-- SELECT BARCODE, GRC_Q FROM CK_A2166.V_GRC WHERE GRC_DATE >= TRUNC(SYSDATE-2,'DD')

-- grc2_raw — the bypass, verified equivalent (BARCODE/GRC_Q/GRC_DATE all
-- resolve to P's own columns, so the two dead joins above are dropped):
SELECT BARCODE, ENTRY_QTY AS GRC_Q
FROM MISRETAIL."CUBE$PURCHASE"
WHERE CUBENAME='GRC_ANA' AND SITECODE=123 AND ENTRY_DATE >= TRUNC(SYSDATE-2,'DD');
`,
  },
  alloc: {
    view: "alloc-rules", bodyId: "alloc-rules-body", cfgKey: "alloc_rules",
    title: "V_ALLOCATION rules", viewSql: "CK_A2166.V_ALLOCATION",
    feeds: "SPARKY_REQ's sparky_stock and BARCODE_REQ's barcode_alloc_raw",
    outFile: "v_allocation.csv", tableCount: 3,
    rawList: "alloc_base_raw, alloc_td_sto_raw, alloc_item_mv",
    summary: "Replaces CK_A2166.V_ALLOCATION with a Python recomputation, keyed by store × barcode. 3 new raw tables. " +
      "A FULL OUTER JOIN combines today's store stock/sales with today's pending transfer-in quantity, then joins item master. " +
      "SZ_GRP maps CAT4 (size) to INFANT/JR/SR/KD for non-MENS/LADIES divisions via a ~90-entry fixed lookup (case-sensitive, matching Oracle's default string comparison) — MENS/LADIES pass CAT4 straight through.",
    steps: () => [
      docStep("1", "Store stock/sales + today's pending transfers (T_BASE / T_TD_STO)", [
        h("p", { className: "doc-text" }, "alloc_base_raw (← T_ALLOCATION_FOR_ALL_DIVISION, LOCATION='STORE') gives per-barcode stock and sales. alloc_td_sto_raw (← CUBE$SALORD, filtered to today's Transfer Order rows from warehouse 123) is joined to store_master on SITE_CODE to resolve STORE_NAME, then summed to TD_TO_Q per store × barcode."),
      ]),
      docStep("2", "FULL OUTER JOIN + item master (T_ALLOCATION)", [
        h("p", { className: "doc-text" }, "The two sources are combined with a full outer join on (STORE_NAME, BARCODE) — a barcode with a pending transfer but no stock row still gets a row. Left-joined to alloc_item_mv (← ssrk.ITEM_MV) for ATTRIBUTE1, DIVISION, DEPARTMENT, ARTICLE_NAME, CAT1..CAT6, etc."),
      ]),
      docStep("3", "SZ_GRP — the fixed size-group lookup", [
        h("p", { className: "doc-text" }, "MENS/LADIES divisions pass CAT4 straight through as SZ_GRP. Every other division (mainly KIDS) maps CAT4 into INFANT / JR / SR via 3 fixed sets of ~20-50 literal size strings each (ALLOCATION_SZ_GRP_INFANT/JR/SR in steps.py) — anything unmatched falls to 'KD'. Comparison is case-sensitive, matching the source lists' deliberately mixed casing."),
      ]),
      docStep("4", "Totals + derived datasets", [
        h("p", { className: "doc-text" }, "ADJ_TTL_STK_Q and TTL_STK_Q sum their component quantities plus TD_TO_Q. sparky_stock (derive_sparky_stock) filters to DIVISION='MENS' AND CAT2='SPARKY'; barcode_alloc_raw (derive_barcode_alloc_raw) takes the barcode-grain stock columns with no filter."),
      ]),
    ],
    referenceSql: `WITH T_BASE AS ( SELECT STORE_NAME, BARCODE, STK_Q AS ADJ_STK_Q, ADJ_IN_TRANSIT_Q ADJ_INTR_Q, ADJ_PACK_PEND_Q ADJ_PRD_Q, ADJ_TO_Q,
    ADJ_STK_Q AS STK_Q, IN_TRANSIT_Q INTR_Q, PACK_PEND_Q PRD_Q, TO_Q, LM_SL_Q, LM_SL_V, MTD_SL_Q, MTD_SL_V
  FROM MISRETAIL.T_ALLOCATION_FOR_ALL_DIVISION WHERE LOCATION='STORE' )
,T_TD_STO AS ( SELECT STORE_NAME, BARCODE, SUM(PENDING_ON_ORIGINAL_QTY) AS TD_TO_Q FROM MISRETAIL.CUBE$SALORD A
    LEFT JOIN MISRETAIL.T_STORE_OPENING_DATE B ON A.ADMSITE_CODE_DES=B.SITE_CODE
    WHERE CUBE_CODE=25 AND ORDER_TYPE='Transfer Order' AND ADMSITE_CODE_SRC=123 AND TRUNC(SO_DATE)=TRUNC(SYSDATE)
    GROUP BY STORE_NAME, BARCODE )
,T_ALLOCATION AS ( SELECT NVL(A.STORE_NAME,B.STORE_NAME) STORE_NAME, NVL(A.BARCODE,B.BARCODE) BARCODE,
    ADJ_STK_Q, ADJ_INTR_Q, ADJ_PRD_Q, ADJ_TO_Q, STK_Q, INTR_Q, PRD_Q, TO_Q, LM_SL_Q, LM_SL_V, MTD_SL_Q, MTD_SL_V,
    NVL(B.TD_TO_Q,0) TD_TO_Q FROM T_BASE A FULL OUTER JOIN T_TD_STO B ON A.STORE_NAME=B.STORE_NAME AND A.BARCODE=B.BARCODE )
SELECT A.STORE_NAME, A.BARCODE, B.ATTRIBUTE1, B.DIVISION, B.SECTION, B.INVITEM_UDFSTRING06 DISPLAY_TYPE,
    B.DEPARTMENT, B.ARTICLE_NAME, B.MRP, B.INVITEM_UDFSTRING03 SEASON, B.INVITEM_UDFNUM01 TABLE_NO,
    B.CAT1, B.CAT2, B.CAT3, B.CAT4,
    CASE WHEN DIVISION IN ('MENS','LADIES') THEN CAT4
         WHEN CAT4 IN (/* ~26 INFANT size strings */) THEN 'INFANT'
         WHEN CAT4 IN (/* ~48 JR size strings */) THEN 'JR'
         WHEN CAT4 IN (/* ~18 SR size strings */) THEN 'SR'
         ELSE 'KD' END AS SZ_GRP,
    B.CAT5, B.CAT6, B.DESC1, B.DESC2, B.DESC3, B.DESC4, B.DESC5, B.DESC6, B.LAST_IN_RATE,
    NVL(A.ADJ_STK_Q,0) ADJ_STK_Q, NVL(A.ADJ_INTR_Q,0) ADJ_INTR_Q, NVL(A.ADJ_PRD_Q,0) ADJ_PRD_Q, NVL(A.ADJ_TO_Q,0) ADJ_TO_Q,
    NVL((A.ADJ_STK_Q + A.ADJ_INTR_Q + A.ADJ_PRD_Q + A.ADJ_TO_Q + TD_TO_Q),0) ADJ_TTL_STK_Q,
    NVL(A.STK_Q,0) STK_Q, NVL(A.INTR_Q,0) INTR_Q, NVL(A.PRD_Q,0) PRD_Q, NVL(A.TO_Q,0) TO_Q, NVL(A.TD_TO_Q,0) TD_TO_Q,
    NVL((A.STK_Q + A.INTR_Q + A.PRD_Q + A.TO_Q + TD_TO_Q), 0) TTL_STK_Q,
    NVL(A.LM_SL_Q,0) LM_SL_Q, NVL(A.LM_SL_V,0) LM_SL_V, NVL(A.MTD_SL_Q,0) MTD_SL_Q, NVL(A.MTD_SL_V,0) MTD_SL_V
FROM T_ALLOCATION A LEFT JOIN ssrk.ITEM_MV B ON A.BARCODE=B.ICODE;
-- Full ~90-entry INFANT/JR/SR string lists omitted here for length — see
-- ALLOCATION_SZ_GRP_INFANT / _JR / _SR in pipeline/steps.py for the exact values.
`,
  },
  whStock: {
    view: "wh-stock-rules", bodyId: "wh-stock-rules-body", cfgKey: "wh_stock_rules",
    title: "V_WH_STOCK rules", viewSql: "CK_A2166.V_WH_STOCK",
    feeds: "BARCODE_REQ's barcode_stock_raw",
    outFile: "v_wh_stock.csv", tableCount: 2,
    rawList: "wh_stk_report_raw, wh_item_mv",
    summary: "Replaces CK_A2166.V_WH_STOCK with a Python recomputation, keyed by sitecode × barcode × stockpoint. 2 new raw tables. " +
      "wh_stk_report_raw does the 5-bucket stock pivot (GRC/MSA/ALLOC/WMS/REST_DC) and the HAVING filter in SQL, exactly like the view's own T_DC_BASE_STK CTE — including its quirk of grouping by STOCKPOINT itself, so each output row only has ONE bucket populated. CAT / DISPLAY_TYPE / CONCEPT / COLOR are derived in Python after joining item master.",
    steps: () => [
      docStep("1", "Grouped stock pivot, done in SQL (T_DC_BASE_STK)", [
        h("p", { className: "doc-text" }, "wh_stk_report_raw replicates the view's own GROUP BY/HAVING exactly: grouped by (ICODE, STOCKPOINT, DIVISION, SECTION, DEPARTMENT, ARTICLE_NAME, ATTRIBUTE1, CAT2, SITECODE), sitecode IN (123,420), with 5 conditional SUMs (GRC_Q/MSA_Q/ALLOC_Q/WMS_Q/REST_DC_Q) — since STOCKPOINT is itself a group-by key, only the bucket matching that row's own stockpoint is ever non-zero. HAVING SUM(stock where stockpoint≠'PACKAGE')>0 drops PACKAGE-stockpoint rows entirely (their conditional SUM is NULL) and any non-positive-total group."),
      ]),
      docStep("2", "CAT + item master join", [
        h("p", { className: "doc-text" }, "CAT = 'APPS' for MENS/LADIES/KIDS, 'RETAIL' for RETAIL, 'NT' for NON-TRADING/FIXED ASSETS/DND, else 'GM'. wh_item_mv (← ssrk.ITEM_MV, CAT2 deliberately excluded — the view always reads CAT2 from the stock table, never item master) is left-joined on ICODE for DISPLAY_TYPE (TABLE/NON_TABLE), TABLE_NO, MRP, CAT1/CAT3..CAT6, DESC1..DESC6, SEASON."),
      ]),
      docStep("3", "CONCEPT / COLOR + derived barcode_stock_raw", [
        h("p", { className: "doc-text" }, "CONCEPT = MRP | CAT3 | CAT5 | DESC1 | CAT2. COLOR = DESC2|CAT1. barcode_stock_raw (derive_barcode_stock_raw) filters to CAT='APPS' AND GRC_Q>0, matching the original query's WHERE clause."),
      ]),
    ],
    referenceSql: `WITH T_DC_BASE_STK AS (
    SELECT DISTINCT ICODE, STOCKPOINT, DIVISION, SECTION, DEPARTMENT, ARTICLE_NAME, ATTRIBUTE1, CAT2, sitecode,
        NVL(SUM(CASE WHEN STOCKPOINT IN('01-REC-KHTWS','01-REC-FRKNGR') THEN STOCK_QTY END),0) AS GRC_Q,
        NVL(SUM(CASE WHEN STOCKPOINT='02-MSA-KHTWS' THEN STOCK_QTY END),0) AS MSA_Q,
        NVL(SUM(CASE WHEN STOCKPOINT IN('03-ALLOCATED-KHTWS','03-ALLOCATED-FRKNGR') THEN STOCK_QTY END),0) AS ALLOC_Q,
        NVL(SUM(CASE WHEN STOCKPOINT='WMS Stock point' THEN STOCK_QTY END),0) AS WMS_Q,
        NVL(SUM(CASE WHEN STOCKPOINT NOT IN ('01-REC-FRKNGR','WMS Stock point','01-REC-KHTWS','02-MSA-KHTWS','03-ALLOCATED-KHTWS','03-ALLOCATED-FRKNGR','PACKAGE') THEN STOCK_QTY END),0) AS REST_DC_Q
    FROM MISRETAIL.T_STK_REPORT_DC_STOCK WHERE sitecode IN (123,420)
    GROUP BY ICODE, STOCKPOINT, DIVISION, SECTION, DEPARTMENT, ARTICLE_NAME, ATTRIBUTE1, CAT2, sitecode
    HAVING SUM(CASE WHEN STOCKPOINT<>'PACKAGE' THEN STOCK_QTY END) > 0
)
SELECT sitecode, A.ICODE, A.ATTRIBUTE1,
    CASE WHEN A.DIVISION IN ('MENS','LADIES','KIDS') THEN 'APPS' WHEN A.DIVISION='RETAIL' THEN 'RETAIL'
         WHEN A.DIVISION IN ('NON-TRADING','FIXED ASSETS','DND') THEN 'NT' ELSE 'GM' END AS CAT,
    A.DIVISION, A.SECTION, A.DEPARTMENT, A.ARTICLE_NAME,
    CASE WHEN B.INVITEM_UDFSTRING06='TABLE' THEN 'TABLE' ELSE 'NON_TABLE' END AS DISPLAY_TYPE,
    NVL(B.INVITEM_UDFNUM01,0) TABLE_NO, B.MRP, A.CAT2, B.CAT4, B.CAT6, B.CAT3, B.CAT5, B.CAT1,
    B.DESC1, B.DESC2, B.DESC3, B.DESC4, B.DESC5, B.DESC6, SUBSTR(B.INVITEM_UDFSTRING03,1,4) SEASON,
    (B.MRP||' | '||B.CAT3||' | '||B.CAT5||' | '||B.DESC1||' | '||A.CAT2) CONCEPT, B.DESC2||'|'||B.CAT1 COLOR,
    GRC_Q, MSA_Q, ALLOC_Q, WMS_Q, REST_DC_Q
FROM T_DC_BASE_STK A LEFT JOIN ssrk.ITEM_MV B ON A.ICODE=B.ICODE;
`,
  },
  wkSlIcode: {
    view: "wk-sl-icode-rules", bodyId: "wk-sl-icode-rules-body", cfgKey: "wk_sl_icode_rules",
    title: "V_LAST_4WK_SL_ST_ICODE rules", viewSql: "CK_A2166.V_LAST_4WK_SL_ST_ICODE",
    feeds: "BARCODE_REQ's barcode_last_wk_sl",
    outFile: "v_last_4wk_sl_icode.csv", tableCount: 2,
    rawList: "wk_sl_icode_sales_raw, wk_sl_icode_item_mv",
    summary: "Replaces CK_A2166.V_LAST_4WK_SL_ST_ICODE with a Python recomputation, keyed by store × department × display type × article × MRP × barcode over a rolling 5-week window. 2 new raw tables. " +
      "Note: WK1's window ends at yesterday (SYSDATE−1), not today — a sale dated today falls in none of the 5 buckets, same as the real view.",
    steps: () => [
      docStep("1", "Sales + item + store joins", [
        h("p", { className: "doc-text" }, "wk_sl_icode_sales_raw (← T_CUSTOM_COGS, BILLDATE ≥ today−30) is INNER joined to wk_sl_icode_item_mv (← ssrk.ITEM_MV, pre-filtered to DIVISION IN MENS/LADIES/KIDS) on BARCODE — a sale for a barcode outside those divisions is dropped. INNER joined to store_master on SITECODE=SITE_CODE to resolve STORE_NAME."),
      ]),
      docStep("2", "5-week bucketing (DATE_FILTER)", [
        h("p", { className: "doc-text" }, "For level 1..5: WK<level> covers [today−7×level, today−7×(level−1)−1] — so WK1 is [today−7, today−1]. Today's own date is deliberately excluded from every bucket (matches the real view; not a bug). A sale row outside all 5 windows is dropped."),
      ]),
      docStep("3", "Aggregation + MAX_SLQ/MAX_WEEK", [
        h("p", { className: "doc-text" }, "Grouped to STORE_NAME × DEPARTMENT × DISPLAY_TYPE × ARTICLE_NAME × MRP × BARCODE, summing CUSTOM_SL_Q per week bucket → WK1..WK5. MAX_SLQ = max(WK1..WK5); MAX_WEEK is the earliest week among ties (matching the SQL's sequential WHEN chain). barcode_last_wk_sl (derive_barcode_last_wk_sl) keeps only STORE_NAME, BARCODE, MAX_SLQ."),
      ]),
    ],
    referenceSql: `WITH DATE_FILTER AS ( SELECT 'WK'||LEVEL AS WK_NM, TRUNC(SYSDATE)-(7*LEVEL) AS START_DATE, TRUNC(SYSDATE)-(7*(LEVEL-1))-1 AS END_DATE
    FROM DUAL CONNECT BY LEVEL <= 5 )
,BASE_DATA AS ( SELECT DF.WK_NM, SL.BILLDATE, SL.SITECODE, D.STORE_NAME, SL.BARCODE, C.DEPARTMENT,
        CASE WHEN C.INVITEM_UDFSTRING06='TABLE' THEN 'TABLE' ELSE 'NON_TABLE' END AS DISPLAY_TYPE,
        C.ARTICLE_NAME, C.MRP, SL.CUSTOM_SL_Q SALE_QTY
    FROM MISRETAIL.T_CUSTOM_COGS SL JOIN ssrk.ITEM_MV C ON C.ICODE=SL.BARCODE
    JOIN MISRETAIL.T_STORE_OPENING_DATE D ON D.SITE_CODE=SL.SITECODE
    JOIN DATE_FILTER DF ON SL.BILLDATE BETWEEN DF.START_DATE AND DF.END_DATE
    WHERE C.DIVISION IN ('MENS','LADIES','KIDS') AND SL.BILLDATE >= TRUNC(SYSDATE) - 30 )
,AGG AS ( SELECT STORE_NAME, DEPARTMENT, DISPLAY_TYPE, ARTICLE_NAME, MRP, BARCODE,
        SUM(CASE WHEN WK_NM='WK1' THEN SALE_QTY ELSE 0 END) WK1,
        SUM(CASE WHEN WK_NM='WK2' THEN SALE_QTY ELSE 0 END) WK2,
        SUM(CASE WHEN WK_NM='WK3' THEN SALE_QTY ELSE 0 END) WK3,
        SUM(CASE WHEN WK_NM='WK4' THEN SALE_QTY ELSE 0 END) WK4,
        SUM(CASE WHEN WK_NM='WK5' THEN SALE_QTY ELSE 0 END) WK5
    FROM BASE_DATA GROUP BY STORE_NAME,DEPARTMENT,DISPLAY_TYPE,ARTICLE_NAME,MRP, BARCODE )
SELECT STORE_NAME, DEPARTMENT, DISPLAY_TYPE, ARTICLE_NAME, MRP, BARCODE, WK1,WK2,WK3,WK4,WK5,
    GREATEST(WK1,WK2,WK3,WK4,WK5) AS MAX_SLQ,
    CASE WHEN WK1=GREATEST(WK1,WK2,WK3,WK4,WK5) THEN 'WK1' WHEN WK2=GREATEST(WK1,WK2,WK3,WK4,WK5) THEN 'WK2'
         WHEN WK3=GREATEST(WK1,WK2,WK3,WK4,WK5) THEN 'WK3' WHEN WK4=GREATEST(WK1,WK2,WK3,WK4,WK5) THEN 'WK4'
         ELSE 'WK5' END AS MAX_WEEK
FROM AGG;
`,
  },
  blockList: {
    view: "block-list-rules", bodyId: "block-list-rules-body", cfgKey: "block_list_rules",
    title: "V_STORE_ICODE_BLOCK_LIST rules", viewSql: "CK_A2166.V_STORE_ICODE_BLOCK_LIST",
    feeds: "BARCODE_REQ's barcode_sku_hold",
    outFile: "v_store_icode_block_list.csv", tableCount: 1,
    rawList: "block_list_raw",
    summary: "Replaces CK_A2166.V_STORE_ICODE_BLOCK_LIST with a Python recomputation. Only 1 new raw table — the whole view is one join. " +
      "The view's own ST_SKU_LIST value is always 'N' (BRCD_LIST is a literal 0 in its subquery, so its CASE never takes the 'Y' branch) — compute_barcode_req only checks whether a (STORE, ICODE) row exists at all, not the value, so this is genuinely just an existence lookup.",
    steps: () => [
      docStep("1", "The whole view is one join, done in SQL", [
        h("p", { className: "doc-text" }, "block_list_raw replicates T_DLT_STR JOIN T_DLT_ICODE JOIN ADMSITE JOIN T_DLT_BAR, filtered to STR_DLT_ID >= 22, producing (STORE, ICODE) pairs — every barcode blocked at every store in that delisting group."),
      ]),
      docStep("2", "Existence = blocked", [
        h("p", { className: "doc-text" }, "compute_store_icode_block_list drops duplicates and adds a constant ST_SKU_LIST='N' column purely for column-shape parity — downstream (compute_barcode_req) only checks base[\"ST_SKU_LIST\"].notna() after a LEFT JOIN, i.e. whether a (STORE, ICODE) row matched at all. barcode_sku_hold (derive_barcode_sku_hold) passes the 3 columns through unchanged."),
      ]),
    ],
    referenceSql: `SELECT STORE, ICODE, CASE WHEN BRCD_LIST=0 THEN 'N' ELSE 'Y' END AS ST_SKU_LIST FROM (
    SELECT K.SHRTNAME AS STORE, I.ICODE, 0 AS BRCD_LIST
    FROM MISRETAIL.T_DLT_STR S
    JOIN MISRETAIL.T_DLT_ICODE I ON S.STR_DLT_ID = I.ICODE_DLT_ID
    JOIN ADMSITE K ON S.STR_CODE = K.CODE
    JOIN MISRETAIL.T_DLT_BAR B ON S.STR_DLT_ID = B.DLT_ID
    WHERE S.STR_DLT_ID >= 22
);
-- BRCD_LIST is a literal 0 above, so ST_SKU_LIST is ALWAYS 'N' — the CASE's
-- 'Y' branch is dead code. Only row existence matters downstream.
`,
  },
  allocLevel: {
    view: "alloc-level-rules", bodyId: "alloc-level-rules-body", cfgKey: "alloc_level_rules",
    title: "V_ALLOCATION_LEVEL rules", viewSql: "CK_A2166.V_ALLOCATION_LEVEL",
    feeds: "OPTION_REQ's option_alloc_level",
    outFile: "v_allocation_level.csv", tableCount: 2,
    rawList: "alloc_level_item_raw, alloc_level_tgt_raw",
    summary: "Replaces CK_A2166.V_ALLOCATION_LEVEL with a Python recomputation. The real view computes a lot more than this — a ~90-entry SZ_GRP size lookup, a CONCEPT_NEW string builder, and a SIZE_GROUP lookup via T_LAXMI_SIZE_GROUP — all dead code from this app's perspective: SZ_GRP and CONCEPT_NEW are dropped by the view's OWN column projection before its final SELECT, and CONCEPT/SIZE_GROUP/MRP_SZ_GP_KEY, while present in the final SELECT, are never read by option_alloc_level's own query. What's genuinely needed is a 25-branch ALLOCATION_OPTION CASE keyed off OPTION_LEVEL text.",
    steps: () => [
      docStep("1", "Item columns + OPTION_LEVEL lookup", [
        h("p", { className: "doc-text" }, "alloc_level_item_raw (← ssrk.ITEM_MV, DIVISION IN LADIES/MENS/KIDS) gives the item columns the ALLOCATION_OPTION formula needs — ARTICLE_NAME, CAT2, CAT4, CAT6, DESC1, DESC2, DESC3, TABLE_NO — even though most never appear in the final output on their own. alloc_level_tgt_raw (← REPORT.T_ALLOCATION_LEVEL, PERIOD='LEVEL_09') gives OPTION_LEVEL per (DEPARTMENT, DISPLAY_TYPE), left-joined onto every item."),
      ]),
      docStep("2", "ALLOCATION_OPTION — 25-branch CASE on OPTION_LEVEL text", [
        h("p", { className: "doc-text" }, "Each OPTION_LEVEL value (e.g. 'DISPLAY_TYPE,MC,MRP,CAT2,DESC3,TABLE_NO') names a different subset of columns to '|'-join into the key — from just (DISPLAY_TYPE, DEPARTMENT) up to 6 components. Two OPTION_LEVEL spellings ('...,ART,...' and '...,ARTICLE_NAME,...') map to the same template. Falls back to (DISPLAY_TYPE, DEPARTMENT, MRP) when OPTION_LEVEL matches nothing above — the same shape as one of the 25 branches, reached whenever the department has no matching OPTION_LEVEL row at all."),
      ]),
      docStep("3", "Derived dataset", [
        h("p", { className: "doc-text" }, "option_alloc_level (derive_option_alloc_level) keeps only the 10 columns OPTION_REQ's own query ever selected: ICODE, ATTRIBUTE1, DIVISION, SECTION, DISPLAY_TYPE, DEPARTMENT, MRP, SEASON, OPTION_LEVEL, ALLOCATION_OPTION."),
      ]),
    ],
    referenceSql: `WITH T_ALLOCATION_LVL AS (SELECT DEPARTMENT, DISPLAY_TYPE, PERIOD, START_DATE, END_DATE, OPTION_LEVEL
    FROM REPORT.T_ALLOCATION_LEVEL WHERE PERIOD='LEVEL_09')
,T_ITEM AS ( SELECT ICODE, ATTRIBUTE1, DIVISION, SECTION,
    CASE WHEN INVITEM_UDFSTRING06='TABLE' THEN 'TABLE' ELSE 'NON_TABLE' END AS DISPLAY_TYPE,
    DEPARTMENT, ARTICLE_NAME, MRP, SUBSTR(INVITEM_UDFSTRING03,1,4) AS SEASON, INVITEM_UDFNUM01 TABLE_NO,
    CAT2, CAT4, CAT6, DESC1, DESC2, DESC3
    FROM SSRK.ITEM_MV WHERE DIVISION IN ('LADIES','MENS','KIDS') )
,T_ITEM_ALLOCATION_LVL AS (SELECT A.*, B.OPTION_LEVEL FROM T_ITEM A
    LEFT JOIN T_ALLOCATION_LVL B ON A.DEPARTMENT=B.DEPARTMENT AND A.DISPLAY_TYPE=B.DISPLAY_TYPE)
SELECT A.*, CASE
    WHEN OPTION_LEVEL='DISPLAY_TYPE,MC' THEN DISPLAY_TYPE||' | '||DEPARTMENT
    WHEN OPTION_LEVEL IN ('DISPLAY_TYPE,MC,ART','DISPLAY_TYPE,MC,ARTICLE_NAME') THEN DISPLAY_TYPE||' | '||DEPARTMENT||' | '||ARTICLE_NAME
    -- ... 22 more branches, each naming a different column subset (CAT4, DESC2, CAT2+DESC3,
    -- CAT4+CAT2+DESC3, BIG1=CAT6, MRP+CAT2+DESC1+TABLE_NO, etc.) — see
    -- _ALLOCATION_OPTION_TEMPLATES in steps.py for the exact, faithfully-replicated list.
    ELSE DISPLAY_TYPE||' | '||DEPARTMENT||' | '||MRP
  END AS ALLOCATION_OPTION
FROM T_ITEM_ALLOCATION_LVL A;
-- SZ_GRP / CONCEPT / CONCEPT_NEW / SIZE_GROUP / MRP_SZ_GP_KEY omitted — all
-- dead code from this app's perspective (see summary above).
`,
  },
};

async function renderBaseRulesView(def) {
  const cfg = await loadConfig(true);
  const body = document.getElementById(def.bodyId);
  const spec = cfg[def.cfgKey] || { enabled: false };
  cfg[def.cfgKey] = spec;

  body.innerHTML = "";
  const flowStrip = renderRulesFlowStrip(cfg, def.cfgKey);
  if (flowStrip) body.appendChild(flowStrip);
  body.appendChild(h("h1", {}, def.title));
  body.appendChild(h("p", { className: "view-desc" }, def.summary));

  const card = h("section", { className: "editor-card" });
  const subtitleEl = h("div", { className: "subtitle" },
    spec.enabled
      ? `ENABLED — Module 1 fetches ${def.tableCount} new raw table${def.tableCount > 1 ? "s" : ""} and computes ${def.outFile} in Python; ${def.feeds} derive from it instead of a fresh Oracle SELECT.`
      : `DISABLED — ${def.feeds} still read directly from ${def.viewSql} (default, unverified path not yet exercised).`);
  card.appendChild(h("div", { className: "editor-card-head" },
    h("div", {}, h("h3", {}, "Rules engine"), subtitleEl),
    saveButton(async () => { await saveConfig(cfg); }, card),
  ));
  card.appendChild(editorRow(
    "Enabled",
    `Off = ${def.feeds} keep reading ${def.viewSql} directly (current default). On = compute ${def.outFile} in Python and derive from it instead.`,
    toggle(spec.enabled, (v) => {
      spec.enabled = v;
      subtitleEl.textContent = v
        ? `ENABLED — Module 1 fetches ${def.tableCount} new raw table${def.tableCount > 1 ? "s" : ""} and computes ${def.outFile} in Python; ${def.feeds} derive from it instead of a fresh Oracle SELECT.`
        : `DISABLED — ${def.feeds} still read directly from ${def.viewSql} (default, unverified path not yet exercised).`;
    })
  ));
  body.appendChild(card);

  body.appendChild(makeDocLogicH2());
  body.appendChild(h("p", { className: "view-desc" }, `Every stage of ${def.viewSql}, mapped to how the Python compute function runs it. Raw tables: ${def.rawList}.`));
  const flow = h("div", { className: "doc-flow" });
  def.steps().forEach((s) => flow.appendChild(s));
  body.appendChild(flow);

  body.appendChild(h("h2", { style: "margin-top:28px;" }, "Reference SQL"));
  body.appendChild(h("p", { className: "view-desc" },
    `The real ${def.viewSql} SQL, for reference only — there are no tunable constants here, so this preview is read-only.`));
  const sqlCard = h("section", { className: "editor-card" });
  const sqlBox = h("textarea", { className: "editor-input sql-preview", spellcheck: "false", readOnly: true });
  sqlBox.value = def.referenceSql;
  sqlBox.rows = 24;
  sqlBox.style.width = "100%";
  sqlCard.appendChild(sqlBox);
  body.appendChild(sqlCard);
}

function fmtBaseRulesDoc(def, cfg) {
  const spec = cfg[def.cfgKey] || { enabled: false };
  const out = [];
  if (!spec.enabled) {
    out.push(h("p", { className: "doc-note" },
      `DISABLED — ${def.feeds} still read directly from ${def.viewSql} (current default).`));
    return out;
  }
  out.push(h("p", { className: "doc-text" },
    `ENABLED — Module 1 fetches ${def.tableCount} new raw table${def.tableCount > 1 ? "s" : ""} (${def.rawList}) and computes ${def.outFile} in Python. ${def.feeds} derive from it instead of a fresh Oracle SELECT. No tunable constants.`));
  const goto = h("button", { type: "button", className: "btn btn-outline btn-sm", onclick: () => activateView(def.view) }, "Edit rules →");
  goto.style.marginTop = "10px";
  out.push(goto);
  return out;
}

// ============================================================
//  ART chain-2 rules — V_PROJ_ART / V_PBS_ART / V_ST_STK_ART / ST_ART_MSTR /
//  V_ART_ALLOCATION / V_SL_TGT_ART / V_LAST_4WK_SL_ST_ART. The views
//  ARTICLE_REQ's own raw fetches (art_alloc_raw, art_sl_tgt, art_last_4wk_sl)
//  still hit as live Oracle views. One shared toggle covers the whole
//  7-view chain — they're never useful independently. V_PROJ_ART/
//  V_ST_STK_ART/ST_ART_MSTR are mechanical (fetched as one faithful SQL
//  query each); V_PBS_ART/V_ART_ALLOCATION/V_SL_TGT_ART/
//  V_LAST_4WK_SL_ST_ART are real formulas, computed in Python. Only one
//  tunable constant: the PBS bucket width.
// ============================================================
const ART2_VIEW_DEFAULTS = { bucket_days: 30 };

async function renderArt2RulesView() {
  const cfg = await loadConfig(true);
  const body = document.getElementById("art2-rules-body");
  const spec = cfg.art2_rules || { enabled: false, ...ART2_VIEW_DEFAULTS };
  cfg.art2_rules = spec;

  body.innerHTML = "";
  const flowStrip = renderRulesFlowStrip(cfg, "art2_rules");
  if (flowStrip) body.appendChild(flowStrip);
  body.appendChild(h("h1", {}, "ART chain-2 rules"));
  body.appendChild(h("p", { className: "view-desc" },
    "Replaces 7 Oracle views ARTICLE_REQ's own raw fetches still hit directly — V_PROJ_ART, V_PBS_ART, V_ST_STK_ART, " +
    "ST_ART_MSTR, V_ART_ALLOCATION, V_SL_TGT_ART, V_LAST_4WK_SL_ST_ART — with a Python recomputation. One shared toggle: " +
    "these views are never useful on their own, only together, feeding art_alloc_raw / art_sl_tgt / art_last_4wk_sl. " +
    "8 new raw tables. Completes ARTICLE_REQ's self-containment (art_rules already removed the article_req-view dependency; " +
    "this removes its raw-fetch view dependencies too)."));

  const card = h("section", { className: "editor-card" });
  const subtitleEl = h("div", { className: "subtitle" },
    spec.enabled
      ? "ENABLED — Module 1 fetches 8 new raw tables and computes the 4-view chain in Python; art_alloc_raw/art_sl_tgt/art_last_4wk_sl derive from it."
      : "DISABLED — art_alloc_raw/art_sl_tgt/art_last_4wk_sl still read directly from V_ART_ALLOCATION/V_SL_TGT_ART/V_LAST_4WK_SL_ST_ART (default, unverified path not yet exercised).");
  card.appendChild(h("div", { className: "editor-card-head" },
    h("div", {}, h("h3", {}, "Rules engine"), subtitleEl),
    saveButton(async () => { await saveConfig(cfg); }, card),
  ));
  card.appendChild(editorRow(
    "Enabled",
    "Off = art_alloc_raw/art_sl_tgt/art_last_4wk_sl keep reading their Oracle views directly (current default). On = compute the whole chain in Python.",
    toggle(spec.enabled, (v) => {
      spec.enabled = v;
      subtitleEl.textContent = v
        ? "ENABLED — Module 1 fetches 8 new raw tables and computes the 4-view chain in Python; art_alloc_raw/art_sl_tgt/art_last_4wk_sl derive from it."
        : "DISABLED — art_alloc_raw/art_sl_tgt/art_last_4wk_sl still read directly from V_ART_ALLOCATION/V_SL_TGT_ART/V_LAST_4WK_SL_ST_ART (default, unverified path not yet exercised).";
    })
  ));
  body.appendChild(card);

  const fieldCard = h("section", { className: "editor-card" });
  fieldCard.appendChild(h("h3", {}, "Projection"));
  const bucketInput = h("input", { className: "editor-input", type: "number", step: "1",
    value: spec.bucket_days ?? ART2_VIEW_DEFAULTS.bucket_days });
  bucketInput.style.maxWidth = "120px";
  bucketInput.oninput = () => {
    spec.bucket_days = parseFloat(bucketInput.value);
    if (Number.isNaN(spec.bucket_days)) spec.bucket_days = ART2_VIEW_DEFAULTS.bucket_days;
  };
  fieldCard.appendChild(fixedVsEditableRow(
    "Projection month length (days)",
    "Width of each of V_PBS_ART's 6 monthly projection buckets, and the spacing between their MC_STR offsets.",
    ART2_VIEW_DEFAULTS.bucket_days, bucketInput));
  body.appendChild(fieldCard);

  body.appendChild(makeDocLogicH2());
  const flow = h("div", { className: "doc-flow" });
  const p = (t) => h("p", { className: "doc-text" }, t);
  flow.appendChild(docStep("1", "V_PROJ_ART, V_ST_STK_ART, ST_ART_MSTR — mechanical, fetched as-is", [
    p("a2_proj_raw, a2_st_stk_raw, a2_store_mstr_raw each replicate their real view's GROUP BY / WHERE / UNION ALL verbatim in one SQL query — no per-row formula, so nothing to compute in Python for these three. ST_ART_MSTR's own UNION ALL clones a synthetic 'CKSPL-WH-KHETAWAS' warehouse row from store 'ALC'."),
  ]));
  flow.appendChild(docStep("2", "V_PBS_ART — 6-month weighted projection (compute_pbs)", [
    p("a2_mc_str (← T_AUTO_MC_STR_DEPT) gives NEW_BGT_STR (MC_STR), joined to a2_proj_raw on (STORE, DEPARTMENT, INVITEM_UDFSTRING06). No achievement clamp here — unlike ARTICLE_REQ's own PBS_ACHV, this is a plain weighted sum: each PROJ_i weighted by how many of its bucket_days days fall inside the store's current MC_STR cycle, then divided by bucket_days. Left NaN when the MC_STR join misses, matching Oracle NULL propagation through GREATEST/LEAST — NVL'd to 0 one stage later."),
  ]));
  flow.appendChild(docStep("3", "V_ART_ALLOCATION — combine store × article universe with PBS + stock (compute_allocation_combine)", [
    p("ST_ART_MSTR's store × article universe is LEFT JOINed to the PBS projection and to a2_st_stk_raw's stock/sales, both NVL'd to 0 on a miss — including PBS here. mc_listing_filter (already fetched unconditionally in Module 1) is reused for MC_LISTING. TTL_STK_Q / ADJ_TTL_STK_Q are summed here, not inside a2_st_stk_raw."),
  ]));
  flow.appendChild(docStep("4", "V_SL_TGT_ART — targets vs. sales, this month to yesterday (compute_sl_tgt)", [
    p("a2_tgt_raw and a2_sale_raw each pre-aggregate this-month-to-yesterday sums in SQL, then FULL OUTER JOIN on (STORE_NAME, DISPLAY_TYPE, DEPARTMENT, ARTICLE_NAME). ACHV_PER = SL_V ÷ TGT_V (0 when TGT_V is 0 or missing). NOTE: a2_sale_raw's DISPLAY_TYPE is V_SALE's raw INVITEM_UDFSTRING06 passthrough — not normalized to TABLE/NON_TABLE like ST_ART_MSTR's — replicated exactly, not fixed."),
  ]));
  flow.appendChild(docStep("5", "V_LAST_4WK_SL_ST_ART — 5-week sales at article grain (compute_last_4wk_sl_grain)", [
    p("Same week-bucketing as V_LAST_4WK_SL_ST_ICODE/MRP (WK1 = [today−7, today−1], today itself excluded), but at STORE × DEPARTMENT × DISPLAY_TYPE × ARTICLE_NAME grain — no BARCODE dimension, and no division filter on the item join (unlike the ICODE variant). MAX_SLQ = max(WK1..WK5) for this variant specifically (MRP uses WK1..WK4, MC uses WK1..WK3 — a real per-view difference, not an oversight)."),
  ]));
  flow.appendChild(docStep("6", "Derived datasets", [
    p("art_alloc_raw (derive_art_alloc_raw) filters V_ART_ALLOCATION to DIVISION IN MENS/LADIES/KIDS. art_sl_tgt and art_last_4wk_sl (derive_art_sl_tgt / derive_art_last_4wk_sl) pass their column subsets straight through — matching the original queries exactly."),
  ]));
  body.appendChild(flow);
}

// ---- ART chain-2 rules appendix ----
function fmtArt2RulesDoc(cfg) {
  const spec = cfg.art2_rules || { enabled: false, ...ART2_VIEW_DEFAULTS };
  const out = [];
  if (!spec.enabled) {
    out.push(h("p", { className: "doc-note" },
      "DISABLED — art_alloc_raw/art_sl_tgt/art_last_4wk_sl still read directly from V_ART_ALLOCATION/V_SL_TGT_ART/V_LAST_4WK_SL_ST_ART (current default)."));
    return out;
  }
  const s = { ...ART2_VIEW_DEFAULTS, ...spec };
  out.push(h("p", { className: "doc-text" },
    `ENABLED — Module 1 fetches 8 new raw tables (a2_proj_raw, a2_mc_str, a2_st_stk_raw, a2_store_mstr_raw, a2_tgt_raw, a2_sale_raw, a2_last4wk_sales_raw, a2_last4wk_item_mv) and computes V_PBS_ART/V_ART_ALLOCATION/V_SL_TGT_ART/V_LAST_4WK_SL_ST_ART in Python (V_PROJ_ART/V_ST_STK_ART/ST_ART_MSTR are mechanical, fetched as-is). ` +
    `PBS projects over ${s.bucket_days}-day buckets, no achievement clamp. art_alloc_raw/art_sl_tgt/art_last_4wk_sl derive from the results instead of a fresh Oracle SELECT.`));
  const goto = h("button", { type: "button", className: "btn btn-outline btn-sm", onclick: () => activateView("art2-rules") }, "Edit rules →");
  goto.style.marginTop = "10px";
  out.push(goto);
  return out;
}

// ============================================================
//  MC chain-2 rules — V_PROJ_MC / V_PBS_MC / V_ST_STK_MC / ST_MC_MSTR /
//  V_MC_ALLOCATION / V_SL_TGT_MC / V_LAST_4WK_SL_ST_MC. Same shape as ART
//  chain-2 (see that comment) — feeds mc_alloc_raw / mc_sl_tgt /
//  mc_last_4wk_sl instead of those hitting Oracle views. No ARTICLE_NAME
//  grain (department-level only). MAX_SLQ uses only WK1..WK3 here (the real
//  view's own "--CHANGE" comment — not the WK1..WK5/WK1..WK4 used by
//  ART/MRP respectively).
// ============================================================
const MC2_VIEW_DEFAULTS = { bucket_days: 30 };

async function renderMc2RulesView() {
  const cfg = await loadConfig(true);
  const body = document.getElementById("mc2-rules-body");
  const spec = cfg.mc2_rules || { enabled: false, ...MC2_VIEW_DEFAULTS };
  cfg.mc2_rules = spec;

  body.innerHTML = "";
  const flowStrip = renderRulesFlowStrip(cfg, "mc2_rules");
  if (flowStrip) body.appendChild(flowStrip);
  body.appendChild(h("h1", {}, "MC chain-2 rules"));
  body.appendChild(h("p", { className: "view-desc" },
    "Replaces 7 Oracle views MC_REQ's own raw fetches still hit directly — V_PROJ_MC, V_PBS_MC, V_ST_STK_MC, " +
    "ST_MC_MSTR, V_MC_ALLOCATION, V_SL_TGT_MC, V_LAST_4WK_SL_ST_MC — with a Python recomputation. One shared toggle, " +
    "8 new raw tables. Completes MC_REQ's self-containment. No ARTICLE_NAME grain — department-level only."));

  const card = h("section", { className: "editor-card" });
  const subtitleEl = h("div", { className: "subtitle" },
    spec.enabled
      ? "ENABLED — Module 1 fetches 8 new raw tables and computes the 4-view chain in Python; mc_alloc_raw/mc_sl_tgt/mc_last_4wk_sl derive from it."
      : "DISABLED — mc_alloc_raw/mc_sl_tgt/mc_last_4wk_sl still read directly from V_MC_ALLOCATION/V_SL_TGT_MC/V_LAST_4WK_SL_ST_MC (default, unverified path not yet exercised).");
  card.appendChild(h("div", { className: "editor-card-head" },
    h("div", {}, h("h3", {}, "Rules engine"), subtitleEl),
    saveButton(async () => { await saveConfig(cfg); }, card),
  ));
  card.appendChild(editorRow(
    "Enabled",
    "Off = mc_alloc_raw/mc_sl_tgt/mc_last_4wk_sl keep reading their Oracle views directly (current default). On = compute the whole chain in Python.",
    toggle(spec.enabled, (v) => {
      spec.enabled = v;
      subtitleEl.textContent = v
        ? "ENABLED — Module 1 fetches 8 new raw tables and computes the 4-view chain in Python; mc_alloc_raw/mc_sl_tgt/mc_last_4wk_sl derive from it."
        : "DISABLED — mc_alloc_raw/mc_sl_tgt/mc_last_4wk_sl still read directly from V_MC_ALLOCATION/V_SL_TGT_MC/V_LAST_4WK_SL_ST_MC (default, unverified path not yet exercised).";
    })
  ));
  body.appendChild(card);

  const fieldCard = h("section", { className: "editor-card" });
  fieldCard.appendChild(h("h3", {}, "Projection"));
  const bucketInput = h("input", { className: "editor-input", type: "number", step: "1",
    value: spec.bucket_days ?? MC2_VIEW_DEFAULTS.bucket_days });
  bucketInput.style.maxWidth = "120px";
  bucketInput.oninput = () => {
    spec.bucket_days = parseFloat(bucketInput.value);
    if (Number.isNaN(spec.bucket_days)) spec.bucket_days = MC2_VIEW_DEFAULTS.bucket_days;
  };
  fieldCard.appendChild(fixedVsEditableRow(
    "Projection month length (days)",
    "Width of each of V_PBS_MC's 6 monthly projection buckets, and the spacing between their MC_STR offsets.",
    MC2_VIEW_DEFAULTS.bucket_days, bucketInput));
  body.appendChild(fieldCard);

  body.appendChild(makeDocLogicH2());
  const flow = h("div", { className: "doc-flow" });
  const p = (t) => h("p", { className: "doc-text" }, t);
  flow.appendChild(docStep("1", "V_PROJ_MC, V_ST_STK_MC, ST_MC_MSTR — mechanical, fetched as-is", [
    p("mc2_proj_raw, mc2_st_stk_raw, mc2_store_mstr_raw each replicate their real view's GROUP BY / WHERE / UNION ALL verbatim in one SQL query. ST_MC_MSTR normalizes DISPLAYTPE to TABLE/NON_TABLE (unlike ST_ART_MSTR, which passes it through as-is) and folds the warehouse-store condition into its main WHERE (OR SHRTNAME='CKSPL-WH-KHETAWAS') rather than a separate UNION ALL source filter — both real, faithfully replicated differences from ART's version."),
  ]));
  flow.appendChild(docStep("2", "V_PBS_MC — 6-month weighted projection (compute_pbs)", [
    p("Identical formula to V_PBS_ART's — same compute_pbs() function, just with no ARTICLE_NAME grain."),
  ]));
  flow.appendChild(docStep("3", "V_MC_ALLOCATION — combine (compute_allocation_combine)", [
    p("Same 3-way LEFT JOIN + NVL(...,0) as V_ART_ALLOCATION, at department grain."),
  ]));
  flow.appendChild(docStep("4", "V_SL_TGT_MC — targets vs. sales (compute_sl_tgt)", [
    p("Same FULL OUTER JOIN + ACHV_PER ratio as V_SL_TGT_ART, this month to yesterday, department grain."),
  ]));
  flow.appendChild(docStep("5", "V_LAST_4WK_SL_ST_MC — 3-week sales at department grain (compute_last_4wk_sl_grain)", [
    p("Same week-bucketing as the ART/MRP variants, but MAX_SLQ = max(WK1, WK2, WK3) only — the real view's own \"--CHANGE\" comment marks this as a deliberate departure from the 5-week/4-week max used elsewhere. MAX_WEEK still compares against the full 5-week max."),
  ]));
  flow.appendChild(docStep("6", "Derived datasets", [
    p("mc_alloc_raw (derive_mc_alloc_raw) filters V_MC_ALLOCATION to DIVISION IN MENS/LADIES/KIDS. mc_sl_tgt and mc_last_4wk_sl pass their column subsets straight through."),
  ]));
  body.appendChild(flow);
}

// ---- MC chain-2 rules appendix ----
function fmtMc2RulesDoc(cfg) {
  const spec = cfg.mc2_rules || { enabled: false, ...MC2_VIEW_DEFAULTS };
  const out = [];
  if (!spec.enabled) {
    out.push(h("p", { className: "doc-note" },
      "DISABLED — mc_alloc_raw/mc_sl_tgt/mc_last_4wk_sl still read directly from V_MC_ALLOCATION/V_SL_TGT_MC/V_LAST_4WK_SL_ST_MC (current default)."));
    return out;
  }
  const s = { ...MC2_VIEW_DEFAULTS, ...spec };
  out.push(h("p", { className: "doc-text" },
    `ENABLED — Module 1 fetches 8 new raw tables (mc2_proj_raw, mc2_mc_str, mc2_st_stk_raw, mc2_store_mstr_raw, mc2_tgt_raw, mc2_sale_raw, mc2_last4wk_sales_raw, mc2_last4wk_item_mv) and computes V_PBS_MC/V_MC_ALLOCATION/V_SL_TGT_MC/V_LAST_4WK_SL_ST_MC in Python (V_PROJ_MC/V_ST_STK_MC/ST_MC_MSTR are mechanical, fetched as-is). ` +
    `PBS projects over ${s.bucket_days}-day buckets, no achievement clamp. MAX_SLQ uses only WK1..WK3. mc_alloc_raw/mc_sl_tgt/mc_last_4wk_sl derive from the results instead of a fresh Oracle SELECT.`));
  const goto = h("button", { type: "button", className: "btn btn-outline btn-sm", onclick: () => activateView("mc2-rules") }, "Edit rules →");
  goto.style.marginTop = "10px";
  out.push(goto);
  return out;
}

// ============================================================
//  MRP chain-2 rules — V_PROJ_MRP / V_PBS_MRP / V_ST_STK_MRP / ST_MRP_MSTR /
//  V_MRP_ALLOCATION / V_SL_TGT_MRP / V_LAST_4WK_SL_ST_MRP. Same shape as
//  ART/MC chain-2 — feeds mrp_alloc_raw / mrp_sl_tgt / mrp_last_4wk_sl.
//  ARTICLE_NAME + MRP grain. Two real, faithfully-replicated quirks in the
//  production views (see the pipeline_config.py query comments and
//  steps.py's ST_MRP_MSTR note): V_ST_STK_MRP has NO "WHERE LOCATION='STORE'"
//  filter (every location counted, not just stores), and ST_MRP_MSTR's own
//  warehouse-row UNION ALL branch has a genuine column-order bug — for the
//  synthetic 'CKSPL-WH-KHETAWAS' row, the view's DIVISION/SECTION/
//  DEPARTMENT/ARTICLE_NAME/DISPLAYTPE columns are each shifted by one
//  position (only SHRTNAME and RSP/MRP land correctly). This looks like an
//  unintentional production bug, but is replicated exactly as Oracle's own
//  positional UNION ALL would produce it — worth flagging to whoever owns
//  that view.
// ============================================================
const MRP2_VIEW_DEFAULTS = { bucket_days: 30 };

async function renderMrp2RulesView() {
  const cfg = await loadConfig(true);
  const body = document.getElementById("mrp2-rules-body");
  const spec = cfg.mrp2_rules || { enabled: false, ...MRP2_VIEW_DEFAULTS };
  cfg.mrp2_rules = spec;

  body.innerHTML = "";
  const flowStrip = renderRulesFlowStrip(cfg, "mrp2_rules");
  if (flowStrip) body.appendChild(flowStrip);
  body.appendChild(h("h1", {}, "MRP chain-2 rules"));
  body.appendChild(h("p", { className: "view-desc" },
    "Replaces 7 Oracle views MRP_REQ's own raw fetches still hit directly — V_PROJ_MRP, V_PBS_MRP, V_ST_STK_MRP, " +
    "ST_MRP_MSTR, V_MRP_ALLOCATION, V_SL_TGT_MRP, V_LAST_4WK_SL_ST_MRP — with a Python recomputation. One shared toggle, " +
    "8 new raw tables. ARTICLE_NAME + MRP grain. Two real production quirks are replicated exactly, not fixed — see the " +
    "step-by-step logic below."));

  const card = h("section", { className: "editor-card" });
  const subtitleEl = h("div", { className: "subtitle" },
    spec.enabled
      ? "ENABLED — Module 1 fetches 8 new raw tables and computes the 4-view chain in Python; mrp_alloc_raw/mrp_sl_tgt/mrp_last_4wk_sl derive from it."
      : "DISABLED — mrp_alloc_raw/mrp_sl_tgt/mrp_last_4wk_sl still read directly from V_MRP_ALLOCATION/V_SL_TGT_MRP/V_LAST_4WK_SL_ST_MRP (default, unverified path not yet exercised).");
  card.appendChild(h("div", { className: "editor-card-head" },
    h("div", {}, h("h3", {}, "Rules engine"), subtitleEl),
    saveButton(async () => { await saveConfig(cfg); }, card),
  ));
  card.appendChild(editorRow(
    "Enabled",
    "Off = mrp_alloc_raw/mrp_sl_tgt/mrp_last_4wk_sl keep reading their Oracle views directly (current default). On = compute the whole chain in Python.",
    toggle(spec.enabled, (v) => {
      spec.enabled = v;
      subtitleEl.textContent = v
        ? "ENABLED — Module 1 fetches 8 new raw tables and computes the 4-view chain in Python; mrp_alloc_raw/mrp_sl_tgt/mrp_last_4wk_sl derive from it."
        : "DISABLED — mrp_alloc_raw/mrp_sl_tgt/mrp_last_4wk_sl still read directly from V_MRP_ALLOCATION/V_SL_TGT_MRP/V_LAST_4WK_SL_ST_MRP (default, unverified path not yet exercised).";
    })
  ));
  body.appendChild(card);

  const fieldCard = h("section", { className: "editor-card" });
  fieldCard.appendChild(h("h3", {}, "Projection"));
  const bucketInput = h("input", { className: "editor-input", type: "number", step: "1",
    value: spec.bucket_days ?? MRP2_VIEW_DEFAULTS.bucket_days });
  bucketInput.style.maxWidth = "120px";
  bucketInput.oninput = () => {
    spec.bucket_days = parseFloat(bucketInput.value);
    if (Number.isNaN(spec.bucket_days)) spec.bucket_days = MRP2_VIEW_DEFAULTS.bucket_days;
  };
  fieldCard.appendChild(fixedVsEditableRow(
    "Projection month length (days)",
    "Width of each of V_PBS_MRP's 6 monthly projection buckets, and the spacing between their MC_STR offsets.",
    MRP2_VIEW_DEFAULTS.bucket_days, bucketInput));
  body.appendChild(fieldCard);

  body.appendChild(makeDocLogicH2());
  const flow = h("div", { className: "doc-flow" });
  const p = (t) => h("p", { className: "doc-text" }, t);
  const n = (t) => h("p", { className: "doc-note" }, t);
  flow.appendChild(docStep("1", "V_PROJ_MRP, V_ST_STK_MRP, ST_MRP_MSTR — mechanical, fetched as-is", [
    p("mrp2_proj_raw, mrp2_st_stk_raw, mrp2_store_mstr_raw each replicate their real view's GROUP BY / WHERE / UNION ALL verbatim in one SQL query, at ARTICLE_NAME + MRP grain."),
    n("V_ST_STK_MRP has NO \"WHERE LOCATION='STORE'\" filter — unlike its ART/MC siblings, every location in T_ALLOCATION_FOR_ALL_DIVISION is summed in, not just stores. Replicated exactly."),
    n("ST_MRP_MSTR's warehouse-row UNION ALL branch has a genuine column-order bug in the production view: its SELECT list order doesn't match the first branch's, so Oracle's positional UNION ALL shifts DIVISION/SECTION/DEPARTMENT/ARTICLE_NAME/DISPLAYTPE by one column for the synthetic 'CKSPL-WH-KHETAWAS' row (only SHRTNAME and RSP/MRP land correctly). This is replicated exactly — it's very likely an unintentional bug worth flagging to whoever owns that view, but not something to silently \"fix\" here."),
  ]));
  flow.appendChild(docStep("2", "V_PBS_MRP — 6-month weighted projection (compute_pbs)", [
    p("Identical formula to V_PBS_ART/V_PBS_MC — same compute_pbs() function."),
  ]));
  flow.appendChild(docStep("3", "V_MRP_ALLOCATION — combine (compute_allocation_combine)", [
    p("Same 3-way LEFT JOIN + NVL(...,0) as V_ART_ALLOCATION/V_MC_ALLOCATION, at ARTICLE_NAME + MRP grain. MRP is normalized to numeric before every merge that uses it as a join key (_normalize_mrp helper) — it arrives from two different source columns (ST_MRP_MSTR's RSP vs ITEM_MV's own MRP) that could format differently after a CSV round-trip."),
  ]));
  flow.appendChild(docStep("4", "V_SL_TGT_MRP — targets vs. sales (compute_sl_tgt)", [
    p("Same FULL OUTER JOIN + ACHV_PER ratio as V_SL_TGT_ART/MC, at ARTICLE_NAME + MRP grain. The real view casts MRP via TO_NUMBER(TRIM(MRP)) and filters with REGEXP_LIKE to a numeric pattern before grouping — replicated in mrp2_tgt_raw's and mrp2_sale_raw's own SQL."),
  ]));
  flow.appendChild(docStep("5", "V_LAST_4WK_SL_ST_MRP — 4-week sales at article×MRP grain (compute_last_4wk_sl_grain)", [
    p("Same week-bucketing as the ART/MC variants. MAX_SLQ = max(WK1..WK4) for this variant specifically — excludes WK5, unlike ART's WK1..WK5 or MC's WK1..WK3."),
  ]));
  flow.appendChild(docStep("6", "Derived datasets", [
    p("mrp_alloc_raw (derive_mrp_alloc_raw) filters V_MRP_ALLOCATION to DIVISION IN MENS/LADIES/KIDS. mrp_sl_tgt and mrp_last_4wk_sl pass their column subsets straight through."),
  ]));
  body.appendChild(flow);
}

// ---- MRP chain-2 rules appendix ----
function fmtMrp2RulesDoc(cfg) {
  const spec = cfg.mrp2_rules || { enabled: false, ...MRP2_VIEW_DEFAULTS };
  const out = [];
  if (!spec.enabled) {
    out.push(h("p", { className: "doc-note" },
      "DISABLED — mrp_alloc_raw/mrp_sl_tgt/mrp_last_4wk_sl still read directly from V_MRP_ALLOCATION/V_SL_TGT_MRP/V_LAST_4WK_SL_ST_MRP (current default)."));
    return out;
  }
  const s = { ...MRP2_VIEW_DEFAULTS, ...spec };
  out.push(h("p", { className: "doc-text" },
    `ENABLED — Module 1 fetches 8 new raw tables (mrp2_proj_raw, mrp2_mc_str, mrp2_st_stk_raw, mrp2_store_mstr_raw, mrp2_tgt_raw, mrp2_sale_raw, mrp2_last4wk_sales_raw, mrp2_last4wk_item_mv) and computes V_PBS_MRP/V_MRP_ALLOCATION/V_SL_TGT_MRP/V_LAST_4WK_SL_ST_MRP in Python (V_PROJ_MRP/V_ST_STK_MRP/ST_MRP_MSTR are mechanical, fetched as-is). ` +
    `PBS projects over ${s.bucket_days}-day buckets. MAX_SLQ uses WK1..WK4. Two real production quirks replicated exactly: V_ST_STK_MRP has no LOCATION='STORE' filter, and ST_MRP_MSTR's warehouse-row branch has a genuine column-order bug (worth flagging upstream). mrp_alloc_raw/mrp_sl_tgt/mrp_last_4wk_sl derive from the results instead of a fresh Oracle SELECT.`));
  const goto = h("button", { type: "button", className: "btn btn-outline btn-sm", onclick: () => activateView("mrp2-rules") }, "Edit rules →");
  goto.style.marginTop = "10px";
  out.push(goto);
  return out;
}

// ---- MC_REQ rules appendix ----
function fmtMcRulesDoc(cfg) {
  const spec = cfg.mc_rules || { enabled: false, ...MC_VIEW_DEFAULTS };
  const out = [];
  if (!spec.enabled) {
    out.push(h("p", { className: "doc-note" },
      "DISABLED — Module 1 fetches mc_req directly from CK_A2166.V_MC_REQ_APPS_2 (current default)."));
    return out;
  }
  const s = { ...MC_VIEW_DEFAULTS, ...spec };
  out.push(h("p", { className: "doc-text" },
    `ENABLED — Module 1 fetches 7 new raw tables (mc_alloc_raw, mc_wk_str, mc_peak_summer, mc_sl_tgt, mc_last_4wk_sl, mc_mdq, mc_v3_surge) and recomputes MC_REQ + FILL_RATE in Python. ` +
    `Achievement multiplier (first month only): high-fill (>${s.pbs_fill_threshold}) clamps to [${s.achv_floor_pbs_fill}, ${s.achv_cap_a_grade}/${s.achv_cap_other}]; steady-state clamps to [${s.achv_floor_default}, ${s.achv_cap_a_grade}/${s.achv_cap_other}]. ` +
    `PBS_ACHV projects PROJ_1..PROJ_6 over ${s.bucket_days}-day buckets. FNL_PBS: peak-summer → max(PBS,PBS_ACHV); zero-sales → PBS; new store (<${s.new_store_days}d) → max(PBS_ACHV, sales-projection); else steady-state capped at MDQ×${s.mdq_cap_multiplier}. ` +
    `MC_REQ = max(FNL_PBS − stock, 0).`));
  const goto = h("button", { type: "button", className: "btn btn-outline btn-sm", onclick: () => activateView("mc-rules") }, "Edit rules →");
  goto.style.marginTop = "10px";
  out.push(goto);
  return out;
}

// ---- CAT6 rules appendix ----
function fmtCat6RulesDoc(cfg) {
  const rulesCfg = cfg.cat6_rules || { enabled: true, default: "N", rules: [] };
  const out = [];
  out.push(h("p", { className: "doc-text" },
    `Replaces the CASE statement in V_CAT6_LIST. Engine is ${rulesCfg.enabled ? "ENABLED" : "DISABLED"}. Rules are OR'd — the first rule whose CAT6 + condition match wins. Default when nothing matches: "${rulesCfg.default || "N"}". ${rulesCfg.rules.length} rules configured.`));

  const rows = rulesCfg.rules.map((r, i) => h("tr", {},
    h("td", {}, "#" + (i + 1)),
    h("td", {}, r.label || "(unnamed)"),
    h("td", { className: "doc-mono" }, (r.cat6_in || []).join(", ") || "(none)"),
    h("td", { className: "doc-mono" }, summariseWhen(r.when_any)),
    h("td", {}, h("span", { className: "rule-result rule-result-" + (r.result || "Y").toLowerCase() }, r.result || "Y"))));
  out.push(h("table", { className: "doc-table" },
    h("thead", {}, h("tr", {}, h("th", {}, "#"), h("th", {}, "Label"), h("th", {}, "CAT6 in"), h("th", {}, "When any"), h("th", {}, "Result"))),
    h("tbody", {}, ...rows)));

  const goto = h("button", { type: "button", className: "btn btn-outline btn-sm", onclick: () => activateView("cat6-rules") }, "Edit rules →");
  goto.style.marginTop = "10px";
  out.push(goto);
  return out;
}

// ============================================================
//  Schema map — CK_A2166 view dependency explorer
// ============================================================
let schemaMapData = null;
let schemaMapState = { selected: null, filter: "all", search: "", tab: "overview", scope: "used" };

// Views that are real dependencies of a converted rules engine but were
// deliberately never themselves converted / fetched. Verified against the
// live pipeline_config.json + steps.py — not guesses. Anything NOT in this
// map that still shows up unconverted inside the "in use" scope would be a
// genuine gap.
const SCHEMA_BYPASS_NOTES = {
  "V_SALE": "Bypassed, not missing: the sale-target rules engines (a2/mc2/mrp2_sale_raw) read straight from " +
    "MISRETAIL.T_CUSTOM_COGS — the same base table V_SALE itself is built from — so the view layer is skipped " +
    "entirely rather than left unconverted.",
  "V_FRESH_STK": "Dead code, not missing: MC_REQ's Oracle view pulls FRESH_TTL_STK_Q / TTL_AW25_STK_Q / " +
    "TTL_SS25_STK_Q / OLD_TTL_STK_Q from here, but the formula chain never actually reads any of them (same " +
    "precedent as the dropped USE_ACH column), so the rules engine correctly never fetches this view.",
};

// ============================================================
//  All parameters view — the management-level dashboard.
//
//  Every tunable knob across every rule engine, gathered onto one page.
//  Common knobs (same name appears in ≥ 2 engines) get a single row with
//  ONE editable input — a change ripples into every engine at once
//  (linked master control). Other knobs (unique to one engine) show
//  below, still grouped by engine.
//
//  Hover a row → tooltip with view name(s) + current value + short
//  description + "jump to that page" link.
//
//  Each row also shows an "Effect of change" chip with plain-English
//  guidance on what raising / lowering that constant does to output,
//  plus which downstream fields/views it touches — derived from the
//  same hint strings already carried in each engine's FIELD_DEFS.
// ============================================================

// Union of every tunable-constant field across every rule engine.
// Each entry: { cfgKey, defaults, fieldDefs }. Assembled inline (no big
// constant table to keep in sync) — reads directly from the FIELD_DEFS
// arrays each engine already carries.
function collectAllKnobsSources() {
  return [
    { cfgKey: "sparky_rules",  defaults: SPARKY_VIEW_DEFAULTS,  fieldDefs: [
      { key: "lookback_weeks",   label: "Lookback weeks",         hint: "Number of weekly sales buckets (WK1..WKn) to compare." },
      { key: "pbs_multiplier",   label: "PBS multiplier",         hint: "SPARKY_PBS = max weekly sales ÷ 7 × this." },
      { key: "sales_window_days",label: "Sales window (days)",    hint: "Recent-sales window used inside the formula." },
    ] },
    { cfgKey: "barcode_rules", defaults: BARCODE_VIEW_DEFAULTS, fieldDefs: BARCODE_FIELD_DEFS },
    { cfgKey: "mc_rules",      defaults: MC_VIEW_DEFAULTS,      fieldDefs: MC_FIELD_DEFS },
    { cfgKey: "option_rules",  defaults: OPTION_VIEW_DEFAULTS,  fieldDefs: [
      { key: "bucket_days", label: "Projection month length (days)",
        hint: "Width of each of the 6 monthly projection buckets and the spacing between their MC_STR offsets." },
    ] },
    { cfgKey: "art_rules",     defaults: ART_VIEW_DEFAULTS,     fieldDefs: ART_FIELD_DEFS },
    { cfgKey: "mrp_rules",     defaults: MRP_VIEW_DEFAULTS,     fieldDefs: MRP_FIELD_DEFS },
    { cfgKey: "art2_rules",    defaults: ART2_VIEW_DEFAULTS,    fieldDefs: [
      { key: "bucket_days", label: "Projection month length (days)",
        hint: "Width of each of V_PBS_ART's 6 monthly projection buckets, and the spacing between their MC_STR offsets." },
    ] },
    { cfgKey: "mc2_rules",     defaults: MC2_VIEW_DEFAULTS,     fieldDefs: [
      { key: "bucket_days", label: "Projection month length (days)",
        hint: "Width of each of V_PBS_MC's 6 monthly projection buckets." },
    ] },
    { cfgKey: "mrp2_rules",    defaults: MRP2_VIEW_DEFAULTS,    fieldDefs: [
      { key: "bucket_days", label: "Projection month length (days)",
        hint: "Width of each of V_PBS_MRP's 6 monthly projection buckets." },
    ] },
  ];
}

// Short plain-English descriptions of what raising / lowering a knob does
// downstream — used in the "Effect of change" chip and tooltip. Keyed by
// field name (the same name in every engine that uses it — that's the
// whole point of the "linked" model). Missing keys fall back to a
// generic template.
const KNOB_EFFECTS = {
  bucket_days: {
    up:   "Longer PBS buckets → each PROJ_1..PROJ_6 covers more days → smoother, larger projections (per store).",
    down: "Shorter buckets → sharper, smaller projections → more volatile REQ month-to-month.",
    fields: "PBS_ACHV, FNL_PBS, REQ (all downstream)",
  },
  pbs_fill_threshold: {
    up:   "Higher threshold → fewer stores classified as 'high-fill' → the tighter high-fill floor kicks in less often → achievement clamps loosen slightly.",
    down: "Lower threshold → more stores treated as high-fill → tighter floor applied more often → conservative clamps.",
    fields: "achievement multiplier → PBS_ACHV → FNL_PBS → REQ",
  },
  achv_floor_pbs_fill: {
    up:   "Raises the minimum achievement ratio for high-fill stores → they get bigger projections.",
    down: "Cuts the floor → high-fill stores can be squeezed further.",
    fields: "achievement multiplier → PBS_ACHV → REQ",
  },
  achv_floor_default: {
    up:   "Raises the floor for steady-state stores → more replenishment across the board.",
    down: "Cuts the floor → steady-state stores project less.",
    fields: "achievement multiplier → PBS_ACHV → REQ",
  },
  achv_cap_a_grade: {
    up:   "A/A+ grade stores can achieve HIGHER projections (ceiling raised).",
    down: "A/A+ stores capped tighter → fewer over-allocations to top stores.",
    fields: "achievement multiplier → PBS_ACHV → REQ",
  },
  achv_cap_other: {
    up:   "Other-grade stores can achieve higher projections (ceiling raised).",
    down: "Other-grade stores capped tighter.",
    fields: "achievement multiplier → PBS_ACHV → REQ",
  },
  nso_months: {
    up:   "Wider new-store window → more stores treated as 'newly opened' → A/A+ ceiling applied to more stores + new-store FNL_PBS branch used more often.",
    down: "Fewer stores counted as new → most fall into steady-state faster.",
    fields: "achievement clamp + FNL_PBS branch decision → REQ",
  },
  sales_lookback_cap_days: {
    up:   "Days-since-open capped later → new stores' daily sales rate divided over more days → LOWER daily rate → smaller new-store projection.",
    down: "Cap sooner → shorter divisor → higher daily rate → bigger new-store projection.",
    fields: "daily-rate → FNL_PBS (new-store branch) → REQ",
  },
  new_store_scale_days: {
    up:   "Multiplies new-store daily rate over more days → BIGGER new-store FNL_PBS.",
    down: "Smaller multiplier → tighter new-store projection.",
    fields: "FNL_PBS (new-store + steady-state) → REQ",
  },
  steady_state_scale_days: {
    up:   "SL_2W_Q ÷ 7 × more days → higher steady-state ceiling → looser FNL_PBS cap.",
    down: "Tighter steady-state ceiling → FNL_PBS more constrained.",
    fields: "FNL_PBS (steady-state cap) → REQ",
  },
  new_store_days: {
    up:   "New-store FNL_PBS branch applies to more stores.",
    down: "New-store branch applies to fewer stores.",
    fields: "FNL_PBS branch → REQ",
  },
  mdq_cap_multiplier: {
    up:   "MDQ cap loosened → steady-state FNL_PBS can go higher.",
    down: "MDQ cap tightened → steady-state FNL_PBS more constrained.",
    fields: "FNL_PBS (steady-state cap) → REQ",
  },
  lookback_weeks: {
    up:   "More weeks of sales considered → smoother max weekly baseline.",
    down: "Fewer weeks → SPARKY_PBS more reactive to the recent past.",
    fields: "SPARKY_PBS → REQ",
  },
  pbs_multiplier: {
    up:   "Every store's SPARKY_PBS scales UP proportionally → higher replenishment across the board.",
    down: "SPARKY_PBS scales DOWN → tighter replenishment.",
    fields: "SPARKY_PBS → REQ",
  },
  sales_window_days: {
    up:   "Wider recent-sales window → smoother baseline.",
    down: "Narrower window → more reactive to the last few days.",
    fields: "recent-sales aggregation → REQ",
  },
  default_v3_surge: {
    up:   "Higher default surge factor → per-row projections multiplied by more when no explicit surge is set.",
    down: "Lower default → tighter fallback surge.",
    fields: "PROJ_1 surge multiplier → PBS_ACHV → REQ",
  },
  size_bucket_days: {
    up:   "Size-code SKUs get a longer PBS bucket → smoother/larger PBS.",
    down: "Shorter bucket for size SKUs.",
    fields: "PBS → SL_PBS → REQ (BARCODE)",
  },
  ready_bucket_multiplier: {
    up:   "READY SKUs' PBS scaled up more.",
    down: "READY PBS scaled down.",
    fields: "PBS → REQ (BARCODE, READY only)",
  },
  inner_bucket_days: { up: "INNER-section PBS bucket lengthens.", down: "INNER PBS bucket shortens.", fields: "PBS → REQ (INNER only)" },
  lower_bucket_days: { up: "Lower-body PBS bucket lengthens.",   down: "Shortens.",                    fields: "PBS → REQ (lower body only)" },
  default_bucket_days: { up: "Default PBS bucket lengthens for everything else.", down: "Shortens.",  fields: "PBS → REQ (default branch)" },
  sl_pbs_multiplier: { up: "SL_PBS scales up.", down: "SL_PBS scales down.", fields: "SL_PBS + PBS floor → REQ" },
  grid_ready_fixed: { up: "MAX_GRID for READY raises.", down: "MAX_GRID lowers.", fields: "MAX_GRID → REQ (READY)" },
  grid_summer_multiplier: { up: "A/A+ SUMMER MAX_GRID scales up.", down: "Scales down.", fields: "MAX_GRID → REQ" },
  grid_regular_multiplier: { up: "A/A+ REGULAR MAX_GRID scales up.", down: "Scales down.", fields: "MAX_GRID → REQ" },
  grid_bplus_addend: { up: "B+ MAX_GRID adds more.", down: "Adds less.", fields: "MAX_GRID → REQ" },
  grid_default_addend: { up: "Non-winter MAX_GRID adds more.", down: "Adds less.", fields: "MAX_GRID → REQ" },
  default_max_value: { up: "Default fallback MAX cap raised.", down: "Cap lowered.", fields: "MAX_GRID fallback → REQ" },
};

function knobEffect(fieldKey) {
  return KNOB_EFFECTS[fieldKey] || {
    up: "Raises this constant across all rules that use it.",
    down: "Lowers this constant across all rules that use it.",
    fields: "downstream REQ computation",
  };
}

async function renderAllKnobsView() {
  const cfg = await loadConfig(true);
  const body = document.getElementById("all-knobs-body");
  body.innerHTML = "";

  body.appendChild(h("h1", {}, "All parameters"));
  body.appendChild(h("p", { className: "view-desc" },
    "Every tunable knob from every rule engine on one page. Common parameters (the same name in ≥ 2 engines) show once — changing one HERE writes it back into every engine that uses it, so you don't have to open each page individually. Hover any row for view names, current values, and effect of change."));

  const sources = collectAllKnobsSources();

  // Group by field key → list of { cfgKey, def, currentValue, defaultValue }
  const byKey = new Map();
  sources.forEach((s) => {
    const spec = cfg[s.cfgKey] || {};
    s.fieldDefs.forEach((def) => {
      const cur = spec[def.key] ?? s.defaults[def.key];
      const dflt = s.defaults[def.key];
      const entry = { cfgKey: s.cfgKey, def, currentValue: cur, defaultValue: dflt };
      if (!byKey.has(def.key)) byKey.set(def.key, []);
      byKey.get(def.key).push(entry);
    });
  });

  const commonKeys = [];
  const uniqueKeys = [];
  byKey.forEach((usages, key) => {
    (usages.length >= 2 ? commonKeys : uniqueKeys).push(key);
  });

  // Save button (persists cfg after linked edits)
  const saveWrap = h("div", { className: "knobs-save-wrap" });
  const saveStatus = statusChip("");
  const saveBtn = h("button", { type: "button", className: "btn btn-outline" }, "Save all changes");

  // Baseline of every knob value as last saved/loaded — used to find which
  // config sections (engines) the user has changed on this page.
  const baseline = {};
  sources.forEach((s) => s.fieldDefs.forEach((def) => {
    baseline[s.cfgKey + "." + def.key] = (cfg[s.cfgKey] || {})[def.key] ?? s.defaults[def.key];
  }));
  const changedSections = () => {
    const out = new Set();
    sources.forEach((s) => s.fieldDefs.forEach((def) => {
      const now = (cfg[s.cfgKey] || {})[def.key] ?? s.defaults[def.key];
      if (now !== baseline[s.cfgKey + "." + def.key]) out.add(s.cfgKey);
    }));
    return [...out];
  };
  const rerunBtn = h("button", { type: "button", className: "btn btn-primary",
    title: "Save, then recompute only the engines whose parameters you changed on cached raw data, then Modules 5→7 once." },
    "⚡ Save & re-run affected engines");
  const refreshRerunBtn = () => {
    const ch = changedSections();
    const fast = ch.filter((k) => ENGINE_META[k]);
    rerunBtn.disabled = !ch.length;
    rerunBtn.textContent = !ch.length ? "⚡ Save & re-run affected engines"
      : fast.length ? `⚡ Save & re-run ${fast.length} engine${fast.length > 1 ? "s" : ""}: ${fast.map((k) => ENGINE_META[k].label.replace(" rules", "")).join(", ")}`
                    : "⚡ Save & re-run (needs full Module 1)";
  };

  const doSave = async () => {
    await saveConfig(cfg);
    Object.keys(baseline).forEach((k) => {
      const [ck, fk] = k.split(".");
      baseline[k] = (cfg[ck] || {})[fk] ?? baseline[k];
    });
    refreshRerunBtn();
  };
  saveBtn.onclick = async () => {
    saveBtn.disabled = true; saveStatus.textContent = "Saving…"; saveStatus.className = "editor-status";
    try {
      await doSave();
      saveStatus.textContent = "Saved · applies to next pipeline run"; saveStatus.className = "editor-status ok";
    } catch (e) {
      saveStatus.textContent = "Error: " + (e.message || e); saveStatus.className = "editor-status err";
    } finally {
      saveBtn.disabled = false;
      setTimeout(() => { if (saveStatus.textContent.startsWith("Saved")) saveStatus.textContent = ""; }, 4000);
    }
  };
  rerunBtn.onclick = async () => {
    const ch = changedSections();
    const fast = ch.filter((k) => ENGINE_META[k]);
    const slow = ch.filter((k) => !ENGINE_META[k]);
    rerunBtn.disabled = saveBtn.disabled = true;
    saveStatus.className = "editor-status"; saveStatus.textContent = "Saving…";
    try { await doSave(); }
    catch (e) {
      saveStatus.textContent = "Error: " + (e.message || e); saveStatus.className = "editor-status err";
      saveBtn.disabled = false; refreshRerunBtn(); return;
    }
    saveBtn.disabled = false;
    if (!fast.length) {
      saveStatus.className = "editor-status err";
      saveStatus.textContent = "Saved. Those engines (" + slow.map((k) => RULES_PAGE_META[k]?.label || k).join(", ") +
        ") shape Module 1's raw tables — run Module 1 to apply them.";
      return;
    }
    saveStatus.textContent = slow.length
      ? "Saved · " + slow.map((k) => RULES_PAGE_META[k]?.label || k).join(", ") + " need a full Module 1 run"
      : "Saved";
    saveStatus.className = "editor-status ok";
    try { await runEngineChain(null, { configKeys: fast }); }
    catch (e) { saveStatus.textContent = "Run failed: " + e.message; saveStatus.className = "editor-status err"; }
  };
  body.oninput = () => setTimeout(refreshRerunBtn, 0);
  refreshRerunBtn();

  const resetBtn = h("button", { type: "button", className: "btn btn-outline",
    title: "Set every number on this page back to its default. Nothing is saved until you click Save." },
    "↺ Reset all to default");
  resetBtn.onclick = () => {
    const cards = [...body.querySelectorAll(".knob-card")].filter((c) => c.resetToDefault && !c.knobIsDefault());
    if (!cards.length) {
      saveStatus.className = "editor-status ok"; saveStatus.textContent = "Every parameter is already at its default.";
      setTimeout(() => { saveStatus.textContent = ""; }, 4000);
      return;
    }
    if (!confirm(`Reset ${cards.length} parameter${cards.length > 1 ? "s" : ""} on this page to their defaults?\n\n` +
                 `Nothing is saved yet — review, then click Save (or Save & re-run). Rules lists, filters, ` +
                 `SQL and source modes are not affected.`)) return;
    cards.forEach((c) => c.resetToDefault());
    refreshRerunBtn();
    saveStatus.className = "editor-status";
    saveStatus.textContent = `${cards.length} reset to default — not saved yet`;
  };

  saveWrap.appendChild(saveStatus);
  saveWrap.appendChild(resetBtn);
  saveWrap.appendChild(saveBtn);
  saveWrap.appendChild(rerunBtn);
  body.appendChild(saveWrap);

  // ---- Section 1: Common parameters ----
  const commonCard = h("section", { className: "knobs-section" });
  commonCard.appendChild(h("div", { className: "knobs-section-head" },
    h("h2", {}, "🔗 Common parameters"),
    h("p", { className: "knobs-section-sub" },
      `${commonKeys.length} parameters appear in multiple rule engines. Editing here updates ALL usages in one shot.`)));
  const commonGrid = h("div", { className: "knobs-grid" });
  commonKeys.forEach((key) => commonGrid.appendChild(buildKnobCard(key, byKey.get(key), cfg, true)));
  if (!commonKeys.length) commonGrid.appendChild(h("p", { className: "view-desc" }, "(none)"));
  commonCard.appendChild(commonGrid);
  body.appendChild(commonCard);

  // ---- Section 2: Other (per-engine) parameters ----
  const otherCard = h("section", { className: "knobs-section" });
  otherCard.appendChild(h("div", { className: "knobs-section-head" },
    h("h2", {}, "⚙ Other parameters"),
    h("p", { className: "knobs-section-sub" },
      `${uniqueKeys.length} parameters unique to a single rule engine. Grouped below by engine.`)));
  // Regroup uniques by cfgKey so each engine gets its own subsection
  const byEngine = new Map();
  uniqueKeys.forEach((key) => {
    const usage = byKey.get(key)[0];
    if (!byEngine.has(usage.cfgKey)) byEngine.set(usage.cfgKey, []);
    byEngine.get(usage.cfgKey).push(key);
  });
  byEngine.forEach((keys, cfgKey) => {
    const meta = RULES_PAGE_META[cfgKey];
    const sub = h("div", { className: "knobs-engine-block" });
    sub.appendChild(h("div", { className: "knobs-engine-head" },
      h("span", { className: "knobs-engine-label" }, meta?.label || cfgKey),
      h("a", { href: "#", className: "knobs-engine-jump", onclick: (e) => { e.preventDefault(); activateView(meta.view); } }, "Open →")));
    const grid = h("div", { className: "knobs-grid" });
    keys.forEach((key) => grid.appendChild(buildKnobCard(key, byKey.get(key), cfg, false)));
    sub.appendChild(grid);
    otherCard.appendChild(sub);
  });
  if (!byEngine.size) otherCard.appendChild(h("p", { className: "view-desc" }, "(none)"));
  body.appendChild(otherCard);
}

// One knob card — the atomic building block. `usages` is the list of
// engines this knob appears in (1 for a unique knob, 2+ for a common
// one). When common, editing writes into EVERY usage's cfg.
function buildKnobCard(key, usages, cfg, isCommon) {
  const primary = usages[0];
  const eff = knobEffect(key);
  const card = h("div", { className: "knob-card" + (isCommon ? " common" : "") });

  // Head — label + affected-views badge
  const head = h("div", { className: "knob-head" },
    h("div", { className: "knob-label" }, primary.def.label),
    h("div", { className: "knob-badges" },
      h("span", { className: "knob-badge views", title: usages.map((u) => (RULES_PAGE_META[u.cfgKey]?.label || u.cfgKey)).join(", ") },
        usages.length + " view" + (usages.length > 1 ? "s" : "")),
      h("span", { className: "knob-badge default", title: `Default (Oracle view constant): ${primary.defaultValue}` },
        "default " + primary.defaultValue)),
  );
  card.appendChild(head);

  // Editable input
  const input = h("input", { className: "editor-input knob-input", type: "number", step: "any", value: primary.currentValue });
  const effectChip = h("div", { className: "knob-effect" });
  function refreshEffect() {
    const v = parseFloat(input.value);
    const base = usages[0].currentValue;
    if (Number.isNaN(v)) { effectChip.textContent = ""; return; }
    let dirText, dirCls;
    if (v > base)       { dirText = "↑ Higher"; dirCls = "up"; effectChip.textContent = "→ " + eff.up; }
    else if (v < base)  { dirText = "↓ Lower";  dirCls = "down"; effectChip.textContent = "→ " + eff.down; }
    else                { dirText = "= Same";   dirCls = "same"; effectChip.textContent = "→ No change from current value."; }
    effectChip.className = "knob-effect " + dirCls;
    effectChip.title = "Affects: " + eff.fields;
    effectChip.dataset.dir = dirText;
  }
  input.oninput = () => {
    const v = parseFloat(input.value);
    if (Number.isNaN(v)) return;
    // Linked write: update EVERY usage's cfg with the new value.
    usages.forEach((u) => {
      if (!cfg[u.cfgKey]) cfg[u.cfgKey] = {};
      cfg[u.cfgKey][u.def.key] = v;
      u.currentValue = v;   // keep local copy in sync for future baseline comparisons
    });
    refreshEffect();
  };
  // Used by the page-level "Reset to defaults": each engine gets its OWN default.
  card.knobIsDefault = () => usages.every((u) => ((cfg[u.cfgKey] || {})[u.def.key] ?? u.defaultValue) === u.defaultValue);
  card.resetToDefault = () => {
    usages.forEach((u) => {
      if (!cfg[u.cfgKey]) cfg[u.cfgKey] = {};
      cfg[u.cfgKey][u.def.key] = u.defaultValue;
      u.currentValue = u.defaultValue;
    });
    input.value = primary.defaultValue;
    refreshEffect();
  };
  card.appendChild(h("div", { className: "knob-input-row" }, input));

  // Hint text (short)
  card.appendChild(h("div", { className: "knob-hint" }, primary.def.hint));

  // "Effect of change" area — pre-populated at "= Same"
  card.appendChild(effectChip);
  refreshEffect();

  // Rich tooltip — attached to whole card, shows usages, values, effect
  const tooltip = h("div", { className: "knob-tooltip" });
  tooltip.appendChild(h("div", { className: "knob-tooltip-title" }, primary.def.label + (isCommon ? " (linked)" : "")));
  tooltip.appendChild(h("div", { className: "knob-tooltip-hint" }, primary.def.hint));
  const usageList = h("div", { className: "knob-tooltip-usages" });
  usageList.appendChild(h("div", { className: "knob-tooltip-eyebrow" }, "USED BY"));
  usages.forEach((u) => {
    const meta = RULES_PAGE_META[u.cfgKey];
    const enabled = !!(cfg[u.cfgKey] && cfg[u.cfgKey].enabled);
    const row = h("div", { className: "knob-tooltip-usage" },
      h("span", { className: "knob-tooltip-view" }, meta?.label || u.cfgKey),
      h("span", { className: "knob-tooltip-status " + (enabled ? "on" : "off") }, enabled ? "ON" : "OFF"),
      h("span", { className: "knob-tooltip-val" }, "= " + u.currentValue));
    row.style.cursor = "pointer";
    row.onclick = () => activateView(meta.view);
    row.title = "Open " + (meta?.label || u.cfgKey);
    usageList.appendChild(row);
  });
  tooltip.appendChild(usageList);
  tooltip.appendChild(h("div", { className: "knob-tooltip-effect" },
    h("div", { className: "knob-tooltip-eyebrow" }, "AFFECTS"),
    h("div", {}, eff.fields)));
  card.appendChild(tooltip);

  // Open above the card when it fits; otherwise below. The sticky Save bar
  // (~70px) sits at the top of the scroll area, so it counts as "no room".
  card.addEventListener("mouseenter", () => {
    const r = card.getBoundingClientRect();
    const need = tooltip.offsetHeight + 16;
    const roomAbove = r.top - 70;
    const roomBelow = window.innerHeight - r.bottom;
    tooltip.classList.toggle("below", roomAbove < need && roomBelow > roomAbove);
  });

  return card;
}

async function renderSchemaMapView() {
  const body = document.getElementById("schema-map-body");
  body.innerHTML = "";
  body.className = "view-body schema-map";
  body.appendChild(h("h1", {}, "Schema map"));
  body.appendChild(h("p", { className: "view-desc" },
    "112 CK_A2166 Oracle views, extracted from All_Scemas - CK_A2166 03-09-2026.xlsb, with their full dependency graph " +
    "down to base tables. Search a view, open its dependency tree, or read its raw SQL. Views already converted to a " +
    "Python rules engine in this app are flagged."));

  if (!schemaMapData) {
    body.appendChild(h("p", { className: "muted" }, "Loading schema data…"));
    try {
      const res = await fetch("/static/schema_map_data.json");
      schemaMapData = await res.json();
    } catch (e) {
      body.innerHTML = "";
      body.appendChild(h("pre", { className: "error" }, "Failed to load /static/schema_map_data.json: " + e));
      return;
    }
  }
  paintSchemaMap(body);
}

// A view counts as "in use" if it's converted to a rules engine, or is a
// (transitive) view-dependency of one — i.e. the app's own SQL/formulas
// actually touch it, directly or indirectly. Everything else in the 112-view
// export is legacy schema the app never goes near.
// Module 1 datasets that query a view directly but aren't a rules-engine
// conversion themselves and aren't a dependency of one either — so they'd
// never surface via the converted-views traversal below. Found by scanning
// every dataset query in pipeline_config.json for a known view name: only
// V_GRC (the "grc" dataset — foundational GRC lines, root of the whole
// grid) qualifies. Genuinely unconverted, not a bypass/dead-code case like
// V_SALE/V_FRESH_STK — just not built as a rules engine yet.
const SCHEMA_EXTRA_ROOTS = ["V_GRC"];

function computeSchemaUsage(data, byName) {
  const converted = data.nodes.filter((n) => n.appStatus);
  const usedViews = new Set([...converted.map((n) => n.name), ...SCHEMA_EXTRA_ROOTS.filter((v) => byName[v])]);
  let frontier = [...usedViews];
  while (frontier.length) {
    const next = [];
    frontier.forEach((name) => {
      const n = byName[name];
      if (!n) return;
      n.viewDeps.forEach((d) => {
        if (!usedViews.has(d)) { usedViews.add(d); next.push(d); }
      });
    });
    frontier = next;
  }
  const usedTables = new Set();
  usedViews.forEach((name) => {
    const n = byName[name];
    if (n) n.tableDeps.forEach((t) => usedTables.add(t));
  });
  // Local roots: in-use views nothing else *in the in-use set* depends on —
  // i.e. the app's real entry points into this graph.
  const localRoots = new Set();
  usedViews.forEach((name) => {
    const n = byName[name];
    if (!n) { localRoots.add(name); return; }
    const usedByInSet = n.usedBy.filter((u) => usedViews.has(u));
    if (usedByInSet.length === 0) localRoots.add(name);
  });
  return { usedViews, usedTables, localRoots };
}

function paintSchemaMap(body) {
  const data = schemaMapData;
  const byName = {};
  data.nodes.forEach((n) => (byName[n.name] = n));
  schemaMapState.byName = byName;
  schemaMapState.usage = computeSchemaUsage(data, byName);

  body.innerHTML = "";
  body.appendChild(h("h1", {}, "Schema map"));
  body.appendChild(h("p", { className: "view-desc" },
    "112 CK_A2166 Oracle views, extracted from All_Scemas - CK_A2166 03-09-2026.xlsb, with their full dependency graph " +
    "down to base tables. Defaults to just the views the app actually touches — flip to \"All 112\" for the full " +
    "legacy schema. Search a view, open its dependency tree, or read its raw SQL."));

  const stats = h("div", { className: "schema-stats" });
  schemaMapState.statsEl = stats;
  body.appendChild(stats);

  const layout = h("div", { className: "schema-body" });
  const sidebar = h("div", { className: "schema-sidebar" });
  const searchWrap = h("div", { className: "schema-search-wrap" });

  const scopeToggle = h("div", { className: "schema-scope-toggle" });
  const usageCount = schemaMapState.usage.usedViews.size;
  [["used", `In use (${usageCount})`], ["all", `All (${data.totalViews})`]].forEach(([key, label]) => {
    const btn = h("div", { className: "schema-scope-btn" + (schemaMapState.scope === key ? " active" : "") }, label);
    btn.onclick = () => {
      schemaMapState.scope = key;
      [...scopeToggle.children].forEach((c) => c.classList.remove("active"));
      btn.classList.add("active");
      renderSchemaStats();
      renderSchemaList();
      renderSchemaDetail();
    };
    scopeToggle.appendChild(btn);
  });
  searchWrap.appendChild(scopeToggle);

  const searchInput = h("input", { type: "text", placeholder: "Search view name or SQL text…", autocomplete: "off" });
  searchInput.value = schemaMapState.search;
  searchInput.oninput = () => { schemaMapState.search = searchInput.value.trim().toUpperCase(); renderSchemaList(); };
  const filters = h("div", { className: "schema-filters" });
  [["all", "All"], ["app", "In app"], ["req", "*_REQ*"], ["leaf", "Leaf"], ["root", "Top-level"]].forEach(([key, label]) => {
    const chip = h("div", { className: "schema-chip" + (schemaMapState.filter === key ? " active" : "") }, label);
    chip.onclick = () => { schemaMapState.filter = key; [...filters.children].forEach((c) => c.classList.remove("active")); chip.classList.add("active"); renderSchemaList(); };
    filters.appendChild(chip);
  });
  searchWrap.appendChild(searchInput);
  searchWrap.appendChild(filters);
  sidebar.appendChild(searchWrap);

  const overviewLink = h("div", { className: "schema-overview-link" }, "◆  Top-level views — drill down manually");
  overviewLink.onclick = () => selectSchemaView(null);
  sidebar.appendChild(overviewLink);
  schemaMapState.overviewLink = overviewLink;

  const list = h("div", { className: "schema-list" });
  sidebar.appendChild(list);
  schemaMapState.listEl = list;

  const detail = h("div", { className: "schema-detail" });
  schemaMapState.detailEl = detail;

  layout.appendChild(sidebar);
  layout.appendChild(detail);
  body.appendChild(layout);

  renderSchemaStats();
  renderSchemaList();
  renderSchemaDetail();
}

function renderSchemaStats() {
  const stats = schemaMapState.statsEl;
  if (!stats) return;
  stats.innerHTML = "";
  const data = schemaMapData;
  const usage = schemaMapState.usage;
  const rows = schemaMapState.scope === "used"
    ? [["In use", usage.usedViews.size], ["Rules engines", data.nodes.filter(schemaIsAppOk).length],
       ["Not needed (verified)", data.nodes.filter((n) => usage.usedViews.has(n.name) && SCHEMA_BYPASS_NOTES[n.name]).length],
       ["Base tables used", usage.usedTables.size]]
    : [["Views", data.totalViews], ["Base tables", data.totalBaseTables],
       ["Leaf views", data.nodes.filter((n) => n.isLeaf).length], ["Top-level", data.nodes.filter((n) => n.isRoot).length]];
  rows.forEach(([label, val]) => stats.appendChild(h("div", { className: "schema-stat" }, h("b", {}, String(val)), h("span", {}, label))));
}

function schemaInScope(n) {
  if (schemaMapState.scope !== "used") return true;
  return schemaMapState.usage.usedViews.has(n.name);
}
function schemaMatchesFilter(n) {
  const f = schemaMapState.filter;
  if (f === "app") return !!n.appStatus;
  if (f === "req") return /_REQ(_|$)/.test(n.name);
  if (f === "leaf") return n.isLeaf;
  if (f === "root") return schemaMapState.scope === "used" ? schemaMapState.usage.localRoots.has(n.name) : n.isRoot;
  return true;
}
function schemaMatchesSearch(n) {
  const s = schemaMapState.search;
  if (!s) return true;
  return n.name.includes(s) || n.sql.toUpperCase().includes(s);
}
function schemaIsAppOk(n) {
  // All 8 view→rules-engine conversions are done now — every appStatus is
  // some "<X> rules engine (...)" string, none pending/blocked any more.
  return !!(n.appStatus && n.appStatus.includes("rules engine"));
}
// Single source of truth for how a node's status badge/pill should read —
// used engine, deliberately-skipped dependency, or a genuine pending/blocked
// state. Keeps the list, the item badge and the detail pane in sync.
function schemaBadgeInfo(n) {
  if (schemaIsAppOk(n)) return { cls: "ok", label: n.appStatus, title: n.appStatus };
  if (SCHEMA_BYPASS_NOTES[n.name]) return { cls: "skip", label: "Not needed by the app", title: SCHEMA_BYPASS_NOTES[n.name] };
  if (n.appStatus) return { cls: "warn", label: n.appStatus, title: n.appStatus };
  return null;
}

function renderSchemaList() {
  const list = schemaMapState.listEl;
  const ovl = schemaMapState.overviewLink;
  if (ovl) ovl.style.opacity = schemaMapState.selected === null ? "1" : ".6";
  list.innerHTML = "";
  const all = schemaMapData.nodes.filter((n) => schemaInScope(n) && schemaMatchesFilter(n) && schemaMatchesSearch(n));
  if (!all.length) { list.appendChild(h("div", { className: "schema-empty-msg" }, "No views match.")); return; }
  const appOnes = all.filter(schemaIsAppOk);
  const notNeeded = all.filter((n) => !schemaIsAppOk(n) && SCHEMA_BYPASS_NOTES[n.name]);
  const blockedOnes = all.filter((n) => n.appStatus && !schemaIsAppOk(n) && !notNeeded.includes(n));
  const rest = all.filter((n) => !appOnes.includes(n) && !blockedOnes.includes(n) && !notNeeded.includes(n));

  const section = (label, items) => {
    if (!items.length) return;
    list.appendChild(h("div", { className: "schema-group-label" }, `${label} (${items.length})`));
    items.forEach((n) => list.appendChild(renderSchemaItem(n)));
  };
  section("Rules engines in the app", appOnes);
  section("Not needed — bypassed / dead code", notNeeded);
  section("Recovered / pending conversion", blockedOnes);
  section(schemaMapState.scope === "used" ? "Other in-use dependencies" : "Other views", rest);
}

function renderSchemaItem(n) {
  const info = schemaBadgeInfo(n);
  const badge = info ? h("span", { className: "schema-badge " + info.cls, title: info.title }) : null;
  const el = h("div", { className: "schema-item" + (n.isLeaf ? " leaf" : "") + (n.name === schemaMapState.selected ? " selected" : "") },
    h("span", { className: "schema-dot" }),
    h("span", { className: "schema-name" }, n.name),
    badge);
  el.onclick = () => selectSchemaView(n.name);
  return el;
}

function selectSchemaView(name) {
  schemaMapState.selected = name;
  schemaMapState.tab = "overview";
  renderSchemaList();
  renderSchemaDetail();
}

const SCHEMA_SQL_KEYWORDS = ["SELECT", "FROM", "WHERE", "JOIN", "LEFT", "RIGHT", "INNER", "OUTER", "ON", "AND", "OR",
  "AS", "WITH", "GROUP BY", "ORDER BY", "CASE", "WHEN", "THEN", "ELSE", "END", "UNION", "ALL", "DISTINCT", "NVL",
  "GREATEST", "LEAST", "ROUND", "PARTITION BY", "OVER", "IN", "NOT", "NULL", "IS", "BETWEEN", "LIKE"];
function schemaEscapeHtml(s) {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}
function schemaHighlightSql(sql) {
  const escaped = schemaEscapeHtml(sql);
  const re = new RegExp("\\b(" + SCHEMA_SQL_KEYWORDS.map((k) => k.replace(" ", "\\s+")).join("|") + ")\\b", "gi");
  return escaped.replace(re, (m) => `<span class="schema-sql-kw">${m}</span>`);
}

let schemaTreeNodeSeq = 0;
// Lazy/collapsed tree: a node with children renders a caret + child-count
// badge but its children stay hidden (display:none) until clicked, so
// opening any tree starts at "just the top level" and drilling in is a
// deliberate, manual action rather than everything dumped open at once.
function schemaBuildTree(name, seen, depth) {
  const byName = schemaMapState.byName;
  const n = byName[name];
  if (!n) return `<div class="schema-tree-node"><span class="schema-tree-caret placeholder"></span><span class="schema-dot"></span><span class="schema-tname">${name}</span></div>`;
  const already = seen.has(name);
  const note = SCHEMA_BYPASS_NOTES[name];
  const noteTag = note ? `<span class="schema-tree-note-tag" title="${schemaEscapeHtml(note)}">ⓘ</span>` : "";
  const kids = (already || depth > 10)
    ? []
    : [...n.viewDeps.map((v) => ({ t: "view", v })), ...n.tableDeps.map((v) => ({ t: "table", v }))];
  const hasKids = kids.length > 0;
  const nodeId = "stn" + (++schemaTreeNodeSeq);
  const caret = hasKids
    ? `<span class="schema-tree-caret" onclick="toggleSchemaTreeNode('${nodeId}', this)">▶</span>`
    : `<span class="schema-tree-caret placeholder"></span>`;
  const countTag = hasKids ? `<span class="schema-tree-count">${kids.length}</span>` : "";
  let html = `<div class="schema-tree-node is-view">${caret}<span class="schema-dot"></span><span class="schema-tname" onclick="selectSchemaView('${name.replace(/'/g, "\\'")}')">${name}</span>${countTag}${noteTag}`;
  if (already) html += `<span class="schema-repeat-tag">&nbsp;(repeats above)</span>`;
  if (!already && depth > 10) html += `<span class="schema-repeat-tag">&nbsp;(too deep — open ${name} directly)</span>`;
  html += `</div>`;
  if (hasKids) {
    const nextSeen = new Set(seen); nextSeen.add(name);
    let childHtml = '<div class="schema-tree-children">';
    kids.forEach((k) => {
      if (k.t === "view") childHtml += schemaBuildTree(k.v, nextSeen, depth + 1);
      else childHtml += `<div class="schema-tree-node is-table"><span class="schema-tree-caret placeholder"></span><span class="schema-dot"></span><span class="schema-tname" style="cursor:default">${k.v}</span></div>`;
    });
    childHtml += "</div>";
    html += `<div class="schema-tree-childwrap" id="${nodeId}" style="display:none;">${childHtml}</div>`;
  }
  return html;
}
function toggleSchemaTreeNode(nodeId, caretEl) {
  const el = document.getElementById(nodeId);
  if (!el) return;
  const willOpen = el.style.display === "none";
  el.style.display = willOpen ? "" : "none";
  if (caretEl) caretEl.classList.toggle("open", willOpen);
}

function renderSchemaOverviewPane() {
  const detail = schemaMapState.detailEl;
  const usage = schemaMapState.usage;
  const scoped = schemaMapState.scope === "used";
  const roots = (scoped
    ? schemaMapData.nodes.filter((n) => usage.localRoots.has(n.name))
    : schemaMapData.nodes.filter((n) => n.isRoot)
  ).sort((a, b) => a.name.localeCompare(b.name));
  detail.innerHTML = `
    <div class="schema-detail-head">
      <div class="schema-crumbs">CK_A2166 › ${scoped ? "in-use dependency forest" : "full dependency forest"}</div>
      <div class="schema-title-row"><h3 style="font-family:var(--font);font-size:16px;">${scoped ? "The app's own entry points" : "Every view, traced to its base tables"}</h3></div>
      <p class="card-desc" style="margin-top:6px;">
        ${roots.length} top-level view${roots.length === 1 ? "" : "s"}${scoped ? " the app actually queries" : " — the ones nothing else builds on"}.
        Each starts collapsed — click the ▶ to open one level of views/tables at a time; click a view's name to jump to its own page.
      </p>
      <div class="schema-legend" style="margin-top:10px;">
        <span><span class="schema-dot" style="background:var(--primary)"></span>view</span>
        <span><span class="schema-dot" style="background:var(--warning)"></span>base table</span>
        <span>ⓘ hover = why an unconverted dependency is fine</span>
      </div>
    </div>
    <div class="schema-tab-body" id="schema-overview-body" style="padding-top:10px;"></div>
  `;
  const listEl = detail.querySelector("#schema-overview-body");
  if (!roots.length) {
    listEl.appendChild(h("div", { className: "schema-empty-msg" }, "No top-level views in this scope."));
    return;
  }
  roots.forEach((r) => {
    const wrap = h("div", { style: "margin-bottom:16px;padding-bottom:12px;border-bottom:1px solid var(--border);" });
    wrap.innerHTML = `<div class="schema-tree">${schemaBuildTree(r.name, new Set(), 0)}</div>`;
    listEl.appendChild(wrap);
  });
}

// One row in a "Depends on"/"Used by" list — makes it obvious at a glance
// whether that view itself branches further (so drilling in will reveal more)
// or is a dead end, plus the bypass/dead-code badge when it applies.
function schemaDepRowHtml(name) {
  const vn = schemaMapState.byName[name];
  const info = vn ? schemaBadgeInfo(vn) : null;
  const subCount = vn ? vn.viewDeps.length : 0;
  const subTag = subCount > 0
    ? `<span class="schema-dep-subtag">↳ ${subCount} more view${subCount > 1 ? "s" : ""}</span>`
    : `<span class="schema-dep-subtag leaf">leaf</span>`;
  const badge = info ? `<span class="schema-badge ${info.cls}" title="${schemaEscapeHtml(info.title || "")}"></span>` : "";
  return `<div class="schema-dep-row is-view" onclick="selectSchemaView('${name.replace(/'/g, "\\'")}')"><span class="schema-dot"></span>${name}${badge}${subTag}</div>`;
}

function renderSchemaDetail() {
  const detail = schemaMapState.detailEl;
  const n = schemaMapState.byName[schemaMapState.selected];
  if (!n) { renderSchemaOverviewPane(); return; }

  const info = schemaBadgeInfo(n);
  const statusHtml = info
    ? `<div><span class="schema-status-pill ${info.cls}">${schemaEscapeHtml(info.label)}</span></div>`
    : "";
  const bypassNote = SCHEMA_BYPASS_NOTES[n.name];
  const noteHtml = bypassNote ? `<div class="schema-bypass-note">ⓘ&nbsp; ${schemaEscapeHtml(bypassNote)}</div>` : "";
  detail.innerHTML = `
    <div class="schema-detail-head">
      <div class="schema-crumbs">CK_A2166 › ${n.owner} › ${n.isLeaf ? "leaf view" : "composite view"}${n.isRoot ? " · top-level" : ""}</div>
      <div class="schema-title-row">
        <h3>${n.name}</h3>
        <span class="schema-owner-tag">${n.owner}</span>
      </div>
      ${statusHtml}
      ${noteHtml}
      <div class="schema-tabs">
        <div class="schema-tab" data-tab="overview">Overview</div>
        <div class="schema-tab" data-tab="tree">Dependency tree</div>
        <div class="schema-tab" data-tab="sql">SQL source</div>
      </div>
    </div>
    <div class="schema-tab-body">
      <div class="schema-pane" data-pane="overview">
        <div class="schema-dep-cols">
          <div class="schema-dep-box">
            <h4>Depends on — views (${n.viewDeps.length})</h4>
            <div class="schema-rows">${n.viewDeps.length ? n.viewDeps.map(schemaDepRowHtml).join("") : '<div class="schema-dep-empty">None — queries base tables directly.</div>'}</div>
          </div>
          <div class="schema-dep-box">
            <h4>Depends on — base tables (${n.tableDeps.length})</h4>
            <div class="schema-rows">${n.tableDeps.length ? n.tableDeps.map((v) => `<div class="schema-dep-row is-table"><span class="schema-dot"></span>${v}</div>`).join("") : '<div class="schema-dep-empty">None found.</div>'}</div>
          </div>
        </div>
        <div class="schema-dep-box">
          <h4>Used by (${n.usedBy.length})</h4>
          <div class="schema-rows">${n.usedBy.length ? n.usedBy.map(schemaDepRowHtml).join("") : '<div class="schema-dep-empty">Nobody — this is a top-level view.</div>'}</div>
        </div>
      </div>
      <div class="schema-pane" data-pane="tree">
        <div class="schema-legend">
          <span><span class="schema-dot" style="background:var(--primary)"></span>view</span>
          <span><span class="schema-dot" style="background:var(--warning)"></span>base table</span>
        </div>
        <div class="schema-tree">${schemaBuildTree(n.name, new Set(), 0)}</div>
      </div>
      <div class="schema-pane" data-pane="sql">
        <pre class="schema-sql">${schemaHighlightSql(n.sql)}</pre>
      </div>
    </div>
  `;
  [...detail.querySelectorAll(".schema-tab")].forEach((t) => {
    t.classList.toggle("active", t.dataset.tab === schemaMapState.tab);
    t.onclick = () => { schemaMapState.tab = t.dataset.tab; renderSchemaDetail(); };
  });
  [...detail.querySelectorAll(".schema-pane")].forEach((p) => {
    p.classList.toggle("active", p.dataset.pane === schemaMapState.tab);
  });
}

// ============================================================
//  Per-engine "Re-run this engine → final Excel" shortcut
// ============================================================
// ENGINE_META labels + the downstream chain each engine's shortcut runs
// (purely for the UI blurb — the real chain lives in pipeline/engines.py).
const ENGINE_META = {
  cat6_rules:    { label: "CAT6 rules",         chain: "cat6_filter → M3 → M4 → M5 → M6 → M7" },
  sparky_rules:  { label: "SPARKY_REQ rules",   chain: "sparky_req.csv → M5 → M6 → M7" },
  barcode_rules: { label: "BARCODE_REQ rules",  chain: "barcode_req.csv → M5 → M6 → M7" },
  mc_rules:      { label: "MC_REQ rules",       chain: "mc_req.csv → M5 → M6 → M7" },
  option_rules:  { label: "OPTION_REQ rules",   chain: "option_req.csv → M5 → M6 → M7" },
  art_rules:     { label: "ARTICLE_REQ rules",  chain: "article_req.csv → M5 → M6 → M7" },
  mrp_rules:     { label: "MRP_REQ rules",      chain: "mrp_req.csv → M5 → M6 → M7" },
  sz_rules:      { label: "SZ_REQ rules",       chain: "size_req.csv → M5 → M6 → M7" },
};

/**
 * Build the "Re-run this engine → final Excel" bar. Drop it near the top of
 * each rules editor view, right under the description paragraph.
 * saveFn: async function that persists the current cfg (await saveConfig(cfg)).
 */
function rerunEngineBar(engineKey, saveFn) {
  const meta = ENGINE_META[engineKey];
  if (!meta) return h("div");

  const bar = h("section", { className: "rerun-bar" });
  const left = h("div", { className: "rerun-left" },
    h("div", { className: "rerun-label" },
      h("span", { className: "rerun-icon" }, "⚡"),
      h("span", {}, "Fast re-run")),
    h("div", { className: "rerun-sub" },
      `Save edits → recompute ${meta.label} on cached raw data → chain ${meta.chain}. ` +
      `No Oracle fetch, no manual filters applied.`));
  const btn = h("button", {
    type: "button",
    className: "btn btn-primary rerun-btn",
    title: "Save pending config, re-run just this engine on cached raw data, then run the downstream modules to produce a fresh final Excel.",
  }, "⚡ Re-run engine → final Excel");
  const status = h("span", { className: "rerun-status muted" }, "");
  btn.onclick = async () => {
    btn.disabled = true;
    status.textContent = "Saving config…";
    try { if (saveFn) await saveFn(); }
    catch (e) {
      status.textContent = "Save failed: " + e.message;
      btn.disabled = false; return;
    }
    status.textContent = "Starting…";
    try { await runEngineChain(engineKey); status.textContent = ""; }
    catch (e) { status.textContent = "Run failed: " + e.message; }
    finally { btn.disabled = false; }
  };
  bar.appendChild(left);
  bar.appendChild(h("div", { className: "rerun-right" }, status, btn));
  return bar;
}

// opts (batch mode): { configKeys: [...] } → POST /engines/rerun instead of one engine.
async function runEngineChain(engineKey, opts) {
  const overlay = ensureEngineOverlay();
  document.body.appendChild(overlay);   // keep above any other open panel
  overlay.hidden = false;
  const stepsEl = document.getElementById("engine-steps");
  const filesEl = document.getElementById("engine-files");
  const errorEl = document.getElementById("engine-error");
  const titleEl = document.getElementById("engine-title");
  const subEl = document.getElementById("engine-sub");
  stepsEl.innerHTML = ""; filesEl.innerHTML = ""; errorEl.hidden = true; errorEl.textContent = "";
  document.getElementById("engine-compare").innerHTML = "";
  titleEl.textContent = opts?.configKeys ? "⚡ Re-running affected engines"
                                         : `⚡ Re-running ${ENGINE_META[engineKey]?.label || engineKey}`;
  subEl.textContent  = "Using cached raw data from the last Module 1 run.";

  let r;
  try {
    r = opts?.configKeys
      ? await fetch("/engines/rerun", { method: "POST", headers: { "Content-Type": "application/json" },
                                        body: JSON.stringify({ config_keys: opts.configKeys }) })
      : await fetch(`/engine/${engineKey}/rerun`, { method: "POST" });
  } catch (e) { throw new Error("could not reach server: " + e.message); }
  const j = await r.json().catch(() => ({}));
  if (!r.ok || !j.job_id) {
    errorEl.hidden = false;
    errorEl.textContent = (j.error || "unknown error") +
      (j.missing ? `\n\nMissing files on disk: ${j.missing.join(", ")}` : "");
    return;
  }
  if (opts?.configKeys) {
    const lbl = (k) => ENGINE_META[k]?.label || k;
    subEl.textContent = `Engines: ${j.engines.map(lbl).join(" → ")} · then Modules ${j.modules.join(" → ")} once.` +
      (j.added?.length ? ` (Auto-added dependents: ${j.added.map(lbl).join(", ")}.)` : "");
  }

  // Attach a Cancel button into the engine overlay's header, next to ×.
  const headEl = document.querySelector("#engine-close")?.parentNode;
  const cancelBtn = attachCancelButton(
    document.querySelector("#engine-close"), j.job_id, { container: headEl });

  await new Promise((resolve) => {
    const es = new EventSource(`/stream/${j.job_id}`);
    es.onmessage = (m) => {
      const evt = JSON.parse(m.data);
      if (evt.event === "start") return;
      if (evt.status === "finished") {
        detachCancelButton(cancelBtn);
        (evt.files || []).forEach((f) => {
          const a = document.createElement("a");
          a.href = f.download; a.className = "file-link";
          a.textContent = f.name + (f.rows != null ? ` (${f.rows.toLocaleString()} rows)` : "");
          filesEl.appendChild(a);
        });
        subEl.textContent = "✓ Done — new final Excel is ready to download.";
        showEngineCompare(evt.files || []);
        resolve();
        return;
      }
      if (evt.status === "cancelled") {
        detachCancelButton(cancelBtn);
        errorEl.hidden = false;
        errorEl.textContent = "⛔ Cancelled by user" + (evt.message ? ` — ${evt.message}` : "");
        subEl.textContent = "Cancelled before completion.";
        stepsEl.querySelectorAll("li.running").forEach((li) => (li.className = "error"));
        resolve();
        return;
      }
      if (evt.status === "error") {
        detachCancelButton(cancelBtn);
        errorEl.hidden = false;
        errorEl.textContent = evt.traceback || evt.message || "run failed";
        stepsEl.querySelectorAll("li.running").forEach((li) => (li.className = "error"));
        resolve();
        return;
      }
      if (evt.status === "closed") { detachCancelButton(cancelBtn); es.close(); return; }
      if (typeof evt.step === "number") upsertStep(stepsEl, evt);
    };
    es.onerror = () => { detachCancelButton(cancelBtn); es.close(); resolve(); };
  });
}

let engineOverlay = null;
function ensureEngineOverlay() {
  if (engineOverlay) return engineOverlay;
  engineOverlay = h("div", { className: "journey-overlay engine-overlay", hidden: true });
  engineOverlay.innerHTML = `
    <div class="journey-modal engine-modal" role="dialog" aria-modal="true">
      <div class="journey-head">
        <div class="journey-head-main">
          <h2 id="engine-title"></h2>
          <p class="journey-sub" id="engine-sub"></p>
        </div>
        <button type="button" class="modal-close" id="engine-close">×</button>
      </div>
      <div class="journey-body">
        <ol class="steps" id="engine-steps"></ol>
        <div class="files" id="engine-files"></div>
        <pre class="error" id="engine-error" hidden></pre>
        <div id="engine-compare"></div>
      </div>
    </div>`;
  document.body.appendChild(engineOverlay);
  engineOverlay.querySelector("#engine-close").onclick = () => (engineOverlay.hidden = true);
  engineOverlay.addEventListener("click", (e) => { if (e.target === engineOverlay) engineOverlay.hidden = true; });
  return engineOverlay;
}

// ============================================================
//  Results grid + number journey
// ============================================================
const resultsState = {
  file: null, files: [], columns: [], rows: [],
  offset: 0, limit: 50, total: 0, total_all: 0, q: "", loading: false,
};
// columns worth emphasising as "numbers" in the grid
const RESULT_NUM_COLS = new Set([
  "GRC_Q", "MRP", "MIN_VALUE", "MAX_VALUE", "BAR_REQ", "MC_REQ", "FILL_RATE",
  "ARTICLE_REQ", "MRP_REQ", "OPTION_REQ", "SPARKY_REQ", "SZ_REQ", "TABLE_REQ",
  "ELIGIBLE_QTY", "SITE_CODE",
]);

function escH(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

async function renderResultsView() {
  const body = document.getElementById("results-body");
  if (!body) return;
  body.innerHTML = `
    <div class="view-heading">
      <h1>Results &amp; number journey</h1>
      <p class="view-sub">Open a final allocation output and click any number to trace exactly how it was produced — module by module.</p>
    </div>
    <div class="results-toolbar">
      <label class="results-field">Output file
        <select id="results-file"></select>
      </label>
      <label class="results-field results-search">Search
        <input id="results-q" type="search" placeholder="BARCODE / STORE / ARTICLE…" autocomplete="off">
      </label>
      <button type="button" id="results-refresh" class="btn btn-outline btn-sm">↻ Refresh</button>
      <button type="button" id="results-params" class="btn btn-outline btn-sm" title="Parameters in effect when this file was produced">⚙ Parameters</button>
      <button type="button" id="results-compare" class="btn btn-outline btn-sm" title="Compare this result with the previous run">⇄ Compare with last run</button>
      <span id="results-stats" class="results-stats muted"></span>
    </div>
    <div id="results-tablewrap" class="results-tablewrap"></div>
    <div id="results-pager" class="results-pager"></div>
  `;
  const sel = body.querySelector("#results-file");
  const qInput = body.querySelector("#results-q");
  qInput.value = resultsState.q;
  let qTimer = null;
  qInput.oninput = () => {
    clearTimeout(qTimer);
    qTimer = setTimeout(() => {
      resultsState.q = qInput.value;
      resultsState.offset = 0;
      loadResultsPage();
    }, 300);
  };
  body.querySelector("#results-refresh").onclick = () => loadResultsFiles(true);
  body.querySelector("#results-params").onclick = () => openResultParams(resultsState.file);
  body.querySelector("#results-compare").onclick = () => openCompare(resultsState.file);
  sel.onchange = () => {
    resultsState.file = sel.value;
    resultsState.offset = 0;
    resultsState.q = "";
    qInput.value = "";
    loadResultsPage();
  };
  await loadResultsFiles(false);
}

// ---- Compare a result with the previous run ----
let cmpOverlay = null;
const cmpState = { file: null, base: "", table: "final", dim: "DEPARTMENT", measure: "MC_REQ", status: "changed", showAll: false, data: null };
const CMP_TABLES = [["final", "Final result"], ["mc_req", "MC_REQ table"], ["article_req", "ARTICLE_REQ table"],
  ["mrp_req", "MRP_REQ table"], ["barcode_req", "BAR_REQ table"], ["option_req", "OPTION_REQ table"],
  ["sparky_req", "SPARKY_REQ table"], ["size_req", "SZ_REQ table"]];
const cmpTableSelect = () => `<label>Compare<select id="cmp-table">${CMP_TABLES.map(([k, l]) =>
  `<option value="${k}"${k === cmpState.table ? " selected" : ""}>${l}</option>`).join("")}</select></label>`;
function bindCmpTable(root) {
  const sel = root.querySelector("#cmp-table");
  if (sel) sel.onchange = (e) => {
    cmpState.table = e.target.value; cmpState.dim = e.target.value === "final" ? "DEPARTMENT" : "";
    cmpState.base = ""; cmpState.showAll = false; loadCompare();
  };
}

function ensureCmpOverlay() {
  if (cmpOverlay) return cmpOverlay;
  cmpOverlay = h("div", { className: "journey-overlay", hidden: true });
  cmpOverlay.innerHTML = `
    <div class="journey-modal cmp-modal" role="dialog" aria-modal="true">
      <div class="journey-head">
        <div class="journey-head-main">
          <h2>Compare with last run</h2>
          <p class="journey-sub" id="cmp-sub"></p>
        </div>
        <button type="button" class="modal-close" id="cmp-close">×</button>
      </div>
      <div class="journey-body" id="cmp-body"></div>
    </div>`;
  document.body.appendChild(cmpOverlay);
  const close = () => (cmpOverlay.hidden = true);
  cmpOverlay.querySelector("#cmp-close").onclick = close;
  cmpOverlay.addEventListener("click", (e) => { if (e.target === cmpOverlay) close(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !cmpOverlay.hidden && (!journeyOverlay || journeyOverlay.hidden)) close(); });
  return cmpOverlay;
}

async function openCompare(fileId, measure) {
  if (!fileId) return;
  cmpState.file = fileId; cmpState.base = ""; cmpState.showAll = false;
  cmpState.table = "final"; cmpState.dim = "DEPARTMENT";
  if (measure) cmpState.measure = measure;
  const ov = ensureCmpOverlay();
  document.body.appendChild(ov);     // keep above any other open panel (e.g. the re-run window)
  ov.hidden = false;
  await loadCompare();
}

// After a re-run finishes: compact "vs last run" summary inside the progress window.
async function showEngineCompare(files) {
  const box = document.getElementById("engine-compare");
  const out = (files || []).find((f) => f.name.startsWith("sorted_")) || (files || []).find((f) => f.name.startsWith("final_"));
  if (!box || !out) return;
  const fileId = (out.name.startsWith("sorted_") ? "module7/" : "module6/") + out.name;
  box.innerHTML = `<div class="cmp-h">Compared with last run</div><div class="muted">Comparing…</div>`;
  try {
    const r = await fetch("/api/results/compare?" + new URLSearchParams({ new: fileId, dim: "DEPARTMENT" }));
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || "failed");
    renderEngineCompare(box, d, fileId);
  } catch (e) {
    box.innerHTML = `<div class="cmp-h">Compared with last run</div><div class="muted">${escH(e.message)}</div>`;
  }
}

function renderEngineCompare(box, d, fileId) {
  const s = d.summary;
  // The measure this re-run moved the most (fall back to MC_REQ / first available).
  let m = d.measures[0], best = -1;
  d.measures.forEach((k) => {
    const mv = Math.abs((s.m[k].new || 0) - (s.m[k].base || 0));
    if (mv > best) { best = mv; m = k; }
  });
  if (best <= 0) m = d.measures.includes("MC_REQ") ? "MC_REQ" : d.measures[0];
  const sm = s.m[m];
  const moved = d.measures.filter((k) => Math.abs((s.m[k].new || 0) - (s.m[k].base || 0)) > 0 || s.m[k].changed_rows > 0);
  const pivot = d.pivot.map((p) => ({ ...p, b: p.m[m].base || 0, n: p.m[m].new || 0 }))
    .sort((a, c) => Math.abs(c.n - c.b) - Math.abs(a.n - a.b)).slice(0, 5);
  const params = d.param_changes.length
    ? d.param_changes.map((c) => `<span class="rp-badge recon" title="${escH(c.path)}">${escH(c.path)}: ${escH(c.base ?? "—")} → ${escH(c.new ?? "—")}</span>`).join(" ")
    : `<span class="muted">No parameter differences since the last run.</span>`;
  const same = !moved.length && !s.added && !s.dropped;
  const overlap = s.rows_new ? s.matched / s.rows_new : 1;
  box.innerHTML = `
    <div class="cmp-h">Compared with last run <span class="muted" style="font-weight:400">${escH(d.base.name)}</span></div>
    ${overlap < 0.5 ? `<div class="rp-same" style="background:var(--warning-soft);color:var(--warning)">Only ${s.matched.toLocaleString()} of ${s.rows_new.toLocaleString()} rows exist in both runs, so totals compare different items.</div>` : ""}
    <div>${params}</div>
    ${same ? `<div class="rp-same" style="margin-top:10px">✓ Output is identical to the last run — this change didn't move any number.</div>` : `
    <div class="cmp-metrics" style="margin-top:10px">
      <div><span>Rows</span><b>${s.rows_base.toLocaleString()} → ${s.rows_new.toLocaleString()}</b></div>
      <div><span>${escH(m)} total</span><b>${cmpFmt(sm.base)} → ${cmpFmt(sm.new)}</b><i>${cmpDelta(sm.base, sm.new)}</i></div>
      <div><span>Changed / added / dropped</span><b>${sm.changed_rows.toLocaleString()} / ${s.added.toLocaleString()} / ${s.dropped.toLocaleString()}</b></div>
    </div>
    ${moved.length > 1 ? `<div class="muted" style="font-size:11.5px;margin-top:6px">Also moved: ${moved.filter((k) => k !== m).map(escH).join(", ")}</div>` : ""}
    <table class="rp-table cmp-table" style="margin-top:8px"><thead><tr><th>Department</th><th>Base</th><th>New</th><th>Change</th></tr></thead><tbody>
      ${pivot.map((p) => `<tr><td>${escH(p.group)}</td><td>${cmpFmt(p.b)}</td><td>${cmpFmt(p.n)}</td><td>${cmpDelta(p.b, p.n)}</td></tr>`).join("")}
    </tbody></table>`}
    <div style="margin-top:10px"><a href="#" class="cmp-jr" id="engine-open-compare">Open full comparison →</a></div>`;
  box.querySelector("#engine-open-compare").onclick = (e) => { e.preventDefault(); openCompare(fileId, m); };
}

async function loadCompare() {
  const body = cmpOverlay.querySelector("#cmp-body");
  body.innerHTML = `<div class="results-empty">Comparing…</div>`;
  try {
    const qs = new URLSearchParams({ new: cmpState.file, dim: cmpState.dim, table: cmpState.table });
    if (cmpState.base) qs.set("base", cmpState.base);
    const r = await fetch("/api/results/compare?" + qs);
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || "failed");
    cmpState.data = d;
    cmpState.dim = d.dim;
    if (!d.measures.includes(cmpState.measure)) cmpState.measure = d.measures[0];
  } catch (e) {
    // Keep the table selector so the user can switch back (e.g. a run with no archive).
    body.innerHTML = `<div class="cmp-controls">${cmpTableSelect()}</div><div class="results-empty">${escH(e.message)}</div>`;
    bindCmpTable(body);
    return;
  }
  drawCompare();
}

const cmpFmt = (v) => v == null ? "—" : Number(v).toLocaleString(undefined, { maximumFractionDigits: 2 });
const cmpDelta = (b, n) => {
  const d = (n || 0) - (b || 0);
  const cls = d > 0 ? "cmp-up" : d < 0 ? "cmp-dn" : "";
  const pct = b ? ` <span class="muted">(${d > 0 ? "+" : ""}${(d / b * 100).toFixed(1)}%)</span>` : "";
  return `<span class="${cls}">${d > 0 ? "+" : ""}${cmpFmt(d)}</span>${pct}`;
};

function drawCompare() {
  const d = cmpState.data, m = cmpState.measure;
  const body = cmpOverlay.querySelector("#cmp-body");
  const when = (f) => new Date(f.mtime * 1000).toLocaleString();
  cmpOverlay.querySelector("#cmp-sub").textContent = `${d.new.name} vs ${d.base.name}`;
  const isTable = d.table !== "final";
  const tableLabel = (CMP_TABLES.find(([k]) => k === d.table) || [0, "Final result"])[1];
  const avgTag = (k) => (d.agg && d.agg[k] === "mean" ? " (average)" : "");
  // Final result: same-kind files with rows. Requirement tables: any archived run (final and sorted share them).
  const files = (resultsState.files || []).filter((f) => f.id !== d.new.id &&
    (isTable ? f.archived && f.id !== d.new.id : f.kind === d.new.kind && (f.rows || 0) > 0));
  const prev = isTable ? files.find((f) => d.last_run && f.id === d.last_run.id)
                       : files.find((f) => f.mtime < d.new.mtime);   // same rule the server uses for "last run"
  const baseOpts = `<option value="">Last run — ${escH(prev?.name || d.base.name)}</option>` +
    files.filter((f) => f !== prev).map((f) => `<option value="${escH(f.id)}"${f.id === cmpState.base ? " selected" : ""}>${escH(f.name)} · ${escH(new Date(f.mtime * 1000).toLocaleDateString())}</option>`).join("");
  const overlap = d.summary.rows_new ? d.summary.matched / d.summary.rows_new : 1;
  const warn = overlap < 0.5
    ? `<div class="rp-same" style="background:var(--warning-soft);color:var(--warning)">Only ${d.summary.matched.toLocaleString()} of ${d.summary.rows_new.toLocaleString()} rows exist in both runs — these runs covered different barcodes or filters, so the totals compare different items. Compare two runs of the same batch for a clean read on a parameter change.</div>`
    : "";
  const s = d.summary, sm = s.m[m];

  const pivot = d.pivot.map((p) => ({ ...p, b: p.m[m].base || 0, n: p.m[m].new || 0 }))
    .sort((a, c) => Math.abs(c.n - c.b) - Math.abs(a.n - a.b));
  const shown = cmpState.showAll ? pivot : pivot.slice(0, 15);
  const pivotRows = shown.map((p) => `<tr><td>${escH(p.group)}</td><td>${p.rows_base.toLocaleString()} → ${p.rows_new.toLocaleString()}</td>
      <td>${cmpFmt(p.b)}</td><td>${cmpFmt(p.n)}</td><td>${cmpDelta(p.b, p.n)}</td></tr>`).join("");

  const movers = (d.movers[m] || {})[cmpState.status] || [];
  const moverRows = movers.map((x, i) => `<tr><td class="cmp-l">${escH(x.label)}</td>
      ${isTable ? "" : `<td class="cmp-l">${escH(x.sub)}</td>`}<td>${cmpFmt(x.base)}</td><td>${cmpFmt(x.new)}</td><td>${cmpDelta(x.base, x.new)}</td>
      <td>${x.row ? `<a href="#" class="cmp-jr" data-i="${i}">Journey</a>` : ""}</td></tr>`).join("");
  const moverCols = isTable ? 5 : 6;
  const cnt = (k) => (d.movers[m] || {})[k]?.length || 0;

  const params = d.param_changes.length
    ? d.param_changes.map((c) => `<span class="rp-badge recon" title="${escH(c.path)}">${escH(c.path)}: ${escH(c.base ?? "—")} → ${escH(c.new ?? "—")}</span>`).join(" ")
    : `<span class="muted">No parameter differences between these two runs — any change comes from refreshed raw data or different filters.</span>`;

  body.innerHTML = `
    <div class="cmp-controls">
      ${cmpTableSelect()}
      <label>Baseline<select id="cmp-base">${baseOpts}</select></label>
      <label>Group by<select id="cmp-dim">${d.dims.map((x) => `<option${x === d.dim ? " selected" : ""}>${x}</option>`).join("")}</select></label>
      <label>Measure<select id="cmp-measure">${d.measures.map((x) => `<option value="${x}"${x === m ? " selected" : ""}>${x}${avgTag(x)}</option>`).join("")}</select></label>
    </div>
    <div class="cmp-note muted">Baseline run: ${escH(when(d.base))} · New run: ${escH(when(d.new))}${d.approximate ? " · parameter values for an older file are reconstructed (approximate)" : ""}${isTable ? ` · every row of the ${escH(tableLabel)}, before any join or filter` : ""}</div>
    ${isTable && d.unchanged ? `<div class="rp-same">✓ The ${escH(tableLabel)} is identical in both runs — the parameter changes didn't touch this engine's output.</div>` : ""}
    ${warn}
    <div class="cmp-metrics">
      <div><span>Rows</span><b>${s.rows_base.toLocaleString()} → ${s.rows_new.toLocaleString()}</b></div>
      <div><span>${escH(m)}${avgTag(m)} ${d.agg && d.agg[m] === "mean" ? "overall" : "total"}</span><b>${cmpFmt(sm.base)} → ${cmpFmt(sm.new)}</b><i>${cmpDelta(sm.base, sm.new)}</i></div>
      <div><span>Changed / added / dropped</span><b>${sm.changed_rows.toLocaleString()} / ${s.added.toLocaleString()} / ${s.dropped.toLocaleString()}</b></div>
    </div>
    <div class="cmp-h">What changed in the parameters</div><div>${params}</div>
    <div class="cmp-h">${escH(m)} by ${escH(d.dim.toLowerCase().replace("_", " "))}</div>
    <table class="rp-table cmp-table"><thead><tr><th>${escH(d.dim)}</th><th>Rows</th><th>Base</th><th>New</th><th>Change</th></tr></thead>
      <tbody>${pivotRows}<tr class="cmp-tot"><td>All</td><td>${s.rows_base.toLocaleString()} → ${s.rows_new.toLocaleString()}</td><td>${cmpFmt(sm.base)}</td><td>${cmpFmt(sm.new)}</td><td>${cmpDelta(sm.base, sm.new)}</td></tr></tbody></table>
    ${pivot.length > 15 ? `<a href="#" id="cmp-more" class="cmp-jr">${cmpState.showAll ? "Show top 15" : `Show all ${pivot.length} groups`}</a>` : ""}
    <div class="cmp-h">Biggest movers
      <span class="cmp-tabs">${["changed", "added", "dropped"].map((k) => `<button type="button" class="cmp-tab${k === cmpState.status ? " on" : ""}" data-k="${k}">${k} (${cnt(k)})</button>`).join("")}</span></div>
    <table class="rp-table cmp-table"><thead><tr><th>${isTable ? escH((d.key_cols || []).join(" · ")) : "Barcode × store"}</th>${isTable ? "" : "<th>Department</th>"}<th>Base</th><th>New</th><th>Change</th><th></th></tr></thead>
      <tbody>${moverRows || `<tr><td colspan="${moverCols}" class="muted cmp-l">No ${cmpState.status} rows for ${escH(m)}.</td></tr>`}</tbody></table>`;

  bindCmpTable(body);
  body.querySelector("#cmp-base").onchange = (e) => { cmpState.base = e.target.value; loadCompare(); };
  body.querySelector("#cmp-dim").onchange = (e) => { cmpState.dim = e.target.value; cmpState.showAll = false; loadCompare(); };
  body.querySelector("#cmp-measure").onchange = (e) => { cmpState.measure = e.target.value; drawCompare(); };
  body.querySelectorAll(".cmp-tab").forEach((b) => (b.onclick = () => { cmpState.status = b.dataset.k; drawCompare(); }));
  const more = body.querySelector("#cmp-more");
  if (more) more.onclick = (e) => { e.preventDefault(); cmpState.showAll = !cmpState.showAll; drawCompare(); };
  body.querySelectorAll("a.cmp-jr[data-i]").forEach((a) => (a.onclick = (e) => {
    e.preventDefault();
    const x = movers[+a.dataset.i];
    ensureJourneyOverlay();
    document.body.appendChild(journeyOverlay);   // keep the journey above this panel
    openJourney(x.row, m);
  }));
}

// ---- Parameters in effect when a result file was produced ----
let paramsOverlay = null;
function ensureParamsOverlay() {
  if (paramsOverlay) return paramsOverlay;
  paramsOverlay = h("div", { className: "journey-overlay", hidden: true });
  paramsOverlay.innerHTML = `
    <div class="journey-modal rparams-modal" role="dialog" aria-modal="true">
      <div class="journey-head">
        <div class="journey-head-main">
          <h2 id="rparams-title">Parameters</h2>
          <p class="journey-sub" id="rparams-sub"></p>
        </div>
        <button type="button" class="modal-close" id="rparams-close">×</button>
      </div>
      <div class="journey-body" id="rparams-body"></div>
    </div>`;
  document.body.appendChild(paramsOverlay);
  const close = () => (paramsOverlay.hidden = true);
  paramsOverlay.querySelector("#rparams-close").onclick = close;
  paramsOverlay.addEventListener("click", (e) => { if (e.target === paramsOverlay) close(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !paramsOverlay.hidden) close(); });
  return paramsOverlay;
}

async function openResultParams(fileId) {
  if (!fileId) return;
  const ov = ensureParamsOverlay();
  const body = ov.querySelector("#rparams-body");
  ov.querySelector("#rparams-title").textContent = "Parameters for this result";
  ov.querySelector("#rparams-sub").textContent = fileId.split("/").pop();
  body.innerHTML = `<div class="results-empty">Loading…</div>`;
  ov.hidden = false;
  let d;
  try {
    const r = await fetch("/api/results/params?file=" + encodeURIComponent(fileId));
    d = await r.json();
    if (!r.ok) throw new Error(d.error || "failed");
  } catch (e) {
    body.innerHTML = `<div class="results-empty">Could not load parameters: ${escH(e.message)}</div>`;
    return;
  }
  const produced = new Date(d.file_mtime * 1000).toLocaleString();
  const changedPaths = new Set((d.changed_since || []).map((c) => c.path));
  const badge = d.exact
    ? `<span class="rp-badge exact">✓ Exact snapshot</span> saved when this file was produced (${escH(produced)}).`
    : `<span class="rp-badge recon">≈ Reconstructed</span> from today's config with ${d.reverted_changes} later change(s) rolled back using the parameter log.` +
      (d.unreversible?.length ? ` <b>${d.unreversible.length} list change(s) can't be rolled back</b> (rules lists are only logged as a fingerprint): ${d.unreversible.map(escH).join(", ")}.` : "");
  const changedHtml = (d.changed_since || []).length
    ? `<details class="rp-changed" open><summary>${d.changed_since.length} parameter(s) differ from the live config today</summary>
         <table class="rp-table"><thead><tr><th>Parameter</th><th>Then (this result)</th><th>Now</th></tr></thead><tbody>
         ${d.changed_since.map((c) => `<tr><td class="rp-path">${escH(c.path)}</td><td class="rp-then">${escH(c.then ?? "—")}</td><td class="rp-now">${escH(c.now ?? "—")}</td></tr>`).join("")}
         </tbody></table></details>`
    : `<div class="rp-same">✓ Every parameter is identical to the live config today.</div>`;
  const secHtml = d.sections.map((s) => {
    const on = s.enabled === true ? `<span class="rp-on">ON</span>` : s.enabled === false ? `<span class="rp-off">OFF</span>` : "";
    const nChanged = s.rows.filter((r) => changedPaths.has(r.path)).length;
    const rows = s.rows.map((r) => {
      const hi = changedPaths.has(r.path) ? " rp-hi" : "";
      return `<tr class="${hi}" data-q="${escH((r.path + " " + r.value).toLowerCase())}"><td class="rp-path">${escH(r.path)}</td><td class="rp-val">${escH(r.value)}</td></tr>`;
    }).join("");
    return `<details class="rp-sec"${nChanged ? " open" : ""}><summary><b>${escH(s.key)}</b> ${on}
        <span class="muted">${s.rows.length} values${nChanged ? ` · <span class="rp-warn">${nChanged} differ now</span>` : ""}</span></summary>
        <table class="rp-table"><tbody>${rows}</tbody></table></details>`;
  }).join("");
  const nDiff = (d.changed_since || []).length;
  const actionHtml = `<div class="rp-apply">
      <button type="button" class="btn btn-primary" id="rparams-apply" ${nDiff ? "" : "disabled"}>↺ Set these parameters</button>
      <span id="rparams-apply-msg" class="muted">${nDiff
        ? `Makes ${nDiff} live parameter${nDiff > 1 ? "s" : ""} equal to this run's. Nothing re-runs yet.`
        : "Live parameters already match this run."}</span>
    </div>`;
  body.innerHTML = `
    <div class="rp-note">${badge}</div>
    ${actionHtml}
    ${changedHtml}
    <input type="search" id="rparams-q" class="rp-search" placeholder="Filter parameters (e.g. pbs_multiplier, MC_REQ, sparky)…" autocomplete="off">
    <div id="rparams-secs">${secHtml}</div>`;
  body.querySelector("#rparams-apply").onclick = async () => {
    const btn = body.querySelector("#rparams-apply"), msg = body.querySelector("#rparams-apply-msg");
    const warnApprox = !d.exact
      ? "\n\nThis run has no exact snapshot, so its values are reconstructed from the parameter log (approximate)." +
        (d.unreversible?.length ? ` Rule-list changes (${d.unreversible.join(", ")}) can't be restored and keep today's lists.` : "")
      : "";
    if (!confirm(`Set ${nDiff} live parameter${nDiff > 1 ? "s" : ""} to the values this result was produced with?\n\n` +
                 `Your current values are overwritten (the change is recorded in the parameter log).${warnApprox}`)) return;
    btn.disabled = true; msg.textContent = "Applying…";
    try {
      const r = await fetch("/api/results/params/apply", { method: "POST", headers: { "Content-Type": "application/json" },
                                                            body: JSON.stringify({ file: fileId }) });
      const a = await r.json();
      if (!r.ok) throw new Error(a.error || "failed");
      configCache = null; await loadConfig(true);          // other pages re-read the new values
      const fast = (a.sections || []).filter((k) => ENGINE_META[k]);
      msg.innerHTML = `✓ Applied ${a.applied} parameter${a.applied > 1 ? "s" : ""} (${(a.sections || []).map(escH).join(", ")}). ` +
        (fast.length ? `<a href="#" id="rparams-rerun" class="cmp-jr">⚡ Re-run ${fast.length} affected engine${fast.length > 1 ? "s" : ""} now</a>`
                     : "Run the pipeline to use them.");
      const rr = body.querySelector("#rparams-rerun");
      if (rr) rr.onclick = (e) => { e.preventDefault(); runEngineChain(null, { configKeys: fast }); };
    } catch (e) {
      msg.textContent = "Failed: " + e.message; btn.disabled = false;
    }
  };

  body.querySelector("#rparams-q").oninput = (e) => {
    const q = e.target.value.trim().toLowerCase();
    body.querySelectorAll("#rparams-secs .rp-sec").forEach((sec) => {
      let any = false;
      sec.querySelectorAll("tbody tr").forEach((tr) => {
        const m = !q || tr.dataset.q.includes(q);
        tr.hidden = !m; any = any || m;
      });
      sec.hidden = !any;
      if (q && any) sec.open = true;
    });
  };
}

async function loadResultsFiles(keepFile) {
  const sel = document.getElementById("results-file");
  const wrap = document.getElementById("results-tablewrap");
  if (!sel) return;
  try {
    const r = await fetch("/api/results/files");
    const d = await r.json();
    resultsState.files = d.files || [];
  } catch (e) {
    if (wrap) wrap.innerHTML = `<div class="results-empty">Could not list output files: ${escH(e.message)}</div>`;
    return;
  }
  if (!resultsState.files.length) {
    sel.innerHTML = "";
    if (wrap) wrap.innerHTML = `<div class="results-empty">No final output files yet. Run Modules 1–6 (or 7) to produce one, then come back here.</div>`;
    document.getElementById("results-pager").innerHTML = "";
    document.getElementById("results-stats").textContent = "";
    return;
  }
  sel.innerHTML = resultsState.files.map((f) => {
    const when = new Date(f.mtime * 1000).toLocaleString();
    const rows = f.rows == null ? "?" : f.rows.toLocaleString();
    return `<option value="${escH(f.id)}">${escH(f.name)} · ${rows} rows · ${escH(when)}</option>`;
  }).join("");
  // default: newest file that actually has rows, else newest
  if (!keepFile || !resultsState.file || !resultsState.files.some((f) => f.id === resultsState.file)) {
    const firstNonEmpty = resultsState.files.find((f) => (f.rows || 0) > 0);
    resultsState.file = (firstNonEmpty || resultsState.files[0]).id;
  }
  sel.value = resultsState.file;
  resultsState.offset = 0;
  await loadResultsPage();
}

async function loadResultsPage() {
  const wrap = document.getElementById("results-tablewrap");
  if (!wrap || !resultsState.file) return;
  resultsState.loading = true;
  wrap.innerHTML = `<div class="results-empty">Loading…</div>`;
  const params = new URLSearchParams({
    file: resultsState.file, offset: resultsState.offset,
    limit: resultsState.limit, q: resultsState.q,
  });
  let d;
  try {
    const r = await fetch("/api/results/data?" + params.toString());
    d = await r.json();
    if (!r.ok) throw new Error(d.error || "load failed");
  } catch (e) {
    wrap.innerHTML = `<div class="results-empty">Could not load rows: ${escH(e.message)}</div>`;
    return;
  }
  resultsState.columns = d.columns || [];
  resultsState.rows = d.rows || [];
  resultsState.total = d.total || 0;
  resultsState.total_all = d.total_all || 0;
  resultsState.loading = false;
  drawResultsTable();
  drawResultsPager();
}

function drawResultsTable() {
  const wrap = document.getElementById("results-tablewrap");
  const cols = resultsState.columns;
  if (!resultsState.rows.length) {
    wrap.innerHTML = `<div class="results-empty">No rows${resultsState.q ? " match “" + escH(resultsState.q) + "”" : " in this file"}.</div>`;
    return;
  }
  const thead = "<tr>" + cols.map((c) => `<th>${escH(c)}</th>`).join("") + "</tr>";
  const rowsHtml = resultsState.rows.map((row, ri) => {
    const tds = cols.map((c) => {
      const num = RESULT_NUM_COLS.has(c) ? " is-num" : "";
      const v = row[c];
      return `<td class="jcell${num}" data-ri="${ri}" data-col="${escH(c)}" title="Trace ${escH(c)}">${escH(v)}</td>`;
    }).join("");
    return `<tr>${tds}</tr>`;
  }).join("");
  wrap.innerHTML = `<table class="results-table"><thead>${thead}</thead><tbody>${rowsHtml}</tbody></table>`;
  wrap.querySelectorAll(".jcell").forEach((td) => {
    td.onclick = () => {
      const row = resultsState.rows[+td.dataset.ri];
      openJourney(row, td.dataset.col);
    };
  });
}

function drawResultsPager() {
  const pager = document.getElementById("results-pager");
  const stats = document.getElementById("results-stats");
  const { offset, limit, total, total_all, q } = resultsState;
  const from = total ? offset + 1 : 0;
  const to = Math.min(offset + limit, total);
  stats.textContent = q
    ? `${total.toLocaleString()} match · ${total_all.toLocaleString()} total`
    : `${total_all.toLocaleString()} rows`;
  if (!total) { pager.innerHTML = ""; return; }
  const prevDis = offset <= 0 ? "disabled" : "";
  const nextDis = offset + limit >= total ? "disabled" : "";
  pager.innerHTML = `
    <button type="button" class="btn btn-outline btn-sm" id="pg-prev" ${prevDis}>← Prev</button>
    <span class="results-pageinfo">${from.toLocaleString()}–${to.toLocaleString()} of ${total.toLocaleString()}</span>
    <button type="button" class="btn btn-outline btn-sm" id="pg-next" ${nextDis}>Next →</button>
  `;
  const prev = pager.querySelector("#pg-prev");
  const next = pager.querySelector("#pg-next");
  if (prev) prev.onclick = () => { resultsState.offset = Math.max(0, offset - limit); loadResultsPage(); };
  if (next) next.onclick = () => { resultsState.offset = offset + limit; loadResultsPage(); };
}

// ---- Journey popup --------------------------------------------------------
let journeyOverlay = null;
let journeyRow = null;
const journeyHistory = [];

function ensureJourneyOverlay() {
  if (journeyOverlay) return journeyOverlay;
  journeyOverlay = h("div", { className: "journey-overlay", hidden: true });
  journeyOverlay.innerHTML = `
    <div class="journey-modal" role="dialog" aria-modal="true">
      <div class="journey-head">
        <div class="journey-head-main">
          <div class="journey-crumbs" id="journey-crumbs"></div>
          <h2 id="journey-title"></h2>
          <p class="journey-sub" id="journey-sub"></p>
        </div>
        <button type="button" class="modal-close" id="journey-close">×</button>
      </div>
      <div class="journey-id" id="journey-id"></div>
      <div class="journey-banner" id="journey-banner"></div>
      <div class="journey-body" id="journey-body"></div>
    </div>`;
  document.body.appendChild(journeyOverlay);
  journeyOverlay.addEventListener("click", (e) => {
    if (e.target === journeyOverlay) closeJourney();
  });
  journeyOverlay.querySelector("#journey-close").onclick = closeJourney;
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && journeyOverlay && !journeyOverlay.hidden) closeJourney();
  });
  return journeyOverlay;
}

function closeJourney() {
  if (journeyOverlay) journeyOverlay.hidden = true;
  journeyHistory.length = 0;
}

async function openJourney(row, column, isCrumb) {
  journeyRow = row;
  ensureJourneyOverlay();
  journeyOverlay.hidden = false;
  if (!isCrumb) journeyHistory.length = 0;
  const bodyEl = journeyOverlay.querySelector("#journey-body");
  bodyEl.innerHTML = `<div class="journey-loading">Tracing ${escH(column)}…</div>`;
  let d;
  try {
    const r = await fetch("/api/journey", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ row, column }),
    });
    d = await r.json();
    if (!r.ok) throw new Error(d.error || "journey failed");
  } catch (e) {
    bodyEl.innerHTML = `<div class="journey-loading">Could not trace this value: ${escH(e.message)}</div>`;
    return;
  }
  if (journeyHistory[journeyHistory.length - 1] !== column) journeyHistory.push(column);
  renderJourney(d);
}

function renderJourney(d) {
  const o = journeyOverlay;
  // Top: generic "Calculation breakdown" title + breadcrumb identity row.
  o.querySelector("#journey-title").innerHTML = `Calculation breakdown`;
  o.querySelector("#journey-sub").textContent = d.subtitle || "";

  // Clickable in-popup drill-down crumbs — only shown when the user has
  // navigated through more than one column (i.e. drilled down).
  const crumbs = o.querySelector("#journey-crumbs");
  if (journeyHistory.length > 1) {
    crumbs.innerHTML = journeyHistory.map((c, i) =>
      (i < journeyHistory.length - 1
        ? `<button type="button" class="journey-crumb" data-col="${escH(c)}">${escH(c)}</button><span class="journey-crumb-sep">›</span>`
        : `<span class="journey-crumb is-current">${escH(c)}</span>`)).join("");
    crumbs.querySelectorAll(".journey-crumb[data-col]").forEach((b) => {
      b.onclick = () => {
        const idx = journeyHistory.indexOf(b.dataset.col);
        if (idx >= 0) journeyHistory.length = idx;
        openJourney(journeyRow, b.dataset.col, true);
      };
    });
  } else {
    crumbs.innerHTML = "";
  }

  // Identity row — breadcrumb-style VALUE › VALUE › VALUE (small-caps labels
  // underneath aren't needed; the values speak for themselves).
  const idEl = o.querySelector("#journey-id");
  const idItems = (d.identity || []).filter(c => (c.value || "").trim() !== "");
  idEl.innerHTML = idItems.map((c, i) =>
    `<span class="journey-crumb-val" title="${escH(c.label)}">${escH(c.value || "—")}</span>` +
    (i < idItems.length - 1 ? `<span class="journey-crumb-sep">›</span>` : "")
  ).join("");

  // One banner line at top saying what we're tracing and the final value.
  const headerBanner = o.querySelector("#journey-banner");
  if (headerBanner) {
    const valTxt = d.value === "" ? "—" : d.value;
    headerBanner.innerHTML =
      `<span class="banner-k">${escH(d.column)}</span>` +
      `<span class="banner-eq">=</span>` +
      `<span class="banner-v">${escH(valTxt)}</span>`;
  }

  // Stages.
  const bodyEl = o.querySelector("#journey-body");
  bodyEl.innerHTML = (d.stages || []).map((s, i) => stageHtml(s, i, (d.stages || []).length)).join("");
  bodyEl.querySelectorAll("[data-jcol]").forEach((el) => {
    el.onclick = () => openJourney(journeyRow, el.dataset.jcol, true);
  });
}

/**
 * stage schema:
 *   badge       — step number for the circle (defaults to i+1)
 *   title       — step title (rendered uppercase, small-caps)
 *   eyebrow     — optional very small label above title
 *   calc        — [{label, note?, value, highlight?, big?}] rows: label left, value bold right
 *   outcome     — {text, highlight?} chip rendered at bottom of the step
 *   keyvals     — join keys as chips (kept for compatibility)
 *   checks      — pass/fail chips row
 *   params      — tunable parameter chips with values
 *   inputs      — clickable column chips (drill-down)
 *   engine      — open engine editor button key
 *   sql         — collapsible SQL text
 *   lines       — plain text lines (used sparingly; prefer calc rows)
 */
function stageHtml(s, idx, total) {
  const stepNo = s.badge != null ? s.badge : (idx + 1);
  const isLast = idx === total - 1;

  let body = "";

  // Calc rows — the big win: label left, right-aligned value, optional
  // dotted leader; a highlighted value is wrapped in a filled chip.
  if (s.calc && s.calc.length) {
    body += `<div class="calc-rows">` + s.calc.map((c) => {
      const label = c.label ? `<span class="calc-k">${escH(c.label)}</span>` : "";
      const note = c.note ? `<span class="calc-note"> — ${escH(c.note)}</span>` : "";
      const vClass = "calc-v" + (c.highlight ? " is-hi" : "") + (c.big ? " is-big" : "");
      const value = c.value === "" || c.value == null ? "—" : c.value;
      const vHtml = c.highlight
        ? `<span class="calc-v-chip">${escH(value)}</span>`
        : escH(value);
      return `<div class="calc-row ${c.highlight ? "is-hi" : ""}">
                <div class="calc-left">${label}${note}</div>
                <div class="${vClass}">${vHtml}</div>
              </div>`;
    }).join("") + `</div>`;
  }

  // Clickable "input" column chips — subdued, line-up with calc rows.
  if (s.inputs && s.inputs.length) {
    body += `<div class="stage-chips">` + s.inputs.map((inp) =>
      `<button type="button" class="stage-input" data-jcol="${escH(inp.col)}"><span class="si-k">${escH(inp.col)}</span><span class="si-v">${escH(inp.value === "" ? "—" : inp.value)}</span></button>`).join("") + `</div>`;
  }

  // Pass/fail check chips.
  if (s.checks && s.checks.length) {
    body += `<div class="stage-chips">` + s.checks.map((c) =>
      `<button type="button" class="stage-check ${c.ok ? "ok" : "bad"} ${c.hi ? "hi" : ""}" data-jcol="${escH(c.col)}"><span class="chk-mark">${c.ok ? "✓" : "✕"}</span><span class="chk-k">${escH(c.col)}</span><span class="chk-v">${escH(c.value === "" ? "—" : c.value)}</span></button>`).join("") + `</div>`;
  }

  // Join-key chips.
  if (s.keyvals && s.keyvals.length) {
    body += `<div class="stage-keys">` +
      s.keyvals.map((k) => `<span class="stage-key"><span class="sk-k">${escH(k.col)}</span>=<span class="sk-v">${escH(k.value === "" ? "—" : k.value)}</span> <span class="sk-ref">→ ${escH(k.ref)}</span></span>`).join("") + `</div>`;
  }

  // Tunable params with values.
  if (s.params && s.params.length) {
    body += `<details class="stage-params-wrap"><summary class="stage-params-sum">Show ${s.params.length} parameter${s.params.length===1?"":"s"}</summary><div class="stage-params">` +
      s.params.map((p) => `<span class="stage-param"><span class="sk-k">${escH(p.name)}</span>=<span class="sk-v">${escH(p.value)}</span></span>`).join("") + `</div></details>`;
  }

  // Plain lines, as a fallback.
  if (s.lines && s.lines.length) {
    const nonEmpty = s.lines.filter(l => l && l.trim());
    if (nonEmpty.length) body += nonEmpty.map(l => `<div class="stage-line">${escH(l)}</div>`).join("");
  }

  // Outcome chip at bottom (big filled chip summarizing this step's result).
  if (s.outcome && s.outcome.text) {
    body += `<div class="stage-outcome ${s.outcome.highlight ? 'is-hi' : ''}">${escH(s.outcome.text)}</div>`;
  }

  // Action buttons (edit engine, show sql).
  let actions = "";
  if (s.engine) {
    actions += `<button type="button" class="btn btn-outline btn-sm" data-open-engine="${escH(s.engine)}">Open ${escH(s.engine)} editor →</button>`;
  }
  if (actions) body += `<div class="stage-actions">${actions}</div>`;
  if (s.sql) {
    body += `<details class="stage-sql"><summary>Show SQL</summary><pre>${escH(s.sql)}</pre></details>`;
  }

  return `
    <div class="jstage ${isLast ? "is-last" : ""}">
      <div class="jstage-rail"><span class="jstage-badge">${escH(stepNo)}</span></div>
      <div class="jstage-card">
        ${s.eyebrow ? `<div class="jstage-mod">${escH(s.eyebrow)}</div>` : ""}
        <div class="jstage-title">${escH(s.title || "")}</div>
        ${body}
      </div>
    </div>`;
}

// delegate "Open <engine> editor" buttons (rendered via innerHTML)
document.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-open-engine]");
  if (!btn) return;
  const map = {
    cat6_rules: "cat6-rules", sparky_rules: "sparky-rules", barcode_rules: "barcode-rules",
    mc_rules: "mc-rules", option_rules: "option-rules", art_rules: "art-rules",
    mrp_rules: "mrp-rules", sz_rules: "sz-rules",
  };
  const view = map[btn.dataset.openEngine];
  if (view) { closeJourney(); activateView(view); }
});

// ============================================================
//  Run & parameter logs
// ============================================================
const logsState = { tab: "timeline" };

function fmtTs(ts) {
  if (!ts) return "—";
  const d = new Date(ts * 1000);
  if (isNaN(d)) return String(ts);
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}
function fmtDur(s) {
  if (s == null) return "—";
  if (s < 1) return `${Math.round(s*1000)}ms`;
  if (s < 60) return `${s.toFixed(1)}s`;
  const m = Math.floor(s / 60), r = Math.round(s - m*60);
  return `${m}m ${r}s`;
}
function paramVal(v) {
  if (v === null || v === undefined) return "—";
  if (typeof v === "string" && v.length > 60) return v.slice(0, 60) + "…";
  return String(v);
}

// ============================================================
//  Most changed parameters
// ============================================================
const psState = { days: 0, q: "", section: "", open: new Set() };

function timeAgo(ts) {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 90) return "just now";
  if (s < 5400) return Math.round(s / 60) + " min ago";
  if (s < 129600) return Math.round(s / 3600) + " h ago";
  if (s < 86400 * 45) return Math.round(s / 86400) + " days ago";
  return new Date(ts * 1000).toLocaleDateString();
}

async function renderParamStatsView() {
  const body = document.getElementById("param-stats-body");
  if (!body) return;
  body.innerHTML = `
    <div class="view-heading">
      <h1>Most changed parameters</h1>
      <p class="view-sub">Ranked from the parameter log: which settings you keep adjusting, how many different values you've tried, and where they stand now compared with the default.</p>
    </div>
    <div class="results-toolbar">
      <label class="results-field">Period
        <select id="ps-days">
          <option value="0">All time</option><option value="30">Last 30 days</option><option value="7">Last 7 days</option>
        </select>
      </label>
      <label class="results-field">Section
        <select id="ps-section"><option value="">All sections</option></select>
      </label>
      <label class="results-field results-search">Search
        <input id="ps-q" type="search" placeholder="e.g. bucket_days, mc_rules…" autocomplete="off">
      </label>
      <button type="button" id="ps-refresh" class="btn btn-outline btn-sm">↻ Refresh</button>
    </div>
    <div id="ps-content"><div class="logs-empty">Loading…</div></div>`;
  const content = body.querySelector("#ps-content");
  let d;
  try {
    d = await (await fetch("/api/logs/param-stats?days=" + psState.days)).json();
  } catch (e) {
    content.innerHTML = `<div class="logs-empty">Could not load: ${escH(e.message)}</div>`;
    return;
  }
  const secSel = body.querySelector("#ps-section");
  d.sections.forEach((s) => secSel.insertAdjacentHTML("beforeend",
    `<option value="${escH(s.section)}"${s.section === psState.section ? " selected" : ""}>${escH(RULES_PAGE_META[s.section]?.label || s.section)} (${s.count})</option>`));
  body.querySelector("#ps-days").value = String(psState.days);
  body.querySelector("#ps-q").value = psState.q;
  body.querySelector("#ps-days").onchange = (e) => { psState.days = +e.target.value; renderParamStatsView(); };
  secSel.onchange = (e) => { psState.section = e.target.value; drawParamStats(d); };
  body.querySelector("#ps-q").oninput = (e) => { psState.q = e.target.value; drawParamStats(d); };
  body.querySelector("#ps-refresh").onclick = renderParamStatsView;
  drawParamStats(d);
}

function drawParamStats(d) {
  const content = document.getElementById("ps-content");
  if (!d.parameters.length) {
    content.innerHTML = `<div class="logs-empty">No parameter changes ${d.days ? `in the last ${d.days} days` : "recorded yet"}. Edit a value on any rules page or on All parameters and save — it will show up here.</div>`;
    return;
  }
  const q = psState.q.trim().toLowerCase();
  const rows = d.parameters.filter((r) => (!psState.section || r.section === psState.section) &&
    (!q || r.path.toLowerCase().includes(q)));
  const max = Math.max(1, ...d.parameters.map((r) => r.count));
  const top = d.parameters[0];
  const secMax = Math.max(1, ...d.sections.map((s) => s.count));

  const secBars = d.sections.slice(0, 8).map((s) => `
    <button type="button" class="ps-sec${s.section === psState.section ? " on" : ""}" data-s="${escH(s.section)}" title="Show only ${escH(s.section)}">
      <span class="ps-sec-name">${escH(RULES_PAGE_META[s.section]?.label || s.section)}</span>
      <span class="ps-sec-bar"><i style="width:${Math.round(s.count / secMax * 100)}%"></i></span>
      <b>${s.count}</b></button>`).join("");

  const body = rows.map((r, i) => {
    const meta = RULES_PAGE_META[r.section];
    const rest = r.path.slice(r.section.length + 1);
    const isDef = String(r.current) === String(r.default);
    const open = psState.open.has(r.path);
    const hist = r.history.map((h2) => `<tr><td>${escH(new Date(h2.ts * 1000).toLocaleString())}</td>
        <td class="rp-val">${escH(paramVal(h2.from))} → ${escH(paramVal(h2.to))}</td>
        <td>${escH(h2.source.startsWith("restore:") ? "restored from " + h2.source.slice(8) : h2.source === "ui" ? "saved in UI" : h2.source)}</td></tr>`).join("");
    return `<tr class="ps-row${open ? " open" : ""}" data-p="${escH(r.path)}">
      <td class="ps-rank">${i + 1}</td>
      <td class="ps-path"><span class="ps-chip">${escH(meta?.label || r.section)}</span> <b>${escH(rest || r.section)}</b>
        ${meta ? `<a href="#" class="cmp-jr ps-open" data-v="${meta.view}">open page</a>` : ""}</td>
      <td class="ps-count"><span class="ps-bar"><i style="width:${Math.round(r.count / max * 100)}%"></i></span><b>${r.count}</b></td>
      <td>${r.distinct_values}</td>
      <td title="Times a change set the value back to one it had before">${r.reverts || "—"}</td>
      <td title="${escH(new Date(r.last_ts * 1000).toLocaleString())}">${escH(timeAgo(r.last_ts))}</td>
      <td class="rp-val">${escH(paramVal(r.current))}</td>
      <td class="rp-val ${isDef ? "ps-def" : "ps-nodef"}">${escH(paramVal(r.default))}${isDef ? "" : " ●"}</td></tr>
      ${open ? `<tr class="ps-hist"><td></td><td colspan="7"><table class="rp-table"><thead><tr><th>When</th><th>Change</th><th>How</th></tr></thead><tbody>${hist}</tbody></table>
        ${r.count > r.history.length ? `<div class="muted" style="font-size:11.5px">Showing the latest ${r.history.length} of ${r.count} changes.</div>` : ""}</td></tr>` : ""}`;
  }).join("");

  content.innerHTML = `
    <div class="cmp-metrics">
      <div><span>Config saves</span><b>${d.saves.toLocaleString()}</b></div>
      <div><span>Parameter changes / distinct parameters</span><b>${d.total_changes.toLocaleString()} / ${d.parameters.length.toLocaleString()}</b></div>
      <div><span>Most changed</span><b style="font-size:12.5px;word-break:break-all">${escH(top.path)}</b><i>${top.count} changes · ${top.distinct_values} values tried</i></div>
    </div>
    <div class="cmp-h">By section <span class="muted" style="font-weight:400">click to filter</span></div>
    <div class="ps-secs">${secBars}</div>
    <div class="cmp-h">Parameters <span class="muted" style="font-weight:400">${rows.length} shown · click a row for its history · ● = differs from default</span></div>
    <div class="logs-tablewrap"><table class="logs-table ps-table"><thead><tr>
      <th>#</th><th>Parameter</th><th>Changes</th><th>Values tried</th><th>Reverted</th><th>Last changed</th><th>Now</th><th>Default</th></tr></thead>
      <tbody>${body || `<tr><td colspan="8" class="logs-empty">Nothing matches the filter.</td></tr>`}</tbody></table></div>`;

  content.querySelectorAll(".ps-sec").forEach((b) => (b.onclick = () => {
    psState.section = psState.section === b.dataset.s ? "" : b.dataset.s;
    const sel = document.getElementById("ps-section"); if (sel) sel.value = psState.section;
    drawParamStats(d);
  }));
  content.querySelectorAll("tr.ps-row").forEach((tr) => (tr.onclick = (e) => {
    if (e.target.closest("a")) return;
    const p = tr.dataset.p;
    psState.open.has(p) ? psState.open.delete(p) : psState.open.add(p);
    drawParamStats(d);
  }));
  content.querySelectorAll("a.ps-open").forEach((a) => (a.onclick = (e) => { e.preventDefault(); activateView(a.dataset.v); }));
}

async function renderLogsView() {
  const body = document.getElementById("logs-body");
  if (!body) return;
  body.innerHTML = `
    <div class="view-heading">
      <h1>Run &amp; parameter logs</h1>
      <p class="view-sub">Every pipeline run, engine re-run, and config save is recorded in append-only JSONL files in <code>output/logs/</code>. Newest first.</p>
    </div>
    <div class="logs-tabs">
      <button type="button" class="tab-btn ${logsState.tab==='timeline'?'active':''}" data-tab="timeline">Timeline</button>
      <button type="button" class="tab-btn ${logsState.tab==='runs'?'active':''}" data-tab="runs">Runs</button>
      <button type="button" class="tab-btn ${logsState.tab==='params'?'active':''}" data-tab="params">Parameter changes</button>
      <button type="button" class="btn btn-outline btn-sm logs-refresh" id="logs-refresh">↻ Refresh</button>
    </div>
    <div id="logs-content" class="logs-content"></div>
  `;
  body.querySelectorAll(".tab-btn[data-tab]").forEach((t) => {
    t.onclick = () => { logsState.tab = t.dataset.tab; renderLogsView(); };
  });
  body.querySelector("#logs-refresh").onclick = renderLogsView;
  const content = body.querySelector("#logs-content");
  content.innerHTML = `<div class="logs-empty">Loading…</div>`;
  try {
    const url = `/api/logs/${logsState.tab}`;
    const d = await (await fetch(url)).json();
    const entries = d.entries || [];
    if (!entries.length) {
      content.innerHTML = `<div class="logs-empty">No entries yet. Run a module or save a config change to populate this log.</div>`;
      return;
    }
    if (logsState.tab === "timeline") renderTimeline(content, entries);
    else if (logsState.tab === "runs") renderRunsTable(content, entries);
    else renderParamsTable(content, entries);
  } catch (e) {
    content.innerHTML = `<div class="logs-empty">Could not load logs: ${escH(e.message)}</div>`;
  }
}

function renderTimeline(root, entries) {
  const rows = entries.map((e) => {
    if (e.event === "run") return renderTimelineRun(e);
    if (e.event === "config") return renderTimelineConfig(e);
    return "";
  }).join("");
  root.innerHTML = `<div class="logs-timeline">${rows}</div>`;
}

function renderTimelineRun(e) {
  const okCls = e.status === "ok" ? "ok" : "bad";
  const dur = fmtDur(e.duration_s);
  const files = (e.files || []).map((f) =>
    `<span class="log-file">${escH(f.name)}${f.rows!=null?` <span class="log-file-rows">(${f.rows.toLocaleString()} rows)</span>`:""}</span>`).join("");
  const paramsStr = e.params && Object.keys(e.params).length
    ? Object.entries(e.params).map(([k,v]) => `${escH(k)}=${escH(paramVal(v))}`).join(", ")
    : "—";
  const kindLabel = e.kind === "engine" ? `⚡ engine · ${escH(e.target)}`
                  : e.kind === "option_listing" ? `🧭 option listing · ${escH(e.target)}`
                  : `▶ module · ${escH(e.target)}`;
  const errBlock = e.status === "error" && e.error
    ? `<div class="log-err">${escH(e.error)}</div>` : "";
  return `
    <div class="log-row log-run ${okCls}">
      <div class="log-icon">${e.status==='ok'?'✓':'✕'}</div>
      <div class="log-body">
        <div class="log-head">
          <span class="log-ts">${escH(fmtTs(e.ts))}</span>
          <span class="log-kind">${kindLabel}</span>
          <span class="log-name">${escH(e.name || "")}</span>
          <span class="log-dur">${dur}</span>
        </div>
        <div class="log-meta">params: ${paramsStr}</div>
        ${files ? `<div class="log-files">${files}</div>` : ""}
        ${errBlock}
      </div>
    </div>`;
}

function renderTimelineConfig(e) {
  const changes = (e.changes || []).slice(0, 50).map((c) =>
    `<div class="log-change">
       <span class="log-path">${escH(c.path)}</span>
       <span class="log-from">${escH(paramVal(c.from))}</span>
       <span class="log-arrow">→</span>
       <span class="log-to">${escH(paramVal(c.to))}</span>
     </div>`).join("");
  const more = (e.changes || []).length > 50
    ? `<div class="log-more">… and ${e.changes.length - 50} more</div>` : "";
  return `
    <div class="log-row log-config">
      <div class="log-icon">✎</div>
      <div class="log-body">
        <div class="log-head">
          <span class="log-ts">${escH(fmtTs(e.ts))}</span>
          <span class="log-kind">✎ config save</span>
          <span class="log-name">${e.n_changes || (e.changes||[]).length} change(s)</span>
        </div>
        <div class="log-changes">${changes}${more}</div>
      </div>
    </div>`;
}

function renderRunsTable(root, entries) {
  const rows = entries.map((e) => {
    const okCls = e.status === "ok" ? "ok" : "bad";
    const files = (e.files || []).map((f) =>
      `<div class="log-file">${escH(f.name)}${f.rows!=null?` <span class="log-file-rows">(${f.rows.toLocaleString()})</span>`:""}</div>`).join("");
    const paramsStr = e.params && Object.keys(e.params).length
      ? Object.entries(e.params).map(([k,v]) => `${escH(k)}=${escH(paramVal(v))}`).join(", ")
      : "—";
    const kind = e.kind === "engine" ? `⚡ engine` : e.kind === "option_listing" ? `🧭 option listing` : `▶ module`;
    return `
      <tr class="${okCls}">
        <td class="mono small">${escH(fmtTs(e.ts))}</td>
        <td>${kind}</td>
        <td class="mono"><strong>${escH(e.target)}</strong></td>
        <td>${escH(e.name || "")}</td>
        <td class="small">${paramsStr}</td>
        <td class="right small">${fmtDur(e.duration_s)}</td>
        <td class="small">${e.status==='ok'?'<span class="pill-ok">✓ ok</span>':`<span class="pill-bad">✕ ${escH(e.error||'error')}</span>`}</td>
        <td class="small">${files || "—"}</td>
      </tr>`;
  }).join("");
  root.innerHTML = `
    <div class="logs-tablewrap">
      <table class="logs-table">
        <thead><tr>
          <th>When</th><th>Kind</th><th>Target</th><th>Name</th>
          <th>Params</th><th class="right">Duration</th><th>Status</th><th>Output files</th>
        </tr></thead>
        <tbody>${rows}</tbody>
      </table>
    </div>`;
}

function renderParamsTable(root, entries) {
  const rows = entries.map((e) => {
    const changes = (e.changes || []).map((c) =>
      `<div class="log-change">
         <span class="log-path">${escH(c.path)}</span>
         <span class="log-from">${escH(paramVal(c.from))}</span>
         <span class="log-arrow">→</span>
         <span class="log-to">${escH(paramVal(c.to))}</span>
       </div>`).join("");
    return `
      <tr>
        <td class="mono small">${escH(fmtTs(e.ts))}</td>
        <td class="small">${e.n_changes || (e.changes||[]).length}</td>
        <td>${changes || "—"}</td>
      </tr>`;
  }).join("");
  root.innerHTML = `
    <div class="logs-tablewrap">
      <table class="logs-table">
        <thead><tr><th>When</th><th class="right">#</th><th>Changes</th></tr></thead>
        <tbody>${rows}</tbody>
      </table>
    </div>`;
}

// ============================================================
//  Bootstrap
// ============================================================
renderQueriesDrawer();
