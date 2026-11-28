"""
grc_filter.py
-------------
One place for the GRC intake rules, so steps 02, 03 and 04 cannot disagree.

    clean_grc(df, label="step 04")  ->  (clean_df, stats)

Expects lower-case column names. `grc_qty` must already hold the final
quantity (PPO rows filled from ppo_q) - call it AFTER that fill.

Rules (switches live in pipeline_config.py):
  EXCLUDE_READY_GRC  - drop READY rows (DESC6_FILTER == READY, or the READY
                       token inside concept_new when DESC6_FILTER is blank).
  ALLOW_NEGATIVE_GRC - when False, drop rows with grc_qty < 0.
"""
from __future__ import annotations

import pandas as pd

from pipeline_config import EXCLUDE_READY_GRC, ALLOW_NEGATIVE_GRC


def ready_mask(df: pd.DataFrame) -> pd.Series:
    """True for rows that belong to the READY phase."""
    if "desc6_filter" in df.columns:
        d6 = df["desc6_filter"].astype(str).str.upper().str.strip()
        blank = d6.isin(["", "NAN", "NONE", "<NA>"]) | df["desc6_filter"].isna()
    else:
        d6 = pd.Series("", index=df.index)
        blank = pd.Series(True, index=df.index)
    if "concept_new" in df.columns:
        tok = df["concept_new"].astype(str).str.upper().str.contains("READY", na=False)
    else:
        tok = pd.Series(False, index=df.index)
    return (d6 == "READY") | (blank & tok)


def clean_grc(df: pd.DataFrame, label: str = "", *, ready: bool | None = None,
              negative: bool | None = None, quiet: bool = False):
    """Apply the intake rules. `ready` / `negative` override the config switches
    (step 03 uses ready-only: it only needs to know which size groups exist)."""
    drop_ready = EXCLUDE_READY_GRC if ready is None else ready
    drop_neg = (not ALLOW_NEGATIVE_GRC) if negative is None else negative
    n0 = len(df)
    stats = {"rows_in": n0, "ready_rows": 0, "ready_units": 0,
             "neg_rows": 0, "neg_units": 0}
    out = df
    if drop_ready:
        rm = ready_mask(out)
        if rm.any():
            q = pd.to_numeric(out.loc[rm, "grc_qty"], errors="coerce").fillna(0)
            stats["ready_rows"], stats["ready_units"] = int(rm.sum()), int(q.sum())
            out = out.loc[~rm]
    if drop_neg:
        q = pd.to_numeric(out["grc_qty"], errors="coerce").fillna(0)
        nm = q < 0
        if nm.any():
            stats["neg_rows"], stats["neg_units"] = int(nm.sum()), int(q[nm].sum())
            out = out.loc[~nm]
    out = out.copy()
    stats["rows_out"] = len(out)
    if not quiet and (stats["ready_rows"] or stats["neg_rows"] or drop_ready or drop_neg):
        tag = f" [{label}]" if label else ""
        print(f"  GRC intake{tag}: {n0:,} -> {len(out):,} rows  |  "
              f"READY excluded {stats['ready_rows']:,} rows ({stats['ready_units']:,} units)  |  "
              f"negative dropped {stats['neg_rows']:,} rows ({stats['neg_units']:,} units)")
    return out, stats
