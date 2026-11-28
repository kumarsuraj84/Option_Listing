"""Compare two allocation runs — by default the selected run against the run
before it — at either level:

  * the final result file (what survives filters and joins), or
  * one engine's requirement table (mc_req, barcode_req, …) before any join,
    from the per-run archive in req_archive.py.

Rows are matched on a hash of the grain's key columns. Group totals are computed
per file independently, so rows present in only one run (a filter changed, a
barcode appeared) are counted in the totals and reported as added/dropped.
"""
from __future__ import annotations
import pandas as pd

import numpy as np

from . import journey, snapshots, logging_util, req_archive
import config as app_config

MOVERS_PER_MEASURE = 10   # per status (changed / added / dropped), per measure

# ------------------------------------------------------------------ final table
FINAL_MEASURES = ["ELIGIBLE_QTY", "BAR_REQ", "MC_REQ", "ARTICLE_REQ", "MRP_REQ",
                  "OPTION_REQ", "SPARKY_REQ", "SZ_REQ", "TABLE_REQ"]
FINAL_DIMS = ["DEPARTMENT", "ATTRIBUTE1", "ARTICLE_NAME", "DIVISION", "SECTION", "DISPLAY_TYPE",
              "MRP", "SEASON", "SZ_GRP", "COLOR",
              "CAT1", "CAT2", "CAT3", "CAT4", "CAT5", "CAT6",
              "DESC1", "DESC3", "DESC4", "DESC5", "DESC6", "TABLE_NO",
              "ALLOCATION_OPTION", "OPTION_LEVEL", "PERIOD", "LIFE_CYCLE", "BARCODE",
              "STORE_GRADE", "CLUSTER_TYPE", "STATE", "DISTRICT", "CITY_NAME",
              "REGION_TYPE", "FESTIVAL_GROUPING", "STORE_NAME"]
FINAL_KEYS = ["BARCODE", "STORE_NAME"]

# ----------------------------------------------------------- requirement tables
STORE_DIMS = ["STORE_GRADE", "CLUSTER_TYPE", "STATE", "DISTRICT", "CITY_NAME",
              "REGION_TYPE", "FESTIVAL_GROUPING"]
ITEM_DIMS = ["DEPARTMENT", "ARTICLE_NAME", "ATTRIBUTE1", "SECTION", "DIVISION",
             "DISPLAY_TYPE", "MRP", "CAT2", "SEASON"]          # barcode_req only
_PBS_COLS = {"REQ": "sum", "FNL_PBS": "sum", "PBS": "sum", "PBS_ACHV": "sum",
             "ADJ_TTL_STK_Q": "sum", "TTL_STK_Q": "sum", "EXCESS": "sum", "SL_7D_Q": "sum",
             "FILL_RATE": "mean", "PBS_FILL": "mean"}
_ART_DIMS = ["DEPARTMENT", "ATTRIBUTE1", "DIVISION", "SECTION", "DISPLAY_TYPE", "MC_LISTING", "STORE_NAME"]

TABLES = {
    "mc_req": {"label": "MC_REQ table", "keys": ["STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE"],
               "dims": _ART_DIMS, "store_dims": True, "item_dims": False, "measures": _PBS_COLS},
    "article_req": {"label": "ARTICLE_REQ table", "keys": ["STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE", "ARTICLE_NAME"],
                    "dims": _ART_DIMS + ["ARTICLE_NAME"], "store_dims": True, "item_dims": False,
                    "measures": _PBS_COLS},
    "mrp_req": {"label": "MRP_REQ table", "keys": ["STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE", "ARTICLE_NAME", "MRP"],
                "dims": _ART_DIMS + ["ARTICLE_NAME", "MRP"], "store_dims": True, "item_dims": False,
                "measures": {**_PBS_COLS, "SL_2W_Q": "sum"}},
    "barcode_req": {"label": "BAR_REQ table", "keys": ["ICODE", "STORE_NAME"],
                    "dims": ["FNL_LIST", "STORE_NAME", "ICODE"], "store_dims": True, "item_dims": True,
                    "measures": {"REQ": "sum", "PBS": "sum", "SL_PBS": "sum", "LAST_WK_SL": "sum",
                                 "TTL_STK_Q": "sum"}},
    "option_req": {"label": "OPTION_REQ table",
                   "keys": ["STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE", "MRP", "OPTION_LEVEL", "ALLOCATION_OPTION"],
                   "dims": ["DEPARTMENT", "DISPLAY_TYPE", "MRP", "OPTION_LEVEL", "ALLOCATION_OPTION", "STORE_NAME"],
                   "store_dims": True, "item_dims": False,
                   "measures": {"OPTION_REQ": "sum", "OPTION_PBS": "sum", "PBS": "sum",
                                "TTL_STK_Q_ADJ": "sum", "TTL_STK_Q": "sum"}},
    "sparky_req": {"label": "SPARKY_REQ table", "keys": ["STORE_NAME", "DEPARTMENT", "ARTICLE_NAME", "CAT4"],
                   "dims": ["DEPARTMENT", "ARTICLE_NAME", "CAT4", "PBS_SOURCE", "REF_STORE", "STORE_NAME"],
                   "store_dims": True, "item_dims": False,
                   "measures": {"SPARKY_REQ": "sum", "SPARKY_PBS": "sum", "MAX_SLQ": "sum",
                                "TTL_STK_Q": "sum", "MTD_SL_Q": "sum", "LM_SL_Q": "sum"}},
    "size_req": {"label": "SZ_REQ table", "keys": ["STORE_NAME", "ARTICLE_NAME", "DISPLAY_TYPE", "CAT4", "DEPARTMENT"],
                 "dims": ["DEPARTMENT", "ATTRIBUTE1", "ARTICLE_NAME", "DIVISION", "SECTION", "DISPLAY_TYPE", "CAT4",
                          "STORE_GRADE", "STATE", "DISTRICT", "STORE_NAME"],
                 "store_dims": True, "item_dims": False,
                 "measures": {"SZ_REQ": "sum", "SZ_PBS": "sum", "FNL_PBS": "sum", "TTL": "sum",
                              "STK": "sum", "MTD": "sum", "LM": "sum"}},
}
TABLE_LIST = [{"key": "final", "label": "Final result"}] + [
    {"key": k, "label": v["label"]} for k, v in TABLES.items()]


# ------------------------------------------------------------------- helpers
def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.astype(str).str.strip(), errors="coerce")


def _f(x):
    return None if x is None or pd.isna(x) else round(float(x), 4)


def _hash(df: pd.DataFrame, keys: list[str]) -> pd.Series:
    return pd.util.hash_pandas_object(df[keys], index=False)


def _label_dim(s: pd.Series) -> pd.Series:
    return s.astype(object).where(s.notna() & (s.astype(object) != ""), "(blank)")


def previous_run(files: list[dict], new_meta: dict, need_archive: bool = False) -> dict | None:
    """Newest earlier run of the same kind (sorted vs final). For the final
    table it needs rows; for a requirement table it needs an archive."""
    if need_archive:
        # The final_ and sorted_ files of one run share one archive (written in the
        # same instant), so skip anything archived within a minute of the new run.
        new_created = (req_archive.manifest_for(new_meta["name"]) or {}).get("created")
        for f in files:                              # newest first, either kind
            if f["id"] == new_meta["id"] or not f.get("archived") or f["mtime"] >= new_meta["mtime"] + 1:
                continue
            created = (req_archive.manifest_for(f["name"]) or {}).get("created")
            if new_created is not None and created is not None and abs(created - new_created) < 60:
                continue
            return f
        return None
    for f in files:                                  # newest first
        if (f["id"] != new_meta["id"] and f["kind"] == new_meta["kind"] and f["mtime"] < new_meta["mtime"]
                and (f.get("rows") or 0) > 0):
            return f
    return None


# ---------------------------------------------------------------- shared core
def _core(b: pd.DataFrame, n: pd.DataFrame, dim: str, measures: dict[str, str]):
    """b / n: frames with `_k` (row key hash), `dim` (display-ready strings) and
    numeric measure columns. Returns (summary, pivot, movers_raw) where
    movers_raw[m][status] is a list of dicts carrying the row's `_k`."""
    same = b is n
    ms = list(measures)

    def grouped(df):
        return df.groupby(dim, sort=False, observed=True).agg(
            rows=("_k", "size"), **{m: (m, how) for m, how in measures.items()})
    gb = grouped(b)
    gn = gb if same else grouped(n)
    idx = gb.index.union(gn.index)
    gb2, gn2 = gb.reindex(idx).fillna(0), gn.reindex(idx).fillna(0)
    pivot = []
    arr_b = {m: gb2[m].to_numpy() for m in ms}
    arr_n = {m: gn2[m].to_numpy() for m in ms}
    rb, rn = gb2["rows"].to_numpy(), gn2["rows"].to_numpy()
    for i, g in enumerate(idx):
        pivot.append({"group": str(g), "rows_base": int(rb[i]), "rows_new": int(rn[i]),
                      "m": {m: {"base": _f(arr_b[m][i]), "new": _f(arr_n[m][i])} for m in ms}})

    def total(df, m):
        return df[m].sum() if measures[m] == "sum" else df[m].mean()

    if same:
        summary = {"rows_base": len(b), "rows_new": len(n), "matched": len(n), "added": 0, "dropped": 0,
                   "m": {m: {"base": _f(total(b, m)), "new": _f(total(n, m)), "changed_rows": 0} for m in ms}}
        return summary, pivot, {m: {"changed": [], "added": [], "dropped": []} for m in ms}

    mg = b[["_k"] + ms].merge(n[["_k"] + ms], on="_k", how="outer", suffixes=("_b", "_n"), indicator=True)
    both = mg["_merge"] == "both"
    summary = {"rows_base": len(b), "rows_new": len(n), "matched": int(both.sum()),
               "added": int((mg["_merge"] == "right_only").sum()),
               "dropped": int((mg["_merge"] == "left_only").sum()), "m": {}}
    movers = {}
    for m in ms:
        vb, vn = mg[f"{m}_b"], mg[f"{m}_n"]
        delta = vn.fillna(0) - vb.fillna(0)
        nz = delta.abs() > 1e-9
        summary["m"][m] = {"base": _f(total(b, m)), "new": _f(total(n, m)),
                           "changed_rows": int((both & nz).sum())}
        moved = mg[nz].assign(_d=delta[nz])
        moved = moved.reindex(moved["_d"].abs().sort_values(ascending=False).index)
        moved = moved.groupby("_merge", observed=True, sort=False).head(MOVERS_PER_MEASURE)
        items = {"changed": [], "added": [], "dropped": []}
        names = {"both": "changed", "right_only": "added", "left_only": "dropped"}
        for k, st, b_, n_, d_ in zip(moved["_k"].tolist(), moved["_merge"].astype(str).tolist(),
                                     moved[f"{m}_b"].tolist(), moved[f"{m}_n"].tolist(), moved["_d"].tolist()):
            status = names[st]
            items[status].append({"status": status, "base": _f(b_), "new": _f(n_), "delta": _f(d_), "_k": k})
        movers[m] = items
    return summary, pivot, movers


def _attach_labels(movers: dict, b: pd.DataFrame, n: pd.DataFrame, label_fn) -> None:
    """Fill `label` / `sub` on the few top movers only, from n (else b)."""
    ks = {it["_k"] for per in movers.values() for lst in per.values() for it in lst}
    if not ks:
        return
    lookup = {}
    ks_arr = np.array(sorted(ks), dtype=np.uint64)
    for df in (b, n):                      # n second: wins where a row is in both
        sub = df[df["_k"].isin(ks_arr)]
        for rec in sub.to_dict("records"):
            lookup[rec["_k"]] = rec
    for per in movers.values():
        for lst in per.values():
            for it in lst:
                it["label"], it["sub"] = label_fn(lookup.get(it["_k"], {}))


def _params_between(base_meta: dict, new_meta: dict, current_cfg: dict):
    cb = snapshots.config_for_file(base_meta["name"], base_meta["mtime"], current_cfg)
    cn = snapshots.config_for_file(new_meta["name"], new_meta["mtime"], current_cfg)
    strip = lambda c: {k: v for k, v in c.items() if k not in snapshots.HIDDEN_SECTIONS}
    diffs = logging_util.diff_config(strip(cb["cfg"]), strip(cn["cfg"]))
    return cb, cn, [{"path": d["path"], "base": d["from"], "new": d["to"]} for d in diffs]


def _envelope(base_meta, new_meta, defaulted, table, dim, dims, measures, summary, pivot, movers,
              cb, cn, params, extra=None):
    meta = lambda m, c: {k: m[k] for k in ("id", "name", "kind", "mtime", "rows")} | {"exact": c["exact"]}
    out = {"base": meta(base_meta, cb), "new": meta(new_meta, cn), "defaulted_baseline": defaulted,
           "table": table, "tables": TABLE_LIST, "dim": dim, "dims": dims, "measures": list(measures),
           "agg": dict(measures), "summary": summary, "pivot": pivot, "movers": movers,
           "param_changes": params, "approximate": not (cb["exact"] and cn["exact"])}
    out.update(extra or {})
    return out


# ------------------------------------------------------------------ final table
def compare(new_id: str, base_id: str | None, dim: str, current_cfg: dict) -> dict:
    files = journey.list_result_files()
    by_id = {f["id"]: f for f in files}
    new_meta = by_id.get(new_id)
    if not new_meta:
        raise FileNotFoundError(f"unknown results file: {new_id}")
    defaulted = not base_id
    base_meta = previous_run(files, new_meta) if defaulted else by_id.get(base_id)
    if not base_meta:
        raise ValueError("There is no earlier run to compare against yet."
                         if defaulted else f"unknown baseline file: {base_id}")
    dim = dim or "DEPARTMENT"
    if dim not in FINAL_DIMS:
        raise ValueError(f"group-by must be one of {', '.join(FINAL_DIMS)}")

    new_df = journey.load_results(new_meta["id"])
    base_df = journey.load_results(base_meta["id"])
    for name, df in (("new", new_df), ("baseline", base_df)):
        miss = [c for c in FINAL_KEYS + [dim] if c not in df.columns]
        if miss:
            raise ValueError(f"{name} file is missing column(s): {', '.join(miss)}")
    measures = {m: "sum" for m in FINAL_MEASURES if m in new_df.columns and m in base_df.columns}
    extra_id = [c for c in ("DEPARTMENT", "ARTICLE_NAME") if c in new_df.columns and c in base_df.columns]

    def prep(df):
        cols = list(dict.fromkeys(FINAL_KEYS + [dim] + extra_id + list(measures)))
        out = df[cols].copy()
        for c in FINAL_KEYS:
            out[c] = out[c].str.strip()
        for m in measures:
            out[m] = _num(out[m])
        out[dim] = _label_dim(out[dim])
        out["_k"] = _hash(out, FINAL_KEYS)
        return out.drop_duplicates("_k")

    b, n = prep(base_df), prep(new_df)
    summary, pivot, movers = _core(b, n, dim, measures)
    _attach_labels(movers, b, n, lambda r: (f"{r.get('BARCODE', '')} × {r.get('STORE_NAME', '')}",
                                            r.get("DEPARTMENT", "")))

    new_full = new_df.copy()
    new_full["_k"] = _hash(new_full.assign(**{c: new_full[c].str.strip() for c in FINAL_KEYS}), FINAL_KEYS)
    new_full = new_full.drop_duplicates("_k").set_index("_k")
    for per in movers.values():
        for status, lst in per.items():
            for it in lst:
                k = np.uint64(it["_k"])
                if status != "dropped" and k in new_full.index:
                    it["row"] = new_full.loc[k].to_dict()
                it.pop("_k", None)

    cb, cn, params = _params_between(base_meta, new_meta, current_cfg)
    dims = [c for c in FINAL_DIMS if c in new_df.columns and c in base_df.columns]
    return _envelope(base_meta, new_meta, defaulted, "final", dim, dims, measures, summary, pivot, movers,
                     cb, cn, params)


# ------------------------------------------------------------- requirement table
def _load_table(key: str, sha: str, spec: dict, dim: str) -> pd.DataFrame:
    path = req_archive.table_path(key, sha)
    if path is None:
        raise ValueError(f"The archived {spec['label']} for this run was pruned (only the last "
                         f"{req_archive.KEEP} versions are kept).")
    header = pd.read_csv(path, nrows=0).columns
    own_dims = [c for c in spec["dims"] if c in header]
    need = list(dict.fromkeys(spec["keys"] + ([dim] if dim in header else []) +
                              [m for m in spec["measures"] if m in header]))
    strcols = [c for c in need if c not in spec["measures"]]
    df = pd.read_csv(path, usecols=need, keep_default_na=False, na_values=[""],
                     dtype={c: "category" for c in strcols})
    if dim not in header:                      # dimension joined from reference data
        df[dim] = _external_dim(df, dim, spec)
    df["_k"] = _hash(df, spec["keys"])
    df[dim] = _label_dim(df[dim])
    return df.drop_duplicates("_k")


def _external_dim(df: pd.DataFrame, dim: str, spec: dict) -> pd.Series:
    M1 = app_config.OUTPUT_DIR / "module1"
    if dim in STORE_DIMS:
        sm = pd.read_csv(M1 / "store_master.csv", usecols=["STORE_NAME", dim], dtype=str, keep_default_na=False)
        mapping = dict(zip(sm["STORE_NAME"], sm[dim]))
        return df["STORE_NAME"].astype(object).map(mapping)
    if dim in ITEM_DIMS and spec["item_dims"]:
        it = pd.read_csv(M1 / "barcode_stock_raw.csv", usecols=["ICODE", dim], dtype=str, keep_default_na=False)
        return df["ICODE"].astype(object).map(dict(zip(it["ICODE"], it[dim])))
    raise ValueError(f"cannot group {spec['label']} by {dim}")


def _table_dims(spec: dict) -> list[str]:
    dims = list(spec["dims"])
    if spec["item_dims"]:                       # barcode table: product attributes first
        dims = ITEM_DIMS + [d for d in dims if d not in ITEM_DIMS]
    if spec["store_dims"]:
        dims += [d for d in STORE_DIMS if d not in dims]
    return dims


def compare_table(new_id: str, base_id: str | None, table: str, dim: str, current_cfg: dict) -> dict:
    spec = TABLES.get(table)
    if not spec:
        raise ValueError(f"unknown table: {table}")
    files = journey.list_result_files()
    by_id = {f["id"]: f for f in files}
    new_meta = by_id.get(new_id)
    if not new_meta:
        raise FileNotFoundError(f"unknown results file: {new_id}")
    if not new_meta.get("archived"):
        raise ValueError("This run has no archived requirement tables — archiving started with the first run "
                         "after this feature was added. Run once more, then compare.")
    defaulted = not base_id
    base_meta = previous_run(files, new_meta, need_archive=True) if defaulted else by_id.get(base_id)
    if not base_meta:
        raise ValueError("There is no earlier run with archived requirement tables yet — run once more "
                         "after your change and this comparison will fill in."
                         if defaulted else f"unknown baseline file: {base_id}")
    if not base_meta.get("archived"):
        raise ValueError(f"{base_meta['name']} has no archived requirement tables.")
    dims = _table_dims(spec)
    dim = dim or dims[0]
    if dim not in dims:
        raise ValueError(f"group-by must be one of {', '.join(dims)}")

    sha_b = (req_archive.manifest_for(base_meta["name"]) or {}).get("tables", {}).get(table)
    sha_n = (req_archive.manifest_for(new_meta["name"]) or {}).get("tables", {}).get(table)
    if not sha_b or not sha_n:
        raise ValueError(f"{spec['label']} was not archived for one of these runs.")

    n = _load_table(table, sha_n, spec, dim)
    b = n if sha_b == sha_n else _load_table(table, sha_b, spec, dim)
    measures = {m: how for m, how in spec["measures"].items() if m in n.columns and m in b.columns}
    for df in {id(b): b, id(n): n}.values():
        for m in measures:
            df[m] = pd.to_numeric(df[m], errors="coerce")

    summary, pivot, movers = _core(b, n, dim, measures)
    keys = spec["keys"]
    _attach_labels(movers, b, n, lambda r: (" · ".join(str(r.get(k, "")) for k in keys), ""))
    for per in movers.values():
        for lst in per.values():
            for it in lst:
                it.pop("_k", None)

    cb, cn, params = _params_between(base_meta, new_meta, current_cfg)
    last = previous_run(files, new_meta, need_archive=True)
    return _envelope(base_meta, new_meta, defaulted, table, dim, dims, measures, summary, pivot, movers,
                     cb, cn, params, {"unchanged": sha_b == sha_n, "key_cols": keys,
                                      "last_run": {"id": last["id"], "name": last["name"]} if last else None})
