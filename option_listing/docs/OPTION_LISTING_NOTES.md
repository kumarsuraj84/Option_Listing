# CLAUDE.md — AW26 Pre-Winter Allocation Pipeline (context for any AI/human picking this up)

Read this first. It explains what this folder does, how data flows, the business rules, the
known issues, and what has already been changed. Facts marked **[verified]** were checked against
the code and the 2026-10-01 run outputs. Facts marked **[unverified]** are inferences — confirm
before relying on them.

---------------------------------------------------------------------------------------------------
## 1. What this is

A Python script pipeline for a retailer. Each run decides **which stores receive which colour of
which article, and how many units**, from stock that has just arrived at the warehouse (GRC =
goods receipt), against what each store needs (REQ). Season: AW26 Pre-Winter (also LT WINTER).

It is the **production** system. A separate clean-room rewrite of the *rules* exists in
`D:\CK_Project\Option_Listing-main` (FastAPI + React). The rewrite is NOT wired to this pipeline and
follows a different policy (see section 11).

Data source: Oracle (`MISRETAIL.*`, `REPORT.*` schemas). All other steps work on CSV files in `OUTPUT/`.
Output: `OUTPUT/ColourDist_Final_YYYYMMDD.csv` (one row per store × colour), plus Excel summary and audit.

---------------------------------------------------------------------------------------------------
## 2. Folder layout

| File | Role |
|---|---|
| `pipeline_config.py` | All paths, business-rule switches, Oracle credential loading. Edit here first. |
| `00_DOWNLOAD_ALL.py` | Step 00. One Oracle session; downloads all raw CSVs (see section 4). |
| `02_PROCESS_GRC.py` | Step 02. Dispatch/hold split of stock; attaches store list. |
| `03_PROCESS_REQ.py` | Step 03. Cleans store REQ; sale adjustment; size-gap reconstruction. |
| `07_SELLTHROUGH_ANALYSIS.py` | Step 07. Last-year (LY) sell-through per store × dept × colour. |
| `08_LISTING_ELIGIBILITY.py` | Step 08. Turns sell-through into Y / CONDITIONAL / N per colour. |
| `04_COLOUR_DISTRIBUTION.py` | Step 04. **The engine** (~2,400 lines). Produces the final allocation. |
| `05_SUMMARY_EXCEL.py` | Step 05. 6-sheet management workbook. |
| `06_AUDIT.py` | Step 06. Self-audit, checks A1–A9. |
| `app.py` | Streamlit "Control Center": run steps, edit grade grid, KPIs, downloads. |
| `colour_family_map.py` | DESC2 colour → colour family (Oracle table, keyword fallback). |
| `store_grade_util.py` | Attaches store grade (A+, A, B+, B, C, D). |
| `sz_gap_recon.py` | Rebuilds size-group demand the Oracle view omits (used by step 03). |
| `round_robin_reclaim.py` | Reclaims stranded sub-pack units and re-offers whole packs (used by step 04). |
| `TABLE_COLOUR_DISTRIBUTION_GRID.xlsx` | Static grade-cap grid (colour count × grade). |
| `CHANGELOG_*.md` | History of fix packs. Good reading; some details have drifted (section 9). |
| `OUTPUT/` | All generated data. Large (hundreds of MB per day). Do not commit. |

Run order: `00 → 02 → 03 → 07 → 08 → 04 → 05 → 06` (or `streamlit run app.py`).
Output files are suffixed with the run date (`dt = today`). Later steps read the **latest** file
matching a glob, which can silently mix dates if a step was skipped.

---------------------------------------------------------------------------------------------------
## 3. Business glossary (retail terms used in code)

- **GRC** — goods received at the warehouse (the stock to distribute). Source of `grc_qty`.
- **REQ** — what a store is entitled to ask for, per store × article × MRP × size group.
- **MRP** — price point. Article × MRP is a unit of planning.
- **SZ_GRP** — size group (e.g. SR = senior, JR = junior, ALL).
- **Concept / `concept_new`** — long string: department|phase|display|brand|...|COLOUR|...|article|MRP.
  **It contains the colour name**, so one concept = one colour.
- **PLANNED / READY** — supply phase from `DESC6_FILTER`. READY = finished goods; everything else PLANNED.
- **Store grade** — A+, A, B+, B, C, D. Drives caps.
- **Display type** — e.g. NON_TABLE.
- **Grid / prepack / `grid_pack_min`** — grid = display sets for the grade; prepack = units per pack;
  `grid_pack_min = grid × prepack` = the smallest quantity that can build a display.
- **`LIST_Tag`** — YES only if `Final_allocate_qty >= grid_pack_min`, else NO. A NO row is stock the
  store cannot display.
- **`mc_req`** — store's aggregate REQ for department × display type; used as a priority key.
- **Dispatch pool** — `grc_qty × phase ratio`; the part of stock allowed to ship now. The rest is held back.
- **Freeze** — rows already LIST_TAG=YES in an earlier run are kept and excluded from new allocation.

---------------------------------------------------------------------------------------------------
## 4. Data flow, step by step

**Step 00 — download (Oracle → CSV).** Needs credentials (section 8). Writes to `OUTPUT/`:
`GRC_RAW`, `REQ_RAW`, `SALE_RAW`, `LY_SALE_RAW`, `ART_GRID`, `PREPACK_AVG`, `STORE_MASTER`,
`COLOR_FAMILY`, `MC_REQ_APPS`, `PREV_ALLOCATION` (= what was already shipped, from
`REPORT.T_CLR_CONCEPT_AW26_V1`).
GRC window is now `SYSDATE-365` (was `SYSDATE-1`) — see issue I1 (section 9).

**Step 02 — stock split.** `GRC_RAW` → `GRC_Detail`, `GRC_Detail_WithStore`, `GRC_Summary`,
`GRC_ConceptColor`. Adds `grc_dispatch_qty` / `grc_hold_qty` using the per-phase ratios in
`pipeline_config.py` (changed — section 10). **Step 04 does not read these files**; it reads `GRC_RAW`.

**Step 03 — demand.** `REQ_RAW` + `SALE_RAW` → `REQ_Detail`, `REQ_Summary`, `SZ_GAP_Recon`.
- Sale adjustment: `adjusted_REQ = max(original_REQ, units sold)` per store × article × MRP × display.
- Size-gap fix: the Oracle view often emits one size group when the store's PBS covers two. Detected as
  `MRP_PBS > SUM(MRP_SZ_PBS)`; the residual becomes a rebuilt row (`req_source = SZ_GAP_RECON`).
  Assumes zero store stock for the missing group, so REQ can be overstated. [verified: on 2026-10-01
  4,201 rows rebuilt, REQ 2,844,726 → 3,077,068]

**Steps 07 + 08 — sell-through and eligibility.** `LY_SALE_RAW` → `SellThrough` → `Listing_Eligibility`.
ST ≥ 60% → Y; 30–60% → CONDITIONAL (A+/A stores); < 30% → N; no history → NEW (list). Supports
`--new-department` / `--dept-rows` to force ST = 0 for brand-new articles.
**In step 04 this eligibility file is currently NOT used as a gate** (see section 7).

**Step 04 — engine.** Reads GRC_RAW, REQ_Detail, ART_GRID, PREPACK_AVG, Listing_Eligibility, MC_REQ_APPS,
PREV_ALLOCATION, grade grid xlsx, optional `Round*.xlsx` option list. Writes `ColourDist_Final_<date>.csv`
and `RoundRobin_Log_<date>.csv`. Detail in section 5.

**Step 05 / 06.** Read the final CSV; write `AW26_Allocation_Summary_<date>.xlsx` and `AW26_Audit_<date>.xlsx`.
Both exit 0 with a message if there is no GRC (empty day).

---------------------------------------------------------------------------------------------------
## 5. Step 04 engine logic (stage numbers match comments in the file)

1. **Load** grid, ART_GRID, PREPACK (→ `grid_pack_min`, `grid_pack_cap`), GRC, REQ, eligibility, option list.
2. **Colour rank** per concept × display from LY sell-through (rank 1 = best).
3. **REQ at store × article × MRP × SZ_GRP × display** (`store_MRP_req`) — one shared budget across all
   concepts/colours of that group.
4. **Join REQ → GRC**; attach `mc_req`, store grade, ART_GRID/PREPACK.
5. **6b Incremental freeze** — rows with `_prev_tag == YES` in PREV_ALLOCATION are frozen (keep prior qty,
   `allocated = N`, `Is_Frozen = YES`); `store_MRP_req` is reduced by what frozen rows already received,
   so this run chases only remaining need. Family freeze: if any colour of a (store, concept_new,
   colour_family) was YES, the whole family is frozen. Frozen rows are restored to their previous qty
   at output; REQ is restored to the original value for output.
6. **7–8 Contribution / alloc_n** — `within_grade_norm = store_REQ / max REQ in same grade`;
   `alloc_n = max(1, round(norm × grade cap))` (informational now).
7. **9 allocated = Y** if `grc_qty > 0` and `store_MRP_req > 0` (colour-count cap is NO LONGER a gate).
8. **9b READY + CAT1 cap** — for READY only: within each (CAT1, colour_family) keep one colour, then only
   the top 2 ranked per CAT1 may be allocated.
9. **10 Allocate** — strategy `concentrate` (default): per colour, sort stores by phase (PLANNED first),
   `mc_req` desc, LY sell-through, give each its full need `min(REQ, pack cap)` until the pool is gone.
   `fair_share` (Hamilton largest-remainder) is the alternative via `--strategy`.
10. **10b–10d, 10c-2, 10g** — concept cap per grade, cross-concept demand cap, minimum fill top-up
    (target `ALLOCATION_MIN_FILL`, 0.85), top-up to `grid_pack_min`, hard-cap enforcement. READY pools
    dispatch 100%, PLANNED `DISPATCH_RATIO_BY_PHASE["PLANNED"]` (0.60).
11. **10e LIST_Tag** — YES iff `Final_allocate_qty >= grid_pack_min`.
12. **10h Round-robin reclaim** — zero all NO rows, return units to colour pools, re-offer **whole packs**
    to stores with unmet need (never-served stores first), repeat until stable (≤ `RR_MAX_ROUNDS`).
13. **10i Remark** — human-readable reason per row (changed — section 10).
14. **LY hold** (applied last) — `ly_hold` rows are zeroed: store × dept × display with LY ST < 15% AND
    contribution < 2% AND colour has history. Judged at store-dept level, not colour level.
    Units are not given to other stores.
15. **10k Option-list hold** — rows not YES in the optional `Round*.xlsx` get remark
    "option list k bajah se hold h" (Hindi: held because of the option list).
16. Output columns include `supply_phase`, `Is_Frozen`, `LIST_Tag`, `Alloc_Remark`, `CAT1_RANK`, `alloc_n`, `allocated`.

---------------------------------------------------------------------------------------------------
## 6. Business rules in force (from config and code)

- PLANNED is allocated before READY; first sort key is phase, so READY only sees REQ that PLANNED left.
- Dispatch ratio: PLANNED 60% (40% held back), READY 100%. `--dispatch-ratio` overrides PLANNED only.
- A listing needs a full pack (`grid_pack_min`); below that LIST_Tag = NO.
- Strategy `concentrate`: serve fewer stores fully rather than many stores thinly.
- Previously shipped YES rows are never clawed back.
- Fallback concept cap by grade: A+ 120, A 100, B+ 80, B 60, C 40, D 30 (only when ART_GRID has no match).
- Round-robin reclaim ON; `RR_TREAT_FULL_REQ_AS_LISTABLE = False` (a store whose entire REQ is below one
  pack stays NO — a business decision, not switched on).
- Size-gap reconstruction ON, no haircut, assumed stock 0.

---------------------------------------------------------------------------------------------------
## 7. Behaviour that surprises people [verified]

- The **listing-eligibility filter is disabled** in step 04. Steps 07/08 only influence colour ranking.
  `README.md` still describes them as gating — it is out of date.
- `allocated = N` has several causes (frozen, READY CAT1 rule, no stock, no need, store need already
  covered by frozen units). Previously every one was labelled "Colour not selected: rank x > alloc_n y",
  which was wrong (see section 10).
- Of ~490k rows on 2026-10-01, ~206k were frozen and carried ~2.6M of the 2.78M total units; only
  ~181k units were newly allocated.
- Steps 02 output is a report only; the engine takes its pool from `GRC_RAW` × config ratio.
- READY rows can be excluded purely by the CAT1 top-2 / family-representative rule.

---------------------------------------------------------------------------------------------------
## 8. Credentials and running

Oracle credentials are **not stored in code**. `pipeline_config.py` reads, in order:
1. environment variables `ORACLE_USER`, `ORACLE_PASS`, `ORACLE_DSN`;
2. `oracle_credentials.local.json` next to the config: `{"user": "...", "password": "...", "dsn": "host:port/service"}`
   (git-ignored; never commit).
Steps 00 and 07 call `require_oracle_credentials()` and exit with a clear message if missing.

Install: `pip install -r requirements.txt` (streamlit, pandas, numpy, openpyxl, plotly, cx_Oracle; Oracle
Instant Client needed). Steps 02–06 and 08 need no Oracle connection and can run on saved CSVs.

---------------------------------------------------------------------------------------------------
## 9. Known issues (open) — fix status

| # | Issue | Status |
|---|---|---|
| I1 | **Stock pool double-count risk.** Step 00 pulls 365 days, so `GRC_RAW` is cumulative (4.06M units on 09-23 → 4.70M on 10-01). Step 04's docs assume incremental stock. The freeze lowers store *need* but no code lowers the *pool* by already-shipped units. Audit A7 passes (6% of pool) only because it ignores frozen rows. Old+new shipments exceed 60% of pool in 1,020 of 2,560 colour pools, but in most the old shipments alone already exceed it, so stock/shipment records may not reconcile. | **OPEN** — owner must confirm intended GRC window. [partly unverified] |
| I2 | Audit has 3 FAILs on 2026-10-01: A1 (6,709; 2,742 are logic failures with stock available), A4 (320 rows), A9 (318 rows). | OPEN |
| I3 | `MIN_FILL` was hard-coded 0.85 in step 04 while audit A1 checks `MIN_FILL_RATE` 0.60. | Now two named config keys (section 10); policy still undecided. |
| I4 | **Changelog vs code mismatch on family freeze.** `CHANGELOG_YES_TAG_FREEZE.md` says the key was changed to `article` (via `FREEZE_FAMILY_KEY`, `FREEZE_ENABLED`, `FREEZE_OUTPUT_MODE`). Those config keys do not exist, and step 04 keys the family on `store + concept_new + colour_family`, which the changelog itself says is nearly a no-op because `concept_new` embeds the colour. | OPEN — verify intended behaviour. |
| I5 | Round-robin reclaim places very little now: 804 units on 10-01; 97% of candidate rows blocked because store REQ < one pack. Structural (prepack vs store demand), not a code bug. | Business decision |
| I6 | LY hold is judged at store × dept × display level, so a colour with 61% sell-through can be held. | Business decision |
| I7 | `ColourDist_Final_20260925.csv` is ~219 KB vs ~150 MB on other days — looks like a failed/empty run. | OPEN |
| I8 | `README.md` is stale (eligibility gate, config keys). Two code copies (`Codes`, `codes 2`) had drifted; `codes 2` is the live one. | OPEN |
| I9 | Listing eligibility files had no rows for some store/department pairs (name mismatch suspected). | [unverified] |

---------------------------------------------------------------------------------------------------
## 10. Changes made in the "Group 1" cleanup (no allocation results intended to change)

Originals are saved in `D:\CK_Project\option listing amit\_backup_before_group1\`.

1. **Dispatch ratio single source.** `02_PROCESS_GRC.py` no longer hard-codes 0.85; it uses
   `DISPATCH_RATIO_BY_PHASE` from `pipeline_config.py` (PLANNED 0.60 / READY 1.00), with phase from
   `desc6_filter` (fallback: READY token in `concept_new`). Effect: `GRC_Detail*` / `GRC_Summary` numbers
   change (report files only). Nothing downstream reads `grc_dispatch_qty`.
2. **Min-fill source.** Step 04's `MIN_FILL = 0.85` now reads `ALLOCATION_MIN_FILL` (0.85) from the config.
   `MIN_FILL_RATE` (0.60) stays as the audit threshold. Behaviour unchanged; the two values are now visible.
3. **Remark text.** `_not_allocated_reason()` in step 04 explains `allocated = N`: frozen colour, frozen
   family, no stock, READY CAT1 rule (family or top-2), no requirement, store need already covered by frozen
   units, or "reason not classified". Text only; quantities untouched. Tested against the 10-01 output:
   99.7% of the previously mislabelled "other" rows were store-need-already-covered.
4. **Credentials out of code** (section 8). `.gitignore` added (OUTPUT, __pycache__, local credentials, backups).

**Verification status [verified]:** the original and edited step 04 were run side by side on identical
2026-10-01 inputs (scratch folder, real `OUTPUT/` untouched). Result: 490,222 rows in both, 2,780,728 units
in both, and **every column except `Alloc_Remark` identical**. 346,623 remarks changed; none fell into
"reason not classified". Step 02 and the credential changes were only compile-checked, not run end to end.

---------------------------------------------------------------------------------------------------
## 11. Relationship to `Option_Listing-main` (the rewrite)

Same business idea, different policy. The rewrite (FastAPI + React, tested, immutable saved runs) is **not**
a port of this pipeline.

| Topic | This pipeline | Rewrite |
|---|---|---|
| Colours per store | every colour with stock and need | one colour per option first; extras opt-in (off) |
| Sub-pack quantities | allowed, tagged NO, then reclaimed | never created |
| Order | phase, `mc_req`, LY sell-through | phase, scarcest option first, priority |
| Existing YES | colour/family frozen, other colours compete | whole store-option skipped |
| READY | separate grid + CAT1 top-2 cap | minimum doubled |
| Option identity | concept string includes colour | option / colour / family separate |
| Inputs | Oracle | CSV/JSON |
| Missing in rewrite | sell-through, grade caps, size-gap fix, reclaim, min fill, eligibility | — |

---------------------------------------------------------------------------------------------------
## 12. Pending work

- **Group 2 (small, targeted):** resolve I1 (subtract shipped units from the pool, or restore a 1-day
  window — the one change that can move numbers; test on a copy); investigate A1/A4/A9 failures; add a
  sanity check that fails when the final CSV is far smaller than the previous day's.
- **Group 3 (policy, business decides):** eligibility filter on/off; LY hold level; full-REQ-below-pack as
  listable; scarcest-first ordering; the real dispatch ratio and min-fill policy.
- Put the code in git (user pushes manually). Never commit `OUTPUT/` or `oracle_credentials.local.json`.

---------------------------------------------------------------------------------------------------
## 13. How to examine a result

Pick a store × article × colour in `ColourDist_Final_<date>.csv` and read, in order: `supply_phase`,
`grc_qty`, `store_MRP_req`, `grid_pack_min`, `color_rank`, `allocated`, `Is_Frozen`, `Final_allocate_qty`,
`LIST_Tag`, `Alloc_Remark`. Cross-check against `GRC_Detail`, `REQ_Detail` (`req_original`, `sale_sl_q`,
`req_source`), `PREV_ALLOCATION`, and `Listing_Eligibility`. When `Is_Frozen = YES` the quantity is a
carried-forward earlier shipment, not a new decision.
