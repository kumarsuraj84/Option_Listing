"""
allocation.py
-------------
Final allocation engine (Module 9).

Input : Module 8's for_allocation.csv - one row per BARCODE x STORE with the
        requirement columns, MIN/MAX (in packs), DESC4 (pieces per pack),
        GRC_Q (pool per barcode) and FILL_RATE (per store x dept x display).
Output: the same grid + ALLOC_QTY (pieces) split per round, remaining
        balances, and a remark for rows that received nothing.

Rules (agreed with the business):
  * Groups (store x dept x display type) are served in FILL_RATE order, lowest
    first. The order is fixed for the whole run.
  * Only rows whose option tag is YES or blank take part; NO gets nothing.
  * Quantity is always a multiple of DESC4 (pack size) - Excel MROUND
    (nearest multiple, .5 rounds up).
  * ELIGIBLE_QTY is not a fixed number: it is recomputed from what is LEFT in
    the requirements the row's ELIGIBLE_QTY formula uses (same formula as
    Module 6). Every quantity given is subtracted from each of those
    requirements at its own level (BAR_REQ per store x barcode, MC_REQ per
    store x dept x display, ARTICLE_REQ per ... x article, ...), and from the
    barcode's GRC pool.
  * MIN_VALUE / MAX_VALUE are PACKS per barcode x store (pieces = packs x DESC4).
  * Rounds (max 3, stops early when nothing is given):
      round 1 - every row gets its MIN packs (a row whose eligible qty is
                below MIN is skipped);
      round 2+- rows are topped up towards MAX packs, same group order.
  * Inside a group the row with the highest remaining eligible qty goes first.
  * MROUND may overshoot the requirement by under half a pack; it is never
    allowed to exceed the GRC left or the row's MAX.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .steps import _clause_mask

NAN = float("nan")

# remark codes for rows that did not (fully) receive stock
R_NOT_IN_SCOPE = "Not allocated: option tag is NO"
R_EXCLUDED = "Not allocated: excluded by an allocation filter"
R_NO_PACK = "Not allocated: pack size (DESC4) / MIN / MAX missing"
R_NO_REQ = "Not allocated: no requirement value (blank) for this row"
R_NO_ELIG = "Not allocated: no requirement left (eligible qty is 0)"
R_BELOW_MIN = "Not allocated: eligible qty below MIN packs"
R_NO_GRC = "Not allocated: GRC left is less than the MIN packs"
R_FULL = "Allocated up to MAX"
R_PART_REQ = "Allocated: stopped because requirement ran out"
R_PART_GRC = "Allocated: stopped because GRC ran out"


def mround(x: float, pack: float) -> float:
    """Excel MROUND(x, pack): nearest multiple, halves round up (x >= 0)."""
    if x <= 0 or pack <= 0:
        return 0.0
    return math.floor(x / pack + 0.5 + 1e-9) * pack


def _used_req_plan(grid: pd.DataFrame, elig_spec: dict):
    """Which REQ columns feed each row's ELIGIBLE_QTY (same rules as
    steps.compute_eligible_qty): fixed_reqs + the 'third' picked by the first
    matching priority rule (else default_req) + extra_rules' add_reqs.
    Returns (req_cols, used) where used[i] = tuple of column names, or None
    when no third req could be resolved for the row."""
    fixed = list(elig_spec.get("fixed_reqs") or [])
    rules = list(elig_spec.get("priority_rules") or [])
    default_req = elig_spec.get("default_req") or None

    third = pd.Series(default_req, index=grid.index, dtype=object)
    resolved = pd.Series(False, index=grid.index)
    for rule in rules:
        m = _clause_mask(grid, rule["when"]) & ~resolved
        third.loc[m] = rule["req_col"]
        resolved |= m

    extra_by_row = [[] for _ in range(len(grid))]
    for rule in (elig_spec.get("extra_rules") or []):
        add = [c for c in (rule.get("add_reqs") or []) if c in grid.columns]
        if not add:
            continue
        m = _clause_mask(grid, rule.get("when", {})).to_numpy()
        for i in np.flatnonzero(m):
            extra_by_row[i].extend(add)

    third_l = third.tolist()
    used = []
    for i in range(len(grid)):
        t = third_l[i]
        if not t or (isinstance(t, float) and math.isnan(t)):
            used.append(None)
            continue
        cols = list(dict.fromkeys(fixed + [t] + extra_by_row[i]))
        used.append(tuple(cols))
    req_cols = sorted({c for u in used if u for c in u})
    return req_cols, used


def allocate(grid: pd.DataFrame, spec: dict, elig_spec: dict, req_levels: dict[str, list[str]]):
    """Run the allocation. Returns (result_grid, barcode_summary, stats)."""
    g = grid.reset_index(drop=True).copy()
    n = len(g)
    max_rounds = int(spec.get("max_rounds", 3))
    bc_col = spec.get("barcode_col", "BARCODE")
    pack_col = spec.get("pack_col", "DESC4")
    min_col = spec.get("min_col", "MIN_VALUE")
    max_col = spec.get("max_col", "MAX_VALUE")
    grc_col = spec.get("grc_col", "GRC_Q")
    group_cols = list(spec.get("group_cols") or ["STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE"])
    order_col = spec.get("order_col", "FILL_RATE")
    blank_policy = spec.get("blank_req_policy", "skip")          # skip | ignore
    tags = {str(t).strip().upper() for t in (spec.get("include_option_tags") or ["YES", ""])}

    num = lambda c: pd.to_numeric(g[c], errors="coerce").to_numpy(dtype=float) if c in g.columns else np.full(n, NAN)
    pack, mn, mx = num(pack_col), num(min_col), num(max_col)
    fill = num(order_col)

    # ---------- scope: option tag + exclusion filters ----------
    if "OPTION_LIST_TAG" in g.columns:
        tag = g["OPTION_LIST_TAG"].astype(str).str.strip().str.upper().to_numpy()
        in_tag = np.array([t in tags for t in tag])
    else:
        in_tag = np.ones(n, dtype=bool)
    excl = np.zeros(n, dtype=bool)
    for clause in (spec.get("exclude_when") or []):
        excl |= _clause_mask(g, clause).to_numpy()

    # ---------- GRC pool per barcode ----------
    bcs = g[bc_col].astype(str).to_numpy()
    grc_series = pd.Series(num(grc_col)).groupby(bcs).first().fillna(0).clip(lower=0)
    grc_start = grc_series.to_dict()
    grc_left = dict(grc_start)

    # ---------- requirement balances ----------
    req_cols, used = _used_req_plan(g, elig_spec)
    req_cols = [c for c in req_cols if c in g.columns]
    code, bal, own_nan = {}, {}, {}
    key_conflicts = {}
    for c in req_cols:
        keys = [k for k in req_levels.get(c, []) if k in g.columns]
        if not keys:                                        # unknown level -> row-private balance
            codes = np.arange(n)
        else:
            codes = g.groupby(keys, sort=False, dropna=False).ngroup().to_numpy()
        vals = num(c)
        vs = pd.Series(vals)
        # A requirement should hold ONE value per key. Where the grid carries different
        # values inside one key, a shared pool would be wrong, so those rows keep their
        # own private balance (their own value) and are counted in the run summary.
        conflict = (vs.groupby(codes).transform("nunique") > 1).to_numpy()
        key_conflicts[c] = int(pd.Series(codes[conflict]).nunique()) if conflict.any() else 0
        if conflict.any():
            codes = codes.copy()
            codes[conflict] = int(codes.max()) + 1 + np.arange(int(conflict.sum()))
        init = vs.groupby(codes).max()
        bal[c] = init.reindex(range(int(codes.max()) + 1 if n else 0)).to_numpy(dtype=float).tolist()
        code[c] = codes.tolist()
        own_nan[c] = np.isnan(vals).tolist()
    start_bal = {c: list(bal[c]) for c in req_cols}

    def eligible_now(i):
        """min of what is left in the requirements this row uses; None = cannot decide."""
        vals = []
        for c in used[i]:
            b = bal[c][code[c][i]]
            if own_nan[c][i] or b != b:
                if blank_policy == "ignore":
                    continue
                return None
            vals.append(b)
        return min(vals) if vals else None

    # ---------- row state ----------
    alloc = np.zeros(n)
    by_round = [np.zeros(n) for _ in range(max_rounds)]
    remark = [""] * n
    active = []
    for i in range(n):
        if excl[i]:
            remark[i] = R_EXCLUDED
        elif not in_tag[i]:
            remark[i] = R_NOT_IN_SCOPE
        elif not (pack[i] > 0) or mn[i] != mn[i] or mx[i] != mx[i]:
            remark[i] = R_NO_PACK
        elif used[i] is None:
            remark[i] = R_NO_REQ
        else:
            active.append(i)
    active_set = set(active)

    # ---------- group order: FILL_RATE low -> high, fixed ----------
    gk = g[group_cols].astype(str).agg("|".join, axis=1).to_numpy() if group_cols else np.zeros(n, dtype=str)
    groups: dict[str, list[int]] = {}
    for i in active:
        groups.setdefault(gk[i], []).append(i)
    def gsort(k):
        f = fill[groups[k][0]]
        return (1 if f != f else 0, f if f == f else 0.0, k)
    group_order = sorted(groups, key=gsort)
    if str(spec.get("order", "asc")).lower() == "desc":
        group_order = sorted(groups, key=lambda k: (1 if fill[groups[k][0]] != fill[groups[k][0]] else 0,
                                                    -(fill[groups[k][0]] if fill[groups[k][0]] == fill[groups[k][0]] else 0.0), k))

    round_totals = []
    grc_snaps, bal_snaps = [], []            # balances left at the end of every round
    for r in range(max_rounds):
        gave = 0.0
        for k in group_order:
            rows = groups[k]
            scored = []
            for i in rows:
                e = eligible_now(i)
                scored.append((-(e if e is not None else -1e18), bcs[i], i))
            scored.sort()
            for _, _, i in scored:
                p = pack[i]
                cap_total = mx[i] * p
                min_q = min(mn[i] * p, cap_total)
                a = alloc[i]
                step_cap = (min_q if r == 0 else cap_total) - a
                if step_cap <= 0:
                    continue
                e = eligible_now(i)
                if e is None:
                    remark[i] = R_NO_REQ
                    continue
                want = mround(e, p)                          # nearest pack multiple of what is eligible
                q = min(want, step_cap)
                if a == 0 and want < min_q:                  # eligible below MIN packs -> skip the row
                    remark[i] = R_NO_ELIG if e <= 0 else R_BELOW_MIN
                    continue
                if q <= 0:                                   # topping up, requirement is used up
                    continue
                avail = math.floor(grc_left.get(bcs[i], 0) / p + 1e-9) * p
                if q > avail:                                # GRC short: step down in whole packs
                    q = avail
                    if a == 0 and q < min_q:                 # cannot even give MIN
                        remark[i] = R_NO_GRC
                        continue
                    remark[i] = R_PART_GRC
                    if q <= 0:
                        continue
                alloc[i] += q
                by_round[r][i] += q
                grc_left[bcs[i]] = grc_left.get(bcs[i], 0) - q
                for c in used[i]:
                    j = code[c][i]
                    if bal[c][j] == bal[c][j]:
                        bal[c][j] -= q
                gave += q
        round_totals.append(gave)
        grc_snaps.append(dict(grc_left))
        bal_snaps.append({c: list(bal[c]) for c in req_cols})
        if gave == 0:
            break
    while len(grc_snaps) < max_rounds:       # rounds that did not run: nothing changed
        grc_snaps.append(grc_snaps[-1])
        bal_snaps.append(bal_snaps[-1])

    # ---------- final remarks ----------
    for i in active:
        if alloc[i] > 0:
            if alloc[i] >= mx[i] * pack[i] - 1e-9:
                remark[i] = R_FULL
            elif remark[i] not in (R_PART_GRC,):
                remark[i] = R_PART_REQ
        elif not remark[i]:
            remark[i] = R_NO_ELIG

    # ---------- result frame ----------
    out = g.copy()
    out["ALLOC_QTY"] = alloc
    for r in range(max_rounds):
        out[f"ALLOC_R{r + 1}"] = by_round[r]
    out["ALLOC_PACKS"] = np.where(pack > 0, alloc / np.where(pack > 0, pack, 1), 0.0)
    out["ALLOC_REMARK"] = remark
    out["GRC_LEFT"] = [grc_left.get(b, 0) for b in bcs]
    for c in req_cols:
        left = [bal[c][code[c][i]] if (used[i] and c in used[i]) else NAN for i in range(n)]
        out[f"{c}_LEFT"] = left
    # balances after each round (what was left once that round finished)
    for r in range(max_rounds):
        out[f"GRC_LEFT_R{r + 1}"] = [grc_snaps[r].get(b, 0) for b in bcs]
        for c in req_cols:
            snap = bal_snaps[r][c]
            out[f"{c}_LEFT_R{r + 1}"] = [snap[code[c][i]] if (used[i] and c in used[i]) else NAN for i in range(n)]

    bs = pd.DataFrame({"BARCODE": list(grc_start.keys())})
    bs["GRC_Q"] = bs["BARCODE"].map(grc_start)
    bs["ALLOCATED"] = bs["BARCODE"].map(pd.Series(alloc).groupby(bcs).sum())
    bs["GRC_LEFT"] = bs["BARCODE"].map(grc_left)
    for r in range(max_rounds):
        bs[f"GRC_LEFT_R{r + 1}"] = bs["BARCODE"].map(grc_snaps[r])
    bs["STORES_ALLOCATED"] = bs["BARCODE"].map(pd.Series(alloc > 0).groupby(bcs).sum())
    bs["USED_PCT"] = np.where(bs["GRC_Q"] > 0, bs["ALLOCATED"] / bs["GRC_Q"].where(bs["GRC_Q"] > 0, 1) * 100, 0.0)
    bs = bs.sort_values("ALLOCATED", ascending=False).reset_index(drop=True)

    # one line per round: pieces given, rows served, balances left in total
    def _tot(vals):
        a = np.array(vals, dtype=float)
        return float(np.nansum(a))
    rs = [{"Round": "Start", "Pieces given": 0.0, "Rows given stock": 0,
           "GRC left": float(sum(grc_start.values())),
           **{f"{c} left": _tot(start_bal[c]) for c in req_cols}}]
    for r in range(max_rounds):
        rs.append({"Round": f"After round {r + 1}", "Pieces given": float(by_round[r].sum()),
                   "Rows given stock": int((by_round[r] > 0).sum()),
                   "GRC left": float(sum(grc_snaps[r].values())),
                   **{f"{c} left": _tot(bal_snaps[r][c]) for c in req_cols}})
    round_summary = pd.DataFrame(rs)

    stats = {
        "round_summary": round_summary,
        "rows": n, "in_scope": len(active), "groups": len(group_order),
        "rows_allocated": int((alloc > 0).sum()), "pieces": float(alloc.sum()),
        "rounds_run": len(round_totals), "per_round": round_totals,
        "grc_pool": float(sum(grc_start.values())),
        "grc_used": float(sum(grc_start.values()) - sum(grc_left.values())),
        "req_key_conflicts": {c: v for c, v in key_conflicts.items() if v},
        "remarks": pd.Series(remark).value_counts().to_dict(),
        "req_cols": req_cols,
    }
    return out, bs, stats
