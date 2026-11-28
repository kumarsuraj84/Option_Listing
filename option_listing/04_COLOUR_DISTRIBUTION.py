"""
04_COLOUR_DISTRIBUTION.py
--------------------------
Store-level colour distribution driven by store REQ contribution
at article + MRP level.

Column definitions:
  store_MRP_req     : store's REQ for this article + MRP (from REQ file)
  mc_req            : store's aggregate REQ for dept × display_type (from V_MC_REQ_APPS).
                      Used as distribution priority key — high mc_req stores are served
                      first (Hamilton remainder tie-break: high req_q first rule).
  contribution_pct  : store_MRP_req / total req across ALL stores for this concept
  within_grade_norm : store_MRP_req / max(req among same-grade stores) -> 0 to 1
  cap               : grid lookup upper bound (total_colors, store_grade)
  alloc_n           : max(1, round(within_grade_norm x cap))
  allocated         : Y if color_rank <= alloc_n, else N
  Final_allocate_qty: fair-share of full GRC pool (100%) among Y-allocated stores.
                      Method: Hamilton largest-remainder so sum == dispatch_pool exactly.
                      Each store capped at store_MRP_req (demand never exceeded).
                      Priority: stores sorted by mc_req DESC before Hamilton pass so
                      high-demand stores get remainder units on ties.
                      Step 10d guarantees every store receives >= 60% of store_MRP_req.

Reads  : GRC_RAW_YYYYMMDD.csv
         REQ_Detail_YYYYMMDD.csv  (sale-adjusted; falls back to REQ_RAW if missing)
         TABLE_COLOUR_DISTRIBUTION_GRID.xlsx
Output : ColourDist_Final_YYYYMMDD.csv
"""

import sys as _sys
if _sys.platform == "win32":
    _sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    _sys.stderr.reconfigure(encoding="utf-8", errors="replace")


import argparse
from datetime import datetime
from pathlib import Path
import numpy as np
import pandas as pd

from pipeline_config import (
    OUTPUT_DIR, BASE_DIR, CONCEPT_CAP as _CFG_CAP, DISPATCH_RATIO as _CFG_RATIO,
    ALLOCATION_STRATEGY as _CFG_STRATEGY,
    RR_RECLAIM_ENABLED, RR_MAX_ROUNDS,
    RR_TARGET_YES_SHARE, RR_RESTORE_UNPLACEABLE,
    RR_TREAT_FULL_REQ_AS_LISTABLE,
    SUPPLY_PHASE_ORDER, DISPATCH_RATIO_BY_PHASE as _CFG_PHASE_RATIO,
    ALLOCATION_MIN_FILL,
    LY_ST_POOR_THRESHOLD, LY_CONTRIB_POOR_THRESHOLD, READY_CAT1_TOP_N,
    PHASE_READY_ENABLED,
    ONE_COLOUR_PER_FAMILY, ONE_COLOUR_PER_FAMILY_EXEMPT,
)
from store_grade_util import attach_store_grade
from round_robin_reclaim import round_robin_reclaim
from grc_filter import clean_grc

try:
    from colour_family_map import get_colour_family as _get_family
except ImportError:
    def _get_family(x): return "OTHER"

# ── CLI arguments ──────────────────────────────────────────────────────────────
_parser = argparse.ArgumentParser(description="Colour distribution step")
_parser.add_argument(
    "--dispatch-ratio", type=float, default=None,
    help="Fraction of GRC to dispatch in Hamilton pass (0.1–1.0). "
         "Default: value from pipeline_config.py (currently DISPATCH_RATIO).",
)
_parser.add_argument(
    "--strategy", type=str, default=None, choices=["fair_share", "concentrate"],
    help="Allocation strategy when GRC is undersupplied vs REQ. "
         "Default: value from pipeline_config.py (currently ALLOCATION_STRATEGY).",
)
_parser.add_argument(
    "--department", type=str, default=None,
    help="Restrict processing to a single DEPARTMENT (exact match, e.g. "
         "'KB_T-SHIRT F/S'). Useful for isolating/debugging distribution "
         "behaviour on one department only.",
)
_args, _ = _parser.parse_known_args()

DISPATCH_RATIO = _args.dispatch_ratio if _args.dispatch_ratio is not None else _CFG_RATIO
# Clamp to sensible range
DISPATCH_RATIO = max(0.10, min(1.0, DISPATCH_RATIO))

# ── Per-phase dispatch ratio ────────────────────────────────────────────────
# PLANNED holds back 40% for replenishment; READY has nothing to hold back and
# dispatches in full. The --dispatch-ratio CLI flag overrides PLANNED only.
PHASE_RATIO = dict(_CFG_PHASE_RATIO)
if _args.dispatch_ratio is not None:
    PHASE_RATIO["PLANNED"] = DISPATCH_RATIO
for _k in list(PHASE_RATIO):
    PHASE_RATIO[_k] = max(0.10, min(1.0, float(PHASE_RATIO[_k])))


def phase_of(concept_series, desc6_series=None):
    """
    Canonical supply phase for each row: READY, or PLANNED for everything else.
    Prefers the DESC6_FILTER column when present; falls back to the READY token
    inside concept_new. Verified on 2026-07-31 GRC: the two agree on every row.

    RETIRED 2026-11-28: with PHASE_READY_ENABLED = False (pipeline_config.py)
    every row is PLANNED and the DESC6_FILTER / concept_new test below is
    skipped entirely.
    """
    if not PHASE_READY_ENABLED:
        return pd.Series("PLANNED", index=concept_series.index)
    if desc6_series is not None:
        v = desc6_series.astype(str).str.upper().str.strip()
        out = np.where(v == "READY", "READY",
                       np.where(v.isin(["", "NAN", "NONE"]), None, "PLANNED"))
        out = pd.Series(out, index=desc6_series.index)
        if out.notna().all():
            return out
    tok = concept_series.astype(str).str.upper().str.contains("READY", na=False)
    return pd.Series(np.where(tok, "READY", "PLANNED"), index=concept_series.index)


def phase_ratio_of(phase_series):
    return phase_series.map(PHASE_RATIO).fillna(DISPATCH_RATIO).astype(float)


ALLOCATION_STRATEGY = _args.strategy if _args.strategy is not None else _CFG_STRATEGY
if ALLOCATION_STRATEGY not in ("fair_share", "concentrate"):
    ALLOCATION_STRATEGY = "fair_share"

# ── LY (last-year) poor-performance hold thresholds ────────────────────────────
# A store×dept×colour is held (Final_allocate_qty=0, remark=hold ly_sl_poor_for_mc_st_level)
# when BOTH conditions are true AND the colour has LY history (not NEW):
#   1. AVG_ST  < LY_ST_POOR_THRESHOLD        (very poor sell-through)
#   2. store-dept contribution < LY_CONTRIB_POOR_THRESHOLD  (negligible sales share)
# (LY_ST_POOR_THRESHOLD / LY_CONTRIB_POOR_THRESHOLD now come from pipeline_config / the Parameters page.)

HERE     = OUTPUT_DIR   # CSV inputs & outputs
PROJ_DIR = BASE_DIR     # static files (Excel grids, config)
dt     = datetime.now().strftime("%Y%m%d")
GRADES = ["A+", "A", "B+", "B", "C", "D"]

start = datetime.now()
print(f"[{start:%Y-%m-%d %H:%M:%S}]  Colour distribution — final output")
print(f"  Dispatch ratio  : " + "  ".join(
    f"{_p}={PHASE_RATIO.get(_p, DISPATCH_RATIO):.0%}" for _p in SUPPLY_PHASE_ORDER))
print(f"  Phase order     : {' -> '.join(SUPPLY_PHASE_ORDER)}  "
      f"(earlier phase claims store REQ budget first)")
print(f"  Strategy        : {ALLOCATION_STRATEGY}")

# ================================================================
# 1. LOAD DISTRIBUTION GRID
# ================================================================
grid_raw = pd.read_excel(
    PROJ_DIR / "TABLE_COLOUR_DISTRIBUTION_GRID.xlsx",
    sheet_name="Sheet1", header=None
)
grid = grid_raw.iloc[1:].copy().reset_index(drop=True)   # row 0 = header labels only
grid.columns = ["color_count"] + GRADES
grid["cc_num"]  = grid["color_count"].apply(
    lambda x: 20 if str(x).strip() == "20+" else int(x)
)
grid["is_plus"] = grid["color_count"].apply(lambda x: str(x).strip() == "20+")

_VALID_GRADES = {"A+", "A", "B+", "B", "C", "D"}

def grade_cap(total_colors: int, grade: str) -> int:
    n   = total_colors
    row = grid[grid["cc_num"] == n]
    if row.empty and n >= 20:
        row = grid[grid["is_plus"]]
    if row.empty:
        lower = grid[grid["cc_num"] <= n]
        row   = lower.iloc[-1:] if not lower.empty else grid.iloc[:1]
    # Fall back to "B" for any grade not in the grid (e.g. "-", "nan", unknown)
    g = grade if grade in _VALID_GRADES else "B"
    return int(row.iloc[0][g])

print(f"  Grid loaded   : {len(grid)} rows  (static fallback)")

# ================================================================
# 1b. LOAD ART_GRID  (Oracle REPORT.T_ARTICLE_GRID_LXMI)
#     Per-article colour count cap:
#       key : DEPARTMENT × ARTICLE_NAME × DISPLAY_TYPE × STORE_GRADE
#             × grid_status (READY or PLANNED — see below)
#       value: GRID  (max number of colours for that article + grade)
#     Used in Step 8 for cap / alloc_n.
#     Used in Step 10b: grid_pack_cap = GRID × prepack  (max qty)
#                       grid_pack_min = GRID × prepack  (min qty)
#
#     UPDATED (per business decision): ART_GRID now carries a
#     DESC6_FILTER column with a READY/PLANNED-style status per row.
#     A given article+grade can have TWO different GRID values — one
#     for its READY row and one for everything else. Which one to use
#     is decided by the row's OWN concept_new string: if concept_new
#     contains "READY" (matching the same keyword pattern used
#     throughout concept_new, e.g. "...|READY|..."), use the grid row
#     where DESC6_FILTER='READY'; for every other concept_new (PLANNED,
#     BOBS, etc.) use the grid row where DESC6_FILTER is anything OTHER
#     than READY (all treated as "PLANNED" for this lookup).
# ================================================================
_art_grid_files = sorted(HERE.glob("ART_GRID_????????.csv"))
_art_grid       = None
if _art_grid_files:
    _ag = pd.read_csv(_art_grid_files[-1], low_memory=False)
    _ag.columns = _ag.columns.str.lower().str.strip()
    for _c in ["department", "article_name", "display_type", "store_grade", "desc6_filter"]:
        if _c in _ag.columns:
            _ag[_c] = _ag[_c].astype(str).str.strip()
    _ag["grid"] = pd.to_numeric(_ag["grid"], errors="coerce").fillna(0).astype(int)

    if "desc6_filter" in _ag.columns:
        # Collapse DESC6_FILTER to exactly two buckets: READY, or
        # PLANNED (every other value — blank, PLANNED, BOBS, etc.).
        _ag["_grid_status"] = np.where(
            _ag["desc6_filter"].str.upper().str.strip() == "READY", "READY", "PLANNED"
        )
        if not PHASE_READY_ENABLED:
            # READY retired (2026-11-28): drop the DESC6_FILTER='READY' grid
            # rows outright so every article/grade resolves to its PLANNED
            # GRID value. Dropping them (rather than relabelling) keeps the
            # lookup key unambiguous when an article has both rows.
            _n_ready_dropped = int((_ag["_grid_status"] == "READY").sum())
            _ag = _ag[_ag["_grid_status"] == "PLANNED"]
        _ag = _ag[_ag["grid"] > 0][
            ["department", "article_name", "display_type", "store_grade", "_grid_status", "grid"]
        ].drop_duplicates(
            subset=["department", "article_name", "display_type", "store_grade", "_grid_status"]
        )
        _n_ready   = int((_ag["_grid_status"] == "READY").sum())
        _n_planned = int((_ag["_grid_status"] == "PLANNED").sum())
        if not PHASE_READY_ENABLED:
            print(f"  ART_GRID loaded: {len(_ag):,} PLANNED rows  "
                  f"({_n_ready_dropped:,} READY rows ignored — READY phase retired)  "
                  f"| {_art_grid_files[-1].name}")
        else:
            print(f"  ART_GRID loaded: {len(_ag):,} rows  ({_n_ready:,} READY, {_n_planned:,} PLANNED)  "
                  f"| {_art_grid_files[-1].name}")
    else:
        # DESC6_FILTER not present in this file (older download) — fall
        # back to the old behaviour, no READY/PLANNED distinction.
        _ag["_grid_status"] = "PLANNED"
        _ag = _ag[_ag["grid"] > 0][
            ["department", "article_name", "display_type", "store_grade", "_grid_status", "grid"]
        ].drop_duplicates(subset=["department", "article_name", "display_type", "store_grade", "_grid_status"])
        print(f"  ART_GRID loaded: {len(_ag):,} rows  | {_art_grid_files[-1].name}  "
              f"(no DESC6_FILTER column — READY/PLANNED split not available)")

    _art_grid = _ag
else:
    print("  ART_GRID       : not found — static grade_cap() will be used as fallback")

# ================================================================
# ================================================================
# 1c. LOAD PREPACK  (PREPACK_AVG_YYYYMMDD.csv, from REPORT.T_PREPACK_AVG)
#     Replaces the old static "prewinter desc4(pack).xlsx" file.
#     Per-article prepack quantity (pcs per prepack):
#       key : DEPARTMENT × DISPLAY_TYPE × ARTICLE_NAME
#       value: PREPACK
#     Combined with ART_GRID (UPDATED FORMULA — no more ×4 multiplier):
#       grid_pack_min = GRID × PREPACK        (minimum allocation)
#       grid_pack_cap = GRID × PREPACK        (maximum cap)
# ================================================================
_prepack_files = sorted(HERE.glob("PREPACK_AVG_????????.csv"))
_prepack_map = None
if _prepack_files:
    _pk_path = _prepack_files[-1]
    _pk = pd.read_csv(_pk_path, low_memory=False)
    _pk.columns = _pk.columns.str.strip().str.lower()
    for _c in ["department", "article_name", "display_type"]:
        if _c in _pk.columns:
            _pk[_c] = _pk[_c].astype(str).str.strip()
    _pk["prepack"] = pd.to_numeric(_pk.get("prepack", pd.Series(dtype=float)),
                                    errors="coerce").fillna(1).astype(int)
    _pk = _pk[_pk["prepack"] > 0][
        ["department", "article_name", "display_type", "prepack"]
    ].drop_duplicates(subset=["department", "article_name", "display_type"])
    _prepack_map = _pk
    print(f"  PREPACK loaded: {len(_pk):,} rows  | {_pk_path.name}")
else:
    print(f"  PREPACK       : PREPACK_AVG_*.csv not found — prepack defaults to 1 "
          f"(run 00_DOWNLOAD_ALL.py to fetch REPORT.T_PREPACK_AVG)")

# ================================================================
# 2. LOAD GRC RAW
# ================================================================

grc_path = (HERE / f"GRC_RAW_{dt}.csv") if (HERE / f"GRC_RAW_{dt}.csv").exists() \
           else sorted(HERE.glob("GRC_RAW_????????.csv"))[-1]
grc = pd.read_csv(grc_path, low_memory=False)
grc.columns = grc.columns.str.lower()

for c in ["article_name", "concept_new", "color", "department", "display_type", "sz_grp", "cat1"]:
    if c in grc.columns:
        grc[c] = grc[c].astype(str).str.strip()
    else:
        grc[c] = "ALL"   # safety default if column wasn't fetched yet

grc["mrp"]     = pd.to_numeric(grc["mrp"],     errors="coerce")
grc["grc_qty"] = pd.to_numeric(grc["grc_qty"], errors="coerce").fillna(0)

# PPO rows: grc_qty is blank — fill from ppo_q column
if "source" in grc.columns and "ppo_q" in grc.columns:
    ppo_mask = grc["source"].str.upper() == "PPO"
    grc.loc[ppo_mask, "grc_qty"] = pd.to_numeric(
        grc.loc[ppo_mask, "ppo_q"], errors="coerce"
    ).fillna(0)
    _ppo_n = ppo_mask.sum()
    _grc_n = (~ppo_mask).sum()
    print(f"  GRC loaded    : {len(grc):,} rows  ({_grc_n:,} GRC + {_ppo_n:,} PPO)  | {Path(grc_path).name}")
else:
    print(f"  GRC loaded    : {len(grc):,} rows  | {Path(grc_path).name}")

# GRC intake rules (2026-11-28): READY stock excluded, negative GRC rows
# (receipt reversals) dropped before the colour pools are summed.
grc, _grc_intake = clean_grc(grc, label="step 04")

# ================================================================
# 3. LOAD REQ DETAIL  (sale-adjusted — produced by 03_PROCESS_REQ.py)
#    Falls back to REQ_RAW only if REQ_Detail is not yet available.
# ================================================================
_req_detail_files = sorted(HERE.glob("REQ_Detail_????????.csv"))
_req_raw_files    = sorted(HERE.glob("REQ_RAW_????????.csv"))

if _req_detail_files:
    req_path = _req_detail_files[-1]
    _req_source = "REQ_Detail (sale-adjusted)"
elif _req_raw_files:
    req_path = _req_raw_files[-1]
    _req_source = "REQ_RAW (fallback - no sale adjustment)"
    print("  [WARN] REQ_Detail not found - falling back to REQ_RAW (no sale adjustment applied)")
else:
    raise FileNotFoundError(f"No REQ file found in {HERE}")

req = pd.read_csv(req_path, low_memory=False)
req.columns = req.columns.str.lower()

if "store_name" in req.columns and "store" not in req.columns:
    req = req.rename(columns={"store_name": "store"})

for c in ["store", "article_name", "department", "display_type"]:
    if c in req.columns:
        req[c] = req[c].astype(str).str.strip()

# store_grade must never be assumed present — 03 guarantees it, but a
# REQ_RAW fallback path (see above) does not carry it.
req, _grade_diag_04 = attach_store_grade(req, HERE, store_col="store")
req["mrp"]         = pd.to_numeric(req["mrp"],  errors="coerce")
if "sz_grp" in req.columns:
    req["sz_grp"] = req["sz_grp"].astype(str).str.strip()
else:
    req["sz_grp"] = "ALL"   # safety default if SZ_GRP wasn't fetched yet
req["req"]         = pd.to_numeric(req["req"],   errors="coerce").fillna(0)
print(f"  REQ loaded    : {len(req):,} rows  | {Path(req_path).name}  [{_req_source}]")

# ================================================================
# 3b. LISTING ELIGIBILITY — load CSV now; apply AFTER GRC×REQ join
#     (REQ article_name ≠ desc2; filter must be on joined color column)
# ================================================================
_listing_files = sorted(HERE.glob("Listing_Eligibility_????????.csv"))
_lf_eligible   = None
_lf_ly         = None   # LY metrics for poor-performance hold rule
_listing_applied = False
if _listing_files:
    _lf = pd.read_csv(_listing_files[-1], low_memory=False)
    _lf.columns = _lf.columns.str.lower()

    # Determine which store identifier to use for joins.
    # Listing CSV has both sitecode (int) and store_name (text).
    # REQ uses store_name — match on store_name when available.
    _store_join_col = "store_name" if "store_name" in _lf.columns else "sitecode"

    # ── Listing eligible filter: Y or CONDITIONAL per store×dept×colour ──────
    _lf_eligible = _lf[_lf["list"].str.upper().isin(["Y","CONDITIONAL"])][
        [_store_join_col,"department","desc2"]
    ].drop_duplicates().rename(columns={_store_join_col:"store","desc2":"color"})
    _lf_eligible["store"]      = _lf_eligible["store"].astype(str).str.strip()
    _lf_eligible["department"] = _lf_eligible["department"].astype(str).str.strip()
    _lf_eligible["color"]      = _lf_eligible["color"].astype(str).str.strip().str.upper()
    print(f"  Listing filter: loaded {len(_lf_eligible):,} eligible store×dept×colour rows"
          f"  (join key={_store_join_col})  ({_listing_files[-1].name})")

    # ── LY poor-performance lookup table ─────────────────────────────────────
    _needed_ly = [_store_join_col,"department","desc2","avg_st","total_sl_q","st_band"]
    _avail_ly  = [c for c in _needed_ly if c in _lf.columns]
    if len(_avail_ly) == len(_needed_ly):
        _lf_ly = _lf[_avail_ly].copy()
        _lf_ly = _lf_ly.rename(columns={
            _store_join_col:"store","desc2":"color",
            "avg_st":"ly_avg_st","total_sl_q":"ly_sl_q","st_band":"ly_st_band"
        })
        _lf_ly["store"]      = _lf_ly["store"].astype(str).str.strip()
        _lf_ly["department"] = _lf_ly["department"].astype(str).str.strip()
        _lf_ly["color"]      = _lf_ly["color"].astype(str).str.strip().str.upper()
        _lf_ly["ly_avg_st"]  = pd.to_numeric(_lf_ly["ly_avg_st"], errors="coerce")
        _lf_ly["ly_sl_q"]    = pd.to_numeric(_lf_ly["ly_sl_q"],   errors="coerce").fillna(0)
        _store_dept_tot = _lf_ly.groupby(["store","department"])["ly_sl_q"].transform("sum")
        _lf_ly["ly_contrib_pct"] = np.where(
            _store_dept_tot > 0, _lf_ly["ly_sl_q"] / _store_dept_tot, 0.0
        )
        print(f"  LY hold data  : loaded {len(_lf_ly):,} store×dept×colour LY records")
    else:
        print("  LY hold data  : SKIPPED (avg_st/total_sl_q/st_band not in listing CSV)")
else:
    print("  Listing filter: SKIPPED (no Listing_Eligibility_*.csv found — run Step 08 first)")

# ================================================================
# 3c. OPTION LISTING  — Round *.xlsx  (concept_new × store YES/NO)
#     Source: buyer-approved dispatch list from previous run.
#     Join key: concept_new + store  (aggregated — if ANY colour YES, combo = YES)
#     Scope  : attribute1 IN ['LT WINTER', 'PREWINTER']
#     Rule   : YES → dispatch normally;  not-YES → hold, Alloc_Remark = "option list k bajah se hold h"
# ================================================================
_OPTLIST_ATTR1_SCOPE = {"LT WINTER", "PREWINTER"}
_optlist_yes = None   # set of (store, concept_new) tuples tagged YES

_optlist_search = (
    sorted(PROJ_DIR.glob("Round *.xlsx")) +
    sorted(PROJ_DIR.glob("Round*.xlsx")) +
    sorted(HERE.glob("Round *.xlsx"))
)
if _optlist_search:
    _ol_path = _optlist_search[-1]
    _ol = pd.read_excel(_ol_path, dtype=str)
    _ol.columns = _ol.columns.str.strip().str.lower()
    for _c in ["store", "concept_new", "list_tag"]:
        if _c not in _ol.columns:
            print(f"  Option listing: SKIPPED — '{_c}' column missing in {_ol_path.name}")
            _optlist_yes = None
            break
    else:
        _ol["store"]       = _ol["store"].astype(str).str.strip()
        _ol["concept_new"] = _ol["concept_new"].astype(str).str.strip()
        _ol_yes = _ol[_ol["list_tag"].str.upper() == "YES"][["store", "concept_new"]].drop_duplicates()
        _optlist_yes = set(zip(_ol_yes["store"], _ol_yes["concept_new"]))
        print(f"  Option listing: {len(_optlist_yes):,} YES store×concept_new combos  |  {_ol_path.name}")
else:
    print("  Option listing: SKIPPED (no 'Round *.xlsx' found in project folder)")

# ================================================================
# 4. COLOR RANK TABLE  (per concept_new x display_type)
#    Colours are ranked by LAST-YEAR SELL-THROUGH (AVG_ST), best first.
#
#    Algorithm:
#      • Build a DEPARTMENT x COLOUR sell-through-weighted-average lookup
#        from LY data (_lf_ly, loaded in Step 3b from Listing_Eligibility CSV).
#        Weighted by ly_sl_q so high-volume stores count more.
#      • Within each concept_new x display_type group:
#          1. Colours WITH LY history  -> sorted by LY sell-through DESC
#             (best sell-through = rank 1)
#          2. Colours with NO LY history (genuinely NEW) -> ranked after,
#             sorted by GRC qty DESC (best available fallback signal)
#          3. Colours with ZERO GRC stock -> always last (can't be allocated)
# ================================================================
color_qty = (
    grc.groupby(
        ["article_name", "mrp", "sz_grp", "department", "display_type", "concept_new", "color", "cat1"],
        as_index=False
    )["grc_qty"].sum()
)

# Tag colour family — strip barcode suffix before lookup
color_qty["_desc2_clean"] = (
    color_qty["color"].astype(str).str.split("|").str[0].str.strip()
)
color_qty["colour_family"] = color_qty["_desc2_clean"].apply(_get_family)

# ── Build DEPARTMENT x COLOUR sell-through lookup from LY data ────────────
_st_lookup = {}
if _lf_ly is not None and not _lf_ly.empty:
    _ly_for_rank = _lf_ly.copy()
    _ly_for_rank["_dept_key"]  = _ly_for_rank["department"].astype(str).str.strip()
    _ly_for_rank["_color_key"] = _ly_for_rank["color"].astype(str).str.strip().str.upper()

    def _weighted_st(g):
        w = g["ly_sl_q"].sum()
        return (g["ly_avg_st"] * g["ly_sl_q"]).sum() / w if w > 0 else g["ly_avg_st"].mean()

    _st_agg = (
        _ly_for_rank.groupby(["_dept_key", "_color_key"])
        .apply(_weighted_st, include_groups=False)
        .rename("ly_st_weighted")
        .reset_index()
    )
    # Ensure values are plain Python floats (pandas 2.x groupby.apply can return Series objects)
    _st_lookup = {
        (str(d), str(c)): float(v) if v is not None else None
        for (d, c), v in zip(
            zip(_st_agg["_dept_key"], _st_agg["_color_key"]),
            pd.to_numeric(_st_agg["ly_st_weighted"], errors="coerce")
        )
    }
    print(f"  LY sell-through rank lookup: {len(_st_lookup):,} department×colour keys")
else:
    print("  LY sell-through rank lookup: NOT AVAILABLE — colours with no LY match "
          "will rank by GRC qty only (run Step 08 / ensure LY data present for full ranking)")

# Use list comprehension instead of apply to avoid pandas 2.x DataFrame expansion issue
color_qty["ly_st"] = [
    _st_lookup.get((str(r["department"]).strip(), str(r["_desc2_clean"]).strip().upper()))
    for _, r in color_qty.iterrows()
]
color_qty.drop(columns=["_desc2_clean"], inplace=True)

def _sellthru_ranks(grp):
    """
    Build rank lookup for one (concept_new, display_type) group.
    Returns ONLY [color, color_rank, total_colors] — never touches or
    relies on the grouping columns being present in `grp` or in the
    returned frame. This is deliberate: pandas' groupby().apply()
    behaviour around grouping columns has changed across versions
    (1.5 → 2.2 → 3.0), and relying on it silently dropped
    "concept_new" from color_qty entirely on pandas 3.x, which then
    caused nearly everything downstream to fail its merge and default
    to allocated="N" / Final_allocate_qty=0. Returning a small,
    self-contained lookup and merging it back explicitly (below) side-
    steps that version-dependent behaviour completely.
    """
    unique = (
        grp[["color", "ly_st", "grc_qty"]]
        .drop_duplicates("color")
        .copy()
    )
    with_stock    = unique[unique["grc_qty"] > 0]
    without_stock = unique[unique["grc_qty"] <= 0]

    has_st = with_stock[with_stock["ly_st"].notna()].sort_values("ly_st", ascending=False)
    no_st  = with_stock[with_stock["ly_st"].isna()].sort_values("grc_qty", ascending=False)

    ranked = has_st["color"].tolist() + no_st["color"].tolist() + without_stock["color"].tolist()
    rank_map = {col: i + 1 for i, col in enumerate(ranked)}

    return pd.DataFrame({
        "color":       ranked,
        "color_rank":  [rank_map[c] for c in ranked],
        "total_colors": len(with_stock),
    })

import warnings as _warnings
with _warnings.catch_warnings():
    _warnings.simplefilter("ignore", DeprecationWarning)
    _rank_lookup = (
        color_qty
        .groupby(["concept_new", "display_type"], group_keys=True)
        .apply(_sellthru_ranks, include_groups=False)
        .reset_index(level=[0, 1])   # bring concept_new / display_type back explicitly
        .reset_index(drop=True)
    )

# Explicit merge back onto color_qty — immune to any groupby.apply
# grouping-column behaviour differences across pandas versions.
color_qty = color_qty.merge(
    _rank_lookup, on=["concept_new", "display_type", "color"], how="left"
)
color_qty["color_rank"]   = color_qty["color_rank"].fillna(color_qty["color_rank"].max() + 1).astype(int)
color_qty["total_colors"] = color_qty["total_colors"].fillna(1).astype(int)

print(f"  Concepts      : {color_qty['concept_new'].nunique()}")
print(f"  Color combos  : {len(color_qty):,}")

if color_qty.empty:
    print()
    print("  [STOP] GRC_RAW has 0 rows — no warehouse receipt data for this date.")
    print("         Colour distribution cannot run without GRC.")
    print()
    print("  Solution: re-run 00_DOWNLOAD_ALL.py with a wider date range:")
    print("    python 00_DOWNLOAD_ALL.py --days 3   <- last 3 days of GRC")
    print("    python 00_DOWNLOAD_ALL.py --days 7   <- last 7 days of GRC")
    print("    python 00_DOWNLOAD_ALL.py --date 20260613  <- a specific past date")
    exit(0)

# ================================================================
# 5. REQ AT STORE x ARTICLE x MRP x SZ_GRP x DISPLAY_TYPE LEVEL
# ================================================================
req_slim = (
    req[["store", "store_grade", "article_name", "mrp", "sz_grp",
         "department", "display_type", "req"]]
    .groupby(
        ["store", "store_grade", "article_name", "mrp", "sz_grp",
         "department", "display_type"],
        as_index=False
    )["req"].sum()
    .rename(columns={"req": "store_MRP_req"})
)

# ================================================================
# 6. JOIN REQ -> GRC
#    Key: article_name + mrp + sz_grp + department + display_type
#    This ensures TABLE GRC stock goes only to TABLE REQ stores,
#    and NON_TABLE GRC stock goes only to NON_TABLE REQ stores —
#    and now also keeps each size-group's REQ matched to that SAME
#    size-group's GRC, not blended across size groups.
#    No cross-display-type rows — pivot will show clean unique keys.
# ================================================================
joined = req_slim.merge(
    color_qty[[
        "article_name", "mrp", "sz_grp", "department", "display_type",
        "concept_new", "color", "colour_family", "ly_st", "cat1",
        "color_rank", "grc_qty", "total_colors"
    ]],
    on=["article_name", "mrp", "sz_grp", "department", "display_type"],
    how="inner"
)

# Attach attribute1 from GRC (article-level: same value for all colours of an article)
if "attribute1" in grc.columns:
    _attr1_map = (
        grc[["article_name", "attribute1"]].dropna(subset=["attribute1"])
        .drop_duplicates("article_name")
        .set_index("article_name")["attribute1"]
        .str.strip().str.upper()
    )
    joined["attribute1"] = joined["article_name"].map(_attr1_map).fillna("")
else:
    joined["attribute1"] = ""

if joined.empty:
    print()
    print("  [WARN] Join produced 0 rows — GRC and REQ share no common")
    print("         article_name + mrp + sz_grp + department + display_type combinations.")
    print("         Check that the GRC date range overlaps with active REQ articles,")
    print("         and that SZ_GRP values match between GRC and REQ sources.")
    exit(0)

# ================================================================
# 6b. MC_REQ_APPS — aggregate store × dept × display_type REQ
#     Source: CK_A2166.V_MC_REQ_APPS (downloaded by 00_DOWNLOAD_ALL.py)
#     Used as a priority sort key: stores with higher aggregate REQ
#     get preference in the Hamilton remainder pass (high req_q first).
# ================================================================
_mc_req_files = sorted(HERE.glob("MC_REQ_APPS_????????.csv"))
if _mc_req_files:
    _mc = pd.read_csv(_mc_req_files[-1], low_memory=False)
    _mc.columns = _mc.columns.str.lower().str.strip()
    print(f"  MC_REQ cols   : {list(_mc.columns)}")
    # Auto-detect store column — could be store_name, sitename, store, etc.
    _store_col_mc = next(
        (c for c in _mc.columns if c in ("store_name", "store", "sitename", "site_name")),
        None
    )
    if _store_col_mc is None:
        print(f"  [WARN] MC_REQ_APPS: no store column found — skipping MC_REQ merge")
        joined["mc_req"] = joined["store_MRP_req"]
    else:
        if _store_col_mc != "store":
            _mc = _mc.rename(columns={_store_col_mc: "store"})
        # Auto-detect req column
        _req_col_mc = next(
            (c for c in _mc.columns if c in ("req", "request", "req_qty")),
            None
        )
        if _req_col_mc is None:
            print(f"  [WARN] MC_REQ_APPS: no req column found — skipping MC_REQ merge")
            joined["mc_req"] = joined["store_MRP_req"]
        else:
            for _c in ["store", "department", "display_type"]:
                if _c in _mc.columns:
                    _mc[_c] = _mc[_c].astype(str).str.strip()
            _mc["mc_req"] = pd.to_numeric(_mc[_req_col_mc], errors="coerce").fillna(0)
            _mc = _mc[["store", "department", "display_type", "mc_req"]].drop_duplicates()
            joined = joined.merge(_mc, on=["store", "department", "display_type"], how="left")
            joined["mc_req"] = joined["mc_req"].fillna(0)
            print(f"  MC_REQ loaded : {len(_mc):,} store×dept×display rows  | {_mc_req_files[-1].name}")
else:
    joined["mc_req"] = joined["store_MRP_req"]  # fallback: use per-article REQ as proxy
    print("  MC_REQ        : MC_REQ_APPS file not found — using store_MRP_req as priority proxy")

# ================================================================
# 6c. MERGE ART_GRID + PREPACK → grid_pack_min / grid_pack_cap
#     key : department + article_name + display_type (+ store_grade for grid)
#     grid_pack_min = GRID × PREPACK    (minimum allocation per store)
#     grid_pack_cap = GRID × PREPACK    (maximum cap per store — no ×4 anymore)
# ================================================================
# Step 1 — merge prepack (no grade dimension)
if _prepack_map is not None:
    joined = joined.merge(
        _prepack_map, on=["department", "article_name", "display_type"], how="left"
    )
    joined["prepack"] = joined["prepack"].fillna(1).astype(int)
else:
    joined["prepack"] = 1

# ── SUPPLY PHASE (DESC6_FILTER) ─────────────────────────────────────────────
# PLANNED is allocated before READY and holds back 40%; READY dispatches 100%.
# Stamped once here so every downstream pool, top-up and reclaim stage agrees.
joined["supply_phase"] = phase_of(
    joined["concept_new"],
    joined["desc6_filter"] if "desc6_filter" in joined.columns else None,
)
joined["phase_ratio"] = phase_ratio_of(joined["supply_phase"])
joined["_phase_ord"]  = joined["supply_phase"].map(
    {p: i for i, p in enumerate(SUPPLY_PHASE_ORDER)}
).fillna(len(SUPPLY_PHASE_ORDER)).astype(int)

_ph = joined.groupby("supply_phase").size()
print("  Supply phase   : " + "  ".join(
    f"{k}={v:,} rows @ {PHASE_RATIO.get(k, DISPATCH_RATIO):.0%}" for k, v in _ph.items()))

# Step 2 — merge art_grid (has grade dimension + READY/PLANNED status)
if _art_grid is not None:
    # Derive each row's own grid-lookup status from its concept_new string:
    # if concept_new contains "READY" (e.g. "...|READY|..."), use the
    # READY grid row; every other concept_new (PLANNED, BOBS, etc.) uses
    # the PLANNED grid row.
    joined["_grid_status"] = joined["supply_phase"]
    joined = joined.merge(
        _art_grid,
        on=["department", "article_name", "display_type", "store_grade", "_grid_status"],
        how="left"
    )
    joined["grid"] = joined["grid"].fillna(0).astype(int)
    joined.drop(columns=["_grid_status"], inplace=True)
else:
    joined["grid"] = 0   # will fall back to static grade_cap() in Step 8

# Step 3 — compute min / cap quantities
# READY articles used to get a bigger per-store pack than PLANNED (business
# decision): grid_pack_min = grid_pack_cap = grid × prepack × 2 for
# READY rows; PLANNED stays grid × prepack (unchanged).
# RETIRED 2026-11-28: with PHASE_READY_ENABLED = False no row is READY, so
# every row gets the plain grid × prepack pack.
_grid_pack_base = joined["grid"] * joined["prepack"]
_ready_mask     = ((joined["supply_phase"] == "READY") if PHASE_READY_ENABLED
                   else pd.Series(False, index=joined.index))
joined["grid_pack_min"] = np.where(_ready_mask, _grid_pack_base * 2, _grid_pack_base)
joined["grid_pack_cap"] = np.where(_ready_mask, _grid_pack_base * 2, _grid_pack_base)

_matched = int((joined["grid"] > 0).sum())
_total   = len(joined)
print(f"  ART_GRID merge : {_matched:,} / {_total:,} rows matched  "
      f"({100*_matched/_total:.1f}%  — unmatched fall back to static grid)")

# ================================================================
# LISTING ELIGIBILITY GATE — REMOVED (per business decision).
#
# Previously: rows where a store's own LY AVG_ST for a colour was <30%
# (LIST=N in Step 08) were dropped ENTIRELY via inner join, before ever
# reaching colour-rank / alloc_n. This was excluding 90%+ of rows in
# practice and stopping stores from receiving colours they had real
# current-season REQ for.
#
# New behaviour: AVG_ST is used ONLY to RANK colours (best ST = Rank 1,
# see _sellthru_ranks in Section 4) — no store×colour combo is excluded
# just because its historical ST was low. Distribution then naturally
# follows ST-desc order: alloc_n (Section 8, updated rule) lets a store
# in on every colour when total_colors <= cap, and the demand cap
# (Section 10) stops total allocation from exceeding store_MRP_req —
# so REQ is consumed top-down by rank until either REQ or GRC runs out.
#
# Rule 6 (LY hold — ST<15% AND contribution<2% AND not NEW) is UNCHANGED
# and still applies below; that is a distinct, narrower rule from this
# eligibility gate and was not requested to be removed.
# ================================================================
if _lf_eligible is not None and not _lf_eligible.empty:
    print(f"  Listing filter: DISABLED — {len(joined):,} rows kept as-is "
          f"(AVG_ST used for ranking only, not as an eligibility gate; "
          f"Rule 6 LY-hold below still applies)")

# ── LY poor-performance hold flag ─────────────────────────────────────────────
# Rows where BOTH sell-through AND contribution are very poor (and colour has LY
# history) are flagged ly_hold=True.  They are excluded from Hamilton allocation
# and receive remark "hold ly_sl_poor_for_mc_st_level".
joined["ly_hold"] = False
joined["ly_sell_through_pct_this_store"] = np.nan
if _lf_ly is not None:
    _col_key = joined["color"].astype(str).str.split("|").str[0].str.strip().str.upper()
    joined["_ck"] = _col_key
    # Deduplicate LY lookup to one row per store×dept×colour (take worst-case ST)
    _lf_ly_dedup = (
        _lf_ly[["store","department","color","ly_avg_st","ly_contrib_pct","ly_st_band"]]
        .sort_values("ly_avg_st")              # worst ST first
        .drop_duplicates(subset=["store","department","color"], keep="first")
    )
    _ly_merge = joined.merge(
        _lf_ly_dedup,
        left_on=["store","department","_ck"],
        right_on=["store","department","color"],
        how="left",
        suffixes=("","_ly")
    )
    # Very poor: ST < 15% AND contribution < 2%, and colour is NOT new
    _st_bad     = _ly_merge["ly_avg_st"].fillna(1.0) < LY_ST_POOR_THRESHOLD
    _contrib_bad = _ly_merge["ly_contrib_pct"].fillna(1.0) < LY_CONTRIB_POOR_THRESHOLD
    _has_history = (
        _ly_merge["ly_st_band"].notna() &
        (_ly_merge["ly_st_band"].astype(str).str.upper() != "NEW")
    )
    joined["ly_hold"] = (_st_bad & _contrib_bad & _has_history).values
    # THIS store's own LY sell-through (per store×dept×colour) — distinct from
    # ly_sell_through_pct, which is company-wide (used only for colour ranking).
    joined["ly_sell_through_pct_this_store"] = _ly_merge["ly_avg_st"].round(4).values
    joined.drop(columns=["_ck"], inplace=True)
    _hold_n = int(joined["ly_hold"].sum())
    print(f"  LY hold rows  : {_hold_n:,}  "
          f"(ST < {LY_ST_POOR_THRESHOLD:.0%} AND contrib < {LY_CONTRIB_POOR_THRESHOLD:.0%}, excl NEW)")

print(f"  Joined rows   : {len(joined):,}")
print(f"  Stores matched: {joined['store'].nunique()}")

if _args.department:
    _before_n = len(joined)
    joined = joined[joined["department"].astype(str).str.strip() == _args.department.strip()].reset_index(drop=True)
    print(f"  [FILTER] --department '{_args.department}': {_before_n:,} -> {len(joined):,} rows")
    if joined.empty:
        print("  [STOP] No rows match that department. Check exact spelling (case-sensitive).")
        import sys as _sys
        _sys.exit(1)

# ================================================================
# 6b. INCREMENTAL CYCLE  (top-up on new/updated GRC only)
#      This run's GRC (grc_qty) represents ONLY the incremental stock
#      received since the last cycle (per the date filter used in
#      00_DOWNLOAD_ALL.py), not the season-to-date total. Business
#      rule for incremental runs:
#        1. Load the previous allocation record from Oracle
#           (REPORT.T_CLR_CONCEPT_AW26_V1, fetched by 00_DOWNLOAD_ALL.py
#           into PREV_ALLOCATION_YYYYMMDD.csv) — the authoritative,
#           centrally-maintained record of what was already allocated.
#        2. Any row that was already LIST_TAG=YES there is FROZEN — it
#           keeps its previous FINAL_ALLOCATE_QTY exactly, and does NOT
#           compete for any of this cycle's new GRC.
#        3. FAMILY-LEVEL FREEZE: if ANY colour within a (store,
#           concept_new, colour_family) was already YES, the ENTIRE
#           family is frozen for this store/concept — not just the
#           specific colour that was YES (matches the "one colour per
#           family" rule enforced elsewhere in this pipeline).
#        4. For each store × article × mrp × display_type, subtract
#           whatever the frozen rows already received from
#           store_MRP_req — that's the store's TRUE remaining need.
#        5. Only rows that were LIST_TAG=NO (or brand new, no previous
#           record) go through this cycle's allocation, competing for
#           the new incremental GRC, bounded by the reduced REQ.
# ================================================================
_prev_files = sorted(HERE.glob("PREV_ALLOCATION_????????.csv"))
_incremental_mode = False
if _prev_files:
    _prev_path = _prev_files[-1]
    print(f"  [INCREMENTAL] Loading previous allocation record: {_prev_path.name} "
          f"(REPORT.T_CLR_CONCEPT_AW26_V1)")
    _prev = pd.read_csv(_prev_path, low_memory=False)
    _prev.columns = _prev.columns.str.strip()
    _prev = _prev.rename(columns={
        "STORE": "store", "DEPARTMENT": "department", "ARTICLE_NAME": "article_name",
        "MRP": "mrp", "SZ_GRP": "sz_grp", "DISPLAY_TYPE": "display_type",
        "CONCEPT_NEW": "concept_new", "COLOR": "color", "COLOUR_FAMILY": "colour_family",
        "FINAL_ALLOCATE_QTY": "Final_allocate_qty", "LIST_TAG": "LIST_Tag",
    })
    if "sz_grp" not in _prev.columns:
        _prev["sz_grp"] = "ALL"   # safety default if older PREV_ALLOCATION file predates SZ_GRP
    _key_cols = ["store", "department", "display_type", "article_name", "mrp", "sz_grp",
                 "concept_new", "color", "colour_family"]
    _missing_keys = [c for c in _key_cols if c not in _prev.columns or c not in joined.columns]
    if not _missing_keys and "LIST_Tag" in _prev.columns:
        _prev_small = _prev[_key_cols + ["LIST_Tag", "Final_allocate_qty"]].rename(
            columns={"LIST_Tag": "_prev_tag", "Final_allocate_qty": "_prev_qty"}
        )
        if "LIST_DATE" in _prev.columns:
            _prev_small["_list_date"] = pd.to_datetime(_prev["LIST_DATE"], errors="coerce")
            _prev_small = (
                _prev_small.sort_values("_list_date", ascending=False)
                .drop_duplicates(subset=_key_cols, keep="first")
                .drop(columns=["_list_date"])
            )
        else:
            _prev_small = _prev_small.drop_duplicates(subset=_key_cols, keep="first")

        # Normalise key column dtypes/whitespace on BOTH sides before merging —
        # a mismatch here (e.g. mrp as int vs float, or trailing spaces in
        # store/colour codes) silently fails the merge and makes every row
        # look like "no previous record".
        for _c in _key_cols:
            if _c == "mrp":
                joined[_c]      = pd.to_numeric(joined[_c], errors="coerce")
                _prev_small[_c] = pd.to_numeric(_prev_small[_c], errors="coerce")
            else:
                joined[_c]      = joined[_c].astype(str).str.strip()
                _prev_small[_c] = _prev_small[_c].astype(str).str.strip()

        joined = joined.merge(_prev_small, on=_key_cols, how="left")
        joined["_prev_tag"] = joined["_prev_tag"].fillna("NO")
        joined["_prev_qty"] = joined["_prev_qty"].fillna(0).astype(int)

        _colour_frozen_mask = joined["_prev_tag"] == "YES"

        # FAMILY-LEVEL FREEZE: if ANY colour within a (store, concept_new,
        # colour_family) was already YES, freeze the ENTIRE family.
        _yes_family_keys = set(
            joined.loc[_colour_frozen_mask, ["store", "concept_new", "colour_family"]]
            .drop_duplicates()
            .itertuples(index=False, name=None)
        )
        if _yes_family_keys:
            _row_family_keys = list(zip(
                joined["store"], joined["concept_new"], joined["colour_family"]
            ))
            _family_frozen_mask = pd.Series(
                [k in _yes_family_keys for k in _row_family_keys], index=joined.index
            )
        else:
            _family_frozen_mask = pd.Series(False, index=joined.index)

        _frozen_mask = _colour_frozen_mask | _family_frozen_mask
        # Store as an actual COLUMN (not just a loose boolean Series) so it
        # travels correctly with each row even if `joined` gets reindexed
        # by later groupby/merge operations (an external Series aligned
        # only by index label would silently misalign after that).
        joined["_is_frozen_col"] = _frozen_mask.values
        _n_frozen = int(_frozen_mask.sum())
        _n_family_extra = int((_family_frozen_mask & ~_colour_frozen_mask).sum())

        if _n_frozen > 0:
            _incremental_mode = True
            _already_fulfilled = (
                joined.loc[_frozen_mask]
                .groupby(["store", "article_name", "mrp", "sz_grp", "display_type"])["_prev_qty"]
                .sum()
            )
            _orig_req = joined["store_MRP_req"].copy()
            joined["_orig_req_for_restore"] = _orig_req
            _key_tuples = list(zip(joined["store"], joined["article_name"],
                                    joined["mrp"], joined["sz_grp"], joined["display_type"]))
            _fulfilled_lookup = _already_fulfilled.to_dict()
            _fulfilled_vals = pd.Series(
                [_fulfilled_lookup.get(k, 0) for k in _key_tuples], index=joined.index
            )
            joined["store_MRP_req"] = (_orig_req - _fulfilled_vals).clip(lower=0).astype(int)

            print(f"  [INCREMENTAL] {int(_colour_frozen_mask.sum()):,} rows frozen at previous "
                  f"YES allocation, +{_n_family_extra:,} sibling colours frozen too "
                  f"(same family already satisfied) = {_n_frozen:,} total "
                  f"({int(joined.loc[_frozen_mask,'_prev_qty'].sum()):,} units) — "
                  f"excluded from this cycle's re-allocation")
            print(f"  [INCREMENTAL] store_MRP_req reduced by already-fulfilled qty "
                  f"(new total REQ: {int(joined['store_MRP_req'].sum()):,}, "
                  f"was {int(_orig_req.sum()):,})")
            # NOTE: allocated='N' for frozen rows is applied further below,
            # AFTER Section 9 computes `allocated` fresh — otherwise this
            # override would just get overwritten by that recomputation.
    else:
        print(f"  [INCREMENTAL] Previous allocation record missing expected key column(s): "
              f"{_missing_keys} — skipping incremental mode, running as a fresh "
              f"(non-incremental) allocation.")
else:
    print("  [INCREMENTAL] No PREV_ALLOCATION_*.csv found (run 00_DOWNLOAD_ALL.py to fetch "
          "REPORT.T_CLR_CONCEPT_AW26_V1) — running as a fresh (non-incremental) allocation.")

for _c in ("_prev_tag", "_prev_qty", "_is_frozen_col"):
    if _c in joined.columns and not _incremental_mode:
        joined.drop(columns=[_c], inplace=True)

# ----------------------------------------------------------------
# 6c. COLOUR POOL NET OF FROZEN UNITS
#     grc_qty is the CUMULATIVE goods received for a colour pool
#     (concept_new x color x sz_grp), and frozen rows carry units that
#     earlier cycles already shipped out of that same pool. The dispatch
#     ceiling (grc_qty x phase_ratio) is a limit on TOTAL units listed
#     from the pool, so this cycle may only allocate what is left after
#     the frozen units:
#         pool_ceiling = max(0, int(grc_qty * phase_ratio) - frozen units)
#     Without this every daily run re-granted a fresh 60% of the same GRC
#     (one pool shipped 183% of its GRC). Every stage that draws from a
#     pool (allocator, top-ups, round-robin reclaim) reads `pool_ceiling`.
# ----------------------------------------------------------------
_POOL_KEYS_FZ = ["concept_new", "color", "sz_grp"]
if _incremental_mode:
    _fz_qty = joined["_prev_qty"].where(joined["_is_frozen_col"], 0)
    joined["frozen_pool_used"] = (
        _fz_qty.groupby([joined[_k] for _k in _POOL_KEYS_FZ]).transform("sum")
        .fillna(0).astype(int)
    )
else:
    joined["frozen_pool_used"] = 0
joined["pool_gross"] = (joined["grc_qty"] * joined["phase_ratio"]).astype(int)
joined["pool_ceiling"] = (joined["pool_gross"] - joined["frozen_pool_used"]).clip(lower=0).astype(int)
_pool_view = joined.drop_duplicates(_POOL_KEYS_FZ)
_n_pool_blocked = int(((_pool_view["frozen_pool_used"] > 0) & (_pool_view["pool_ceiling"] == 0)).sum())
_n_pool_over    = int((_pool_view["frozen_pool_used"] > _pool_view["pool_gross"]).sum())
print(f"  [POOL] frozen units already shipped from {int((_pool_view['frozen_pool_used'] > 0).sum()):,} "
      f"colour pools ({int(_pool_view['frozen_pool_used'].sum()):,} units); "
      f"{_n_pool_blocked:,} pools have no ceiling left for new allocation "
      f"({_n_pool_over:,} already over their ceiling from earlier cycles)")

# ================================================================
# 7. CONTRIBUTION & WITHIN-GRADE NORM  (at concept_new level)
# ================================================================
# concept_total_req = sum of all stores' store_MRP_req for this concept
# Pool key = concept_new + display_type  (TABLE and NON_TABLE are separate pools)
joined["concept_total_req"] = joined.groupby(
    ["concept_new", "display_type"]
)["store_MRP_req"].transform("sum")

joined["contribution_pct"] = np.where(
    joined["concept_total_req"] > 0,
    joined["store_MRP_req"] / joined["concept_total_req"],
    0.0
)

# Max req within same concept x display_type x grade group
joined["grade_max_req"] = joined.groupby(
    ["concept_new", "display_type", "store_grade"]
)["store_MRP_req"].transform("max")

joined["within_grade_norm"] = np.where(
    joined["grade_max_req"] > 0,
    joined["store_MRP_req"] / joined["grade_max_req"],
    0.0
)

# ================================================================
# 8. GRADE CAP & ALLOC_N
#    cap  = ART_GRID.grid where matched (per article × grade)
#           falls back to static grade_cap(total_colors, grade) otherwise
#
#    alloc_n rule (updated):
#      • If total_colors <= cap  →  alloc_n = total_colors
#        (assortment is small enough that the cap shouldn't restrict it —
#         every colour that has stock/demand gets allocated)
#      • If total_colors >  cap  →  alloc_n = max(1, round(within_grade_norm × cap))
#        (cap only kicks in when there are genuinely MORE colours than the
#         grade allows — restricts to the top-ranked subset)
# ================================================================
joined["cap"] = joined.apply(
    lambda r: int(r["grid"]) if int(r["grid"]) > 0
              else grade_cap(int(r["total_colors"]), r["store_grade"]),
    axis=1
)

def _calc_alloc_n(r):
    if r["store_MRP_req"] <= 0:
        return 0
    if int(r["total_colors"]) <= int(r["cap"]):
        return int(r["total_colors"])
    return max(1, round(r["within_grade_norm"] * r["cap"]))

joined["alloc_n"] = joined.apply(_calc_alloc_n, axis=1).astype(int)

# ================================================================
# 9. ALLOCATED  (Y / N)  — UPDATED RULE
#
#    Colour-count cap (alloc_n) is NO LONGER an eligibility gate.
#    Every colour with GRC stock, for a store that has REQ, is
#    allocated=Y — rank (best LY sell-through = Rank 1) only decides
#    PRIORITY for quantity (who gets filled/trimmed first in Stages
#    11-14 below), not WHETHER a colour is eligible at all.
#
#    Business intent: distribution should reach every colour and every
#    colour family, in rank order, as long as GRC availability and
#    store REQ remain — not stop after the top 1-2 ranks.
#
#    alloc_n is still computed above for reference/reporting (shows
#    what the old grade-based colour-count target was), but no longer
#    restricts which colours receive a Final_allocate_qty.
# ================================================================
joined["allocated"] = np.where(
    (joined["grc_qty"] > 0) & (joined["store_MRP_req"] > 0), "Y", "N"
)

# ================================================================
# 9b. READY + CAT1 HARD COLOUR-COUNT CAP  (business decision)
#     For READY articles:
#       1. FAMILY EXCLUSIVITY — within each (CAT1, colour_family), only
#          ONE colour (the best-ranked) is ever eligible. Every other
#          colour sharing that family is excluded outright, regardless
#          of rank position or GRC availability.
#       2. TOP-2 CAP — among those family-representative colours,
#          only the top 2 ranked WITHIN each CAT1 group may receive
#          any distribution.
#     Both are hard-coded overrides on top of the general
#     "no colour-count gate" rule above (which still applies to
#     PLANNED, unaffected by this section). Ranking uses the same
#     company-wide signal as elsewhere: best LY sell-through first;
#     colours with no LY history rank after, by GRC qty descending;
#     zero-GRC colours last.
# ================================================================
#     RETIRED 2026-11-28: PHASE_READY_ENABLED = False means no row is
#     READY, so neither the family-exclusivity rule nor the top-N cap
#     fires any more and CAT1_RANK stays blank on every row.
_ready_mask_9b = ((joined["supply_phase"] == "READY") if PHASE_READY_ENABLED
                  else pd.Series(False, index=joined.index))
if _ready_mask_9b.any() and "cat1" in joined.columns:
    _cat1_colors = (
        joined.loc[_ready_mask_9b, ["cat1", "color", "colour_family", "ly_st", "grc_qty"]]
        .drop_duplicates(subset=["cat1", "color"])
        .copy()
    )
    _cat1_colors["_has_stock"] = _cat1_colors["grc_qty"] > 0
    _cat1_colors["_has_ly"]    = _cat1_colors["ly_st"].notna()
    _cat1_colors = _cat1_colors.sort_values(
        ["cat1", "_has_stock", "_has_ly", "ly_st", "grc_qty"],
        ascending=[True, False, False, False, False]
    )

    # Step 1 — FAMILY EXCLUSIVITY: within (cat1, colour_family), keep only
    # the first (best-ranked) colour as that family's representative.
    _cat1_colors["_is_family_rep"] = ~_cat1_colors.duplicated(
        subset=["cat1", "colour_family"], keep="first"
    )

    # Step 2 — rank ONLY the family representatives within each cat1;
    # non-representatives get no rank at all (always excluded).
    _reps = _cat1_colors[_cat1_colors["_is_family_rep"]].copy()
    _reps["cat1_rank"] = _reps.groupby("cat1").cumcount() + 1
    _cat1_colors = _cat1_colors.merge(
        _reps[["cat1", "color", "cat1_rank"]], on=["cat1", "color"], how="left"
    )
    # Non-representative colours: force rank far beyond the cap (excluded
    # regardless of the top-2 threshold below).
    _cat1_colors["cat1_rank"] = _cat1_colors["cat1_rank"].fillna(999).astype(int)

    _rank_map = {
        (r["cat1"], r["color"]): r["cat1_rank"]
        for _, r in _cat1_colors.iterrows()
    }
    joined["cat1_rank"] = np.nan
    joined.loc[_ready_mask_9b, "cat1_rank"] = joined.loc[_ready_mask_9b].apply(
        lambda r: _rank_map.get((r["cat1"], r["color"]), 999), axis=1
    )

    _cat1_excess_mask = _ready_mask_9b & (joined["cat1_rank"] > READY_CAT1_TOP_N)
    joined.loc[_cat1_excess_mask, "allocated"] = "N"

    _n_cat1_groups   = _cat1_colors["cat1"].nunique()
    _n_family_culled = int((~_cat1_colors["_is_family_rep"]).sum())
    print(f"  READY CAT1 cap : {_n_cat1_groups:,} CAT1 groups (READY)  |  "
          f"{_n_family_culled:,} colours excluded (sibling in an already-"
          f"represented family)  |  "
          f"{int(_cat1_excess_mask.sum()):,} rows excluded total "
          f"(only top-{READY_CAT1_TOP_N} ranked family-representative colours per CAT1 kept)")
else:
    joined["cat1_rank"] = np.nan

# ================================================================
# 9c. ONE COLOUR PER COLOUR FAMILY  (all stock, business decision 2026-11-28)
#     Inside each concept_new x display_type keep only the best-ranked colour
#     (lowest color_rank) of every colour family; the other colours of that
#     family get allocated = N for every store. The "OTHER" family (colours
#     missing from the family table) is exempt: those are unrelated colours.
#     Replaces the READY-only CAT1 family rule (9b), which no longer fires.
# ================================================================
joined["_fam_excluded"] = False
if ONE_COLOUR_PER_FAMILY:
    _fam = (
        joined[["concept_new", "display_type", "color", "colour_family", "color_rank"]]
        .drop_duplicates(subset=["concept_new", "display_type", "color"])
        .sort_values(["concept_new", "display_type", "color_rank", "color"], kind="mergesort")
    )
    _fam_exempt = _fam["colour_family"].isin(ONE_COLOUR_PER_FAMILY_EXEMPT) | _fam["colour_family"].isna()
    _fam["_is_rep"] = _fam_exempt | ~_fam.duplicated(
        subset=["concept_new", "display_type", "colour_family"], keep="first")
    _fam_rep = dict(zip(
        zip(_fam["concept_new"], _fam["display_type"], _fam["color"]), _fam["_is_rep"]))
    joined["_fam_excluded"] = [
        not _fam_rep.get((_c, _d, _k), True)
        for _c, _d, _k in zip(joined["concept_new"], joined["display_type"], joined["color"])
    ]
    _n_fam_cols = int((~_fam["_is_rep"]).sum())
    joined.loc[joined["_fam_excluded"], "allocated"] = "N"
    print(f"  One colour per family : {_n_fam_cols:,} colours excluded (a better-ranked colour of the "
          f"same family represents the concept)  |  {int(joined['_fam_excluded'].sum()):,} rows set "
          f"allocated=N  |  family '{', '.join(sorted(ONE_COLOUR_PER_FAMILY_EXEMPT))}' exempt")
else:
    print("  One colour per family : OFF (pipeline_config.ONE_COLOUR_PER_FAMILY = False)")

# Apply the incremental-cycle freeze now that `allocated` has its final
# fresh computation (Section 9 + 9b above) — frozen rows must never
# compete in this cycle's allocation stages below.
if _incremental_mode:
    joined.loc[joined["_is_frozen_col"], "allocated"] = "N"

# ================================================================
# 10. FINAL_ALLOCATE_QTY
#     Pool  = grc_qty (100%)  — full GRC dispatched.
#             A 60% minimum fill-rate guarantee (Step 10d) then
#             tops up any store that still falls below 60% of its
#             store_MRP_req using the remaining pool.
#     Share = store_MRP_req / sum(Y-store req) × pool
#     Method: Largest-Remainder (Hamilton) so sum == pool exactly,
#             never exceeds store_MRP_req.
# ================================================================
joined["Final_allocate_qty"] = 0

# Priority sort: high mc_req stores appear first within each group so they
# get remainder units (Hamilton tie-break) before low-demand stores.
joined = joined.sort_values(
    ["concept_new", "display_type", "color", "mc_req", "store_MRP_req"],
    ascending=[True, True, True, False, False]
).reset_index(drop=True)

def _allocate_color(group):
    """Allocation for one concept×color group. Two selectable strategies
    (ALLOCATION_STRATEGY, set via pipeline_config.py or --strategy):

    "fair_share" (default) — Hamilton/largest-remainder: split the dispatch
        pool proportionally across ALL eligible stores by REQ share. Every
        store gets something, but when GRC/REQ coverage is low (e.g. 3-4%
        national), most stores end up with only a token amount.

    "concentrate" — sort eligible stores by priority (mc_req DESC, group is
        pre-sorted this way already) and give each store its FULL ceiling
        (min(REQ, grid_pack_cap)) in turn until the pool runs out. Fewer
        stores get served, but the ones that do get a meaningful,
        close-to-REQ quantity instead of a thin proportional slice.

    FIX (applies to fair_share; carried over from a prior bug):
    1. Units clipped away from a store whose raw share exceeded its own
       REQ used to be lost — never redistributed. Now leftover from
       clipping flows back to stores with remaining headroom.
    2. Each store's true ceiling for THIS pass is
       min(store_MRP_req, grid_pack_cap) — not just store_MRP_req.

    NOTE (pandas 3.0 compatibility): this function receives `group`
    WITHOUT the grouping columns (concept_new/display_type/color) —
    pandas 3.0 removed the ability to opt back into the old behaviour
    (include_groups=True raises ValueError now). That's fine here: the
    function only reads non-grouping columns and returns a plain Series
    of Final_allocate_qty values indexed like `group`, which pandas
    reattaches to the right rows automatically regardless of version.
    """
    result = group["Final_allocate_qty"].copy()

    dispatch_pool = int(group["pool_ceiling"].iloc[0])   # net of frozen units (6c)
    if dispatch_pool <= 0:
        return result

    # Exclude ly_hold rows from the allocation pool (they are blocked regardless)
    y_mask   = (group["allocated"] == "Y") & (~group["ly_hold"].astype(bool))
    y_req_sum = group.loc[y_mask, "store_MRP_req"].sum()
    if y_req_sum <= 0:
        return result

    store_demand = group.loc[y_mask, "store_MRP_req"].clip(lower=0).astype(int)
    # Per-store ceiling for this colour = min(own REQ, own grid_pack_cap).
    # grid_pack_cap = 0 means no article-grid cap applies (fallback cap is
    # enforced later at the concept level, not per-colour) — treat as "no cap".
    if "grid_pack_cap" in group.columns:
        _gp_cap = group.loc[y_mask, "grid_pack_cap"].astype(int)
        store_ceiling = pd.Series(
            np.where(_gp_cap > 0, np.minimum(store_demand.values, _gp_cap.values), store_demand.values),
            index=store_demand.index
        ).astype(int)
    else:
        store_ceiling = store_demand

    # ══════════════════════════════════════════════════════════════
    # STRATEGY: concentrate — full ceiling per store, priority order,
    # until pool runs out. No proportional splitting.
    # ══════════════════════════════════════════════════════════════
    if ALLOCATION_STRATEGY == "concentrate":
        floored = pd.Series(0, index=store_demand.index, dtype=int)
        _remaining = dispatch_pool
        for idx in floored.index:  # group pre-sorted by mc_req DESC = priority order
            if _remaining <= 0:
                break
            give = min(int(store_ceiling.loc[idx]), _remaining)
            if give > 0:
                floored.loc[idx] = give
                _remaining -= give
        result.loc[y_mask] = floored
        return result

    # ══════════════════════════════════════════════════════════════
    # STRATEGY: fair_share (default) — proportional Hamilton split
    # ══════════════════════════════════════════════════════════════
    # --- proportional raw floats (Y stores only) ---
    raw      = group.loc[y_mask, "store_MRP_req"] / y_req_sum * dispatch_pool
    floored  = raw.apply(np.floor).astype(int)

    # --- distribute leftover units by largest fractional remainder;
    #     keep='first' breaks ties by DataFrame order (mc_req DESC = high priority first) ---
    leftover = dispatch_pool - int(floored.sum())
    if leftover > 0:
        fractions = raw - floored
        top_idx   = fractions.nlargest(leftover, keep="first").index
        floored.loc[top_idx] += 1

    # --- cap each store at its own ceiling (REQ, further bounded by grid_pack_cap) ---
    floored = floored.clip(upper=store_ceiling)

    # --- redistribute any pool left over after clipping ---
    # Repeat: as long as pool remains AND some store still has headroom
    # under ITS OWN ceiling, hand out remaining units to the highest-
    # priority stores with headroom first (group is pre-sorted by
    # mc_req DESC, so iterate in that order each pass).
    _remaining = dispatch_pool - int(floored.sum())
    _guard = 0
    while _remaining > 0 and _guard < 50:
        headroom = (store_ceiling - floored).clip(lower=0)
        if headroom.sum() <= 0:
            break  # every store at its own ceiling — genuine leftover, nothing more to give
        for idx in floored.index:  # already in mc_req DESC priority order
            if _remaining <= 0:
                break
            give = min(int(headroom.loc[idx]), _remaining)
            if give > 0:
                floored.loc[idx] += give
                _remaining -= give
        _guard += 1

    result.loc[y_mask] = floored
    return result

def _allocate_concentrate_req_aware(df):
    """
    REQ-aware "concentrate" allocation across an ENTIRE article at once
    (all concepts/colours combined) — NOT colour-by-colour independently.

    Problem this fixes: the old concentrate mode processed each colour
    completely separately (its own groupby-apply), each blind to what
    OTHER colours of the same article had already given a store. Since
    store_MRP_req is a SINGLE shared ceiling across ALL colours of an
    article, colours got given units independently, and a LATER stage
    (cross-concept demand cap) then had to trim the excess back down —
    wastefully, and usually cutting the WORST-ranked colours to zero
    even when their own GRC pool still had plenty of room. That's why
    a store could show WHITE=24, BLACK=12, and five other colours=0,
    even though each of those five had their own separate 600-unit GRC
    pool sitting mostly unused.

    Fix: process (store, colour) pairs in ONE combined priority order,
    tracking two SHARED running budgets as we go:
      - this colour's remaining national pool (grc_qty × DISPATCH_RATIO)
      - this store's remaining REQ budget for the WHOLE article (shared
        across every colour/concept under that article+mrp+display_type)
    Every "give" is capped by BOTH, so store_MRP_req is respected
    up-front — no separate downstream trim is needed, and nothing is
    wasted giving-then-clawing-back.

    Processing order: stores by priority (mc_req desc), then within a
    store its colours by LY sell-through (best first, GRC qty as
    tie-break for colours with no LY history) — same ranking spirit
    used everywhere else in this pipeline.
    """
    result = pd.Series(0, index=df.index, dtype=int)

    eligible_mask = (df["allocated"] == "Y") & (~df["ly_hold"].astype(bool))

    # Pool ceiling is per phase: PLANNED 60%, READY 100%. phase_ratio is
    # constant within a colour pool (phase is a property of the concept).
    _pool_g = df.groupby(["concept_new", "color", "sz_grp"])
    # pool_ceiling is already net of units frozen from earlier cycles (6c).
    _colour_pool = _pool_g["pool_ceiling"].first().astype(int).to_dict()
    _colour_used = {}

    _store_req = (
        df.groupby(["store", "article_name", "mrp", "sz_grp", "display_type"])["store_MRP_req"]
        .first()
    ).to_dict()
    _store_used = {}

    # PHASE FIRST. store_MRP_req is a single budget shared across every
    # concept of an article, so whichever phase is processed first claims it.
    # Sorting PLANNED ahead of READY is what makes "PLANNED pehle" real —
    # READY only ever sees the REQ budget PLANNED did not consume.
    _sort_cols = ["_phase_ord", "mc_req"]
    _sort_asc  = [True, False]
    if "ly_sell_through_pct" in df.columns:
        _sort_cols.append("ly_sell_through_pct")
        _sort_asc.append(False)
    _sort_cols.append("grc_qty")
    _sort_asc.append(False)

    priority_df = df.loc[eligible_mask].sort_values(_sort_cols, ascending=_sort_asc)

    for idx, row in priority_df.iterrows():
        skey = (row["store"], row["article_name"], row["mrp"], row["sz_grp"], row["display_type"])
        ckey = (row["concept_new"], row["color"], row["sz_grp"])

        req_remaining = _store_req.get(skey, 0) - _store_used.get(skey, 0)
        if req_remaining <= 0:
            continue

        pool_remaining = _colour_pool.get(ckey, 0) - _colour_used.get(ckey, 0)
        if pool_remaining <= 0:
            continue

        pack = int(row["grid_pack_min"]) if row["grid_pack_min"] > 0 else 0
        if pack <= 0:
            pack = int(row["grid_pack_cap"]) if row["grid_pack_cap"] > 0 else int(req_remaining)

        give = min(pack, int(req_remaining), int(pool_remaining))
        if give > 0:
            result.loc[idx] = give
            _store_used[skey]  = _store_used.get(skey, 0) + give
            _colour_used[ckey] = _colour_used.get(ckey, 0) + give

    return result

if ALLOCATION_STRATEGY == "concentrate":
    print("  Using REQ-aware concentrate allocation (tracks store REQ "
          "shared across all colours of an article, avoids waste)")
    joined["Final_allocate_qty"] = _allocate_concentrate_req_aware(joined)
else:
    joined["Final_allocate_qty"] = (
        joined
        .sort_values("_phase_ord")
        .groupby(["concept_new", "display_type", "color", "sz_grp"], group_keys=False)
        .apply(_allocate_color, include_groups=False)
    )
joined["Final_allocate_qty"] = joined["Final_allocate_qty"].fillna(0).astype(int)

# ================================================================
# 10b. CONCEPT CAP  (store-level cap across all colours in a concept)
#      UPDATED RULE (per business decision): grid_pack_cap / grid_pack_min
#      apply to EACH COLOUR INDEPENDENTLY — not to the sum across colours
#      in a concept. Every colour in a store's concept can receive up to
#      cap_qty units on its OWN, regardless of what other colours in the
#      same concept get. (Previously the cap applied to the combined total
#      across all colours, which meant a 2nd/3rd colour could be trimmed
#      to zero just to keep the concept-wide sum under the cap — that
#      behaviour is now removed.)
#
#        grid_pack_cap = GRID × PREPACK   per store × article × display_type
#        grid_pack_min = GRID × PREPACK   per store × article × display_type
#        (GRID from REPORT.T_ARTICLE_GRID_LXMI; PREPACK from REPORT.T_PREPACK_AVG)
#        Falls back to pipeline_config.py flat caps when ART_GRID has no match.
# ================================================================
CONCEPT_CAP = _CFG_CAP   # kept as fallback only

def _apply_concept_cap(group):
    """
    For one store × concept_new × display_type group:
      MAX: each colour's OWN Final_allocate_qty is capped at its own cap_qty
           (grid_pack_cap, or flat CONCEPT_CAP fallback if grid_pack_cap == 0).
    Colours are independent of each other — no redistribution between them.

    NOTE: the MIN-guarantee top-up (toward grid_pack_min) used to live here,
    but it only checked REQ headroom — NOT whether this colour's dispatch
    pool (grc_qty × DISPATCH_RATIO) had any units left. Because this
    function runs per store×concept with no visibility into the colour's
    pool usage across OTHER stores, it could inject units that weren't
    actually backed by dispatched GRC — this is exactly what caused a
    single colour (grc_qty=3000) to show 4,578 total distributed (153%)
    across stores: every eligible store got bumped to grid_pack_min
    independently, with no check that the colour's real GRC could ever
    support that many units. That top-up has been removed. Minimum-fill
    guarantees are now handled ONLY by the properly pool-tracked stages
    later in the pipeline (grid_pack_min top-up + MIN_FILL top-up),
    which share a running remaining-pool-per-colour bounded by
    DISPATCH_RATIO before drawing any top-up units.

    NOTE (pandas 3.0 compatibility): returns a plain Series of
    Final_allocate_qty (indexed like `group`) instead of the whole
    modified group — pandas 3.0 no longer passes grouping columns into
    this function at all (include_groups=True raises ValueError now),
    so relying on group to carry them through was never going to work.
    """
    result = group["Final_allocate_qty"].copy()
    fallback_cap = CONCEPT_CAP.get(group["store_grade"].iloc[0], 60)

    for idx in group.index:
        gp_cap  = int(group.at[idx, "grid_pack_cap"])
        cap_qty = gp_cap if gp_cap > 0 else fallback_cap
        qty = int(result.loc[idx])

        # ── MAX: trim this colour's own qty down to its own cap ──
        if qty > cap_qty:
            result.loc[idx] = cap_qty

    return result

joined["Final_allocate_qty"] = (
    joined
    .groupby(["store", "concept_new", "display_type"], group_keys=False)
    .apply(_apply_concept_cap, include_groups=False)
)
joined["Final_allocate_qty"] = joined["Final_allocate_qty"].fillna(0).astype(int)
_after_cap = int(joined["Final_allocate_qty"].sum())
print(f"  Concept cap applied  : grid_pack_cap (GRID×PREPACK) | fallback flat caps")
print(f"  (Concept min-guarantee removed from this stage — handled safely by "
      f"grid_pack_min + MIN_FILL top-up later, with real GRC pool tracking)  "
      f"| total = {_after_cap:,} units")

# ================================================================
# 10c. CROSS-CONCEPT DEMAND CAP
#      A single article + MRP can appear in MANY concepts.
#      Each concept allocates independently, so without this cap
#      a store could receive far more units than it requested.
#
#      Rule: for each store × article_name × mrp × display_type,
#            SUM(Final_allocate_qty) must NOT exceed store_MRP_req.
#
#      Trim method: remove units from lowest color_rank first
#      (same priority as concept cap — protect most popular colours).
# ================================================================
def _apply_demand_cap(group):
    """
    For one store x article_name x mrp x display_type group:
    if sum(Final_allocate_qty) > store_MRP_req, trim from
    the lowest-ranked colours first until within demand.

    NOTE (pandas 3.0 compatibility): returns a plain Series of
    Final_allocate_qty (indexed like `group`) instead of the whole
    modified/reordered group — pandas 3.0 no longer passes grouping
    columns into this function at all.
    """
    result = group["Final_allocate_qty"].copy()
    store_req = int(group["store_MRP_req"].iloc[0])
    total     = int(result.sum())
    if total <= store_req:
        return result                         # already within demand — nothing to do

    # Trim least popular colours first (worst color_rank first)
    trim_order = group["color_rank"].sort_values(ascending=False).index
    excess = total - store_req

    for idx in trim_order:
        if excess <= 0:
            break
        qty    = int(result.loc[idx])
        reduce = min(qty, excess)
        result.loc[idx] = qty - reduce
        excess -= reduce

    return result

joined["Final_allocate_qty"] = (
    joined
    .groupby(["store", "article_name", "mrp", "sz_grp", "display_type"], group_keys=False)
    .apply(_apply_demand_cap, include_groups=False)
)
joined["Final_allocate_qty"] = joined["Final_allocate_qty"].fillna(0).astype(int)

total_after_demand = int(joined["Final_allocate_qty"].sum())
print(f"  Cross-concept demand cap : total = {total_after_demand:,} units")

# Verify: no store x article x mrp x display_type exceeds store_MRP_req
demand_check = (
    joined
    .groupby(["store", "article_name", "mrp", "sz_grp", "display_type"], as_index=False)
    .agg(total_alloc=("Final_allocate_qty", "sum"),
         store_MRP_req=("store_MRP_req",    "first"))
)
over_demand = demand_check[demand_check["total_alloc"] > demand_check["store_MRP_req"]]
if not over_demand.empty:
    print(f"  [WARN] {len(over_demand)} store x article x MRP lines still exceed demand — check data.")
else:
    print(f"  Demand cap OK : no store x article x MRP exceeds store_MRP_req.")

# ================================================================
# 10d. MINIMUM 60% FILL-RATE GUARANTEE
#      After all allocation + cap passes, every store must receive
#      at least 60% of its store_MRP_req for each
#      article_name × mrp × display_type combination.
#
#      Remaining GRC pool (grc_qty − already dispatched) is used
#      to top up shortfall stores.  Stores with the lowest current
#      fill rate are served first so the neediest stores are not
#      squeezed out by volume.  Units are drawn from the
#      best-ranked colour first (lowest color_rank).
# ================================================================
MIN_FILL = ALLOCATION_MIN_FILL   # pipeline_config.py (was hard-coded 0.85)

# ── remaining GRC per concept×colour after all passes ──────────────
# FIX: this pool must be the DISPATCH pool (grc_qty × DISPATCH_RATIO),
# NOT the full grc_qty. Using full grc_qty here let any top-up stage
# quietly consume the 40% hold-back reserve, defeating Rule 1 (60%
# distribute / 40% hold).
_dispatched = joined.groupby(["concept_new", "color", "sz_grp"])["Final_allocate_qty"].sum()
_pg         = joined.groupby(["concept_new", "color", "sz_grp"])
_grc        = _pg["pool_ceiling"].first().astype(int)   # net of frozen units (6c)
_pool_dict  = (_grc - _dispatched).clip(lower=0).astype(int).to_dict()

# ================================================================
# 10c-2. GRID_PACK_MIN GUARANTEE (article-grid based minimum)
#      grid_pack_min = GRID × PREPACK — each store×colour should get
#      at least this many units, but ONLY if the colour's dispatch
#      pool (grc_qty × DISPATCH_RATIO) actually has that many units
#      left unused. Draws from the SAME shared _pool_dict used below
#      for the MIN_FILL pass, and decrements it as it goes, so this
#      can never push a colour's total past its 60/40-split ceiling.
# ================================================================
_gpm_rows = joined[
    (joined["allocated"] == "Y") &
    (~joined["ly_hold"].astype(bool)) &
    (joined["grid_pack_min"] > 0)
].sort_values(["_phase_ord", "mc_req", "color_rank"],
              ascending=[True, False, True]).index

_gpm_units_added = 0
_gpm_n_topped    = 0
# Demand headroom must be tracked per store x article x mrp x size group x display
# (the unit store_MRP_req is a budget for), summed over ALL colours. A per-row
# check let every colour of an article claim the full REQ, and the demand cap
# later trimmed ~the whole top-up away again after it had used up pool room.
_gpm_dkeys = ["store", "article_name", "mrp", "sz_grp", "display_type"]
_gpm_used  = joined.groupby(_gpm_dkeys)["Final_allocate_qty"].sum().astype(int).to_dict()
_gpm_req   = joined.groupby(_gpm_dkeys)["store_MRP_req"].first().astype(int).to_dict()
for _idx in _gpm_rows:
    _min_qty = int(joined.at[_idx, "grid_pack_min"])
    _cur     = int(joined.at[_idx, "Final_allocate_qty"])
    if _cur >= _min_qty:
        continue
    _key   = (joined.at[_idx, "concept_new"], joined.at[_idx, "color"], joined.at[_idx, "sz_grp"])
    _avail = _pool_dict.get(_key, 0)
    if _avail <= 0:
        continue
    _dk     = tuple(joined.at[_idx, _c] for _c in _gpm_dkeys)
    _dem_hw = max(0, _gpm_req.get(_dk, 0) - _gpm_used.get(_dk, 0))
    _needed = _min_qty - _cur
    _give   = min(_needed, _avail, _dem_hw)
    if _give > 0:
        joined.at[_idx, "Final_allocate_qty"] = _cur + _give
        _gpm_used[_dk] = _gpm_used.get(_dk, 0) + _give
        _pool_dict[_key] = _avail - _give
        _gpm_units_added += _give
        _gpm_n_topped    += 1

joined["Final_allocate_qty"] = joined["Final_allocate_qty"].fillna(0).astype(int)
print(f"  grid_pack_min top-up : {_gpm_n_topped} rows, +{_gpm_units_added:,} units "
      f"(pool-checked — never exceeds 60/40 split)")

# Re-derive dispatched/pool after the grid_pack_min pass so the
# MIN_FILL guarantee below sees the updated remaining pool.
_dispatched = joined.groupby(["concept_new", "color", "sz_grp"])["Final_allocate_qty"].sum()
_pool_dict  = (_grc - _dispatched).clip(lower=0).astype(int).to_dict()

# ── per-store fill check ────────────────────────────────────────────
_fill = (
    joined
    .groupby(["store", "article_name", "mrp", "sz_grp", "display_type"], as_index=False)
    .agg(alloc=("Final_allocate_qty", "sum"),
         req  =("store_MRP_req",      "first"))
)
_fill["min_need"]  = (_fill["req"] * MIN_FILL).apply(np.ceil).astype(int)
_fill["shortfall"] = (_fill["min_need"] - _fill["alloc"]).clip(lower=0).astype(int)

# Serve lowest-fill stores first
_under = _fill[_fill["shortfall"] > 0].sort_values("alloc")

# PERFORMANCE FIX: precompute row indices for each (store, article_name,
# mrp, display_type) group once, sorted by color_rank, instead of
# re-scanning the whole 200k+ row dataframe with a boolean mask for
# every single row in _under (which itself can be in the thousands).
# Only rows that may legitimately receive units: allocated=Y, not ly_hold.
# Frozen rows carry allocated=N (their qty is restored to the previous
# cycle's value later, so any units given here would silently vanish while
# still consuming pool room and concept-cap headroom from real stores).
_mf_eligible = (joined["allocated"] == "Y") & (~joined["ly_hold"].astype(bool))
_idx_groups = {
    key: sub.sort_values(["_phase_ord", "color_rank"]).index
    for key, sub in joined[_mf_eligible].groupby(["store", "article_name", "mrp", "sz_grp", "display_type"])
}

# PERFORMANCE FIX: precompute each store×concept×display_type's current
# total once, then update it incrementally as units are given. The
# previous version recomputed this by scanning the ENTIRE 200k+ row
# dataframe (a full boolean mask + sum) on every single inner-loop
# iteration — with thousands of rows to top up, that made this stage
# effectively never finish on real data (O(rows × dataframe size)
# instead of O(rows)). This dict-based approach is O(1) per lookup.
_conc_totals = (
    joined.groupby(["store", "concept_new", "display_type"])["Final_allocate_qty"]
    .sum()
    .to_dict()
)

_n_topped   = 0
_units_added = 0

for _, _frow in _under.iterrows():
    _needed = int(_frow["shortfall"])
    if _needed <= 0:
        continue

    _store = _frow["store"]
    _row_idxs = _idx_groups.get(
        (_store, _frow["article_name"], _frow["mrp"], _frow["sz_grp"], _frow["display_type"]), []
    )

    for _idx in _row_idxs:
        if _needed <= 0:
            break
        _key   = (joined.at[_idx, "concept_new"], joined.at[_idx, "color"], joined.at[_idx, "sz_grp"])
        _avail = _pool_dict.get(_key, 0)
        if _avail <= 0:
            continue

        _cur    = int(joined.at[_idx, "Final_allocate_qty"])
        _req_s  = int(joined.at[_idx, "store_MRP_req"])
        # Demand headroom for this row (must not push group total past store_MRP_req)
        _dem_hw = max(0, _req_s - _cur)

        # Concept cap headroom: how many more units can this store-concept absorb?
        _grade      = joined.at[_idx, "store_grade"]
        _conc       = joined.at[_idx, "concept_new"]
        _disp       = joined.at[_idx, "display_type"]
        _conc_cap   = CONCEPT_CAP.get(_grade, 60)
        _conc_key   = (_store, _conc, _disp)
        _conc_total = _conc_totals.get(_conc_key, 0)
        _conc_hw    = max(0, _conc_cap - _conc_total)

        # Per-colour cap (grid_pack_cap, flat cap if no ART_GRID match). Step 10g
        # trims every colour back to this cap, so units given above it here would
        # be removed again after having used up pool room other stores could take.
        _gp_cap_mf  = int(joined.at[_idx, "grid_pack_cap"])
        _cap_qty_mf = _gp_cap_mf if _gp_cap_mf > 0 else _conc_cap
        _cap_hw     = max(0, _cap_qty_mf - _cur)

        _give = min(_needed, _avail, _dem_hw, _conc_hw, _cap_hw)
        if _give > 0:
            joined.at[_idx, "Final_allocate_qty"] += _give
            _pool_dict[_key] = _avail - _give
            _conc_totals[_conc_key] = _conc_total + _give
            _needed      -= _give
            _units_added += _give

    _n_topped += 1

joined["Final_allocate_qty"] = joined["Final_allocate_qty"].fillna(0).astype(int)

# Verify fill rates after top-up
_fill_after = (
    joined
    .groupby(["store", "article_name", "mrp", "sz_grp", "display_type"], as_index=False)
    .agg(alloc=("Final_allocate_qty","sum"), req=("store_MRP_req","first"))
)
_fill_after["fill_pct"] = _fill_after["alloc"] / _fill_after["req"].clip(lower=1) * 100
_still_under = (_fill_after["fill_pct"] < MIN_FILL * 100).sum()
print(f"  Min 60% top-up  : {_n_topped} store-article-MRP groups, +{_units_added:,} units")
print(f"  Total after min-fill: {int(joined['Final_allocate_qty'].sum()):,} units")
if _still_under:
    print(f"  [WARN] {_still_under} groups still below 60% fill — insufficient GRC stock for those articles.")
else:
    print(f"  Fill guarantee OK: all store-article-MRP >= 60% filled.")

# ================================================================
# 10e. LIST_TAG
#      Per colour×concept (= per row in joined):
#        YES  if  Final_allocate_qty >= store_MRP_req   (full REQ met)
#             OR  Final_allocate_qty >= 12              (min viable display qty)
#        NO   otherwise (tiny, non-viable allocation)
#
#      UPDATED (per business decision): the threshold is no longer a
#      fixed constant (was 12, then 18) — it's now each ROW'S OWN
#      grid_pack_min value (GRID × PREPACK), which varies by article
#      and store grade.
#
#      UPDATED AGAIN (per business decision): the "Full REQ met" OR-path
#      is REMOVED. Previously, a row also got YES if Final_allocate_qty
#      met the full store_MRP_req, even if that was below grid_pack_min
#      (e.g. REQ=10, qty=10 -> YES even though grid_pack_min=12). Now
#      ONLY grid_pack_min matters — if qty < grid_pack_min, LIST_Tag is
#      NO regardless of how much of store_MRP_req was fulfilled.
# ================================================================
# YES needs real units: qty >= grid_pack_min AND qty > 0 (a row with no
# ART_GRID match has grid_pack_min 0 and used to read YES at quantity 0).
joined["LIST_Tag"] = np.where(
    (joined["Final_allocate_qty"] >= joined["grid_pack_min"]) & (joined["Final_allocate_qty"] > 0),
    "YES", "NO"
)

_tag_yes = (joined["LIST_Tag"] == "YES").sum()
_tag_no  = (joined["LIST_Tag"] == "NO").sum()
_freed   = int(joined.loc[joined["LIST_Tag"] == "NO", "Final_allocate_qty"].sum())
print(f"  LIST_Tag YES  : {_tag_yes:,} rows")
print(f"  LIST_Tag NO   : {_tag_no:,}  rows  ({_freed:,} units freed back to pool)")

# ================================================================
# 10f. FINAL ROUND ALLOCATION  (vectorised)
#      DISABLED (per business decision): this stage used to zero out
#      LIST_Tag=NO rows and redistribute their units to LIST_Tag=YES
#      rows only. That's removed now — LIST_Tag stays purely
#      informational (YES/NO label on the row), and whatever quantity
#      a row actually received from Hamilton/min-fill/grid_pack_min
#      stays exactly as-is, regardless of its LIST_Tag.
# ================================================================
# 10g. HARD-CAP ENFORCEMENT  (before the round-robin reclaim)
#      Step 10d (min-fill top-up) may push per-store-concept totals
#      above CONCEPT_CAP, or edge cases may push per-store-article-MRP
#      totals above store_MRP_req.
#
#      ORDER NOTE: this MUST run before the 10f reclaim. When it ran
#      after, it trimmed the reclaim's whole-pack placements back below
#      grid_pack_min, re-creating the very NO rows the reclaim had just
#      cleared. The reclaim enforces both caps itself on every give, so
#      nothing needs trimming after it.
#
#      Re-apply both caps now — they only trim, never add, so this
#      is always safe regardless of order.
#
#      Order:
#        1. Concept cap  — trim store×concept total to CONCEPT_CAP[grade]
#        2. Demand cap   — trim store×article×MRP total to store_MRP_req
#           (applied second so it is the final hard stop)
# ================================================================
_pre_10g = int(joined["Final_allocate_qty"].sum())

# ── 1. Concept cap re-enforcement ────────────────────────────────
joined["Final_allocate_qty"] = (
    joined
    .groupby(["store", "concept_new", "display_type"], group_keys=False)
    .apply(_apply_concept_cap, include_groups=False)
)
joined["Final_allocate_qty"] = joined["Final_allocate_qty"].fillna(0).astype(int)

_after_concept = int(joined["Final_allocate_qty"].sum())
_concept_trim  = _pre_10g - _after_concept
if _concept_trim > 0:
    print(f"  [10g] Concept cap trim   : -{_concept_trim:,} units  (kept within CONCEPT_CAP per store-concept)")
else:
    print(f"  [10g] Concept cap OK     : no store-concept exceeded CONCEPT_CAP")

# ── 2. Demand cap re-enforcement (store_MRP_req) ─────────────────
joined["Final_allocate_qty"] = (
    joined
    .groupby(["store", "article_name", "mrp", "sz_grp", "display_type"], group_keys=False)
    .apply(_apply_demand_cap, include_groups=False)
)
joined["Final_allocate_qty"] = joined["Final_allocate_qty"].fillna(0).astype(int)

_after_demand  = int(joined["Final_allocate_qty"].sum())
_demand_trim   = _after_concept - _after_demand
if _demand_trim > 0:
    print(f"  [10g] Demand cap trim    : -{_demand_trim:,} units  (kept within store_MRP_req per store-article-MRP)")
else:
    print(f"  [10g] Demand cap OK      : no store-article-MRP exceeded store_MRP_req")

# ── Verify both caps hold ─────────────────────────────────────────
# Demand check
# NOTE: must include sz_grp — _apply_demand_cap enforces per sz_grp, so
# verifying without it sums SR+JR against a single size group's REQ and
# reports phantom violations.
_dc = (joined.groupby(["store","article_name","mrp","sz_grp","display_type"], as_index=False)
       .agg(total_alloc=("Final_allocate_qty","sum"),
            req        =("store_MRP_req","first")))
_dc_over = (_dc["total_alloc"] > _dc["req"] + 0.01).sum()
if _dc_over:
    print(f"  [WARN] {_dc_over} store-article-MRP lines still exceed store_MRP_req — investigate data.")
else:
    print(f"  [10g] Demand hard-cap VERIFIED: all store-article-MRP <= store_MRP_req")

# Concept cap check
_cc = (joined.groupby(["store","store_grade","concept_new","display_type"], as_index=False)
       .agg(concept_alloc=("Final_allocate_qty","sum"),
            grade        =("store_grade","first")))
_cc["cap_val"] = _cc["grade"].map(CONCEPT_CAP).fillna(60).astype(int)
_cc_over = (_cc["concept_alloc"] > _cc["cap_val"]).sum()
if _cc_over:
    print(f"  [WARN] {_cc_over} store-concept lines still exceed CONCEPT_CAP — investigate data.")
else:
    print(f"  [10g] Concept hard-cap VERIFIED: all store-concept <= CONCEPT_CAP[grade]")

print(f"  Total after cap enforcement: {_after_demand:,} units")

# ================================================================
# ================================================================
# 10h. ROUND-ROBIN RECLAIM OF STRANDED LIST_Tag=NO UNITS
#      Rows below one grid_pack_min are tagged NO: the store gets the
#      goods but cannot build a viable display, yet those units still
#      consume the colour's 60% dispatch pool. Total distribution then
#      reads ~60% while LISTABLE distribution reads well below it.
#
#      Each round: zero the NO rows, return their units to the colour
#      pool, and re-offer them as WHOLE PACKS to stores with unmet
#      demand. Repeat until nothing more can be placed.
#
#      Whole packs only — a partial give would land below grid_pack_min,
#      re-tag NO, and the next round would reclaim it again. Because
#      every give lands at or above one pack, placed rows are always YES
#      and can never be reclaimed, so the loop is guaranteed to converge.
#
#      All existing constraints still bind on every give: colour dispatch
#      pool (60/40 split), store_MRP_req, CONCEPT_CAP[grade], allocated=Y,
#      not ly_hold.
# ================================================================
_fr_added = 0
_rr_log   = pd.DataFrame()
_rr_diag  = {}

if RR_RECLAIM_ENABLED:
    print(f"  Round-robin reclaim: ON  (max {RR_MAX_ROUNDS} rounds, "
          f"target YES share {RR_TARGET_YES_SHARE:.0%} of pool, "
          f"restore_unplaceable={RR_RESTORE_UNPLACEABLE})")
    joined, _rr_log, _rr_diag = round_robin_reclaim(
        joined,
        dispatch_ratio      = DISPATCH_RATIO,
        concept_cap_map     = CONCEPT_CAP,
        max_rounds          = RR_MAX_ROUNDS,
        target_yes_share    = RR_TARGET_YES_SHARE,
        restore_unplaceable = RR_RESTORE_UNPLACEABLE,
        treat_full_req_as_listable = RR_TREAT_FULL_REQ_AS_LISTABLE,
    )
    _fr_added = _rr_diag.get("replaced_units", 0)
    print(f"  Reclaim result  : {_rr_diag['rounds_run']} round(s) — "
          f"{_rr_diag['stop_reason']}")
    print(f"  Listable (YES)  : {_rr_diag['start_yes']:,} -> "
          f"{_rr_diag['end_yes']:,} units  "
          f"(+{_rr_diag['yes_gain']:,}, "
          f"{_rr_diag['start_yes']/max(_rr_diag['pool_total'],1)*100:.1f}% -> "
          f"{_rr_diag['end_yes']/max(_rr_diag['pool_total'],1)*100:.1f}% of the "
          f"{_rr_diag['pool_total']:,}-unit dispatch pool)")
    print(f"  Still unlistable: {_rr_diag['end_no']:,} units")
    if not _rr_log.empty:
        _rr_out = HERE / f"RoundRobin_Log_{dt}.csv"
        _rr_log.to_csv(_rr_out, index=False)
        print(f"  Reclaim log     -> {_rr_out.name}")
else:
    print("  Round-robin reclaim: DISABLED via "
          "pipeline_config.RR_RECLAIM_ENABLED — LIST_Tag stays informational")

print(f"  Total after final round: {int(joined['Final_allocate_qty'].sum()):,} units")

# Re-stamp LIST_Tag after cap enforcement + the round-robin reclaim.
# Must use the SAME bar the reclaim used, or rows the reclaim deliberately
# filled to a store's full (sub-pack) requirement would be re-tagged NO.
_lt_bar = joined["grid_pack_min"]
if RR_TREAT_FULL_REQ_AS_LISTABLE:
    _lt_bar = np.minimum(
        joined["grid_pack_min"],
        joined.groupby(["store","article_name","mrp","sz_grp","display_type"])
              ["store_MRP_req"].transform("first").fillna(0).astype(int)
    )
joined["LIST_Tag"] = np.where(
    (joined["Final_allocate_qty"] >= _lt_bar) & (joined["Final_allocate_qty"] > 0), "YES", "NO"
)

# INCREMENTAL CYCLE: restore frozen rows to their previous run's exact
# quantity/tag (they were excluded from this cycle's allocation via
# allocated='N', but restore explicitly here as a safety net in case any
# stage touched Final_allocate_qty for them).
if _incremental_mode:
    _frozen_mask = joined["_is_frozen_col"]   # re-derive safely from the persistent column
    joined.loc[_frozen_mask, "Final_allocate_qty"] = joined.loc[_frozen_mask, "_prev_qty"]
    # Frozen rows keep YES only when they carry units; a family sibling frozen
    # at qty 0 (no prior record of its own) was never listed, so it stays NO.
    joined.loc[_frozen_mask, "LIST_Tag"] = np.where(
        joined.loc[_frozen_mask, "Final_allocate_qty"] > 0, "YES", "NO")
    joined["Is_Frozen"] = _frozen_mask.map({True: "YES", False: "NO"})

    # SAFETY NET: frozen (prior-cycle) qty + this-cycle fresh qty must never
    # exceed the store's TRUE original REQ for that article. In principle
    # the reduced-REQ budget used during allocation above already prevents
    # this, but trim here as a guarantee regardless of which stage it came
    # from — excess is removed from the LOWEST-priority non-frozen rows
    # first (worst color_rank), never touching frozen rows.
    if "_orig_req_for_restore" in joined.columns:
        _grp_keys = ["store", "article_name", "mrp", "sz_grp", "display_type"]
        _grp_total_map = joined.groupby(_grp_keys)["Final_allocate_qty"].sum().to_dict()
        _req_map = joined.groupby(_grp_keys)["_orig_req_for_restore"].first().to_dict()
        _excess_keys = [
            k for k in _grp_total_map
            if _grp_total_map[k] > _req_map.get(k, 0) + 0.01
        ]
        _units_trimmed = 0
        if _excess_keys:
            _excess_set = set(_excess_keys)
            _row_keys = list(zip(joined["store"], joined["article_name"],
                                  joined["mrp"], joined["sz_grp"], joined["display_type"]))
            _idx_by_group = {}
            for _pos, _k in enumerate(_row_keys):
                if _k in _excess_set:
                    _idx_by_group.setdefault(_k, []).append(joined.index[_pos])
            for _k, _idxs in _idx_by_group.items():
                _excess = _grp_total_map[_k] - _req_map.get(_k, 0)
                if _excess <= 0:
                    continue
                _candidates = [i for i in _idxs if not _frozen_mask.loc[i]]
                _candidates.sort(key=lambda i: joined.at[i, "color_rank"], reverse=True)
                _remaining = _excess
                for _i in _candidates:
                    if _remaining <= 0:
                        break
                    _qty = joined.at[_i, "Final_allocate_qty"]
                    _reduce = min(_qty, _remaining)
                    joined.at[_i, "Final_allocate_qty"] = _qty - _reduce
                    _remaining -= _reduce
                    _units_trimmed += _reduce
            print(f"  [INCREMENTAL] Safety trim: {len(_excess_keys):,} groups had frozen+fresh "
                  f"exceeding original REQ — trimmed {int(_units_trimmed):,} units from "
                  f"non-frozen rows")
            # Re-stamp LIST_Tag for non-frozen rows (their qty may have just
            # changed) using the same bar as the main LIST_Tag computation.
            _non_frozen_mask = ~_frozen_mask
            joined.loc[_non_frozen_mask, "LIST_Tag"] = np.where(
                (joined.loc[_non_frozen_mask, "Final_allocate_qty"]
                 >= joined.loc[_non_frozen_mask, "grid_pack_min"])
                & (joined.loc[_non_frozen_mask, "Final_allocate_qty"] > 0),
                "YES", "NO"
            )

    # Restore store_MRP_req to its ORIGINAL (unreduced) value for output/
    # reporting — the reduced value was only ever meant to be this cycle's
    # internal allocation budget, not the store's genuine article-level
    # demand. Leaving it reduced in the output makes it look like the
    # store needs less than it actually does, and confuses any downstream
    # check that compares Final_allocate_qty against store_MRP_req.
    if "_orig_req_for_restore" in joined.columns:
        joined["store_MRP_req"] = joined["_orig_req_for_restore"]
        joined.drop(columns=["_orig_req_for_restore"], inplace=True)

        # within_grade_norm and alloc_n were computed earlier using the
        # REDUCED (allocation-only) req — recompute both now against the
        # RESTORED original req so every displayed field is internally
        # consistent (a downstream audit comparing alloc_n/within_grade_norm
        # to store_MRP_req would otherwise see a mismatch that isn't a
        # real bug, just stale values from before the restore).
        joined["grade_max_req"] = joined.groupby(
            ["concept_new", "display_type", "store_grade"]
        )["store_MRP_req"].transform("max")
        joined["within_grade_norm"] = np.where(
            joined["grade_max_req"] > 0,
            joined["store_MRP_req"] / joined["grade_max_req"],
            0.0
        )

        def _recalc_alloc_n(r):
            if r["store_MRP_req"] <= 0:
                return 0
            if int(r["total_colors"]) <= int(r["cap"]):
                return int(r["total_colors"])
            return max(1, round(r["within_grade_norm"] * r["cap"]))

        joined["alloc_n"] = joined.apply(_recalc_alloc_n, axis=1).astype(int)
    joined.drop(columns=["_prev_tag", "_prev_qty", "_is_frozen_col"], inplace=True, errors="ignore")
    print(f"  [INCREMENTAL] Restored {int(_frozen_mask.sum()):,} frozen rows to their "
          f"previous exact allocation")
    print(f"  [INCREMENTAL] store_MRP_req restored to original (unreduced) value for output")
else:
    joined["Is_Frozen"] = "NO"

# ================================================================
# 10i. ALLOC_REMARK — human-readable reason per row
#      Explains WHY each row's allocation is what it is.
#      Useful for diagnosing low-GRC situations, cap limits, etc.
# ================================================================
joined["concept_cap"] = joined["store_grade"].map(CONCEPT_CAP).fillna(60).astype(int)

# Pre-compute group totals needed for remark classification
_grp_alloc = joined.groupby(
    ["store", "article_name", "mrp", "sz_grp", "display_type"]
)["Final_allocate_qty"].transform("sum")

_conc_alloc = joined.groupby(
    ["store", "concept_new", "display_type"]
)["Final_allocate_qty"].transform("sum")

# Concept-level GRC total (sum all colours per concept×display)
_concept_grc = (
    joined[["concept_new", "display_type", "color", "grc_qty"]]
    .drop_duplicates(subset=["concept_new", "display_type", "color"])
    .groupby(["concept_new", "display_type"])["grc_qty"].sum()
)
joined["_concept_grc_total"] = joined.set_index(
    ["concept_new", "display_type"]
).index.map(_concept_grc.to_dict())

# Concept-level total REQ (all stores, for GRC coverage ratio)
_concept_req = joined.groupby(
    ["concept_new", "display_type"]
)["store_MRP_req"].transform("sum")

# Units already held by FROZEN (prior-cycle YES) rows in the same
# store × article × mrp × size-group × display group. Used only to explain
# why a non-frozen row was excluded (store need already covered).
_frozen_in_grp = (
    joined["Final_allocate_qty"].where(joined["Is_Frozen"] == "YES", 0)
    .groupby([joined["store"], joined["article_name"], joined["mrp"],
              joined["sz_grp"], joined["display_type"]])
    .transform("sum")
)

def _not_allocated_reason(row):
    """Why allocated == 'N'. Text only — never affects quantities."""
    if row["Is_Frozen"] == "YES":
        if int(row["Final_allocate_qty"]) > 0:
            return ("Frozen: already listed YES in a previous cycle - "
                    "quantity carried forward, not re-allocated")
        return ("Frozen: another colour of this family/article was already YES "
                "in a previous cycle - no new allocation")
    if int(row["grc_qty"]) <= 0:
        return "No GRC stock for this colour - zero pool"
    if bool(row.get("_fam_excluded", False)):
        return (f"Family rule: a better-ranked {row['colour_family']} colour already represents this "
                f"concept (one colour per colour family)")
    if row["supply_phase"] == "READY" and pd.notna(row.get("cat1_rank")) and row["cat1_rank"] > 2:
        if row["cat1_rank"] >= 999:
            return "READY CAT1 rule: another colour of the same colour family already represents this CAT1"
        return f"READY CAT1 rule: only the top {READY_CAT1_TOP_N} colours per CAT1 are eligible (this colour is rank {int(row['cat1_rank'])})"
    if int(row["store_MRP_req"]) <= 0:
        return "No requirement: store REQ is 0 for this article/size group"
    if row["_frozen_in_grp"] >= int(row["store_MRP_req"]) > 0:
        return ("Store need already covered by units shipped in earlier cycles "
                f"(frozen {int(row['_frozen_in_grp'])} >= REQ {int(row['store_MRP_req'])})")
    return "Not allocated this cycle (excluded before allocation; reason not classified)"

joined["_frozen_in_grp"] = _frozen_in_grp

def _build_remark(row, grp_a, conc_a):
    qty      = int(row["Final_allocate_qty"])
    req      = int(row["store_MRP_req"])
    rank     = int(row["color_rank"])
    an       = int(row["alloc_n"])
    ccap     = int(row["concept_cap"])
    grc      = int(row["grc_qty"])
    cg_total = int(row["_concept_grc_total"]) if pd.notna(row["_concept_grc_total"]) else 0
    cg_req   = _concept_req.loc[row.name] if row.name in _concept_req.index else 0
    g_total  = int(grp_a.loc[row.name]) if row.name in grp_a.index else 0
    c_total  = int(conc_a.loc[row.name]) if row.name in conc_a.index else 0

    if row["allocated"] == "N":
        return _not_allocated_reason(row)

    if grc == 0:
        return "No GRC stock for this colour - zero pool"

    if qty == 0:
        if cg_total < cg_req * 0.05:
            return f"GRC exhausted: concept total stock {cg_total:,} pcs << {int(cg_req):,} pcs REQ ({cg_total/max(cg_req,1)*100:.1f}% coverage)"
        if c_total >= ccap:
            return (f"Concept cap limit: entire {ccap} unit allowance for grade {row['store_grade']} "
                    f"already used by higher-ranked colour(s) in this concept (rank {rank} got 0)")
        _fz_used = int(row["frozen_pool_used"]) if "frozen_pool_used" in row.index else 0
        if _fz_used > 0 and int(row["pool_ceiling"]) <= 0:
            return (f"GRC pool already used by earlier cycles: {_fz_used:,} frozen units "
                    f"vs ceiling {int(row['pool_gross']):,} (grc_qty={grc})")
        return f"GRC pool exhausted for colour (grc_qty={grc})"

    if req > 0 and g_total >= req:
        return f"Full REQ met: {qty} pcs (REQ={req})"

    fill_pct = g_total / max(req, 1) * 100

    # Determine limiting factor for partial fills
    if c_total >= ccap:
        return f"Concept cap limit: {c_total}/{ccap} units for grade {row['store_grade']} | fill {fill_pct:.0f}%"

    if g_total >= req:
        return f"Demand cap: {g_total}/{req} pcs allocated across colours | fill {fill_pct:.0f}%"

    coverage = cg_total / max(cg_req, 1) * 100
    if coverage < 30:
        return (f"GRC limited: concept stock {cg_total:,} pcs = {coverage:.1f}% of {int(cg_req):,} pcs demand "
                f"| this colour {qty}/{req} pcs ({fill_pct:.0f}% fill)")

    return f"Partial fill: {qty}/{req} pcs ({fill_pct:.0f}%) | GRC={grc} | concept stock={cg_total:,}"

joined["Alloc_Remark"] = joined.apply(
    lambda r: _build_remark(r, _grp_alloc, _conc_alloc), axis=1
)
joined.drop(columns=["_concept_grc_total", "_frozen_in_grp"], inplace=True)

# ── Override: LY poor-performance hold ────────────────────────────────────────
# Zero out and stamp specific remark for any row flagged ly_hold=True.
# This runs AFTER all allocation passes so no units are leaked to other rows.
_hold_mask = joined["ly_hold"].astype(bool)
if _hold_mask.any():
    joined.loc[_hold_mask, "Final_allocate_qty"] = 0
    joined.loc[_hold_mask, "LIST_Tag"]    = "NO"
    joined.loc[_hold_mask, "Alloc_Remark"] = "hold ly_sl_poor_for_mc_st_level"
    print(f"  LY hold applied : {int(_hold_mask.sum()):,} rows zeroed -> remark = hold ly_sl_poor_for_mc_st_level")

# ================================================================
# 10j. PACK-BASED FAMILY-CYCLE REDISTRIBUTION  (new business rule)
#      For each store × concept_new × display_type group, take the
#      TOTAL units already allocated (post all prior stages) and
#      RE-distribute that same total across colours using full
#      grid_pack_min "packs", one per DISTINCT colour_family at a
#      time, best-ranked colour first:
#
#        1. Within the group, pick one REPRESENTATIVE colour per
#           colour_family — the best-ranked (lowest color_rank) one.
#           Any other colour sharing that family gets 0.
#        2. Order representatives by color_rank ascending.
#        3. Hand out FULL grid_pack_min to each representative in
#           that order. If the remaining total is less than a full
#           grid_pack_min, give whatever remains (partial) to that
#           representative and stop — everyone after gets 0.
#        4. If the total is large enough to exhaust every distinct
#           family once, LOOP back to the first representative and
#           keep handing out full packs, repeating the cycle, until
#           the remaining amount can no longer fill a full pack.
#
#      This does not change the TOTAL a store gets for a concept —
#      only how that total is split across its colours.
#
#      HARD CONSTRAINT (fixed): a colour's TOTAL across ALL stores
#      must never exceed its own dispatch pool (grc_qty × DISPATCH_
#      RATIO) — the same 60/40 split enforced everywhere else. The
#      first version of this stage redistributed purely at the
#      store level and had no visibility into what OTHER stores were
#      doing to the same colour — since "best ranked" colours (like
#      WHITE) get favoured in almost every store, that systematically
#      pulled MORE units into a handful of popular colours than their
#      national GRC pool could support (258 of 916 colours ended up
#      over their 60% cap). This version processes stores one at a
#      time, keeping a running national total per (concept, colour),
#      and caps every "give" at that colour's remaining headroom —
#      so no colour can ever be pushed past its dispatch pool (60% of
#      grc_qty), no matter how many stores want to favour it.
#
#      NOTE on the cap used here: this redistribution is purely a
#      RESHUFFLE of units within a store's already-decided total (no
#      new units are created; a store's own total never changes).
#      Per final business decision, the hard ceiling for this stage —
#      same as everywhere else in the pipeline — is 60% of the
#      colour's grc_qty (DISPATCH_RATIO), never the full 100%.
# ================================================================
# ================================================================
ENABLE_FAMILY_CYCLE_STAGE = False   # DISABLED: conflicts with ALLOCATION_STRATEGY
                                    # ="concentrate" — that strategy already gives
                                    # each colour its own sequential full-pack
                                    # distribution per store; this stage was
                                    # additionally consolidating across colours
                                    # within a store, which was zeroing out
                                    # colours that concentrate had already validly
                                    # allocated (e.g. rank2-6 colours in a family
                                    # group all showing 0 with remark "Family-
                                    # cycle: not selected this round" even though
                                    # they had their own separate GRC pool and
                                    # concentrate had already given them units).
                                    # Re-enable only if within-store colour
                                    # consolidation is explicitly wanted again.
if ENABLE_FAMILY_CYCLE_STAGE:
    _colour_total = joined.groupby(["concept_new", "color", "sz_grp"])["Final_allocate_qty"].sum().to_dict()
    _colour_pool  = (
        lambda _g=joined.groupby(["concept_new", "color", "sz_grp"]):
            _g["pool_ceiling"].first().astype(int)
    )().to_dict()

    # Process stores in PRIORITY order (highest mc_req first) — not an
    # arbitrary/incidental order. Multiple stores often compete for the same
    # scarce colour headroom (e.g. everyone's rank-1 colour is the same
    # popular WHITE); without a defined order, whichever store happened to
    # be processed first got first claim, which was effectively random.
    # Sorting by mc_req descending means higher-demand stores consistently
    # get priority access to shared headroom, matching the same priority
    # convention used everywhere else in this pipeline (Hamilton remainder
    # pass, etc.).
    _fc_store_priority = (
        joined.groupby(["store", "concept_new", "display_type"])["mc_req"]
        .first()
        .sort_values(ascending=False)
    )
    _fc_groups_raw = joined.groupby(["store", "concept_new", "display_type"], sort=False).groups
    _fc_groups = {k: _fc_groups_raw[k] for k in _fc_store_priority.index if k in _fc_groups_raw}
    _fc_stuck_units = 0   # units a store couldn't place anywhere without breaching a colour's cap

    for (_store, _concept, _disp), _idxs in _fc_groups.items():
        _idxs = list(_idxs)
        _old_vals = {i: int(joined.at[i, "Final_allocate_qty"]) for i in _idxs}
        _total = sum(_old_vals.values())

        # Remove this store's current contribution from the running colour totals —
        # we're about to re-decide it from scratch.
        for i in _idxs:
            _ckey = (_concept, joined.at[i, "color"])
            _colour_total[_ckey] = _colour_total.get(_ckey, 0) - _old_vals[i]

        if _total <= 0:
            continue

        # Group eligible colours by family, each family's own candidates kept in
        # rank order (best first). Families themselves are cycled in order of
        # their best colour's rank. FIX: previously only the single best-ranked
        # colour per family was ever tried — if THAT specific colour's national
        # pool was exhausted for this store's turn, the whole family contributed
        # 0 for this store, even when a different colour in the same family
        # still had headroom. Now, when a family's turn comes up, its candidates
        # are tried in rank order and the first one with headroom wins; the
        # family only contributes 0 if EVERY colour in it is exhausted.
        _eligible = [i for i in _idxs if not bool(joined.at[i, "ly_hold"])]
        _eligible.sort(key=lambda i: joined.at[i, "color_rank"])
        _fam_candidates = {}
        for i in _eligible:
            _fam = joined.at[i, "colour_family"]
            _fam_candidates.setdefault(_fam, []).append(i)   # already rank-ordered
        cycle_fams = list(_fam_candidates.keys())   # first-seen order = best-rank order

        _new_vals = {i: 0 for i in _idxs}
        # Rotation pointer per family: which candidate gets FIRST priority on
        # this visit. Advances after every visit (win or lose) so that, when a
        # store's total needs multiple laps around the cycle, different
        # colours within the same family take turns going first — otherwise
        # the single best-ranked colour in a family (if its national pool is
        # large) wins EVERY lap, EVERY store, forever, and any other colour
        # sharing that family never gets picked at all (even with its full
        # GRC sitting completely unused). Priority still means the rotation
        # starts from the best-ranked candidate on a family's FIRST visit in
        # a store — it just doesn't stay pinned there for every later visit.
        _fam_rot_ptr = {fam: 0 for fam in cycle_fams}

        if cycle_fams:
            remaining = _total
            f_ptr = 0
            guard = 0
            max_guard = len(cycle_fams) * 200 + 20
            _remaining_at_sweep_start = remaining
            while remaining > 0 and guard < max_guard:
                _fam = cycle_fams[f_ptr % len(cycle_fams)]
                _cands = _fam_candidates[_fam]
                _n_cands = len(_cands)
                _start = _fam_rot_ptr[_fam] % _n_cands

                # Try this family's candidates starting from the rotation
                # pointer (wrapping around), so the "first try" alternates
                # across visits instead of always being the same colour.
                for _step in range(_n_cands):
                    idx = _cands[(_start + _step) % _n_cands]
                    pack  = int(joined.at[idx, "grid_pack_min"])
                    if pack <= 0:
                        continue
                    color = joined.at[idx, "color"]
                    sz_grp_val = joined.at[idx, "sz_grp"]
                    ckey  = (_concept, color, sz_grp_val)
                    want  = pack if remaining >= pack else remaining
                    headroom = _colour_pool.get(ckey, 0) - _colour_total.get(ckey, 0)
                    give = min(want, max(0, int(headroom)))
                    if give > 0:
                        _new_vals[idx] += give
                        remaining -= give
                        _colour_total[ckey] = _colour_total.get(ckey, 0) + give
                        # Next visit to this family starts from the NEXT
                        # candidate after whichever one just won.
                        _fam_rot_ptr[_fam] = (_cands.index(idx) + 1) % _n_cands
                        break   # this family's turn is done — move to next family
                else:
                    # No candidate in this family could take anything this
                    # visit — still advance the pointer so, if headroom opens
                    # up later in this same store's laps, a different
                    # candidate gets first shot next time.
                    _fam_rot_ptr[_fam] = (_start + 1) % _n_cands

                f_ptr += 1
                guard += 1

                # Once we've gone all the way round the cycle, check whether any
                # progress was made this sweep. If not, every colour in every
                # family is saturated nationally — stop instead of spinning
                # until the guard limit.
                if f_ptr % len(cycle_fams) == 0:
                    if remaining == _remaining_at_sweep_start:
                        break
                    _remaining_at_sweep_start = remaining

            _fc_stuck_units += remaining   # whatever couldn't be placed safely

        for i in _idxs:
            joined.at[i, "Final_allocate_qty"] = _new_vals[i]

    joined["Final_allocate_qty"] = joined["Final_allocate_qty"].fillna(0).astype(int)
    if _fc_stuck_units > 0:
        print(f"  [Family-cycle] {_fc_stuck_units:,} units could not be safely re-placed "
              f"(would have exceeded a colour's 60/40 cap) — left undistributed rather "
              f"than breach GRC limits.")


if ENABLE_FAMILY_CYCLE_STAGE:
    if _hold_mask.any():
        joined.loc[_hold_mask, "Final_allocate_qty"] = 0

    # Recompute LIST_Tag — quantities were completely rewritten above, so the
    # YES/NO label computed earlier (stage 10e) is now stale.
    joined["LIST_Tag"] = np.where(
        (joined["Final_allocate_qty"] >= _lt_bar) & (joined["Final_allocate_qty"] > 0), "YES", "NO"
    )
    joined.loc[_hold_mask, "LIST_Tag"] = "NO"

    print(f"  Family-cycle redistribution applied  "
          f"| total unchanged: {int(joined['Final_allocate_qty'].sum()):,} units "
          f"(re-split across colours only, using grid_pack_min packs)")

    # Refresh Alloc_Remark to reflect the new post-redistribution quantities —
    # the remark computed earlier (stage _build_remark) described the OLD
    # per-colour split, which no longer matches after this stage rewrote it.
    _non_hold = ~_hold_mask
    joined.loc[_non_hold & (joined["Final_allocate_qty"] > 0), "Alloc_Remark"] = (
        joined.loc[_non_hold & (joined["Final_allocate_qty"] > 0)]
        .apply(lambda r: f"Family-cycle pack: {int(r['Final_allocate_qty'])} units "
                          f"(grid_pack_min={int(r['grid_pack_min'])}, colour_family={r['colour_family']})",
               axis=1)
    )
    joined.loc[_non_hold & (joined["Final_allocate_qty"] == 0), "Alloc_Remark"] = (
        "Family-cycle: not selected this round (family covered by a better-ranked colour)"
    )

# ── Print GRC coverage warnings for low-stock articles ───────────
_art_cov = (
    joined[["article_name", "mrp", "display_type", "concept_new", "color", "grc_qty", "store_MRP_req"]]
    .copy()
)
_art_grc = (
    _art_cov.drop_duplicates(subset=["article_name","mrp","display_type","color"])
    .groupby(["article_name","mrp","display_type"])["grc_qty"].sum()
)
_art_req = _art_cov.groupby(["article_name","mrp","display_type"])["store_MRP_req"].sum()
_art_cov_df = pd.DataFrame({"grc": _art_grc, "req": _art_req}).reset_index()
_art_cov_df["cov_pct"] = (_art_cov_df["grc"] / _art_cov_df["req"].clip(lower=1) * 100).round(1)
_low_cov = _art_cov_df[_art_cov_df["cov_pct"] < 30].sort_values("cov_pct")
if not _low_cov.empty:
    print(f"\n  [GRC COVERAGE] {len(_low_cov)} article-MRP lines with < 30% stock vs demand:")
    for _, _r in _low_cov.head(10).iterrows():
        print(f"    {_r['article_name']}  MRP={int(_r['mrp'])}  {_r['display_type']}"
              f"  GRC={int(_r['grc']):,}  REQ={int(_r['req']):,}  coverage={_r['cov_pct']}%")
    if len(_low_cov) > 10:
        print(f"    ... and {len(_low_cov)-10} more")

# ================================================================
# 10k. OPTION LISTING HOLD FILTER
#      Scope  : rows where attribute1 ∈ {LT WINTER, PREWINTER}
#      Rule   : concept_new + store NOT in YES list → hold
#               (rows already held by LY-hold are skipped — remark preserved)
# ================================================================
if _optlist_yes is not None:
    _attr1_in_scope = joined["attribute1"].isin(_OPTLIST_ATTR1_SCOPE)
    _in_yes_list    = [
        (s, c) in _optlist_yes
        for s, c in zip(joined["store"], joined["concept_new"])
    ]
    _in_yes_list = pd.Series(_in_yes_list, index=joined.index, dtype=bool)
    _ol_hold_mask = _attr1_in_scope & ~_in_yes_list & ~joined["ly_hold"].astype(bool)
    if _ol_hold_mask.any():
        joined.loc[_ol_hold_mask, "Final_allocate_qty"] = 0
        joined.loc[_ol_hold_mask, "LIST_Tag"]           = "NO"
        joined.loc[_ol_hold_mask, "Alloc_Remark"]       = "option list k bajah se hold h"
        print(f"  Option listing hold : {int(_ol_hold_mask.sum()):,} rows held  "
              f"(concept_new+store not in YES list)")
    else:
        print("  Option listing hold : 0 rows affected (all in-scope rows are in YES list)")

# ================================================================
# 11. FINAL COLUMN ORDER
# ================================================================
_out_cols = [
    "store",
    "store_grade",
    "department",
    "display_type",
    "article_name",
    "mrp",
    "sz_grp",
    "concept_new",
    "color",
    "colour_family",
    "ly_sell_through_pct",
    "ly_sell_through_pct_this_store",
    "grc_qty",
    "color_rank",
    "total_colors",
    "cat1",
    "cat1_rank",
    "supply_phase",
    "store_MRP_req",
    "mc_req",
    "grid",
    "prepack",
    "grid_pack_min",
    "grid_pack_cap",
    "cap",
    "alloc_n",
    "allocated",
    "ly_hold",
    "contribution_pct",
    "within_grade_norm",
    "concept_cap",
    "Final_allocate_qty",
    "LIST_Tag",
    "Is_Frozen",
    "Alloc_Remark",
    "attribute1",
]
# colour_family comes from color_qty join; add if missing
if "colour_family" not in joined.columns:
    joined["colour_family"] = "OTHER"
# LY sell-through (used for colour ranking) — expose in output, rounded to 4dp.
# NaN = no LY history for this colour (genuinely NEW), left blank rather than 0.
# NOTE: when LY_SALE_RAW is empty (pre-season), ly_st is an all-None object
# column — object dtype has no __round__, so coerce to numeric first.
joined["ly_sell_through_pct"] = (
    pd.to_numeric(joined["ly_st"], errors="coerce").round(4)
    if "ly_st" in joined.columns else np.nan
)
# mc_req added in step 6b; fallback if somehow missing
if "mc_req" not in joined.columns:
    joined["mc_req"] = joined["store_MRP_req"]
# art_grid / prepack / derived cols — ensure present
for _col, _default in [("grid",0),("prepack",1),("grid_pack_min",0),("grid_pack_cap",0),("sz_grp","ALL")]:
    if _col not in joined.columns:
        joined[_col] = _default
# ly_hold always added above; ensure bool
joined["ly_hold"] = joined["ly_hold"].astype(bool)

final = joined[_out_cols].sort_values(["concept_new", "store", "color_rank"]).reset_index(drop=True)

# Round floats for cleaner output
final["contribution_pct"]  = final["contribution_pct"].round(4)
final["within_grade_norm"] = final["within_grade_norm"].round(4)
final["store_MRP_req"]     = final["store_MRP_req"].round(2)

# Rename to match requested casing
final.columns = [
    "store", "store_grade", "DEPARTMENT", "DISPLAY_TYPE",
    "ARTICLE_NAME", "MRP", "SZ_GRP", "concept_new", "color", "colour_family",
    "ly_sell_through_pct", "ly_sell_through_pct_this_store",
    "grc_qty", "color_rank", "total_colors", "CAT1", "CAT1_RANK", "supply_phase",
    "store_MRP_req", "mc_req", "grid", "prepack", "grid_pack_min", "grid_pack_cap",
    "cap", "alloc_n", "allocated", "ly_hold",
    "contribution_pct", "within_grade_norm", "concept_cap",
    "Final_allocate_qty", "LIST_Tag", "Is_Frozen", "Alloc_Remark", "attribute1",
]

# ================================================================
# 12. SAVE
# ================================================================
def safe_save(df: pd.DataFrame, path: Path) -> Path:
    try:
        df.to_csv(path, index=False)
        return path
    except PermissionError:
        alt = path.with_name(path.stem + f"_{datetime.now().strftime('%H%M%S')}" + path.suffix)
        df.to_csv(alt, index=False)
        print(f"  [WARN] {path.name} was open — saved as {alt.name}")
        return alt

out = safe_save(final, HERE / f"ColourDist_Final_{dt}.csv")

elapsed = datetime.now() - start
print()
print(f"  Output        -> {out.name}  ({len(final):,} rows)")
print(f"  Stores        : {final['store'].nunique()}")
print(f"  Concepts      : {final['concept_new'].nunique()}")
print(f"  Allocated Y   : {(final['allocated']=='Y').sum():,} lines")
print(f"  Allocated N   : {(final['allocated']=='N').sum():,} lines")
total_grc      = final[["concept_new","color","grc_qty"]].drop_duplicates()["grc_qty"].sum()
total_dispatch = final["Final_allocate_qty"].sum()
fill_by_grade  = (
    final.groupby("store_grade")
    .agg(alloc=("Final_allocate_qty","sum"), req=("store_MRP_req","sum"))
    .assign(fill_pct=lambda x:(x["alloc"]/x["req"].clip(lower=1)*100).round(1))
)
print(f"  GRC total qty : {int(total_grc):,} units")
print(f"  Total dispatch: {total_dispatch:,} units")
print(f"  Utilisation   : {total_dispatch/total_grc*100:.1f}% of full GRC")

# ── Per-phase dispatch summary ───────────────────────────────────────────────
# PLANNED and READY have different ceilings, so a single blended utilisation
# number hides whether either phase is actually being worked to its limit.
_pp = (final.drop_duplicates(["concept_new", "color", "SZ_GRP"])
            .groupby("supply_phase")
            .agg(grc=("grc_qty", "sum")))
_pp["ratio"]  = [PHASE_RATIO.get(i, DISPATCH_RATIO) for i in _pp.index]
_pp["pool"]   = (_pp["grc"] * _pp["ratio"]).astype(int)
_pp["disp"]   = final.groupby("supply_phase")["Final_allocate_qty"].sum()
_pp["listable"] = (final[final["LIST_Tag"] == "YES"]
                   .groupby("supply_phase")["Final_allocate_qty"].sum())
_pp = _pp.fillna(0)
print(f"  By supply phase (allocation order: {' -> '.join(SUPPLY_PHASE_ORDER)}):")
for _ph_name in SUPPLY_PHASE_ORDER:
    if _ph_name not in _pp.index:
        continue
    _r = _pp.loc[_ph_name]
    print(f"    {_ph_name:8s} GRC {int(_r['grc']):>7,}  x{_r['ratio']:.0%} "
          f"= pool {int(_r['pool']):>7,}  |  dispatched {int(_r['disp']):>7,} "
          f"({_r['disp']/max(_r['pool'],1)*100:5.1f}% of pool)  |  "
          f"listable {int(_r['listable']):>7,}")
print(f"  Fill rate by grade:")
for g, row in fill_by_grade.iterrows():
    print(f"    {g:3s}  {row['fill_pct']:.1f}%")
print(f"  Done in {elapsed.seconds}s")

# ================================================================
# PREVIEW
# ================================================================
print()
sample_concept = final["concept_new"].iloc[0]
preview = final[final["concept_new"] == sample_concept].head(14)
print(f"Preview — concept: {sample_concept}")
print(preview[[
    "store", "store_grade", "ARTICLE_NAME", "MRP", "color", "colour_family",
    "color_rank", "total_colors", "store_MRP_req",
    "cap", "alloc_n", "allocated", "ly_hold", "Final_allocate_qty", "Alloc_Remark"
]].to_string(index=False))
