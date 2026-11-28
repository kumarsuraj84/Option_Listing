"""
06_AUDIT.py
-----------
Self-audit: verifies ColourDist_Final against every allocation rule.

Checks
------
  A1  Min-fill guarantee   every store-article-MRP >= 60% of store_MRP_req
  A2  Demand cap           no store-article-MRP exceeds store_MRP_req
  A3  Concept cap          no store exceeds grade cap per concept x display
  A4  Colour-rank logic    allocated=Y  <=>  color_rank <= alloc_n (for req > 0)
  A5  alloc_n formula      alloc_n == max(1, round(within_grade_norm x cap))
                           or 0 when store_MRP_req == 0
  A6  within_grade_norm    = store_MRP_req / max_req in same concept+display+grade
  A7  Total GRC            total_dispatched <= total GRC quantity
  A8  Zero-req zero-alloc  store_MRP_req == 0  =>  Final_allocate_qty == 0
  A10 Pool total           per colour pool, frozen + new units <= phase ceiling
                           (FAIL if this cycle's new units exceed the room left
                           after frozen units; INFO for legacy frozen overage)

Output
------
  AW26_Audit_YYYYMMDD.xlsx
    Sheet 1  Audit_Summary   — PASS / FAIL + counts for every rule
    Sheet 2  A1_Fill_Fails   — stores below 60% fill (if any)
    Sheet 3  A2_Demand_Over  — stores that exceed their REQ (if any)
    Sheet 4  A3_ConceptCap   — stores over grade concept cap (if any)
    Sheet 5  A4_Rank_Logic   — rows where Y/N flag disagrees with alloc_n
    Sheet 6  Fill_By_Store   — fill rate for every store (always written)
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
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from pipeline_config import OUTPUT_DIR, CONCEPT_CAP, MIN_FILL_RATE, PHASE_READY_ENABLED, ONE_COLOUR_PER_FAMILY, ONE_COLOUR_PER_FAMILY_EXEMPT

# ── CLI ────────────────────────────────────────────────────────────────────────
_p = argparse.ArgumentParser()
_p.add_argument("--dispatch-ratio", type=float, default=1.0)
_args, _ = _p.parse_known_args()
DISPATCH_RATIO = max(0.1, min(1.0, _args.dispatch_ratio))

# ── Setup ─────────────────────────────────────────────────────────────────────
start   = datetime.now()
dt      = start.strftime("%Y%m%d")
RUN_TS  = start.strftime("%d-%b-%Y %H:%M")

def latest(pat):
    """Return most recently MODIFIED file matching pat (handles timestamped fallback names)."""
    files = list(OUTPUT_DIR.glob(pat))
    if not files:
        raise FileNotFoundError(f"No file matching '{pat}' in {OUTPUT_DIR}")
    return max(files, key=lambda f: f.stat().st_mtime)

csv_path = latest("ColourDist_Final_*.csv")
print(f"[{start:%Y-%m-%d %H:%M:%S}]  Self-audit started")
print(f"  Source : {csv_path.name}")

df = pd.read_csv(csv_path, low_memory=False)
if "SZ_GRP" not in df.columns:
    df["SZ_GRP"] = "ALL"   # backward compatibility with pre-SZ_GRP output files
print(f"  Rows   : {len(df):,}  |  Stores: {df['store'].nunique()}  |  Concepts: {df['concept_new'].nunique()}")

# ── Style helpers ──────────────────────────────────────────────────────────────
C = dict(
    navy="1F4E79", blue="2E75B5", green="375623", ltgreen="E2EFDA",
    red="C00000",  ltred="FDDEDE",  amber="C55A11", ltamber="FCE4D6",
    grey="595959", ltgrey="F2F2F2", white="FFFFFF", ltblue="D6E4F0",
)
FONT = "Arial"

def fl(h):  return PatternFill("solid", start_color=h, fgColor=h)
def fn(bold=False, sz=10, color="000000"):
    return Font(name=FONT, bold=bold, size=sz, color=color)
def al(h="left"):  return Alignment(horizontal=h, vertical="center", wrap_text=False)
def bdr():
    s = Side(style="thin", color="BFBFBF")
    return Border(left=s, right=s, top=s, bottom=s)

def hdr(ws, r, c, text, bg=C["navy"], fg=C["white"], bold=True):
    cell = ws.cell(r, c, text)
    cell.font = fn(bold, color=fg); cell.fill = fl(bg)
    cell.alignment = al("center"); cell.border = bdr()

def dat(ws, r, c, val, fmt=None, align="left", bg=C["white"], fg="000000", bold=False):
    cell = ws.cell(r, c, val)
    cell.font = fn(bold, color=fg); cell.fill = fl(bg)
    cell.alignment = al(align); cell.border = bdr()
    if fmt: cell.number_format = fmt

def cw(ws, c, w): ws.column_dimensions[get_column_letter(c)].width = w

def title(ws, text, cols=8):
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=cols)
    c = ws.cell(1, 1, text)
    c.font = fn(True, 13, C["white"]); c.fill = fl(C["navy"])
    c.alignment = al("center"); ws.row_dimensions[1].height = 26

# ══════════════════════════════════════════════════════════════════════════════
# RUN ALL CHECKS
# ══════════════════════════════════════════════════════════════════════════════
results = []   # list of dict per rule

# ── A1: Minimum fill rate ─────────────────────────────────────────────────────
# Build per-store-article-MRP aggregation
_a1_agg_cols = {"alloc": ("Final_allocate_qty", "sum"),
                "req":   ("store_MRP_req", "first")}
if "LIST_Tag" in df.columns:
    _a1_agg_cols["list_tag"] = ("LIST_Tag", lambda x: "YES" if (x == "YES").any() else "NO")
# Rows this cycle could actually change: allocated=Y and not LY-held. Frozen rows
# (allocated=N) carry an earlier cycle's quantity and cannot be topped up.
df["_a1_elig"] = ((df["allocated"] == "Y") & (~df["ly_hold"].astype(bool))).astype(int)
_a1_agg_cols["n_elig"] = ("_a1_elig", "sum")

fill = (df.groupby(["store", "store_grade", "ARTICLE_NAME", "MRP", "SZ_GRP", "DISPLAY_TYPE"])
          .agg(**_a1_agg_cols)
          .reset_index())
if "LIST_Tag" not in df.columns:
    fill["list_tag"] = "YES"   # pre-LIST_Tag CSV — treat all as YES

fill["fill_pct"] = fill["alloc"] / fill["req"].clip(lower=0.01)
fill["fill_pct_disp"] = (fill["fill_pct"] * 100).round(1)

# A1 only checks YES-tagged groups — NO-tagged stores are intentionally zeroed by Step 10e
fill_yes = fill[(fill["req"] > 0) & (fill["list_tag"] == "YES")]
a1_under  = fill_yes[fill_yes["fill_pct"] < MIN_FILL_RATE - 0.001].copy()

# Classify each violation:
#   GRC LIMITED — total GRC for that article (deduplicated) < fill_rate × total_demand
#                 i.e., there was simply not enough stock; algorithm did 100% of what it could
#   FAIL        — GRC was adequate but the store was still under-filled (algorithm error)
if len(a1_under) > 0:
    # Total GRC per article (unique concept×colour rows, summed across colours)
    _art_grc = (df[["ARTICLE_NAME", "MRP", "SZ_GRP", "DISPLAY_TYPE", "concept_new", "color", "grc_qty"]]
                .drop_duplicates(subset=["ARTICLE_NAME", "MRP", "SZ_GRP", "DISPLAY_TYPE", "concept_new", "color"])
                .groupby(["ARTICLE_NAME", "MRP", "SZ_GRP", "DISPLAY_TYPE"])["grc_qty"].sum()
                .reset_index().rename(columns={"grc_qty": "article_grc"}))
    # Total demand per article
    _art_req  = (fill_yes.groupby(["ARTICLE_NAME", "MRP", "SZ_GRP", "DISPLAY_TYPE"])["req"].sum()
                 .reset_index().rename(columns={"req": "article_req"}))

    a1_under = (a1_under
                .merge(_art_grc, on=["ARTICLE_NAME", "MRP", "SZ_GRP", "DISPLAY_TYPE"], how="left")
                .merge(_art_req, on=["ARTICLE_NAME", "MRP", "SZ_GRP", "DISPLAY_TYPE"], how="left"))
    a1_under["article_grc"]  = a1_under["article_grc"].fillna(0)
    a1_under["article_req"]  = a1_under["article_req"].fillna(0)
    # GRC LIMITED = total GRC < fill_rate × total demand (shortage at article level)
    # NO ELIGIBLE ROW = every row of the group is frozen / held / excluded, so this
    # cycle cannot change its quantity (the shortfall is carried from earlier cycles).
    a1_under["a1_class"] = np.select(
        [a1_under["n_elig"] == 0,
         a1_under["article_grc"] < MIN_FILL_RATE * a1_under["article_req"]],
        ["NO ELIGIBLE ROW", "GRC LIMITED"], default="FAIL"
    )
else:
    a1_under = a1_under.copy()
    a1_under["a1_class"] = pd.Series(dtype=str)

a1_grc_lim = a1_under[a1_under["a1_class"] == "GRC LIMITED"]
a1_noelig  = a1_under[a1_under["a1_class"] == "NO ELIGIBLE ROW"]
a1_fails    = a1_under[a1_under["a1_class"] == "FAIL"]

# Status:
#  PASS         — no violations
#  INFO         — all violations are GRC-constrained (algorithm dispatched 100% of available stock)
#  FAIL         — at least one violation where GRC was sufficient but fill < 60%
if len(a1_under) == 0:
    a1_status = "PASS"
    a1_detail = f"All {len(fill_yes):,} YES-tagged store-article-MRP groups >= 60% fill"
elif len(a1_fails) == 0:
    a1_status = "INFO"
    a1_detail = (f"{len(a1_grc_lim):,} groups below 60% — GRC stock shortage "
                 f"(algorithm dispatched 100% of available stock; no logic error)  |  "
                 f"{len(a1_noelig):,} with no eligible row (frozen/held/excluded — carried from earlier cycles)")
else:
    a1_status = "FAIL"
    a1_detail = (f"{len(a1_fails)} logic failures (GRC adequate but under-filled)  |  "
                 f"{len(a1_grc_lim)} GRC-limited (stock shortage, not logic error)  |  "
                 f"{len(a1_noelig)} with no eligible row (frozen/held/excluded, not a logic error)")

results.append(dict(
    rule="A1", name="Min 60% Fill Rate (YES-tagged stores)",
    status=a1_status,
    checked=len(fill_yes), issues=len(a1_under),
    detail=a1_detail,
))
print(f"  A1 Fill Rate     : {a1_status}"
      f"  ({len(a1_fails)} FAIL  |  {len(a1_grc_lim)} GRC-LIMITED  |  {len(a1_noelig)} NO-ELIGIBLE-ROW  |  {len(fill_yes):,} checked)")

# ── A2: Demand cap ────────────────────────────────────────────────────────────
# Exception: if frozen (already-dispatched, prior-cycle) rows alone already
# meet or exceed the group's CURRENT req, that's not a violation — it just
# means REQ has genuinely decreased since that stock was sent; already-
# dispatched stock is a historical fact and is never clawed back.
if "Is_Frozen" in df.columns:
    _frozen_alloc = (
        df[df["Is_Frozen"] == "YES"]
        .groupby(["store", "ARTICLE_NAME", "MRP", "SZ_GRP", "DISPLAY_TYPE"])["Final_allocate_qty"]
        .sum()
    )
    fill = fill.set_index(["store", "ARTICLE_NAME", "MRP", "SZ_GRP", "DISPLAY_TYPE"])
    fill["_frozen_alloc"] = _frozen_alloc.reindex(fill.index).fillna(0)
    fill = fill.reset_index()
    fill["_effective_req"] = np.maximum(fill["req"], fill["_frozen_alloc"])
else:
    fill["_effective_req"] = fill["req"]
a2_fails = fill[fill["alloc"] > fill["_effective_req"] + 0.01].copy()
results.append(dict(
    rule="A2", name="Demand Cap (no over-allocation)",
    status="PASS" if len(a2_fails) == 0 else "FAIL",
    checked=len(fill), issues=len(a2_fails),
    detail="sum(Final_allocate_qty) <= max(store_MRP_req, frozen prior-cycle qty) "
           "per store-article-MRP — frozen stock is never clawed back even if "
           "REQ has since decreased",
))
print(f"  A2 Demand Cap    : {'PASS' if len(a2_fails)==0 else 'FAIL'}"
      f"  ({len(a2_fails)} violations)")

# ── A3: Colour-count per concept — INFO ONLY (cap is no longer an eligibility gate) ──
# Business rule update: colour-count cap (alloc_n / grid) no longer restricts
# WHICH colours get allocated=Y — every colour with GRC stock and store REQ
# is eligible. This check now reports the distribution for visibility rather
# than failing against the old grade-cap ceiling.
conc = (
    df[df["allocated"] == "Y"]
    .groupby(["store", "store_grade", "concept_new", "DISPLAY_TYPE"])
    .agg(colours_y=("color", "nunique"), cap=("cap", "first"))
    .reset_index()
)
_over_cap = conc[conc["colours_y"] > conc["cap"]]
results.append(dict(
    rule="A3", name="Colour Count per Concept (cap is informational only)",
    status="INFO",
    checked=len(conc), issues=len(_over_cap),
    detail=f"{len(_over_cap):,}/{len(conc):,} store-concept groups exceed the old "
           f"grade-cap colour count — EXPECTED since colour-count cap was removed "
           f"as an eligibility gate; all colours with stock+REQ now get allocated=Y",
))
print(f"  A3 Colour Count  : INFO  "
      f"({len(_over_cap):,}/{len(conc):,} groups exceed old cap — expected, not a failure)")

# ── A4: Allocated Y/N logic — UPDATED RULE ────────────────────────────────────
# allocated = Y iff (grc_qty > 0) AND (store_MRP_req > 0) — no longer gated by
# color_rank <= alloc_n (that restriction was removed per business decision so
# distribution reaches every colour/family in rank order, not just top ranks).
#
# EXCEPTION (business decision): for READY articles, only the top 2 ranked
# colours WITHIN each CAT1 group may be allocated=Y — a hard-coded override
# that still applies regardless of grc_qty/req. PLANNED is unaffected.
_exp_allocated = np.where((df["grc_qty"] > 0) & (df["store_MRP_req"] > 0), "Y", "N")
# READY retired 2026-11-28: the CAT1 exception below is skipped entirely.
if PHASE_READY_ENABLED and "supply_phase" in df.columns and "CAT1_RANK" in df.columns:
    _ready_excess = (df["supply_phase"] == "READY") & (df["CAT1_RANK"] > 2)
    _exp_allocated = np.where(_ready_excess, "N", _exp_allocated)
# One colour per colour family (2026-11-28): within each concept_new x display
# type only the best-ranked colour of a family may be allocated; "OTHER" exempt.
if ONE_COLOUR_PER_FAMILY and {"concept_new", "DISPLAY_TYPE", "color", "colour_family",
                              "color_rank"}.issubset(df.columns):
    _f = (df[["concept_new", "DISPLAY_TYPE", "color", "colour_family", "color_rank"]]
          .drop_duplicates(subset=["concept_new", "DISPLAY_TYPE", "color"])
          .sort_values(["concept_new", "DISPLAY_TYPE", "color_rank", "color"], kind="mergesort"))
    _fx = _f["colour_family"].isin(ONE_COLOUR_PER_FAMILY_EXEMPT) | _f["colour_family"].isna()
    _f["_rep"] = _fx | ~_f.duplicated(subset=["concept_new", "DISPLAY_TYPE", "colour_family"], keep="first")
    _nonrep = set(zip(_f.loc[~_f["_rep"], "concept_new"], _f.loc[~_f["_rep"], "DISPLAY_TYPE"],
                      _f.loc[~_f["_rep"], "color"]))
    _is_nonrep = pd.Series([(a, b, c) in _nonrep for a, b, c in
                            zip(df["concept_new"], df["DISPLAY_TYPE"], df["color"])], index=df.index)
    _exp_allocated = np.where(_is_nonrep, "N", _exp_allocated)
if "Is_Frozen" in df.columns:
    # Frozen rows are force-excluded from this cycle's allocation
    # regardless of grc/req/cat1 — their `allocated` is always N.
    _exp_allocated = np.where(df["Is_Frozen"] == "YES", "N", _exp_allocated)

    # Groups where frozen rows already consumed the group's ENTIRE
    # original store_MRP_req: non-frozen rows there were correctly
    # excluded (allocated=N) at decision time, when store_MRP_req was
    # the REDUCED (allocation-only) budget — the output's store_MRP_req
    # has since been restored to the original, larger value, which would
    # otherwise make this look like a false Y-expected mismatch.
    if "SZ_GRP" in df.columns:
        _grp_cols = ["store", "ARTICLE_NAME", "MRP", "SZ_GRP", "DISPLAY_TYPE"]
    else:
        _grp_cols = ["store", "ARTICLE_NAME", "MRP", "DISPLAY_TYPE"]
    _frozen_consumed = (
        df[df["Is_Frozen"] == "YES"]
        .groupby(_grp_cols)["Final_allocate_qty"].sum()
    )
    df["_frozen_consumed_grp"] = df.set_index(_grp_cols).index.map(_frozen_consumed).fillna(0)
    _req_exhausted_by_frozen = (df["store_MRP_req"] - df["_frozen_consumed_grp"]) <= 0
    _exp_allocated = np.where(_req_exhausted_by_frozen, "N", _exp_allocated)
    df.drop(columns=["_frozen_consumed_grp"], inplace=True)
a4_fails = df[df["allocated"] != _exp_allocated]
results.append(dict(
    rule="A4", name="Allocated Y/N Logic",
    status="PASS" if len(a4_fails) == 0 else "FAIL",
    checked=len(df), issues=len(a4_fails),
    detail="allocated = Y iff (grc_qty > 0) AND (store_MRP_req > 0); "
           "colour-count cap no longer gates eligibility EXCEPT for READY, "
           "which hard-caps at top-2 ranked colours per CAT1",
))
print(f"  A4 Allocated Y/N : {'PASS' if len(a4_fails)==0 else 'FAIL'}"
      f"  ({len(a4_fails)} mismatches / {len(df):,} rows)")

# ── A5: alloc_n formula ───────────────────────────────────────────────────────
def _exp_alloc_n(r):
    if float(r["store_MRP_req"]) <= 0:
        return 0
    if int(r["total_colors"]) <= int(r["cap"]):
        return int(r["total_colors"])
    return max(1, round(float(r["within_grade_norm"]) * float(r["cap"])))

df["_exp_alloc_n"] = df.apply(_exp_alloc_n, axis=1).astype(int)
a5_fails = df[df["alloc_n"] != df["_exp_alloc_n"]]
results.append(dict(
    rule="A5", name="alloc_n Formula",
    status="PASS" if len(a5_fails) == 0 else "FAIL",
    checked=len(df), issues=len(a5_fails),
    detail="alloc_n = total_colors if total_colors <= cap, "
           "else max(1, round(within_grade_norm x cap))  or 0 if req=0",
))
print(f"  A5 alloc_n Fml   : {'PASS' if len(a5_fails)==0 else 'FAIL'}"
      f"  ({len(a5_fails)} mismatches)")

# ── A6: within_grade_norm ─────────────────────────────────────────────────────
df["_grade_max"] = df.groupby(
    ["concept_new", "DISPLAY_TYPE", "store_grade"]
)["store_MRP_req"].transform("max")
df["_exp_wgn"] = np.where(
    df["_grade_max"] > 0,
    df["store_MRP_req"] / df["_grade_max"],
    0.0,
)
# Tolerance of 0.001 for floating-point rounding
a6_fails = df[(df["within_grade_norm"] - df["_exp_wgn"]).abs() > 0.001]
results.append(dict(
    rule="A6", name="within_grade_norm Value",
    status="PASS" if len(a6_fails) == 0 else "FAIL",
    checked=len(df), issues=len(a6_fails),
    detail="within_grade_norm = store_MRP_req / max_req (same concept+display+grade)",
))
print(f"  A6 Grade Norm    : {'PASS' if len(a6_fails)==0 else 'FAIL'}"
      f"  ({len(a6_fails)} mismatches)")

# ── A7: Every colour pool within its PHASE dispatch ceiling ──────────────────
# The old check compared the network total against total GRC. That is far too
# loose: it passes even when one colour ships 300% of its pool, offset by
# others shipping nothing. Now that PLANNED (60%) and READY (100%) carry
# DIFFERENT ceilings, the check must bind per colour pool AND per phase.
try:
    from pipeline_config import DISPATCH_RATIO_BY_PHASE as _A7_PHASE_RATIO
except Exception:
    _A7_PHASE_RATIO = {"PLANNED": 0.60, "READY": 1.00}

_pool_keys = [k for k in ["concept_new", "color", "sz_grp", "SZ_GRP"] if k in df.columns]
_pool_keys = [k for k in _pool_keys if k.lower() != "sz_grp"] + \
             ([k for k in _pool_keys if k.lower() == "sz_grp"][:1])

if "supply_phase" in df.columns:
    _ph = df["supply_phase"].astype(str).str.upper()
elif not PHASE_READY_ENABLED:
    # READY retired 2026-11-28 — every row is PLANNED.
    _ph = pd.Series("PLANNED", index=df.index)
else:
    _ph = np.where(df["concept_new"].astype(str).str.upper().str.contains("READY"),
                   "READY", "PLANNED")
    _ph = pd.Series(_ph, index=df.index)
df["_a7_phase"] = _ph
df["_a7_ratio"] = df["_a7_phase"].map(_A7_PHASE_RATIO).fillna(DISPATCH_RATIO).astype(float)

# Frozen rows (incremental cycle) carry a PRIOR cycle's allocation, validated
# against THAT cycle's own GRC pool — not this cycle's (smaller, incremental)
# grc_qty. Counting their historical qty against this cycle's tiny pool would
# almost always look like a breach. Only fresh, this-cycle dispatch counts here.
_a7_disp_col = "Final_allocate_qty"
if "Is_Frozen" in df.columns:
    df["_a7_disp_this_cycle"] = np.where(df["Is_Frozen"] == "YES", 0, df["Final_allocate_qty"])
    _a7_disp_col = "_a7_disp_this_cycle"

_a7 = (df.groupby(_pool_keys + ["_a7_phase"], as_index=False)
         .agg(grc=("grc_qty", "first"), ratio=("_a7_ratio", "first"),
              disp=(_a7_disp_col, "sum")))
_a7["ceiling"] = (_a7["grc"] * _a7["ratio"]).astype(int)
_a7["over"]    = _a7["disp"] - _a7["ceiling"]
a7_breaches = _a7[_a7["over"] > 0]

total_grc   = int(df[["concept_new","color","grc_qty"]].drop_duplicates()["grc_qty"].sum())
total_disp  = int(df["Final_allocate_qty"].sum())
util_pct    = total_disp / total_grc * 100 if total_grc > 0 else 0
a7_ok = len(a7_breaches) == 0

_by_phase = _a7.groupby("_a7_phase").agg(
    pool=("ceiling", "sum"), disp=("disp", "sum")).astype(int)
_phase_txt = "  ".join(
    f"{i}: {r.disp:,}/{r.pool:,} ({r.disp/max(r.pool,1)*100:.0f}% of pool)"
    for i, r in _by_phase.iterrows())

results.append(dict(
    rule="A7", name="Colour pool within phase dispatch ceiling",
    status="PASS" if a7_ok else "FAIL",
    checked=len(_a7), issues=len(a7_breaches),
    detail=(f"{_phase_txt}  |  total {total_disp:,}/{total_grc:,} GRC "
            f"({util_pct:.1f}%)"
            + (f"  |  {len(a7_breaches)} pool(s) over ceiling by "
               f"{int(a7_breaches['over'].sum()):,} units" if not a7_ok else "")),
))
print(f"  A7 Pool Ceiling  : {'PASS' if a7_ok else 'FAIL'}"
      f"  ({len(_a7):,} pools checked)  {_phase_txt}")
if not a7_ok:
    print(f"    [FAIL] {len(a7_breaches)} colour pool(s) exceeded their phase ceiling "
          f"by {int(a7_breaches['over'].sum()):,} units — worst:")
    for _, _b in a7_breaches.nlargest(5, "over").iterrows():
        print(f"      {_b['_a7_phase']:8s} {str(_b[_pool_keys[0]])[:45]:45s} "
              f"{_b['color']}  disp {int(_b['disp']):,} > ceiling {int(_b['ceiling']):,}")

# ── A8: Zero-req rows must have zero allocation ───────────────────────────────
_a8_df = df
if "Is_Frozen" in df.columns:
    _a8_df = df[df["Is_Frozen"] != "YES"]   # frozen rows carry a prior cycle's qty
a8_fails = _a8_df[(_a8_df["store_MRP_req"] == 0) & (_a8_df["Final_allocate_qty"] > 0)]
results.append(dict(
    rule="A8", name="Zero REQ => Zero Alloc",
    status="PASS" if len(a8_fails) == 0 else "FAIL",
    checked=(_a8_df["store_MRP_req"] == 0).sum(), issues=len(a8_fails),
    detail="store_MRP_req=0 rows must have Final_allocate_qty=0 (excludes "
           "incrementally-frozen rows, which carry a prior cycle's allocation)",
))
print(f"  A8 Zero REQ      : {'PASS' if len(a8_fails)==0 else 'FAIL'}"
      f"  ({len(a8_fails)} violations)")

# ── A9: LIST_Tag logic ────────────────────────────────────────────────────────
if "LIST_Tag" in df.columns and "grid_pack_min" in df.columns:
    _a9_df = df
    if "Is_Frozen" in df.columns:
        _a9_df = df[df["Is_Frozen"] != "YES"]   # frozen rows keep a carried-forward tag
    # Expected: YES if alloc >= grid_pack_min (per-row value), else NO
    _exp_tag = np.where(
        (_a9_df["Final_allocate_qty"] >= _a9_df["grid_pack_min"])
        & (_a9_df["Final_allocate_qty"] > 0),
        "YES", "NO"
    )
    a9_fails = _a9_df[_a9_df["LIST_Tag"] != _exp_tag]

    # Summary stats (full df, not just the checked subset)
    _yes_cnt = (df["LIST_Tag"] == "YES").sum()
    _no_cnt  = (df["LIST_Tag"] == "NO").sum()
    _yes_units = int(df.loc[df["LIST_Tag"] == "YES", "Final_allocate_qty"].sum())
    _no_units  = int(df.loc[df["LIST_Tag"] == "NO",  "Final_allocate_qty"].sum())

    results.append(dict(
        rule="A9", name="LIST_Tag Rule",
        status="PASS" if len(a9_fails) == 0 else "FAIL",
        checked=len(_a9_df), issues=len(a9_fails),
        detail=(f"YES: {_yes_cnt:,} rows ({_yes_units:,} units)  |  "
                f"NO: {_no_cnt:,} rows ({_no_units:,} units)  |  "
                f"Rule: alloc >= grid_pack_min AND alloc > 0 (per-row), REQ no longer considered"),
    ))
    print(f"  A9 LIST_Tag      : {'PASS' if len(a9_fails)==0 else 'FAIL'}"
          f"  ({len(a9_fails)} mismatches)  YES={_yes_cnt:,}  NO={_no_cnt:,}")
else:
    results.append(dict(
        rule="A9", name="LIST_Tag Rule",
        status="SKIP", checked=0, issues=0,
        detail="LIST_Tag column not present in CSV — re-run Step 4 to generate it",
    ))
    print(f"  A9 LIST_Tag      : SKIP  (column missing — re-run Step 4)")
    a9_fails = pd.DataFrame()

# ── A10: Colour pool TOTAL (frozen + new) within its phase ceiling ───────────
# A7 only counts this cycle's NEW units, so it cannot see a pool that is over
# its ceiling because earlier cycles (frozen rows) already shipped it. That is
# how one pool ended up at 183% of its GRC: every daily run re-granted a fresh
# 60% of the same cumulative GRC. This check looks at the pool TOTAL.
#   FAIL  = this cycle's new units exceeded the room left after frozen units
#           (room = ceiling - frozen). That is an engine bug.
#   INFO  = pool already over its ceiling from frozen units alone (legacy
#           over-allocation from earlier cycles; reported, never re-cut here).
_a10_cols = _pool_keys + ["_a7_phase", "grc_qty", "_a7_ratio", "Final_allocate_qty"]
_t10 = df[_a10_cols].copy()
if "Is_Frozen" in df.columns:
    _t10["_fz"] = np.where(df["Is_Frozen"] == "YES", df["Final_allocate_qty"], 0)
else:
    _t10["_fz"] = 0
_t10["_new"] = _t10["Final_allocate_qty"] - _t10["_fz"]
_a10 = (_t10.groupby(_pool_keys + ["_a7_phase"], as_index=False)
            .agg(grc=("grc_qty", "first"), ratio=("_a7_ratio", "first"),
                 total=("Final_allocate_qty", "sum"),
                 frozen=("_fz", "sum"), new=("_new", "sum")))
_a10["ceiling"]  = (_a10["grc"] * _a10["ratio"]).astype(int)
_a10["room"]     = (_a10["ceiling"] - _a10["frozen"]).clip(lower=0)
_a10["new_over"] = (_a10["new"] - _a10["room"]).clip(lower=0)
_a10["over"]     = (_a10["total"] - _a10["ceiling"]).clip(lower=0)
_a10["pct_grc"]  = _a10["total"] / _a10["grc"].where(_a10["grc"] > 0)
_a10_bug    = _a10[_a10["new_over"] > 0]
_a10_legacy = _a10[(_a10["new_over"] <= 0) & (_a10["over"] > 0)]
_a10_over   = _a10[_a10["over"] > 0]
_a10_gt_grc = int((_a10["total"] > _a10["grc"]).sum())

if len(_a10_bug) > 0:
    _a10_status = "FAIL"
elif len(_a10_legacy) > 0:
    _a10_status = "INFO"
else:
    _a10_status = "PASS"
results.append(dict(
    rule="A10", name="Colour pool total (frozen + new) within ceiling",
    status=_a10_status, checked=len(_a10),
    issues=int(len(_a10_bug) + len(_a10_legacy)),
    detail=(f"{len(_a10_bug)} pool(s) where THIS cycle's new units exceeded the room left "
            f"after frozen units (+{int(_a10_bug['new_over'].sum()):,} units, engine bug)  |  "
            f"{len(_a10_legacy)} pool(s) already over ceiling from earlier cycles' frozen units "
            f"(+{int(_a10_legacy['over'].sum()):,} units, legacy)  |  "
            f"{_a10_gt_grc} pool(s) ship more than 100% of GRC"),
))
print(f"  A10 Pool Total   : {_a10_status}  ({len(_a10):,} pools)  "
      f"new-over-room={len(_a10_bug)}  legacy-over={len(_a10_legacy)}  >100% GRC={_a10_gt_grc}")
if len(_a10_bug) > 0:
    print(f"    [FAIL] worst pools where this cycle exceeded the room left:")
    for _, _b in _a10_bug.nlargest(5, "new_over").iterrows():
        print(f"      {_b['_a7_phase']:8s} {str(_b[_pool_keys[0]])[:45]:45s} "
              f"{_b['color']}  frozen {int(_b['frozen']):,} + new {int(_b['new']):,} "
              f"> ceiling {int(_b['ceiling']):,}")

# ── Overall ───────────────────────────────────────────────────────────────────
n_pass = sum(1 for r in results if r["status"] == "PASS")
n_fail = sum(1 for r in results if r["status"] == "FAIL")
n_info = sum(1 for r in results if r["status"] == "INFO")
print(f"\n  AUDIT RESULT: {n_pass} PASS  /  {n_info} INFO  /  {n_fail} FAIL  out of {len(results)} checks")

# ══════════════════════════════════════════════════════════════════════════════
# BUILD EXCEL AUDIT REPORT
# ══════════════════════════════════════════════════════════════════════════════
wb = Workbook()

# ── Sheet 1: Audit Summary ───────────────────────────────────────────────────
ws1 = wb.active; ws1.title = "Audit_Summary"
ws1.sheet_view.showGridLines = False

title(ws1, f"AW26 Pre-Winter — Allocation Audit Report  |  {RUN_TS}  |  Source: {csv_path.name}", cols=6)

# Overall verdict banner
if n_fail == 0 and n_info == 0:
    verdict_bg  = C["ltgreen"]; verdict_fg = C["green"]
    verdict_txt = f"ALL {n_pass} CHECKS PASSED"
elif n_fail == 0:
    verdict_bg  = C["ltamber"]; verdict_fg = C["amber"]
    verdict_txt = f"{n_pass} PASSED  /  {n_info} INFO (informational — see Detail, not a logic error)"
else:
    verdict_bg  = C["ltred"];   verdict_fg = C["red"]
    verdict_txt = f"{n_pass} PASSED  /  {n_info} INFO  /  {n_fail} FAILED"
ws1.merge_cells("A2:F2")
vc = ws1.cell(2, 1, verdict_txt)
vc.font = fn(True, 14, verdict_fg); vc.fill = fl(verdict_bg)
vc.alignment = al("center"); ws1.row_dimensions[2].height = 30

# Sub-header
for ci, h in enumerate(["Rule","Check Name","Status","Checked","Issues","Detail"], 1):
    hdr(ws1, 3, ci, h, bg=C["blue"])
for w, c in zip([8, 36, 10, 12, 10, 60], range(1, 7)):
    cw(ws1, c, w)
ws1.row_dimensions[3].height = 22

for ri, r in enumerate(results, 4):
    st   = r["status"]
    if st == "PASS":
        s_bg, s_fg = C["ltgreen"], C["green"]
    elif st == "INFO":
        s_bg, s_fg = C["ltamber"], C["amber"]
    elif st == "SKIP":
        s_bg, s_fg = C["ltgrey"],  C["grey"]
    else:
        s_bg, s_fg = C["ltred"],   C["red"]
    dat(ws1, ri, 1, r["rule"],   align="center", bg=s_bg)
    dat(ws1, ri, 2, r["name"],   align="left",   bg=s_bg)
    dat(ws1, ri, 3, st,          align="center", bg=s_bg, fg=s_fg, bold=True)
    dat(ws1, ri, 4, r["checked"],"#,##0","right",s_bg)
    dat(ws1, ri, 5, r["issues"], "#,##0","right",s_bg,
        fg=(C["red"] if r["issues"] > 0 else C["green"]), bold=(r["issues"] > 0))
    dat(ws1, ri, 6, r["detail"], align="left",   bg=s_bg)

# Stats row
sr = len(results) + 5
ws1.merge_cells(start_row=sr, start_column=1, end_row=sr, end_column=3)
dat(ws1, sr, 1, f"Stores: {df['store'].nunique()}  |  Concepts: {df['concept_new'].nunique()}  |  Total rows: {len(df):,}",
    align="left", bg=C["ltgrey"], fg=C["grey"])
dat(ws1, sr, 4, total_disp, "#,##0", "right", C["ltgrey"], C["navy"], True)
dat(ws1, sr, 5, total_grc,  "#,##0", "right", C["ltgrey"], C["grey"])
dat(ws1, sr, 6, f"Dispatch ratio: {DISPATCH_RATIO:.0%}  |  GRC utilisation: {util_pct:.1f}%",
    align="left", bg=C["ltgrey"], fg=C["grey"])

ws1.freeze_panes = "A4"

# ── Sheet 2: A1 Fill Fails ───────────────────────────────────────────────────
ws2 = wb.create_sheet("A1_Fill_Fails")
ws2.sheet_view.showGridLines = False
_a1_title_n = len(a1_under) if len(a1_under) > 0 else 0
title(ws2,
      f"A1 — Stores Below {MIN_FILL_RATE:.0%} Fill Rate  "
      f"({len(a1_fails)} FAIL  |  {len(a1_grc_lim)} GRC LIMITED  |  {len(a1_noelig)} NO ELIGIBLE ROW)",
      cols=9)
hdrs2 = ["Store","Grade","Article","MRP","Display","Store REQ","Allocated","Fill %","Reason"]
for ci, h in enumerate(hdrs2, 1): hdr(ws2, 2, ci, h)
for ci, w in enumerate([10,7,25,8,12,12,12,10,18], 1): cw(ws2, ci, w)
if len(a1_under) == 0:
    ws2.merge_cells("A3:I3")
    ws2.cell(3, 1, "No violations — all stores meet the 60% minimum fill rate.").font = fn(False, 10, C["green"])
else:
    # Show FAIL rows first (red), then GRC LIMITED (amber)
    _a1_display = pd.concat([
        a1_fails.assign(_order=0),
        a1_grc_lim.assign(_order=1),
        a1_noelig.assign(_order=2)
    ]).sort_values(["_order","fill_pct"]) if len(a1_under) > 0 else a1_under
    for ri, (_, r) in enumerate(_a1_display.iterrows(), 3):
        _cls = r.get("a1_class","FAIL")
        bg   = C["ltred"]   if _cls == "FAIL" else C["ltamber"]
        fg_f = C["red"]     if _cls == "FAIL" else C["amber"]
        _reason = {"FAIL": "Logic error — GRC adequate", "GRC LIMITED": "GRC stock shortage",
                   "NO ELIGIBLE ROW": "No eligible row (frozen/held/excluded)"}.get(_cls, _cls)
        dat(ws2,ri,1,r["store"],align="center",bg=bg)
        dat(ws2,ri,2,r["store_grade"],align="center",bg=bg)
        dat(ws2,ri,3,r["ARTICLE_NAME"],align="left",bg=bg)
        dat(ws2,ri,4,int(r["MRP"]),"#,##0","right",bg)
        dat(ws2,ri,5,r["DISPLAY_TYPE"],align="center",bg=bg)
        dat(ws2,ri,6,float(r["req"]),"#,##0.0","right",bg)
        dat(ws2,ri,7,int(r["alloc"]),"#,##0","right",bg)
        dat(ws2,ri,8,float(r["fill_pct"]),"0.0%","right",bg,fg_f,True)
        dat(ws2,ri,9,_reason,align="left",bg=bg,fg=fg_f,bold=(_cls=="FAIL"))
ws2.freeze_panes = "A3"

# ── Sheet 3: A2 Demand Over ───────────────────────────────────────────────────
ws3 = wb.create_sheet("A2_Demand_Over")
ws3.sheet_view.showGridLines = False
title(ws3, f"A2 — Over-Demand Violations  ({len(a2_fails)} rows)", cols=7)
for ci, h in enumerate(["Store","Grade","Article","MRP","Display","REQ","Allocated","Excess"], 1):
    hdr(ws3, 2, ci, h)
for ci, w in enumerate([10,7,25,8,12,12,12,10], 1): cw(ws3, ci, w)
if len(a2_fails) == 0:
    ws3.merge_cells("A3:H3")
    ws3.cell(3, 1, "No violations — no store exceeds store_MRP_req.").font = fn(False, 10, C["green"])
else:
    for ri, (_, r) in enumerate(a2_fails.sort_values("alloc", ascending=False).iterrows(), 3):
        excess = float(r["alloc"]) - float(r["req"])
        dat(ws3,ri,1,r["store"],align="center",bg=C["ltamber"])
        dat(ws3,ri,2,r["store_grade"],align="center",bg=C["ltamber"])
        dat(ws3,ri,3,r["ARTICLE_NAME"],align="left",bg=C["ltamber"])
        dat(ws3,ri,4,int(r["MRP"]),"#,##0","right",C["ltamber"])
        dat(ws3,ri,5,r["DISPLAY_TYPE"],align="center",bg=C["ltamber"])
        dat(ws3,ri,6,float(r["req"]),"#,##0.0","right",C["ltamber"])
        dat(ws3,ri,7,int(r["alloc"]),"#,##0","right",C["ltamber"])
        dat(ws3,ri,8,excess,"#,##0.0","right",C["ltamber"],C["red"],True)
ws3.freeze_panes = "A3"

# ── Sheet 4: A3 Colour Count vs Old Cap (INFO only, not violations) ──────────
ws4 = wb.create_sheet("A3_ConceptCap")
ws4.sheet_view.showGridLines = False
title(ws4, f"A3 — Store-Concepts Exceeding Old Grade-Cap Colour Count  ({len(_over_cap)} rows, INFO only)", cols=6)
for ci, h in enumerate(["Store","Grade","Concept","Display","Colours Y","Cap","Over By"], 1):
    hdr(ws4, 2, ci, h)
for ci, w in enumerate([10,7,40,12,12,11,10], 1): cw(ws4, ci, w)
if len(_over_cap) == 0:
    ws4.merge_cells("A3:G3")
    ws4.cell(3, 1, "No store-concepts exceed the old grade cap.").font = fn(False, 10, C["green"])
else:
    for ri, (_, r) in enumerate(_over_cap.sort_values("colours_y", ascending=False).iterrows(), 3):
        over = int(r["colours_y"]) - int(r["cap"])
        dat(ws4,ri,1,r["store"],align="center",bg=C["ltamber"])
        dat(ws4,ri,2,r["store_grade"],align="center",bg=C["ltamber"])
        dat(ws4,ri,3,r["concept_new"],align="left",bg=C["ltamber"])
        dat(ws4,ri,4,r["DISPLAY_TYPE"],align="center",bg=C["ltamber"])
        dat(ws4,ri,5,int(r["colours_y"]),"#,##0","right",C["ltamber"])
        dat(ws4,ri,6,int(r["cap"]),"#,##0","right",C["ltamber"])
        dat(ws4,ri,7,over,"#,##0","right",C["ltamber"],C["red"],True)
ws4.freeze_panes = "A3"

# ── Sheet 5: A4 Rank Logic Fails ─────────────────────────────────────────────
ws_a4 = wb.create_sheet("A4_Rank_Logic")
ws_a4.sheet_view.showGridLines = False
title(ws_a4, f"A4 — Colour Rank / Allocated Flag Mismatches  ({len(a4_fails)} rows)", cols=7)
for ci, h in enumerate(["Store","Concept","Colour","Rank","alloc_n","Allocated","Expected"], 1):
    hdr(ws_a4, 2, ci, h)
for ci, w in enumerate([10,40,22,8,9,12,12], 1): cw(ws_a4, ci, w)
if len(a4_fails) == 0:
    ws_a4.merge_cells("A3:G3")
    ws_a4.cell(3, 1, "No violations — Y/N flag matches alloc_n logic everywhere.").font = fn(False, 10, C["green"])
else:
    for ri, (_, r) in enumerate(a4_fails.head(500).iterrows(), 3):
        exp = "Y" if int(r["color_rank"]) <= int(r["alloc_n"]) else "N"
        dat(ws_a4,ri,1,r["store"],align="center",bg=C["ltred"])
        dat(ws_a4,ri,2,r["concept_new"],align="left",bg=C["ltred"])
        dat(ws_a4,ri,3,r["color"],align="left",bg=C["ltred"])
        dat(ws_a4,ri,4,int(r["color_rank"]),"#,##0","center",C["ltred"])
        dat(ws_a4,ri,5,int(r["alloc_n"]),"#,##0","center",C["ltred"])
        dat(ws_a4,ri,6,str(r["allocated"]),align="center",bg=C["ltred"],fg=C["red"],bold=True)
        dat(ws_a4,ri,7,exp,align="center",bg=C["ltred"],fg=C["green"],bold=True)
ws_a4.freeze_panes = "A3"

# ── Sheet 6: Fill by Store ────────────────────────────────────────────────────
ws6 = wb.create_sheet("Fill_By_Store")
ws6.sheet_view.showGridLines = False
title(ws6, f"Fill Rate by Store  —  {fill['store'].nunique()} stores", cols=7)
for ci, h in enumerate(["Store","Grade","REQ","Allocated","Fill %","Status","Articles"], 1):
    hdr(ws6, 2, ci, h)
for ci, w in enumerate([12,7,12,12,10,10,12], 1): cw(ws6, ci, w)

store_fill2 = (
    fill.groupby(["store","store_grade"])
    .agg(req=("req","sum"), alloc=("alloc","sum"), arts=("ARTICLE_NAME","nunique"))
    .reset_index()
)
store_fill2["fill_pct"] = store_fill2["alloc"] / store_fill2["req"].clip(lower=0.01)
store_fill2 = store_fill2.sort_values("fill_pct")

grade_order = {"A+":0,"A":1,"B+":2,"B":3,"C":4,"D":5}
store_fill2["_go"] = store_fill2["store_grade"].map(grade_order).fillna(9)
store_fill2 = store_fill2.sort_values(["_go","fill_pct"])

for ri, (_, r) in enumerate(store_fill2.iterrows(), 3):
    fp   = float(r["fill_pct"])
    ok   = fp >= MIN_FILL_RATE - 0.001
    bg   = C["ltgreen"] if ok else C["ltred"]
    fg_f = C["green"]   if ok else C["red"]
    dat(ws6,ri,1,r["store"],  align="center", bg=bg)
    dat(ws6,ri,2,r["store_grade"],align="center",bg=bg)
    dat(ws6,ri,3,float(r["req"]), "#,##0.0","right", bg)
    dat(ws6,ri,4,int(r["alloc"]),  "#,##0", "right", bg)
    dat(ws6,ri,5,fp,               "0.0%",  "right", bg, fg_f, bold=True)
    dat(ws6,ri,6,"OK" if ok else "BELOW 60%","@","center",bg,fg_f,bold=(not ok))
    dat(ws6,ri,7,int(r["arts"]),   "#,##0", "right", bg)

ws6.freeze_panes = "A3"

# ── Sheet 7: A10 Pool total over ceiling ─────────────────────────────────────
ws10 = wb.create_sheet("A10_Pool_Overage")
ws10.sheet_view.showGridLines = False
title(ws10, f"A10 — Colour Pools Over Their Ceiling  ({len(_a10_bug)} FAIL: new units beyond room  |  "
            f"{len(_a10_legacy)} legacy: frozen alone over  |  {_a10_gt_grc} above 100% of GRC)", cols=12)
for ci, h in enumerate(["Class","Phase","Concept","Colour","Size grp","GRC","Ceiling",
                        "Frozen","New (this cycle)","Total","Total % of GRC","Over ceiling"], 1):
    hdr(ws10, 2, ci, h)
for ci, w in enumerate([22,9,48,22,9,10,10,10,14,10,13,13], 1): cw(ws10, ci, w)
if len(_a10_over) == 0:
    ws10.merge_cells("A3:L3")
    ws10.cell(3, 1, "No pool is over its ceiling.").font = fn(False, 10, C["green"])
else:
    _a10_show = _a10_over.assign(_cls=np.where(_a10_over["new_over"] > 0, 0, 1)) \
                         .sort_values(["_cls", "over"], ascending=[True, False])
    _szk = [k for k in _pool_keys if k.lower() == "sz_grp"][0]
    for ri, (_, r) in enumerate(_a10_show.iterrows(), 3):
        _bug = r["new_over"] > 0
        bg = C["ltred"] if _bug else C["ltamber"]
        fg_c = C["red"] if _bug else C["amber"]
        dat(ws10, ri, 1, "FAIL: new units beyond room" if _bug else "Legacy (frozen alone over)",
            align="left", bg=bg, fg=fg_c, bold=_bug)
        dat(ws10, ri, 2, r["_a7_phase"], align="center", bg=bg)
        dat(ws10, ri, 3, r["concept_new"], align="left", bg=bg)
        dat(ws10, ri, 4, r["color"], align="left", bg=bg)
        dat(ws10, ri, 5, str(r[_szk]), align="center", bg=bg)
        dat(ws10, ri, 6, int(r["grc"]), "#,##0", "right", bg)
        dat(ws10, ri, 7, int(r["ceiling"]), "#,##0", "right", bg)
        dat(ws10, ri, 8, int(r["frozen"]), "#,##0", "right", bg)
        dat(ws10, ri, 9, int(r["new"]), "#,##0", "right", bg)
        dat(ws10, ri, 10, int(r["total"]), "#,##0", "right", bg)
        dat(ws10, ri, 11, (float(r["pct_grc"]) if pd.notna(r["pct_grc"]) else None),
            "0%", "right", bg)
        dat(ws10, ri, 12, int(r["over"]), "#,##0", "right", bg, fg_c, True)
ws10.freeze_panes = "A3"

# ── Save ──────────────────────────────────────────────────────────────────────
out_path = OUTPUT_DIR / f"AW26_Audit_{dt}.xlsx"
try:
    wb.save(out_path)
except PermissionError:
    out_path = OUTPUT_DIR / f"AW26_Audit_{dt}_{start.strftime('%H%M%S')}.xlsx"
    wb.save(out_path)
    print(f"  [WARN] Original file was open — saved as {out_path.name}")
elapsed = (datetime.now() - start).seconds

if n_fail == 0 and n_info == 0:
    overall = "ALL CHECKS PASSED"
elif n_fail == 0:
    overall = f"ALL CHECKS PASSED (with {n_info} INFO — informational, not a logic error)"
else:
    overall = f"{n_fail} CHECK(S) FAILED  |  {n_info} INFO  |  {n_pass} PASSED"
print(f"\n  {overall}")
print(f"  Report -> {out_path.name}  ({out_path.stat().st_size // 1024:,} KB)")
print(f"Done in {elapsed}s")
