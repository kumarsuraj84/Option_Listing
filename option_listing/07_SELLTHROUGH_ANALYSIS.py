"""
07_SELLTHROUGH_ANALYSIS.py
--------------------------
Month-wise Store x Department x DESC2 Sell-Through & Contribution Report.

Metrics:
  SL_Q          — units sold
  CLOS_STK_Q    — closing stock (units on hand)
  OPN_Q         — opening stock
  SELL_THROUGH  — SL_Q / (OPN_Q + SL_Q)  [% of total available that was sold]
  CONTRIB_STORE — store-dept-desc2 SL_Q / store total SL_Q  (store share)
  CONTRIB_CO    — store-dept-desc2 SL_Q / company total SL_Q (company share)

Date window (IMPORTANT):
  ATTRIBUTE1='PREWINTER' is reused every season, so without a date filter
  this query pulls ALL history ever recorded (multiple years). This script
  restricts to a rolling window — default TRAILING 12 MONTHS (true "last
  year" sell-through, per business rule) — override with --months N or
  --from-date / --to-date.

Output: OUTPUT/SellThrough_YYYYMMDD.xlsx
"""

import sys as _sys
if _sys.platform == "win32":
    _sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    _sys.stderr.reconfigure(encoding="utf-8", errors="replace")


import sys
from datetime import datetime, timedelta
from pathlib import Path

import oracle_conn as cx
import ol_queries as oq
import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

HERE    = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from pipeline_config import ORACLE_USER, ORACLE_PASS, ORACLE_DSN, OUTPUT_DIR, require_oracle_credentials, SELLTHROUGH_MONTHS

# ── CLI args ──────────────────────────────────────────────────────────────────
import json as _json

args          = sys.argv[1:]
attr1_filter  = "PREWINTER"   # default; override with --attr1 XXXX
season_filter = None           # optional --season AW26
months_back   = SELLTHROUGH_MONTHS   # default from Parameters (12)
from_date_arg = None           # optional --from-date YYYY-MM-DD
to_date_arg   = None           # optional --to-date   YYYY-MM-DD
new_department = False         # --new-department flag
dept_rows      = []            # --dept-rows JSON list

i = 0
while i < len(args):
    if   args[i] == "--attr1"          and i+1 < len(args): attr1_filter  = args[i+1]; i += 2
    elif args[i] == "--season"         and i+1 < len(args): season_filter = args[i+1]; i += 2
    elif args[i] == "--months"         and i+1 < len(args): months_back   = int(args[i+1]); i += 2
    elif args[i] == "--from-date"      and i+1 < len(args): from_date_arg = args[i+1]; i += 2
    elif args[i] == "--to-date"        and i+1 < len(args): to_date_arg   = args[i+1]; i += 2
    elif args[i] == "--new-department":                      new_department = True; i += 1
    elif args[i] == "--dept-rows"      and i+1 < len(args):
        try:    dept_rows = _json.loads(args[i+1])
        except: dept_rows = []
        i += 2
    else: i += 1

start = datetime.now()
dt    = start.strftime("%Y%m%d")

# ── Resolve date window ────────────────────────────────────────────────────────
if from_date_arg and to_date_arg:
    _window_from = from_date_arg
    _window_to   = to_date_arg
    _window_label = f"{_window_from} to {_window_to}  [explicit --from-date/--to-date]"
else:
    _window_to_dt   = start - timedelta(days=1)
    _window_from_dt = _window_to_dt - timedelta(days=months_back * 30)
    _window_from = _window_from_dt.strftime("%Y-%m-%d")
    _window_to   = _window_to_dt.strftime("%Y-%m-%d")
    _window_label = f"{_window_from} to {_window_to}  [trailing {months_back} months]"

print("=" * 65)
print("  Sell-Through Analysis")
print(f"  Started  : {start:%Y-%m-%d %H:%M:%S}")
print(f"  Filter   : ATTRIBUTE1 = '{attr1_filter}'" +
      (f"  |  SEASON = '{season_filter}'" if season_filter else ""))
print(f"  Window   : {_window_label}")
if new_department and dept_rows:
    print(f"  New Dept : {len(dept_rows)} article(s) — LY sell-through forced = 0")
    for r in dept_rows:
        print(f"             {r.get('department','')} | {r.get('display_type','')} | {r.get('article_name','')}")
print("=" * 65)

# ── Connect ───────────────────────────────────────────────────────────────────
require_oracle_credentials()
print("\nConnecting …", end=" ", flush=True)
try:
    conn = cx.connect(user=ORACLE_USER, password=ORACLE_PASS, dsn=ORACLE_DSN)
    print("OK\n")
except Exception as e:
    print(f"FAILED\n  {e}")
    sys.exit(1)

# ── Build season filter ───────────────────────────────────────────────────────
season_clause = ""
if season_filter:
    season_clause = f"AND SUBSTR(C.INVITEM_UDFSTRING03,1,4) = '{season_filter}'"

# ── Query ─────────────────────────────────────────────────────────────────────
SQL = oq.render("sellthrough", _window_from=_window_from, _window_to=_window_to,
                attr1_filter=attr1_filter, season_clause=season_clause)

print("Fetching data from Oracle …", end=" ", flush=True)
try:
    cur = conn.cursor()
    cur.arraysize = 5000
    cur.execute(SQL)
    rows = cur.fetchall()
    cols = [c[0].upper() for c in cur.description]
    cur.close()
    df = pd.DataFrame(rows, columns=cols)
    print(f"{len(df):,} rows\n")
except Exception as e:
    print(f"FAILED\n  {e}")
    conn.close()
    sys.exit(1)

conn.close()

if df.empty:
    print("No data returned. Check ATTRIBUTE1 filter and season.")
    sys.exit(0)

# ── Inject zero-rows for New Department articles ──────────────────────────────
# These articles have no LY history → SELL_THROUGH = 0 by design.
# Adding explicit zero-rows ensures Step 08 sees them in the CSV.
if new_department and dept_rows:
    _current_month = start.replace(day=1)
    _zero_rows = []
    for r in dept_rows:
        dept = r.get("department", "").strip()
        disp = r.get("display_type", "").strip()
        art  = r.get("article_name", "").strip()
        if not dept:
            continue
        # Remove any existing rows for this dept/article so history doesn't bleed in
        mask = df["DEPARTMENT"].str.upper() == dept.upper()
        if disp:
            mask &= df["DISP_TYPE"].str.upper() == disp.upper()
        if art:
            mask &= df["DESC2"].str.upper().str.contains(art.upper(), na=False)
        removed = int(mask.sum())
        if removed:
            df = df[~mask].copy()
            print(f"  [NEW DEPT] Removed {removed} history rows: {dept} / {disp} / {art}")
        # Add synthetic zero row (company-level, no store breakdown needed)
        _zero_rows.append({
            "SITECODE": "CO_TOTAL", "STORE_NAME": "COMPANY",
            "DESC2": art or dept, "ATTRIBUTE1": attr1_filter,
            "DIVISION": "", "SECTION": "", "DISP_TYPE": disp, "DEPARTMENT": dept,
            "MONTH_DT": _current_month,
            "SL_Q": 0, "SL_V": 0, "OPN_Q": 0, "CLOS_STK_Q": 0,
        })
    if _zero_rows:
        df = pd.concat([df, pd.DataFrame(_zero_rows)], ignore_index=True)
        print(f"  [NEW DEPT] Added {len(_zero_rows)} zero-row(s) for new articles\n")

# ── Clean & type-cast ─────────────────────────────────────────────────────────
df["MONTH_DT"]    = pd.to_datetime(df["MONTH_DT"], errors="coerce")
df["MONTH_LABEL"] = df["MONTH_DT"].dt.strftime("%b-%Y").str.upper()
df["SL_Q"]        = pd.to_numeric(df["SL_Q"],       errors="coerce").fillna(0)
df["SL_V"]        = pd.to_numeric(df["SL_V"],       errors="coerce").fillna(0)
df["OPN_Q"]       = pd.to_numeric(df["OPN_Q"],      errors="coerce").fillna(0)
df["CLOS_STK_Q"]  = pd.to_numeric(df["CLOS_STK_Q"], errors="coerce").fillna(0)

# ── Metrics ───────────────────────────────────────────────────────────────────
# Available stock = Opening + any receipts proxy. Simplest defensible:
#   Sell-Through = SL_Q / (OPN_Q + SL_Q)   [% of total available that was sold]
df["AVAIL_Q"]      = df["OPN_Q"] + df["SL_Q"]
df["SELL_THROUGH"] = df.apply(
    lambda r: r["SL_Q"] / r["AVAIL_Q"] if r["AVAIL_Q"] > 0 else 0, axis=1)

# Company-level total SL_Q per month (denominator for company contribution)
co_total = df.groupby("MONTH_LABEL")["SL_Q"].transform("sum")
df["CONTRIB_CO"] = df.apply(
    lambda r: r["SL_Q"] / co_total[r.name] if co_total[r.name] > 0 else 0, axis=1)

# Store-level total SL_Q per month (denominator for store contribution)
store_total = df.groupby(["SITECODE", "MONTH_LABEL"])["SL_Q"].transform("sum")
df["CONTRIB_STORE"] = df.apply(
    lambda r: r["SL_Q"] / store_total[r.name] if store_total[r.name] > 0 else 0, axis=1)

# ── Summary tables ────────────────────────────────────────────────────────────

# Sheet 1: Full detail
detail = df[[
    "MONTH_LABEL", "SITECODE", "STORE_NAME", "DIVISION", "SECTION",
    "DEPARTMENT", "DESC2", "DISP_TYPE", "ATTRIBUTE1",
    "OPN_Q", "SL_Q", "SL_V", "CLOS_STK_Q",
    "AVAIL_Q", "SELL_THROUGH", "CONTRIB_STORE", "CONTRIB_CO"
]].sort_values(["MONTH_LABEL", "SITECODE", "DEPARTMENT", "DESC2"])

# Sheet 2: Month x Store x Department pivot (SL_Q)
dept_pivot = df.pivot_table(
    index=["SITECODE", "STORE_NAME", "DEPARTMENT"],
    columns="MONTH_LABEL",
    values="SL_Q",
    aggfunc="sum",
    fill_value=0
).reset_index()
dept_pivot["TOTAL_SL_Q"] = dept_pivot.select_dtypes("number").sum(axis=1)

# Sheet 3: Month x Department summary (company level)
co_dept = df.groupby(["MONTH_LABEL", "DEPARTMENT"]).agg(
    SL_Q      =("SL_Q",      "sum"),
    SL_V      =("SL_V",      "sum"),
    OPN_Q     =("OPN_Q",     "sum"),
    CLOS_STK_Q=("CLOS_STK_Q","sum"),
    STORES    =("SITECODE",  "nunique"),
).reset_index()
co_dept["SELL_THROUGH"] = co_dept.apply(
    lambda r: r["SL_Q"]/(r["OPN_Q"]+r["SL_Q"]) if (r["OPN_Q"]+r["SL_Q"])>0 else 0, axis=1)
co_dept_pivot = co_dept.pivot_table(
    index="DEPARTMENT", columns="MONTH_LABEL",
    values="SL_Q", aggfunc="sum", fill_value=0
).reset_index()
co_dept_pivot["TOTAL"] = co_dept_pivot.select_dtypes("number").sum(axis=1)

# Sheet 4: Sell-through by Dept x Month (company)
st_pivot = co_dept.pivot_table(
    index="DEPARTMENT", columns="MONTH_LABEL",
    values="SELL_THROUGH", aggfunc="mean", fill_value=0
).reset_index()

# ── Save full detail as CSV (no row-limit) for Step 08 ───────────────────────
csv_path = OUTPUT_DIR / f"SellThrough_{dt}.csv"
detail.to_csv(csv_path, index=False)
print(f"Full detail CSV saved → {csv_path.name}  ({len(detail):,} rows)\n")

# ── Aggregate detail to Store×Dept×DESC2 (across all months) for Excel ───────
detail_agg = detail.groupby(
    ["SITECODE","STORE_NAME","DIVISION","SECTION","DEPARTMENT","DESC2","DISP_TYPE","ATTRIBUTE1"],
    as_index=False
).agg(
    MONTHS_ACTIVE =("MONTH_LABEL","nunique"),
    TOTAL_OPN_Q   =("OPN_Q",      "sum"),
    TOTAL_SL_Q    =("SL_Q",       "sum"),
    TOTAL_SL_V    =("SL_V",       "sum"),
    TOTAL_CLOS_STK=("CLOS_STK_Q", "sum"),
    TOTAL_AVAIL_Q =("AVAIL_Q",    "sum"),
    AVG_ST        =("SELL_THROUGH","mean"),
    AVG_CONTRIB_ST=("CONTRIB_STORE","mean"),
    AVG_CONTRIB_CO=("CONTRIB_CO",  "mean"),
).sort_values(["DEPARTMENT","SITECODE","DESC2"])
print(f"Excel Detail sheet: {len(detail_agg):,} rows (aggregated across months)\n")

# ── Write Excel ───────────────────────────────────────────────────────────────
out_path = OUTPUT_DIR / f"SellThrough_{dt}.xlsx"

def write_sheet(writer, df_out, sheet_name, pct_cols=None, freeze="B2"):
    df_out.to_excel(writer, sheet_name=sheet_name, index=False)
    ws = writer.sheets[sheet_name]
    # Header style
    hdr_fill = PatternFill("solid", fgColor="1F3864")
    hdr_font = Font(name="Arial", bold=True, color="FFFFFF", size=10)
    thin = Side(style="thin", color="CCCCCC")
    bdr  = Border(left=thin, right=thin, top=thin, bottom=thin)
    for cell in ws[1]:
        cell.fill = hdr_fill
        cell.font = hdr_font
        cell.alignment = Alignment(horizontal="center", wrap_text=True)
    # Column widths & number formats
    for col_idx, col_name in enumerate(df_out.columns, 1):
        col_letter = get_column_letter(col_idx)
        max_len = max(len(str(col_name)), 8)
        ws.column_dimensions[col_letter].width = min(max_len + 2, 30)
        for row in ws.iter_rows(min_row=2, min_col=col_idx, max_col=col_idx):
            for cell in row:
                cell.border = bdr
                cell.font   = Font(name="Arial", size=9)
                if pct_cols and col_name in pct_cols:
                    cell.number_format = "0.0%"
                elif isinstance(cell.value, float):
                    cell.number_format = "#,##0.0"
                elif isinstance(cell.value, int):
                    cell.number_format = "#,##0"
    if freeze:
        ws.freeze_panes = freeze

pct_agg = {"AVG_ST","AVG_CONTRIB_ST","AVG_CONTRIB_CO"}
print("Writing Excel …", end=" ", flush=True)
with pd.ExcelWriter(out_path, engine="openpyxl") as writer:
    write_sheet(writer, detail_agg,   "Detail",          pct_agg,  freeze="C2")
    write_sheet(writer, dept_pivot,   "Store_Dept_Pivot", set(),   freeze="C2")
    write_sheet(writer, co_dept_pivot,"Co_Dept_Monthly",  set(),   freeze="B2")
    write_sheet(writer, st_pivot,     "SellThru_Dept",    None,    freeze="B2")

# Apply % format to SellThru sheet manually
wb = load_workbook(out_path)
ws = wb["SellThru_Dept"]
for row in ws.iter_rows(min_row=2, min_col=2):
    for cell in row:
        if cell.value is not None:
            cell.number_format = "0.0%"
wb.save(out_path)

print(f"OK\n")
elapsed = datetime.now() - start
print("=" * 65)
print(f"  Rows processed : {len(df):,}")
print(f"  Months found   : {df['MONTH_LABEL'].nunique()}")
print(f"  Stores         : {df['SITECODE'].nunique()}")
print(f"  Departments    : {df['DEPARTMENT'].nunique()}")
print(f"  Articles (DESC2): {df['DESC2'].nunique()}")
print(f"  Output         : {out_path.name}")
print(f"  Done in        : {elapsed.seconds}s")
print("=" * 65)
