"""
pipeline_config.py
-------------------
Central config for the AW26 Pre-Winter Option Listing pipeline.
Every script (00 through 08) imports from here.

Merged into the Allocation app, so three things differ from the stand-alone version:

  * Paths      OUTPUT_DIR is <Allocation>/output/option_listing (override with the
               OL_OUTPUT_DIR environment variable, e.g. for a scratch test run).
  * Oracle     credentials come from environment variables ORACLE_USER / ORACLE_PASS /
               ORACLE_DSN (the app sets them for each run), else from Allocation's own
               config.py / .env. There is no separate credentials file any more.
  * Rules      the business-rule numbers below are read from ol_params.json, which the
               app's "Option Listing > Parameters" page edits. Defaults and help text
               live in params_schema.py; with no JSON file the values are exactly the
               ones this file used to hard-code.
"""

import importlib.util
import os
from pathlib import Path

import params_schema as _ps

# ── Folder structure ─────────────────────────────────────────────────────────
# BASE_DIR   = folder containing this config + static files
#              (TABLE_COLOUR_DISTRIBUTION_GRID.xlsx, optional "Round*.xlsx")
# OUTPUT_DIR = where every script reads/writes its CSV & Excel files
BASE_DIR   = Path(__file__).resolve().parent
OUTPUT_DIR = Path(os.environ.get("OL_OUTPUT_DIR") or (BASE_DIR.parent / "output" / "option_listing"))
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


# ── Oracle connection (used by 00_DOWNLOAD_ALL.py, 07_SELLTHROUGH_ANALYSIS.py) ─
# Lookup order: environment variable, then Allocation's config.py (which itself
# reads Allocation/.env). The driver wrapper is oracle_conn.py.
def _allocation_config():
    path = BASE_DIR.parent / "config.py"
    if not path.is_file():
        return None
    try:
        spec = importlib.util.spec_from_file_location("allocation_config", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        return None


_ALLOC_CFG = _allocation_config()


def _load_oracle_credentials():
    cfg = _ALLOC_CFG
    return (
        os.environ.get("ORACLE_USER") or getattr(cfg, "ORACLE_USER", ""),
        os.environ.get("ORACLE_PASS") or os.environ.get("ORACLE_PASSWORD") or getattr(cfg, "ORACLE_PASSWORD", ""),
        os.environ.get("ORACLE_DSN")  or getattr(cfg, "ORACLE_DSN", ""),
    )


ORACLE_USER, ORACLE_PASS, ORACLE_DSN = _load_oracle_credentials()
ORACLE_CLIENT_LIB_DIR = (os.environ.get("ORACLE_CLIENT_LIB_DIR")
                         or getattr(_ALLOC_CFG, "ORACLE_CLIENT_LIB_DIR", ""))


def require_oracle_credentials():
    """Call before connecting to Oracle (steps 00 and 07). Exits with a clear message."""
    if not (ORACLE_USER and ORACLE_PASS and ORACLE_DSN):
        raise SystemExit(
            "Oracle credentials missing. Set ORACLE_USER / ORACLE_PASSWORD / ORACLE_DSN in "
            "Allocation/.env (or as environment variables)."
        )


# ── Tunable business rules (from ol_params.json, defaults in params_schema.py) ─
_P = _ps.load_params()

# ── Round-robin reclaim of stranded LIST_Tag=NO units (Step 04, stage 10f) ───
# A row is LIST_Tag=YES only when qty >= grid_pack_min (GRID x PREPACK). Rows
# below one pack are tagged NO: the store gets goods it cannot build a display
# from, while those units still consume the 60% dispatch pool.
#
# The reclaim zeroes NO rows, returns their units to the colour pool, and
# re-offers them as WHOLE PACKS to stores with unmet demand — repeating until
# nothing more can be placed. Whole packs only: a partial give would land
# below grid_pack_min, re-tag NO, and the next round would reclaim it again.
RR_RECLAIM_ENABLED     = _P["rr_reclaim_enabled"]

# Safety stop. Convergence is normally reached in 2-4 rounds.
RR_MAX_ROUNDS          = _P["rr_max_rounds"]

# Stop early once listable (YES) units reach this share OF THE DISPATCH POOL.
# 1.0 = keep going until nothing more can be placed.
RR_TARGET_YES_SHARE    = _P["rr_target_yes_share"]

# Units that cannot form a full pack anywhere at the end:
#   True  - hand back to the rows they came from. Physical dispatch is
#           preserved; those rows stay tagged NO.
#   False - leave them in the 40% hold-back reserve. Higher YES share,
#           lower total dispatch.
RR_RESTORE_UNPLACEABLE = _P["rr_restore_unplaceable"]

# The single biggest blocker measured on 2026-07-31: 5,567 of 19,859 candidate
# rows had a store requirement SMALLER THAN ONE PREPACK for the whole
# article x mrp x size group.
#   False - grid_pack_min is the only bar (current business rule).
#   True  - for a store whose entire requirement is below one pack, meeting
#           that full requirement counts as listable. Decide with merchandising.
RR_TREAT_FULL_REQ_AS_LISTABLE = _P["rr_treat_full_req_as_listable"]

# ── SZ_GRP gap reconstruction (Step 03) ──────────────────────────────────────
# V_MRP_REQ_APPS_PW often emits only ONE size group per store x article x MRP
# even when the store's PBS covers both. The missing size group's demand never
# reaches Step 04. Detected arithmetically:  MRP_PBS > SUM(MRP_SZ_PBS)  ->  residual.
# Turn OFF only if IT fixes the view to emit a row per size group.
SZ_GAP_RECON_ENABLED   = _P["sz_gap_recon_enabled"]

# Scale factor on the reconstructed residual. 1.0 = take the full gap.
SZ_GAP_HAIRCUT         = _P["sz_gap_haircut"]

# Ignore residuals smaller than this (rounding noise in the view).
SZ_GAP_MIN_RESIDUAL    = _P["sz_gap_min_residual"]

# Assumed store stock for the missing size group. 0 = assume none on hand
# (REQ = full residual). Main risk: where the store does hold that size group,
# REQ is overstated by the stock on hand.
SZ_GAP_ASSUMED_STOCK   = _P["sz_gap_assumed_stock"]

# ── Business rules ────────────────────────────────────────────────────────────
# Dispatch ratio: fraction of GRC/PPO pool physically dispatched now (rest held back).
DISPATCH_RATIO = _P["dispatch_ratio"]      # Rule 1: 60% distribute, 40% hold

# ── Supply phase ─────────────────────────────────────────────────────────────
# RETIRED 2026-11-28 (business decision): the READY phase is no longer used.
# READY stock is now EXCLUDED from the run altogether (EXCLUDE_READY_GRC below),
# so no READY row reaches step 04. If EXCLUDE_READY_GRC is set False while
# PHASE_READY_ENABLED is still False, READY rows come back and are treated as
# PLANNED, which means:
#   * one dispatch ratio for everything (dispatch_ratio_by_phase.PLANNED);
#   * ART_GRID is read from its PLANNED rows only — the DESC6_FILTER='READY'
#     grid rows are ignored;
#   * the READY-only per-store pack doubling (grid x prepack x 2) never fires;
#   * the READY-only CAT1 colour cap (one colour per family, top-N per CAT1)
#     never fires, so those colours are no longer excluded.
# Set PHASE_READY_ENABLED back to True to restore the old two-phase behaviour;
# nothing else needs changing.
#
# Historical behaviour, for reference:
#   1. PLANNED was allocated FIRST, competing for each store's REQ budget
#      before READY saw any of it.
#   2. READY dispatched 100% of its GRC — no hold-back reserve.
PHASE_READY_ENABLED = False

# ── GRC intake rules (applied by grc_filter.clean_grc in steps 02, 03 and 04) ──
# EXCLUDE_READY_GRC: drop every GRC row whose DESC6_FILTER is READY (or, when
#   DESC6_FILTER is blank, whose concept_new carries the READY token). That stock
#   is not allocated at all. Stores whose REQ is only for READY articles find no
#   GRC at the join and simply get nothing.
# ALLOW_NEGATIVE_GRC: GRC_RAW is at date x site x barcode level, so a negative
#   row is a receipt reversal / return. With False every row with grc_qty below
#   zero is dropped BEFORE colour pools are summed, so reversals no longer
#   reduce a pool. (A pool total can then never be negative either.)
# The raw GRC_RAW_*.csv file is left untouched; the rules apply when it is read.
EXCLUDE_READY_GRC   = True
ALLOW_NEGATIVE_GRC  = False

# ── One colour per colour family (all stock, from 2026-11-28) ─────────────────
# Inside each concept_new x display_type, only the BEST-ranked colour of each
# colour family may be allocated (color_rank 1 = best LY sell-through). Every
# other colour of that family gets allocated = N for ALL stores, so its stock is
# not distributed. Replaces the old READY-only CAT1 family rule.
# Families listed in ONE_COLOUR_PER_FAMILY_EXEMPT are not collapsed: "OTHER" is
# the fallback for colours missing from the family table, so those are unrelated
# colours and each one stays its own family.
# Set ONE_COLOUR_PER_FAMILY = False to switch the rule off.
ONE_COLOUR_PER_FAMILY = True
ONE_COLOUR_PER_FAMILY_EXEMPT = {"OTHER"}

SUPPLY_PHASE_ORDER = ["PLANNED", "READY"] if PHASE_READY_ENABLED else ["PLANNED"]

# Per-phase dispatch ratio. Any phase not listed falls back to DISPATCH_RATIO.
# NOTE: the --dispatch-ratio CLI flag overrides the PLANNED entry only;
# READY stays at whatever is set here.
DISPATCH_RATIO_BY_PHASE = {
    "PLANNED": _P["dispatch_ratio_by_phase"]["PLANNED"],
    "READY":   _P["dispatch_ratio_by_phase"]["READY"],
}

# Allocation strategy when GRC is severely undersupplied vs national REQ:
#   "fair_share"  — spread the dispatch pool proportionally across ALL eligible
#                   stores (by REQ share).
#   "concentrate" — sort eligible stores by priority (mc_req desc, then best
#                   color_rank first) and give each store its FULL demand
#                   (min(REQ, grid_pack_cap)) in turn until the pool runs out.
# Can be overridden per-run with --strategy fair_share|concentrate.
ALLOCATION_STRATEGY = _P["allocation_strategy"]

# Minimum fill rate per store-article-MRP. Two separate numbers exist today:
#   ALLOCATION_MIN_FILL - the target the Step 04 min-fill top-up (stage 10d) aims for.
#   MIN_FILL_RATE       - the threshold Step 06 Audit A1 checks the result against.
# They are intentionally NOT merged yet: merging would change either the
# allocation or the audit result. Decide the policy, then set both to it.
ALLOCATION_MIN_FILL = _P["allocation_min_fill"]
MIN_FILL_RATE = _P["min_fill_rate"]

# Fallback flat concept cap per store grade — used ONLY when ART_GRID
# (REPORT.T_ARTICLE_GRID_LXMI) has no match for that article/grade.
CONCEPT_CAP = dict(_P["concept_cap"])

# ── Last-year hold, READY colour cap (step 04) and sell-through / eligibility (steps 07, 08)
# A store x dept x colour is held (quantity 0) when LY sell-through < LY_ST_POOR_THRESHOLD AND
# its contribution < LY_CONTRIB_POOR_THRESHOLD AND the colour has history (not NEW).
LY_ST_POOR_THRESHOLD      = _P["ly_st_poor_threshold"]
LY_CONTRIB_POOR_THRESHOLD = _P["ly_contrib_poor_threshold"]
# READY only: top-N ranked colours kept per CAT1 (after one colour per family).
# INACTIVE while PHASE_READY_ENABLED is False — no row is ever phase READY.
READY_CAT1_TOP_N          = _P["ready_cat1_top_n"]
# Step 07 trailing window; step 08 eligibility bands.
SELLTHROUGH_MONTHS        = _P["sellthrough_months"]
ST_HIGH                   = _P["st_high"]
ST_MEDIUM                 = _P["st_medium"]
MIN_MONTHS_HISTORY        = _P["min_months_history"]
