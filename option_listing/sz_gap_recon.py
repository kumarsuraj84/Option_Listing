"""
sz_gap_recon.py
───────────────
Rebuilds SZ_GRP rows that the REQ source view drops.

The defect
──────────
`CK_A2166.V_MRP_REQ_APPS_PW` emits REQ split by SZ_GRP, but for a given
store x article x MRP it frequently emits only ONE of the size groups even
when the store's PBS covers both. The tell is arithmetic:

    MRP_PBS  (total PBS at MRP level)
      >  SUM(MRP_SZ_PBS)  (PBS summed across the SZ_GRP rows present)

The difference is PBS that belongs to a size group with no row. That demand
never reaches Step 04, so the store cannot win any of that size group's GRC
pool no matter how much stock is available.

Worked example (2026-07-31 data)
    Store MIC | KB_T-SHIRT F/S | 03-REGULAR [KB25] | MRP 399
        MRP_PBS        = 139
        SR  MRP_SZ_PBS = 120   <- row present, REQ 120, allocated 120
        JR  MRP_SZ_PBS =   0   <- NO ROW
        residual       =  19   <- JR demand, invisible to the pipeline

Network impact on that same file: 2,774 of 7,727 store-article-MRP groups
(35.9%) carry a residual, totalling 73,134 PBS units = 15.8% of stated REQ.

What this module does
─────────────────────
For every store x dept x display_type x article x MRP group with a residual:
  1. Build the size-group universe for that article x MRP as
     (SZ_GRP seen in REQ) UNION (SZ_GRP seen in GRC).  GRC is included
     because inbound stock is the authoritative statement of which size
     groups actually exist for the article.
  2. Identify which universe members have no row for this store.
  3. Split the residual across the missing members pro-rata by their
     network-level MRP_SZ_PBS share; equal split if no network signal.
  4. Emit synthetic rows with REQ = allocated residual, tagged
     req_source = "SZ_GAP_RECON".

Assumption (explicit, and the main risk)
────────────────────────────────────────
Store stock for a missing size group is unknown - the row does not exist, so
neither does its TTL_STK_Q. It is assumed to be SZ_GAP_ASSUMED_STOCK
(default 0), i.e. REQ = full residual PBS. Where the store does hold that
size group, REQ is overstated by the stock on hand.

Two controls limit the exposure:
  * SZ_GAP_HAIRCUT      - scale factor on the residual (default 1.0)
  * SZ_GAP_MIN_RESIDUAL - ignore residuals below this (default 1)

Every synthetic row is tagged and written to SZ_GAP_Recon_YYYYMMDD.csv for
audit. Set SZ_GAP_RECON_ENABLED = False in pipeline_config.py to disable.

Correct long-term fix: have IT emit a row per size group in the view, with
REQ 0 rather than no row. This module is a compensating control.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

GROUP_KEYS = ["store", "department", "display_type", "article_name", "mrp"]

# Size-group tokens that mean "this article is not size-split" — never
# treated as a missing member of the universe.
NON_SPLIT_TOKENS = {"ALL", "", "NAN", "NONE", "-"}


def _build_universe(req_df: pd.DataFrame,
                    grc_df: pd.DataFrame | None,
                    cols: list[str]) -> dict[tuple, set]:
    """Size-group set keyed by `cols`, pooled from REQ and GRC."""
    uni: dict[tuple, set] = {}

    def _add(df):
        if df is None or df.empty:
            return
        if not set(cols + ["sz_grp"]).issubset(df.columns):
            return
        sub = df[cols + ["sz_grp"]].dropna(subset=["sz_grp"])
        for rec in sub.itertuples(index=False):
            token = str(rec.sz_grp).strip().upper()
            if token in NON_SPLIT_TOKENS:
                continue
            key = tuple(str(getattr(rec, c)).strip() if isinstance(getattr(rec, c), str)
                        else getattr(rec, c) for c in cols)
            uni.setdefault(key, set()).add(str(rec.sz_grp).strip())

    _add(req_df)
    if grc_df is not None and not grc_df.empty:
        g = grc_df.copy()
        g.columns = g.columns.str.lower()
        _add(g)
    return uni


def _sz_universe(req_df: pd.DataFrame,
                 grc_df: pd.DataFrame | None) -> list[tuple[list[str], dict]]:
    """
    Cascading size-group universe, most specific first:

        1. article_name x mrp        - exact
        2. article_name              - same article, other price points
        3. department x display_type - same merchandising bucket

    The cascade matters: for ~26% of gap groups the counterpart size group
    appears nowhere at (article x mrp) level - typically because that size
    has not been received into GRC yet - and the residual would otherwise be
    dropped. Department x display_type is the widest level that stays safe:
    verified on 2026-07-31 data it never mixes INFANT with SR/JR.
    """
    return [
        (["article_name", "mrp"],        _build_universe(req_df, grc_df, ["article_name", "mrp"])),
        (["article_name"],               _build_universe(req_df, grc_df, ["article_name"])),
        (["department", "display_type"], _build_universe(req_df, grc_df, ["department", "display_type"])),
    ]


def _network_sz_share(req_df: pd.DataFrame) -> dict[tuple, float]:
    """
    Network MRP_SZ_PBS totals per (article_name, mrp, sz_grp) — used to
    split a residual when more than one size group is missing.
    """
    if "mrp_sz_pbs" not in req_df.columns:
        return {}
    t = (req_df.groupby(["article_name", "mrp", "sz_grp"])["mrp_sz_pbs"]
              .sum())
    return {(str(a).strip(), m, str(s).strip()): float(v)
            for (a, m, s), v in t.items()}


def reconstruct_sz_gap(req_df: pd.DataFrame,
                       grc_df: pd.DataFrame | None = None,
                       haircut: float = 1.0,
                       min_residual: int = 1,
                       assumed_stock: int = 0,
                       verbose: bool = True) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """
    Returns (req_df_with_synthetic_rows, recon_audit_df, diagnostics).

    req_df must already be lower-cased and normalised (post Step 03 cleanup),
    with columns: store, department, display_type, article_name, mrp, sz_grp,
    req, mrp_pbs, mrp_sz_pbs.
    """
    diag = {"enabled": True, "groups_scanned": 0, "groups_with_gap": 0,
            "rows_added": 0, "req_added": 0, "req_before": 0, "req_after": 0,
            "skipped_no_universe": 0, "skipped_below_min": 0}

    needed = {"mrp_pbs", "mrp_sz_pbs", "sz_grp", "req"}
    missing = needed - set(req_df.columns)
    if missing:
        if verbose:
            print(f"  [SZ-GAP] skipped — REQ lacks {sorted(missing)}")
        diag["enabled"] = False
        return req_df, pd.DataFrame(), diag

    req_df = req_df.copy()
    for c in ("mrp_pbs", "mrp_sz_pbs"):
        req_df[c] = pd.to_numeric(req_df[c], errors="coerce").fillna(0)
    req_df["sz_grp"] = req_df["sz_grp"].astype(str).str.strip()
    if "req_source" not in req_df.columns:
        req_df["req_source"] = "VIEW"

    diag["req_before"] = int(req_df["req"].sum())

    keys = [k for k in GROUP_KEYS if k in req_df.columns]
    grp = (req_df.groupby(keys, as_index=False)
                 .agg(gap_mrp_pbs=("mrp_pbs", "max"),
                      gap_sz_pbs=("mrp_sz_pbs", "sum")))
    # NOTE: no leading underscore — itertuples() strips those and the
    # attribute becomes unreachable.
    grp["gap_residual"] = grp["gap_mrp_pbs"] - grp["gap_sz_pbs"]
    diag["groups_scanned"] = len(grp)

    gaps = grp[grp["gap_residual"] >= min_residual]
    diag["groups_with_gap"] = len(gaps)
    diag["skipped_below_min"] = int(((grp["gap_residual"] > 0) &
                                     (grp["gap_residual"] < min_residual)).sum())

    if gaps.empty:
        if verbose:
            print("  [SZ-GAP] no residual PBS found — nothing to reconstruct")
        return req_df, pd.DataFrame(), diag

    universe_levels = _sz_universe(req_df, grc_df)
    net_share = _network_sz_share(req_df)

    present = (req_df.groupby(keys)["sz_grp"]
                     .apply(lambda s: set(s.astype(str).str.strip()))
                     .to_dict())

    # Template row per group so synthetic rows inherit division/section/etc.
    tmpl = req_df.drop_duplicates(subset=keys).set_index(keys)

    new_rows = []
    for rec in gaps.itertuples(index=False):
        gkey = tuple(getattr(rec, k) for k in keys)
        art  = str(getattr(rec, "article_name")).strip()
        mrp  = getattr(rec, "mrp")
        residual = float(rec.gap_residual) * haircut

        have = present.get(gkey, set())
        row_ctx = {k: v for k, v in zip(keys, gkey)}
        row_ctx["article_name"] = art
        row_ctx["mrp"] = mrp

        missing_sz, uni_level = [], None
        for lvl_cols, lvl_map in universe_levels:
            lvl_key = tuple(str(row_ctx.get(c)).strip()
                            if isinstance(row_ctx.get(c), str) else row_ctx.get(c)
                            for c in lvl_cols)
            uni = lvl_map.get(lvl_key, set())
            cand = sorted(s for s in uni
                          if s not in have
                          and str(s).upper() not in NON_SPLIT_TOKENS)
            if cand:
                missing_sz, uni_level = cand, "+".join(lvl_cols)
                break

        if not missing_sz:
            diag["skipped_no_universe"] += 1
            continue
        diag.setdefault("by_universe_level", {})
        diag["by_universe_level"][uni_level] = \
            diag["by_universe_level"].get(uni_level, 0) + 1

        # Split residual across missing size groups by network PBS share
        weights = np.array([max(net_share.get((art, mrp, s), 0.0), 0.0)
                            for s in missing_sz], dtype=float)
        if weights.sum() <= 0:
            weights = np.ones(len(missing_sz), dtype=float)
        shares = weights / weights.sum()

        # Largest-remainder split so the parts sum exactly to the residual
        raw   = shares * residual
        base  = np.floor(raw).astype(int)
        rem   = int(round(residual)) - int(base.sum())
        if rem > 0:
            order = np.argsort(-(raw - base))
            for i in order[:rem]:
                base[i] += 1

        base_row = tmpl.loc[gkey].to_dict() if gkey in tmpl.index else {}

        for sz, pbs in zip(missing_sz, base):
            if pbs <= 0:
                continue
            new_req = int(max(pbs - assumed_stock, 0))
            if new_req <= 0:
                continue
            row = dict(base_row)
            for k, v in zip(keys, gkey):
                row[k] = v
            row.update({
                "sz_grp":        sz,
                "mrp_sz_pbs":    int(pbs),
                "req":           new_req,
                "req_original":  0,
                "sale_sl_q":     0,
                "ttl_stk_q":     assumed_stock,
                "adj_ttl_stk_q": assumed_stock,
                "mtd_sl_q":      0,
                "lm_sl_q":       0,
                "req_source":    "SZ_GAP_RECON",
                "sz_gap_level":  uni_level,
            })
            new_rows.append(row)

    if not new_rows:
        if verbose:
            print("  [SZ-GAP] residual found but no size group could be "
                  "identified as missing — nothing added")
        return req_df, pd.DataFrame(), diag

    add = pd.DataFrame(new_rows)
    add = add.reindex(columns=req_df.columns.union(add.columns), fill_value=np.nan)
    req_out = pd.concat([req_df, add[req_df.columns.union(add.columns)]],
                        ignore_index=True, sort=False)

    # dept_key must exist on synthetic rows too
    if "department" in req_out.columns and "display_type" in req_out.columns:
        req_out["dept_key"] = (req_out["department"].astype(str).str.strip()
                               + "_" + req_out["display_type"].astype(str).str.strip())

    diag["rows_added"] = len(add)
    diag["req_added"]  = int(add["req"].sum())
    diag["req_after"]  = int(req_out["req"].sum())

    audit_cols = [c for c in keys + ["sz_grp", "mrp_pbs", "mrp_sz_pbs",
                                     "req", "req_source", "sz_gap_level"]
                  if c in add.columns]
    audit = add[audit_cols].sort_values(keys).reset_index(drop=True)

    if verbose:
        pct = diag["req_added"] / max(diag["req_before"], 1) * 100
        print(f"  [SZ-GAP] {diag['groups_with_gap']:,} of {diag['groups_scanned']:,} "
              f"groups had residual PBS  ->  {diag['rows_added']:,} rows rebuilt")
        print(f"  [SZ-GAP] REQ {diag['req_before']:,} -> {diag['req_after']:,}  "
              f"(+{diag['req_added']:,}, +{pct:.1f}%)  "
              f"| haircut={haircut}  assumed_stock={assumed_stock}")
        by_sz = add.groupby("sz_grp")["req"].agg(["size", "sum"])
        print(f"  [SZ-GAP] by size group: "
              + "  ".join(f"{s}={int(r['sum']):,}u/{int(r['size'])}rows"
                          for s, r in by_sz.iterrows()))
        if diag.get("by_universe_level"):
            print(f"  [SZ-GAP] universe level used: {diag['by_universe_level']}")
        if diag["skipped_no_universe"]:
            print(f"  [SZ-GAP] {diag['skipped_no_universe']:,} groups skipped — "
                  f"residual present but no size group identifiable as missing "
                  f"(article not size-split, or universe incomplete)")

    return req_out, audit, diag
