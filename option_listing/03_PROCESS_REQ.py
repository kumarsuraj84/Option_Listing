"""
03_PROCESS_REQ.py
─────────────────
Reads REQ_RAW_YYYYMMDD.csv  (no Oracle connection).
Reads SALE_RAW_YYYYMMDD.csv (downloaded in the same step as GRC).

Applies normalisation, derives department key, outputs detail + summary.

Sale-adjusted REQ rule
──────────────────────
For each store × article_name × MRP × display_type group:
    adjusted_REQ = max(original_REQ, SL_Q_for_that_period)

If a store sold more units than it requested (SL_Q > REQ), the allocation
target is raised to the actual sales level.  This ensures stores that are
selling well are not under-served just because their REQ was set conservatively.

If SALE_RAW is missing (first run, or download failed) the adjustment is
skipped silently and the original REQ is used unchanged.

Reads  : REQ_RAW_YYYYMMDD.csv
         SALE_RAW_YYYYMMDD.csv   (optional — skipped if not found)
Outputs: REQ_Detail_YYYYMMDD.csv
         REQ_Summary_YYYYMMDD.csv
"""

import sys as _sys
if _sys.platform == "win32":
    _sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    _sys.stderr.reconfigure(encoding="utf-8", errors="replace")


import numpy as np
from datetime import datetime
from pathlib import Path

import pandas as pd

from pipeline_config import (
    OUTPUT_DIR,
    SZ_GAP_RECON_ENABLED, SZ_GAP_HAIRCUT,
    SZ_GAP_MIN_RESIDUAL, SZ_GAP_ASSUMED_STOCK,
)
from store_grade_util import attach_store_grade, DEFAULT_GRADE
from sz_gap_recon import reconstruct_sz_gap
from grc_filter import clean_grc

# ── Config ────────────────────────────────────────────────────────────────────
HERE = OUTPUT_DIR
dt   = datetime.now().strftime("%Y%m%d")


def latest(pattern: str) -> Path:
    files = sorted(HERE.glob(pattern))
    if not files:
        raise FileNotFoundError(
            f"No file matching '{pattern}' in {HERE}\n"
            f"Run 00_DOWNLOAD_ALL.py first."
        )
    chosen = files[-1]
    if not chosen.name.endswith(f"{dt}.csv"):
        print(f"  [WARN] Today's file not found - using: {chosen.name}")
    return chosen


# ── Load REQ ──────────────────────────────────────────────────────────────────
start = datetime.now()
print(f"[{start:%Y-%m-%d %H:%M:%S}]  REQ processing started")

req_path = latest(f"REQ_RAW_{dt}.csv") if (HERE / f"REQ_RAW_{dt}.csv").exists() \
           else latest("REQ_RAW_????????.csv")
print(f"  REQ source: {req_path.name}")

req_df = pd.read_csv(req_path, low_memory=False)
req_df.columns = req_df.columns.str.lower()
print(f"  Loaded: {len(req_df):,} rows, {len(req_df.columns)} columns")

# ── Normalise REQ ─────────────────────────────────────────────────────────────
if "store_name" in req_df.columns and "store" not in req_df.columns:
    req_df = req_df.rename(columns={"store_name": "store"})

for _c in ["store", "article_name", "department", "display_type"]:
    if _c in req_df.columns:
        req_df[_c] = req_df[_c].astype(str).str.strip()

req_df["article_name"] = req_df["article_name"].astype(str).str.strip()
req_df["mrp"]          = pd.to_numeric(req_df.get("mrp", pd.Series(dtype=float)),
                                       errors="coerce")
req_df["req"]          = pd.to_numeric(req_df["req"], errors="coerce").fillna(0).astype(int)

# SZ_GRP (size group) — new dimension alongside MRP. If the source view
# doesn't have it yet, default to "ALL" so downstream joins still work
# (treats the whole MRP as one size group, same as before).
if "sz_grp" in req_df.columns:
    req_df["sz_grp"] = req_df["sz_grp"].astype(str).str.strip()
else:
    req_df["sz_grp"] = "ALL"

# ── STORE_GRADE (guaranteed) ──────────────────────────────────────────────────
# The REQ view does not return STORE_GRADE. Resolve it from STORE_MASTER
# (authoritative) with a SALE fallback, and guarantee the column always exists
# so nothing downstream can KeyError or silently collapse to grade "B".
req_df, _grade_diag = attach_store_grade(req_df, HERE, store_col="store")

# Composite department key: DEPARTMENT_DISPLAY_TYPE
if "department" in req_df.columns and "display_type" in req_df.columns:
    req_df["dept_key"] = (
        req_df["department"].astype(str).str.strip()
        + "_"
        + req_df["display_type"].astype(str).str.strip()
    )

# ── Load SALE_RAW and build sale adjustment ───────────────────────────────────
_sale_path = (HERE / f"SALE_RAW_{dt}.csv") if (HERE / f"SALE_RAW_{dt}.csv").exists() \
             else (sorted(HERE.glob("SALE_RAW_????????.csv")) or [None])[-1]

_sale_adjusted = False
_adj_count     = 0
_adj_units     = 0

_sale_df_probe = None
if _sale_path and Path(_sale_path).exists():
    _sale_df_probe = pd.read_csv(_sale_path, low_memory=False)
    if _sale_df_probe.empty:
        print(f"  SALE source: {Path(_sale_path).name}  -> 0 rows")
        print("  [INFO] SALE_RAW is empty (expected pre-season: AW26 PREWINTER "
              "barcodes have no billing yet). Sale-floor adjustment skipped; "
              "REQ used as-is.")
        _sale_path = None

if _sale_path and Path(_sale_path).exists():
    print(f"  SALE source: {Path(_sale_path).name}")
    sale_df = _sale_df_probe
    sale_df.columns = sale_df.columns.str.lower()

    # Normalise sale columns
    if "store_name" in sale_df.columns and "store" not in sale_df.columns:
        sale_df = sale_df.rename(columns={"store_name": "store"})
    # SALE uses ST_GRD for store_grade
    if "st_grd" in sale_df.columns and "store_grade" not in sale_df.columns:
        sale_df = sale_df.rename(columns={"st_grd": "store_grade"})
    for _c in ["store", "article_name", "display_type", "department", "store_grade"]:
        if _c in sale_df.columns:
            sale_df[_c] = sale_df[_c].astype(str).str.strip()
    sale_df["mrp"]  = pd.to_numeric(sale_df.get("mrp",  pd.Series(dtype=float)), errors="coerce")
    sale_df["sl_q"] = pd.to_numeric(sale_df.get("sl_q", pd.Series(dtype=float)), errors="coerce").fillna(0)
    if "sz_grp" in sale_df.columns:
        sale_df["sz_grp"] = sale_df["sz_grp"].astype(str).str.strip()

    # Build store-grade lookup from REQ (covers all stores that have any REQ)
    _store_grade_map = req_df.groupby("store")["store_grade"].first().to_dict() \
        if "store_grade" in req_df.columns else {}

    # Aggregate sale — also capture store_grade and department for rows that
    # exist in SALE but have no REQ (these stores would be silently dropped otherwise)
    _join_keys = [k for k in ["store", "article_name", "mrp", "sz_grp", "display_type"]
                  if k in sale_df.columns and k in req_df.columns]
    _sale_meta_agg = {"sale_sl_q": ("sl_q", "sum")}
    if "store_grade" in sale_df.columns:
        _sale_meta_agg["_sale_grade"]  = ("store_grade", "first")
    if "department" in sale_df.columns:
        _sale_meta_agg["_sale_dept"]   = ("department",  "first")

    sale_agg = sale_df.groupby(_join_keys, as_index=False).agg(**_sale_meta_agg)
    print(f"  SALE aggregated: {len(sale_agg):,} store-article-MRP lines  "
          f"| total SL_Q = {int(sale_agg['sale_sl_q'].sum()):,}")

    # OUTER merge: keep ALL store-article pairs from BOTH REQ and SALE
    # Left-only   = store has REQ but no sale (normal)
    # Both        = store has REQ and sale (sale-floor applied)
    # Right-only  = store has SALE but no REQ (these were silently dropped before)
    _req_before = req_df["req"].sum()
    req_df["req_original"] = req_df["req"]

    req_df = req_df.merge(sale_agg, on=_join_keys, how="outer")

    # Fill gaps for sale-only rows (right-only after outer merge)
    req_df["sale_sl_q"]   = req_df["sale_sl_q"].fillna(0).astype(int)
    req_df["req"]         = req_df["req"].fillna(0).astype(int)
    req_df["req_original"]= req_df["req_original"].fillna(0).astype(int)

    # Fill store_grade for sale-only rows added by the outer merge.
    # NOTE: the column is guaranteed to exist (attach_store_grade above), but
    # the outer merge can introduce NaNs on right-only rows, so re-resolve.
    if "store_grade" not in req_df.columns:
        req_df["store_grade"] = pd.NA
    if "_sale_grade" in req_df.columns:
        req_df["store_grade"] = req_df["store_grade"].fillna(req_df["_sale_grade"])
        req_df.drop(columns=["_sale_grade"], inplace=True)
    req_df["store_grade"] = req_df["store_grade"].fillna(
        req_df["store"].astype(str).str.strip().map(_store_grade_map)
    )
    req_df, _grade_diag = attach_store_grade(req_df, HERE, store_col="store")

    # Fill department: prefer from REQ, else from SALE
    if "_sale_dept" in req_df.columns:
        if "department" in req_df.columns:
            req_df["department"] = req_df["department"].fillna(req_df["_sale_dept"])
        else:
            req_df["department"] = req_df["_sale_dept"]
        req_df.drop(columns=["_sale_dept"], inplace=True)

    # adjusted_REQ = max(original_REQ, sale_sl_q) for ALL rows
    req_df["req"] = np.maximum(req_df["req"], req_df["sale_sl_q"])

    # Keep only rows where final req > 0
    _before_filter = len(req_df)
    req_df = req_df[req_df["req"] > 0].reset_index(drop=True)

    # Diagnostics
    _sale_only_count = int((req_df["req_original"] == 0).sum())
    _adj_mask  = (req_df["req"] > req_df["req_original"]) & (req_df["req_original"] > 0)
    _adj_count = int(_adj_mask.sum())
    _adj_units = int((req_df.loc[_adj_mask, "req"] - req_df.loc[_adj_mask, "req_original"]).sum())
    _req_after = req_df["req"].sum()

    print(f"  Sale-adjusted REQ : {_adj_count:,} rows bumped up  "
          f"| +{_adj_units:,} units  "
          f"| REQ total {int(_req_before):,} -> {int(_req_after):,}")
    if _sale_only_count > 0:
        print(f"  [NEW] {_sale_only_count:,} store-article rows added from SALE only "
              f"(had sales but no REQ - req set = sale_sl_q)")
    if _adj_count == 0 and _sale_only_count == 0:
        print(f"  [INFO] No rows adjusted - store SL_Q <= REQ everywhere in this date range.")

    _sale_adjusted = True
else:
    if _sale_df_probe is None:
        print(f"  [INFO] SALE_RAW not found - skipping sale-adjustment. REQ used as-is.")
    req_df["req_original"] = req_df["req"]
    req_df["sale_sl_q"]    = 0

# ── SZ_GRP gap reconstruction ─────────────────────────────────────────────────
# The REQ view drops size-group rows whose demand it cannot express, even when
# the store's PBS covers them. Detect via MRP_PBS > SUM(MRP_SZ_PBS) and rebuild.
# Runs AFTER the sale-floor merge so synthetic rows are not double-counted.
_sz_audit = pd.DataFrame()
if "req_source" not in req_df.columns:
    req_df["req_source"] = "VIEW"

if SZ_GAP_RECON_ENABLED:
    _grc_for_uni = None
    _grc_path = (sorted(HERE.glob("GRC_RAW_????????.csv")) or [None])[-1]
    if _grc_path is not None:
        try:
            _grc_for_uni = pd.read_csv(_grc_path, low_memory=False)
            # READY stock is excluded from the run (2026-11-28), so a size group
            # that exists only in READY GRC must not count as "existing" here.
            # Only the READY rule matters for this size-group universe.
            _grc_for_uni.columns = _grc_for_uni.columns.str.lower()
            if "grc_qty" in _grc_for_uni.columns:
                _grc_for_uni, _ = clean_grc(_grc_for_uni, label="step 03 size universe",
                                            negative=False)
        except Exception as _e:
            print(f"  [SZ-GAP] could not read GRC for size universe: {_e}")

    req_df, _sz_audit, _sz_diag = reconstruct_sz_gap(
        req_df,
        grc_df        = _grc_for_uni,
        haircut       = SZ_GAP_HAIRCUT,
        min_residual  = SZ_GAP_MIN_RESIDUAL,
        assumed_stock = SZ_GAP_ASSUMED_STOCK,
    )
    if not _sz_audit.empty:
        _sz_out = HERE / f"SZ_GAP_Recon_{dt}.csv"
        _sz_audit.to_csv(_sz_out, index=False)
        print(f"  [SZ-GAP] audit -> {_sz_out.name}")
else:
    print("  [SZ-GAP] DISABLED via pipeline_config.SZ_GAP_RECON_ENABLED")

# ── Summary ───────────────────────────────────────────────────────────────────
agg_dict = {"store_count": ("store", "nunique"), "total_req": ("req", "sum")}
for col, alias in [("fnl_pbs",    "total_fnl_pbs"),
                   ("stk_q",      "total_stk_q"),
                   ("tgt_q",      "total_tgt_q"),
                   ("sl_q",       "total_sl_q"),
                   ("sale_sl_q",  "total_sale_sl_q"),
                   ("req_original","total_req_original")]:
    if col in req_df.columns:
        agg_dict[alias] = (col, "sum")

group_cols = [c for c in ["division", "department", "article_name", "mrp", "sz_grp"]
              if c in req_df.columns]
summary_df = req_df.groupby(group_cols, as_index=False).agg(**agg_dict)

# ── Save ──────────────────────────────────────────────────────────────────────
out_detail  = HERE / f"REQ_Detail_{dt}.csv"
out_summary = HERE / f"REQ_Summary_{dt}.csv"

req_df.to_csv(out_detail, index=False)
summary_df.to_csv(out_summary, index=False)

elapsed = datetime.now() - start
print(f"  Detail  -> {out_detail.name}   ({len(req_df):,} rows)")
print(f"  Summary -> {out_summary.name}  ({len(summary_df):,} rows)")
if _sale_adjusted and _adj_count > 0:
    print(f"  [SALE ADJ] {_adj_count:,} rows floored to sale qty  |  +{_adj_units:,} extra units in adjusted REQ")
print(f"Done in {elapsed.seconds}s")
