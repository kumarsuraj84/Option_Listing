"""
02_PROCESS_GRC.py
─────────────────
Reads GRC_RAW_YYYYMMDD.csv (no Oracle connection).
Applies dispatch/hold split, joins to REQ store list, outputs results.

Reads  : GRC_RAW_YYYYMMDD.csv   (from 00_DOWNLOAD_ALL.py)
         REQ_RAW_YYYYMMDD.csv   (from 00_DOWNLOAD_ALL.py)
Outputs: GRC_Detail_YYYYMMDD.csv
         GRC_Detail_WithStore_YYYYMMDD.csv
         GRC_Summary_YYYYMMDD.csv
"""

import sys as _sys
if _sys.platform == "win32":
    _sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    _sys.stderr.reconfigure(encoding="utf-8", errors="replace")


import glob
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

from pipeline_config import OUTPUT_DIR, DISPATCH_RATIO, DISPATCH_RATIO_BY_PHASE, PHASE_READY_ENABLED
from store_grade_util import attach_store_grade
from grc_filter import clean_grc

# ── Config ────────────────────────────────────────────────────────────────────
HERE = OUTPUT_DIR
dt   = datetime.now().strftime("%Y%m%d")


def latest(pattern: str) -> Path:
    """Return the most recent file matching pattern, or raise."""
    files = sorted(HERE.glob(pattern))
    if not files:
        raise FileNotFoundError(
            f"No file matching '{pattern}' in {HERE}\n"
            f"Run 00_DOWNLOAD_ALL.py first."
        )
    chosen = files[-1]
    if pattern.startswith(f"GRC_RAW_{dt}") or pattern.startswith(f"REQ_RAW_{dt}"):
        pass  # exact date match already
    elif not chosen.name.endswith(f"{dt}.csv"):
        print(f"  [WARN] Today's file not found — using: {chosen.name}")
    return chosen


# ── Load CSVs ─────────────────────────────────────────────────────────────────
start = datetime.now()
print(f"[{start:%Y-%m-%d %H:%M:%S}]  GRC processing started")

grc_path = latest(f"GRC_RAW_{dt}.csv") if (HERE / f"GRC_RAW_{dt}.csv").exists() \
           else latest("GRC_RAW_????????.csv")
req_path = latest(f"REQ_RAW_{dt}.csv") if (HERE / f"REQ_RAW_{dt}.csv").exists() \
           else latest("REQ_RAW_????????.csv")

print(f"  GRC source: {grc_path.name}")
print(f"  REQ source: {req_path.name}")

grc_df = pd.read_csv(grc_path, low_memory=False)
req_df = pd.read_csv(req_path, low_memory=False)

grc_df.columns = grc_df.columns.str.lower()
req_df.columns = req_df.columns.str.lower()

# ── Unify GRC + PPO quantities into grc_qty ───────────────────────────────────
# GRC rows: quantity is in grc_qty column
# PPO rows: quantity is in ppo_q column — map to grc_qty so engine treats them equally
if "source" in grc_df.columns:
    grc_count = (grc_df["source"].str.upper() == "GRC").sum()
    ppo_count = (grc_df["source"].str.upper() == "PPO").sum()
    if ppo_count:
        # For PPO rows, fill grc_qty from ppo_q where grc_qty is missing/zero
        if "ppo_q" in grc_df.columns:
            ppo_mask = grc_df["source"].str.upper() == "PPO"
            grc_df.loc[ppo_mask, "grc_qty"] = grc_df.loc[ppo_mask, "ppo_q"]
        print(f"  [INFO] {grc_count:,} GRC rows + {ppo_count:,} PPO rows → unified as grc_qty")
    else:
        print(f"  [INFO] {grc_count:,} GRC rows only")

# ── Normalise GRC ─────────────────────────────────────────────────────────────
grc_df["article_name"] = grc_df["article_name"].astype(str).str.strip()
grc_df["grc_qty"]      = pd.to_numeric(grc_df["grc_qty"], errors="coerce").fillna(0).astype(int)

# GRC intake rules (2026-11-28): READY stock excluded, negative GRC rows dropped
# - same rules step 04 applies, so the reports match what step 04 allocates.
grc_df, _grc_intake = clean_grc(grc_df, label="step 02")

# Dispatch / hold split — same per-phase ratios Step 04 uses (pipeline_config:
# DISPATCH_RATIO_BY_PHASE). Phase = READY when DESC6_FILTER says READY, else
# PLANNED; falls back to the READY token in concept_new when DESC6_FILTER is
# missing/blank (same rule as phase_of() in 04_COLOUR_DISTRIBUTION.py).
if not PHASE_READY_ENABLED:
    # READY retired 2026-11-28 (pipeline_config.PHASE_READY_ENABLED): every
    # row is PLANNED, so DESC6_FILTER / concept_new are not consulted at all.
    _phase = pd.Series("PLANNED", index=grc_df.index)
    _blank = pd.Series(False, index=grc_df.index)
elif "desc6_filter" in grc_df.columns:
    _d6 = grc_df["desc6_filter"].astype(str).str.upper().str.strip()
    _phase = _d6.where(_d6.isin(["READY"]), "PLANNED")
    _blank = _d6.isin(["", "NAN", "NONE"])
else:
    _phase = pd.Series("PLANNED", index=grc_df.index)
    _blank = pd.Series(True, index=grc_df.index)
if "concept_new" in grc_df.columns and _blank.any():
    _tok = grc_df["concept_new"].astype(str).str.upper().str.contains("READY", na=False)
    _phase = _phase.where(~_blank, _tok.map({True: "READY", False: "PLANNED"}))
_ratio = _phase.map(DISPATCH_RATIO_BY_PHASE).fillna(DISPATCH_RATIO).astype(float)
grc_df["grc_dispatch_qty"] = (grc_df["grc_qty"] * _ratio).round().astype(int)
grc_df["grc_hold_qty"]     = grc_df["grc_qty"] - grc_df["grc_dispatch_qty"]
print("  Dispatch ratio (from pipeline_config): " + "  ".join(
    f"{k}={v:.0%}" for k, v in DISPATCH_RATIO_BY_PHASE.items()))

# ── Attach store_grade to REQ (REQ view does not carry it) ───────────────────
_req_store_col = "store" if "store" in req_df.columns else "store_name"
if _req_store_col in req_df.columns:
    req_df, _ = attach_store_grade(req_df, HERE, store_col=_req_store_col)

# ── Slim REQ to store × dept × article ───────────────────────────────────────
keep = [c for c in ["store", "store_name", "store_grade", "department", "article_name"]
        if c in req_df.columns]
req_slim = req_df[keep].drop_duplicates()

# Normalise store column name
if "store_name" in req_slim.columns and "store" not in req_slim.columns:
    req_slim = req_slim.rename(columns={"store_name": "store"})

req_slim["article_name"] = req_slim["article_name"].astype(str).str.strip()

# ── Join GRC × REQ stores ─────────────────────────────────────────────────────
grc_with_store = grc_df.merge(
    req_slim,
    on=["department", "article_name"],
    how="left"
)
grc_with_store = grc_with_store.dropna(subset=["store"])

# ── Column order ──────────────────────────────────────────────────────────────
want = ["store", "store_grade",
        "barcode", "division", "section", "department", "display_type",
        "article_name", "mrp", "attribute1", "concept_new", "color", "desc3",
        "grc_qty", "grc_dispatch_qty", "grc_hold_qty"]
col_order = [c for c in want if c in grc_with_store.columns]
grc_with_store = grc_with_store[col_order]

# ── Summary (warehouse level, no store) ──────────────────────────────────────
summary_df = (
    grc_df
    .groupby(["department", "article_name"], as_index=False)
    .agg(
        total_grc_qty      =("grc_qty",          "sum"),
        total_dispatch_qty =("grc_dispatch_qty",  "sum"),
        total_hold_qty     =("grc_hold_qty",       "sum"),
    )
)

# ── CONCEPT_NEW × Unique COLOR count ─────────────────────────────────────────
concept_color_df = (
    grc_df
    .groupby("concept_new", as_index=False)
    .agg(
        color_count  = ("color", "nunique"),
        colors       = ("color", lambda x: " | ".join(sorted(x.dropna().astype(str).unique()))),
        total_grc_qty= ("grc_qty", "sum"),
    )
    .sort_values("color_count", ascending=False)
    .reset_index(drop=True)
)

# ── Save ──────────────────────────────────────────────────────────────────────
out_detail        = HERE / f"GRC_Detail_{dt}.csv"
out_detail_store  = HERE / f"GRC_Detail_WithStore_{dt}.csv"
out_summary       = HERE / f"GRC_Summary_{dt}.csv"
out_concept_color = HERE / f"GRC_ConceptColor_{dt}.csv"

grc_df.to_csv(out_detail, index=False)
grc_with_store.to_csv(out_detail_store, index=False)
summary_df.to_csv(out_summary, index=False)
concept_color_df.to_csv(out_concept_color, index=False)

elapsed = datetime.now() - start
print(f"  Detail (no store)   -> {out_detail.name}          ({len(grc_df):,} rows)")
print(f"  Detail (with store) -> {out_detail_store.name}  ({len(grc_with_store):,} rows)")
print(f"  Summary             -> {out_summary.name}        ({len(summary_df):,} rows)")
print(f"  Concept x Color     -> {out_concept_color.name}  ({len(concept_color_df):,} concepts)")
print(f"Done in {elapsed.seconds}s")
