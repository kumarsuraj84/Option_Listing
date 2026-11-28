# Changelog

All notable changes to this project are recorded here. There is no git
history for this project (not a git repo), so entries are added manually
as work is completed — newest first.

Format loosely follows [Keep a Changelog](https://keepachangelog.com/).

## [Unreleased]

_Nothing pending yet._

## 2026-11-20 — Module 9: balances after every round

- The allocation sheet now has `GRC_LEFT_R1..R3` and `<REQ>_LEFT_R1..R3` (what was left once each round finished);
  `GRC_LEFT` / `<REQ>_LEFT` stay as the final values. `barcode_summary` gets `GRC_LEFT_R1..R3`.
- New sheet `round_balances`: per round pieces given, rows served, and total GRC / requirement left.

## 2026-11-20 — Module 1: run datasets individually

- New collapsible "Individual datasets" panel in the Module 1 card. Tables are grouped by requirement
  (barcode, MC, article, MRP, option, sparky, size, table) plus base views and masters.
  Each group has "Run & compute" (fetch its tables and rebuild the requirement file); each table has
  Run and Preview (row count, REQ totals, first rows). Tables switched off by the rules toggles are greyed out.
- `run_module1(..., only=[...])` runs just the listed datasets; the toggle rules moved into `_m1_skipped`.
  API: `/api/module1/datasets`, `/api/module1/preview/<file>`. Backup: `pipeline/modules.py.bak_before_m1only`.

## 2026-11-19 — Module 9: final allocation engine

New `pipeline/allocation.py` + `run_module9` (reads `output/module8/for_allocation.csv`,
writes `output/module9/allocation_<stamp>.xlsx` and a fixed-name `allocation_result.csv`).
Rules live in `allocation` in the config.
- Groups (store × dept × display type) are served by FILL_RATE, lowest first, fixed order.
- Only OPTION_LIST_TAG YES or blank rows take part (NO gets nothing); rows flagged
  BLOCKED / MANUAL_EXCLUDE / CAT6_LIST=N / MC_LISTING=N are excluded.
- Quantity is a multiple of DESC4 (Excel MROUND: nearest, halves up). MIN_VALUE / MAX_VALUE are
  packs per barcode × store.
- ELIGIBLE_QTY is recomputed from what is LEFT in the requirements its formula uses (same rules
  as Module 6, incl. the "MC - MRP" extras). Every quantity given is subtracted from each of those
  requirements at its own level (the Module 5 join keys) and from the barcode's GRC pool.
- Round 1 gives MIN packs (rows whose eligible qty is below MIN are skipped); rounds 2-3 top up
  towards MAX. Stops early when a round gives nothing. Inside a group the row with the most
  eligible qty left goes first.
- A blank requirement the row's formula uses means the row gets nothing
  (`blank_req_policy`: `skip`, or `ignore` to leave it out of the minimum).
- Outputs: ALLOC_QTY, ALLOC_R1..R3, ALLOC_PACKS, ALLOC_REMARK, GRC_LEFT and `<REQ>_LEFT`;
  extra sheets `barcode_summary` and `summary`.
- UI: Module 9 card + flow node, included in "Run all modules".

## 2026-11-14 — Sync with the Nov-13 Oracle view changes (All_Scemas workbook)

The Oracle views behind the requirement engines changed; the app now follows the newest versions.
Every engine below was checked row-by-row against the live Oracle view output (see "Verified").

- **Article** follows `V_ART_REQ_APPS_2` (`compute_art_req_v2`; achievement from `REPORT.T_ACHIV_GRID`,
  winter surge `T_winter_surge_shubham`, `FNL_PBS = LEAST(PBS_ACHV, PBS)`). New raw tables `art_achv_grid`, `art_aw_surge`.
- **MRP** follows `V_MRP_REQ_APPS_2` (`compute_mrp_req_v2`; flat achievement clamp, Oracle NULL propagation kept).
- **MC** follows the *live* `V_MC_REQ_APPS` (`compute_mc_req_v2`; the workbook copy of this view was already stale:
  the live one adds a sales-rate floor from `V_LAST_4WK_SL_ST_MC_NEW`). New raw tables `mc_achv_grid`, `mc_aw_surge`, `mc_ros`.
- **Barcode** follows `V_BARCODE_REQ_APPS_GRC_V3` (`compute_barcode_req_v3`): stock is *today's GRC receipts only*,
  plus the big-size list hold. New raw table `barcode_big_size`; `barcode_stock_raw` now reproduces T_GRC.
- **Sparky** follows `V_SPARKY_PBS_REQ_NEW` (`compute_sparky_req_v2`) with `compute_art_req_base` (= `V_ART_REQ_APPS`)
  supplying ART_PBS_Q. New raw tables `sparky_item_base`, `sparky_ytd`, `sparky_stock_v2`.
- **Size** (`V_SZ_REQ_APPS`): `TTL` from `TTL_Q`, size share from `V_SIZE_YTD_SIZE_CONTRI`, Oracle rounding.
- **Smaller query changes:** `a2_mc_str`/`mc2_mc_str` apply the `T_AUTO_MC_STR_DEPT_GM` override (V_PBS_ART/V_PBS_MC);
  option warehouse list adds `CKSPL-WH-FARUKHNAGAR`; `grc2_raw` uses `SITECODE IN (123,420)`; `alloc_level_tgt_raw`
  filters by today's START/END date; `store_master` also returns `OPENING_DATE, STORE_TAG, PLNG_STORE_TAG`.
- Each engine has a `view_version` key in its rules block (`art_rules`, `mrp_rules`, `mc_rules`, `barcode_rules`,
  `sparky_rules`); the previous replica stays available (`v1`/`v2`) for comparison. Engines map blank CSV cells back
  to NULL (`_blank_nan_inputs`) and use Oracle's half-away-from-zero ROUND (`_ora_round`).
- Schema map page regenerated from the workbook (124 views); `views/*.sql` refreshed. Rules pages show a version banner;
  the row trace names the new functions and skips the old step-by-step replay for the new versions.
- Backups: `*.bak_before_viewsync` (config + code) and `static/schema_map_data.json.bak_sep03`.

## 2026-10-29 — Files & downloads for Modules 1-8

- New sidebar page **Files & downloads** (like Option Listing's): lists every file under
  `output/module1..module8` plus the legacy `base_allocation_*.xlsx`, with filters for module, date,
  type (Excel exports / CSV data) and file name, single-file download, and a ZIP of the current
  module/date selection. Backend `pipeline/files.py`, routes `/api/files`, `/api/files/download/<module>/<name>`,
  `/api/files/zip`; page `static/files.js`. Option Listing's own folder keeps its own page.


## 2026-10-27 — Option Listing: Module 8, queries, review pages

- **Module 8 "Option listing (YES/NO flag)"** in the Create flow (also in *Run all*):
  runs the Option Listing steps (selectable; Oracle steps 00 and 07 are skipped
  when the Sample CSVs source is selected), then joins its YES/NO result onto the
  Module 6 grid on STORE_NAME + CONCEPT_NEW + SZ_GRP, adding `OPTION_LIST_TAG`,
  `OPTION_QTY`, `OPTION_REMARK`. Output: `output/module8/option_listing_<ts>.xlsx`
  and `for_allocation.csv` (input for the allocation engine to come). Module 7
  (Sort + export) is unchanged.
- **Queries page**: all 11 Oracle queries of steps 00/07 moved out of the scripts
  into `option_listing/queries_default.json` (verified identical to the old SQL);
  edits live in `ol_queries.json`, are read-only-SQL checked, previewable and
  logged.
- **Parameters page** now also covers the last-year hold limits, the READY colour
  cap, the sell-through bands and window.
- **Results & journey**: browse any run's rows, explain a row, see the parameters
  a run used (exact snapshots from now on, rebuilt from the log for older runs) and
  set them again, compare with the previous run.
- Parameter, query and colour-grid saves go to the parameter log and show up on
  *Most changed parameters*.

## 2026-10-26 — Option Listing merged in as a module

The stand-alone AW26 Pre-Winter colour-distribution pipeline
(`E:\CK Projects\Option listing\Codes`) now lives inside this app.

- **Scripts** moved unchanged into `option_listing/` (steps 00, 02, 03, 07,
  08, 04, 05, 06 + helpers) and run as subprocesses, so results are the same
  as before. Original notes/changelogs are in `option_listing/docs/`.
- **Output** goes to `output/option_listing/` (override: `OL_OUTPUT_DIR`).
- **Oracle**: uses this app's connection (`config.py` / `.env`, `oracledb`
  thick mode) via `option_listing/oracle_conn.py`; the old
  `oracle_credentials.local.json` and `cx_Oracle` are no longer used.
- **Parameters**: the business rules that used to be hard-coded in
  `pipeline_config.py` are now in `option_listing/ol_params.json` (defaults and
  help in `params_schema.py`), editable on the new Parameters page. Saves are
  written to the parameter log and appear on *Most changed parameters*.
- **UI** (sidebar group *Option Listing*): Run pipeline (any step selection,
  live log, cancel), Parameters, Colour grid editor, Dashboard, Files &
  downloads, How it works. Replaces the Streamlit `app.py` / plotly.
- Backend: `pipeline/option_listing.py`, routes `/api/ol/*` in `app.py`,
  UI in `static/option_listing.js` / `.css`. Run history shows as
  "option listing" entries in *Run & parameter logs*.
- Behaviour NOT changed: all open issues recorded in
  `option_listing/docs/OPTION_LISTING_NOTES.md` (e.g. cumulative 365-day GRC
  pool, audit A1/A4/A9 failures) are carried over as-is.

## 2026-09-15 — Baseline

Changelog started. No prior entries exist because changes before this
date weren't logged. Current state of the app as of this baseline:

- Flask app (`app.py`) serving a 4-module pipeline UI at `127.0.0.1:5000`.
- **Module 1** — fetch raw data (GRC, store master, item master, CAT6/MC
  listing/block/CLR concept filters) from DB or CSV.
- **Module 2** — enrich GRC with item master, filter to active stores,
  build the BARCODE × STORE cartesian grid.
- **Module 3** — annotate the grid with CAT6/MC listing/CLR concept/block
  filter results (never drops rows).
- **Module 4** — apply manual exclusion filters, compute `PASS`, export
  `base_final_<timestamp>.xlsx` (base + full_grid sheets).
- See [README.md](README.md) for full architecture detail.

Reminder: restart the app (kill + relaunch) after any code change.
