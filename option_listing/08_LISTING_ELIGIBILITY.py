"""
08_LISTING_ELIGIBILITY.py
--------------------------
Reads SellThrough output → decides which DESC2 (colour) should be
LISTED for each Store × Department combination.

Decision rules (configurable below):
  NEW       — no prior history → LIST = Y  (give it a chance)
  HIGH      — ST% >= 60%      → LIST = Y
  MEDIUM    — ST% 30–60%      → LIST = CONDITIONAL (depends on grade)
  LOW       — ST% < 30%       → LIST = N
  DEAD      — SL_Q=0, STK>0   → LIST = N  (stock sitting, no movement)

Output:
  OUTPUT/Listing_Eligibility_YYYYMMDD.xlsx  — analysis workbook
  OUTPUT/Listing_Eligibility_YYYYMMDD.csv   — feed into engine (Step 04)

Run standalone:
  python 08_LISTING_ELIGIBILITY.py
  python 08_LISTING_ELIGIBILITY.py --st-file OUTPUT/SellThrough_20260624.csv
"""

import sys as _sys
if _sys.platform == "win32":
    _sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    _sys.stderr.reconfigure(encoding="utf-8", errors="replace")


import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from pipeline_config import OUTPUT_DIR, ST_HIGH, ST_MEDIUM, MIN_MONTHS_HISTORY
from colour_family_map import get_colour_family

# ── Thresholds (edit here) ────────────────────────────────────────────────────
# ST_HIGH / ST_MEDIUM / MIN_MONTHS_HISTORY come from pipeline_config (Parameters page).
ST_LOW    = 0.0    # < 30%  → LOW   → do not list

# Minimum months of history to trust the ST% (shorter = treat as NEW)

start = datetime.now()
dt    = start.strftime("%Y%m%d")

print("=" * 65)
print("  Listing Eligibility Analysis")
print(f"  Started : {start:%Y-%m-%d %H:%M:%S}")
print(f"  Thresholds: HIGH>={ST_HIGH:.0%}  MED>={ST_MEDIUM:.0%}  LOW<{ST_MEDIUM:.0%}")
print("=" * 65)

# ── Find latest SellThrough CSV ───────────────────────────────────────────────
args = sys.argv[1:]
st_file = None
i = 0
while i < len(args):
    if args[i] == "--st-file" and i+1 < len(args):
        st_file = Path(args[i+1]); i += 2
    else:
        i += 1

if st_file is None:
    # Prefer CSV (full month-level rows); fall back to xlsx Detail sheet
    candidates = sorted(OUTPUT_DIR.glob("SellThrough_*.csv"), reverse=True)
    if not candidates:
        candidates = sorted(OUTPUT_DIR.glob("SellThrough_*.xlsx"), reverse=True)
    if not candidates:
        print("No SellThrough file found in OUTPUT/. Run Step 7 first.")
        sys.exit(1)
    st_file = candidates[0]

print(f"\nReading: {st_file.name} …", end=" ", flush=True)
if st_file.suffix == ".xlsx":
    df = pd.read_excel(st_file, sheet_name="Detail")
else:
    df = pd.read_csv(st_file, low_memory=False)
print(f"{len(df):,} rows\n")

# ── Normalise columns ─────────────────────────────────────────────────────────
df.columns = df.columns.str.upper()
for col in ["SL_Q","OPN_Q","CLOS_STK_Q","SL_V","AVAIL_Q","SELL_THROUGH"]:
    if col in df.columns:
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0)

# ── Add colour family ─────────────────────────────────────────────────────────
df["COLOUR_FAMILY"] = df["DESC2"].apply(get_colour_family)

# ── Aggregate to Store × Dept × DESC2 (across all months) ────────────────────
grp = df.groupby(["SITECODE","STORE_NAME","DEPARTMENT","DESC2","COLOUR_FAMILY"]).agg(
    MONTHS_ACTIVE = ("MONTH_LABEL", "nunique"),
    TOTAL_SL_Q    = ("SL_Q",        "sum"),
    TOTAL_SL_V    = ("SL_V",        "sum"),
    TOTAL_OPN_Q   = ("OPN_Q",       "sum"),
    TOTAL_CLOS_Q  = ("CLOS_STK_Q",  "sum"),
    TOTAL_AVAIL_Q = ("AVAIL_Q",     "sum"),
    AVG_ST        = ("SELL_THROUGH","mean"),
    MAX_ST        = ("SELL_THROUGH","max"),
).reset_index()

# ── Listing Decision ──────────────────────────────────────────────────────────
def listing_decision(row):
    sl    = row["TOTAL_SL_Q"]
    avail = row["TOTAL_AVAIL_Q"]
    st    = row["AVG_ST"]
    mths  = row["MONTHS_ACTIVE"]

    if mths < MIN_MONTHS_HISTORY or avail == 0:
        return "Y", "NEW", "No prior history — list by default"
    if sl == 0 and avail > 0:
        return "N", "DEAD", f"Zero sales, {int(avail)} units available"
    if st >= ST_HIGH:
        return "Y", "HIGH", f"ST {st:.0%} ≥ {ST_HIGH:.0%}"
    if st >= ST_MEDIUM:
        return "CONDITIONAL", "MEDIUM", f"ST {st:.0%} — list for A+/A grade stores"
    return "N", "LOW", f"ST {st:.0%} < {ST_MEDIUM:.0%}"

results = grp.apply(lambda r: pd.Series(listing_decision(r),
    index=["LIST","ST_BAND","REASON"]), axis=1)
grp = pd.concat([grp, results], axis=1)

# ── Compute store-level & company-level metrics ───────────────────────────────
co_total   = grp["TOTAL_SL_Q"].sum()
store_tot  = grp.groupby("SITECODE")["TOTAL_SL_Q"].transform("sum")
dept_co    = grp.groupby("DEPARTMENT")["TOTAL_SL_Q"].transform("sum")

grp["CONTRIB_STORE"] = grp.apply(
    lambda r: r["TOTAL_SL_Q"]/store_tot[r.name] if store_tot[r.name]>0 else 0, axis=1)
grp["CONTRIB_CO"]    = grp["TOTAL_SL_Q"] / co_total if co_total > 0 else 0
grp["CONTRIB_DEPT"]  = grp.apply(
    lambda r: r["TOTAL_SL_Q"]/dept_co[r.name] if dept_co[r.name]>0 else 0, axis=1)

# ── Save CSV for engine ───────────────────────────────────────────────────────
csv_path = OUTPUT_DIR / f"Listing_Eligibility_{dt}.csv"
engine_cols = ["SITECODE","STORE_NAME","DEPARTMENT","DESC2","COLOUR_FAMILY",
               "LIST","ST_BAND","AVG_ST","TOTAL_SL_Q","REASON"]
grp[engine_cols].to_csv(csv_path, index=False)
print(f"Engine CSV saved → {csv_path.name}")

# ── Build Excel ───────────────────────────────────────────────────────────────
def style_ws(ws, df_out, pct_cols=None, freeze="B2", list_col=None):
    hdr_fill = PatternFill("solid", fgColor="1F3864")
    hdr_font = Font(name="Arial", bold=True, color="FFFFFF", size=10)
    thin = Side(style="thin", color="CCCCCC")
    bdr  = Border(left=thin, right=thin, top=thin, bottom=thin)

    # colours for LIST column
    band_fill = {
        "Y":           PatternFill("solid", fgColor="C6EFCE"),  # green
        "N":           PatternFill("solid", fgColor="FFC7CE"),  # red
        "CONDITIONAL": PatternFill("solid", fgColor="FFEB9C"),  # yellow
        "HIGH":        PatternFill("solid", fgColor="C6EFCE"),
        "MEDIUM":      PatternFill("solid", fgColor="FFEB9C"),
        "LOW":         PatternFill("solid", fgColor="FFC7CE"),
        "DEAD":        PatternFill("solid", fgColor="D9D9D9"),
        "NEW":         PatternFill("solid", fgColor="DDEBF7"),
    }

    for cell in ws[1]:
        cell.fill = hdr_fill
        cell.font = hdr_font
        cell.alignment = Alignment(horizontal="center", wrap_text=True)

    col_names = [c.value for c in ws[1]]
    list_idx  = col_names.index(list_col)+1  if list_col  and list_col  in col_names else None
    band_idx  = col_names.index("ST_BAND")+1 if "ST_BAND" in col_names else None

    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.border = bdr
            cell.font   = Font(name="Arial", size=9)
            col_name    = col_names[cell.column-1] if cell.column-1 < len(col_names) else ""
            if pct_cols and col_name in pct_cols:
                cell.number_format = "0.0%"
            elif isinstance(cell.value, (int, float)):
                cell.number_format = "#,##0" if col_name in (
                    "TOTAL_SL_Q","TOTAL_SL_V","TOTAL_OPN_Q","TOTAL_CLOS_Q","TOTAL_AVAIL_Q"
                ) else "#,##0.00"
        # colour LIST cell
        if list_idx:
            lc = row[list_idx-1]
            if lc.value in band_fill:
                lc.fill = band_fill[lc.value]
                lc.font = Font(name="Arial", bold=True, size=9)
        if band_idx:
            bc = row[band_idx-1]
            if bc.value in band_fill:
                bc.fill = band_fill[bc.value]

    for col_idx, name in enumerate(col_names, 1):
        ws.column_dimensions[get_column_letter(col_idx)].width = min(
            max(len(str(name))+2, 8), 32)

    if freeze:
        ws.freeze_panes = freeze

xlsx_path = OUTPUT_DIR / f"Listing_Eligibility_{dt}.xlsx"

# Sheet 1: Full listing decision
detail_cols = ["SITECODE","STORE_NAME","DEPARTMENT","DESC2","COLOUR_FAMILY",
               "MONTHS_ACTIVE","TOTAL_SL_Q","TOTAL_SL_V","TOTAL_OPN_Q",
               "TOTAL_CLOS_Q","AVG_ST","MAX_ST","LIST","ST_BAND","REASON",
               "CONTRIB_STORE","CONTRIB_CO","CONTRIB_DEPT"]
detail = grp[detail_cols].sort_values(["DEPARTMENT","SITECODE","DESC2"])

# Sheet 2: Summary — Dept × Colour Family × LIST count
summary = grp.groupby(["DEPARTMENT","COLOUR_FAMILY","LIST"]).agg(
    STORES   =("SITECODE","nunique"),
    ARTICLES =("DESC2",   "nunique"),
    TOTAL_SL_Q=("TOTAL_SL_Q","sum"),
    AVG_ST   =("AVG_ST",  "mean"),
).reset_index()

# Sheet 3: Colour family performance (company level)
family_perf = grp.groupby("COLOUR_FAMILY").agg(
    DEPARTMENTS =("DEPARTMENT", "nunique"),
    ARTICLES    =("DESC2",      "nunique"),
    STORES      =("SITECODE",   "nunique"),
    TOTAL_SL_Q  =("TOTAL_SL_Q","sum"),
    TOTAL_SL_V  =("TOTAL_SL_V","sum"),
    AVG_ST      =("AVG_ST",    "mean"),
    LIST_Y      =("LIST",      lambda x: (x=="Y").sum()),
    LIST_N      =("LIST",      lambda x: (x=="N").sum()),
    LIST_COND   =("LIST",      lambda x: (x=="CONDITIONAL").sum()),
).reset_index().sort_values("TOTAL_SL_Q", ascending=False)
family_perf["LIST_RATE"] = family_perf["LIST_Y"] / (
    family_perf["LIST_Y"]+family_perf["LIST_N"]+family_perf["LIST_COND"]).clip(lower=1)

# Sheet 4: Store × Dept listing matrix (Y/N pivot)
store_dept = grp.pivot_table(
    index=["SITECODE","STORE_NAME"],
    columns="DEPARTMENT",
    values="LIST",
    aggfunc=lambda x: "Y" if (x=="Y").any() else ("COND" if (x=="CONDITIONAL").any() else "N")
).reset_index()

print("Writing Excel …", end=" ", flush=True)
with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
    detail.to_excel(    writer, sheet_name="Listing_Detail",    index=False)
    summary.to_excel(   writer, sheet_name="Dept_Family_Summary",index=False)
    family_perf.to_excel(writer, sheet_name="Colour_Family_Perf",index=False)
    store_dept.to_excel( writer, sheet_name="Store_Dept_Matrix", index=False)

wb = load_workbook(xlsx_path)
pct = {"AVG_ST","MAX_ST","CONTRIB_STORE","CONTRIB_CO","CONTRIB_DEPT","LIST_RATE"}
style_ws(wb["Listing_Detail"],     detail,       pct,  "D2", list_col="LIST")
style_ws(wb["Dept_Family_Summary"],summary,      {"AVG_ST"}, "C2")
style_ws(wb["Colour_Family_Perf"], family_perf,  {"AVG_ST","LIST_RATE"}, "B2")
style_ws(wb["Store_Dept_Matrix"],  store_dept,   set(), "C2")
wb.save(xlsx_path)
print("OK\n")

# ── Summary ───────────────────────────────────────────────────────────────────
elapsed = datetime.now() - start
total   = len(grp)
list_y  = (grp["LIST"]=="Y").sum()
list_n  = (grp["LIST"]=="N").sum()
list_c  = (grp["LIST"]=="CONDITIONAL").sum()

print("=" * 65)
print(f"  Store×Dept×DESC2 combinations : {total:,}")
print(f"  LIST = Y           : {list_y:,}  ({list_y/total:.0%})")
print(f"  LIST = CONDITIONAL : {list_c:,}  ({list_c/total:.0%})")
print(f"  LIST = N           : {list_n:,}  ({list_n/total:.0%})")
print(f"  Colour families    : {grp['COLOUR_FAMILY'].nunique()}")
print(f"  Engine CSV         : {csv_path.name}")
print(f"  Analysis Excel     : {xlsx_path.name}")
print(f"  Done in            : {elapsed.seconds}s")
print("=" * 65)
print()
print("  Next: Run Step 04 (Colour Distribution) — it will read")
print(f"  {csv_path.name} to pre-filter eligible colours per store.")
