# AW26 Prewinter Pipeline — Fix Pack 2026-07-31

## 1. Reported failure

```
STEP 03 — 03_PROCESS_REQ.py  FAILED
KeyError: 'store_grade'   (line 167)
```

## 2. Root cause — two independent defects, one visible

| # | Defect | Type | Where |
|---|--------|------|-------|
| **RC-1** | REQ source view `CK_A2166.V_MRP_REQ_APPS_PW` does **not** return `STORE_GRADE`. Pipeline had **no store→grade master at all**. The only path grade could enter was `SALE_RAW.ST_GRD`. | Structural / data-contract | `00_DOWNLOAD_ALL.py` |
| **RC-2** | `SALE_RAW_20260731.csv` returned **0 rows** (header only). Correct behaviour — `SALE TY` filters `TRUNC(BILLDATE) = SYSDATE-1` on AW26 PREWINTER barcodes, which have no billing in a pre-season run. Grade therefore never materialised → crash. | Unguarded empty-source path | `03_PROCESS_REQ.py` |

### Why line 167 blew up
`03` guarded creation but not consumption:

```python
if "store_grade" in req_df.columns:      # line 92 — skipped, column absent
    ...
if "_sale_grade" in req_df.columns:      # line 166 — TRUE (empty SALE still
    req_df["store_grade"] = ...          #             produces the agg column)
        req_df["store_grade"]            # line 167 — KeyError
```

Empty ≠ absent. The `groupby().agg()` on a zero-row frame still emits `_sale_grade`, so the guard passed while the target column did not exist.

## 3. The bigger finding — silent, not loud

The crash was the **cheap** symptom. The expensive one:

`store_grade` was **also being silently dropped in Step 02** (`02_PROCESS_GRC.py`, the `[c for c in want if c in ...]` filter) — confirmed: `GRC_Detail_WithStore_20260731.csv` had no grade column.

Had the crash not occurred, Steps 04/05/06 would have run to completion with **every store defaulted to grade "B"**, because `04` line 276 was `req["store_grade"].fillna("B")`. Consequences:

- `grade_cap(total_colors, store_grade)` → B-grade colour caps network-wide
- `CONCEPT_CAP[grade]` → flat 60-unit ceiling for all 223 stores
- A+ / A stores under-served, D stores over-served
- No error, no warning, plausible-looking output

**Verified in test:** with grades restored, `cap` = 6 for A/A+ vs 4 for B/C/D. Under the old path every store got 4.

## 4. Fixes applied

### 4.1 NEW — `store_grade_util.py`
Single source of truth. `attach_store_grade(df, output_dir, store_col)` guarantees a clean non-null `store_grade` column and never raises.

Resolution priority: `frame → STORE_MASTER → SALE/LY_SALE → "B"`

Always prints coverage diagnostics; escalates to `[ALERT]` when no source exists.

### 4.2 `00_DOWNLOAD_ALL.py` — new Q2b STORE_MASTER job
```sql
SELECT SITE_CODE, STORE_NAME, STORE_GRADE, STORE_TAG,
       CITY_NAME, STATE, DISTRICT, CLUSTER_TYPE,
       OPENING_DATE, STORE_STATUS
FROM MISRETAIL.T_STORE_OPENING_DATE
```
Writes `STORE_MASTER_YYYYMMDD.csv`. Alerts if empty or missing `STORE_GRADE`.

### 4.3 `03_PROCESS_REQ.py`
- Conditional grade block replaced with unconditional `attach_store_grade()`
- Empty `SALE_RAW` now short-circuits **before** the outer merge, with an explicit pre-season INFO line
- Post-merge grade fill made crash-proof and re-resolved through the same helper

### 4.4 `02_PROCESS_GRC.py`
- `attach_store_grade()` applied to REQ before slimming → `store_grade` now survives into `GRC_Detail_WithStore`

### 4.5 `04_COLOUR_DISTRIBUTION.py`
- Defensive `attach_store_grade()` (protects the REQ_RAW fallback path)
- **Second latent crash fixed:** `joined["ly_st"].round(4)` → `TypeError: NoneType doesn't define __round__` when `LY_SALE_RAW` is empty. Now `pd.to_numeric(..., errors="coerce").round(4)`.

## 5. Test evidence — run against the real failing dataset

| Step | Before | After (no STORE_MASTER) | After (with STORE_MASTER) |
|------|--------|-------------------------|---------------------------|
| 02 | ran, grade silently dropped | grade retained | grade retained |
| 03 | **KeyError crash** | runs, loud `[ALERT]`, all "B" | runs, real grade mix |
| 04 | never reached | runs | runs, grade caps differentiated |
| 05 | never reached | runs | `AW26_Allocation_Summary` built |
| 06 | never reached | runs | 7 PASS / 1 INFO / 1 FAIL |

Integrity check: REQ total preserved exactly, `464,296 → 464,296`. Zero null grades in `REQ_Detail`.

Grade mix on test master: `A+ 21 stores · A 41 · B 97 · C 47 · D 17`
4 stores absent from master → defaulted to "B" **and named in the log** (previously invisible).

## 6. Deployment

```
1. Copy store_grade_util.py into  D:\Prewinter Color Option Listing New\Codes\
2. Overwrite 00_DOWNLOAD_ALL.py, 02_PROCESS_GRC.py,
             03_PROCESS_REQ.py, 04_COLOUR_DISTRIBUTION.py
3. python 00_DOWNLOAD_ALL.py      <- MUST rerun, produces STORE_MASTER_*.csv
4. python 02_PROCESS_GRC.py
5. python 03_PROCESS_REQ.py
6. python 04_COLOUR_DISTRIBUTION.py
7. python 05_SUMMARY_EXCEL.py
8. python 06_AUDIT.py
```

Originals preserved in `PATCHED_FILES/_ORIGINAL_BACKUP/`.

### Gate check after step 3
Step 03 must print `source=STORE_MASTER (...)`.
If it prints `source=none` → the STORE_MASTER query failed; **stop, do not ship the allocation** — every grade cap will be wrong.

## 7. Open items for you / IT

| # | Item | Severity | Detail |
|---|------|----------|--------|
| 1 | **`SALE LY.txt` can never return data** | High | The LY query filters `INVITEM_UDFSTRING03 LIKE 'AW26%'` but scans `BILLDATE >= 01-Jan-2024`. AW26 goods did not exist last year. For genuine LY sell-through the barcode filter must be **AW25** (prior-year comparable), not AW26. `LY_SALE_RAW` will stay empty until this is changed — meaning the LY poor-performance hold rule (`AVG_ST < 15%`) is currently inert. |
| 2 | View name divergence | Medium | `Queries/MRP REQ.txt` → `V_MRP_REQ_APPS_PREWINTER`; `00_DOWNLOAD_ALL.py` → `V_MRP_REQ_APPS_PW`. Confirm which is authoritative. |
| 3 | **Best structural fix** | Medium | Ask IT to add `STORE_GRADE` directly to `V_MRP_REQ_APPS_PW`. Then grade travels with REQ and the master join becomes a redundancy check rather than a dependency. |
| 4 | 4 stores missing from grade master | Low | `ABD, VRS, VSH, VSW` in test. Reconcile `T_STORE_OPENING_DATE` against the REQ store list. |
| 5 | GRC coverage crisis | **Business, High** | 13 article-MRP lines below 30% stock-vs-demand; worst `02-ECO [KIAP22] MRP 199` at **5.1%** (GRC 17,733 vs REQ 348,192). Audit A1 fails 299 groups on the 60% min-fill rule. This is a **buy/inward shortfall, not a code defect** — allocation cannot fix missing stock. |

## 8. Hardening pattern to apply pipeline-wide

Every step currently trusts that upstream returned rows. Three crashes so far share one shape: **empty source → missing/None column → KeyError or TypeError at consumption**.

Standing rule for this pipeline:

1. After every `fetch()` / `read_csv()`, assert row count and required columns
2. Guard on `column in df AND len(df) > 0` — never on presence alone
3. Any business-critical dimension (grade, prepack, grid) resolves through a shared util with an explicit priority chain and a loud default
4. A default that changes allocation must **log at ALERT level**, never fill silently
