"""
00_DOWNLOAD_ALL.py
══════════════════════════════════════════════════════════════════
Single Oracle session — GRC + REQ + SALE in one connection, serial order.
Run this ONCE per day before any processing script.

Sunday rule: warehouse is closed on Sunday, so if yesterday was
Sunday the GRC date automatically shifts to Saturday (last working day).

Usage:
  python 00_DOWNLOAD_ALL.py              <- GRC/SALE for last working day (auto)
  python 00_DOWNLOAD_ALL.py --days 2     <- GRC/SALE for last 2 working days
  python 00_DOWNLOAD_ALL.py --days 7     <- GRC/SALE for last 7 days
  python 00_DOWNLOAD_ALL.py --date 20260613  <- GRC/SALE for a specific date

Outputs (same folder as this script):
  GRC_RAW_{YYYYMMDD}.csv
  REQ_RAW_{YYYYMMDD}.csv
  SALE_RAW_{YYYYMMDD}.csv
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

from pipeline_config import OUTPUT_DIR, ORACLE_USER, ORACLE_PASS, ORACLE_DSN, require_oracle_credentials

# ── Config ────────────────────────────────────────────────────────────────────
OUT_DIR = OUTPUT_DIR
CHUNK   = 50_000

# ── Sunday rule — resolve last working day ────────────────────────────────────
def last_working_day(ref: datetime) -> datetime:
    """
    Return the most recent working day before ref.
    If that day is Sunday (weekday=6), step back one more day to Saturday.
    Warehouse is closed on Sunday — no GRC is received.
    """
    candidate = ref - timedelta(days=1)          # yesterday
    if candidate.weekday() == 6:                 # 6 = Sunday
        candidate = candidate - timedelta(days=1) # go back to Saturday
    return candidate

today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)

# ── Parse arguments ───────────────────────────────────────────────────────────
args          = sys.argv[1:]
days_back     = None   # None = auto (last working day)
date_override = None   # --date YYYYMMDD  (single date)
from_date_arg = None   # --from-date YYYY-MM-DD  (Streamlit UI range start)
to_date_arg   = None   # --to-date   YYYY-MM-DD  (Streamlit UI range end)
use_ppo       = False  # --ppo  flag: include CK_A2166.V_PPO_PREWINTER as source

i = 0
while i < len(args):
    if args[i] == "--days" and i + 1 < len(args):
        days_back = int(args[i + 1]); i += 2
    elif args[i] == "--date" and i + 1 < len(args):
        date_override = args[i + 1]; i += 2
    elif args[i] == "--from-date" and i + 1 < len(args):
        from_date_arg = args[i + 1]; i += 2
    elif args[i] == "--to-date" and i + 1 < len(args):
        to_date_arg = args[i + 1]; i += 2
    elif args[i] == "--ppo":
        use_ppo = True; i += 1
    else:
        i += 1

# ── Build Oracle date filter ──────────────────────────────────────────────────
if from_date_arg and to_date_arg:
    # Streamlit UI: explicit date range  --from-date YYYY-MM-DD --to-date YYYY-MM-DD
    fd = datetime.strptime(from_date_arg, "%Y-%m-%d")
    td = datetime.strptime(to_date_arg,   "%Y-%m-%d")
    grc_date_filter = (
        f"TRUNC(ENTRY_DATE) >= DATE '{fd:%Y-%m-%d}' "
        f"AND TRUNC(ENTRY_DATE) <= DATE '{td:%Y-%m-%d}'"
    )
    grc_label = f"GRC  {fd:%d-%b-%Y}  to  {td:%d-%b-%Y}  [UI date range]"

elif date_override:
    # manual single date  --date 20260613
    d = datetime.strptime(date_override, "%Y%m%d")
    grc_date_filter = f"TRUNC(ENTRY_DATE) = DATE '{d:%Y-%m-%d}'"
    grc_label       = f"GRC for {d:%d-%b-%Y} ({d:%A})  [manual override]"

elif days_back is not None:
    # last N days  --days 3
    since = today - timedelta(days=days_back)
    grc_date_filter = (
        f"TRUNC(ENTRY_DATE) >= DATE '{since:%Y-%m-%d}' "
        f"AND TRUNC(ENTRY_DATE) <= DATE '{(today - timedelta(days=1)):%Y-%m-%d}'"
    )
    grc_label = f"GRC for last {days_back} days  ({since:%d-%b} to {today - timedelta(days=1):%d-%b-%Y})"

else:
    # default: last working day (Sunday auto-skip)
    lwd = last_working_day(today)
    grc_date_filter = f"TRUNC(ENTRY_DATE) = DATE '{lwd:%Y-%m-%d}'"
    yesterday = today - timedelta(days=1)
    sunday_note = "  [Saturday — yesterday was Sunday, warehouse closed]" \
                  if yesterday.weekday() == 6 else ""
    grc_label   = f"GRC for {lwd:%d-%b-%Y} ({lwd:%A}){sunday_note}"

# ── TEST MODE label override ──────────────────────────────────────────────────
# Uncomment the two lines below to activate TEST MODE (fixed date range).
# Comment them out again to restore LIVE / UI mode.
# grc_label = "** TEST MODE -- 2025-07-01 to 2025-12-31 **"
# grc_date_filter = "ENTRY_DATE >= DATE '2025-07-01' AND ENTRY_DATE <= DATE '2025-12-31'"

# ── Start ─────────────────────────────────────────────────────────────────────
start = datetime.now()
dt    = start.strftime("%Y%m%d")

print("=" * 62)
print(f"  Option AW26 — Oracle Download")
print(f"  Started   : {start:%Y-%m-%d %H:%M:%S}")
print(f"  GRC scope : {grc_label}")
print(f"  Output    : {OUT_DIR}")
print("=" * 62)

# ── Single Oracle connection ──────────────────────────────────────────────────
require_oracle_credentials()
print("\nConnecting …", end=" ", flush=True)
try:
    pool = cx.SessionPool(
        user=ORACLE_USER, password=ORACLE_PASS, dsn=ORACLE_DSN,
        min=1, max=3, increment=1, threaded=False
    )
    conn = pool.acquire()
    print("OK\n")
except Exception as e:
    print(f"FAILED\n  {e}")
    sys.exit(1)


def fetch(label: str, sql: str) -> pd.DataFrame:
    """Run one query on the shared connection, save CSV, return DataFrame."""
    print(f"  Fetching {label} …", end=" ", flush=True)
    cur = conn.cursor()
    cur.arraysize = CHUNK
    cur.execute(sql)
    rows = cur.fetchall()
    cols = [c[0].upper() for c in cur.description]
    cur.close()
    df  = pd.DataFrame(rows, columns=cols)
    out = OUT_DIR / f"{label}_{dt}.csv"
    df.to_csv(out, index=False)
    print(f"{len(df):,} rows  ->  {out.name}")
    return df


def quick_count(sql: str) -> int:
    """Run a COUNT query and return the integer."""
    try:
        cur = conn.cursor()
        cur.execute(sql)
        n = cur.fetchone()[0]
        cur.close()
        return int(n)
    except Exception:
        return -1


# ════════════════════════════════════════════════════════════════
# Q1 — GRC_RAW  (AW26 goods receipt for selected date range)
# ════════════════════════════════════════════════════════════════
# ── TEST MODE: fixed date range overrides the dynamic date filter ──
# ── Remove / comment out the next line to restore live daily mode  ──
# ── The same date range is reused for both GRC and SALE ──────────────────────
# sale_date_filter mirrors grc_date_filter but targets BILLDATE column
sale_date_filter = grc_date_filter.replace("ENTRY_DATE", "TRUNC(BILLDATE)")

# ── TEST MODE overrides — uncomment ONLY for testing, comment out for live runs ──
# grc_date_filter  = "ENTRY_DATE >= DATE '2025-07-01' AND ENTRY_DATE <= DATE '2025-12-31'"
# sale_date_filter = "TRUNC(BILLDATE) >= DATE '2025-07-01' AND TRUNC(BILLDATE) <= DATE '2025-12-31'"

# ── LY Sell-Through date range — fixed start 01-Jan-2024, end = yesterday ──────
# Used for last-year poor-performance hold rule (AVG_ST < 15% AND contrib < 2%).
# Extend end date here if you want a longer LY window.
_ly_end = (today - timedelta(days=1)).strftime("%Y-%m-%d")
ly_sale_date_filter = f"TRUNC(BILLDATE) >= DATE '2024-01-01' AND TRUNC(BILLDATE) <= DATE '{_ly_end}'"

grc_df = fetch("GRC_RAW", oq.render("grc_raw"))

# ── Defensive check: confirm the join above did not fan out ──────────────────
# (Safety net in case V_ITEM_MASTER_V2's dedup key isn't exactly ICODE, or the
#  view changes upstream — this must NEVER fire; if it does, GRC quantities
#  are being double-counted somewhere and need investigation before use.)
if not grc_df.empty:
    # GRC_RAW is one row per receipt DATE x SITE x BARCODE (the query groups by
    # all three), so the key that must be unique is date + site + barcode. The
    # old check used SITECODE x BARCODE only, which fired every run because a
    # barcode received on two dates is two legitimate rows (fixed 2026-11-28).
    _dupe_keys = [k for k in ["GRC_DATE", "SITECODE", "BARCODE"] if k in grc_df.columns]
    _dupe_check = grc_df.groupby(_dupe_keys).size()
    _dupes = _dupe_check[_dupe_check > 1]
    if len(_dupes) > 0:
        _key_txt = "×".join(_dupe_keys)
        print(f"  [WARN] {len(_dupes):,} {_key_txt} combos have duplicate rows — "
              f"GRC_QTY may be double-counted for these. Investigate "
              f"REPORT.V_ITEM_MASTER_V2 for non-unique ICODE entries.")
        grc_df = grc_df.drop_duplicates(subset=_dupe_keys, keep="first")
        print(f"  [WARN] Dropped to {len(grc_df):,} rows (kept first match per {_key_txt}) "
              f"as a safety fallback.")
    else:
        print(f"  GRC check    : OK - {len(grc_df):,} rows, unique on {'×'.join(_dupe_keys)}")

# ── Diagnose if GRC is empty ──────────────────────────────────────────────────
if grc_df.empty:
    print()
    print("  [DIAG] GRC_RAW returned 0 rows — running diagnostics …")

    # 1. Total GRC entries for the date (any season/division)
    n_any = quick_count(f"""
        SELECT COUNT(*) FROM MISRETAIL.CUBE$PURCHASE
        WHERE CUBENAME = 'GRC_ANA' AND {grc_date_filter}
    """)
    print(f"         Total GRC entries for this date (any season): {n_any:,}")

    if n_any == 0:
        print("         -> No GRC at all on this date. Warehouse received nothing.")
        print("            Try:  python 00_DOWNLOAD_ALL.py --days 7")
    else:
        # 2. How many are AW26?
        n_AW26 = quick_count(f"""
            SELECT COUNT(*) FROM MISRETAIL.CUBE$PURCHASE
            WHERE CUBENAME = 'GRC_ANA' AND {grc_date_filter}
              AND BARCODE IN (
                  SELECT DISTINCT ICODE FROM REPORT.V_ITEM_MASTER_V2
                  WHERE SUBSTR(SEASON, 1, 4) IN ('AW26', 'SS26')
                    AND DIVISION IN ('KIDS','LADIES','MENS')
                    AND ATTRIBUTE1 in ('LT WINTER','PREWINTER')
              )
        """)
        print(f"         AW26 PREWINTER (KIDS/LADIES/MENS) GRC entries: {n_AW26:,}")

        if n_AW26 == 0:
            print("         -> AW26 GRC found but ATTRIBUTE1 = 'PREWINTER' filter returned 0 rows.")

            # 3. Check season codes present
            cur2 = conn.cursor()
            cur2.execute(f"""
                SELECT DISTINCT SUBSTR(M.SEASON,1,4), COUNT(*)
                FROM MISRETAIL.CUBE$PURCHASE C
                JOIN REPORT.V_ITEM_MASTER_V2 M ON C.BARCODE = M.ICODE
                WHERE C.CUBENAME='GRC_ANA' AND {grc_date_filter}
                GROUP BY SUBSTR(M.SEASON,1,4)
                ORDER BY 2 DESC FETCH FIRST 10 ROWS ONLY
            """)
            rows2 = cur2.fetchall(); cur2.close()
            print("         Season codes found in this GRC:")
            for r in rows2:
                print(f"           {str(r[0]).ljust(8)}  {int(r[1]):>6,} items")

            # 4. Check ATTRIBUTE1 values present among AW26 items
            cur3 = conn.cursor()
            cur3.execute(f"""
                SELECT M.ATTRIBUTE1, COUNT(*) AS CNT
                FROM MISRETAIL.CUBE$PURCHASE C
                JOIN REPORT.V_ITEM_MASTER_V2 M ON C.BARCODE = M.ICODE
                WHERE C.CUBENAME = 'GRC_ANA' AND {grc_date_filter}
                  AND SUBSTR(M.SEASON, 1, 4) IN ('AW26', 'SS26')
                  AND M.DIVISION IN ('KIDS', 'LADIES', 'MENS')
                GROUP BY M.ATTRIBUTE1
                ORDER BY 2 DESC FETCH FIRST 10 ROWS ONLY
            """)
            rows3 = cur3.fetchall(); cur3.close()
            if rows3:
                print("         ATTRIBUTE1 values in AW26 GRC (KIDS/LADIES/MENS):")
                for r in rows3:
                    print(f"           {str(r[0]).ljust(20)}  {int(r[1]):>6,} items")
                print("         -> Update the ATTRIBUTE1 filter in 00_DOWNLOAD_ALL.py to match.")
            else:
                print("         -> No AW26 KIDS/LADIES/MENS items found at all on this date.")
        else:
            print("         -> AW26 GRC exists but item master join returned nothing.")
            print("            Check REPORT.V_ITEM_MASTER_V2 coverage for these barcodes.")
    print()

# ════════════════════════════════════════════════════════════════
# Q1b — PPO_RAW  (Purchase Order lines — optional source)
#        Included when --ppo flag is passed from the UI.
#        Table: CK_A2166.V_PPO_PREWINTER
#        Columns expected: same structure as GRC_RAW so that
#        02_PROCESS_GRC.py can union / stack both sources.
# ════════════════════════════════════════════════════════════════
ppo_df = pd.DataFrame()
if use_ppo:
    # First peek at actual columns so we can build a safe filter
    print("  [PPO] Inspecting V_PPO_PREWINTER columns …", end=" ", flush=True)
    try:
        _cur = conn.cursor()
        _cur.execute("SELECT * FROM CK_A2166.V_PPO_PREWINTER WHERE ROWNUM <= 1")
        _ppo_cols = [c[0].upper() for c in _cur.description]
        _cur.close()
        print(f"{len(_ppo_cols)} columns found")
    except Exception as _e:
        print(f"FAILED — {_e}")
        _ppo_cols = []

    # Build filter dynamically based on available columns
    _filters = []
    # if "ATTRIBUTE1"   in _ppo_cols: _filters.append("ATTRIBUTE1 = 'PREWINTER'")
    if "DIVISION"     in _ppo_cols: _filters.append("DIVISION IN ('KIDS','LADIES','MENS')")
    if "SEASON_CODE"  in _ppo_cols: _filters.append("SUBSTR(SEASON_CODE,1,4) IN ('AW26', 'SS26')")
    _where = ("WHERE " + " AND ".join(_filters)) if _filters else ""
    print(f"  [PPO] Filter applied: {_where or 'NONE (all rows)'}")

    ppo_df = fetch("PPO_RAW", f"SELECT * FROM CK_A2166.V_PPO_PREWINTER {_where}")
    if not ppo_df.empty:
        # Union with GRC: stack rows, let 02_PROCESS_GRC dedupe by SOURCE col
        ppo_df["SOURCE"] = "PPO"
        if "SOURCE" not in grc_df.columns:
            grc_df["SOURCE"] = "GRC"
        # Save combined file so downstream steps see one unified GRC_RAW
        combined = pd.concat([grc_df, ppo_df], ignore_index=True)
        combined_path = OUT_DIR / f"GRC_RAW_{dt}.csv"
        combined.to_csv(combined_path, index=False)
        print(f"  Combined GRC+PPO saved -> {combined_path.name}  ({len(combined):,} rows)")
        grc_df = combined
    else:
        print("  [WARN] PPO_RAW returned 0 rows — check V_PPO_PREWINTER and season filter.")

# ════════════════════════════════════════════════════════════════
# Q2 — REQ_RAW  (store MRP requirements)
# ════════════════════════════════════════════════════════════════
req_df = fetch("REQ_RAW", oq.render("req_raw"))

# ════════════════════════════════════════════════════════════════
# Q2b — STORE_MASTER  (authoritative store -> STORE_GRADE mapping)
#        The REQ view does NOT return STORE_GRADE. Without this file the
#        whole network silently defaults to grade "B" in Step 04, which
#        collapses grade_cap() and CONCEPT_CAP. Mandatory every run.
# ════════════════════════════════════════════════════════════════
store_master_df = fetch("STORE_MASTER", oq.render("store_master"))
if store_master_df.empty or "STORE_GRADE" not in store_master_df.columns:
    print("  [ALERT] STORE_MASTER empty or missing STORE_GRADE — "
          "Step 04 grade caps will be invalid.")
else:
    _sm_null = int(store_master_df["STORE_GRADE"].isna().sum())
    print(f"  STORE_MASTER : {store_master_df['STORE_NAME'].nunique():,} stores, "
          f"{_sm_null:,} without a grade")

# ════════════════════════════════════════════════════════════════
# Q2a — ART_GRID  (article-level colour distribution grid)
#        Replaces static TABLE_COLOUR_DISTRIBUTION_GRID.xlsx.
#        Per DEPARTMENT × ARTICLE_NAME × DISPLAY_TYPE × GRADE
#        gives MAX_VALUE = max colours allowed (alloc cap).
# ════════════════════════════════════════════════════════════════
art_grid_df = fetch("ART_GRID", oq.render("art_grid"))

# ════════════════════════════════════════════════════════════════
# Q2a2 — PREPACK_AVG  (article-level prepack quantity)
#        Replaces the old static "prewinter desc4(pack).xlsx" file.
#        Per DEPARTMENT × DISPLAY_TYPE × ARTICLE_NAME gives PREPACK
#        (pcs per prepack) — used in Step 04 for:
#          grid_pack_min = GRID × PREPACK
#          grid_pack_cap = GRID × PREPACK   (no ×4 multiplier anymore)
# ════════════════════════════════════════════════════════════════
prepack_df = fetch("PREPACK_AVG", oq.render("prepack_avg"))

# ════════════════════════════════════════════════════════════════
# Q2a3 — PREV_ALLOCATION  (persistent record of previous allocation
#        runs, LIST_TAG='YES' rows are FROZEN and excluded from the
#        next incremental cycle in Step 04).
# ════════════════════════════════════════════════════════════════
prev_alloc_df = fetch("PREV_ALLOCATION", oq.render("prev_allocation"))

# ════════════════════════════════════════════════════════════════
# Q2b — MC_REQ_APPS  (store × dept × display_type aggregate REQ)
#        Used by distribution engine to prioritise high-demand
#        stores in the Hamilton remainder pass (high REQ first).
# ════════════════════════════════════════════════════════════════
mc_req_df = fetch("MC_REQ_APPS", oq.render("mc_req_apps"))

# ════════════════════════════════════════════════════════════════
# Q2c — COLOR_FAMILY  (master colour-family lookup table)
#        Replaces the hardcoded keyword logic in colour_family_map.py.
#        Table: REPORT.T_COLOR_FAMILY
#        Expected columns: DESC2, COLOR_FAMILY
#        >>> CONFIRM exact column names against your Oracle schema —
#            adjust the SELECT list below if they differ. <<<
# ════════════════════════════════════════════════════════════════
color_family_df = fetch("COLOR_FAMILY", oq.render("color_family"))

# ════════════════════════════════════════════════════════════════
# Q3 — SALE_RAW  (store-level actual sales for the same date range)
#      Used in 03_PROCESS_REQ.py to floor REQ at actual sales:
#        adjusted_REQ = max(REQ, SL_Q)
#      Ensures a store that sold more than it requested still gets
#      at least its actual sales volume as its allocation target.
# ════════════════════════════════════════════════════════════════
sale_df = fetch("SALE_RAW", oq.render("sale_raw", sale_date_filter=sale_date_filter))

# ════════════════════════════════════════════════════════════════
# Q4 — LY_SALE_RAW  (last-year sell-through, fixed window 01-Jan-2024 → yesterday)
#      Used in 03_PROCESS_REQ.py / 04_COLOUR_DISTRIBUTION.py for:
#        • AVG_ST  (sell-through %)  per store × dept × colour
#        • ST contribution (store-dept colour share)
#        • ST_BAND classification (NEW / HIGH / MEDIUM / LOW / DEAD)
#      LY hold rule: AVG_ST < 15% AND contrib < 2% AND ST_BAND != NEW
#                    → Final_allocate_qty = 0
# ════════════════════════════════════════════════════════════════
print(f"  LY sale window : {ly_sale_date_filter}")
ly_sale_df = fetch("LY_SALE_RAW", oq.render("ly_sale_raw", ly_sale_date_filter=ly_sale_date_filter))

# ── Close ─────────────────────────────────────────────────────────────────────
pool.release(conn)
pool.close()

# ── Summary ───────────────────────────────────────────────────────────────────
elapsed = datetime.now() - start
print()
print("=" * 62)
print(f"  GRC_RAW      : {len(grc_df):,} rows  ({grc_label})")
if use_ppo:
    print(f"  PPO_RAW      : {len(ppo_df):,} rows  (CK_A2166.V_PPO_PREWINTER)")
print(f"  REQ_RAW      : {len(req_df):,} rows")
print(f"  STORE_MASTER : {len(store_master_df):,} rows  (MISRETAIL.T_STORE_OPENING_DATE)")
print(f"  ART_GRID     : {len(art_grid_df):,} rows  (REPORT.T_GRID)")
print(f"  PREPACK_AVG  : {len(prepack_df):,} rows  (REPORT.T_PREPACK_AVG)")
_prev_yes_n = (prev_alloc_df["LIST_TAG"] == "YES").sum() if "LIST_TAG" in prev_alloc_df.columns else 0
print(f"  PREV_ALLOC   : {len(prev_alloc_df):,} rows  (REPORT.T_CLR_CONCEPT_AW26_V1)  "
      f"| YES: {_prev_yes_n:,}")
print(f"  MC_REQ_APPS  : {len(mc_req_df):,} rows")
print(f"  COLOR_FAMILY : {len(color_family_df):,} rows  (REPORT.T_COLOR_FAMILY)")
print(f"  SALE_RAW     : {len(sale_df):,} rows  (same date range as GRC)")
print(f"  LY_SALE_RAW  : {len(ly_sale_df):,} rows  (01-Jan-2024 -> {_ly_end})")
print(f"  Done in  : {elapsed.seconds}s")
print("=" * 62)

if grc_df.empty:
    print()
    print("  GRC is empty — options:")
    print(f"    python 00_DOWNLOAD_ALL.py --days 3   <- last 3 days")
    print(f"    python 00_DOWNLOAD_ALL.py --days 7   <- last 7 days")
    print(f"    python 00_DOWNLOAD_ALL.py --date 20260613  <- specific date")
    print()
    print("  Scripts 02 and 04 will produce empty output until GRC has data.")
else:
    print()
    print("Next steps:")
    print(f"  python 02_PROCESS_GRC.py")
    print(f"  python 03_PROCESS_REQ.py")
    print(f"  python 04_COLOUR_DISTRIBUTION.py")
