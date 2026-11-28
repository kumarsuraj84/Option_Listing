"""
store_grade_util.py
───────────────────
Single source of truth for STORE_GRADE across the pipeline.

Why this exists
───────────────
The REQ source view (CK_A2166.V_MRP_REQ_APPS_PW) does NOT return STORE_GRADE.
Before this module, store_grade only entered the pipeline via SALE_RAW.
When SALE_RAW came back empty (normal for a pre-season PREWINTER run — AW26
barcodes have not sold yet), store_grade never materialised and:

  * 03_PROCESS_REQ.py crashed with KeyError: 'store_grade'
  * 02_PROCESS_GRC.py silently dropped the column
  * 04/05/06 would have defaulted EVERY store to grade "B", collapsing
    grade_cap() and CONCEPT_CAP to B-grade limits network-wide

Resolution priority (first non-null wins):
    1. store_grade already present on the frame (REQ view, if ever added)
    2. STORE_MASTER_YYYYMMDD.csv          <- authoritative, from
                                             MISRETAIL.T_STORE_OPENING_DATE
    3. SALE_RAW / LY_SALE_RAW ST_GRD      <- opportunistic fallback
    4. DEFAULT_GRADE ("B")                <- last resort, always reported

Usage
─────
    from store_grade_util import attach_store_grade
    df, diag = attach_store_grade(df, OUTPUT_DIR, store_col="store")
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

DEFAULT_GRADE = "B"
_JUNK = {"-": DEFAULT_GRADE, "nan": DEFAULT_GRADE, "": DEFAULT_GRADE,
         "None": DEFAULT_GRADE, "NaN": DEFAULT_GRADE, "NULL": DEFAULT_GRADE}


def _clean(series: pd.Series) -> pd.Series:
    return (series.astype(str).str.strip().str.upper()
            .replace({k.upper(): v for k, v in _JUNK.items()}))


def _latest(output_dir: Path, pattern: str) -> Path | None:
    files = sorted(Path(output_dir).glob(pattern))
    return files[-1] if files else None


def load_grade_map(output_dir: Path) -> tuple[dict, str]:
    """
    Build {store -> grade} from the best available source.
    Returns (mapping, source_label).
    """
    output_dir = Path(output_dir)

    # ── 1. STORE_MASTER (authoritative) ──────────────────────────────────────
    sm_path = _latest(output_dir, "STORE_MASTER_????????.csv")
    if sm_path is not None:
        sm = pd.read_csv(sm_path, low_memory=False)
        sm.columns = sm.columns.str.lower()
        store_col = next((c for c in ("store_name", "store", "site_name")
                          if c in sm.columns), None)
        grade_col = next((c for c in ("store_grade", "st_grd", "grade")
                          if c in sm.columns), None)
        if store_col and grade_col:
            sm = sm[[store_col, grade_col]].dropna()
            sm[store_col] = sm[store_col].astype(str).str.strip()
            sm[grade_col] = _clean(sm[grade_col])
            mapping = (sm.drop_duplicates(subset=[store_col])
                         .set_index(store_col)[grade_col].to_dict())
            if mapping:
                return mapping, f"STORE_MASTER ({sm_path.name})"

    # ── 2. SALE_RAW / LY_SALE_RAW fallback ───────────────────────────────────
    for pat in ("SALE_RAW_????????.csv", "LY_SALE_RAW_????????.csv"):
        p = _latest(output_dir, pat)
        if p is None:
            continue
        s = pd.read_csv(p, low_memory=False)
        if s.empty:
            continue
        s.columns = s.columns.str.lower()
        store_col = next((c for c in ("store", "store_name") if c in s.columns), None)
        grade_col = next((c for c in ("st_grd", "store_grade") if c in s.columns), None)
        if store_col and grade_col:
            s = s[[store_col, grade_col]].dropna()
            s[store_col] = s[store_col].astype(str).str.strip()
            s[grade_col] = _clean(s[grade_col])
            mapping = (s.drop_duplicates(subset=[store_col])
                        .set_index(store_col)[grade_col].to_dict())
            if mapping:
                return mapping, f"SALE fallback ({p.name})"

    return {}, "none"


def attach_store_grade(df: pd.DataFrame,
                       output_dir: Path,
                       store_col: str = "store",
                       verbose: bool = True) -> tuple[pd.DataFrame, dict]:
    """
    Guarantee df has a clean, non-null 'store_grade' column.
    Never raises on a missing column. Always returns a diagnostics dict.
    """
    if store_col not in df.columns:
        raise KeyError(
            f"attach_store_grade: '{store_col}' not found. "
            f"Available: {list(df.columns)[:15]}"
        )

    if "store_grade" not in df.columns:
        df["store_grade"] = pd.NA

    df["store_grade"] = df["store_grade"].where(
        df["store_grade"].notna() & (df["store_grade"].astype(str).str.strip() != ""),
        other=pd.NA,
    )
    _from_source = int(df["store_grade"].notna().sum())

    grade_map, src = load_grade_map(output_dir)
    if grade_map:
        df["store_grade"] = df["store_grade"].fillna(
            df[store_col].astype(str).str.strip().map(grade_map)
        )

    _missing_mask = df["store_grade"].isna()
    _defaulted    = int(_missing_mask.sum())
    _unmapped     = sorted(df.loc[_missing_mask, store_col].astype(str).unique())

    df["store_grade"] = _clean(df["store_grade"].fillna(DEFAULT_GRADE))

    diag = {
        "source":            src,
        "rows":              len(df),
        "rows_from_frame":   _from_source,
        "rows_from_map":     len(df) - _from_source - _defaulted,
        "rows_defaulted":    _defaulted,
        "stores_unmapped":   _unmapped,
        "grade_counts":      df["store_grade"].value_counts().to_dict(),
    }

    if verbose:
        print(f"  store_grade   : source={src}  "
              f"| mapped={diag['rows_from_map']:,}  "
              f"| defaulted='{DEFAULT_GRADE}'={_defaulted:,}")
        if src == "none":
            print("  [ALERT] No store-grade source found. EVERY store defaulted to "
                  f"'{DEFAULT_GRADE}'. Grade-based caps in Step 04 are NOT valid.")
            print("          Fix: run 00_DOWNLOAD_ALL.py to produce STORE_MASTER_*.csv")
        elif _unmapped:
            _show = ", ".join(_unmapped[:12])
            print(f"  [WARN] {len(_unmapped)} store(s) not in grade master -> "
                  f"defaulted to '{DEFAULT_GRADE}': {_show}"
                  + (" …" if len(_unmapped) > 12 else ""))
        print(f"  grade mix     : {diag['grade_counts']}")

    return df, diag
