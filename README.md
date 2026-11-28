> **Independent development baseline:** This repository now starts from the owner-supplied Piyush allocation snapshot. Read [CLAUDE.md](CLAUDE.md), [baseline provenance](docs/BASELINE_IMPORT.md), [enhancement plan](docs/ENHANCEMENT_PLAN.md) and [first Claude task](docs/CLAUDE_NEXT_TASK.md). The earlier FastAPI/React preview remains in Git history at `ea7f405`. The original README below describes an older stage; current code contains Modules 1–9.

# Allocation — GRC base file builder

A Flask app that builds the GRC-based allocation base file as **4 independent
modules**. Each module reads the previous module's output from disk and
writes its own — so you can re-run Module 4 (manual filters) repeatedly
without re-fetching data or re-running the joins.

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate            # PowerShell on Windows
pip install -r requirements.txt
copy .env.example .env             # then edit if needed
```

`cx_Oracle` needs the Oracle Instant Client on PATH — only required for DB mode.

## Run

```bash
python app.py
```

Open http://127.0.0.1:5000. Each module has its own **Run** button, live step
list, and download links. Every module's card has a **"How this works"**
expander with the exact match/join columns for its steps — the same logic
is documented below.

## Module 1 — Fetch raw data

Pulls every raw dataset from the chosen source (CSV or DB) and saves each
as-is to `output/module1/*.csv`. No joining or filtering happens here.

| Dataset | DB query | Notes |
|---|---|---|
| GRC | `V_GRC` where `GRC_DATE >= TRUNC(SYSDATE-2,'DD')` | Columns: `BARCODE, GRC_Q` |
| Store master | `t_store_opening_date` | Full row |
| Item master | `V_ITEM_MASTER` | Key column used later: `ICODE` (= barcode) |
| CAT6 filter | `v_cat6_list` | `CAT6, STORE_NAME, CAT6_LIST` |
| MC listing filter | `t_store_mc_listing` | `STORE_NAME, DEPARTMENT, MC_LISTING` |
| Block filter | `t_store_item_block_list` | `ST_NM, DEPARTMENT, HOLD_ITEM, HOLD_FIELDS, HOLD_KEYS, HOLD_LIST` |
| CLR concept filter | `T_CLR_CONCEPT_AW26_V1` | `STORE, DEPARTMENT, DISPLAY_TYPE, ARTICLE_NAME, MRP, CONCEPT_NEW, LIST_TAG, ...` |

## Module 2 — Build BARCODE × STORE grid

Reads Module 1's output.

1. **Enrich GRC with item master** — join key: `grc.BARCODE = item_master.ICODE`.
   Multiple GRC lines for the same barcode are summed into one `GRC_Q` first.
   Pulls in `ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, DISPLAY_TYPE, ARTICLE_NAME, MRP, CAT1-CAT6, DESC1-DESC6, COLOR, CONCEPT_NEW, SZ_GRP, SEASON`.
2. **Filter to active stores** — keep rows where `STORE_STATUS = 'ACTIVE'` AND `STORE_TYPE` contains "STORE" (drops DUMMY / DC / closed / upcoming).
3. **Build grid** — cartesian product: every enriched-GRC barcode row × every active store row. No matching key — unconditional cross-join, so row count = (# unique barcodes) × (# active stores).

Output: `output/module2/grid.csv`.

## Module 3 — Apply system filters

Reads Module 2's grid + Module 1's filter tables. **Annotates only — never
drops rows** here, so the full grid stays auditable.

| Filter | New column | Match key | No-match default |
|---|---|---|---|
| CAT6 | `CAT6_LIST` | `grid.CAT6 = cat6_filter.CAT6` AND `grid.STORE_NAME = cat6_filter.STORE_NAME` | `N` |
| MC listing | `MC_LISTING` | `grid.STORE_NAME = mc_listing_filter.STORE_NAME` AND `grid.DEPARTMENT = mc_listing_filter.DEPARTMENT` | `N` |
| CLR concept | `CLR_LIST_TAG` | `grid.STORE_NAME = clr.STORE` AND `grid.DEPARTMENT = clr.DEPARTMENT` AND `grid.DISPLAY_TYPE = clr.DISPLAY_TYPE` AND `grid.ARTICLE_NAME = clr.ARTICLE_NAME` AND `grid.MRP = clr.MRP` AND `grid.CONCEPT_NEW = clr.CONCEPT_NEW` | `NO` |
| Block filter | `BLOCKED` | Only `HOLD_LIST='N'` rows are active rules. Match `grid.STORE_NAME = block.ST_NM`, then for every field named in `HOLD_FIELDS` (comma-separated, e.g. `DEPARTMENT,DESC2`) compare `grid[field]` to the block row's own column value if present, else to `HOLD_ITEM`. All fields must match. | `N` |

Output: `output/module3/annotated.csv`.

## Module 4 — Manual filters + final export

Reads Module 3's annotated grid.

1. **Manual filters** → adds column `MANUAL_EXCLUDE`. This is an **exclusion
   list**: each UI table row is one rule, columns you add via "+ Add column"
   are the match keys. Only non-blank cells in a row participate (blank =
   "any value", not "must be blank"). All non-blank cells in a row must
   match for that rule to fire (AND within a row); a grid row is excluded
   if *any* rule fires (OR across rows).
2. **PASS flag** — a row passes only if **all** of:
   `CAT6_LIST=Y` AND `MC_LISTING=Y` AND `CLR_LIST_TAG=YES` AND `BLOCKED=N` AND `MANUAL_EXCLUDE=N`.
3. **Export** — `output/module4/base_final_<timestamp>.xlsx` with two sheets:
   - **base** — only `PASS=Y` rows (the `PASS` column itself is dropped here)
   - **full_grid** — every row, all Y/N columns + `PASS`, so you can see exactly why any row was excluded

Falls back to two CSVs (`..._base.csv` / `..._full_grid.csv`) if either sheet would exceed ~1M rows.

## Option Listing (AW26 colour distribution)

A second pipeline hosted in the same app (sidebar group **Option Listing**):
it decides which stores get which colour of which article, and how many units.
Scripts are in `option_listing/` (run order `00 → 02 → 03 → 07 → 08 → 04 → 05 → 06`),
output in `output/option_listing/`, parameters in `option_listing/ol_params.json`.
It is independent of Modules 1–7 above (own Oracle downloads, own outputs).
Read `option_listing/docs/OPTION_LISTING_NOTES.md` for the business rules and
the known open issues.

## Files

```
app.py                  Flask: /module/<n>/run, /stream/<job_id>, /download/<job_id>/<idx>
config.py                env vars + paths
pipeline/data_source.py  fetch from DB or CSV, same interface both ways
pipeline/steps.py        business-logic building blocks (enrich, active_stores, grid, annotate_*, compute_pass)
pipeline/modules.py      the 4 module entry points, each reading prior module's disk output
pipeline/runner.py       generic module-job runner, emits step events to SSE
templates/index.html     UI: one card per module, each with a "How this works" expander
static/{app.js, style.css}
output/module1/          raw fetched datasets
output/module2/          grid.csv
output/module3/          annotated.csv
output/module4/          base_final_<timestamp>.xlsx
```

## Notes

- CSV mode reads everything as strings — merges are string-based, so keys must match exactly. CSVs are read with a `utf-8` → `cp1252` → `latin1` fallback (source exports have some non-UTF8 bytes).
- Re-running Module 1 refreshes all raw data; Modules 2-3 must then be re-run to pick it up (they read from disk, not from memory).
- Module 4 is safe to re-run repeatedly with different manual-filter setups — it doesn't touch Modules 1-3's output.
