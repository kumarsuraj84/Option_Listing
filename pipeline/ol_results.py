"""Option Listing — reviewing results: browse a ColourDist_Final file, explain one
row, see (and re-apply) the parameters a file was produced with, and compare a
file with the previous run.

Parameters per run:
  * start_job() saves a snapshot (params + queries + colour grid + options) in
    output/option_listing/logs/snapshots/<job_id>.json, and the run's output
    files are added to it when it finishes -> exact.
  * For files from before that existed, the values are rolled back from the
    parameter log (params.jsonl) -> approximate, flagged as such.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import logging_util
from . import option_listing as ol

SNAP_DIR = ol.LOG_DIR / "snapshots"
SNAP_DIR.mkdir(parents=True, exist_ok=True)

KEY = ["store", "concept_new", "SZ_GRP"]
PAGE_COLS = ["store", "store_grade", "DEPARTMENT", "ARTICLE_NAME", "MRP", "SZ_GRP", "color", "supply_phase",
             "store_MRP_req", "grc_qty", "grid_pack_min", "allocated", "Final_allocate_qty", "LIST_Tag",
             "Is_Frozen", "Alloc_Remark"]
DIMS = ["DEPARTMENT", "store_grade", "supply_phase", "colour_family", "ARTICLE_NAME", "store", "DISPLAY_TYPE",
        "SZ_GRP", "CAT1", "LIST_Tag"]
_NUM = ["MRP", "grc_qty", "store_MRP_req", "mc_req", "grid", "prepack", "grid_pack_min", "grid_pack_cap", "cap",
        "alloc_n", "Final_allocate_qty", "color_rank", "total_colors", "CAT1_RANK", "contribution_pct",
        "within_grade_norm", "concept_cap", "ly_sell_through_pct", "ly_sell_through_pct_this_store"]


# ================================================================ snapshots ===
_grid_dict = ol._grid_dict


def snapshot_now() -> dict:
    return {"params": ol.params_schema.load_params(),
            "queries": {k: v["sql"] for k, v in ol.ol_queries.current().items()},
            "grid": _grid_dict()}


def save_snapshot(job: dict) -> None:
    try:
        d = {"job_id": job["id"], "started": job["started"], "steps": [s["id"] for s in job["steps"]],
             "options": job["options"], "files": [], **snapshot_now()}
        (SNAP_DIR / f"{job['id']}.json").write_text(json.dumps(d), encoding="utf-8")
    except Exception:
        pass


def finish_snapshot(job: dict) -> None:
    try:
        p = SNAP_DIR / f"{job['id']}.json"
        if not p.exists():
            return
        d = json.loads(p.read_text(encoding="utf-8"))
        d["files"] = [f["name"] for f in job.get("files", [])]
        d["finished"] = job.get("finished")
        d["status"] = job.get("status")
        p.write_text(json.dumps(d), encoding="utf-8")
    except Exception:
        pass


def _snapshot_for_file(name: str) -> dict | None:
    best = None
    for p in SNAP_DIR.glob("*.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if name in d.get("files", []) and (best is None or d["started"] > best["started"]):
            best = d
    return best


def _flat(tree: dict) -> dict:
    return logging_util._flatten(tree)


def _tree(snap: dict) -> dict:
    return {"option_listing": snap["params"], "option_listing_queries": snap["queries"],
            "option_listing_grid": snap["grid"]}


def _unflatten(flat: dict) -> dict:
    out: dict = {}
    for path, v in flat.items():
        keys = path.split(".")
        d = out
        for k in keys[:-1]:
            d = d.setdefault(k, {})
        d[keys[-1]] = v
    return out


def _rollback(target_ts: float) -> dict:
    """Current Option Listing values with every logged change newer than
    target_ts undone. Returns a snapshot-shaped dict."""
    flat = _flat(_tree(snapshot_now()))
    for e in logging_util.read_param_changes(limit=100000):          # newest first
        if e.get("ts", 0) <= target_ts:
            break
        for ch in e.get("changes", []):
            if str(ch.get("path", "")).startswith("option_listing"):
                if ch.get("from") is None:
                    flat.pop(ch["path"], None)
                else:
                    flat[ch["path"]] = ch["from"]
    t = _unflatten(flat)
    # params must be complete + typed -> overlay on defaults through the schema
    params = ol.params_schema.merge_valid(t.get("option_listing", {}))
    return {"params": params, "queries": t.get("option_listing_queries", {}), "grid": t.get("option_listing_grid", {})}


def params_for_file(name: str) -> dict:
    p = ol.resolve_file(name)
    if p is None:
        raise FileNotFoundError(name)
    snap = _snapshot_for_file(name)
    exact = snap is not None
    if snap is None:
        snap = _rollback(p.stat().st_mtime)
        when = p.stat().st_mtime
    else:
        when = snap["started"]
    now = snapshot_now()
    then_f, now_f = _flat(_tree(snap)), _flat(_tree(now))
    diffs = []
    for k in sorted(set(then_f) | set(now_f)):
        a, b = then_f.get(k), now_f.get(k)
        if a != b:
            diffs.append({"path": k, "then": a, "now": b})
    return {"file": name, "exact": exact, "when": when, "options": snap.get("options", {}),
            "steps": snap.get("steps"), "params": snap["params"], "queries": snap["queries"], "grid": snap["grid"],
            "differs_from_current": diffs, "schema": ol.params_schema.schema_for_ui()}


def apply_file_params(name: str, source_label: str | None = None) -> dict:
    """Make the live parameters/queries/grid equal to the ones `name` was produced with."""
    info = params_for_file(name)
    changes = 0
    cur = ol.params_schema.load_params()
    if cur != info["params"]:
        ol.save_params(info["params"], source=f"restore:{name}")
        changes += 1
    for key, sql in info["queries"].items():
        live = ol.ol_queries.current().get(key)
        if live is not None and live["sql"].strip() != str(sql).strip():
            before = live["sql"]
            ol.ol_queries.save_override(key, sql)
            ol._queries_log(key, before, sql, f"restore:{name}")
            changes += 1
    live_grid = _grid_dict()
    if info["grid"] and live_grid != info["grid"]:
        g = ol.grid_get()
        rows = [[label] + [int(vals.get(gr, 0)) for gr in g["grades"]] for label, vals in info["grid"].items()]
        ol.grid_save(rows, source=f"restore:{name}")
        changes += 1
    return {"applied": changes, "exact": info["exact"]}


# ================================================================== files ====
_ROWS_CACHE: dict = {}


def _count_rows(p: Path) -> int:
    key = (p.name, p.stat().st_mtime)
    if key in _ROWS_CACHE:
        return _ROWS_CACHE[key]
    n = 0
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 22), b""):
            n += chunk.count(b"\n")
    _ROWS_CACHE[key] = max(0, n - 1)
    return _ROWS_CACHE[key]


def list_finals() -> list[dict]:
    out = []
    for p in sorted(ol.OUT_DIR.glob("ColourDist_Final_????????.csv"), reverse=True):
        snap = _snapshot_for_file(p.name)
        out.append({"name": p.name, "date": p.name[-12:-4], "size": p.stat().st_size, "mtime": p.stat().st_mtime,
                    "rows": _count_rows(p), "exact_params": snap is not None})
    return out


_DF: dict = {}


def _load(name: str) -> pd.DataFrame:
    p = ol.resolve_file(name)
    if p is None or not re.fullmatch(r"ColourDist_Final_\d{8}\.csv", name):
        raise FileNotFoundError(f"unknown file: {name}")
    key = p.stat().st_mtime_ns
    hit = _DF.get(name)
    if hit and hit[0] == key:
        return hit[1]
    df = pd.read_csv(p, dtype=str, keep_default_na=False, low_memory=False)
    for c in _NUM:
        if c in df.columns:
            df[c + "__n"] = pd.to_numeric(df[c], errors="coerce")
    while len(_DF) >= 2:                                     # keep at most two files in memory
        _DF.pop(next(iter(_DF)))
    _DF[name] = (key, df)
    return df


def meta(name: str) -> dict:
    df = _load(name)

    def uniq(c):
        return sorted(v for v in df[c].unique().tolist() if v != "") if c in df else []
    return {"rows": len(df), "stores": uniq("store"), "departments": uniq("DEPARTMENT"), "phases": uniq("supply_phase"),
            "grades": uniq("store_grade"), "dims": [d for d in DIMS if d in df.columns], "columns": list(df.columns)}


def page(name: str, offset: int, limit: int, f: dict) -> dict:
    df = _load(name)
    m = np.ones(len(df), dtype=bool)

    def eq(col, val):
        nonlocal m
        if val and col in df.columns:
            m &= (df[col] == val).to_numpy()

    eq("store", f.get("store")); eq("DEPARTMENT", f.get("department")); eq("supply_phase", f.get("phase"))
    eq("LIST_Tag", f.get("tag")); eq("Is_Frozen", f.get("frozen")); eq("allocated", f.get("allocated"))
    eq("store_grade", f.get("grade"))
    if f.get("nonzero") and "Final_allocate_qty__n" in df:
        m &= (df["Final_allocate_qty__n"].fillna(0) > 0).to_numpy()
    q = (f.get("q") or "").strip().lower()
    if q:
        hit = np.zeros(len(df), dtype=bool)
        for c in ("ARTICLE_NAME", "concept_new", "store", "DEPARTMENT", "Alloc_Remark"):
            if c in df.columns:
                hit |= df[c].str.lower().str.contains(q, regex=False).to_numpy()
        m &= hit
    idx = np.flatnonzero(m)
    sel = idx[offset: offset + limit]
    cols = [c for c in PAGE_COLS if c in df.columns]
    rows = df.iloc[sel][cols].to_dict("records")
    for r, i in zip(rows, sel):
        r["_i"] = int(i)
    return {"total": int(len(idx)), "rows": rows, "columns": cols}


# ================================================================== explain ===
def _f(x, default=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def _date_of(name: str) -> str:
    return name[-12:-4]


def _read_small(path: Path, **kw) -> pd.DataFrame | None:
    try:
        return pd.read_csv(path, dtype=str, keep_default_na=False, low_memory=False, **kw) if path.exists() else None
    except Exception:
        return None


def explain(name: str, i: int) -> dict:
    df = _load(name)
    if not (0 <= i < len(df)):
        raise ValueError("row index out of range")
    row = {c: v for c, v in df.iloc[i].items() if not c.endswith("__n")}
    d = _date_of(name)
    pinfo = params_for_file(name)
    ratios = pinfo["params"]["dispatch_ratio_by_phase"]
    ev: dict = {}

    # requirement evidence
    rq = _read_small(ol.OUT_DIR / f"REQ_Detail_{d}.csv")
    if rq is not None:
        mm = rq[(rq["store"] == row["store"]) & (rq["article_name"] == row["ARTICLE_NAME"]) &
                (rq["mrp"].astype(str).str.replace(r"\.0$", "", regex=True) == str(row["MRP"]).replace(".0", "")) &
                (rq["sz_grp"] == row["SZ_GRP"])]
        ev["requirement"] = mm.head(5).to_dict("records")
    # previous allocation evidence
    pv = _read_small(ol.OUT_DIR / f"PREV_ALLOCATION_{d}.csv")
    if pv is not None:
        mm = pv[(pv["STORE"] == row["store"]) & (pv["CONCEPT_NEW"] == row["concept_new"])]
        ev["previous_allocation"] = mm.head(8).to_dict("records")
        ev["previous_allocation_total"] = int(len(mm))
    # eligibility / sell-through evidence
    le = _read_small(ol.OUT_DIR / f"Listing_Eligibility_{d}.csv")
    if le is not None:
        desc2 = str(row.get("color", "")).split("|")[0]
        mm = le[(le["STORE_NAME"] == row["store"]) & (le["DEPARTMENT"] == row["DEPARTMENT"])]
        hit = mm[mm["DESC2"] == desc2]
        ev["eligibility"] = (hit if len(hit) else mm).head(8).to_dict("records")
        ev["eligibility_exact"] = bool(len(hit))
    # stock evidence
    gr = _read_small(ol.OUT_DIR / f"GRC_ConceptColor_{d}.csv")
    if gr is not None:
        mm = gr[gr["concept_new"] == row["concept_new"]]
        ev["stock"] = mm.head(3).to_dict("records")

    phase = row.get("supply_phase", "")
    grc = _f(row.get("grc_qty"))
    ratio = _f(ratios.get(phase, pinfo["params"]["dispatch_ratio"]), 1.0)
    req, packmin = _f(row.get("store_MRP_req")), _f(row.get("grid_pack_min"))
    qty = _f(row.get("Final_allocate_qty"))
    tag = row.get("LIST_Tag", "")
    steps = [
        {"title": "1 · Stock", "text": f"{grc:,.0f} units of this colour arrived (GRC). It is {phase} stock, which ships at "
                                         f"{ratio:.0%}, so the dispatch pool is about {grc * ratio:,.0f} units for every store competing for it."},
        {"title": "2 · Store requirement", "text": f"{row['store']} (grade {row.get('store_grade', '?')}) needs {req:,.0f} units of "
                                                     f"{row['ARTICLE_NAME']} at {row['MRP']} ({row['SZ_GRP']}). That one budget is shared by every colour of the article."},
        {"title": "3 · Display pack", "text": f"Grade {row.get('store_grade', '?')} gets {row.get('grid', '?')} display set(s) × prepack "
                                               f"{row.get('prepack', '?')} → smallest listable quantity (grid_pack_min) = {packmin:,.0f}; per-colour cap {row.get('grid_pack_cap', '?')}."},
        {"title": "4 · Colour priority", "text": f"Colour rank {row.get('color_rank', '?')} of {row.get('total_colors', '?')} "
                                                  f"(last-year sell-through {row.get('ly_sell_through_pct') or 'n/a'}); the store's department priority (mc_req) is {row.get('mc_req') or 'n/a'}."},
    ]
    why = row.get("Alloc_Remark", "")
    if row.get("Is_Frozen") in ("YES", "True", "true"):
        decision = "Frozen: this colour/family was already listed YES in an earlier cycle, so its earlier quantity is carried forward rather than decided again."
    elif str(row.get("ly_hold")).lower() in ("true", "yes"):
        decision = f"Held by the last-year rule (sell-through below {pinfo['params']['ly_st_poor_threshold']:.0%} and contribution below {pinfo['params']['ly_contrib_poor_threshold']:.0%}) → quantity 0."
    elif row.get("allocated") == "N":
        decision = "Not allocated: " + (why or "see remark")
    else:
        decision = "Allocated by the engine (priority order: phase, department priority, sell-through) until the stock pool or the store's need ran out, then topped up / reclaimed in whole packs."
    steps.append({"title": "5 · Decision", "text": decision})
    steps.append({"title": "6 · Result", "text": f"Final quantity {qty:,.0f}. LIST_Tag = {tag}: a row is YES only when its quantity reaches one pack "
                                                  f"({qty:,.0f} {'≥' if qty >= packmin else '<'} {packmin:,.0f}). Engine remark: “{why}”"})
    return {"row": row, "steps": steps, "evidence": ev, "params_exact": pinfo["exact"]}


# ================================================================== compare ===
def previous_final(name: str) -> str | None:
    names = sorted(p.name for p in ol.OUT_DIR.glob("ColourDist_Final_????????.csv"))
    older = [n for n in names if n < name]
    return older[-1] if older else None


def _group(df: pd.DataFrame, dim: str) -> pd.DataFrame:
    g = df.assign(_q=df["Final_allocate_qty__n"].fillna(0), _y=(df["LIST_Tag"] == "YES").astype(int))
    return g.groupby(dim, dropna=False).agg(rows=("_q", "size"), units=("_q", "sum"), yes_rows=("_y", "sum")).reset_index()


def compare(new: str, base: str | None, dim: str) -> dict:
    base = base or previous_final(new)
    if not base:
        raise ValueError("no earlier ColourDist_Final to compare with")
    if dim not in DIMS:
        dim = "DEPARTMENT"
    a, b = _load(new), _load(base)

    def totals(df):
        q = df["Final_allocate_qty__n"].fillna(0)
        y = df["LIST_Tag"] == "YES"
        return {"rows": int(len(df)), "units": float(q.sum()), "yes_rows": int(y.sum()), "yes_units": float(q[y].sum()),
                "stores": int(df["store"].nunique())}
    ta, tb = totals(a), totals(b)

    ga, gb = _group(a, dim), _group(b, dim)
    m = ga.merge(gb, on=dim, how="outer", suffixes=("_new", "_base")).fillna(0)
    m["d_units"] = m["units_new"] - m["units_base"]
    m["d_yes"] = m["yes_rows_new"] - m["yes_rows_base"]
    m = m.reindex(m["d_units"].abs().sort_values(ascending=False).index).head(60)
    groups = [{"name": str(r[dim]) or "(blank)", "units_new": float(r["units_new"]), "units_base": float(r["units_base"]),
               "d_units": float(r["d_units"]), "yes_new": int(r["yes_rows_new"]), "yes_base": int(r["yes_rows_base"]),
               "d_yes": int(r["d_yes"])} for _, r in m.iterrows()]

    # row-level movers on the unique key
    ka = pd.util.hash_pandas_object(a[KEY], index=False).to_numpy()
    kb = pd.util.hash_pandas_object(b[KEY], index=False).to_numpy()
    sa = pd.DataFrame({"k": ka, "qa": a["Final_allocate_qty__n"].fillna(0).to_numpy(), "ta": a["LIST_Tag"].to_numpy(), "ia": np.arange(len(a))})
    sb = pd.DataFrame({"k": kb, "qb": b["Final_allocate_qty__n"].fillna(0).to_numpy(), "tb": b["LIST_Tag"].to_numpy(), "ib": np.arange(len(b))})
    sa = sa.drop_duplicates("k"); sb = sb.drop_duplicates("k")
    mm = sa.merge(sb, on="k", how="outer", indicator=True)
    both = mm[mm["_merge"] == "both"]
    changed = both[both["qa"] != both["qb"]]
    flips = {
        "no_to_yes": int(((both["tb"] != "YES") & (both["ta"] == "YES")).sum()),
        "yes_to_no": int(((both["tb"] == "YES") & (both["ta"] != "YES")).sum()),
    }
    summary = {"same": int(len(both) - len(changed)), "changed": int(len(changed)),
               "added": int((mm["_merge"] == "left_only").sum()), "dropped": int((mm["_merge"] == "right_only").sum())}

    def mover(r, which):
        src, i = (a, int(r["ia"])) if which == "a" else (b, int(r["ib"]))
        x = src.iloc[i]
        return {"store": x["store"], "department": x["DEPARTMENT"], "article": x["ARTICLE_NAME"], "color": x.get("color", ""),
                "phase": x.get("supply_phase", ""), "base": float(r.get("qb", 0) or 0), "new": float(r.get("qa", 0) or 0),
                "delta": float((r.get("qa", 0) or 0) - (r.get("qb", 0) or 0)), "tag_base": r.get("tb", ""), "tag_new": r.get("ta", "")}
    ch = changed.assign(d=changed["qa"] - changed["qb"])
    up = [mover(r, "a") for _, r in ch.sort_values("d", ascending=False).head(15).iterrows()]
    down = [mover(r, "a") for _, r in ch.sort_values("d").head(15).iterrows()]

    pa, pb = params_for_file(new), params_for_file(base)
    fa, fb = _flat({"p": pa["params"], "q": pa["queries"], "g": pa["grid"]}), _flat({"p": pb["params"], "q": pb["queries"], "g": pb["grid"]})
    pdiff = [{"path": k, "base": fb.get(k), "new": fa.get(k)} for k in sorted(set(fa) | set(fb)) if fa.get(k) != fb.get(k)]
    return {"new": new, "base": base, "dim": dim, "dims": [d for d in DIMS if d in a.columns],
            "totals_new": ta, "totals_base": tb, "groups": groups, "summary": summary, "flips": flips,
            "up": up, "down": down, "param_diff": pdiff, "params_exact": pa["exact"] and pb["exact"]}
