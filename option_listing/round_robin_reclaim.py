"""
round_robin_reclaim.py
──────────────────────
Recovers allocation units that are stranded in LIST_Tag = "NO" rows and
re-places them, round after round, in stores that can actually list them.

The problem
───────────
LIST_Tag is YES only when  Final_allocate_qty >= grid_pack_min  (GRID x PREPACK).
A row that receives fewer units than one pack is tagged NO: the store gets the
goods but cannot build a viable display, so those units produce no listing.

Those units still consume the colour's 60% dispatch pool. The result is that
total distribution reads ~60% of GRC while *listable* distribution reads well
below it, and stores that could have taken a full pack get nothing.

Measured on the 2026-07-31 run:

    dispatch pool (60% of GRC)  109,218
    distributed                  97,877   (89.6% of pool)
      of which LIST_Tag YES      87,045   (79.7% of pool)
      of which LIST_Tag NO       10,832   <- stranded, unlistable
    rows tagged NO with qty > 0   1,638
    rows at qty 0 that could take a pack  18,221

How the reclaim works
─────────────────────
Each round:

  1. RECLAIM  - every row with LIST_Tag NO and qty > 0 is zeroed and its
                units are returned to that colour's dispatch pool.
  2. REPLACE  - candidate rows (currently below one pack, eligible, with
                demand headroom) are sorted by priority and each is offered
                exactly ONE FULL PACK - grid_pack_min units, never a partial.
  3. REPEAT   - until a round places nothing, or the YES-share target is met,
                or max_rounds is reached.

Whole packs only — this is the load-bearing rule
────────────────────────────────────────────────
A give is made only when the full grid_pack_min can be satisfied within every
constraint. A partial give would land below one pack, re-tag the row NO, and
the next round would reclaim it again — the loop would oscillate forever and
never converge. Because every give lands at or above grid_pack_min, every
placed row is YES and can never be reclaimed. Termination is therefore
guaranteed: the pool is finite and strictly decreases.

Constraints respected on every give (unchanged from the main allocator)
──────────────────────────────────────────────────────────────────────
  * colour dispatch pool   grc_qty x phase_ratio    - PLANNED 60%, READY 100%
  * store demand cap       store_MRP_req per store x article x mrp x sz_grp
  * concept cap            CONCEPT_CAP[store_grade] per store x concept
  * eligibility            allocated == "Y" and not ly_hold

Priority order for candidates
─────────────────────────────
  1. stores with ZERO allocation so far on that article  (spread first —
     this is the "sabhi stores ko distribution" objective)
  2. mc_req descending                                   (bigger demand first)
  3. color_rank ascending                                (best colour first)

Leftovers
─────────
Units that cannot form a full pack anywhere are, by default, returned to the
rows they were reclaimed from (restore_unplaceable=True) so nothing is lost
from physical dispatch. Those rows stay tagged NO. Set restore_unplaceable
False to leave the units in the hold-back reserve instead — higher YES share,
lower total dispatch.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

POOL_KEYS   = ["concept_new", "color", "sz_grp"]
DEMAND_KEYS = ["store", "article_name", "mrp", "sz_grp", "display_type"]
CONCEPT_KEYS = ["store", "concept_new", "display_type"]


def _tag(qty: pd.Series, pack: pd.Series) -> pd.Series:
    return np.where((qty >= pack) & (qty > 0), "YES", "NO")


def round_robin_reclaim(joined: pd.DataFrame,
                        dispatch_ratio: float,
                        concept_cap_map: dict,
                        max_rounds: int = 10,
                        target_yes_share: float = 1.0,
                        restore_unplaceable: bool = True,
                        treat_full_req_as_listable: bool = False,
                        qty_col: str = "Final_allocate_qty",
                        verbose: bool = True) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """
    Returns (joined_with_updated_qty, per_round_log, diagnostics).

    target_yes_share is expressed as a fraction OF THE DISPATCH POOL, not of
    GRC. 1.0 means "keep going until nothing more can be placed"; 0.95 stops
    early once listable units reach 95% of the 60% pool.
    """
    df = joined  # mutated in place by design — caller passes its working frame

    for c in ("grid_pack_min", "store_MRP_req", "grc_qty", qty_col):
        if c not in df.columns:
            raise KeyError(f"round_robin_reclaim: missing column '{c}'")

    df[qty_col] = pd.to_numeric(df[qty_col], errors="coerce").fillna(0).astype(int)
    pack_s = pd.to_numeric(df["grid_pack_min"], errors="coerce").fillna(0).astype(int)

    # Effective pack size. When a store's ENTIRE requirement for an
    # article x mrp x size group is smaller than one prepack, that row can
    # never reach grid_pack_min no matter how the pool is shuffled — the
    # demand simply is not there. With treat_full_req_as_listable=True the
    # bar for such a row becomes its own full requirement instead. This
    # restores the "Full REQ met" path that was removed from LIST_Tag by
    # business decision, so it is OFF by default: turning it on changes what
    # counts as listable, not just how units are moved.
    if treat_full_req_as_listable:
        _req_by_store = df.groupby(DEMAND_KEYS)["store_MRP_req"].transform("first")
        _req_by_store = pd.to_numeric(_req_by_store, errors="coerce").fillna(0).astype(int)
        pack_s = pd.Series(np.minimum(pack_s.to_numpy(), _req_by_store.to_numpy()),
                           index=df.index).astype(int)
        pack_s = pack_s.where(pack_s > 0, 0)

    # ── pools and running budgets ────────────────────────────────────────────
    # Pool ceiling per phase: PLANNED holds back, READY dispatches in full.
    # phase_ratio is constant within a colour pool, so .first() is exact.
    _pg = df.groupby(POOL_KEYS)
    if "pool_ceiling" in df.columns:
        # already net of units frozen from earlier cycles (step 04, 6c)
        pool_total = _pg["pool_ceiling"].first().astype(int).to_dict()
    elif "phase_ratio" in df.columns:
        pool_total = (_pg["grc_qty"].first() * _pg["phase_ratio"].first()) \
                     .astype(int).to_dict()
    else:
        pool_total = (_pg["grc_qty"].first() * dispatch_ratio).astype(int).to_dict()
    pool_used  = df.groupby(POOL_KEYS)[qty_col].sum().astype(int).to_dict()

    demand_cap = df.groupby(DEMAND_KEYS)["store_MRP_req"].first().astype(int).to_dict()
    demand_used = df.groupby(DEMAND_KEYS)[qty_col].sum().astype(int).to_dict()

    concept_used = df.groupby(CONCEPT_KEYS)[qty_col].sum().astype(int).to_dict()

    eligible = (df["allocated"] == "Y") & (~df["ly_hold"].astype(bool)) & (pack_s > 0)

    # Row-level arrays — dict lookups in a Python loop, so pull them out once.
    idx_all   = df.index.to_numpy()
    a_pool    = list(zip(df["concept_new"], df["color"], df["sz_grp"]))
    a_demand  = list(zip(df["store"], df["article_name"], df["mrp"],
                         df["sz_grp"], df["display_type"]))
    a_concept = list(zip(df["store"], df["concept_new"], df["display_type"]))
    pos = {ix: i for i, ix in enumerate(idx_all)}

    grade_cap_row = df["store_grade"].map(concept_cap_map).fillna(60).astype(int)

    diag = {
        "pool_total":      int(sum(pool_total.values())),
        "start_dispatched": int(df[qty_col].sum()),
        "start_yes":       int(df.loc[_tag(df[qty_col], pack_s) == "YES", qty_col].sum()),
        "rounds_run":      0,
        "reclaimed_units": 0,
        "replaced_units":  0,
        "rows_reclaimed":  0,
        "rows_placed":     0,
        "restored_units":  0,
        "stop_reason":     "",
    }

    reclaimed_bank: dict[int, int] = {}   # row index -> units taken from it
    log_rows = []

    for rnd in range(1, max_rounds + 1):
        tag = _tag(df[qty_col], pack_s)

        # ── 1. RECLAIM ───────────────────────────────────────────────────────
        no_mask = (tag == "NO") & (df[qty_col] > 0)
        n_reclaim_rows = int(no_mask.sum())
        reclaim_units  = int(df.loc[no_mask, qty_col].sum())

        if reclaim_units > 0:
            for ix in df.index[no_mask]:
                i = pos[ix]
                q = int(df.at[ix, qty_col])
                pool_used[a_pool[i]]      = pool_used.get(a_pool[i], 0) - q
                demand_used[a_demand[i]]  = demand_used.get(a_demand[i], 0) - q
                concept_used[a_concept[i]] = concept_used.get(a_concept[i], 0) - q
                reclaimed_bank[ix] = reclaimed_bank.get(ix, 0) + q
                df.at[ix, qty_col] = 0

        # ── 2. REPLACE — whole packs only ────────────────────────────────────
        cand_mask = eligible & (df[qty_col] < pack_s)
        _cand_cols = DEMAND_KEYS + [c for c in ("mc_req", "color_rank", "_phase_ord")
                                    if c in df.columns]
        cand = df.loc[cand_mask, _cand_cols].copy()

        placed_units = 0
        placed_rows  = 0
        block = {"pool": 0, "demand": 0, "concept": 0,
                 "req_below_pack": 0, "candidates": 0}

        if not cand.empty:
            # Priority 1: stores with nothing yet on this article
            store_tot = df.groupby(DEMAND_KEYS)[qty_col].sum()
            cand["_store_has"] = (
                pd.MultiIndex.from_frame(cand[DEMAND_KEYS]).map(store_tot).fillna(0) > 0
            ).astype(int)
            cand["_mc"] = pd.to_numeric(cand.get("mc_req"), errors="coerce").fillna(0)
            cand["_cr"] = pd.to_numeric(cand.get("color_rank"), errors="coerce").fillna(999)
            # Phase outranks everything except the never-served rule: a PLANNED
            # row is offered a pack before a READY row of the same store.
            cand["_ph"] = (pd.to_numeric(df.loc[cand.index].get("_phase_ord"),
                                         errors="coerce").fillna(0)
                           if "_phase_ord" in df.columns else 0)
            cand = cand.sort_values(["_store_has", "_ph", "_mc", "_cr"],
                                    ascending=[True, True, False, True])

            for ix in cand.index:
                i     = pos[ix]
                pack  = int(pack_s.iat[i])
                cur   = int(df.at[ix, qty_col])
                need  = pack - cur
                if need <= 0:
                    continue

                pk, dk, ck = a_pool[i], a_demand[i], a_concept[i]
                block["candidates"] += 1

                # Structural: the store's whole requirement for this
                # article x mrp x size group is smaller than one pack. No
                # amount of redistribution can make this row listable.
                if not treat_full_req_as_listable and demand_cap.get(dk, 0) < pack:
                    block["req_below_pack"] += 1
                    continue

                pool_left = pool_total.get(pk, 0) - pool_used.get(pk, 0)
                if pool_left < need:
                    block["pool"] += 1
                    continue
                dem_left = demand_cap.get(dk, 0) - demand_used.get(dk, 0)
                if dem_left < need:
                    block["demand"] += 1
                    continue
                con_left = int(grade_cap_row.iat[i]) - concept_used.get(ck, 0)
                if con_left < need:
                    block["concept"] += 1
                    continue

                # Whole pack only — a partial give would re-tag NO and loop.
                df.at[ix, qty_col] = cur + need
                pool_used[pk]      = pool_used.get(pk, 0) + need
                demand_used[dk]    = demand_used.get(dk, 0) + need
                concept_used[ck]   = concept_used.get(ck, 0) + need
                reclaimed_bank.pop(ix, None)
                placed_units += need
                placed_rows  += 1

        diag["rounds_run"]      = rnd
        diag["reclaimed_units"] += reclaim_units
        diag["rows_reclaimed"]  += n_reclaim_rows
        diag["replaced_units"]  += placed_units
        diag["rows_placed"]     += placed_rows

        cur_tag = _tag(df[qty_col], pack_s)
        yes_now = int(df.loc[cur_tag == "YES", qty_col].sum())
        yes_share = yes_now / max(diag["pool_total"], 1)

        log_rows.append({
            "round":            rnd,
            "rows_reclaimed":   n_reclaim_rows,
            "units_reclaimed":  reclaim_units,
            "rows_placed":      placed_rows,
            "units_placed":     placed_units,
            "dispatched":       int(df[qty_col].sum()),
            "yes_units":        yes_now,
            "yes_share_of_pool": round(yes_share, 4),
            "blocked_req_below_pack": block["req_below_pack"],
            "blocked_pool":           block["pool"],
            "blocked_demand":         block["demand"],
            "blocked_concept":        block["concept"],
            "candidates":             block["candidates"],
        })
        diag.setdefault("blockers", {"pool": 0, "demand": 0, "concept": 0,
                                     "req_below_pack": 0})
        for k in diag["blockers"]:
            diag["blockers"][k] += block[k]

        if verbose:
            print(f"    round {rnd}: reclaimed {reclaim_units:,}u from "
                  f"{n_reclaim_rows:,} rows  ->  placed {placed_units:,}u "
                  f"into {placed_rows:,} rows  | YES {yes_now:,}u "
                  f"({yes_share*100:.1f}% of pool)")
            if block["candidates"]:
                print(f"             blocked: "
                      f"REQ<1 pack {block['req_below_pack']:,}  |  "
                      f"pool {block['pool']:,}  |  "
                      f"demand headroom {block['demand']:,}  |  "
                      f"concept cap {block['concept']:,}"
                      f"   (of {block['candidates']:,} candidates)")

        if placed_units == 0 and reclaim_units == 0:
            diag["stop_reason"] = "converged — nothing left to reclaim or place"
            break
        if placed_units == 0:
            diag["stop_reason"] = ("converged — reclaimed units cannot form a "
                                   "full pack anywhere within constraints")
            break
        if yes_share >= target_yes_share:
            diag["stop_reason"] = f"target YES share {target_yes_share:.0%} reached"
            break
    else:
        diag["stop_reason"] = f"max_rounds ({max_rounds}) reached"

    # ── 3. LEFTOVERS ─────────────────────────────────────────────────────────
    stranded = {ix: q for ix, q in reclaimed_bank.items() if q > 0}
    diag["unplaceable_units"] = int(sum(stranded.values()))
    diag["unplaceable_rows"]  = len(stranded)

    if restore_unplaceable and stranded:
        restored = 0
        for ix, q in stranded.items():
            i = pos[ix]
            pk, dk, ck = a_pool[i], a_demand[i], a_concept[i]
            give = min(
                q,
                pool_total.get(pk, 0) - pool_used.get(pk, 0),
                demand_cap.get(dk, 0) - demand_used.get(dk, 0),
                int(grade_cap_row.iat[i]) - concept_used.get(ck, 0),
            )
            if give > 0:
                df.at[ix, qty_col] = int(df.at[ix, qty_col]) + give
                pool_used[pk]    = pool_used.get(pk, 0) + give
                demand_used[dk]  = demand_used.get(dk, 0) + give
                concept_used[ck] = concept_used.get(ck, 0) + give
                restored += give
        diag["restored_units"] = restored
        if verbose and restored:
            print(f"    leftover: {restored:,}u could not form a pack anywhere — "
                  f"restored to original rows (stay tagged NO)")
    elif stranded and verbose:
        print(f"    leftover: {diag['unplaceable_units']:,}u left in hold-back "
              f"reserve (restore_unplaceable=False)")

    df[qty_col] = df[qty_col].fillna(0).astype(int)

    final_tag = _tag(df[qty_col], pack_s)
    diag["end_dispatched"] = int(df[qty_col].sum())
    diag["end_yes"]        = int(df.loc[final_tag == "YES", qty_col].sum())
    diag["end_no"]         = diag["end_dispatched"] - diag["end_yes"]
    diag["yes_gain"]       = diag["end_yes"] - diag["start_yes"]
    diag["stores_listable"] = int(df.loc[final_tag == "YES", "store"].nunique())

    return df, pd.DataFrame(log_rows), diag
