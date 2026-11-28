"""
colour_family_map.py
---------------------
Colour-family lookup used by 04_COLOUR_DISTRIBUTION.py and
08_LISTING_ELIGIBILITY.py.

Source of truth : REPORT.T_COLOR_FAMILY (Oracle), downloaded daily by
                   00_DOWNLOAD_ALL.py as COLOR_FAMILY_YYYYMMDD.csv.
Fallback         : keyword-based classification (only used for any DESC2
                   value NOT present in the Oracle table — e.g. new
                   colour codes added mid-season before the master
                   table is updated).

Public function:
    get_colour_family(desc2: str) -> str
"""

import re
from pathlib import Path
import pandas as pd

from pipeline_config import OUTPUT_DIR

# ── CONFIRM these two column names match REPORT.T_COLOR_FAMILY ──────────────
_DESC2_COL  = "DESC2"
_FAMILY_COL = "COLOR_FAMILY"
# ──────────────────────────────────────────────────────────────────────────

_LOOKUP: dict[str, str] = {}
_LOADED_FROM = None


def _load_master_table() -> None:
    """Load latest COLOR_FAMILY_*.csv into _LOOKUP (called once, lazily)."""
    global _LOADED_FROM
    files = sorted(Path(OUTPUT_DIR).glob("COLOR_FAMILY_????????.csv"))
    if not files:
        print("  [colour_family_map] COLOR_FAMILY_*.csv not found — "
              "run 00_DOWNLOAD_ALL.py. Falling back to keyword logic only.")
        return
    path = files[-1]
    df = pd.read_csv(path, low_memory=False)
    df.columns = df.columns.str.strip().str.upper()
    if _DESC2_COL not in df.columns or _FAMILY_COL not in df.columns:
        print(f"  [colour_family_map] WARNING: expected columns "
              f"'{_DESC2_COL}', '{_FAMILY_COL}' not found in {path.name}. "
              f"Found: {list(df.columns)}. Falling back to keyword logic only.")
        return
    df[_DESC2_COL]  = df[_DESC2_COL].astype(str).str.strip().str.upper()
    df[_FAMILY_COL] = df[_FAMILY_COL].astype(str).str.strip()
    _LOOKUP.update(dict(zip(df[_DESC2_COL], df[_FAMILY_COL])))
    _LOADED_FROM = path.name
    print(f"  [colour_family_map] Loaded {len(_LOOKUP):,} DESC2 -> COLOR_FAMILY "
          f"mappings from {path.name}")


# ── Keyword fallback (only hit when DESC2 is missing from Oracle table) ────
_FALLBACK_FAMILIES = {
    "BLUE": ["NAVY","ROYAL BLUE","SKY BLUE","AIRFORCE","ICE BLUE","MID BLUE",
              "DARK BLUE","LIGHT BLUE","LT BLUE","DK BLUE","AQUA","DENIM",
              "RAMA","FIROZI","PEACOCK","TEAL","TURQUOISE","INDIGO","BLUE"],
    "GREEN": ["BOTTLE GREEN","SEA GREEN","PARROT GREEN","RAMA GREEN",
               "GRASS GREEN","DARK GREEN","LIGHT GREEN","LT GREEN","PISTA",
               "MINT","OLIVE","ARMY","KHAKI","GREEN"],
    "PINK": ["BABY PINK","HOT PINK","DUSTY PINK","LIGHT PINK","DARK PINK",
              "RANI","GAJRI","FUCHSIA","MAGENTA","PINK"],
    "RED": ["MAROON","WINE","RUST","BRINJAL","CHERRY","RED"],
    "ORANGE": ["PEACH","CORAL","ORANGE"],
    "YELLOW": ["MUSTARD","LEMON","GOLDEN","GOLD","YELLOW"],
    "PURPLE": ["LAVENDER","LILAC","MAUVE","VIOLET","PURPLE"],
    "BROWN": ["COFFEE","CAMEL","FAWN","TUSSAR","BEIGE","BROWN"],
    "GREY": ["CHARCOAL","DARK GREY","LIGHT GREY","GREY MELANGE","GRAY","GREY","SILVER"],
    "WHITE": ["OFF WHITE","OFF-WHITE","WHITE","CREAM"],
    "BLACK": ["BLACK"],
}


def _keyword_fallback(desc2_clean: str) -> str:
    for family, keywords in _FALLBACK_FAMILIES.items():
        for kw in keywords:
            if kw in desc2_clean:
                return family
    return "OTHER"


def get_colour_family(desc2) -> str:
    """Return colour family for a DESC2 value. Oracle master table first,
    keyword logic as fallback for anything not found."""
    if desc2 is None or (isinstance(desc2, float) and pd.isna(desc2)):
        return "OTHER"
    if not _LOOKUP and _LOADED_FROM is None:
        _load_master_table()
    key = str(desc2).strip().upper()
    if key in _LOOKUP:
        return _LOOKUP[key]
    return _keyword_fallback(key)
