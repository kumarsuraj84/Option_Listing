# Allocation App — Usage Guide

How to run the allocation pipeline, edit queries and rule parameters, save
those changes, and re-run to fetch **live data** with the changes applied.

---

## 0. Open the app

- **On the server:** <http://127.0.0.1:8642/>
- **From another PC on the network:** <http://10.0.1.12:8642/>
  (requires the inbound firewall rule for TCP 8642 — see the end of this doc).

You land on the **"Create Allocation"** screen — the main pipeline runner.

---

## 1. Pick your data source (top-right toggle)

- **Sample CSVs** — runs off the CSV files in the project folder. Good for
  testing; works out of the box.
- **Oracle DB** — runs the live SQL queries against Ginesys. Use this to fetch
  **live data**. (See the note at the bottom about the Oracle driver.)

You can also override the source **per dataset** in **Settings (advanced)** —
each dataset can be set to `inherit` (follow the toggle), `db`, or `csv`.

---

## 2. Run the pipeline

**One click:** press **▶ Run all modules** (top-right). It runs Modules 1 → 7
in order. Watch the progress tracker fill in as each stage finishes.

**Step by step:** each module card has its own **Run module** button. Run them
**in order 1 → 7** — every module reads the previous module's output from disk.

### What each module does

| # | Module | What happens | Output |
|---|--------|-------------|--------|
| 1 | **Fetch raw data** | Pulls GRC + all master/filter/requirement tables from the chosen source. Also *computes* any requirement table whose rules engine is enabled. | `output/module1/*.csv` |
| 2 | **Build grid + enrich** | Enriches GRC with item master, keeps active stores, cross-joins into a BARCODE × STORE grid, adds lifecycle / article grid + `ALLOCATION_OPTION` | `output/module2/grid.csv` |
| 3 | **System filters** | Marks each row Y/N for CAT6 / MC / CLR / Block filters (nothing dropped yet) | `output/module3/annotated.csv` |
| 4 | **Manual filters** | Apply your own exclusion rules, compute `PASS` | `output/module4/base.csv` + `full_grid.csv` |
| 5 | **Join requirements** | Joins the 8 requirement tables (barcode / mc / article / mrp / option / sparky / size / table) onto passing rows | `output/module5/with_requirements.csv` |
| 6 | **Eligible qty + export** | Computes `ELIGIBLE_QTY`, rounds numbers, exports Excel | `output/module6/final_<timestamp>.xlsx` |
| 7 | **Sort + export** | Sorts by your configured keys, exports the final file | `output/module7/sorted_<timestamp>.xlsx` |

---

## 3. Download results

When a module finishes, its card shows the output file(s) with row counts and a
**download link**. The final deliverable is **Module 7's sorted Excel** (or
Module 6's if you don't need custom sorting).

---

## 4. Changing a **query** (SQL for a dataset)

Used when the data source is **Oracle DB**. Each dataset's SQL lives in
`pipeline_config.json` and is editable in the UI.

1. In the left sidebar, expand **Queries**.
2. Click the dataset name you want (e.g. `grc`, `item_master`, `barcode_req`).
3. Edit the SQL in the text box.
4. (Optional) Click **Test run (first 10 rows)** to preview the result without
   running the whole pipeline. The preview caps at 10 rows.
5. Click **Save query**. You'll see **"Saved"** — the SQL is written to
   `pipeline_config.json` and will be used on the **next run**.

---

## 5. Changing a **rule parameter** (rules engines)

Rules engines let the app **compute** a dataset from raw inputs instead of
fetching a pre-built table. They're in the sidebar under **Grid root** and the
**Rules** / **Base views (feed)** groups — e.g. **V_GRC rules**, **CAT6 filter
rules**, **SPARKY_REQ rules**, **BARCODE_REQ rules**, **MC_REQ rules**,
**OPTION_REQ rules**, **ARTICLE_REQ rules**, **MRP_REQ rules**, **SZ_REQ
rules**, plus the base-view engines (V_ALLOCATION, V_WH_STOCK, etc.).

To change a rule:

1. Click the rule in the sidebar (e.g. **CAT6 filter rules**).
2. Find the **Enabled** toggle at the top:
   - **Enabled** → Module 1 **computes** this dataset from its raw inputs using
     the parameters below.
   - **Disabled** → Module 1 just fetches the pre-built table via its query/CSV.
3. Edit the parameters (thresholds, multipliers, lookback weeks, clauses,
   match columns, etc.).
4. Some engines have an **"Apply SQL changes"** button — this only syncs edited
   SQL snippets back into the numeric fields above; it does **not** run anything.
5. Click **Save all rules** (or **Save**). You'll see
   **"Saved · will apply on next Module 1 run"** — changes are written to
   `pipeline_config.json`.

You can also edit **per-module settings** (join columns, filter keys, the
eligible-qty formula, sort keys) by clicking **Configure →** on the module card,
then **Save** on that card.

---

## 6. How saving works

- **Every** editor (queries, rules, module config, Settings) saves to the same
  `pipeline_config.json` via the **Save** button on that panel.
- Saving does **not** require an app restart. The pipeline **re-reads
  `pipeline_config.json` at the start of every module run**, so a saved change
  takes effect the next time you click **Run**.
- Confirmation text tells you when it applies, e.g.
  *"Saved · will apply on next run"* or *"…on next Module 1 run"*.
- **Settings (advanced)** also has a **Reset to defaults** option if you need to
  revert the whole config.

> Nothing changes on disk data until you actually **run** the affected module —
> saving only records the settings.

---

## 7. Re-run to fetch **live data** with your changes applied

After saving query and/or rule changes, do this to produce a fresh file from
live Oracle data:

1. **Set the source to Oracle DB** — flip the top-right toggle to **Oracle DB**
   (or, for a single dataset, set its `source_mode` to `db` in
   **Settings (advanced)**).
2. **Run Module 1 — Fetch raw data.** This is the step that actually pulls live
   data and applies your changes:
   - Datasets with an **enabled rules engine** are **recomputed** from their raw
     inputs using your new parameters.
   - Datasets you left on the plain query path are **re-fetched** using your
     edited SQL.
   - New CSVs are written to `output/module1/`.
3. **Run Modules 2 → 7** (or use **▶ Run all modules**). Modules 2–7 read from
   disk, so they only reflect your changes **after** Module 1 has refreshed the
   raw data. Running them propagates the new data all the way to the final
   export.
4. **Download** the final file from **Module 7** (or Module 6).

**Quick version:** Save your edits → switch to **Oracle DB** → click
**▶ Run all modules** → download Module 7's `sorted_*.xlsx`.

> If you only changed a **downstream** setting (Module 4 manual filters, Module 5
> join columns, Module 6 formula, or Module 7 sort keys) and the raw data is
> already fresh, you can skip Module 1 and just re-run from the module you
> changed onward — it won't refetch upstream data.

---

## Typical everyday flow

1. Open the app.
2. (Optional) Edit queries / rules and **Save**.
3. Choose **Sample CSVs** (testing) or **Oracle DB** (live).
4. Click **▶ Run all modules**.
5. Wait for all 7 stages to complete.
6. Download **Module 7's `sorted_*.xlsx`** — your allocation base file.

---

## Notes / caveats

- **Oracle DB mode driver:** live DB mode needs an Oracle driver and
  credentials. The original `cx_Oracle` has no build for Python 3.13; the
  recommended fix is to switch to `python-oracledb` (thin mode, no Instant
  Client needed) and add a `.env` with the DB password. Until that's set up,
  use **Sample CSVs** mode.
- **Run order matters:** Modules read the previous module's output from disk, so
  always run 1 → 7 (or the changed module onward).
- **Dev server:** the app runs on Flask's development server — fine for internal
  LAN use, not a production deployment.
- **Network access:** to reach the app from other machines, an inbound firewall
  rule for TCP 8642 must exist (run in an Administrator PowerShell):

  ```powershell
  New-NetFirewallRule -DisplayName "Allocation App 8642" -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8642 -Profile Any
  ```
