# AW26 Pre-Winter Allocation Pipeline + Control Center

## Contents
```
pipeline_config.py               <- EDIT THIS FIRST (Oracle creds + business rules)
colour_family_map.py             <- DESC2 -> COLOR_FAMILY (Oracle table + keyword fallback)
00_DOWNLOAD_ALL.py                Step 00 — single Oracle session downloads GRC/REQ/SALE/
                                            ART_GRID/MC_REQ_APPS/COLOR_FAMILY
02_PROCESS_GRC.py                 Step 02 — GRC/PPO dispatch-hold split (60/40)
03_PROCESS_REQ.py                 Step 03 — REQ processing + sale-floor adjustment
07_SELLTHROUGH_ANALYSIS.py        Step 07 — LY sell-through (Oracle)
08_LISTING_ELIGIBILITY.py         Step 08 — listing eligibility (Y/N/CONDITIONAL)
04_COLOUR_DISTRIBUTION.py         Step 04 — core colour distribution engine
05_SUMMARY_EXCEL.py               Step 05 — management summary workbook
06_AUDIT.py                       Step 06 — self-audit against all rules
TABLE_COLOUR_DISTRIBUTION_GRID.xlsx  Static grade-cap grid (editable via dashboard)
app.py                            Streamlit Control Center — run everything from one screen
requirements.txt
```

## Setup (one-time)

1. Install Python 3.10+ and Oracle Instant Client (required by cx_Oracle).
2. `pip install -r requirements.txt`
3. Open `pipeline_config.py` and fill in:
   - `ORACLE_USER`, `ORACLE_PASS`, `ORACLE_DSN`
   - Confirm `OUTPUT_DIR` / `BASE_DIR` paths are correct for your machine
   - Confirm `DISPATCH_RATIO`, `MIN_FILL_RATE`, `CONCEPT_CAP` match current business rules
4. Open `colour_family_map.py` and confirm the two column names at the top
   (`_DESC2_COL`, `_FAMILY_COL`) match your `REPORT.T_COLOR_FAMILY` schema.
5. If you use `REPORT.T_ARTICLE_GRID_LXMI` (per-article grid) or
   `prewinter desc4(pack).xlsx` (pack sizes), place the pack-size file in the
   same folder as `pipeline_config.py` (`BASE_DIR`).

## Running

### Option A — Dashboard (recommended)
```
streamlit run app.py
```
Then in the browser:
- **▶️ Run Pipeline** — one-click full run (00→06) or single-step run, with live logs
- **🎨 Colour Grid Editor** — edit grade caps, save directly to the xlsx, see a heatmap preview
- **📊 Dashboard / KPIs** — grade / department / colour-family breakdowns, fill-rate distribution
- **📥 Downloads** — download any output file, or all of them as one ZIP

### Option B — Command line (same as before)
```
python 00_DOWNLOAD_ALL.py --days 3
python 02_PROCESS_GRC.py
python 03_PROCESS_REQ.py
python 07_SELLTHROUGH_ANALYSIS.py
python 08_LISTING_ELIGIBILITY.py
python 04_COLOUR_DISTRIBUTION.py --dispatch-ratio 0.60
python 05_SUMMARY_EXCEL.py
python 06_AUDIT.py --dispatch-ratio 0.60
```

## Fixed in this package
- **Grid row-offset bug**: `04_COLOUR_DISTRIBUTION.py` was reading the grid with
  `grid_raw.iloc[3:]`, which silently dropped the "20+" and "20" colour-count
  rows (the file has only 1 header row, not 3). Changed to `iloc[1:]`.
- **COLOR_FAMILY now Oracle-driven**: `colour_family_map.py` loads
  `REPORT.T_COLOR_FAMILY` (downloaded by Step 00) as the source of truth,
  falling back to keyword logic only for DESC2 values not yet in the master
  table.

## Open items / confirm with source system
- `colour_family_map.py` column names (`DESC2`, `COLOR_FAMILY`) are assumed —
  confirm against actual `REPORT.T_COLOR_FAMILY` schema.
- `pipeline_config.py` is a new file (was referenced by every script but not
  previously supplied) — values are placeholders, confirm against your actual
  Oracle DSN and current business-rule numbers (dispatch ratio, concept caps).
