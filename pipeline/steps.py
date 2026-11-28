"""Business-logic steps of the allocation base-file build.

Each filter step ANNOTATES the grid with a Y/N column instead of dropping
rows; a final filter step slices to the passing rows. The runner emits
step progress; the exporter writes both the annotated grid and the base.

CAT6 / MC-listing / CLR-concept filters are driven by pipeline_config.json
(match columns + enabled flag) via `annotate_match_filter` — edit the config
to change join columns or table names; no code change needed. Disabling a
filter marks its column "SKIPPED" and the final PASS rule treats SKIPPED as
always-pass, so a disabled filter becomes a transparent pass-through.
"""
from __future__ import annotations
import pandas as pd
import numpy as np


# ---------------- Step: enrich GRC with item master ----------------
# GRC in DB gives only (BARCODE, GRC_Q). We need item attributes
# (DEPARTMENT, DISPLAY_TYPE, ARTICLE_NAME, MRP, CAT6, CONCEPT_NEW, DIVISION, ATTRIBUTE1, ...)
# to run the filters. Item master's ICODE == GRC's BARCODE.
ITEM_COLS_NEEDED = [
    "ICODE", "ATTRIBUTE1", "DIVISION", "SECTION", "DEPARTMENT",
    "DISPLAY_TYPE", "ARTICLE_NAME", "MRP", "CAT1", "CAT2", "CAT3",
    "CAT4", "CAT5", "CAT6", "DESC1", "DESC2", "DESC3", "DESC4",
    "DESC5", "DESC6", "COLOR", "CONCEPT_NEW", "SZ_GRP", "SEASON",
    "TABLE_NO",
]

# Fixed annotation column names (block / manual / pass are not config-driven)
COL_BLOCK = "BLOCKED"
COL_MANUAL = "MANUAL_EXCLUDE"
COL_PASS = "PASS"

SKIPPED = "SKIPPED"   # marker value for a disabled filter — always counts as pass


def enrich_grc(grc: pd.DataFrame, item_master: pd.DataFrame) -> pd.DataFrame:
    """Return one row per GRC barcode with item-master fields joined in."""
    keep = [c for c in ITEM_COLS_NEEDED if c in item_master.columns]
    im = item_master[keep].drop_duplicates(subset=["ICODE"])
    grc = grc.copy()
    grc["GRC_Q"] = pd.to_numeric(grc["GRC_Q"], errors="coerce").fillna(0)
    grc = grc.groupby("BARCODE", as_index=False)["GRC_Q"].sum()
    return grc.merge(im, left_on="BARCODE", right_on="ICODE", how="left")


# ---------------- Step: active-store universe ----------------
def active_stores(store_master: pd.DataFrame) -> pd.DataFrame:
    sm = store_master.copy()
    if "STORE_STATUS" in sm.columns:
        sm = sm[sm["STORE_STATUS"].str.upper() == "ACTIVE"]
    if "STORE_TYPE" in sm.columns:
        sm = sm[sm["STORE_TYPE"].str.upper().str.contains("STORE", na=False)]
    cols = [c for c in [
        "SITE_CODE", "STORE_NAME", "CLUSTER_TYPE", "STATE",
        "CITY_NAME", "DISTRICT", "STORE_GRADE", "FESTIVAL_GROUPING", "REGION_TYPE",
    ] if c in sm.columns]
    return sm[cols].drop_duplicates()


# ---------------- Step: enrich grid with lifecycle ----------------
def enrich_lifecycle(grid: pd.DataFrame, lifecycle: pd.DataFrame, spec: dict) -> pd.DataFrame:
    """Left-join the lifecycle table onto the grid using the join pairs in
    `spec` (from config.enrichments.lifecycle), and add columns listed in
    spec["add_cols"] to every row. Rows with no lifecycle match get the
    per-column defaults from spec["defaults"] (empty string if not set).
    Disabled → adds the columns filled with defaults, no join.
    """
    grid = grid.copy()
    add_cols = list(spec.get("add_cols") or [])
    defaults = spec.get("defaults") or {}

    if not spec.get("enabled", True):
        for col in add_cols:
            grid[col] = defaults.get(col, "")
        return grid

    match = spec.get("match") or []
    left_cols  = [m["grid_col"] for m in match]
    right_cols = [m["ref_col"]  for m in match]

    missing_left  = [c for c in left_cols  if c not in grid.columns]
    missing_right = [c for c in right_cols if c not in lifecycle.columns]
    if not match or missing_left or missing_right:
        for col in add_cols:
            grid[col] = defaults.get(col, "")
        return grid

    avail_add = [c for c in add_cols if c in lifecycle.columns]
    keep = list(dict.fromkeys(right_cols + avail_add))
    lc = lifecycle[keep].copy()

    for c in right_cols:
        lc[c] = lc[c].astype(str).str.strip()
    for c in left_cols:
        grid[c] = grid[c].astype(str).str.strip()

    lc = lc.drop_duplicates(subset=right_cols)
    merged = grid.merge(lc, how="left",
                        left_on=left_cols, right_on=right_cols,
                        suffixes=("", "_LC"))
    # Drop the ref-side join columns if they differ from grid-side names
    extra = [r for l, r in zip(left_cols, right_cols) if r != l and r in merged.columns]
    merged = merged.drop(columns=extra, errors="ignore")
    merged = merged.drop(columns=[c for c in merged.columns if c.endswith("_LC")], errors="ignore")

    for col in add_cols:
        default = defaults.get(col, "")
        if col not in merged.columns:
            merged[col] = default
        else:
            merged[col] = merged[col].fillna(default).replace("", default)
    return merged


# ---------------- Step: enrich grid with article grid ----------------
def enrich_article_grid(grid: pd.DataFrame, ag: pd.DataFrame, spec: dict) -> pd.DataFrame:
    """Left-join the article grid onto the grid using spec["match"] pairs,
    adding spec["add_cols"] (MIN_VALUE, MAX_VALUE by default).
    Rows with no match get empty strings. Disabled → adds empty columns.
    """
    grid = grid.copy()
    add_cols = list(spec.get("add_cols") or [])

    if not spec.get("enabled", True):
        for col in add_cols:
            grid[col] = ""
        return grid

    match = spec.get("match") or []
    left_cols  = [m["grid_col"] for m in match]
    right_cols = [m["ref_col"]  for m in match]

    missing_left  = [c for c in left_cols  if c not in grid.columns]
    missing_right = [c for c in right_cols if c not in ag.columns]
    if not match or missing_left or missing_right:
        for col in add_cols:
            grid[col] = ""
        return grid

    keep = list(dict.fromkeys(right_cols + [c for c in add_cols if c in ag.columns]))
    ref  = ag[keep].copy()
    ref  = ref.drop_duplicates(subset=right_cols)

    for l, r in zip(left_cols, right_cols):
        grid[l] = grid[l].astype(str).str.strip()
        ref[r]  = ref[r].astype(str).str.strip()

    merged = grid.merge(ref, how="left",
                        left_on=left_cols, right_on=right_cols,
                        suffixes=("", "_AG"))
    extra = [r for l, r in zip(left_cols, right_cols) if r != l and r in merged.columns]
    merged = merged.drop(columns=extra, errors="ignore")
    merged = merged.drop(columns=[c for c in merged.columns if c.endswith("_AG")], errors="ignore")

    for col in add_cols:
        if col not in merged.columns:
            merged[col] = ""
        else:
            merged[col] = merged[col].fillna("")
    return merged


# ---------------- Step: compute ALLOCATION_OPTION ----------------
def compute_allocation_option(grid: pd.DataFrame, spec: dict) -> pd.DataFrame:
    """Read spec['source_col'] (comma-separated tokens per row); each token is
    treated as a grid column name (after applying spec['aliases']) whose value
    is fetched and joined with spec['separator'] into spec['out_col'].
    A row where no token resolves to a real column keeps the source string
    as-is (e.g. "INACTIVE"). Disabled → out_col filled empty.
    """
    grid = grid.copy()
    source_col = spec.get("source_col", "OPTION_LEVEL")
    out_col    = spec.get("out_col", "ALLOCATION_OPTION")
    separator  = spec.get("separator", " | ")
    aliases    = spec.get("aliases") or {}

    if not spec.get("enabled", True) or source_col not in grid.columns:
        grid[out_col] = ""
        return grid

    out = pd.Series("", index=grid.index, dtype=object)
    for src_val, idx in grid.groupby(source_col).groups.items():
        cols = [c.strip() for c in str(src_val).split(",")]
        resolved = [aliases.get(c, c) for c in cols]
        any_found = any(c in grid.columns for c in resolved)
        if not any_found:
            out.loc[idx] = str(src_val)
        else:
            frames = []
            for c in resolved:
                if c in grid.columns:
                    frames.append(grid.loc[idx, c].astype(str).fillna(""))
                else:
                    frames.append(pd.Series("", index=idx, name=c))
            out.loc[idx] = pd.concat(frames, axis=1).agg(separator.join, axis=1).values

    grid[out_col] = out
    return grid


# ---------------- Step: barcode × store grid ----------------
def barcode_store_grid(grc_enriched: pd.DataFrame, stores: pd.DataFrame) -> pd.DataFrame:
    a = grc_enriched.copy()
    b = stores.copy()
    a["_k"] = 1
    b["_k"] = 1
    grid = a.merge(b, on="_k", suffixes=("", "_STORE")).drop(columns=["_k"])
    return grid


# ---------------- Step: join a requirement table ----------------
def join_requirement(grid: pd.DataFrame, req_df: pd.DataFrame,
                     join_pairs: list, req_col: str, out_col: str,
                     extra_cols: list | None = None) -> pd.DataFrame:
    """Left-join a requirement table onto the grid, adding `out_col`.

    join_pairs : list of (grid_col, req_table_col) tuples defining the join keys.
    req_col    : column in req_df that holds the requirement value.
    out_col    : name of the new column added to grid (may differ from req_col).
    extra_cols : optional list of additional columns from req_df to carry into grid.

    Rows with no match get an empty string. Silently skips (fills empty) if any
    join column is missing on either side.
    """
    grid = grid.copy()
    left_cols  = [l for l, r in join_pairs]
    right_cols = [r for l, r in join_pairs]

    missing_grid = [c for c in left_cols              if c not in grid.columns]
    missing_req  = [c for c in right_cols + [req_col] if c not in req_df.columns]
    if missing_grid or missing_req:
        grid[out_col] = ""
        if extra_cols:
            for ec in extra_cols:
                grid[ec] = ""
        return grid

    # Keep join cols + value col + any requested extra columns from the ref table.
    # Filter extra_cols to only those actually present so callers don't have to.
    live_extras = [c for c in (extra_cols or []) if c in req_df.columns and c != req_col]
    keep = list(dict.fromkeys(right_cols + [req_col] + live_extras))
    ref  = req_df[keep].copy().rename(columns={req_col: out_col})

    keys = [f"__key{i}" for i in range(len(join_pairs))]
    for k, (l, r) in zip(keys, join_pairs):
        grid[k] = _norm_key(grid[l])
        ref[k]  = _norm_key(ref[r])
    ref = ref[keys + [out_col] + live_extras].drop_duplicates(subset=keys)

    merged = grid.merge(ref, how="left", on=keys, suffixes=("", "_R"))
    merged[out_col] = merged[out_col].fillna("")
    for ec in live_extras:
        if ec in merged.columns:
            merged[ec] = merged[ec].fillna("")

    drop_r  = list(keys)
    drop_r += [c for c in merged.columns if c.endswith("_R") and c != out_col]
    merged  = merged.drop(columns=drop_r, errors="ignore")
    return merged


def _norm_key(s: pd.Series) -> pd.Series:
    """Join-key form of a column: trimmed string with a trailing '.0' dropped,
    so '1000.0' (float text from Oracle) matches '1000' (int text)."""
    return s.astype(str).str.strip().str.replace(r"^(-?\d+)\.0+$", r"\1", regex=True)


# ---------------- Generic config-driven match filter ----------------
def annotate_match_filter(grid: pd.DataFrame, ref_df: pd.DataFrame, spec: dict) -> pd.DataFrame:
    """Annotate `grid` with a Y/N-style column per `spec` (from pipeline_config.json):
        spec = {
          "enabled": bool,
          "out_col": "CAT6_LIST",
          "match": [{"grid_col": "CAT6", "ref_col": "CAT6"}, ...],
          "value_col": "CAT6_LIST",
          "pass_values": ["Y"],
          "default_value": "N",
        }
    If disabled, or the configured columns don't exist on either side, the
    column is filled with SKIPPED (always treated as pass by compute_pass)
    rather than silently failing every row.
    """
    grid = grid.copy()
    out_col = spec["out_col"]

    if not spec.get("enabled", True):
        grid[out_col] = SKIPPED
        return grid

    left_cols = [m["grid_col"] for m in spec["match"]]
    right_cols = [m["ref_col"] for m in spec["match"]]
    value_col = spec["value_col"]

    missing_left = [c for c in left_cols if c not in grid.columns]
    missing_right = [c for c in right_cols + [value_col] if c not in ref_df.columns]
    if missing_left or missing_right:
        grid[out_col] = SKIPPED
        return grid

    ref = ref_df[right_cols + [value_col]].copy()
    ref[value_col] = ref[value_col].astype(str).str.upper()

    keys = [f"__key{i}" for i in range(len(left_cols))]
    for k, lc, rc in zip(keys, left_cols, right_cols):
        grid[k] = _norm_key(grid[lc])
        ref[k] = _norm_key(ref[rc])
    ref = ref[keys + [value_col]].drop_duplicates(subset=keys)

    merged = grid.merge(ref, how="left", on=keys, suffixes=("", "_REF"))
    merged[out_col] = merged[value_col].fillna(spec["default_value"])

    drop_cols = list(keys)
    if value_col != out_col and value_col in merged.columns and value_col not in left_cols:
        drop_cols.append(value_col)
    merged = merged.drop(columns=[c for c in drop_cols if c != out_col], errors="ignore")
    merged = merged.drop(columns=[c for c in merged.columns if c.endswith("_REF")], errors="ignore")
    return merged


# ---------------- Annotation: block filter ----------------
def annotate_block(grid: pd.DataFrame, block: pd.DataFrame, enabled: bool = True) -> pd.DataFrame:
    """Add column BLOCKED (Y/N/SKIPPED).

    For each block row where HOLD_LIST='N' (active), block the store-item if:
      - store matches ST_NM, AND
      - for every field in HOLD_FIELDS (comma-separated), the grid's value for
        that field equals the block row's own column value if present, else HOLD_ITEM.
    """
    grid = grid.copy()
    if not enabled:
        grid[COL_BLOCK] = SKIPPED
        return grid

    grid[COL_BLOCK] = "N"
    if block.empty:
        return grid
    active = block[block["HOLD_LIST"].str.upper() == "N"]
    if active.empty:
        return grid

    for _, rule in active.iterrows():
        fields = [f.strip() for f in rule["HOLD_FIELDS"].split(",")]
        mask = grid["STORE_NAME"] == rule["ST_NM"]
        for f in fields:
            if f in active.columns and pd.notna(rule.get(f)) and rule.get(f) != "":
                target = rule[f]
            else:
                target = rule["HOLD_ITEM"]
            if f not in grid.columns:
                mask = mask & False
                break
            mask = mask & (grid[f].astype(str) == str(target))
        grid.loc[mask, COL_BLOCK] = "Y"
    return grid


# ---------------- Annotation: manual filters ----------------
def annotate_manual(grid: pd.DataFrame, rules: list[dict]) -> pd.DataFrame:
    """Add column MANUAL_EXCLUDE (Y/N) — Y if row matches any exclusion rule.
    Empty `rules` = feature not used, everything gets N (equivalent to disabled).
    """
    grid = grid.copy()
    grid[COL_MANUAL] = "N"
    rules = [r for r in rules if any(v for v in r.values())]
    if not rules:
        return grid

    drop_mask = pd.Series(False, index=grid.index)
    for rule in rules:
        m = pd.Series(True, index=grid.index)
        for col, val in rule.items():
            if not val:
                continue
            if col not in grid.columns:
                m = pd.Series(False, index=grid.index)
                break
            m = m & (grid[col].astype(str).str.upper() == str(val).upper())
        drop_mask = drop_mask | m
    grid.loc[drop_mask, COL_MANUAL] = "Y"
    return grid


# ---------------- Step: compute ELIGIBLE_QTY ----------------
def compute_eligible_qty(grid: pd.DataFrame, spec: dict) -> pd.DataFrame:
    """ELIGIBLE_QTY = min(<fixed_reqs...>, <third req>).

    The third req is picked PER ROW by walking spec['priority_rules'] top to
    bottom — the first rule whose `when` clause matches wins and its req_col
    is used (same clause shape as the CAT6 rules engine — see _clause_mask).
    A row matched by no rule falls back to spec['default_req'].
    Left blank if any of the three required values is missing/non-numeric,
    or no req_col could be resolved for that row. Disabled → blank.
    """
    grid = grid.copy()
    out_col     = spec.get("out_col", "ELIGIBLE_QTY")
    fixed_reqs  = list(spec.get("fixed_reqs") or [])
    rules       = list(spec.get("priority_rules") or [])
    default_req = spec.get("default_req") or None

    if not spec.get("enabled", True):
        grid[out_col] = ""
        return grid

    all_req_cols = list(dict.fromkeys(
        fixed_reqs + [r["req_col"] for r in rules] + ([default_req] if default_req else [])
    ))
    missing = [c for c in all_req_cols if c not in grid.columns]
    if missing:
        grid[out_col] = ""
        return grid

    numerics = {c: pd.to_numeric(grid[c], errors="coerce") for c in all_req_cols}
    fixed_frame = pd.concat([numerics[c] for c in fixed_reqs], axis=1) if fixed_reqs else None

    # Which REQ column is the "third" value for each row — first matching
    # priority rule wins; every other row falls back to default_req (None if
    # not configured, which leaves those rows blank).
    third_col = pd.Series(default_req, index=grid.index, dtype=object)
    resolved = pd.Series(False, index=grid.index)
    for rule in rules:
        mask = _clause_mask(grid, rule["when"]) & ~resolved
        third_col.loc[mask] = rule["req_col"]
        resolved = resolved | mask

    out = pd.Series("", index=grid.index, dtype=object)
    for req_col, idx in third_col.groupby(third_col).groups.items():
        if not req_col or req_col not in numerics:
            continue
        parts = []
        if fixed_frame is not None:
            parts.append(fixed_frame.loc[idx])
        parts.append(numerics[req_col].loc[idx])
        combo = pd.concat(parts, axis=1)
        row_min = combo.min(axis=1, skipna=False)
        out.loc[idx] = row_min.where(row_min.notna(), "")

    # Conditional extra inputs: for rows matching `when`, ALSO include `add_reqs`
    # in the min() (e.g. LIFE_CYCLE = 'MC - MRP' -> MRP_REQ and ARTICLE_REQ too).
    for rule in (spec.get("extra_rules") or []):
        add = [c for c in (rule.get("add_reqs") or []) if c in grid.columns]
        if not add:
            continue
        mask = _clause_mask(grid, rule.get("when", {}))
        if not mask.any():
            continue
        cur = pd.to_numeric(out, errors="coerce")
        extras = pd.concat([pd.to_numeric(grid[c], errors="coerce") for c in add], axis=1)
        combo = pd.concat([cur, extras], axis=1).min(axis=1, skipna=False)
        out = out.where(~mask, combo.where(combo.notna(), ""))

    grid[out_col] = out
    return grid


# ---------------- Shared clause engine (CAT6 rules + ELIGIBLE_QTY priority rules) ----------------
# A clause matches when column `col`'s value satisfies `op`. Used both by the
# CAT6 rules engine (V_CAT6_LIST replacement) and by compute_eligible_qty's
# priority_rules.
#
# Clause shape:  {"col": <grid col>, "op": "eq"|"in"|"like"|"nonblank", ...}
#   - eq:       uses "value" (scalar)
#   - in:       uses "values" (list)
#   - like:     uses "value" (SQL-style pattern with %; case-insensitive)
#   - nonblank: no value needed — matches rows where the column is present
#               and not blank (used for "if TABLE_NO present" / "if ARTICLE_NAME present")
def _clause_mask(df: pd.DataFrame, clause: dict) -> pd.Series:
    col = clause.get("col")
    op  = (clause.get("op") or "eq").lower()
    if not col or col not in df.columns:
        return pd.Series(False, index=df.index)
    series = df[col].astype(str).str.upper()
    if op == "eq":
        return series == str(clause.get("value", "")).upper()
    if op == "in":
        vals = {str(v).upper() for v in (clause.get("values") or [])}
        return series.isin(vals)
    if op == "like":
        pattern = str(clause.get("value", "")).upper()
        regex = "^" + pattern.replace("%", ".*").replace("_", ".") + "$"
        return series.str.match(regex, na=False)
    if op == "nonblank":
        stripped = series.str.strip()
        return (stripped != "") & (stripped != "NAN") & (stripped != "NONE")
    return pd.Series(False, index=df.index)


def apply_cat6_rules(base_df: pd.DataFrame, rules_cfg: dict) -> pd.DataFrame:
    """Evaluate the config-defined CAT6 rules against `base_df` (the simple
    CAT6 × store cross-join). Returns a frame with CAT6, STORE_NAME, CAT6_LIST
    (Y/N) — same shape as the old V_CAT6_LIST view produced.
    """
    if not rules_cfg.get("enabled", True):
        # Rules disabled — caller uses the Oracle view fallback instead.
        return base_df

    default = rules_cfg.get("default", "N")
    rules = rules_cfg.get("rules") or []

    df = base_df.copy()
    if "CAT6" not in df.columns:
        df["CAT6_LIST"] = default
        return df

    cat6 = df["CAT6"].astype(str).str.upper()
    result = pd.Series(False, index=df.index)  # True = row will get "Y"

    for rule in rules:
        if rule.get("result", "Y") != "Y":
            continue  # non-Y results not supported (view only emits Y/N)
        cat6_in = {str(v).upper() for v in (rule.get("cat6_in") or [])}
        if not cat6_in:
            continue
        cat6_match = cat6.isin(cat6_in)
        if not cat6_match.any():
            continue

        clauses = rule.get("when_any") or []
        if not clauses:
            fires = cat6_match
        else:
            store_match = pd.Series(False, index=df.index)
            for c in clauses:
                store_match = store_match | _clause_mask(df, c)
            fires = cat6_match & store_match
        result = result | fires

    df["CAT6_LIST"] = result.map({True: "Y", False: default})
    # Emit just the columns Module 3's cat6 filter needs.
    keep_cols = [c for c in ("CAT6", "STORE_NAME", "CAT6_LIST") if c in df.columns]
    return df[keep_cols]


# ---------------- Step: SPARKY_REQ rules engine ----------------
# Python replication of CK_A2166.V_SPARKY_PBS_REQ. See pipeline_config.py's
# "sparky_rules" section for the formula and the reasoning behind each param.
def compute_sparky_req(sales: pd.DataFrame, stock: pd.DataFrame, item_mv: pd.DataFrame,
                        store_master: pd.DataFrame, spec: dict) -> pd.DataFrame:
    """Recompute SPARKY_REQ from raw sales/stock/item tables instead of the
    Oracle view.

    sales        : raw sparky_sales_raw rows (BARCODE, SITECODE, BILLDATE, CUSTOM_SL_Q)
    stock        : raw sparky_stock rows, already filtered to DIVISION=MENS/CAT2=SPARKY
                   (STORE_NAME, DEPARTMENT, ARTICLE_NAME, CAT4, LM_SL_Q, MTD_SL_Q, TTL_STK_Q, TO_Q)
    item_mv      : raw sparky_item_mv rows (ICODE, DIVISION, CAT2, DEPARTMENT, ARTICLE_NAME, CAT4)
    store_master : full store_master.csv (needs SITE_CODE, STORE_NAME, STORE_STATUS, REF_STORE)
    spec         : cfg["sparky_rules"] — lookback_weeks, pbs_multiplier, sales_window_days

    Returns one row per STORE_NAME × DEPARTMENT × ARTICLE_NAME × CAT4 with a
    SPARKY_REQ column, matching what the Oracle view + Module 5's sparky_req
    join expect.
    """
    weeks      = max(1, int(spec.get("lookback_weeks", 4)))
    multiplier = float(spec.get("pbs_multiplier", 45))
    window     = int(spec.get("sales_window_days", 30))
    wk_cols    = [f"WK{i}" for i in range(1, weeks + 1)]
    key_cols   = ["STORE_NAME", "DEPARTMENT", "ARTICLE_NAME", "CAT4"]

    # ----- Active/upcoming store universe with REF_STORE -----
    sm = store_master.copy()
    if "STORE_STATUS" in sm.columns:
        sm = sm[sm["STORE_STATUS"].astype(str).str.upper().isin(["ACTIVE", "UPCOMING_STORE"])]
    store_cols = [c for c in ("SITE_CODE", "STORE_NAME", "REF_STORE") if c in sm.columns]
    store_univ = sm[store_cols].drop_duplicates()
    if "REF_STORE" not in store_univ.columns:
        store_univ["REF_STORE"] = ""

    # ----- Item attributes, restricted to MENS/SPARKY (defensive — query already filters) -----
    im = item_mv.copy()
    if "DIVISION" in im.columns:
        im = im[im["DIVISION"].astype(str).str.upper() == "MENS"]
    if "CAT2" in im.columns:
        im = im[im["CAT2"].astype(str).str.upper() == "SPARKY"]
    im = im[[c for c in ("ICODE", "DEPARTMENT", "ARTICLE_NAME", "CAT4") if c in im.columns]]
    im = im.drop_duplicates(subset=["ICODE"]) if "ICODE" in im.columns else im

    # ----- BASE_DATA: sales joined to item attrs + store name, trimmed to the sales window -----
    base = sales.copy()
    base["CUSTOM_SL_Q"] = pd.to_numeric(base.get("CUSTOM_SL_Q"), errors="coerce").fillna(0)
    base["BILLDATE"] = pd.to_datetime(base.get("BILLDATE"), errors="coerce")
    base = base.merge(im, left_on="BARCODE", right_on="ICODE", how="inner")
    if "SITE_CODE" in store_univ.columns and "SITECODE" in base.columns:
        base = base.merge(store_univ[["SITE_CODE", "STORE_NAME"]],
                          left_on="SITECODE", right_on="SITE_CODE", how="inner")

    today = pd.Timestamp.now().normalize()
    days_ago = (today - base["BILLDATE"]).dt.days
    base = base[days_ago.between(0, window - 1, inclusive="both")] if window > 0 else base.iloc[0:0]
    days_ago = (today - base["BILLDATE"]).dt.days
    wk_num = days_ago // 7 + 1
    base = base.assign(WK_NM="WK" + wk_num.astype("Int64").astype(str))
    base = base[wk_num.between(1, weeks)]

    # ----- AGG: per store/dept/article/cat4, sum sales into WK1..WKn -----
    if len(base) and all(c in base.columns for c in key_cols):
        agg = (base.pivot_table(index=key_cols, columns="WK_NM", values="CUSTOM_SL_Q",
                                 aggfunc="sum", fill_value=0).reset_index())
    else:
        agg = pd.DataFrame(columns=key_cols)
    for c in wk_cols:
        if c not in agg.columns:
            agg[c] = 0.0

    # ----- ARTICLE_MSTR: distinct dept/article/cat4 combos seen in sales -----
    article_mstr = (base[["DEPARTMENT", "ARTICLE_NAME", "CAT4"]].drop_duplicates()
                    if len(base) else pd.DataFrame(columns=["DEPARTMENT", "ARTICLE_NAME", "CAT4"]))

    # ----- STORE_ARTICLE: cross join active stores × article combos -----
    sa_stores = store_univ[["STORE_NAME", "REF_STORE"]].copy()
    sa_stores["_k"] = 1
    article_mstr = article_mstr.copy()
    article_mstr["_k"] = 1
    store_article = sa_stores.merge(article_mstr, on="_k").drop(columns="_k")

    # ----- SPARKY_STK: aggregate stock table -----
    stk = stock.copy()
    for c in ("LM_SL_Q", "MTD_SL_Q", "TTL_STK_Q", "TO_Q"):
        if c in stk.columns:
            stk[c] = pd.to_numeric(stk[c], errors="coerce").fillna(0)
    stk_group_cols = [c for c in key_cols if c in stk.columns]
    stk_vals = [c for c in ("LM_SL_Q", "MTD_SL_Q", "TTL_STK_Q", "TO_Q") if c in stk.columns]
    stk_agg = (stk.groupby(stk_group_cols, as_index=False)[stk_vals].sum()
              if stk_group_cols and stk_vals else pd.DataFrame(columns=key_cols))

    # ----- STORE_ARTICLE_SALE: left-join sales AGG + stock agg onto the cross-join -----
    sas = store_article.merge(agg, on=key_cols, how="left")
    for c in wk_cols:
        sas[c] = sas[c].fillna(0)
    sas = sas.merge(stk_agg, on=key_cols, how="left")
    for c in ("LM_SL_Q", "MTD_SL_Q", "TTL_STK_Q", "TO_Q"):
        sas[c] = sas[c].fillna(0) if c in sas.columns else 0.0

    # ----- SPARKY_BASE: fall back to REF_STORE's sales when own MTD_SL_Q is 0 -----
    ref_rename = {"STORE_NAME": "REF_STORE", **{c: f"REF_{c}" for c in wk_cols}}
    ref_agg = agg.rename(columns=ref_rename)[["REF_STORE", "DEPARTMENT", "ARTICLE_NAME", "CAT4"]
                                              + [f"REF_{c}" for c in wk_cols]]
    sb = sas.merge(ref_agg, on=["REF_STORE", "DEPARTMENT", "ARTICLE_NAME", "CAT4"], how="left")
    has_self_sales = sb["MTD_SL_Q"] > 0
    for c in wk_cols:
        ref_c = f"REF_{c}"
        sb[ref_c] = sb[ref_c].fillna(0)
        sb[c] = np.where(has_self_sales, sb[c], sb[ref_c])
    sb["PBS_SOURCE"] = np.where(has_self_sales, "SELF", "REF_STORE")

    # ----- Final PBS / REQ -----
    sb["MAX_SLQ"] = sb[wk_cols].max(axis=1) if wk_cols else 0.0
    # MAX_WEEK: name of the first WK column that hits the row's max (matches the
    # view's CASE WHEN WK1=GREATEST(...) THEN 'WK1' ... chain — first tie wins).
    if wk_cols:
        sb["MAX_WEEK"] = sb[wk_cols].idxmax(axis=1)
    else:
        sb["MAX_WEEK"] = ""
    sb["SPARKY_PBS"] = (sb["MAX_SLQ"] / 7 * multiplier).clip(lower=0).round(0)
    sb["SPARKY_REQ"] = (sb["SPARKY_PBS"] - sb["TTL_STK_Q"]).clip(lower=0).round(0)

    out_cols = key_cols + wk_cols + [
        "MAX_SLQ", "MAX_WEEK", "LM_SL_Q", "MTD_SL_Q", "TTL_STK_Q", "TO_Q",
        "REF_STORE", "PBS_SOURCE", "SPARKY_PBS", "SPARKY_REQ",
    ]
    return sb[[c for c in out_cols if c in sb.columns]]


# Default CAT4 (size) values and "lower body" departments used by BARCODE_REQ's
# PBS bucket CASE — kept as plain constants (not spec fields) since they're a
# fixed reference list, not a tunable formula constant.
BARCODE_SIZE_CAT4 = [
    "26", "28", "30", "32", "34", "36", "38", "40", "42", "80", "85", "90",
    "95", "100", "2XL", "3XL", "4XL", "5XL", "L", "M", "S", "XL", "XS", "XXL",
]
BARCODE_LOWER_DEPTS = ["LW_L_JEANS", "LW_L_TROUSER"]


# ---------------- Step: BARCODE_REQ rules engine ----------------
# Python replication of CK_A2166.V_BARCODE_REQ_APPS_GRC_V2. See
# pipeline_config.py's "barcode_rules" section for the formula constants.
def compute_barcode_req(stock_raw: pd.DataFrame, alloc_raw: pd.DataFrame,
                         last_wk_sl: pd.DataFrame, sku_hold: pd.DataFrame,
                         item_hold: pd.DataFrame, mc_hold: pd.DataFrame,
                         cat6_hold: pd.DataFrame, article_grid: pd.DataFrame,
                         store_master: pd.DataFrame, spec: dict) -> pd.DataFrame:
    """Recompute BARCODE_REQ (BAR_REQ) from raw tables instead of the Oracle view.

    stock_raw    : raw barcode_stock_raw rows (← V_WH_STOCK, CAT=APPS/GRC_Q>0):
                   ICODE, ATTRIBUTE1, SECTION, DEPARTMENT, DISPLAY_TYPE,
                   ARTICLE_NAME, CAT3, CAT4, CAT5, CAT6, DESC2, DESC3, DESC4,
                   DESC6, GRC_Q, ...
    alloc_raw    : raw barcode_alloc_raw rows (← V_ALLOCATION, barcode grain):
                   STORE_NAME, BARCODE, STK_Q, INTR_Q, PRD_Q, TO_Q, TD_TO_Q,
                   TTL_STK_Q, LM_SL_Q, MTD_SL_Q
    last_wk_sl   : raw barcode_last_wk_sl rows (← V_LAST_4WK_SL_ST_ICODE):
                   STORE_NAME, BARCODE, MAX_SLQ
    sku_hold     : raw barcode_sku_hold rows (← V_STORE_ICODE_BLOCK_LIST):
                   STORE, ICODE, ST_SKU_LIST
    item_hold    : block_filter dataset, reused as-is (ST_NM, DEPARTMENT,
                   HOLD_FIELDS, HOLD_KEYS, HOLD_LIST)
    mc_hold      : mc_listing_filter dataset, reused as-is (STORE_NAME,
                   DEPARTMENT, MC_LISTING)
    cat6_hold    : cat6_filter dataset, reused as-is (CAT6, STORE_NAME, CAT6_LIST)
    article_grid : article_grid dataset, reused as-is (DEPARTMENT, ARTICLE_NAME,
                   DISPLAY_TYPE, GRADE, MAX_VALUE)
    store_master : full store_master.csv (STORE_NAME, STORE_GRADE, STATE,
                   DISTRICT, STORE_STATUS)
    spec         : cfg["barcode_rules"] — see pipeline_config.py for every constant

    Returns one row per ICODE × STORE_NAME with a REQ column, matching what
    Module 5's barcode_req join expects (BARCODE=ICODE, STORE_NAME=STORE_NAME).
    """
    size_days     = float(spec.get("size_bucket_days", 12))
    ready_mult    = float(spec.get("ready_bucket_multiplier", 4))
    inner_days    = float(spec.get("inner_bucket_days", 72))
    lower_days    = float(spec.get("lower_bucket_days", 12))
    default_days  = float(spec.get("default_bucket_days", 48))
    sl_pbs_mult   = float(spec.get("sl_pbs_multiplier", 30))
    grid_ready    = float(spec.get("grid_ready_fixed", 4))
    grid_summer   = float(spec.get("grid_summer_multiplier", 3))
    grid_regular  = float(spec.get("grid_regular_multiplier", 2))
    grid_bplus    = float(spec.get("grid_bplus_addend", 3))
    grid_default  = float(spec.get("grid_default_addend", 2))
    default_grid  = float(spec.get("default_max_value", 2))
    size_cat4     = set(spec.get("size_cat4_values") or BARCODE_SIZE_CAT4)
    lower_depts   = set(spec.get("lower_departments") or BARCODE_LOWER_DEPTS)

    # ----- T_STORE: active/upcoming stores with a real grade -----
    sm = store_master.copy()
    if "STORE_STATUS" in sm.columns:
        sm = sm[sm["STORE_STATUS"].astype(str).str.upper().isin(["ACTIVE", "UPCOMING_STORE"])]
    if "STORE_GRADE" in sm.columns:
        sm = sm[sm["STORE_GRADE"].astype(str).str.strip() != "-"]
    store_cols = [c for c in ("STORE_NAME", "STORE_GRADE", "STATE", "DISTRICT", "STORE_STATUS")
                  if c in sm.columns]
    stores = sm[store_cols].drop_duplicates()

    # ----- T_BASE: cross join stock rows × active stores -----
    stock = stock_raw.copy()
    stock["_k"] = 1
    stores_k = stores.copy()
    stores_k["_k"] = 1
    base = stock.merge(stores_k, on="_k").drop(columns=["_k"])

    # ----- T_SKU_HOLD: per-store SKU block -----
    sh = sku_hold.rename(columns={"STORE": "STORE_NAME"})
    sh = sh[[c for c in ("STORE_NAME", "ICODE", "ST_SKU_LIST") if c in sh.columns]].drop_duplicates()
    base = base.merge(sh, on=["STORE_NAME", "ICODE"], how="left")
    # NULL ST_SKU_LIST == "no SKU-level hold row matched" == not blocked at the SKU level.
    sku_held = base["ST_SKU_LIST"].notna() if "ST_SKU_LIST" in base.columns else pd.Series(False, index=base.index)

    # ----- T_ITEM_HOLD: 5-way OR match on (STORE_NAME, DEPARTMENT) + one field/key combo -----
    # A row is "held" if ANY of the 5 field-specific holds matches — the join only
    # needs to know whether a match exists (that's all FNL_LIST's condition checks).
    ih = item_hold.rename(columns={"ST_NM": "STORE_NAME"}) if "ST_NM" in item_hold.columns else item_hold.copy()
    field_col_map = {
        "DEPARTMENT,CAT3": "CAT3",
        "DEPARTMENT,ARTICLE_NAME": "ARTICLE_NAME",
        "DEPARTMENT,CAT5": "CAT5",
        "DEPARTMENT,DESC2": "DESC2",
        "DEPARTMENT,DESC3": "DESC3",
    }
    item_held = pd.Series(False, index=base.index)
    if "HOLD_FIELDS" in ih.columns:
        for field_key, base_col in field_col_map.items():
            if base_col not in base.columns:
                continue
            sub = ih[ih["HOLD_FIELDS"] == field_key][["STORE_NAME", "DEPARTMENT", "HOLD_KEYS"]].drop_duplicates()
            if sub.empty:
                continue
            sub = sub.rename(columns={"HOLD_KEYS": base_col})
            sub["_held"] = True
            base = base.merge(sub, on=["STORE_NAME", "DEPARTMENT", base_col], how="left")
            item_held = item_held | base["_held"].fillna(False)
            base = base.drop(columns=["_held"])

    # ----- T_ST_MC_HOLD / T_CAT6_HOLD: MC listing + CAT6 list flags -----
    mh = mc_hold[[c for c in ("STORE_NAME", "DEPARTMENT", "MC_LISTING") if c in mc_hold.columns]].drop_duplicates()
    base = base.merge(mh, on=["STORE_NAME", "DEPARTMENT"], how="left")
    ch = cat6_hold[[c for c in ("STORE_NAME", "CAT6", "CAT6_LIST") if c in cat6_hold.columns]].drop_duplicates()
    base = base.merge(ch, on=["STORE_NAME", "CAT6"], how="left")

    # ----- FNL_LIST -----
    # Y when upcoming store (always), OR when NOT sku-held, NOT item-held,
    # MC_LISTING='Y' and CAT6_LIST='Y' — matches the view's compound AND exactly.
    upcoming = base.get("STORE_STATUS", pd.Series("", index=base.index)).astype(str).str.upper() == "UPCOMING_STORE"
    eligible = (~sku_held) & (~item_held) & (base.get("MC_LISTING", "") == "Y") & (base.get("CAT6_LIST", "") == "Y")
    base["FNL_LIST"] = np.where(upcoming | eligible, "Y", "N")

    # ----- T_MAIN: stock/sales figures + article grid + last-4wk sales -----
    ar = alloc_raw.copy()
    for c in ("STK_Q", "INTR_Q", "PRD_Q", "TO_Q", "TD_TO_Q", "TTL_STK_Q", "LM_SL_Q", "MTD_SL_Q"):
        if c in ar.columns:
            ar[c] = pd.to_numeric(ar[c], errors="coerce").fillna(0)
    ar = ar.rename(columns={"BARCODE": "ICODE"}) if "BARCODE" in ar.columns else ar
    base = base.merge(ar, on=["STORE_NAME", "ICODE"], how="left")
    for c in ("STK_Q", "INTR_Q", "PRD_Q", "TO_Q", "TD_TO_Q", "TTL_STK_Q", "LM_SL_Q", "MTD_SL_Q"):
        if c in base.columns:
            base[c] = base[c].fillna(0)
        else:
            base[c] = 0.0

    ag = article_grid.rename(columns={"GRADE": "STORE_GRADE"})
    ag = ag[[c for c in ("STORE_GRADE", "ARTICLE_NAME", "DISPLAY_TYPE", "MAX_VALUE") if c in ag.columns]].drop_duplicates()
    ag["MAX_VALUE"] = pd.to_numeric(ag.get("MAX_VALUE"), errors="coerce")
    base = base.merge(ag, on=["STORE_GRADE", "ARTICLE_NAME", "DISPLAY_TYPE"], how="left")
    base["MAX_VALUE"] = base["MAX_VALUE"].fillna(default_grid)

    lw = last_wk_sl.rename(columns={"BARCODE": "ICODE", "MAX_SLQ": "LAST_WK_SL"})
    lw = lw[[c for c in ("STORE_NAME", "ICODE", "LAST_WK_SL") if c in lw.columns]].drop_duplicates()
    base = base.merge(lw, on=["STORE_NAME", "ICODE"], how="left")
    base["LAST_WK_SL"] = pd.to_numeric(base.get("LAST_WK_SL"), errors="coerce").fillna(0)

    # ----- MAX_GRID -----
    desc6 = base.get("DESC6", "").astype(str).str.upper()
    attr1 = base.get("ATTRIBUTE1", "").astype(str).str.upper()
    grade = base.get("STORE_GRADE", "").astype(str).str.upper()
    is_ap_grade = grade.isin(["A+", "A"])
    is_winter = attr1.str.contains("WINTER", na=False)

    max_grid = base["MAX_VALUE"].copy()
    max_grid = np.where(desc6 == "READY", grid_ready,
               np.where(attr1 == "OCCASIONAL", base["MAX_VALUE"],
               np.where(is_ap_grade & (attr1 == "SUMMER"), base["MAX_VALUE"] * grid_summer,
               np.where(is_ap_grade & (attr1 == "REGULAR"), base["MAX_VALUE"] * grid_regular,
               np.where(grade == "B+", base["MAX_VALUE"] + grid_bplus,          # both B+ branches collapse — same addend either way
               np.where(~is_winter, base["MAX_VALUE"] + grid_default,
                        base["MAX_VALUE"]))))))
    base["MAX_GRID"] = max_grid

    # ----- SL_PBS / PBS -----
    desc4 = pd.to_numeric(base.get("DESC4"), errors="coerce").fillna(0)
    cat4 = base.get("CAT4", "").astype(str)
    section = base.get("SECTION", "").astype(str).str.upper()
    department = base.get("DEPARTMENT", "").astype(str)

    base["SL_PBS"] = (base["LAST_WK_SL"] / 7 * sl_pbs_mult).round(0)

    bucket_days = np.where(cat4.isin(size_cat4), size_days,
                  np.where(desc6 == "READY", desc4 * ready_mult,
                  np.where(section.str.contains("INNER", na=False), inner_days,
                  np.where(section.eq("M_LOWER") | department.isin(lower_depts), lower_days,
                           default_days))))
    grid_floor = np.maximum(base["MAX_GRID"] * desc4, base["LAST_WK_SL"] / 7 * sl_pbs_mult)
    base["PBS"] = np.minimum(bucket_days, grid_floor).round(0)

    # ----- Final REQ -----
    base["REQ"] = np.where(base["FNL_LIST"] == "Y",
                            (base["PBS"] - base["TTL_STK_Q"]).clip(lower=0),
                            0.0).round(0)

    out_cols = ["ICODE", "STORE_NAME", "FNL_LIST", "TTL_STK_Q", "LAST_WK_SL",
                "MAX_GRID", "SL_PBS", "PBS", "REQ"]
    return base[[c for c in out_cols if c in base.columns]]


# ---------------- Step: MC_REQ rules engine ----------------
# Python replication of CK_A2166.V_MC_REQ_APPS_2. Its formula is the most
# intricate of the three currently-replicated views (CAT6, SPARKY, BARCODE)
# — 6-month projection weighted by MC_STR days, achievement-ratio clamps
# with date-conditional branches, and a 4-branch FNL_PBS CASE with MDQ cap.
# See pipeline_config.py's "mc_rules" section for every tunable constant.
def compute_mc_req(mc_alloc: pd.DataFrame, wk_str: pd.DataFrame,
                    peak_summer: pd.DataFrame, sl_tgt: pd.DataFrame,
                    last_4wk_sl: pd.DataFrame, mdq: pd.DataFrame,
                    v3_surge: pd.DataFrame, store_master: pd.DataFrame,
                    spec: dict) -> pd.DataFrame:
    """Recompute MC_REQ (per store × department × display_type) from raw tables.

    mc_alloc     : raw mc_alloc_raw rows (← V_MC_ALLOCATION):
                   SHRTNAME, ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, DISPLAYTPE,
                   MC_LISTING, PROJ_1..PROJ_6, MC_STR, PBS, LM_SL_Q, MTD_SL_Q,
                   ADJ_TTL_STK_Q, TTL_STK_Q, STK_Q, INTR_Q, PRD_Q, TO_Q, ...
    wk_str       : mc_wk_str rows (← T_WEEK_STR):
                   ATTRIBUTE1, ZONE, STORE_GRADE, MIN_WK_STR, MAX_WK_STR
    peak_summer  : mc_peak_summer rows (← t_peak_summer_mc), collapsed to one
                   row per DEPARTMENT with a single ATTRIBUTE1 ("PEAK_SUMMER" wins
                   over anything else via MAX aggregation)
    sl_tgt       : mc_sl_tgt rows (← v_sl_tgt_mc):
                   STORE_NAME, DEPARTMENT, DISPLAY_TYPE, TGT_Q, TGT_V, SL_Q, SL_V
    last_4wk_sl  : mc_last_4wk_sl rows (← V_LAST_4WK_SL_ST_MC):
                   STORE_NAME, DEPARTMENT, DISPLAY_TYPE, WK1, WK2, WK3, WK4, WK5
    mdq          : mc_mdq rows (← V_MDQ_STR):
                   STORE_NAME, DIVISION, DEPARTMENT, DISPLAY_TYPE, MDQ
    v3_surge     : mc_v3_surge rows (← T_V3_SURGE):
                   DEPARTMENT, DISPLAY_TYPE, STORE_NAME, V3_SURGE
    store_master : full store_master.csv (STORE_NAME, DISTRICT, STORE_GRADE)
    spec         : cfg["mc_rules"] — every tunable formula constant

    Returns one row per STORE_NAME × DEPARTMENT × DISPLAY_TYPE with the columns
    Module 5's mc_req join reads (REQ, FILL_RATE), matching the Oracle view.
    """
    # ----- Load formula constants -----
    achv_floor_pbs_fill = float(spec.get("achv_floor_pbs_fill", 0.7))
    achv_floor_default  = float(spec.get("achv_floor_default", 1.0))
    achv_cap_a_grade    = float(spec.get("achv_cap_a_grade", 1.25))
    achv_cap_other      = float(spec.get("achv_cap_other", 1.50))
    pbs_fill_threshold  = float(spec.get("pbs_fill_threshold", 0.85))
    nso_months          = int(spec.get("nso_months", 2))
    new_store_days      = int(spec.get("new_store_days", 60))
    bucket_days         = int(spec.get("bucket_days", 30))
    mdq_cap_multiplier  = float(spec.get("mdq_cap_multiplier", 2))
    default_v3_surge    = float(spec.get("default_v3_surge", 1))

    key_cols = ["STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE"]

    # ----- T_BASE: V_MC_ALLOCATION filtered to MENS/LADIES/KIDS, joined to store master -----
    a = mc_alloc.copy()
    a = a[a.get("DIVISION", pd.Series("", index=a.index)).astype(str).str.upper().isin(["MENS", "LADIES", "KIDS"])]
    a = a.rename(columns={"SHRTNAME": "STORE_NAME", "DISPLAYTPE": "DISPLAY_TYPE"})
    sm_cols = [c for c in ("STORE_NAME", "LOCATION", "STORE_STATUS", "OPENING_DATE",
                            "STORE_TAG", "VM_FILTER", "STORE_GRADE", "CLUSTER_TYPE", "DISTRICT")
               if c in store_master.columns]
    sm = store_master[sm_cols].drop_duplicates(subset=["STORE_NAME"])
    base = a.merge(sm, on="STORE_NAME", how="left")

    for c in ("PROJ_1", "PROJ_2", "PROJ_3", "PROJ_4", "PROJ_5", "PROJ_6",
              "MC_STR", "PBS", "ADJ_TTL_STK_Q", "TTL_STK_Q",
              "LM_SL_Q", "MTD_SL_Q"):
        if c in base.columns:
            base[c] = pd.to_numeric(base[c], errors="coerce").fillna(0)
        else:
            base[c] = 0.0

    # ----- T_PEAK_SUMMER: collapse per-department ATTRIBUTE1 (PEAK_SUMMER wins) -----
    if "ATTRIBUTE1" in peak_summer.columns and "DEPARTMENT" in peak_summer.columns:
        ps = peak_summer.copy()
        # MAX(CASE WHEN 'PEAK_SUMMER' THEN 'PEAK_SUMMER' ELSE ATTRIBUTE1 END): letter sort makes
        # PEAK_SUMMER the max only if no lexicographically higher value coexists. Force it
        # explicitly instead: any DEPARTMENT with PEAK_SUMMER anywhere collapses to PEAK_SUMMER.
        has_peak = ps.groupby("DEPARTMENT")["ATTRIBUTE1"].apply(lambda s: (s.astype(str).str.upper() == "PEAK_SUMMER").any())
        # Fallback ATTRIBUTE1 for non-peak departments: the max non-peak value seen.
        non_peak = ps[ps["ATTRIBUTE1"].astype(str).str.upper() != "PEAK_SUMMER"]
        fallback = non_peak.groupby("DEPARTMENT")["ATTRIBUTE1"].max()
        # Build the collapsed frame — PEAK_SUMMER wherever has_peak is True.
        collapsed = has_peak.map({True: "PEAK_SUMMER"}).where(has_peak, fallback)
        ps_flat = collapsed.reset_index()
        ps_flat.columns = ["DEPARTMENT", "ATTRIBUTE1"]
    else:
        ps_flat = pd.DataFrame(columns=["DEPARTMENT", "ATTRIBUTE1"])
    # NOTE: V_MC_REQ_APPS_2 replaces V_MC_ALLOCATION's ATTRIBUTE1 with the peak_summer table's
    # value via LEFT JOIN H — a match (H.ATTRIBUTE1 not null) OVERRIDES; a miss KEEPS
    # V_MC_ALLOCATION's own ATTRIBUTE1. So join and coalesce, don't just replace.
    original_attr = base.get("ATTRIBUTE1", pd.Series("", index=base.index))
    base = base.drop(columns=[c for c in ["ATTRIBUTE1"] if c in base.columns])
    base = base.merge(ps_flat, on="DEPARTMENT", how="left")
    base["ATTRIBUTE1"] = base["ATTRIBUTE1"].fillna(original_attr).astype(str)

    # ----- T_V3_SURGE: per (DEPARTMENT, DISPLAY_TYPE, STORE_NAME) surge multiplier -----
    vs = v3_surge[[c for c in ("DEPARTMENT", "DISPLAY_TYPE", "STORE_NAME", "V3_SURGE")
                    if c in v3_surge.columns]].drop_duplicates()
    if "V3_SURGE" in vs.columns:
        vs["V3_SURGE"] = pd.to_numeric(vs["V3_SURGE"], errors="coerce")
    base = base.merge(vs, on=[c for c in key_cols if c in vs.columns], how="left")
    surge_matched = base["V3_SURGE"].notna() if "V3_SURGE" in base.columns else pd.Series(False, index=base.index)
    if "V3_SURGE" not in base.columns:
        base["V3_SURGE"] = float("nan")
    base["V3_SURGE"] = base["V3_SURGE"].fillna(default_v3_surge)
    base["SURGE_MATCH_FLAG"] = np.where(surge_matched, "Y", "N")

    # ----- T_AOP_TGT: per (STORE, DEPARTMENT, DISPLAY_TYPE) target — ACHV_PER is a constant 1 -----
    at_cols = [c for c in ("STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE", "TGT_Q", "TGT_V", "SL_Q", "SL_V")
                if c in sl_tgt.columns]
    at = sl_tgt[at_cols].drop_duplicates(subset=[c for c in key_cols if c in at_cols])
    base = base.merge(at, on=[c for c in key_cols if c in at.columns], how="left")
    for c in ("TGT_Q", "TGT_V", "SL_Q", "SL_V"):
        if c in base.columns:
            base[c] = pd.to_numeric(base[c], errors="coerce").fillna(0)
        else:
            base[c] = 0.0
    base["ACHV_PER"] = 1.0  # the view hardcodes this to 1 in T_AOP_TGT.

    # ----- T_4WK_SL: WK1..WK3 → SL_7D_Q = max(WK1, WK2, WK3) -----
    sl_cols = [c for c in ("STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE", "WK1", "WK2", "WK3")
                if c in last_4wk_sl.columns]
    sl = last_4wk_sl[sl_cols].drop_duplicates(subset=[c for c in key_cols if c in sl_cols])
    for c in ("WK1", "WK2", "WK3"):
        if c in sl.columns:
            sl[c] = pd.to_numeric(sl[c], errors="coerce").fillna(0)
    base = base.merge(sl, on=[c for c in key_cols if c in sl.columns], how="left")
    for c in ("WK1", "WK2", "WK3"):
        if c in base.columns:
            base[c] = base[c].fillna(0)
        else:
            base[c] = 0.0
    base["SL_7D_Q"] = base[["WK1", "WK2", "WK3"]].max(axis=1)

    # ----- T_MDQ: minimum-display-quantity per (STORE, DEPARTMENT, DISPLAY_TYPE) -----
    md_cols = [c for c in ("STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE", "MDQ") if c in mdq.columns]
    md = mdq[md_cols].drop_duplicates(subset=[c for c in key_cols if c in md_cols])
    if "MDQ" in md.columns:
        md["MDQ"] = pd.to_numeric(md["MDQ"], errors="coerce").fillna(0)
    base = base.merge(md, on=[c for c in key_cols if c in md.columns], how="left")
    base["MDQ"] = base.get("MDQ", pd.Series(0.0, index=base.index)).fillna(0)

    # ----- T_WK_STR: MIN_WK_STR/MAX_WK_STR by (ATTRIBUTE1, ZONE=DISTRICT, STORE_GRADE) -----
    ws_cols = [c for c in ("ATTRIBUTE1", "ZONE", "STORE_GRADE", "MIN_WK_STR", "MAX_WK_STR") if c in wk_str.columns]
    ws = wk_str[ws_cols].drop_duplicates()
    for c in ("MIN_WK_STR", "MAX_WK_STR"):
        if c in ws.columns:
            ws[c] = pd.to_numeric(ws[c], errors="coerce")
    # V_MC_REQ_APPS_2 joins A.DISTRICT (renamed ZONE in T_MC_BASE) to I.ZONE.
    left_ws = base.rename(columns={"DISTRICT": "ZONE"})
    left_ws = left_ws.merge(ws, on=[c for c in ("ATTRIBUTE1", "ZONE", "STORE_GRADE") if c in ws.columns], how="left")
    base["MIN_WK_STR"] = pd.to_numeric(left_ws.get("MIN_WK_STR"), errors="coerce").fillna(0).values
    base["MAX_WK_STR"] = pd.to_numeric(left_ws.get("MAX_WK_STR"), errors="coerce").fillna(0).values

    # ----- Derived surge-adjusted PROJ / PBS -----
    for i in range(1, 7):
        base[f"PROJ_{i}_SURGE"] = (base[f"PROJ_{i}"] * base["V3_SURGE"]).fillna(0)
    base["PBS_SURGE"] = (base["PBS"] * base["V3_SURGE"]).fillna(0)

    # PBS_FILL: 0 when PBS=0, else ADJ_TTL_STK_Q / PBS.
    base["PBS_FILL"] = np.where(base["PBS"] == 0, 0.0, base["ADJ_TTL_STK_Q"] / base["PBS"].replace({0: np.nan}))
    base["PBS_FILL"] = base["PBS_FILL"].fillna(0)

    # ----- PBS_ACHV — the 6-month weighted projection with achievement clamp -----
    # First: figure out today, opening date, whether store is "new NSO" or on a WINTER attribute,
    # and derive the achievement multiplier that ONLY applies to the PROJ_1 slot.
    today = pd.Timestamp.now().normalize()
    if "OPENING_DATE" in base.columns:
        open_date = pd.to_datetime(base["OPENING_DATE"], errors="coerce")
    else:
        open_date = pd.Series(pd.NaT, index=base.index)
    epoch_2000 = pd.Timestamp("2000-01-01")
    is_null_open = open_date.isna() | (open_date == epoch_2000)

    is_winter = base["ATTRIBUTE1"].astype(str).str.upper().str.contains("WINTER", na=False)
    is_ap_grade = base["STORE_GRADE"].astype(str).str.strip().str.upper().isin(["A", "A+"])
    high_fill = base["PBS_FILL"] > pbs_fill_threshold

    # NSO cutoff: ADD_MONTHS(TRUNC(SYSDATE,'MM'), -nso_months). Pandas handles
    # month rollover safely via DateOffset.
    nso_cutoff = today.replace(day=1) - pd.DateOffset(months=nso_months)
    is_nso = open_date >= nso_cutoff

    # PROJ_1's achievement clamp — the "1" fallback covers upcoming/winter rows.
    cap = np.where(is_nso | is_ap_grade, achv_cap_a_grade, achv_cap_other)
    high_fill_clamp = np.minimum(np.maximum(base["ACHV_PER"], achv_floor_pbs_fill), cap)
    other_clamp = np.minimum(np.maximum(base["ACHV_PER"], achv_floor_default),
                              np.where(is_ap_grade, achv_cap_a_grade, achv_cap_other))
    achv_multiplier = np.where(is_null_open, 1.0,
                       np.where(is_winter, 1.0,
                       np.where(high_fill, high_fill_clamp, other_clamp)))

    def bucket_weight(offset):
        # LEAST(GREATEST(A.MC_STR - offset, 0), bucket_days) — how many days of this
        # 30-day slot are inside the store's MC_STR cycle right now.
        return np.minimum(np.maximum(base["MC_STR"] - offset, 0), bucket_days)

    proj1_contrib = base["PROJ_1_SURGE"] * achv_multiplier * bucket_weight(0)
    other_contrib = sum(base[f"PROJ_{i}_SURGE"] * bucket_weight((i - 1) * bucket_days)
                          for i in range(2, 7))
    base["PBS_ACHV"] = ((proj1_contrib + other_contrib) / bucket_days).round(0)

    # ----- USE_ACH (view builds it but Oracle never actually reads it downstream — skipping) -----

    # ----- FNL_PBS — the 4-branch CASE -----
    days_since_open = np.where(is_null_open, 9999, (today - open_date).dt.days.fillna(9999).astype(int))
    is_new_store = days_since_open < new_store_days
    is_peak_summer = base["ATTRIBUTE1"].astype(str).str.upper() == "PEAK_SUMMER"
    zero_recent_sales = base["SL_7D_Q"] == 0

    sales_min_projection = base["SL_7D_Q"] / 7 * base["MIN_WK_STR"]
    sales_max_projection = base["SL_7D_Q"] / 7 * base["MAX_WK_STR"]

    # Branch C (new-store): both MDQ paths give the same GREATEST(PBS_ACHV, sales-min-projection).
    new_store_pbs = np.maximum(base["PBS_ACHV"], sales_min_projection)
    # Branch D (steady-state): min/max sales projection floored by PBS_ACHV, capped at MDQ×mdq_cap when MDQ > 0.
    steady_state_floor = np.maximum(np.minimum(sales_min_projection, sales_max_projection), base["PBS_ACHV"])
    steady_capped = np.where(base["MDQ"] == 0,
                              steady_state_floor,
                              np.minimum(steady_state_floor, base["MDQ"] * mdq_cap_multiplier))

    fnl_pbs = np.where(is_peak_summer, np.maximum(base["PBS"], base["PBS_ACHV"]),
              np.where(zero_recent_sales, base["PBS"],
              np.where(is_new_store, new_store_pbs, steady_capped)))
    base["FNL_PBS"] = np.round(fnl_pbs, 0)

    # ----- REQ / FILL_RATE / EXCESS -----
    base["REQ"] = np.maximum(base["FNL_PBS"] - base["ADJ_TTL_STK_Q"], 0)
    # FILL_RATE: ADJ_TTL_STK_Q / FNL_PBS, but 0 when FNL_PBS=0 (matches NULLIF/NVL(...,0)).
    with np.errstate(divide="ignore", invalid="ignore"):
        base["FILL_RATE"] = np.where(base["FNL_PBS"] == 0, 0.0,
                                       (base["ADJ_TTL_STK_Q"] / base["FNL_PBS"]).round(2))
    base["EXCESS"] = np.maximum(base["ADJ_TTL_STK_Q"] - base["FNL_PBS"], 0)

    out_cols = key_cols + [
        "ATTRIBUTE1", "DIVISION", "SECTION", "MC_LISTING",
        "MC_STR", "PBS", "PBS_FILL", "PBS_ACHV",
        "ADJ_TTL_STK_Q", "TTL_STK_Q", "SL_7D_Q",
        "MDQ", "V3_SURGE", "MIN_WK_STR", "MAX_WK_STR", "SURGE_MATCH_FLAG",
        "FNL_PBS", "REQ", "FILL_RATE", "EXCESS",
    ]
    return base[[c for c in out_cols if c in base.columns]]


# Fixed business constants for OPTION_REQ — categorical filters, not formula
# tunables (same treatment as BARCODE_REQ's size-CAT4/lower-dept lists): kept
# as plain Python constants rather than UI-editable spec fields.
OPTION_SEASONS = ["SS26", "AW26", "AW25"]
OPTION_EXCLUDED_STORES = ["AMB", "LMN"]
OPTION_EXCLUDED_GRADE = "CLS"


# ---------------- Step: OPTION_REQ rules engine ----------------
# Python replication of CK_A2166.V_OPTION_REQ_APPS. Two independent chains
# combine at the end: (1) a PO/GRC percentage-contribution chain — how much
# of a MRP-grain's pending purchase-orders + warehouse receipts belong to
# each ALLOCATION_OPTION — and (2) a sales-plan PBS projection chain (same
# 6-month weighted-bucket shape as MC_REQ, but with no achievement clamp).
# See pipeline_config.py's "option_rules" section for the one tunable constant.
def compute_option_req(alloc_level: pd.DataFrame, ppo_raw: pd.DataFrame,
                        grc_raw: pd.DataFrame, item_mv: pd.DataFrame,
                        mc_str_raw: pd.DataFrame, ly_sales: pd.DataFrame,
                        alloc_all: pd.DataFrame, store_master: pd.DataFrame,
                        spec: dict) -> pd.DataFrame:
    """Recompute OPTION_REQ (per store × department × display_type × MRP ×
    option_level × allocation_option) from raw tables.

    alloc_level  : raw option_alloc_level rows (← V_ALLOCATION_LEVEL):
                   ICODE, ATTRIBUTE1, DIVISION, SECTION, DISPLAY_TYPE,
                   DEPARTMENT, MRP, SEASON, OPTION_LEVEL, ALLOCATION_OPTION
    ppo_raw      : raw option_ppo_raw rows (← CUBE$ORDSTAT, pre-filtered
                   CUBENAME='PO_ANA' AND PENDING_ON_AMENDED_QTY>0):
                   BARCODE, PENDING_ON_AMENDED_QTY
    grc_raw      : raw option_grc_raw rows (← CUBE$PURCHASE JOIN SITE_MASTER,
                   pre-filtered to the warehouse site alias): BARCODE, ENTRY_QTY
    item_mv      : raw option_item_mv rows (← MISRETAIL.ITEM_MV, pre-filtered
                   to DIVISION IN MENS/LADIES/KIDS): ICODE, ATTRIBUTE1,
                   DIVISION, SECTION, DEPARTMENT, MRP, INVITEM_UDFSTRING06
    mc_str_raw   : raw option_mc_str rows (← T_AUTO_MC_STR_DEPT):
                   STORE_NAME, DIVISION, DEPT, TABLE_TYPE, NEW_BGT_STR
    ly_sales     : raw option_ly_sales rows (← T_ALLOCATION_LY_SL_Q_NEW):
                   BARCODE, STORE, MONTH_1, MONTH_1A, MONTH_2, MONTH_2A, MONTH_3, MONTH_3A
    alloc_all    : raw option_alloc_all rows (← t_allocation_for_all_division):
                   BARCODE, STORE_NAME, DIVISION, SECTION, DEPARTMENT, MRP,
                   LM_SL_Q, MTD_SL_Q, ADJ_STK_Q, PACK_PEND_Q, TO_Q, STK_Q,
                   ADJ_IN_TRANSIT_Q, ADJ_PACK_PEND_Q, ADJ_TO_Q
    store_master : full store_master.csv (STORE_NAME, STORE_STATUS, STORE_GRADE)
    spec         : cfg["option_rules"] — just bucket_days (the projection month width)

    Returns one row per STORE_NAME × DEPARTMENT × DISPLAY_TYPE × MRP ×
    OPTION_LEVEL × ALLOCATION_OPTION with an OPTION_REQ column, matching what
    Module 5's option_req join expects (matched on DISPLAY_TYPE, DEPARTMENT,
    STORE_NAME, MRP, ALLOCATION_OPTION).
    """
    bucket_days = int(spec.get("bucket_days", 30))

    al = alloc_level.copy()
    for c in ("ICODE", "ATTRIBUTE1", "DIVISION", "SECTION", "DISPLAY_TYPE",
              "DEPARTMENT", "MRP", "SEASON", "OPTION_LEVEL", "ALLOCATION_OPTION"):
        if c not in al.columns:
            al[c] = ""

    # ----- T_PPO_Q / T_GRC_Q: per-ICODE pending PO + warehouse receipts, season-filtered -----
    season_icodes = al[al["SEASON"].astype(str).isin(OPTION_SEASONS)][["ICODE"]].drop_duplicates()

    ppo = ppo_raw.rename(columns={"BARCODE": "ICODE"}).copy()
    ppo["PENDING_ON_AMENDED_QTY"] = pd.to_numeric(ppo.get("PENDING_ON_AMENDED_QTY"), errors="coerce").fillna(0)
    ppo = ppo.merge(season_icodes, on="ICODE", how="inner")
    ppo_q = ppo.groupby("ICODE", as_index=False)["PENDING_ON_AMENDED_QTY"].sum().rename(
        columns={"PENDING_ON_AMENDED_QTY": "PPO_Q"})

    grc = grc_raw.rename(columns={"BARCODE": "ICODE"}).copy()
    grc["ENTRY_QTY"] = pd.to_numeric(grc.get("ENTRY_QTY"), errors="coerce").fillna(0)
    grc = grc.merge(season_icodes, on="ICODE", how="inner")
    grc_q = grc.groupby("ICODE", as_index=False)["ENTRY_QTY"].sum().rename(columns={"ENTRY_QTY": "GRC_Q"})

    po_grc = ppo_q.merge(grc_q, on="ICODE", how="outer")
    po_grc["PPO_Q"] = po_grc.get("PPO_Q", pd.Series(dtype=float)).fillna(0)
    po_grc["GRC_Q"] = po_grc.get("GRC_Q", pd.Series(dtype=float)).fillna(0)
    po_grc["PPO_GRC_QTY"] = po_grc["PPO_Q"] + po_grc["GRC_Q"]
    po_grc["STORE_NAME"] = "WH"  # the view hardcodes 'WH' for this synthetic warehouse-side aggregate.

    po_grc_item = po_grc.merge(
        al[["ICODE", "ATTRIBUTE1", "DIVISION", "SECTION", "DISPLAY_TYPE", "DEPARTMENT", "MRP",
            "OPTION_LEVEL", "ALLOCATION_OPTION"]],
        on="ICODE", how="left")

    # T_MRP_PO_Q: MRP-grain total (denominator). T_OPTION_PO_Q: option-grain total (numerator).
    mrp_grp = ["ATTRIBUTE1", "DIVISION", "SECTION", "DISPLAY_TYPE", "DEPARTMENT", "MRP", "STORE_NAME"]
    mrp_po = po_grc_item.groupby(mrp_grp, as_index=False)["PPO_GRC_QTY"].sum().rename(
        columns={"PPO_GRC_QTY": "MRP_PO_GRC_Q"})
    opt_grp = mrp_grp + ["OPTION_LEVEL", "ALLOCATION_OPTION"]
    option_po = po_grc_item.groupby(opt_grp, as_index=False)["PPO_GRC_QTY"].sum()

    # T_PO_CONTRI_OPTION_LVL: PO_PRCT = this option's share of its MRP grain's total pending PO+GRC.
    po_contri = option_po.merge(
        mrp_po[["DISPLAY_TYPE", "DEPARTMENT", "MRP", "STORE_NAME", "MRP_PO_GRC_Q"]],
        on=["DISPLAY_TYPE", "DEPARTMENT", "MRP", "STORE_NAME"], how="left")
    # NULLIF(...,0) makes a zero denominator NULL in the view; ROUND(NULL,2) stays NULL, which
    # later NVLs to 0 in OPTION_REQ regardless — filling with 0 here reaches the same final REQ.
    po_contri["PO_PRCT"] = (po_contri["PPO_GRC_QTY"] /
                             po_contri["MRP_PO_GRC_Q"].replace({0: np.nan})).round(2).fillna(0)

    # ----- Active store universe for T_BASE_OPTION's cross-join (status only, no grade/name filter) -----
    sm = store_master.copy()
    active_all = sm[sm.get("STORE_STATUS", "").astype(str).str.upper().isin(["ACTIVE", "UPCOMING_STORE"])]
    active_stores_simple = active_all[["STORE_NAME"]].drop_duplicates()

    base_option_dims = po_contri[["ATTRIBUTE1", "DIVISION", "SECTION", "DISPLAY_TYPE", "DEPARTMENT",
                                    "MRP", "OPTION_LEVEL", "ALLOCATION_OPTION"]].drop_duplicates()
    base_option_dims["_k"] = 1
    active_stores_k = active_stores_simple.copy()
    active_stores_k["_k"] = 1
    base_option = base_option_dims.merge(active_stores_k, on="_k").drop(columns="_k")

    # ----- T_STR: MC_STR source (store × division × department × display_type) -----
    ms = mc_str_raw.rename(columns={"DEPT": "DEPARTMENT", "TABLE_TYPE": "DISPLAY_TYPE", "NEW_BGT_STR": "MC_STR"})
    ms = ms[[c for c in ("STORE_NAME", "DIVISION", "DEPARTMENT", "DISPLAY_TYPE", "MC_STR") if c in ms.columns]].drop_duplicates()
    ms["MC_STR"] = pd.to_numeric(ms.get("MC_STR"), errors="coerce").fillna(0)

    # ----- ITEM_BASE / ITEM_GRAIN: item population at (attr/div/section/display/dept/mrp) grain -----
    im = item_mv.copy()
    im = im[im.get("DIVISION", "").astype(str).str.upper().isin(["MENS", "LADIES", "KIDS"])]
    im["DISPLAY_TYPE"] = np.where(im.get("INVITEM_UDFSTRING06", "").astype(str).str.upper() == "TABLE",
                                    "TABLE", "NON_TABLE")
    item_base = im[["ICODE", "ATTRIBUTE1", "DIVISION", "SECTION", "DISPLAY_TYPE", "DEPARTMENT", "MRP"]].copy()
    item_grain = item_base[["ATTRIBUTE1", "DIVISION", "SECTION", "DISPLAY_TYPE", "DEPARTMENT", "MRP"]].drop_duplicates()

    # ----- STORE_BASE: active/upcoming stores, excluding a fixed grade + fixed store-name list -----
    store_base = sm[sm.get("STORE_STATUS", "").astype(str).str.upper().isin(["ACTIVE", "UPCOMING_STORE"])].copy()
    store_base = store_base[store_base.get("STORE_GRADE", "").astype(str).str.upper() != OPTION_EXCLUDED_GRADE]
    store_base = store_base[~store_base["STORE_NAME"].isin(OPTION_EXCLUDED_STORES)]
    store_base = store_base[["STORE_NAME"]].drop_duplicates()

    item_grain_k = item_grain.copy()
    item_grain_k["_k"] = 1
    store_base_k = store_base.copy()
    store_base_k["_k"] = 1
    store_item_base = item_grain_k.merge(store_base_k, on="_k").drop(columns="_k")

    # ----- SALES_PLAN_MRP: last-year sales aggregated to (attr/div/section/display/dept/mrp/store) grain -----
    ly = ly_sales.rename(columns={"BARCODE": "ICODE", "STORE": "STORE_NAME"}).copy()
    for c in ("MONTH_1", "MONTH_1A", "MONTH_2", "MONTH_2A", "MONTH_3", "MONTH_3A"):
        ly[c] = pd.to_numeric(ly.get(c), errors="coerce").fillna(0) if c in ly.columns else 0.0
    ly_item = ly.merge(item_base, on="ICODE", how="inner")  # the view's JOIN (not LEFT JOIN)
    sp_grp = ["ATTRIBUTE1", "DIVISION", "SECTION", "DISPLAY_TYPE", "DEPARTMENT", "MRP", "STORE_NAME"]
    sales_plan = ly_item.groupby(sp_grp, as_index=False)[
        ["MONTH_1", "MONTH_1A", "MONTH_2", "MONTH_2A", "MONTH_3", "MONTH_3A"]].sum().round(0)
    sales_plan = sales_plan.rename(columns={"MONTH_1": "M1", "MONTH_1A": "M2", "MONTH_2": "M3",
                                             "MONTH_2A": "M4", "MONTH_3": "M5", "MONTH_3A": "M6"})

    # ----- T_MRP_PROJ / T_PBS: join sales-plan + MC_STR, then the 6-bucket weighted projection -----
    proj = store_item_base.merge(sales_plan, on=sp_grp, how="left")
    for c in ("M1", "M2", "M3", "M4", "M5", "M6"):
        proj[c] = proj[c].fillna(0)
    proj = proj.merge(ms, on=["STORE_NAME", "DIVISION", "DEPARTMENT", "DISPLAY_TYPE"], how="left")
    proj["MC_STR"] = proj["MC_STR"].fillna(0)

    def bucket_weight(offset):
        return np.minimum(np.maximum(proj["MC_STR"] - offset, 0), bucket_days)

    pbs_sum = sum(proj[f"M{i}"] * bucket_weight((i - 1) * bucket_days) for i in range(1, 7))
    proj["PBS"] = (pbs_sum / bucket_days).round(0)

    # ----- T_OPTION_PBS: join the option cross-join to PBS (by store/display/dept/mrp) and PO_PRCT -----
    opt_pbs = base_option.merge(
        proj[["STORE_NAME", "DISPLAY_TYPE", "DEPARTMENT", "MRP", "PBS"]],
        on=["STORE_NAME", "DISPLAY_TYPE", "DEPARTMENT", "MRP"], how="left")
    # NOTE: the view's own join condition for C (T_PO_CONTRI_OPTION_LVL) reads
    # "A.STORE_NAME=B.STORE_NAME" — B, not C — which is already guaranteed true
    # by the PRIOR join to B (T_PBS) two lines above. So C's own STORE_NAME
    # (always 'WH', a warehouse-level aggregate with no real per-store axis)
    # is NEVER actually checked — this join is store-independent in practice,
    # matched only on MRP/DISPLAY_TYPE/DEPARTMENT/OPTION_LEVEL/ALLOCATION_OPTION.
    # Replicated faithfully (not "fixed") — every store gets the same PO_PRCT.
    opt_pbs = opt_pbs.merge(
        po_contri[["MRP", "DISPLAY_TYPE", "DEPARTMENT", "OPTION_LEVEL", "ALLOCATION_OPTION", "PO_PRCT"]],
        on=["MRP", "DISPLAY_TYPE", "DEPARTMENT", "OPTION_LEVEL", "ALLOCATION_OPTION"], how="left")
    opt_pbs["PBS"] = opt_pbs["PBS"].fillna(0)
    opt_pbs["PO_PRCT"] = opt_pbs["PO_PRCT"].fillna(0)
    opt_pbs["OPTION_PBS"] = (opt_pbs["PBS"] * opt_pbs["PO_PRCT"]).round(0)

    # ----- T_STK_ALLOC_OPTION: stock/sales aggregated to full option grain -----
    aa = alloc_all.rename(columns={"BARCODE": "ICODE"}).copy()
    for c in ("LM_SL_Q", "MTD_SL_Q", "ADJ_STK_Q", "PACK_PEND_Q", "TO_Q",
              "STK_Q", "ADJ_IN_TRANSIT_Q", "ADJ_PACK_PEND_Q", "ADJ_TO_Q"):
        aa[c] = pd.to_numeric(aa.get(c), errors="coerce").fillna(0) if c in aa.columns else 0.0
    aa["TTL_STK_Q"] = aa["ADJ_STK_Q"] + aa["PACK_PEND_Q"] + aa["TO_Q"]
    aa["TTL_STK_Q_ADJ"] = aa["STK_Q"] + aa["ADJ_IN_TRANSIT_Q"] + aa["ADJ_PACK_PEND_Q"] + aa["ADJ_TO_Q"]
    # DIVISION/SECTION/DEPARTMENT/MRP/STORE_NAME come from t_allocation_for_all_division itself;
    # only DISPLAY_TYPE/OPTION_LEVEL/ALLOCATION_OPTION come from the T_ALLOCATION_LVL join.
    aa = aa.merge(al[["ICODE", "DISPLAY_TYPE", "OPTION_LEVEL", "ALLOCATION_OPTION"]], on="ICODE", how="left")
    stk_grp = ["STORE_NAME", "DIVISION", "SECTION", "DEPARTMENT", "DISPLAY_TYPE", "MRP", "OPTION_LEVEL", "ALLOCATION_OPTION"]
    stk_alloc_option = aa.groupby(stk_grp, as_index=False)[
        ["LM_SL_Q", "MTD_SL_Q", "TTL_STK_Q", "TTL_STK_Q_ADJ"]].sum()

    # ----- T_FNL_OPTION_REQ: final join + OPTION_REQ -----
    final = opt_pbs.merge(
        stk_alloc_option[["STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE", "MRP", "OPTION_LEVEL",
                          "ALLOCATION_OPTION", "LM_SL_Q", "MTD_SL_Q", "TTL_STK_Q", "TTL_STK_Q_ADJ"]],
        on=["STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE", "MRP", "OPTION_LEVEL", "ALLOCATION_OPTION"], how="left")
    for c in ("LM_SL_Q", "MTD_SL_Q", "TTL_STK_Q", "TTL_STK_Q_ADJ"):
        final[c] = final[c].fillna(0)
    final["OPTION_REQ"] = np.maximum(final["OPTION_PBS"].fillna(0) - final["TTL_STK_Q_ADJ"], 0)

    out_cols = ["STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE", "MRP", "OPTION_LEVEL", "ALLOCATION_OPTION",
                "PBS", "PO_PRCT", "OPTION_PBS", "TTL_STK_Q", "TTL_STK_Q_ADJ", "OPTION_REQ"]
    return final[[c for c in out_cols if c in final.columns]]


# Fixed business rule for ART_REQ (not a formula tunable — a specific store
# code, same treatment as OPTION_EXCLUDED_STORES): V_ART_REQ_APPS computes
# SL_7D_Q from GREATEST(WK2, WK3) for this one store instead of the usual
# GREATEST(WK1, WK2).
ART_KDP_STORE = "KDP"


# ---------------- Step: ART_REQ rules engine ----------------
# Python replication of CK_A2166.V_ART_REQ_APPS — the article-level sibling
# of MC_REQ (V_MC_REQ_APPS_2), keyed by STORE_NAME × DEPARTMENT × DISPLAY_TYPE
# × ARTICLE_NAME instead of just department. Structurally very similar to
# compute_mc_req's T_BASE → PBS_ACHV pipeline, but ART_REQ's own FNL_PBS CASE
# is genuinely simpler (2 branches, no MDQ cap, no new-store/peak-summer
# override) — see the "art_rules" comment in pipeline_config.py for the
# itemized differences from MC_REQ.
def compute_art_req(alloc: pd.DataFrame, wk_str: pd.DataFrame,
                     peak_summer: pd.DataFrame, sl_tgt: pd.DataFrame,
                     last_4wk_sl: pd.DataFrame, v3_surge: pd.DataFrame,
                     store_master: pd.DataFrame, spec: dict) -> pd.DataFrame:
    """Recompute ARTICLE_REQ (per store × department × display_type × article)
    from raw tables.

    alloc        : raw art_alloc_raw rows (← V_ART_ALLOCATION, pre-filtered to
                   DIVISION IN MENS/LADIES/KIDS): SHRTNAME, ATTRIBUTE1, DIVISION,
                   SECTION, DEPARTMENT, DISPLAYTPE, ARTICLE_NAME, MC_LISTING,
                   PROJ_1..PROJ_6, MC_STR, PBS, LM_SL_Q, MTD_SL_Q, ADJ_TTL_STK_Q,
                   TTL_STK_Q, STK_Q, INTR_Q, PRD_Q, TO_Q, ...
    wk_str       : art_wk_str rows (← REPORT.T_WEEK_STR):
                   ATTRIBUTE1, ZONE, STORE_GRADE, MIN_WK_STR, MAX_WK_STR
    peak_summer  : art_peak_summer rows (← t_peak_summer_mc), collapsed to one
                   row per DEPARTMENT (PEAK_SUMMER wins over anything else)
    sl_tgt       : art_sl_tgt rows (← v_sl_tgt_art):
                   STORE_NAME, DEPARTMENT, DISPLAY_TYPE, ARTICLE_NAME, TGT_Q, TGT_V, SL_Q, SL_V
    last_4wk_sl  : art_last_4wk_sl rows (← V_LAST_4WK_SL_ST_ART):
                   STORE_NAME, DEPARTMENT, ARTICLE_NAME, DISPLAY_TYPE, WK1, WK2, WK3
    v3_surge     : art_v3_surge rows (← REPORT.T_V3_SURGE):
                   DEPARTMENT, DISPLAY_TYPE, STORE_NAME, V3_SURGE
    store_master : full store_master.csv (STORE_NAME, DISTRICT, STORE_GRADE, ...)
    spec         : cfg["art_rules"] — every tunable formula constant

    Returns one row per STORE_NAME × DEPARTMENT × DISPLAY_TYPE × ARTICLE_NAME
    with REQ + FILL_RATE, matching what Module 5's article_req join reads.
    """
    achv_floor_pbs_fill = float(spec.get("achv_floor_pbs_fill", 0.7))
    achv_floor_default  = float(spec.get("achv_floor_default", 1.0))
    achv_cap_a_grade    = float(spec.get("achv_cap_a_grade", 1.25))
    achv_cap_other      = float(spec.get("achv_cap_other", 1.50))
    pbs_fill_threshold  = float(spec.get("pbs_fill_threshold", 0.85))
    nso_months          = int(spec.get("nso_months", 2))
    bucket_days         = int(spec.get("bucket_days", 30))
    default_v3_surge    = float(spec.get("default_v3_surge", 1))

    key_cols = ["STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE", "ARTICLE_NAME"]

    # ----- T_BASE: V_ART_ALLOCATION filtered to MENS/LADIES/KIDS, joined to store master -----
    a = alloc.copy()
    a = a[a.get("DIVISION", pd.Series("", index=a.index)).astype(str).str.upper().isin(["MENS", "LADIES", "KIDS"])]
    a = a.rename(columns={"SHRTNAME": "STORE_NAME", "DISPLAYTPE": "DISPLAY_TYPE"})
    sm_cols = [c for c in ("STORE_NAME", "LOCATION", "STORE_STATUS", "OPENING_DATE",
                            "STORE_TAG", "VM_FILTER", "STORE_GRADE", "CLUSTER_TYPE", "DISTRICT")
               if c in store_master.columns]
    sm = store_master[sm_cols].drop_duplicates(subset=["STORE_NAME"])
    base = a.merge(sm, on="STORE_NAME", how="left")

    for c in ("PROJ_1", "PROJ_2", "PROJ_3", "PROJ_4", "PROJ_5", "PROJ_6",
              "MC_STR", "PBS", "ADJ_TTL_STK_Q", "TTL_STK_Q", "LM_SL_Q", "MTD_SL_Q"):
        if c in base.columns:
            base[c] = pd.to_numeric(base[c], errors="coerce").fillna(0)
        else:
            base[c] = 0.0
    # PBS itself is GREATEST(A.PBS, 0) in the view.
    base["PBS"] = base["PBS"].clip(lower=0)

    # ----- T_PEAK_SUMMER: F.ATTRIBUTE1 straight from a LEFT JOIN on DEPARTMENT — -----
    # unlike compute_mc_req, the view does NOT NVL/coalesce this back to the
    # original ATTRIBUTE1 on a miss (see T_ART_BASE's plain "F.ATTRIBUTE1"), so a
    # department absent from t_peak_summer_mc genuinely goes to NULL here.
    if "ATTRIBUTE1" in peak_summer.columns and "DEPARTMENT" in peak_summer.columns:
        ps = peak_summer.copy()
        has_peak = ps.groupby("DEPARTMENT")["ATTRIBUTE1"].apply(lambda s: (s.astype(str).str.upper() == "PEAK_SUMMER").any())
        non_peak = ps[ps["ATTRIBUTE1"].astype(str).str.upper() != "PEAK_SUMMER"]
        fallback = non_peak.groupby("DEPARTMENT")["ATTRIBUTE1"].max()
        collapsed = has_peak.map({True: "PEAK_SUMMER"}).where(has_peak, fallback)
        ps_flat = collapsed.reset_index()
        ps_flat.columns = ["DEPARTMENT", "ATTRIBUTE1"]
    else:
        ps_flat = pd.DataFrame(columns=["DEPARTMENT", "ATTRIBUTE1"])
    base = base.drop(columns=[c for c in ["ATTRIBUTE1"] if c in base.columns])
    base = base.merge(ps_flat, on="DEPARTMENT", how="left")  # NaN on a miss — left as NaN, not coalesced.

    # ----- T_V3_SURGE: per (STORE_NAME, DEPARTMENT, DISPLAY_TYPE) surge multiplier -----
    vs = v3_surge[[c for c in ("DEPARTMENT", "DISPLAY_TYPE", "STORE_NAME", "V3_SURGE")
                    if c in v3_surge.columns]].drop_duplicates()
    if "V3_SURGE" in vs.columns:
        vs["V3_SURGE"] = pd.to_numeric(vs["V3_SURGE"], errors="coerce")
    base = base.merge(vs, on=[c for c in ("STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE") if c in vs.columns], how="left")
    surge_matched = base["V3_SURGE"].notna() if "V3_SURGE" in base.columns else pd.Series(False, index=base.index)
    if "V3_SURGE" not in base.columns:
        base["V3_SURGE"] = float("nan")
    base["V3_SURGE"] = base["V3_SURGE"].fillna(default_v3_surge)
    base["SURGE_MATCH_FLAG"] = np.where(surge_matched, "Y", "N")

    # ----- T_AOP_TGT: per (STORE, DEPARTMENT, DISPLAY_TYPE, ARTICLE_NAME) target — ACHV_PER hardcoded to 1 -----
    at_cols = [c for c in ("STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE", "ARTICLE_NAME", "TGT_Q", "TGT_V", "SL_Q", "SL_V")
                if c in sl_tgt.columns]
    at = sl_tgt[at_cols].drop_duplicates(subset=[c for c in key_cols if c in at_cols])
    base = base.merge(at, on=[c for c in key_cols if c in at.columns], how="left")
    for c in ("TGT_Q", "TGT_V", "SL_Q", "SL_V"):
        if c in base.columns:
            base[c] = pd.to_numeric(base[c], errors="coerce").fillna(0)
        else:
            base[c] = 0.0
    base["ACHV_PER"] = 1.0  # the view hardcodes this to 1 in T_AOP_TGT.

    # ----- T_WK_SL: WK1..WK3 → SL_7D_Q, with the KDP-store exception -----
    sl_cols = [c for c in ("STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE", "ARTICLE_NAME", "WK1", "WK2", "WK3")
                if c in last_4wk_sl.columns]
    sl = last_4wk_sl[sl_cols].drop_duplicates(subset=[c for c in key_cols if c in sl_cols])
    for c in ("WK1", "WK2", "WK3"):
        if c in sl.columns:
            sl[c] = pd.to_numeric(sl[c], errors="coerce").fillna(0)
    base = base.merge(sl, on=[c for c in key_cols if c in sl.columns], how="left")
    for c in ("WK1", "WK2", "WK3"):
        if c in base.columns:
            base[c] = base[c].fillna(0)
        else:
            base[c] = 0.0
    # CASE WHEN A.SHRTNAME='KDP' THEN GREATEST(WK2,WK3) ELSE GREATEST(WK1,WK2) END.
    is_kdp = base["STORE_NAME"].astype(str).str.upper() == ART_KDP_STORE
    base["SL_7D_Q"] = np.where(is_kdp, base[["WK2", "WK3"]].max(axis=1), base[["WK1", "WK2"]].max(axis=1))

    # ----- T_WK_STR: MIN_WK_STR/MAX_WK_STR by (ATTRIBUTE1, ZONE=DISTRICT, STORE_GRADE) -----
    ws_cols = [c for c in ("ATTRIBUTE1", "ZONE", "STORE_GRADE", "MIN_WK_STR", "MAX_WK_STR") if c in wk_str.columns]
    ws = wk_str[ws_cols].drop_duplicates()
    for c in ("MIN_WK_STR", "MAX_WK_STR"):
        if c in ws.columns:
            ws[c] = pd.to_numeric(ws[c], errors="coerce")
    left_ws = base.rename(columns={"DISTRICT": "ZONE"})
    left_ws = left_ws.merge(ws, on=[c for c in ("ATTRIBUTE1", "ZONE", "STORE_GRADE") if c in ws.columns], how="left")
    base["MIN_WK_STR"] = pd.to_numeric(left_ws.get("MIN_WK_STR"), errors="coerce").fillna(0).values
    base["MAX_WK_STR"] = pd.to_numeric(left_ws.get("MAX_WK_STR"), errors="coerce").fillna(0).values

    # ----- PBS_FILL: 0 when PBS=0, else ADJ_TTL_STK_Q / PBS -----
    base["PBS_FILL"] = np.where(base["PBS"] == 0, 0.0, base["ADJ_TTL_STK_Q"] / base["PBS"].replace({0: np.nan}))
    base["PBS_FILL"] = base["PBS_FILL"].fillna(0)

    # ----- PBS_ACHV — 6-month weighted projection. PROJ_1's achievement clamp -----
    # has only 2 branches here (null-open → 1, else high-fill/else clamp) — no
    # separate WINTER branch inline (that only appears in the view's dead
    # USE_ACH column, computed but never read downstream — not replicated,
    # same precedent as compute_mc_req's USE_ACH).
    today = pd.Timestamp.now().normalize()
    if "OPENING_DATE" in base.columns:
        open_date = pd.to_datetime(base["OPENING_DATE"], errors="coerce")
    else:
        open_date = pd.Series(pd.NaT, index=base.index)
    epoch_2000 = pd.Timestamp("2000-01-01")
    is_null_open = open_date.isna() | (open_date == epoch_2000)
    is_ap_grade = base["STORE_GRADE"].astype(str).str.strip().str.upper().isin(["A", "A+"])
    high_fill = base["PBS_FILL"] > pbs_fill_threshold

    nso_cutoff = today.replace(day=1) - pd.DateOffset(months=nso_months)
    is_nso = open_date >= nso_cutoff

    cap = np.where(is_nso | is_ap_grade, achv_cap_a_grade, achv_cap_other)
    high_fill_clamp = np.minimum(np.maximum(base["ACHV_PER"], achv_floor_pbs_fill), cap)
    other_clamp = np.minimum(np.maximum(base["ACHV_PER"], achv_floor_default),
                              np.where(is_ap_grade, achv_cap_a_grade, achv_cap_other))
    achv_multiplier = np.where(is_null_open, 1.0, np.where(high_fill, high_fill_clamp, other_clamp))

    def bucket_weight(offset):
        return np.minimum(np.maximum(base["MC_STR"] - offset, 0), bucket_days)

    proj1_contrib = base["PROJ_1"] * base["V3_SURGE"].fillna(default_v3_surge) * achv_multiplier * bucket_weight(0)
    other_contrib = sum(base[f"PROJ_{i}"] * base["V3_SURGE"].fillna(default_v3_surge) * bucket_weight((i - 1) * bucket_days)
                          for i in range(2, 7))
    base["PBS_ACHV"] = ((proj1_contrib + other_contrib) / bucket_days).round(0)

    # ----- FNL_PBS — the simple 2-branch CASE (no MDQ cap, no peak-summer/new-store override) -----
    zero_recent_sales = base["SL_7D_Q"] <= 0
    sales_min_projection = base["SL_7D_Q"] / 7 * base["MIN_WK_STR"]
    sales_max_projection = base["SL_7D_Q"] / 7 * base["MAX_WK_STR"]
    sales_floor = np.maximum(np.minimum(sales_min_projection, sales_max_projection), base["PBS_ACHV"])
    base["FNL_PBS"] = np.round(np.where(zero_recent_sales, base["PBS"], sales_floor), 0)

    # ----- REQ / FILL_RATE / EXCESS -----
    base["REQ"] = np.maximum(base["FNL_PBS"] - base["ADJ_TTL_STK_Q"], 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        base["FILL_RATE"] = np.where(base["FNL_PBS"] == 0, 0.0,
                                       (base["ADJ_TTL_STK_Q"] / base["FNL_PBS"]).round(2))
    base["EXCESS"] = np.maximum(base["ADJ_TTL_STK_Q"] - base["FNL_PBS"], 0)

    out_cols = key_cols + [
        "ATTRIBUTE1", "DIVISION", "SECTION", "MC_LISTING",
        "MC_STR", "PBS", "PBS_FILL", "PBS_ACHV",
        "ADJ_TTL_STK_Q", "TTL_STK_Q", "SL_7D_Q",
        "V3_SURGE", "MIN_WK_STR", "MAX_WK_STR", "SURGE_MATCH_FLAG",
        "FNL_PBS", "REQ", "FILL_RATE", "EXCESS",
    ]
    return base[[c for c in out_cols if c in base.columns]]


def _blank_to_nan(df):
    """Pipeline CSVs are read with dtype=str / keep_default_na=False, so Oracle NULLs arrive as ''.
    The view-replica engines model NULL explicitly (NaN), so blanks are mapped back first."""
    if isinstance(df, pd.DataFrame):
        obj = df.select_dtypes(include="object").columns
        if len(obj):
            df = df.copy()
            df[obj] = df[obj].replace({"": np.nan})
    return df


def _blank_nan_inputs(fn):
    import functools

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        return fn(*[_blank_to_nan(a) for a in args], **{k: _blank_to_nan(v) for k, v in kwargs.items()})
    return wrapper


def _ora_round(x, nd: int = 0):
    """Oracle ROUND(): half away from zero (pandas/numpy round half-to-even)."""
    x = pd.to_numeric(pd.Series(x), errors="coerce") if not isinstance(x, pd.Series) else x
    f = 10 ** nd
    return np.sign(x) * np.floor(np.abs(x) * f + 0.5 + 1e-9) / f


# ---------------- Step: ARTICLE_REQ rules engine, view version 2 ----------------
# Python replication of CK_A2166.V_ART_REQ_APPS_2 (the grid-driven rewrite):
#   * achievement multiplier USE_ACH comes from REPORT.T_ACHIV_GRID
#     (ATTRIBUTE1 × STORE_TAG × STORE_GRADE → PBS_FILL_RATE_CAP / MIN / MAX)
#   * PROJ_2..6 are scaled by AW_SURGE (REPORT.T_winter_surge_shubham)
#   * FNL_PBS = LEAST(PBS_ACHV, PBS); store BWR floors it at MAX_SLQ/7*45
#   * ACHV_PER is the literal 1 when the (store, dept, display, article) target
#     row exists, else 0 (NVL(D.ACHV_PER, 0) over a hardcoded 1).
@_blank_nan_inputs
def compute_art_req_v2(alloc: pd.DataFrame, sl_tgt: pd.DataFrame,
                       last_4wk_sl: pd.DataFrame, v3_surge: pd.DataFrame,
                       achv_grid: pd.DataFrame, aw_surge: pd.DataFrame,
                       store_master: pd.DataFrame, spec: dict) -> pd.DataFrame:
    """One row per STORE_NAME × DEPARTMENT × DISPLAY_TYPE × ARTICLE_NAME.

    alloc        : art_alloc_raw (← V_ART_ALLOCATION, MENS/LADIES/KIDS)
    sl_tgt       : art_sl_tgt (← v_sl_tgt_art)
    last_4wk_sl  : art_last_4wk_sl (← V_LAST_4WK_SL_ST_ART; needs MAX_SLQ)
    v3_surge     : art_v3_surge (← REPORT.T_V3_SURGE)
    achv_grid    : art_achv_grid (← REPORT.T_ACHIV_GRID)
    aw_surge     : art_aw_surge (STORE_NAME, DEPARTMENT, PROJ_SURGE ← T_winter_surge_shubham)
    store_master : needs STORE_NAME, OPENING_DATE, STORE_TAG, STORE_GRADE, DISTRICT
    spec         : cfg["art_rules"]
    """
    bucket_days     = int(spec.get("bucket_days", 30))
    nso_months      = int(spec.get("nso_months", 2))
    default_surge   = float(spec.get("default_v3_surge", 1))
    default_aw      = float(spec.get("default_aw_surge", 1))
    default_achv    = float(spec.get("achv_no_grid_default", 1))
    special_store   = str(spec.get("special_store", "BWR")).strip().upper()
    special_days    = float(spec.get("special_store_days", 45))
    key = ["STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE", "ARTICLE_NAME"]

    def num(df, cols):
        for c in cols:
            df[c] = pd.to_numeric(df[c], errors="coerce") if c in df.columns else np.nan
        return df

    # ----- T_BASE -----
    a = alloc.copy()
    a = a[a.get("DIVISION", pd.Series("", index=a.index)).astype(str).str.upper().isin(["MENS", "LADIES", "KIDS"])]
    a = a.rename(columns={"SHRTNAME": "STORE_NAME", "DISPLAYTPE": "DISPLAY_TYPE"})
    sm_cols = [c for c in ("STORE_NAME", "LOCATION", "STORE_STATUS", "OPENING_DATE", "STORE_TAG",
                            "STORE_GRADE", "PLNG_STORE_TAG", "CLUSTER_TYPE", "DISTRICT")
               if c in store_master.columns]
    sm = store_master[sm_cols].drop_duplicates(subset=["STORE_NAME"])
    base = a.merge(sm, on="STORE_NAME", how="left")
    base = num(base, ["PROJ_1", "PROJ_2", "PROJ_3", "PROJ_4", "PROJ_5", "PROJ_6", "MC_STR",
                      "PBS", "ADJ_TTL_STK_Q"])
    for c in ("STORE_TAG", "STORE_GRADE", "ATTRIBUTE1"):
        if c not in base.columns:
            base[c] = np.nan

    # ----- T_V3_SRG / T_AW_SURGE / T_AOP_TGT / T_ACHV_GRID joins -----
    vs = v3_surge[[c for c in ("STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE", "V3_SURGE") if c in v3_surge.columns]].copy()
    vs["V3_SURGE"] = pd.to_numeric(vs["V3_SURGE"], errors="coerce")
    vs = vs.drop_duplicates(subset=["STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE"])
    base = base.merge(vs, on=["STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE"], how="left")
    base["V3_SURGE"] = base["V3_SURGE"].fillna(default_surge)

    aw = aw_surge[[c for c in ("STORE_NAME", "DEPARTMENT", "PROJ_SURGE") if c in aw_surge.columns]].copy()
    aw["PROJ_SURGE"] = pd.to_numeric(aw["PROJ_SURGE"], errors="coerce")
    aw = aw.drop_duplicates(subset=["STORE_NAME", "DEPARTMENT"]).rename(columns={"PROJ_SURGE": "AW_SURGE"})
    base = base.merge(aw, on=["STORE_NAME", "DEPARTMENT"], how="left")
    base["AW_SURGE"] = base["AW_SURGE"].fillna(default_aw)

    tg = sl_tgt[[c for c in key + ["TGT_Q", "TGT_V", "SL_Q", "SL_V"] if c in sl_tgt.columns]].copy()
    tg = tg.drop_duplicates(subset=key)
    tg["_TGT_HIT"] = 1.0
    base = base.merge(tg, on=key, how="left")
    for c in ("TGT_Q", "TGT_V", "SL_Q", "SL_V"):
        base[c] = pd.to_numeric(base[c], errors="coerce").fillna(0) if c in base.columns else 0.0
    base["ACHV_PER"] = base["_TGT_HIT"].fillna(0.0)      # NVL(D.ACHV_PER,0) over literal 1
    base = base.drop(columns=["_TGT_HIT"])

    ag = achv_grid[[c for c in ("ATTRIBUTE1", "STORE_TAG", "STORE_GRADE", "PBS_FILL_RATE_CAP",
                                "ACHIV_GRID_MIN", "ACHIV_GRID_MAX") if c in achv_grid.columns]].copy()
    for c in ("PBS_FILL_RATE_CAP", "ACHIV_GRID_MIN", "ACHIV_GRID_MAX"):
        ag[c] = pd.to_numeric(ag[c], errors="coerce")
    ag = ag.drop_duplicates(subset=["ATTRIBUTE1", "STORE_TAG", "STORE_GRADE"])
    base = base.merge(ag, on=["ATTRIBUTE1", "STORE_TAG", "STORE_GRADE"], how="left")

    # ----- surge-scaled projections, PBS_FILL -----
    pbs_raw = base["PBS"]
    base["PBS"] = pbs_raw.clip(lower=0)
    for i in range(1, 7):
        base[f"PROJ_{i}_SURGE"] = (base[f"PROJ_{i}"] * base["V3_SURGE"]).fillna(0)
    base["PBS_SURGE"] = (base["PBS"] * base["V3_SURGE"]).fillna(0)
    with np.errstate(divide="ignore", invalid="ignore"):
        fill = base["ADJ_TTL_STK_Q"] / pbs_raw
    base["PBS_FILL"] = np.where(pbs_raw.fillna(0) <= 0, 0.0, fill)
    base["PBS_FILL"] = pd.Series(base["PBS_FILL"], index=base.index).fillna(0)

    # ----- USE_ACH (T_BASE_3) -----
    attr = base["ATTRIBUTE1"].astype(str).str.upper()
    open_date = pd.to_datetime(base["OPENING_DATE"], errors="coerce") if "OPENING_DATE" in base.columns \
        else pd.Series(pd.NaT, index=base.index)
    today = pd.Timestamp.now().normalize()
    nso_cut = today.replace(day=1) - pd.DateOffset(months=nso_months)
    gmin, gmax, cap = base["ACHIV_GRID_MIN"], base["ACHIV_GRID_MAX"], base["PBS_FILL_RATE_CAP"]
    hvy = attr == "HVY WINTER"
    null_open = open_date.isna() | (open_date == pd.Timestamp("2000-01-01"))
    no_grid = gmin.isna() | gmax.isna()
    floor_hi = np.where((attr == "LT WINTER") | (open_date >= nso_cut), 1.0, gmin)
    hi = np.minimum(np.maximum(base["ACHV_PER"], floor_hi), gmax)
    lo = np.minimum(np.maximum(base["ACHV_PER"], gmin), gmax)
    over_cap = (base["PBS_FILL"] > cap).fillna(False)
    base["USE_ACH"] = np.where(hvy | null_open | no_grid, default_achv, np.where(over_cap, hi, lo))

    # ----- PBS_ACHV (T_BASE_3B) -----
    mc_str = base["MC_STR"].fillna(0)
    def w(off): return np.minimum(np.maximum(mc_str - off, 0), bucket_days)
    tot = base["PROJ_1_SURGE"] * base["USE_ACH"] * w(0)
    for i in range(2, 7):
        tot = tot + base[f"PROJ_{i}_SURGE"] * base["AW_SURGE"] * w((i - 1) * bucket_days)
    base["PBS_ACHV"] = _ora_round(tot / bucket_days, 0)

    # ----- FNL_PBS (T_BASE_4): special store floors at MAX_SLQ/7*days -----
    wk = last_4wk_sl[[c for c in key + ["MAX_SLQ"] if c in last_4wk_sl.columns]].copy()
    wk["MAX_SLQ"] = pd.to_numeric(wk["MAX_SLQ"], errors="coerce") if "MAX_SLQ" in wk.columns else np.nan
    wk = wk.drop_duplicates(subset=key)
    base = base.merge(wk, on=key, how="left")
    least = np.minimum(base["PBS_ACHV"], base["PBS"])
    special = (base["STORE_NAME"].astype(str).str.upper() == special_store)
    sp_val = np.maximum(least, base["MAX_SLQ"] / 7 * special_days)      # NULL MAX_SLQ → NULL (GREATEST)
    base["FNL_PBS"] = np.where(special, sp_val, least)

    # ----- REQ / EXCESS / FILL_RATE (T_BASE_5/6) -----
    fnl = base["FNL_PBS"]; adj = base["ADJ_TTL_STK_Q"]
    base["REQ"] = np.maximum(fnl.fillna(0) - adj.fillna(0), 0)
    base["EXCESS"] = np.maximum(adj.fillna(0) - fnl.fillna(0), 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        fr = adj / fnl.where(fnl != 0)
    base["FILL_RATE"] = _ora_round(fr.fillna(0), 2)

    out_cols = key + [
        "ATTRIBUTE1", "DIVISION", "SECTION", "MC_LISTING", "STORE_GRADE", "STORE_TAG",
        "MC_STR", "PBS", "PBS_FILL", "PBS_ACHV", "ADJ_TTL_STK_Q", "TTL_STK_Q",
        "V3_SURGE", "AW_SURGE", "ACHIV_GRID_MIN", "ACHIV_GRID_MAX", "PBS_FILL_RATE_CAP", "USE_ACH",
        "MAX_SLQ", "FNL_PBS", "REQ", "FILL_RATE", "EXCESS",
    ]
    return base[[c for c in out_cols if c in base.columns]]


# ---------------- Step: MC_REQ rules engine, view version 2 ----------------
# Python replication of CK_A2166.V_MC_REQ_APPS (grid-driven, same USE_ACH /
# PBS_ACHV maths as V_ART_REQ_APPS_2 but at MC grain), plus (LIVE definition —
# the Nov-13 workbook copy of this view was already stale):
#   * FNL_PBS, MDQ > 0 & winter attribute (PREWINTER/LT WINTER/HVY WINTER):
#       GREATEST(LEAST(PBS_ACHV, MDQ*2), ROS_Q*2 for UP/CH/MP/BIHAR else ROS_Q*4)
#     where ROS_Q = GREATEST(WK1..WK4) from V_LAST_4WK_SL_ST_MC_NEW (NULL → NULL);
#   * MDQ > 0 otherwise: LEAST(PBS_ACHV, MDQ*1.5); no MDQ: LEAST(PBS_ACHV, PBS);
#   * MC_LISTING is passed through untouched (no winter-surge override);
#   * PBS is the raw V_MC_ALLOCATION PBS (not clamped at 0) in this view;
#   * ACHV_PER is the real v_sl_tgt_mc.ACHV_PER (0 when no target row).
@_blank_nan_inputs
def compute_mc_req_v2(mc_alloc: pd.DataFrame, sl_tgt: pd.DataFrame, mdq: pd.DataFrame,
                      v3_surge: pd.DataFrame, achv_grid: pd.DataFrame, aw_surge: pd.DataFrame,
                      store_master: pd.DataFrame, spec: dict,
                      ros: pd.DataFrame | None = None) -> pd.DataFrame:
    """One row per STORE_NAME × DEPARTMENT × DISPLAY_TYPE."""
    bucket_days   = int(spec.get("bucket_days", 30))
    nso_months    = int(spec.get("nso_months", 2))
    default_surge = float(spec.get("default_v3_surge", 1))
    default_aw    = float(spec.get("default_aw_surge", 1))
    default_achv  = float(spec.get("achv_no_grid_default", 1))
    mdq_win_mult  = float(spec.get("mdq_cap_multiplier", 2))
    mdq_oth_mult  = float(spec.get("mdq_cap_multiplier_other", 1.5))
    winter_attrs  = [str(x).upper() for x in spec.get("mdq_winter_attrs", ["PREWINTER", "LT WINTER", "HVY WINTER"])]
    ros_states    = [str(x).upper() for x in spec.get("ros_low_states", ["UP", "CH", "MP", "BIHAR"])]
    ros_mult_low  = float(spec.get("ros_mult_low_states", 2))
    ros_mult_oth  = float(spec.get("ros_mult_other", 4))
    key = ["STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE"]

    a = mc_alloc.copy()
    a = a[a.get("DIVISION", pd.Series("", index=a.index)).astype(str).str.upper().isin(["MENS", "LADIES", "KIDS"])]
    a = a.rename(columns={"SHRTNAME": "STORE_NAME", "DISPLAYTPE": "DISPLAY_TYPE"})
    sm_cols = [c for c in ("STORE_NAME", "LOCATION", "STORE_STATUS", "OPENING_DATE", "STORE_TAG",
                            "STORE_GRADE", "PLNG_STORE_TAG", "CLUSTER_TYPE", "DISTRICT", "STATE") if c in store_master.columns]
    base = a.merge(store_master[sm_cols].drop_duplicates(subset=["STORE_NAME"]).rename(columns={"STATE": "ST_STATE"}),
                   on="STORE_NAME", how="left")
    for c in ("PROJ_1", "PROJ_2", "PROJ_3", "PROJ_4", "PROJ_5", "PROJ_6", "MC_STR", "PBS", "ADJ_TTL_STK_Q"):
        base[c] = pd.to_numeric(base[c], errors="coerce") if c in base.columns else np.nan
    for c in ("STORE_TAG", "STORE_GRADE", "ATTRIBUTE1"):
        if c not in base.columns:
            base[c] = np.nan

    vs = v3_surge[[c for c in key + ["V3_SURGE"] if c in v3_surge.columns]].copy()
    vs["V3_SURGE"] = pd.to_numeric(vs["V3_SURGE"], errors="coerce")
    base = base.merge(vs.drop_duplicates(subset=key), on=key, how="left")
    base["V3_SURGE"] = base["V3_SURGE"].fillna(default_surge)

    aw = aw_surge[[c for c in ("STORE_NAME", "DEPARTMENT", "PROJ_SURGE") if c in aw_surge.columns]].copy()
    aw["PROJ_SURGE"] = pd.to_numeric(aw["PROJ_SURGE"], errors="coerce")
    aw = aw.drop_duplicates(subset=["STORE_NAME", "DEPARTMENT"])
    base = base.merge(aw, on=["STORE_NAME", "DEPARTMENT"], how="left")
    base["AW_SURGE"] = base["PROJ_SURGE"].fillna(default_aw)
    base = base.drop(columns=["PROJ_SURGE"])

    tg = sl_tgt[[c for c in key + ["TGT_Q", "TGT_V", "SL_Q", "SL_V", "ACHV_PER"] if c in sl_tgt.columns]].copy()
    base = base.merge(tg.drop_duplicates(subset=key), on=key, how="left")
    for c in ("TGT_Q", "TGT_V", "SL_Q", "SL_V", "ACHV_PER"):
        base[c] = pd.to_numeric(base[c], errors="coerce").fillna(0) if c in base.columns else 0.0

    md = mdq[[c for c in key + ["MDQ"] if c in mdq.columns]].copy()
    md["MDQ"] = pd.to_numeric(md["MDQ"], errors="coerce")
    md = md.groupby(key, as_index=False)["MDQ"].max()
    base = base.merge(md, on=key, how="left")
    base["MDQ"] = base["MDQ"].fillna(0)

    ag = achv_grid[[c for c in ("ATTRIBUTE1", "STORE_TAG", "STORE_GRADE", "PBS_FILL_RATE_CAP",
                                "ACHIV_GRID_MIN", "ACHIV_GRID_MAX") if c in achv_grid.columns]].copy()
    for c in ("PBS_FILL_RATE_CAP", "ACHIV_GRID_MIN", "ACHIV_GRID_MAX"):
        ag[c] = pd.to_numeric(ag[c], errors="coerce")
    base = base.merge(ag.drop_duplicates(subset=["ATTRIBUTE1", "STORE_TAG", "STORE_GRADE"]),
                      on=["ATTRIBUTE1", "STORE_TAG", "STORE_GRADE"], how="left")

    pbs = base["PBS"]
    for i in range(1, 7):
        base[f"PROJ_{i}_SURGE"] = (base[f"PROJ_{i}"] * base["V3_SURGE"]).fillna(0)
    base["PBS_SURGE"] = (pbs * base["V3_SURGE"]).fillna(0)
    with np.errstate(divide="ignore", invalid="ignore"):
        fill = base["ADJ_TTL_STK_Q"] / pbs
    base["PBS_FILL"] = pd.Series(np.where(pbs.fillna(0) == 0, 0.0, fill), index=base.index).fillna(0)

    attr = base["ATTRIBUTE1"].astype(str).str.upper()
    open_date = pd.to_datetime(base["OPENING_DATE"], errors="coerce") if "OPENING_DATE" in base.columns \
        else pd.Series(pd.NaT, index=base.index)
    nso_cut = pd.Timestamp.now().normalize().replace(day=1) - pd.DateOffset(months=nso_months)
    gmin, gmax, cap = base["ACHIV_GRID_MIN"], base["ACHIV_GRID_MAX"], base["PBS_FILL_RATE_CAP"]
    null_open = open_date.isna() | (open_date == pd.Timestamp("2000-01-01"))
    floor_hi = np.where((attr == "LT WINTER") | (open_date >= nso_cut), 1.0, gmin)
    hi = np.minimum(np.maximum(base["ACHV_PER"], floor_hi), gmax)
    lo = np.minimum(np.maximum(base["ACHV_PER"], gmin), gmax)
    over_cap = (base["PBS_FILL"] > cap).fillna(False)
    base["USE_ACH"] = np.where((attr == "HVY WINTER") | null_open | gmin.isna() | gmax.isna(),
                               default_achv, np.where(over_cap, hi, lo))

    mc_str = base["MC_STR"].fillna(0)
    def w(off): return np.minimum(np.maximum(mc_str - off, 0), bucket_days)
    tot = base["PROJ_1_SURGE"] * base["USE_ACH"] * w(0)
    for i in range(2, 7):
        tot = tot + base[f"PROJ_{i}_SURGE"] * base["AW_SURGE"] * w((i - 1) * bucket_days)
    base["PBS_ACHV"] = _ora_round(tot / bucket_days, 0)

    mdq_v = base["MDQ"]
    winter = attr.isin(winter_attrs)
    plain = np.minimum(base["PBS_ACHV"], pbs)                       # LEAST(PBS_ACHV, PBS)
    if ros is not None and len(ros):
        r = ros[[c for c in key + ["WK1", "WK2", "WK3", "WK4"] if c in ros.columns]].copy()
        for c in ("WK1", "WK2", "WK3", "WK4"):
            r[c] = pd.to_numeric(r[c], errors="coerce") if c in r.columns else np.nan
        r["ROS_Q"] = r[["WK1", "WK2", "WK3", "WK4"]].max(axis=1, skipna=False)   # GREATEST → NULL if any NULL
        base = base.merge(r[key + ["ROS_Q"]].drop_duplicates(subset=key), on=key, how="left")
    else:
        base["ROS_Q"] = np.nan
    st = base["ST_STATE"].astype(str).str.upper() if "ST_STATE" in base.columns else pd.Series("", index=base.index)
    ros_floor = base["ROS_Q"] * np.where(st.isin(ros_states), ros_mult_low, ros_mult_oth)
    win_val = np.maximum(np.minimum(base["PBS_ACHV"], mdq_v * mdq_win_mult), ros_floor)   # NaN if no ROS row
    oth_val = np.minimum(base["PBS_ACHV"], mdq_v * mdq_oth_mult)
    base["FNL_PBS"] = np.where((mdq_v > 0) & winter, win_val, np.where(mdq_v > 0, oth_val, plain))

    fnl = pd.Series(base["FNL_PBS"], index=base.index); adj = base["ADJ_TTL_STK_Q"]
    base["REQ"] = np.maximum(fnl.fillna(0) - adj.fillna(0), 0)
    base["EXCESS"] = np.maximum(adj.fillna(0) - fnl.fillna(0), 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        fr = adj / fnl.where(fnl != 0)
    base["FILL_RATE"] = _ora_round(fr.fillna(0), 2)

    out_cols = key + ["ATTRIBUTE1", "DIVISION", "SECTION", "MC_LISTING", "STORE_GRADE", "STORE_TAG",
                      "MDQ", "MC_STR", "PBS", "PBS_FILL", "PBS_ACHV", "ADJ_TTL_STK_Q", "TTL_STK_Q",
                      "V3_SURGE", "AW_SURGE", "ACHIV_GRID_MIN", "ACHIV_GRID_MAX", "PBS_FILL_RATE_CAP",
                      "ACHV_PER", "USE_ACH", "ROS_Q", "FNL_PBS", "REQ", "FILL_RATE", "EXCESS"]
    return base[[c for c in out_cols if c in base.columns]]


# ---------------- Step: MRP_REQ rules engine, view version 2 ----------------
# Python replication of CK_A2166.V_MRP_REQ_APPS_2. Differences from the v1
# engine below, all taken from the view text:
#   * achievement multiplier is flat: 1 for a NULL/2000-01-01 open date, else
#     LEAST(GREATEST(ACHV_PER, floor), cap) with floor 1 / cap 2 (no grade or
#     WINTER branches);
#   * ACHV_PER is the literal 1 on a target hit. In PBS_ACHV the view reads the
#     JOINED column (NULL on a miss, so PROJ_1 contributes 0 there); the
#     displayed ACHV_PER/USE_ACH use NVL(...,0);
#   * PROJ_2..6 are not scaled; SL_7D_Q is V_LAST_4WK_SL_ST_MRP.MAX_SLQ and
#     SL_2W_Q is GREATEST(WK1, WK2, WK3);
#   * FNL_PBS has NO NVL around the sales terms, so Oracle NULLs propagate
#     (NaN here) — e.g. a NULL OPENING_DATE with sales > 0 gives a NULL FNL_PBS
#     and a NULL REQ.
@_blank_nan_inputs
def compute_mrp_req_v2(alloc: pd.DataFrame, sl_tgt: pd.DataFrame,
                       last_4wk_sl: pd.DataFrame, store_master: pd.DataFrame,
                       spec: dict) -> pd.DataFrame:
    """One row per STORE_NAME × DEPARTMENT × DISPLAY_TYPE × ARTICLE_NAME × MRP."""
    bucket_days   = int(spec.get("bucket_days", 30))
    nso_months    = int(spec.get("nso_months", 2))
    achv_floor    = float(spec.get("achv_floor_v2", 1))
    achv_cap      = float(spec.get("achv_cap_v2", 2))
    lookback_cap  = float(spec.get("sales_lookback_cap_days", 7))
    new_scale     = float(spec.get("new_store_scale_days", 60))
    steady_scale  = float(spec.get("steady_state_scale_days", 90))
    key = ["STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE", "ARTICLE_NAME", "MRP"]

    a = alloc.copy()
    a = a[a.get("DIVISION", pd.Series("", index=a.index)).astype(str).str.upper().isin(["MENS", "LADIES", "KIDS"])]
    a = a.rename(columns={"SHRTNAME": "STORE_NAME", "DISPLAYTPE": "DISPLAY_TYPE"})
    sm_cols = [c for c in ("STORE_NAME", "OPENING_DATE", "STORE_GRADE") if c in store_master.columns]
    sm = store_master[sm_cols].drop_duplicates(subset=["STORE_NAME"])
    base = a.merge(sm, on="STORE_NAME", how="left")
    for c in ("PROJ_1", "PROJ_2", "PROJ_3", "PROJ_4", "PROJ_5", "PROJ_6", "MC_STR", "PBS", "ADJ_TTL_STK_Q"):
        base[c] = pd.to_numeric(base[c], errors="coerce") if c in base.columns else np.nan
    # MRP is a join key on both sides — compare as normalised strings
    def _k(df):
        df = df.copy()
        df["MRP"] = pd.to_numeric(df["MRP"], errors="coerce")
        return df
    base = _k(base)

    # ----- T_SL_TGT (ACHV_PER literal 1 on a hit) -----
    tg = _k(sl_tgt)[[c for c in key + ["TGT_Q", "TGT_V", "SL_Q", "SL_V"] if c in sl_tgt.columns]]
    tg = tg.drop_duplicates(subset=key)
    tg["_HIT"] = 1.0
    base = base.merge(tg, on=key, how="left")
    for c in ("TGT_Q", "TGT_V", "SL_Q", "SL_V"):
        base[c] = pd.to_numeric(base[c], errors="coerce").fillna(0) if c in base.columns else 0.0
    achv_join = base["_HIT"]                       # 1 on a hit, NaN on a miss (what PBS_ACHV sees)
    base["ACHV_PER"] = achv_join.fillna(0.0)       # NVL(ACHV_PER, 0) — the displayed column
    base = base.drop(columns=["_HIT"])

    # ----- T_WK_SL -----
    wk = _k(last_4wk_sl)
    wk_cols = [c for c in key + ["WK1", "WK2", "WK3", "MAX_SLQ"] if c in wk.columns]
    wk = wk[wk_cols].drop_duplicates(subset=key)
    for c in ("WK1", "WK2", "WK3", "MAX_SLQ"):
        wk[c] = pd.to_numeric(wk[c], errors="coerce") if c in wk.columns else np.nan
    wk["SL_2W_Q"] = wk[["WK1", "WK2", "WK3"]].max(axis=1, skipna=False)   # GREATEST → NULL if any NULL
    base = base.merge(wk[key + ["MAX_SLQ", "SL_2W_Q"]], on=key, how="left")
    base["SL_7D_Q"] = base["MAX_SLQ"].fillna(0)
    base["SL_2W_Q"] = base["SL_2W_Q"].fillna(0)

    # ----- PBS_FILL, USE_ACH, PBS_ACHV -----
    pbs_raw = base["PBS"]
    with np.errstate(divide="ignore", invalid="ignore"):
        pf = base["ADJ_TTL_STK_Q"] / pbs_raw
    base["PBS_FILL"] = np.where(pbs_raw == 0, 0.0, pf)
    base["PBS_FILL"] = pd.Series(base["PBS_FILL"], index=base.index).fillna(0)
    base["PBS"] = pbs_raw.clip(lower=0)

    open_date = pd.to_datetime(base["OPENING_DATE"], errors="coerce") if "OPENING_DATE" in base.columns \
        else pd.Series(pd.NaT, index=base.index)
    null_open = open_date.isna() | (open_date == pd.Timestamp("2000-01-01"))
    clamp = lambda s: np.minimum(np.maximum(s, achv_floor), achv_cap)
    base["USE_ACH"] = np.where(null_open, 1.0, clamp(base["ACHV_PER"]))
    mult_pbs = np.where(null_open, 1.0, clamp(achv_join))        # NaN on a target miss

    mc_str = base["MC_STR"]
    def w(off): return np.minimum(np.maximum(mc_str - off, 0), bucket_days)
    tot = base["PROJ_1"].fillna(0) * pd.Series(mult_pbs, index=base.index).fillna(0) * w(0)
    for i in range(2, 7):
        tot = tot + base[f"PROJ_{i}"].fillna(0) * w((i - 1) * bucket_days)
    base["PBS_ACHV"] = _ora_round(tot / bucket_days, 0)

    # ----- FNL_PBS (T_BASE_2) — NaN propagates like Oracle NULL -----
    today = pd.Timestamp.now().normalize()
    days = (today - open_date.dt.normalize()).dt.days
    days_cap = np.minimum(days, lookback_cap)
    days_cap = pd.Series(days_cap, index=base.index).where(days_cap != 0)      # NULLIF(...,0)
    rate = base["SL_7D_Q"] / days_cap
    nso_cut = today.replace(day=1) - pd.DateOffset(months=nso_months)
    is_new = (open_date.dt.normalize() >= nso_cut).fillna(False)
    new_val = np.maximum(base["PBS_ACHV"], rate * new_scale)
    old_val = np.maximum(np.minimum(rate * new_scale, base["SL_2W_Q"] / 7 * steady_scale), base["PBS_ACHV"])
    base["FNL_PBS"] = np.where(base["SL_7D_Q"] == 0, base["PBS"], np.where(is_new, new_val, old_val))

    # ----- REQ / FILL_RATE / EXCESS -----
    fnl = base["FNL_PBS"]; adj = base["ADJ_TTL_STK_Q"]
    base["REQ"] = np.maximum(fnl - adj, 0)                    # NaN when FNL_PBS is NULL
    with np.errstate(divide="ignore", invalid="ignore"):
        fr = adj / pd.Series(fnl, index=base.index).where(fnl != 0)
    base["FILL_RATE"] = _ora_round(fr.fillna(0), 2)
    base["EXCESS"] = np.maximum(adj.fillna(0) - pd.Series(fnl, index=base.index).fillna(0), 0)

    out_cols = key + [
        "ATTRIBUTE1", "DIVISION", "SECTION", "MC_LISTING",
        "MC_STR", "PBS", "PBS_FILL", "PBS_ACHV", "USE_ACH",
        "ADJ_TTL_STK_Q", "TTL_STK_Q", "SL_7D_Q", "SL_2W_Q",
        "FNL_PBS", "REQ", "FILL_RATE", "EXCESS",
    ]
    return base[[c for c in out_cols if c in base.columns]]


# ---------------- Step: MRP_REQ rules engine ----------------
# Python replication of CK_A2166.V_MRP_REQ_APPS — one grain finer than
# ART_REQ (adds MRP to the key) and the simplest of the 5 rules engines:
# V_MRP_REQ_APPS has no peak-summer join (ATTRIBUTE1 is used exactly as
# V_MRP_ALLOCATION returns it — no override) and no V3_SURGE join at all.
# Its own T_WK_STR CTE (MIN_WK_STR/MAX_WK_STR) is defined but never actually
# joined anywhere downstream in the real view — genuinely dead, not fetched
# or replicated. Unlike ART_REQ, the WINTER check here IS live: it's inline
# in PBS_ACHV's own achievement clamp (ART_REQ's WINTER check only feeds its
# dead USE_ACH column).
def compute_mrp_req(alloc: pd.DataFrame, sl_tgt: pd.DataFrame,
                     last_4wk_sl: pd.DataFrame, store_master: pd.DataFrame,
                     spec: dict) -> pd.DataFrame:
    """Recompute MRP_REQ (per store × department × display_type × article ×
    MRP) from raw tables.

    alloc        : raw mrp_alloc_raw rows (← V_MRP_ALLOCATION, pre-filtered to
                   DIVISION IN MENS/LADIES/KIDS): SHRTNAME, ATTRIBUTE1, DIVISION,
                   SECTION, DEPARTMENT, DISPLAYTPE, ARTICLE_NAME, MRP, MC_LISTING,
                   PROJ_1..PROJ_6, MC_STR, PBS, LM_SL_Q, MTD_SL_Q, ADJ_TTL_STK_Q,
                   TTL_STK_Q, STK_Q, INTR_Q, PRD_Q, TO_Q, ...
    sl_tgt       : mrp_sl_tgt rows (← V_SL_TGT_MRP):
                   STORE_NAME, DEPARTMENT, ARTICLE_NAME, DISPLAY_TYPE, MRP, TGT_Q, TGT_V, SL_Q, SL_V
    last_4wk_sl  : mrp_last_4wk_sl rows (← V_LAST_4WK_SL_ST_MRP):
                   STORE_NAME, DEPARTMENT, ARTICLE_NAME, MRP, DISPLAY_TYPE, WK1, WK2, WK3, WK4
    store_master : full store_master.csv (STORE_NAME, DISTRICT, STORE_GRADE, ...)
    spec         : cfg["mrp_rules"] — every tunable formula constant

    Returns one row per STORE_NAME × DEPARTMENT × DISPLAY_TYPE × ARTICLE_NAME
    × MRP with REQ + FILL_RATE, matching what Module 5's mrp_req join reads.
    """
    achv_floor_pbs_fill    = float(spec.get("achv_floor_pbs_fill", 0.7))
    achv_floor_default     = float(spec.get("achv_floor_default", 1.0))
    achv_cap_a_grade       = float(spec.get("achv_cap_a_grade", 1.25))
    achv_cap_other         = float(spec.get("achv_cap_other", 1.50))
    pbs_fill_threshold     = float(spec.get("pbs_fill_threshold", 0.85))
    nso_months             = int(spec.get("nso_months", 2))
    bucket_days            = int(spec.get("bucket_days", 30))
    lookback_cap_days      = float(spec.get("sales_lookback_cap_days", 7))
    new_store_scale_days   = float(spec.get("new_store_scale_days", 60))
    steady_state_scale     = float(spec.get("steady_state_scale_days", 90))

    key_cols = ["STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE", "ARTICLE_NAME", "MRP"]

    # ----- T_BASE: V_MRP_ALLOCATION filtered to MENS/LADIES/KIDS, joined to store master -----
    a = alloc.copy()
    a = a[a.get("DIVISION", pd.Series("", index=a.index)).astype(str).str.upper().isin(["MENS", "LADIES", "KIDS"])]
    a = a.rename(columns={"SHRTNAME": "STORE_NAME", "DISPLAYTPE": "DISPLAY_TYPE"})
    sm_cols = [c for c in ("STORE_NAME", "LOCATION", "STORE_STATUS", "OPENING_DATE",
                            "STORE_TAG", "VM_FILTER", "STORE_GRADE", "CLUSTER_TYPE", "DISTRICT")
               if c in store_master.columns]
    sm = store_master[sm_cols].drop_duplicates(subset=["STORE_NAME"])
    base = a.merge(sm, on="STORE_NAME", how="left")

    for c in ("PROJ_1", "PROJ_2", "PROJ_3", "PROJ_4", "PROJ_5", "PROJ_6",
              "MC_STR", "PBS", "ADJ_TTL_STK_Q", "TTL_STK_Q", "LM_SL_Q", "MTD_SL_Q"):
        if c in base.columns:
            base[c] = pd.to_numeric(base[c], errors="coerce").fillna(0)
        else:
            base[c] = 0.0
    base["PBS"] = base["PBS"].clip(lower=0)  # GREATEST(A.PBS, 0)

    # ----- T_SL_TGT: per (STORE, DEPARTMENT, DISPLAY_TYPE, ARTICLE_NAME, MRP) — ACHV_PER hardcoded to 1 -----
    at_cols = [c for c in ("STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE", "ARTICLE_NAME", "MRP",
                            "TGT_Q", "TGT_V", "SL_Q", "SL_V") if c in sl_tgt.columns]
    at = sl_tgt[at_cols].drop_duplicates(subset=[c for c in key_cols if c in at_cols])
    base = base.merge(at, on=[c for c in key_cols if c in at.columns], how="left")
    for c in ("TGT_Q", "TGT_V", "SL_Q", "SL_V"):
        if c in base.columns:
            base[c] = pd.to_numeric(base[c], errors="coerce").fillna(0)
        else:
            base[c] = 0.0
    base["ACHV_PER"] = 1.0

    # ----- T_WK_SL: SL_7D_Q = max(WK1..WK4) [MAX_SLQ, excludes WK5]; SL_2W_Q = max(WK1,WK2,WK3) -----
    sl_cols = [c for c in ("STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE", "ARTICLE_NAME", "MRP",
                            "WK1", "WK2", "WK3", "WK4") if c in last_4wk_sl.columns]
    sl = last_4wk_sl[sl_cols].drop_duplicates(subset=[c for c in key_cols if c in sl_cols])
    for c in ("WK1", "WK2", "WK3", "WK4"):
        if c in sl.columns:
            sl[c] = pd.to_numeric(sl[c], errors="coerce").fillna(0)
    base = base.merge(sl, on=[c for c in key_cols if c in sl.columns], how="left")
    for c in ("WK1", "WK2", "WK3", "WK4"):
        if c in base.columns:
            base[c] = base[c].fillna(0)
        else:
            base[c] = 0.0
    base["SL_7D_Q"] = base[["WK1", "WK2", "WK3", "WK4"]].max(axis=1)
    base["SL_2W_Q"] = base[["WK1", "WK2", "WK3"]].max(axis=1)

    # ----- PBS_FILL: 0 when PBS=0, else ADJ_TTL_STK_Q / PBS -----
    base["PBS_FILL"] = np.where(base["PBS"] == 0, 0.0, base["ADJ_TTL_STK_Q"] / base["PBS"].replace({0: np.nan}))
    base["PBS_FILL"] = base["PBS_FILL"].fillna(0)

    # ----- PBS_ACHV — 6-month weighted projection. PROJ_1's achievement clamp -----
    # has a live WINTER branch here (LIKE '% WINTER' — a suffix match, not a
    # substring match like MC_REQ's '%WINTER%'): a WINTER-attribute row OR a
    # NULL/epoch open date both force the multiplier to 1. No V3_SURGE at
    # all — PROJ_1..PROJ_6 are used exactly as fetched.
    today = pd.Timestamp.now().normalize()
    if "OPENING_DATE" in base.columns:
        open_date = pd.to_datetime(base["OPENING_DATE"], errors="coerce")
    else:
        open_date = pd.Series(pd.NaT, index=base.index)
    epoch_2000 = pd.Timestamp("2000-01-01")
    is_null_open = open_date.isna() | (open_date == epoch_2000)
    is_winter = base["ATTRIBUTE1"].astype(str).str.upper().str.strip().str.endswith(" WINTER")
    is_ap_grade = base["STORE_GRADE"].astype(str).str.strip().str.upper().isin(["A", "A+"])
    high_fill = base["PBS_FILL"] > pbs_fill_threshold

    nso_cutoff = today.replace(day=1) - pd.DateOffset(months=nso_months)
    is_nso = open_date.notna() & (open_date >= nso_cutoff)

    cap = np.where(is_nso | is_ap_grade, achv_cap_a_grade, achv_cap_other)
    high_fill_clamp = np.minimum(np.maximum(base["ACHV_PER"], achv_floor_pbs_fill), cap)
    other_clamp = np.minimum(np.maximum(base["ACHV_PER"], achv_floor_default),
                              np.where(is_ap_grade, achv_cap_a_grade, achv_cap_other))
    achv_multiplier = np.where(is_winter | is_null_open, 1.0, np.where(high_fill, high_fill_clamp, other_clamp))

    def bucket_weight(offset):
        return np.minimum(np.maximum(base["MC_STR"] - offset, 0), bucket_days)

    proj1_contrib = base["PROJ_1"] * achv_multiplier * bucket_weight(0)
    other_contrib = sum(base[f"PROJ_{i}"] * bucket_weight((i - 1) * bucket_days) for i in range(2, 7))
    base["PBS_ACHV"] = ((proj1_contrib + other_contrib) / bucket_days).round(0)

    # ----- FNL_PBS — the 3-branch CASE, reusing the same new-store cutoff as -----
    # the achievement clamp (nso_months), not a separate day-count constant.
    # NOTE: when OPENING_DATE is genuinely NULL (not the epoch placeholder),
    # days_since_open is NaN and propagates through exactly like Oracle NULL
    # arithmetic — FNL_PBS (and REQ) can end up NaN for that rare row, same as
    # the real view. FILL_RATE still resolves to 0 (its own NVL fallback).
    zero_recent_sales = base["SL_7D_Q"] == 0
    days_since_open = (today - open_date).dt.days  # NaN when open_date is NaT — left unfilled on purpose.
    lookback = np.minimum(days_since_open, lookback_cap_days)
    lookback = pd.Series(lookback, index=base.index).replace(0, np.nan)  # NULLIF(...,0)
    daily_rate_proj = (base["SL_7D_Q"] / lookback) * new_store_scale_days

    new_store_pbs = np.maximum(base["PBS_ACHV"], daily_rate_proj)
    steady_state_pbs = np.maximum(
        np.minimum(daily_rate_proj, (base["SL_2W_Q"] / 7) * steady_state_scale), base["PBS_ACHV"])

    fnl_pbs = np.where(zero_recent_sales, base["PBS"], np.where(is_nso, new_store_pbs, steady_state_pbs))
    base["FNL_PBS"] = np.round(fnl_pbs, 0)

    # ----- REQ / FILL_RATE / EXCESS -----
    base["REQ"] = np.maximum(base["FNL_PBS"] - base["ADJ_TTL_STK_Q"], 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        fnl_is_zero_or_nan = (base["FNL_PBS"] == 0) | base["FNL_PBS"].isna()
        base["FILL_RATE"] = np.where(fnl_is_zero_or_nan, 0.0, (base["ADJ_TTL_STK_Q"] / base["FNL_PBS"]).round(2))
    base["EXCESS"] = np.maximum(base["ADJ_TTL_STK_Q"] - base["FNL_PBS"], 0)

    out_cols = key_cols + [
        "ATTRIBUTE1", "DIVISION", "SECTION", "MC_LISTING",
        "MC_STR", "PBS", "PBS_FILL", "PBS_ACHV",
        "ADJ_TTL_STK_Q", "TTL_STK_Q", "SL_7D_Q", "SL_2W_Q",
        "FNL_PBS", "REQ", "FILL_RATE", "EXCESS",
    ]
    return base[[c for c in out_cols if c in base.columns]]


# Fixed business rule for SZ_REQ (not a formula tunable — a specific set of
# sections/departments, same treatment as OPTION_EXCLUDED_STORES): the view's
# FINAL_S CTE restricts ARTICLE_REQ rows to these before joining onto the
# size grain.
SZ_ELIGIBLE_SECTIONS = ["M_LOWER", "M_SHIRTS"]
SZ_ELIGIBLE_DEPARTMENTS = ["LW_L_JEANS", "LW_L_TROUSER"]


# ---------------- Step: SZ_REQ rules engine ----------------
# Python replication of CK_A2166.V_SZ_REQ_APPS. Unlike every other rules
# engine here, this one has NO formula constants — it's a straight stock
# aggregation joined to a size-contribution table and to ARTICLE_REQ's own
# FNL_PBS. Deliberately composed on top of article_req.csv (already computed
# earlier in the same Module 1 run, whichever path produced it) rather than
# re-deriving ARTICLE_REQ's formula here.
def compute_sz_req(alloc_summary: pd.DataFrame, store_base: pd.DataFrame,
                    size_grid: pd.DataFrame, article_req: pd.DataFrame) -> pd.DataFrame:
    """Recompute SZ_REQ (per store × article × display_type × CAT4 × department)
    from raw tables + the already-computed article_req.csv.

    alloc_summary : raw sz_alloc_summary rows (← T_ALLOCATION_FOR_ALL_DIVISION
                    JOIN ITEM_MV, pre-aggregated in SQL exactly like the view's
                    ALLOC_SUMMARY CTE): STORE_NAME, ATTRIBUTE1, DIVISION, SECTION,
                    DEPARTMENT, ARTICLE_NAME, DISPLAY_TYPE, CAT4, STK_Q, ADJ_STK_Q,
                    PACK_PEND_Q, TO_Q, IN_TRANSIT_Q, TOTAL_Q, MTD_SL_Q, LM_SL_Q
    store_base    : raw sz_store_base rows (← DISTINCT ... FROM ST_SZ_MSTR):
                    ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, ARTICLE_NAME,
                    DISPLAY_TYPE, CAT4, STORE_NAME, OPENING_DATE, STATE,
                    STORE_STATUS, DISTRICT, AREA, STORE_GRADE, MC_LISTING
    size_grid     : raw sz_size_grid rows (← MISRETAIL.T_SANTOSH_SIZE_GRID):
                    ARTICLE_NAME, DISPLAY_TYPE, STORE_NAME, CAT4, DEPARTMENT,
                    MC_CONTRIBUTION
    article_req   : the module-1 article_req.csv already on disk — either the
                    raw V_ART_REQ_APPS fetch or ARTICLE_REQ's own Python rules
                    engine output, whichever ran. Needs ARTICLE_NAME,
                    DISPLAY_TYPE, STORE_NAME, DEPARTMENT, SECTION, MC_STR,
                    PBS, FNL_PBS.

    Returns one row per STORE_NAME × ARTICLE_NAME × DISPLAY_TYPE × CAT4 ×
    DEPARTMENT with an SZ_REQ column, matching what Module 5's size_req join
    expects (matched on DEPARTMENT, ARTICLE_NAME, DISPLAY_TYPE, CAT4, STORE_NAME).
    """
    key_cols = ["STORE_NAME", "ARTICLE_NAME", "DISPLAY_TYPE", "CAT4", "DEPARTMENT"]

    # ----- ALLOC_SUMMARY: already aggregated in SQL — just rename/NVL -----
    # TTL comes from TTL_Q (V_SZ_REQ_APPS now uses SUM(STK_Q + ADJ_PACK_PEND_Q + ADJ_TO_Q + ADJ_IN_TRANSIT_Q));
    # older cached sz_alloc_summary files only carry TOTAL_Q, which is used as the fallback.
    summed_cols = ["STK_Q", "ADJ_STK_Q", "PACK_PEND_Q", "TO_Q", "IN_TRANSIT_Q", "TOTAL_Q"] + (["TTL_Q"] if "TTL_Q" in alloc_summary.columns else [])
    alloc = alloc_summary.copy()
    for c in summed_cols:
        alloc[c] = pd.to_numeric(alloc.get(c), errors="coerce").fillna(0) if c in alloc.columns else 0.0

    # ----- ST_SZ_BASE / BASE_SZ: store-article-size universe, left-joined to stock -----
    sb = store_base.drop_duplicates(subset=key_cols).copy()
    join_cols = ["STORE_NAME", "ARTICLE_NAME", "DISPLAY_TYPE", "CAT4"]
    base = sb.merge(
        alloc[[c for c in join_cols + ["MTD_SL_Q", "LM_SL_Q"] + summed_cols if c in alloc.columns]],
        on=[c for c in join_cols if c in alloc.columns], how="left")
    base = base.rename(columns={
        "MTD_SL_Q": "MTD", "LM_SL_Q": "LM", "STK_Q": "STK", "ADJ_STK_Q": "ADJ_STK",
        "PACK_PEND_Q": "PRD", "TO_Q": "STO", "IN_TRANSIT_Q": "INTR",
        ("TTL_Q" if "TTL_Q" in summed_cols else "TOTAL_Q"): "TTL",
    })
    for c in ("MTD", "LM", "STK", "ADJ_STK", "PRD", "STO", "INTR", "TTL"):
        if c in base.columns:
            base[c] = pd.to_numeric(base[c], errors="coerce").fillna(0)
        else:
            base[c] = 0.0

    # ----- FINAL_S: article_req rows restricted to the fixed section/department set -----
    ar = article_req.copy()
    section_ok = ar.get("SECTION", pd.Series("", index=ar.index)).astype(str).str.upper().isin(
        [s.upper() for s in SZ_ELIGIBLE_SECTIONS])
    dept_ok = ar.get("DEPARTMENT", pd.Series("", index=ar.index)).astype(str).str.upper().isin(
        [d.upper() for d in SZ_ELIGIBLE_DEPARTMENTS])
    final_s = ar[section_ok | dept_ok].copy()
    ar_cols = [c for c in ("ARTICLE_NAME", "DISPLAY_TYPE", "STORE_NAME", "DEPARTMENT", "MC_STR", "PBS", "FNL_PBS")
               if c in final_s.columns]
    final_s = final_s[ar_cols].drop_duplicates(subset=[c for c in ("ARTICLE_NAME", "DISPLAY_TYPE", "STORE_NAME", "DEPARTMENT") if c in ar_cols])
    for c in ("MC_STR", "PBS", "FNL_PBS"):
        if c in final_s.columns:
            final_s[c] = pd.to_numeric(final_s[c], errors="coerce")

    # ----- SIZE_PBS: join FINAL_S (article-level FNL_PBS) + size contribution -----
    art_join = ["ARTICLE_NAME", "DISPLAY_TYPE", "STORE_NAME", "DEPARTMENT"]
    base = base.merge(
        final_s.rename(columns={"MC_STR": "ART_STR", "PBS": "_B_PBS", "FNL_PBS": "_B_FNL_PBS"}),
        on=[c for c in art_join if c in final_s.columns], how="left")

    sg = size_grid[[c for c in ("ARTICLE_NAME", "DISPLAY_TYPE", "STORE_NAME", "CAT4", "DEPARTMENT", "MC_CONTRIBUTION")
                    if c in size_grid.columns]].drop_duplicates(subset=[c for c in key_cols if c in size_grid.columns])
    if "MC_CONTRIBUTION" in sg.columns:
        sg["MC_CONTRIBUTION"] = pd.to_numeric(sg["MC_CONTRIBUTION"], errors="coerce")
    base = base.merge(sg, on=[c for c in key_cols if c in sg.columns], how="left")

    base["PBS"] = base.get("_B_PBS")
    base["MC_CONTRIBUTION"] = base.get("MC_CONTRIBUTION").fillna(0) if "MC_CONTRIBUTION" in base.columns else 0.0
    # Display FNL_PBS: ROUND(NVL(B.FNL_PBS,0),0) — a rounded, NVL'd copy for output.
    raw_fnl_pbs = base.get("_B_FNL_PBS")  # NaN where unmatched — used raw (not NVL'd) in SZ_PBS/SZ_REQ below.
    base["FNL_PBS"] = _ora_round(raw_fnl_pbs.fillna(0), 0)

    # SZ_PBS = NVL(ROUND(B.FNL_PBS * MC_CONTRIBUTION, 2), 0) — NaN (unmatched B) propagates then falls back to 0.
    sz_pbs_raw = raw_fnl_pbs * base["MC_CONTRIBUTION"]
    base["SZ_PBS"] = _ora_round(sz_pbs_raw, 2).fillna(0)
    # SZ_REQ = NVL(ROUND(GREATEST(B.FNL_PBS*MC_CONTRIBUTION - TTL, 0), 2), 0).
    sz_req_raw = np.maximum(sz_pbs_raw - base["TTL"], 0)
    base["SZ_REQ"] = _ora_round(pd.Series(sz_req_raw, index=base.index), 2).fillna(0)
    if "ART_STR" not in base.columns:
        base["ART_STR"] = np.nan

    out_cols = key_cols + [
        "ATTRIBUTE1", "DIVISION", "SECTION", "OPENING_DATE", "STATE", "STORE_STATUS",
        "DISTRICT", "AREA", "STORE_GRADE", "MC_LISTING",
        "MTD", "LM", "STK", "ADJ_STK", "PRD", "STO", "INTR", "TTL",
        "ART_STR", "PBS", "FNL_PBS", "MC_CONTRIBUTION", "SZ_PBS", "SZ_REQ",
    ]
    return base[[c for c in out_cols if c in base.columns]]


# ============================================================
#  Base-view rules engines — V_ALLOCATION / V_WH_STOCK /
#  V_LAST_4WK_SL_ST_ICODE / V_STORE_ICODE_BLOCK_LIST.
#
#  These are the leaf views SPARKY_REQ's and BARCODE_REQ's own rules engines
#  still read directly (sparky_stock, barcode_stock_raw, barcode_alloc_raw,
#  barcode_last_wk_sl, barcode_sku_hold). Converting them removes the last
#  Oracle-view dependency once sparky_rules/barcode_rules are both enabled —
#  everything downstream of here reads only raw base tables.
# ============================================================

# SZ_GRP lookup — CAT4 (size) values grouped into INFANT/JR/SR buckets, used
# only for non-MENS/LADIES divisions (KIDS). Fixed business data, not a
# formula tunable — same treatment as OPTION_SEASONS etc. Comparison is
# case-SENSITIVE and exact, matching Oracle's default string equality (the
# source lists mix case deliberately, e.g. "1-9 yrs" vs "8-13 Yrs").
ALLOCATION_SZ_GRP_INFANT = {
    "0", "0 SIZE", "0-12 MNTH", "0-18 MNTH", "0-24 MNTH", "0-3 MNTH", "12 M - 5 YRS", "12 M-3 Yrs",
    "12-18 Mnth", "12-24 MNTH", "12-M 3-YRS", "12-M 4-YRS", "12-M 5-YRS", "16*20", "18 M-3 YRS",
    "18-24 MNTH", "3-12 MNTH", "3-18 MNTH", "3-24 Mnth", "3-30 MNTH", "3-6 MNTH", "6 M-5 YRS",
    "6-12 MNTH", "6-18 MNTH", "6-24 MNTH", "6-30 MNTH", "6-36 MNTH",
}
ALLOCATION_SZ_GRP_JR = {
    "26", "0 M-3 YRS", "0-3 YRS", "06-11 YRS", "1-10 YRS", "12 M-10 YRS", "12 M-5 YRS",
    "1-4 YRS", "1-5 YRS", "1-6 YRS", "18 -5 YRS", "18 M - 5 YRS", "18 M-5 YRS", "18 M-7 YRS",
    "18-M 5-YRS", "18M-3 YRS", "1-9 yrs", "2-10 YRS", "2-11 YRS", "2-3 YRS", "2-4 YRS",
    "2-5 YRS", "2-6 YRS", "26*30", "2-7 YRS", "2-9 YRS", "3 M-3 YRS", "3-10 YRS", "3-6 YRS",
    "3-7 YRS", "3-8 YRS", "3-9 YRS", "4-6 YRS", "4-7 YRS", "4-8 YRS", "4-9  YRS", "4-9 YRS",
    "5-10 YRS", "5-9 YRS", "6 M-3 YRS", "6-10 YRS", "6-11 Y", "6-11 YRS", "6-13 YRS", "6-9 Yrs",
    "6-M 3-YRS", "7-10 YRS", "8-9 YRS",
}
ALLOCATION_SZ_GRP_SR = {
    "10 Yrs", "10-11 YRS", "10-13 Yrs", "10-15 YRS", "10-16 Yrs", "11-14 YRS", "11-16 YRS",
    "12-16 YRS", "13-16 YRS", "14-17 YRS", "6-16 YRS", "8-10 YRS", "8-13 Yrs", "8-14 YRS",
    "8-15 YRS", "8-16 YRS", "9-12 YRS", "9-14 YRS",
}


# ---------------- Step: V_ALLOCATION rules engine ----------------
def compute_allocation(alloc_base: pd.DataFrame, td_sto_raw: pd.DataFrame,
                        item_mv: pd.DataFrame, store_master: pd.DataFrame) -> pd.DataFrame:
    """Recompute V_ALLOCATION (barcode-grain stock/sales, per STORE_NAME ×
    BARCODE) from raw tables.

    alloc_base   : raw alloc_base_raw rows (← T_ALLOCATION_FOR_ALL_DIVISION,
                   pre-filtered to LOCATION='STORE'): STORE_NAME, BARCODE,
                   STK_Q, ADJ_STK_Q, ADJ_IN_TRANSIT_Q, ADJ_PACK_PEND_Q, ADJ_TO_Q,
                   IN_TRANSIT_Q, PACK_PEND_Q, TO_Q, LM_SL_Q, LM_SL_V, MTD_SL_Q, MTD_SL_V
    td_sto_raw   : raw alloc_td_sto_raw rows (← CUBE$SALORD, pre-filtered to
                   today's transfer orders): ADMSITE_CODE_DES, BARCODE,
                   PENDING_ON_ORIGINAL_QTY — joined here to store_master on
                   SITE_CODE to get STORE_NAME (the view does this join inline).
    item_mv      : raw alloc_item_mv rows (← ssrk.ITEM_MV): ICODE, ATTRIBUTE1,
                   DIVISION, SECTION, INVITEM_UDFSTRING06, DEPARTMENT,
                   ARTICLE_NAME, MRP, INVITEM_UDFSTRING03, INVITEM_UDFNUM01,
                   CAT1..CAT6, DESC1..DESC6, LAST_IN_RATE
    store_master : full store_master.csv (needs SITE_CODE, STORE_NAME)

    Returns one row per STORE_NAME × BARCODE — the same shape sparky_stock
    and barcode_alloc_raw are derived from.
    """
    # ----- T_TD_STO: today's pending transfer orders, resolved to STORE_NAME -----
    sm = store_master[[c for c in ("SITE_CODE", "STORE_NAME") if c in store_master.columns]].drop_duplicates()
    td = td_sto_raw.copy()
    td["PENDING_ON_ORIGINAL_QTY"] = pd.to_numeric(td.get("PENDING_ON_ORIGINAL_QTY"), errors="coerce").fillna(0)
    td = td.merge(sm.rename(columns={"SITE_CODE": "ADMSITE_CODE_DES"}), on="ADMSITE_CODE_DES", how="left")
    td_sto = td.groupby(["STORE_NAME", "BARCODE"], as_index=False)["PENDING_ON_ORIGINAL_QTY"].sum()
    td_sto = td_sto.rename(columns={"PENDING_ON_ORIGINAL_QTY": "TD_TO_Q"})

    # ----- T_ALLOCATION: FULL OUTER JOIN of the two stock/sales sources on (STORE_NAME, BARCODE) -----
    base = alloc_base.copy()
    for c in ("STK_Q", "ADJ_STK_Q", "ADJ_IN_TRANSIT_Q", "ADJ_PACK_PEND_Q", "ADJ_TO_Q",
              "IN_TRANSIT_Q", "PACK_PEND_Q", "TO_Q", "LM_SL_Q", "LM_SL_V", "MTD_SL_Q", "MTD_SL_V"):
        if c in base.columns:
            base[c] = pd.to_numeric(base[c], errors="coerce").fillna(0)
        else:
            base[c] = 0.0
    base = base.merge(td_sto, on=["STORE_NAME", "BARCODE"], how="outer")
    base["TD_TO_Q"] = base["TD_TO_Q"].fillna(0)
    for c in ("STK_Q", "ADJ_STK_Q", "ADJ_IN_TRANSIT_Q", "ADJ_PACK_PEND_Q", "ADJ_TO_Q",
              "IN_TRANSIT_Q", "PACK_PEND_Q", "TO_Q", "LM_SL_Q", "LM_SL_V", "MTD_SL_Q", "MTD_SL_V"):
        base[c] = base[c].fillna(0)

    # ----- LEFT JOIN item master -----
    im = item_mv.rename(columns={
        "ICODE": "BARCODE", "INVITEM_UDFSTRING06": "DISPLAY_TYPE",
        "INVITEM_UDFSTRING03": "SEASON", "INVITEM_UDFNUM01": "TABLE_NO",
    }).copy()
    if "SEASON" in im.columns:
        im["SEASON"] = im["SEASON"].astype(str).str[:4]
    base = base.merge(im, on="BARCODE", how="left")

    # ----- SZ_GRP: MENS/LADIES pass CAT4 through; else map via the fixed lookup -----
    division_upper = base.get("DIVISION", pd.Series("", index=base.index)).astype(str).str.upper()
    cat4 = base.get("CAT4", pd.Series("", index=base.index)).astype(str)
    is_mens_ladies = division_upper.isin(["MENS", "LADIES"])
    sz_grp = np.where(is_mens_ladies, cat4,
              np.where(cat4.isin(ALLOCATION_SZ_GRP_INFANT), "INFANT",
              np.where(cat4.isin(ALLOCATION_SZ_GRP_JR), "JR",
              np.where(cat4.isin(ALLOCATION_SZ_GRP_SR), "SR", "KD"))))
    base["SZ_GRP"] = sz_grp

    # ----- Adjusted / plain stock totals -----
    base["ADJ_STK_Q"] = base["ADJ_STK_Q"].fillna(0)
    base["ADJ_TTL_STK_Q"] = base["ADJ_STK_Q"] + base["ADJ_IN_TRANSIT_Q"] + base["ADJ_PACK_PEND_Q"] + base["ADJ_TO_Q"] + base["TD_TO_Q"]
    base = base.rename(columns={"ADJ_IN_TRANSIT_Q": "ADJ_INTR_Q", "ADJ_PACK_PEND_Q": "ADJ_PRD_Q",
                                 "IN_TRANSIT_Q": "INTR_Q", "PACK_PEND_Q": "PRD_Q"})
    base["TTL_STK_Q"] = base["STK_Q"] + base["INTR_Q"] + base["PRD_Q"] + base["TO_Q"] + base["TD_TO_Q"]

    out_cols = ["STORE_NAME", "BARCODE", "ATTRIBUTE1", "DIVISION", "SECTION", "DISPLAY_TYPE",
                "DEPARTMENT", "ARTICLE_NAME", "MRP", "SEASON", "TABLE_NO",
                "CAT1", "CAT2", "CAT3", "CAT4", "SZ_GRP", "CAT5", "CAT6",
                "DESC1", "DESC2", "DESC3", "DESC4", "DESC5", "DESC6", "LAST_IN_RATE",
                "ADJ_STK_Q", "ADJ_INTR_Q", "ADJ_PRD_Q", "ADJ_TO_Q", "ADJ_TTL_STK_Q",
                "STK_Q", "INTR_Q", "PRD_Q", "TO_Q", "TD_TO_Q", "TTL_STK_Q",
                "LM_SL_Q", "LM_SL_V", "MTD_SL_Q", "MTD_SL_V"]
    return base[[c for c in out_cols if c in base.columns]]


def derive_sparky_stock(allocation: pd.DataFrame) -> pd.DataFrame:
    """sparky_stock, derived from a computed V_ALLOCATION instead of a fresh
    Oracle SELECT — same WHERE (DIVISION='MENS' AND CAT2='SPARKY') and column
    subset as the original sparky_stock query."""
    df = allocation.copy()
    ok = (df.get("DIVISION", pd.Series("", index=df.index)).astype(str).str.upper() == "MENS") & \
         (df.get("CAT2", pd.Series("", index=df.index)).astype(str).str.upper() == "SPARKY")
    df = df[ok]
    cols = ["STORE_NAME", "ATTRIBUTE1", "DIVISION", "SECTION", "DISPLAY_TYPE", "DEPARTMENT",
            "ARTICLE_NAME", "CAT4", "CAT2", "LM_SL_Q", "MTD_SL_Q", "TTL_STK_Q", "TO_Q"]
    return df[[c for c in cols if c in df.columns]]


def derive_barcode_alloc_raw(allocation: pd.DataFrame) -> pd.DataFrame:
    """barcode_alloc_raw, derived from a computed V_ALLOCATION — same column
    subset as the original barcode_alloc_raw query (no filter)."""
    cols = ["STORE_NAME", "BARCODE", "STK_Q", "INTR_Q", "PRD_Q", "TO_Q", "TD_TO_Q",
            "TTL_STK_Q", "LM_SL_Q", "MTD_SL_Q"]
    return allocation[[c for c in cols if c in allocation.columns]]


# ---------------- Step: V_WH_STOCK rules engine ----------------
def compute_wh_stock(stk_report_raw: pd.DataFrame, item_mv: pd.DataFrame) -> pd.DataFrame:
    """Recompute V_WH_STOCK (barcode-grain warehouse stock, per SITECODE ×
    ICODE × STOCKPOINT) from raw tables.

    stk_report_raw : raw wh_stk_report_raw rows — already grouped/pivoted in
                      SQL exactly like the view's own T_DC_BASE_STK CTE (5
                      stock-bucket sums per ICODE × STOCKPOINT × SITECODE,
                      with the same HAVING filter that drops PACKAGE-stockpoint
                      rows and non-positive totals): ICODE, STOCKPOINT,
                      DIVISION, SECTION, DEPARTMENT, ARTICLE_NAME, ATTRIBUTE1,
                      CAT2, SITECODE, GRC_Q, MSA_Q, ALLOC_Q, WMS_Q, REST_DC_Q
    item_mv        : raw wh_item_mv rows (← ssrk.ITEM_MV): ICODE,
                      INVITEM_UDFSTRING06, INVITEM_UDFNUM01, MRP, CAT1, CAT3,
                      CAT4, CAT5, CAT6, DESC1..DESC6, INVITEM_UDFSTRING03 —
                      CAT2 deliberately excluded (the view always reads CAT2
                      from the stock table, never from item master)

    Returns one row per SITECODE × ICODE × STOCKPOINT — the same shape
    barcode_stock_raw is derived from.
    """
    base = stk_report_raw.copy()
    for c in ("GRC_Q", "MSA_Q", "ALLOC_Q", "WMS_Q", "REST_DC_Q"):
        base[c] = pd.to_numeric(base.get(c), errors="coerce").fillna(0) if c in base.columns else 0.0

    division_upper = base.get("DIVISION", pd.Series("", index=base.index)).astype(str).str.upper()
    base["CAT"] = np.select(
        [division_upper.isin(["MENS", "LADIES", "KIDS"]), division_upper == "RETAIL",
         division_upper.isin(["NON-TRADING", "FIXED ASSETS", "DND"])],
        ["APPS", "RETAIL", "NT"], default="GM")

    im = item_mv.rename(columns={"INVITEM_UDFSTRING06": "DISPLAY_TYPE", "INVITEM_UDFNUM01": "TABLE_NO",
                                  "INVITEM_UDFSTRING03": "SEASON"}).copy()
    base = base.merge(im, on="ICODE", how="left")
    base["DISPLAY_TYPE"] = np.where(base.get("DISPLAY_TYPE", "").astype(str).str.upper() == "TABLE", "TABLE", "NON_TABLE")
    base["TABLE_NO"] = pd.to_numeric(base.get("TABLE_NO"), errors="coerce").fillna(0)
    if "SEASON" in base.columns:
        base["SEASON"] = base["SEASON"].astype(str).str[:4]

    def _s(col):
        return base[col].astype(str) if col in base.columns else ""
    base["CONCEPT"] = _s("MRP") + " | " + _s("CAT3") + " | " + _s("CAT5") + " | " + _s("DESC1") + " | " + _s("CAT2")
    base["COLOR"] = _s("DESC2") + "|" + _s("CAT1")

    out_cols = ["SITECODE", "ICODE", "ATTRIBUTE1", "CAT", "DIVISION", "SECTION", "DEPARTMENT",
                "ARTICLE_NAME", "DISPLAY_TYPE", "TABLE_NO", "MRP", "CAT2", "CAT4", "CAT6", "CAT3",
                "CAT5", "CAT1", "DESC1", "DESC2", "DESC3", "DESC4", "DESC5", "DESC6", "SEASON",
                "CONCEPT", "COLOR", "GRC_Q", "MSA_Q", "ALLOC_Q", "WMS_Q", "REST_DC_Q"]
    return base[[c for c in out_cols if c in base.columns]]


def derive_barcode_stock_raw(wh_stock: pd.DataFrame) -> pd.DataFrame:
    """barcode_stock_raw, derived from a computed V_WH_STOCK — same WHERE
    (CAT='APPS' AND GRC_Q>0) and column subset as the original query."""
    df = wh_stock.copy()
    ok = (df.get("CAT", pd.Series("", index=df.index)).astype(str).str.upper() == "APPS") & \
         (pd.to_numeric(df.get("GRC_Q"), errors="coerce").fillna(0) > 0)
    df = df[ok]
    cols = ["ICODE", "ATTRIBUTE1", "CAT", "DIVISION", "SECTION", "DEPARTMENT", "DISPLAY_TYPE",
            "ARTICLE_NAME", "MRP", "CAT2", "CAT4", "CAT6", "CAT3", "CAT5", "CAT1", "DESC1", "DESC2",
            "DESC3", "DESC5", "DESC6", "SEASON", "CONCEPT", "COLOR", "DESC4", "GRC_Q"]
    return df[[c for c in cols if c in df.columns]]


# ---------------- Step: V_LAST_4WK_SL_ST_ICODE rules engine ----------------
def compute_last_4wk_sl_icode(sales_raw: pd.DataFrame, item_mv: pd.DataFrame,
                               store_master: pd.DataFrame) -> pd.DataFrame:
    """Recompute V_LAST_4WK_SL_ST_ICODE (last-5-week sales per STORE_NAME ×
    DEPARTMENT × DISPLAY_TYPE × ARTICLE_NAME × MRP × BARCODE) from raw tables.

    sales_raw    : raw wk_sl_icode_sales_raw rows (← T_CUSTOM_COGS,
                   pre-filtered to BILLDATE >= today-30): BARCODE, SITECODE,
                   BILLDATE, CUSTOM_SL_Q
    item_mv      : raw wk_sl_icode_item_mv rows (← ssrk.ITEM_MV, pre-filtered
                   to DIVISION IN MENS/LADIES/KIDS): ICODE, DIVISION,
                   DEPARTMENT, ARTICLE_NAME, MRP, INVITEM_UDFSTRING06
    store_master : full store_master.csv (needs SITE_CODE, STORE_NAME)

    Returns one row per STORE_NAME × DEPARTMENT × DISPLAY_TYPE × ARTICLE_NAME
    × MRP × BARCODE — the same shape barcode_last_wk_sl is derived from.
    """
    sales = sales_raw.copy()
    sales["BILLDATE"] = pd.to_datetime(sales.get("BILLDATE"), errors="coerce")
    sales["CUSTOM_SL_Q"] = pd.to_numeric(sales.get("CUSTOM_SL_Q"), errors="coerce").fillna(0)

    # INNER JOIN item_mv (drops sales for barcodes outside MENS/LADIES/KIDS).
    im = item_mv.rename(columns={"ICODE": "BARCODE", "INVITEM_UDFSTRING06": "DISPLAY_TYPE"}).copy()
    sales = sales.merge(im, on="BARCODE", how="inner")
    sales["DISPLAY_TYPE"] = np.where(sales.get("DISPLAY_TYPE", "").astype(str).str.upper() == "TABLE", "TABLE", "NON_TABLE")

    # INNER JOIN store master on SITECODE=SITE_CODE.
    sm = store_master[[c for c in ("SITE_CODE", "STORE_NAME") if c in store_master.columns]].drop_duplicates()
    sales = sales.merge(sm.rename(columns={"SITE_CODE": "SITECODE"}), on="SITECODE", how="inner")

    # Bucket each sale row into WK1..WK5 by BILLDATE, same as DATE_FILTER:
    # start = today - 7*level, end = today - 7*(level-1) - 1, for level 1..5.
    today = pd.Timestamp.now().normalize()
    sales = sales[sales["BILLDATE"] >= today - pd.Timedelta(days=30)]
    wk_col = pd.Series(pd.NA, index=sales.index, dtype="object")
    for level in range(1, 6):
        start = today - pd.Timedelta(days=7 * level)
        end = today - pd.Timedelta(days=7 * (level - 1)) - pd.Timedelta(days=1)
        in_bucket = (sales["BILLDATE"] >= start) & (sales["BILLDATE"] <= end)
        wk_col = wk_col.where(~in_bucket, f"WK{level}")
    sales["WK_NM"] = wk_col
    sales = sales[sales["WK_NM"].notna()]

    key_cols = ["STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE", "ARTICLE_NAME", "MRP", "BARCODE"]
    pivot = sales.pivot_table(index=[c for c in key_cols if c in sales.columns], columns="WK_NM",
                               values="CUSTOM_SL_Q", aggfunc="sum", fill_value=0)
    for wk in ("WK1", "WK2", "WK3", "WK4", "WK5"):
        if wk not in pivot.columns:
            pivot[wk] = 0.0
    pivot = pivot.reset_index()

    wk_cols = ["WK1", "WK2", "WK3", "WK4", "WK5"]
    pivot["MAX_SLQ"] = pivot[wk_cols].max(axis=1)
    # First week (in WK1..WK5 order) that equals the max — matches the SQL's
    # sequential WHEN chain (ties resolve to the earliest week).
    max_week = pd.Series("WK5", index=pivot.index)
    for wk in reversed(wk_cols):
        max_week = np.where(pivot[wk] == pivot["MAX_SLQ"], wk, max_week)
    pivot["MAX_WEEK"] = max_week

    return pivot


def derive_barcode_last_wk_sl(last_4wk_sl_icode: pd.DataFrame) -> pd.DataFrame:
    """barcode_last_wk_sl, derived from a computed V_LAST_4WK_SL_ST_ICODE —
    same column subset as the original query."""
    cols = ["STORE_NAME", "BARCODE", "MAX_SLQ"]
    return last_4wk_sl_icode[[c for c in cols if c in last_4wk_sl_icode.columns]]


# ---------------- Step: V_STORE_ICODE_BLOCK_LIST rules engine ----------------
def compute_store_icode_block_list(block_list_raw: pd.DataFrame) -> pd.DataFrame:
    """Recompute V_STORE_ICODE_BLOCK_LIST (per STORE × ICODE) from a raw join.

    block_list_raw : raw block_list_raw rows — already the exact join the view
                      performs (T_DLT_STR/T_DLT_ICODE/ADMSITE/T_DLT_BAR,
                      STR_DLT_ID >= 22): STORE, ICODE

    ST_SKU_LIST is hardcoded 'N' by the view's own CASE (BRCD_LIST is a
    literal 0 in its subquery, so the CASE always takes the else branch) —
    downstream (compute_barcode_req) only checks whether a (STORE, ICODE)
    row exists at all, not the value, so this is just documented, not a
    meaningful column.

    Returns one row per STORE × ICODE — the same shape barcode_sku_hold is
    derived from.
    """
    df = block_list_raw[[c for c in ("STORE", "ICODE") if c in block_list_raw.columns]].drop_duplicates()
    df = df.copy()
    df["ST_SKU_LIST"] = "N"
    return df


def derive_barcode_sku_hold(block_list: pd.DataFrame) -> pd.DataFrame:
    """barcode_sku_hold, derived from a computed V_STORE_ICODE_BLOCK_LIST."""
    cols = ["STORE", "ICODE", "ST_SKU_LIST"]
    return block_list[[c for c in cols if c in block_list.columns]]


# ============================================================
#  "Chain-2" rules engines — V_PBS_* / V_*_ALLOCATION / V_SL_TGT_* /
#  V_LAST_4WK_SL_ST_* (the ART/MC/MRP variants). These are the views
#  ARTICLE_REQ's/MC_REQ's/MRP_REQ's own raw fetches (art_alloc_raw,
#  art_sl_tgt, art_last_4wk_sl, and their mc_*/mrp_* siblings) still hit as
#  live Oracle views. V_PROJ_*, V_ST_STK_*, ST_*_MSTR are mechanical
#  (grouping/filtering only, no per-row formula) and are fetched as one
#  faithful SQL query each (a2_proj_raw, a2_st_stk_raw, a2_store_mstr_raw for
#  ART) — no separate Python compute function needed for those three.
#
#  Every function here is parameterized by `extra_cols` (the grain columns
#  beyond STORE/DEPARTMENT/DISPLAY_TYPE: [] for MC, ["ARTICLE_NAME"] for ART,
#  ["ARTICLE_NAME","MRP"] for MRP) so the same code serves all three variants.
#
#  Two columns the real views compute but nothing downstream ever reads are
#  intentionally NOT replicated, same precedent as MC_REQ's USE_ACH /
#  FRESH_STK: PROJ_1_V..PROJ_6_V (value-basis projections) and LY_STK_Q
#  (last-year stock, selected by art_alloc_raw's query but never used in
#  compute_art_req's formula).
# ============================================================

def compute_pbs(proj: pd.DataFrame, mc_str: pd.DataFrame, bucket_days: int = 30) -> pd.DataFrame:
    """Recompute V_PBS_ART / V_PBS_MC / V_PBS_MRP — a 6-month weighted PBS
    projection with NO achievement clamp (unlike MC_REQ/ART_REQ/MRP_REQ's own
    PBS_ACHV, which layers an achievement multiplier on top of a PBS like
    this one).

    proj    : a2_proj_raw rows — already V_PROJ_ART's own output (mechanical
              GROUP BY, see the SQL comment in pipeline_config.py): ATTRIBUTE1,
              DIVISION, SECTION, DEPARTMENT, INVITEM_UDFSTRING06[, extra_cols],
              STORE, PROJ_1..PROJ_6
    mc_str  : a2_mc_str rows (← T_AUTO_MC_STR_DEPT): STORE_NAME, DEPT,
              TABLE_TYPE, NEW_BGT_STR

    Returns proj's own columns + NEW_BGT_STR + PBS. PBS is left as NaN when
    the MC_STR join misses — matching Oracle's GREATEST/LEAST NULL
    propagation; the caller (compute_allocation_combine) NVLs it to 0, same
    stage the real view does that at.
    """
    df = proj.copy()
    for c in ("PROJ_1", "PROJ_2", "PROJ_3", "PROJ_4", "PROJ_5", "PROJ_6"):
        df[c] = pd.to_numeric(df.get(c), errors="coerce").fillna(0)
    ms = mc_str[[c for c in ("STORE_NAME", "DEPT", "TABLE_TYPE", "NEW_BGT_STR") if c in mc_str.columns]].drop_duplicates()
    if "NEW_BGT_STR" in ms.columns:
        ms["NEW_BGT_STR"] = pd.to_numeric(ms["NEW_BGT_STR"], errors="coerce")
    ms = ms.rename(columns={"STORE_NAME": "STORE", "DEPT": "DEPARTMENT", "TABLE_TYPE": "INVITEM_UDFSTRING06"})
    df = df.merge(ms, on=[c for c in ("STORE", "DEPARTMENT", "INVITEM_UDFSTRING06") if c in ms.columns], how="left")
    bgt = df.get("NEW_BGT_STR")

    def bucket_weight(offset):
        return np.minimum(np.maximum(bgt - offset, 0), bucket_days)

    total = sum(df[f"PROJ_{i}"] * bucket_weight((i - 1) * bucket_days) for i in range(1, 7))
    df["PBS"] = (total / bucket_days).round(0)
    return df


def _normalize_mrp(df: pd.DataFrame) -> pd.DataFrame:
    """MRP shows up from two different source columns across these views
    (ST_MRP_MSTR's RSP vs ITEM_MV's own MRP) — coerce to numeric before any
    merge that uses it as a join key, so a CSV round-trip formatting
    difference ("500" vs "500.0") can't silently break the join."""
    if "MRP" in df.columns:
        df = df.copy()
        df["MRP"] = pd.to_numeric(df["MRP"], errors="coerce")
    return df


def compute_allocation_combine(store_mstr: pd.DataFrame, pbs_df: pd.DataFrame, st_stk_raw: pd.DataFrame,
                                mc_listing: pd.DataFrame, extra_cols: list) -> pd.DataFrame:
    """Recompute V_ART_ALLOCATION / V_MC_ALLOCATION / V_MRP_ALLOCATION —
    combines the store×article universe (store_mstr, ← ST_*_MSTR), the PBS
    projection (pbs_df, ← compute_pbs), and stock/sales (st_stk_raw, ←
    a2_st_stk_raw / V_ST_STK_*) via 3 LEFT JOINs, all NVL'd to 0.

    store_mstr : a2_store_mstr_raw rows — ST_ART_MSTR's own output (mechanical):
                 SHRTNAME, ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT[, extra_cols], DISPLAYTPE
    pbs_df     : compute_pbs()'s output: STORE, DEPARTMENT, INVITEM_UDFSTRING06[, extra_cols],
                 PROJ_1..6, NEW_BGT_STR, PBS
    st_stk_raw : a2_st_stk_raw rows — V_ST_STK_ART's own output (mechanical):
                 ATTRIBUTE1, DIVISION, SECTION, DISPLAY_TYPE, DEPARTMENT[, extra_cols],
                 STORE_NAME, LM_SL_Q, MTD_SL_Q, STK_Q, INTR_Q, PRD_Q, TO_Q,
                 ADJ_STK_Q, ADJ_INTR_Q, ADJ_PRD_Q, ADJ_TO_Q
    mc_listing : the mc_listing_filter dataset, already unconditionally
                 fetched in Module 1 — reused as-is (STORE_NAME, DEPARTMENT, MC_LISTING)
    extra_cols : [] for MC, ["ARTICLE_NAME"] for ART, ["ARTICLE_NAME","MRP"] for MRP

    Returns SHRTNAME/DISPLAYTPE-named columns (matching the real view's own
    output schema, NOT renamed to STORE_NAME/DISPLAY_TYPE) — art_alloc_raw's
    consumer (compute_art_req) expects exactly this raw shape.
    """
    key = ["STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE"] + extra_cols

    base = _normalize_mrp(store_mstr.rename(columns={"SHRTNAME": "STORE_NAME", "DISPLAYTPE": "DISPLAY_TYPE"}))

    pbs = _normalize_mrp(pbs_df.rename(columns={"STORE": "STORE_NAME", "INVITEM_UDFSTRING06": "DISPLAY_TYPE"}))
    pbs_cols = ["STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE"] + extra_cols + \
        ["PROJ_1", "PROJ_2", "PROJ_3", "PROJ_4", "PROJ_5", "PROJ_6", "NEW_BGT_STR", "PBS"]
    base = base.merge(pbs[[c for c in pbs_cols if c in pbs.columns]], on=key, how="left")

    stk = _normalize_mrp(st_stk_raw)
    for c in ("LM_SL_Q", "MTD_SL_Q", "STK_Q", "INTR_Q", "PRD_Q", "TO_Q",
              "ADJ_STK_Q", "ADJ_INTR_Q", "ADJ_PRD_Q", "ADJ_TO_Q"):
        stk[c] = pd.to_numeric(stk.get(c), errors="coerce").fillna(0) if c in stk.columns else 0.0
    stk_cols = key + ["LM_SL_Q", "MTD_SL_Q", "STK_Q", "INTR_Q", "PRD_Q", "TO_Q",
                       "ADJ_STK_Q", "ADJ_INTR_Q", "ADJ_PRD_Q", "ADJ_TO_Q"]
    base = base.merge(stk[[c for c in stk_cols if c in stk.columns]], on=key, how="left")

    mcl = mc_listing[[c for c in ("STORE_NAME", "DEPARTMENT", "MC_LISTING") if c in mc_listing.columns]].drop_duplicates(
        subset=["STORE_NAME", "DEPARTMENT"])
    base = base.merge(mcl, on=["STORE_NAME", "DEPARTMENT"], how="left")

    for c in ("PROJ_1", "PROJ_2", "PROJ_3", "PROJ_4", "PROJ_5", "PROJ_6", "PBS",
              "LM_SL_Q", "MTD_SL_Q", "STK_Q", "INTR_Q", "PRD_Q", "TO_Q",
              "ADJ_STK_Q", "ADJ_INTR_Q", "ADJ_PRD_Q", "ADJ_TO_Q"):
        if c in base.columns:
            base[c] = base[c].fillna(0)
        else:
            base[c] = 0.0
    base["MC_STR"] = base.get("NEW_BGT_STR", pd.Series(0.0, index=base.index)).fillna(0)
    # T_STK wraps V_ST_STK_* with these two sums — computed here, not inside a2_st_stk_raw.
    base["TTL_STK_Q"] = base["STK_Q"] + base["INTR_Q"] + base["PRD_Q"] + base["TO_Q"]
    base["ADJ_TTL_STK_Q"] = base["ADJ_STK_Q"] + base["ADJ_INTR_Q"] + base["ADJ_PRD_Q"] + base["ADJ_TO_Q"]

    base = base.rename(columns={"STORE_NAME": "SHRTNAME", "DISPLAY_TYPE": "DISPLAYTPE"})
    out_cols = ["SHRTNAME", "ATTRIBUTE1", "DIVISION", "SECTION", "DEPARTMENT"] + extra_cols + [
        "DISPLAYTPE", "MC_LISTING", "PROJ_1", "PROJ_2", "PROJ_3", "PROJ_4", "PROJ_5", "PROJ_6",
        "MC_STR", "PBS", "LM_SL_Q", "MTD_SL_Q", "ADJ_TTL_STK_Q", "TTL_STK_Q",
        "STK_Q", "INTR_Q", "PRD_Q", "TO_Q", "ADJ_STK_Q", "ADJ_INTR_Q", "ADJ_PRD_Q", "ADJ_TO_Q",
    ]
    return base[[c for c in out_cols if c in base.columns]]


def compute_sl_tgt(tgt_raw: pd.DataFrame, sale_raw: pd.DataFrame, extra_cols: list) -> pd.DataFrame:
    """Recompute V_SL_TGT_ART / V_SL_TGT_MC / V_SL_TGT_MRP — a FULL OUTER
    JOIN of this-month-to-yesterday targets and sales, plus an achievement
    ratio.

    tgt_raw  : a2_tgt_raw rows — T_TGT's own output (mechanical GROUP BY over
               REPORT.T_ALLOCATION_TGT_DATA, pre-filtered to this month
               through yesterday): STORE_NAME, DEPARTMENT, DISPLAY_TYPE[, extra_cols],
               TGT_Q, TGT_V
    sale_raw : a2_sale_raw rows — T_SALE's own output (mechanical GROUP BY,
               same date window). NOTE: DISPLAY_TYPE here is V_SALE's raw
               INVITEM_UDFSTRING06 passthrough, not normalized to TABLE/
               NON_TABLE — replicated exactly, not "fixed": STORE_NAME,
               DEPARTMENT, DISPLAY_TYPE[, extra_cols], SL_Q, SL_V
    extra_cols : [] / ["ARTICLE_NAME"] / ["ARTICLE_NAME","MRP"]

    Returns STORE_NAME, DISPLAY_TYPE, DEPARTMENT[, extra_cols], TGT_Q, TGT_V,
    SL_Q, SL_V, ACHV_PER.
    """
    key = ["STORE_NAME", "DISPLAY_TYPE", "DEPARTMENT"] + extra_cols
    t = _normalize_mrp(tgt_raw)
    for c in ("TGT_Q", "TGT_V"):
        t[c] = pd.to_numeric(t.get(c), errors="coerce").fillna(0) if c in t.columns else 0.0
    s = _normalize_mrp(sale_raw)
    for c in ("SL_Q", "SL_V"):
        s[c] = pd.to_numeric(s.get(c), errors="coerce").fillna(0) if c in s.columns else 0.0

    merged = t.merge(s, on=[c for c in key if c in t.columns and c in s.columns], how="outer")
    for c in ("TGT_Q", "TGT_V", "SL_Q", "SL_V"):
        merged[c] = merged[c].fillna(0)
    merged["TGT_Q"] = merged["TGT_Q"].round(0)
    merged["TGT_V"] = merged["TGT_V"].round(2)
    merged["SL_Q"] = merged["SL_Q"].round(0)
    merged["SL_V"] = merged["SL_V"].round(2)
    merged["ACHV_PER"] = np.where(merged["TGT_V"] == 0, 0.0, (merged["SL_V"] / merged["TGT_V"].replace({0: np.nan})).round(2))
    merged["ACHV_PER"] = merged["ACHV_PER"].fillna(0)

    out_cols = key + ["TGT_Q", "TGT_V", "SL_Q", "SL_V", "ACHV_PER"]
    return merged[[c for c in out_cols if c in merged.columns]]


def compute_last_4wk_sl_grain(sales_raw: pd.DataFrame, item_mv: pd.DataFrame, store_master: pd.DataFrame,
                               extra_cols: list, max_slq_weeks: tuple = (1, 2, 3, 4, 5)) -> pd.DataFrame:
    """Recompute V_LAST_4WK_SL_ST_ART / _MC / _MRP — last-5-week sales at
    STORE × DEPARTMENT × DISPLAY_TYPE[ × ARTICLE_NAME[ × MRP]] grain (no
    BARCODE dimension — coarser than V_LAST_4WK_SL_ST_ICODE).

    sales_raw  : a2_last4wk_sales_raw rows (← T_CUSTOM_COGS, BILLDATE ≥
                 today-30): BARCODE, SITECODE, BILLDATE, CUSTOM_SL_Q
    item_mv    : a2_last4wk_item_mv rows (← ssrk.ITEM_MV, NO division
                 filter — unlike V_LAST_4WK_SL_ST_ICODE, these 3 views don't
                 filter by division): ICODE, DEPARTMENT[, ARTICLE_NAME[, MRP]], INVITEM_UDFSTRING06
    store_master : full store_master.csv (needs SITE_CODE, STORE_NAME)
    extra_cols : [] / ["ARTICLE_NAME"] / ["ARTICLE_NAME","MRP"]
    max_slq_weeks : which weeks feed MAX_SLQ — differs per real view:
                    ART=(1,2,3,4,5), MC=(1,2,3) [view's own "--CHANGE" comment],
                    MRP=(1,2,3,4). MAX_WEEK always compares against the full
                    5-week max regardless (matches every variant's own CASE).
    """
    sales = sales_raw.copy()
    sales["BILLDATE"] = pd.to_datetime(sales.get("BILLDATE"), errors="coerce")
    sales["CUSTOM_SL_Q"] = pd.to_numeric(sales.get("CUSTOM_SL_Q"), errors="coerce").fillna(0)

    im = _normalize_mrp(item_mv.rename(columns={"ICODE": "BARCODE"}))
    im["DISPLAY_TYPE"] = np.where(im.get("INVITEM_UDFSTRING06", "").astype(str).str.upper() == "TABLE", "TABLE", "NON_TABLE")
    sales = sales.merge(im, on="BARCODE", how="inner")

    sm = store_master[[c for c in ("SITE_CODE", "STORE_NAME") if c in store_master.columns]].drop_duplicates()
    sales = sales.merge(sm.rename(columns={"SITE_CODE": "SITECODE"}), on="SITECODE", how="inner")

    today = pd.Timestamp.now().normalize()
    sales = sales[sales["BILLDATE"] >= today - pd.Timedelta(days=30)]
    wk_col = pd.Series(pd.NA, index=sales.index, dtype="object")
    for level in range(1, 6):
        start = today - pd.Timedelta(days=7 * level)
        end = today - pd.Timedelta(days=7 * (level - 1)) - pd.Timedelta(days=1)
        in_bucket = (sales["BILLDATE"] >= start) & (sales["BILLDATE"] <= end)
        wk_col = wk_col.where(~in_bucket, f"WK{level}")
    sales["WK_NM"] = wk_col
    sales = sales[sales["WK_NM"].notna()]

    key_cols = ["STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE"] + extra_cols
    pivot = sales.pivot_table(index=[c for c in key_cols if c in sales.columns], columns="WK_NM",
                               values="CUSTOM_SL_Q", aggfunc="sum", fill_value=0)
    for wk in ("WK1", "WK2", "WK3", "WK4", "WK5"):
        if wk not in pivot.columns:
            pivot[wk] = 0.0
    pivot = pivot.reset_index()

    all_wk_cols = ["WK1", "WK2", "WK3", "WK4", "WK5"]
    max_slq_cols = [f"WK{w}" for w in max_slq_weeks]
    pivot["MAX_SLQ"] = pivot[max_slq_cols].max(axis=1)
    full_max = pivot[all_wk_cols].max(axis=1)
    max_week = pd.Series("WK5", index=pivot.index)
    for wk in reversed(all_wk_cols):
        max_week = np.where(pivot[wk] == full_max, wk, max_week)
    pivot["MAX_WEEK"] = max_week

    return pivot


def derive_art_alloc_raw(v_art_allocation: pd.DataFrame) -> pd.DataFrame:
    """art_alloc_raw, derived from a computed V_ART_ALLOCATION — same WHERE
    (DIVISION IN MENS/LADIES/KIDS) and column subset as the original query."""
    df = v_art_allocation.copy()
    ok = df.get("DIVISION", pd.Series("", index=df.index)).astype(str).str.upper().isin(["MENS", "LADIES", "KIDS"])
    df = df[ok]
    cols = ["SHRTNAME", "ATTRIBUTE1", "DIVISION", "SECTION", "DEPARTMENT", "DISPLAYTPE", "ARTICLE_NAME",
            "MC_LISTING", "PROJ_1", "PROJ_2", "PROJ_3", "PROJ_4", "PROJ_5", "PROJ_6", "MC_STR", "PBS",
            "LM_SL_Q", "MTD_SL_Q", "ADJ_TTL_STK_Q", "TTL_STK_Q", "STK_Q", "INTR_Q", "PRD_Q", "TO_Q",
            "ADJ_STK_Q", "ADJ_INTR_Q", "ADJ_PRD_Q", "ADJ_TO_Q"]
    return df[[c for c in cols if c in df.columns]]


def derive_art_sl_tgt(v_sl_tgt_art: pd.DataFrame) -> pd.DataFrame:
    """art_sl_tgt, derived from a computed V_SL_TGT_ART."""
    cols = ["STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE", "ARTICLE_NAME", "TGT_Q", "TGT_V", "SL_Q", "SL_V"]
    return v_sl_tgt_art[[c for c in cols if c in v_sl_tgt_art.columns]]


def derive_art_last_4wk_sl(v_last_4wk_sl_art: pd.DataFrame) -> pd.DataFrame:
    """art_last_4wk_sl, derived from a computed V_LAST_4WK_SL_ST_ART."""
    cols = ["STORE_NAME", "DEPARTMENT", "ARTICLE_NAME", "DISPLAY_TYPE", "WK1", "WK2", "WK3"]
    return v_last_4wk_sl_art[[c for c in cols if c in v_last_4wk_sl_art.columns]]


def derive_mc_alloc_raw(v_mc_allocation: pd.DataFrame) -> pd.DataFrame:
    """mc_alloc_raw, derived from a computed V_MC_ALLOCATION — same WHERE
    (DIVISION IN MENS/LADIES/KIDS) and column subset as the original query."""
    df = v_mc_allocation.copy()
    ok = df.get("DIVISION", pd.Series("", index=df.index)).astype(str).str.upper().isin(["MENS", "LADIES", "KIDS"])
    df = df[ok]
    cols = ["SHRTNAME", "ATTRIBUTE1", "DIVISION", "SECTION", "DEPARTMENT", "DISPLAYTPE",
            "MC_LISTING", "PROJ_1", "PROJ_2", "PROJ_3", "PROJ_4", "PROJ_5", "PROJ_6", "MC_STR", "PBS",
            "LM_SL_Q", "MTD_SL_Q", "ADJ_TTL_STK_Q", "TTL_STK_Q", "STK_Q", "INTR_Q", "PRD_Q", "TO_Q",
            "ADJ_STK_Q", "ADJ_INTR_Q", "ADJ_PRD_Q", "ADJ_TO_Q"]
    return df[[c for c in cols if c in df.columns]]


def derive_mc_sl_tgt(v_sl_tgt_mc: pd.DataFrame) -> pd.DataFrame:
    """mc_sl_tgt, derived from a computed V_SL_TGT_MC."""
    cols = ["STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE", "TGT_Q", "TGT_V", "SL_Q", "SL_V"]
    return v_sl_tgt_mc[[c for c in cols if c in v_sl_tgt_mc.columns]]


def derive_mc_last_4wk_sl(v_last_4wk_sl_mc: pd.DataFrame) -> pd.DataFrame:
    """mc_last_4wk_sl, derived from a computed V_LAST_4WK_SL_ST_MC."""
    cols = ["STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE", "WK1", "WK2", "WK3"]
    return v_last_4wk_sl_mc[[c for c in cols if c in v_last_4wk_sl_mc.columns]]


def derive_mrp_alloc_raw(v_mrp_allocation: pd.DataFrame) -> pd.DataFrame:
    """mrp_alloc_raw, derived from a computed V_MRP_ALLOCATION — same WHERE
    (DIVISION IN MENS/LADIES/KIDS) and column subset as the original query."""
    df = v_mrp_allocation.copy()
    ok = df.get("DIVISION", pd.Series("", index=df.index)).astype(str).str.upper().isin(["MENS", "LADIES", "KIDS"])
    df = df[ok]
    cols = ["SHRTNAME", "ATTRIBUTE1", "DIVISION", "SECTION", "DEPARTMENT", "DISPLAYTPE", "ARTICLE_NAME", "MRP",
            "MC_LISTING", "PROJ_1", "PROJ_2", "PROJ_3", "PROJ_4", "PROJ_5", "PROJ_6", "MC_STR", "PBS",
            "LM_SL_Q", "MTD_SL_Q", "ADJ_TTL_STK_Q", "TTL_STK_Q", "STK_Q", "INTR_Q", "PRD_Q", "TO_Q",
            "ADJ_STK_Q", "ADJ_INTR_Q", "ADJ_PRD_Q", "ADJ_TO_Q"]
    return df[[c for c in cols if c in df.columns]]


def derive_mrp_sl_tgt(v_sl_tgt_mrp: pd.DataFrame) -> pd.DataFrame:
    """mrp_sl_tgt, derived from a computed V_SL_TGT_MRP."""
    cols = ["STORE_NAME", "DEPARTMENT", "ARTICLE_NAME", "DISPLAY_TYPE", "MRP", "TGT_Q", "TGT_V", "SL_Q", "SL_V"]
    return v_sl_tgt_mrp[[c for c in cols if c in v_sl_tgt_mrp.columns]]


def derive_mrp_last_4wk_sl(v_last_4wk_sl_mrp: pd.DataFrame) -> pd.DataFrame:
    """mrp_last_4wk_sl, derived from a computed V_LAST_4WK_SL_ST_MRP."""
    cols = ["STORE_NAME", "DEPARTMENT", "ARTICLE_NAME", "MRP", "DISPLAY_TYPE", "WK1", "WK2", "WK3", "WK4"]
    return v_last_4wk_sl_mrp[[c for c in cols if c in v_last_4wk_sl_mrp.columns]]


# ---------------- Step: V_ALLOCATION_LEVEL rules engine ----------------
# Python replication of CK_A2166.V_ALLOCATION_LEVEL — feeds OPTION_REQ's own
# option_alloc_level raw fetch. The real view computes far more than what's
# replicated here (SZ_GRP, CONCEPT, CONCEPT_NEW, SIZE_GROUP, MRP_SZ_GP_KEY) —
# all of it dead code from this app's perspective: SZ_GRP and CONCEPT_NEW are
# dropped by the view's OWN T_ITEM projection stage (never even reach the
# final SELECT), and CONCEPT/SIZE_GROUP/MRP_SZ_GP_KEY, while present in the
# final SELECT, are never read by option_alloc_level's query. See the
# "alloc_level_item_raw" comment in pipeline_config.py.
#
# ALLOCATION_OPTION — the one real formula — is a 25-branch CASE keyed on
# OPTION_LEVEL text (looked up from REPORT.T_ALLOCATION_LEVEL), each branch
# building a different '|'-joined key from a different subset of item
# columns. Order doesn't affect correctness here (every branch's OPTION_LEVEL
# set is mutually exclusive), but is kept the same as the SQL for clarity.
_ALLOCATION_OPTION_TEMPLATES = [
    ({"DISPLAY_TYPE,MC"}, ("DISPLAY_TYPE", "DEPARTMENT")),
    ({"DISPLAY_TYPE,MC,ART", "DISPLAY_TYPE,MC,ARTICLE_NAME"}, ("DISPLAY_TYPE", "DEPARTMENT", "ARTICLE_NAME")),
    ({"DISPLAY_TYPE,MC,CAT4"}, ("DISPLAY_TYPE", "DEPARTMENT", "CAT4")),
    ({"DISPLAY_TYPE,MC,DESC2"}, ("DISPLAY_TYPE", "DEPARTMENT", "DESC2")),
    ({"DISPLAY_TYPE,MC,ART,CAT2,DESC3", "DISPLAY_TYPE,MC,ARTICLE_NAME,CAT2,DESC3"},
     ("DISPLAY_TYPE", "DEPARTMENT", "ARTICLE_NAME", "CAT2", "DESC3")),
    ({"DISPLAY_TYPE,MC,ART,CAT4,CAT2,DESC3", "DISPLAY_TYPE,MC,ARTICLE_NAME,CAT4,CAT2,DESC3"},
     ("DISPLAY_TYPE", "DEPARTMENT", "ARTICLE_NAME", "CAT4", "CAT2", "DESC3")),
    ({"DISPLAY_TYPE,MC,ART,CAT4,DESC3", "DISPLAY_TYPE,MC,ARTICLE_NAME,CAT4,DESC3"},
     ("DISPLAY_TYPE", "DEPARTMENT", "ARTICLE_NAME", "CAT4", "DESC3")),
    ({"DISPLAY_TYPE,MC,ART,CAT4", "DISPLAY_TYPE,MC,ARTICLE_NAME,CAT4"},
     ("DISPLAY_TYPE", "DEPARTMENT", "ARTICLE_NAME", "CAT4")),
    ({"DISPLAY_TYPE,MC,ART,DESC3", "DISPLAY_TYPE,MC,ARTICLE_NAME,DESC3"},
     ("DISPLAY_TYPE", "DEPARTMENT", "ARTICLE_NAME", "DESC3")),
    ({"DISPLAY_TYPE,MC,ART,BIG1", "DISPLAY_TYPE,MC,ARTICLE_NAME,BIG1"},
     ("DISPLAY_TYPE", "DEPARTMENT", "ARTICLE_NAME", "CAT6")),
    ({"DISPLAY_TYPE,MC,MRP"}, ("DISPLAY_TYPE", "DEPARTMENT", "MRP")),
    ({"DISPLAY_TYPE,MC,MRP,BIG1"}, ("DISPLAY_TYPE", "DEPARTMENT", "MRP", "CAT6")),
    ({"DISPLAY_TYPE,MC,MRP,CAT2"}, ("DISPLAY_TYPE", "DEPARTMENT", "MRP", "CAT2")),
    ({"DISPLAY_TYPE,MC,MRP,CAT2,DESC1"}, ("DISPLAY_TYPE", "DEPARTMENT", "MRP", "CAT2", "DESC1")),
    ({"DISPLAY_TYPE,MC,MRP,CAT2,DESC1,TABLE_NO"}, ("DISPLAY_TYPE", "DEPARTMENT", "MRP", "CAT2", "DESC1", "TABLE_NO")),
    ({"DISPLAY_TYPE,MC,MRP,CAT2,DESC3"}, ("DISPLAY_TYPE", "DEPARTMENT", "MRP", "CAT2", "DESC3")),
    ({"DISPLAY_TYPE,MC,MRP,CAT2,DESC3,TABLE_NO"}, ("DISPLAY_TYPE", "DEPARTMENT", "MRP", "CAT2", "DESC3", "TABLE_NO")),
    ({"DISPLAY_TYPE,MC,MRP,CAT2,TABLE_NO"}, ("DISPLAY_TYPE", "DEPARTMENT", "MRP", "CAT2", "TABLE_NO")),
    ({"DISPLAY_TYPE,MC,MRP,CAT4"}, ("DISPLAY_TYPE", "DEPARTMENT", "MRP", "CAT4")),
    ({"DISPLAY_TYPE,MC,MRP,CAT4,DESC3"}, ("DISPLAY_TYPE", "DEPARTMENT", "MRP", "CAT4", "DESC3")),
    ({"DISPLAY_TYPE,MC,MRP,CAT4,DESC3,TABLE_NO"}, ("DISPLAY_TYPE", "DEPARTMENT", "MRP", "CAT4", "DESC3", "TABLE_NO")),
    ({"DISPLAY_TYPE,MC,MRP,CAT4,TABLE_NO"}, ("DISPLAY_TYPE", "DEPARTMENT", "MRP", "CAT4", "TABLE_NO")),
    ({"DISPLAY_TYPE,MC,MRP,DESC3"}, ("DISPLAY_TYPE", "DEPARTMENT", "MRP", "DESC3")),
    ({"DISPLAY_TYPE,MC,MRP,DESC3,TABLE_NO"}, ("DISPLAY_TYPE", "DEPARTMENT", "MRP", "DESC3", "TABLE_NO")),
    ({"DISPLAY_TYPE,MC,MRP,TABLE_NO"}, ("DISPLAY_TYPE", "DEPARTMENT", "MRP", "TABLE_NO")),
]
# ELSE branch (also OPTION_LEVEL='DISPLAY_TYPE,MC,MRP''s own template, coincidentally).
_ALLOCATION_OPTION_DEFAULT_COLS = ("DISPLAY_TYPE", "DEPARTMENT", "MRP")


def compute_alloc_level(item_raw: pd.DataFrame, level_raw: pd.DataFrame) -> pd.DataFrame:
    """Recompute V_ALLOCATION_LEVEL — per barcode (ICODE), with an
    ALLOCATION_OPTION key built per the 25-branch CASE above.

    item_raw  : alloc_level_item_raw rows (← ssrk.ITEM_MV, pre-filtered to
                DIVISION IN LADIES/MENS/KIDS): ICODE, ATTRIBUTE1, DIVISION,
                SECTION, DEPARTMENT, ARTICLE_NAME, MRP, INVITEM_UDFSTRING06,
                INVITEM_UDFSTRING03, INVITEM_UDFNUM01, CAT2, CAT4, CAT6,
                DESC1, DESC2, DESC3
    level_raw : alloc_level_tgt_raw rows (← REPORT.T_ALLOCATION_LEVEL,
                pre-filtered to the period active today: START_DATE <= today <= END_DATE): DEPARTMENT, DISPLAY_TYPE,
                OPTION_LEVEL

    Returns one row per ICODE with ALLOCATION_OPTION, matching what
    option_alloc_level (OPTION_REQ's own raw fetch) reads.
    """
    base = item_raw.rename(columns={
        "INVITEM_UDFSTRING06": "DISPLAY_TYPE_RAW", "INVITEM_UDFSTRING03": "SEASON", "INVITEM_UDFNUM01": "TABLE_NO",
    }).copy()
    base["DISPLAY_TYPE"] = np.where(base.get("DISPLAY_TYPE_RAW", "").astype(str).str.upper() == "TABLE", "TABLE", "NON_TABLE")
    if "SEASON" in base.columns:
        base["SEASON"] = base["SEASON"].astype(str).str[:4]

    # T_ALLOCATION_LVL: dedup on (DEPARTMENT, DISPLAY_TYPE) before the LEFT
    # JOIN — the real view's join ignores level_raw's own START_DATE/END_DATE
    # range and would fan out on a duplicate; PERIOD='LEVEL_09' already
    # narrows this to effectively one row per (DEPARTMENT, DISPLAY_TYPE) in
    # practice, so this is a defensive safety net, not a behavior change.
    lvl = level_raw[[c for c in ("DEPARTMENT", "DISPLAY_TYPE", "OPTION_LEVEL") if c in level_raw.columns]]
    lvl = lvl.drop_duplicates(subset=["DEPARTMENT", "DISPLAY_TYPE"])
    base = base.merge(lvl, on=["DEPARTMENT", "DISPLAY_TYPE"], how="left")

    for c in ("ARTICLE_NAME", "MRP", "CAT2", "CAT4", "CAT6", "DESC1", "DESC2", "DESC3", "TABLE_NO",
              "DISPLAY_TYPE", "DEPARTMENT"):
        if c in base.columns:
            base[c] = base[c].astype(str)
        else:
            base[c] = ""

    conds, choices = [], []
    for option_levels, cols in _ALLOCATION_OPTION_TEMPLATES:
        conds.append(base["OPTION_LEVEL"].isin(option_levels))
        text = base[cols[0]]
        for c in cols[1:]:
            text = text + " | " + base[c]
        choices.append(text)
    default = base[_ALLOCATION_OPTION_DEFAULT_COLS[0]]
    for c in _ALLOCATION_OPTION_DEFAULT_COLS[1:]:
        default = default + " | " + base[c]
    base["ALLOCATION_OPTION"] = np.select(conds, choices, default=default)

    out_cols = ["ICODE", "ATTRIBUTE1", "DIVISION", "SECTION", "DISPLAY_TYPE", "DEPARTMENT",
                "MRP", "SEASON", "OPTION_LEVEL", "ALLOCATION_OPTION"]
    return base[[c for c in out_cols if c in base.columns]]


def derive_option_alloc_level(v_allocation_level: pd.DataFrame) -> pd.DataFrame:
    """option_alloc_level, derived from a computed V_ALLOCATION_LEVEL."""
    cols = ["ICODE", "ATTRIBUTE1", "DIVISION", "SECTION", "DISPLAY_TYPE", "DEPARTMENT",
            "MRP", "SEASON", "OPTION_LEVEL", "ALLOCATION_OPTION"]
    return v_allocation_level[[c for c in cols if c in v_allocation_level.columns]]


# ---------------- Step: sort output grid ----------------
def sort_grid(grid: pd.DataFrame, spec: dict) -> pd.DataFrame:
    """Sort the grid by the configured sort keys.

    Keys are applied in order (first = primary, second = tie-breaker, ...).
    Each key is one of:
      * Priority order  — key["priority"] is a non-empty list of values.
        Rows are ranked by each value's position in that list (case-
        insensitive); any value NOT in the list ranks after every listed
        value, regardless of "order". "order": "desc" reverses the listed
        values' relative order (unlisted values still always sort last).
      * Numeric          — column coerces to numbers → sorts numerically.
      * Text (default)   — sorts case-insensitively, lexicographically.
    Missing / NaN values always sort last.
    """
    if not spec.get("enabled", True):
        return grid

    keys = [k for k in (spec.get("keys") or []) if k.get("col") in grid.columns]
    if not keys:
        return grid

    grid = grid.copy()
    sort_by   = []
    ascending = []
    helpers   = []

    for k in keys:
        col      = k["col"]
        order    = k.get("order", "asc").lower()
        priority = [str(v).strip().upper() for v in (k.get("priority") or []) if str(v).strip()]
        helper   = f"__sort__{col}"

        if priority:
            n = len(priority)
            # order="desc" reverses the *listed* values' relative order;
            # unlisted values always rank last (n), independent of order.
            rank_map = {v: (i if order != "desc" else n - 1 - i) for i, v in enumerate(priority)}
            grid[helper] = grid[col].astype(str).str.strip().str.upper().map(
                lambda x: rank_map.get(x, n))
            sort_by.append(helper)
            ascending.append(True)  # direction is already baked into the rank
            helpers.append(helper)
            continue

        numeric = pd.to_numeric(grid[col], errors="coerce")
        if numeric.notna().any():
            # Use a hidden numeric column for correct numeric ordering
            grid[helper] = numeric
        else:
            # Text: sort case-insensitively via a helper too
            grid[helper] = grid[col].astype(str).str.upper()
        sort_by.append(helper)
        ascending.append(order != "desc")
        helpers.append(helper)

    grid = grid.sort_values(by=sort_by, ascending=ascending, na_position="last")
    grid = grid.drop(columns=helpers, errors="ignore")
    return grid.reset_index(drop=True)


# ---------------- Utility: round all numeric columns ----------------
def round_numerics(df: pd.DataFrame, decimals: int = 2) -> pd.DataFrame:
    """For every column where at least one value is numeric, convert the whole
    column to float and round to `decimals` places. Non-numeric columns (names,
    codes, flags) are left untouched as strings.
    """
    df = df.copy()
    for col in df.columns:
        converted = pd.to_numeric(df[col], errors="coerce")
        if converted.notna().any():
            df[col] = converted.round(decimals)
    return df


# ---------------- Final: derive PASS + slice to base ----------------
def compute_pass(grid: pd.DataFrame, filters_cfg: dict) -> pd.DataFrame:
    """`filters_cfg` is pipeline_config["filters"] — used to know each
    filter's out_col + pass_values, so a disabled (SKIPPED) filter is
    excluded from the AND without special-casing it here.
    """
    grid = grid.copy()
    ok = pd.Series(True, index=grid.index)

    for key in ("cat6", "mc_listing", "clr_concept"):
        spec = filters_cfg[key]
        col = spec["out_col"]
        pass_vals = {v.upper() for v in spec["pass_values"]} | {SKIPPED}
        ok = ok & grid[col].isin(pass_vals)

    ok = ok & grid[COL_BLOCK].isin({"N", SKIPPED})
    ok = ok & (grid[COL_MANUAL] == "N")

    grid[COL_PASS] = ok.map({True: "Y", False: "N"})
    return grid


def base_only(grid: pd.DataFrame) -> pd.DataFrame:
    return grid[grid[COL_PASS] == "Y"].drop(columns=[COL_PASS])


def compute_mrp_req_auto(alloc, sl_tgt, last_4wk_sl, store_master, spec):
    """Pick the MRP engine by mrp_rules.view_version ("v2" = V_MRP_REQ_APPS_2, the
    default; "v1" = the older V_MRP_REQ_APPS replica)."""
    if str(spec.get("view_version", "v2")).lower() == "v1":
        return compute_mrp_req(alloc, sl_tgt, last_4wk_sl, store_master, spec)
    return compute_mrp_req_v2(alloc, sl_tgt, last_4wk_sl, store_master, spec)


def compute_mc_req_auto(mc_alloc, wk_str, peak_summer, sl_tgt, last_4wk_sl, mdq,
                        v3_surge, store_master, spec, achv_grid=None, aw_surge=None, ros=None):
    """Pick the MC engine by mc_rules.view_version ("v2" = live V_MC_REQ_APPS, default;
    "v1" = older V_MC_REQ_APPS_2 replica)."""
    if str(spec.get("view_version", "v2")).lower() == "v1" or achv_grid is None or aw_surge is None:
        return compute_mc_req(mc_alloc, wk_str, peak_summer, sl_tgt, last_4wk_sl, mdq,
                              v3_surge, store_master, spec)
    return compute_mc_req_v2(mc_alloc, sl_tgt, mdq, v3_surge, achv_grid, aw_surge,
                             store_master, spec, ros=ros)


# ---------------- Step: BARCODE_REQ rules engine, view version 3 ----------------
# Python replication of CK_A2166.V_BARCODE_REQ_APPS_GRC_V3. Stock is TODAY's GRC
# (TRUNC(GRCDT) = today) of MENS/LADIES/KIDS items, not warehouse stock — the raw
# `barcode_stock_raw` query for v3 reproduces T_GRC + T_WMS_STK, so this function
# just takes those rows. Oracle NULL rules are kept: a NULL grade fails
# `STORE_GRADE <> '-'`, a NULL ATTRIBUTE1 fails `NOT LIKE '%WINTER%'`, NULL DESC4
# gives a NULL PBS (and a NULL REQ for listed rows).
@_blank_nan_inputs
def compute_barcode_req_v3(stock_raw: pd.DataFrame, alloc_raw: pd.DataFrame,
                           last_wk_sl: pd.DataFrame, sku_hold: pd.DataFrame,
                           item_hold: pd.DataFrame, mc_hold: pd.DataFrame,
                           cat6_hold: pd.DataFrame, article_grid: pd.DataFrame,
                           big_size: pd.DataFrame, store_master: pd.DataFrame,
                           spec: dict) -> pd.DataFrame:
    """One row per ICODE x STORE_NAME (today's GRC items x active/upcoming graded stores)."""
    default_grid  = float(spec.get("default_max_value", 2))
    ready_grid    = float(spec.get("grid_ready_fixed", 4))
    regular_mult  = float(spec.get("v3_grid_regular_multiplier", 3))
    grid_bplus    = float(spec.get("v3_grid_ap_bplus_addend", 3))
    grid_default  = float(spec.get("v3_grid_default_addend", 2))
    sl_mult       = float(spec.get("sl_pbs_multiplier", 30))
    size_big      = [str(x) for x in spec.get("size_cat4_big", ['36', '38', '40', '42', '2XL', '3XL', '4XL', '5XL', 'XXL'])]
    size_small    = [str(x) for x in spec.get("size_cat4_small", ['26', '28', '30', '32', '34', '80', '85', '90', '95', '100', 'L', 'M', 'S', 'XL', 'XS'])]
    big_days      = float(spec.get("size_big_days", 6))
    small_days    = float(spec.get("size_bucket_days", 12))
    ready_mult    = float(spec.get("ready_bucket_multiplier", 4))
    inner_days    = float(spec.get("inner_bucket_days", 72))
    lower_days    = float(spec.get("lower_bucket_days", 12))
    default_days  = float(spec.get("default_bucket_days", 48))
    lower_depts   = [str(x) for x in spec.get("lower_departments", ["LW_L_JEANS", "LW_L_TROUSER"])]

    # ----- T_STORE (NULL grade fails <> '-') -----
    sm = store_master.copy()
    sm = sm[sm["STORE_STATUS"].astype(str).str.upper().isin(["ACTIVE", "UPCOMING_STORE"])]
    sm = sm[sm["STORE_GRADE"].notna() & (sm["STORE_GRADE"].astype(str).str.strip() != "-")]
    store_cols = [c for c in ("STORE_NAME", "STORE_GRADE", "STATE", "DISTRICT", "STORE_STATUS", "PLNG_STORE_TAG")
                  if c in sm.columns]
    stores = sm[store_cols].drop_duplicates()

    stock = stock_raw.copy()
    stock["_k"] = 1
    st = stores.copy()
    st["_k"] = 1
    base = stock.merge(st, on="_k").drop(columns=["_k"])

    def worst(df, keys, col):
        """One row per key; if duplicates disagree keep 'N' (the blocking value)."""
        d = df[keys + [col]].copy()
        d["_n"] = (d[col].astype(str) == "N").astype(int)
        d = d.sort_values("_n", ascending=False).drop_duplicates(subset=keys)
        return d.drop(columns=["_n"])

    # ----- T_SKU_HOLD: MAX(ST_SKU_LIST) per (STORE, ICODE) - MAX('Y','N') = 'Y' -----
    sh = sku_hold.rename(columns={"STORE": "STORE_NAME"})[["STORE_NAME", "ICODE", "ST_SKU_LIST"]]
    sh = sh.groupby(["STORE_NAME", "ICODE"], as_index=False)["ST_SKU_LIST"].max()
    base = base.merge(sh, on=["STORE_NAME", "ICODE"], how="left")
    base["LIST"] = base["ST_SKU_LIST"].fillna("Y")

    # ----- 5 item-hold lists (field-specific); DESC2 is the literal '-' in v3 -----
    ih = item_hold.rename(columns={"ST_NM": "STORE_NAME"}) if "ST_NM" in item_hold.columns else item_hold.copy()
    fields = [("DEPARTMENT,CAT3", "CAT3", "HC3"), ("DEPARTMENT,ARTICLE_NAME", "ARTICLE_NAME", "HAR"),
              ("DEPARTMENT,CAT5", "CAT5", "HC5"), ("DEPARTMENT,DESC2", "DESC2", "HD2"),
              ("DEPARTMENT,DESC3", "DESC3", "HD3")]
    hold_cols = []
    for fkey, bcol, tag in fields:
        col = "_" + tag
        hold_cols.append(col)
        if bcol not in base.columns or "HOLD_FIELDS" not in ih.columns:
            base[col] = np.nan
            continue
        sub = ih[ih["HOLD_FIELDS"] == fkey][["STORE_NAME", "DEPARTMENT", "HOLD_KEYS", "HOLD_LIST"]].rename(
            columns={"HOLD_KEYS": bcol, "HOLD_LIST": col})
        sub = worst(sub, ["STORE_NAME", "DEPARTMENT", bcol], col)
        base = base.merge(sub, on=["STORE_NAME", "DEPARTMENT", bcol], how="left")
    # COALESCE order: CAT3, ARTICLE, CAT5, DESC2, DESC3
    imv = base[hold_cols[0]]
    for c in hold_cols[1:]:
        imv = imv.where(imv.notna(), base[c])
    base["IMV_LIST"] = imv.fillna("Y")

    # ----- MC listing / CAT6 / big-size lists -----
    mh = worst(mc_hold[["STORE_NAME", "DEPARTMENT", "MC_LISTING"]], ["STORE_NAME", "DEPARTMENT"], "MC_LISTING")
    base = base.merge(mh, on=["STORE_NAME", "DEPARTMENT"], how="left")
    ch = worst(cat6_hold[["STORE_NAME", "CAT6", "CAT6_LIST"]], ["STORE_NAME", "CAT6"], "CAT6_LIST")
    base = base.merge(ch, on=["STORE_NAME", "CAT6"], how="left")
    bg = worst(big_size[["STORE_NAME", "DEPARTMENT", "CAT4", "BIG_SIZE_LIST"]],
               ["STORE_NAME", "DEPARTMENT", "CAT4"], "BIG_SIZE_LIST")
    base = base.merge(bg, on=["STORE_NAME", "DEPARTMENT", "CAT4"], how="left")

    # ----- FNL_LIST -----
    upcoming = base["STORE_STATUS"].astype(str).str.upper() == "UPCOMING_STORE"
    any_n = (base["LIST"].eq("N") | base[hold_cols].fillna("Y").eq("N").any(axis=1)
             | base["MC_LISTING"].fillna("Y").eq("N") | base["CAT6_LIST"].fillna("Y").eq("N"))
    base["FNL_LIST"] = np.where(upcoming, "Y", np.where(base["BIG_SIZE_LIST"].eq("N"), "N",
                                                         np.where(any_n, "N", "Y")))
    base = base.drop(columns=hold_cols + ["ST_SKU_LIST"])

    # ----- T_MAIN: V_ALLOCATION figures, article grid, last-week sales -----
    ar = alloc_raw.rename(columns={"BARCODE": "ICODE"}).copy()
    qty = ["STK_Q", "INTR_Q", "PRD_Q", "TO_Q", "TD_TO_Q", "TTL_STK_Q", "LM_SL_Q", "MTD_SL_Q"]
    for c in qty:
        ar[c] = pd.to_numeric(ar[c], errors="coerce") if c in ar.columns else np.nan
    ar = ar[["STORE_NAME", "ICODE"] + [c for c in qty if c in ar.columns]].drop_duplicates(subset=["STORE_NAME", "ICODE"])
    base = base.merge(ar, on=["STORE_NAME", "ICODE"], how="left")
    for c in qty:
        base[c] = base[c].fillna(0) if c in base.columns else 0.0

    ag = article_grid.rename(columns={"GRADE": "STORE_GRADE"})[["STORE_GRADE", "ARTICLE_NAME", "DISPLAY_TYPE", "MAX_VALUE"]].copy()
    ag["MAX_VALUE"] = pd.to_numeric(ag["MAX_VALUE"], errors="coerce")
    ag = ag.drop_duplicates(subset=["STORE_GRADE", "ARTICLE_NAME", "DISPLAY_TYPE"])
    base = base.merge(ag, on=["STORE_GRADE", "ARTICLE_NAME", "DISPLAY_TYPE"], how="left")
    g = base["MAX_VALUE"].fillna(default_grid)
    base["ART_GRID"] = g

    lw = last_wk_sl.rename(columns={"BARCODE": "ICODE", "MAX_SLQ": "LAST_WK_SL"})[["STORE_NAME", "ICODE", "LAST_WK_SL"]].copy()
    lw["LAST_WK_SL"] = pd.to_numeric(lw["LAST_WK_SL"], errors="coerce")
    base = base.merge(lw.drop_duplicates(subset=["STORE_NAME", "ICODE"]), on=["STORE_NAME", "ICODE"], how="left")
    base["LAST_WK_SL"] = base["LAST_WK_SL"].fillna(0)

    desc6 = base["DESC6"].astype(str).str.upper()
    attr = base["ATTRIBUTE1"]
    attr_u = attr.astype(str).str.upper()
    grade = base["STORE_GRADE"].astype(str)
    not_winter = attr.notna() & ~attr_u.str.contains("WINTER", na=False)
    ap = grade.isin(["A+", "A"])
    apb = grade.isin(["A+", "A", "B+"])
    base["MAX_GRID"] = np.select(
        [desc6 == "READY", attr_u == "OCCASIONAL", attr_u == "REGULAR", ap & (attr_u == "SUMMER"),
         apb & not_winter, not_winter],
        [ready_grid, g, g * regular_mult, g, g + grid_bplus, g + grid_default], default=g)

    # ----- SL_PBS / PBS -----
    desc4 = pd.to_numeric(base["DESC4"], errors="coerce")
    cat4 = base["CAT4"].astype(str)
    section = base["SECTION"].astype(str).str.upper()
    lower = section.str.fullmatch("M.LOWER", na=False) | base["DEPARTMENT"].astype(str).isin(lower_depts)
    bucket = np.select(
        [cat4.isin(size_big), cat4.isin(size_small), desc6 == "READY", section.str.contains("INNER", na=False), lower],
        [big_days, small_days, desc4 * ready_mult, inner_days, lower_days], default=default_days)
    base["SL_PBS"] = _ora_round(base["LAST_WK_SL"] / 7 * sl_mult, 0)
    base["PBS"] = _ora_round(np.minimum(bucket, np.maximum(base["MAX_GRID"] * desc4, base["LAST_WK_SL"] / 7 * sl_mult)), 0)

    listed = base["FNL_LIST"] == "Y"
    base["REQ"] = np.where(listed, np.maximum(base["PBS"] - base["TTL_STK_Q"], 0), 0.0)
    base["EXCESS"] = np.where(listed, np.maximum(base["TTL_STK_Q"] - base["PBS"], 0), 0.0)

    out_cols = ["ICODE", "STORE_NAME", "FNL_LIST", "LIST", "IMV_LIST", "MC_LISTING", "CAT6_LIST", "BIG_SIZE_LIST",
                "GRC_Q", "TTL_STK_Q", "LAST_WK_SL", "ART_GRID", "MAX_GRID", "SL_PBS", "PBS", "REQ", "EXCESS",
                "PLNG_STORE_TAG"]
    return base[[c for c in out_cols if c in base.columns]]


def compute_barcode_req_auto(stock_raw, alloc_raw, last_wk_sl, sku_hold, item_hold, mc_hold,
                             cat6_hold, article_grid, store_master, spec, big_size=None):
    """Pick the barcode engine by barcode_rules.view_version ("v3" = V_BARCODE_REQ_APPS_GRC_V3,
    default; "v2" = the older warehouse-stock V2 replica)."""
    if str(spec.get("view_version", "v3")).lower() == "v2" or big_size is None:
        return compute_barcode_req(stock_raw, alloc_raw, last_wk_sl, sku_hold, item_hold, mc_hold,
                                   cat6_hold, article_grid, store_master, spec)
    return compute_barcode_req_v3(stock_raw, alloc_raw, last_wk_sl, sku_hold, item_hold, mc_hold,
                                  cat6_hold, article_grid, big_size, store_master, spec)


# ---------------- Step: base article PBS (V_ART_REQ_APPS) for SPARKY ----------------
# Python replication of CK_A2166.V_ART_REQ_APPS (the sales-independent base view that
# V_SPARKY_PBS_REQ_NEW reads ART_PBS_Q = MAX(FNL_PBS) from). Differences from the
# older replica above, all from the view text:
#   * ACHV_PER is the real v_sl_tgt_art.ACHV_PER; in PBS_ACHV the view reads the
#     JOINED column (NULL on a target miss -> PROJ_1 contributes 0);
#   * high-fill clamp floor 0.8 (was 0.7), SL_7D_Q = GREATEST(NVL(WK1..WK3,0)),
#     no KDP exception;
#   * T_PEAK_SUMMER is a true lexicographic MAX(attribute) per department;
#   * FNL_PBS = GREATEST(NVL(PBS,0), NVL(PBS_ACHV,0)); winter attribute in the
#     listed stores also floors at SL_7D_Q*7/MIN_WK_STR (NULL MIN_WK_STR -> NULL).
@_blank_nan_inputs
def compute_art_req_base(alloc, wk_str, peak_summer, sl_tgt, last_4wk_sl, v3_surge,
                         store_master, spec: dict) -> pd.DataFrame:
    floor_hi     = float(spec.get("art_floor_high_fill", 0.8))
    floor_def    = float(spec.get("art_floor_default", 1.0))
    cap_a        = float(spec.get("art_cap_a_grade", 1.25))
    cap_other    = float(spec.get("art_cap_other", 1.50))
    thresh       = float(spec.get("art_pbs_fill_threshold", 0.85))
    nso_months   = int(spec.get("nso_months", 2))
    bucket_days  = int(spec.get("art_bucket_days", 30))
    surge_dflt   = float(spec.get("art_default_v3_surge", 1))
    win_stores   = [str(x).upper() for x in spec.get("art_winter_stores", ["ANG", "SPN", "KDC", "BDG"])]
    key = ["STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE", "ARTICLE_NAME"]

    a = alloc.copy()
    a = a[a.get("DIVISION", pd.Series("", index=a.index)).astype(str).str.upper().isin(["MENS", "LADIES", "KIDS"])]
    a = a.rename(columns={"SHRTNAME": "STORE_NAME", "DISPLAYTPE": "DISPLAY_TYPE"})
    a = a.drop(columns=[c for c in ("ATTRIBUTE1",) if c in a.columns])
    sm_cols = [c for c in ("STORE_NAME", "OPENING_DATE", "STORE_GRADE", "DISTRICT") if c in store_master.columns]
    base = a.merge(store_master[sm_cols].drop_duplicates(subset=["STORE_NAME"]), on="STORE_NAME", how="left")
    for c in ("PROJ_1", "PROJ_2", "PROJ_3", "PROJ_4", "PROJ_5", "PROJ_6", "MC_STR", "PBS", "ADJ_TTL_STK_Q"):
        base[c] = pd.to_numeric(base[c], errors="coerce") if c in base.columns else np.nan

    # T_PEAK_SUMMER -> F.ATTRIBUTE1 (NULL when the department is absent)
    ps = peak_summer[["DEPARTMENT", "ATTRIBUTE1"]].dropna(subset=["ATTRIBUTE1"]).copy()
    ps["ATTRIBUTE1"] = np.where(ps["ATTRIBUTE1"].astype(str) == "PEAK_SUMMER", "PEAK_SUMMER", ps["ATTRIBUTE1"].astype(str))
    ps = ps.groupby("DEPARTMENT", as_index=False)["ATTRIBUTE1"].max()
    base = base.merge(ps, on="DEPARTMENT", how="left")

    vs = v3_surge[[c for c in key[:3] + ["V3_SURGE"] if c in v3_surge.columns]].copy()
    vs["V3_SURGE"] = pd.to_numeric(vs["V3_SURGE"], errors="coerce")
    base = base.merge(vs.drop_duplicates(subset=key[:3]), on=key[:3], how="left")
    surge = base["V3_SURGE"].fillna(surge_dflt)

    tg = sl_tgt[[c for c in key + ["ACHV_PER"] if c in sl_tgt.columns]].copy()
    tg["ACHV_PER"] = pd.to_numeric(tg["ACHV_PER"], errors="coerce") if "ACHV_PER" in tg.columns else np.nan
    base = base.merge(tg.drop_duplicates(subset=key), on=key, how="left")
    achv = base["ACHV_PER"]                                   # NaN on a target miss

    wk = last_4wk_sl[[c for c in key + ["WK1", "WK2", "WK3"] if c in last_4wk_sl.columns]].copy()
    for c in ("WK1", "WK2", "WK3"):
        wk[c] = pd.to_numeric(wk[c], errors="coerce").fillna(0) if c in wk.columns else 0.0
    wk = wk.drop_duplicates(subset=key)
    base = base.merge(wk, on=key, how="left")
    base["SL_7D_Q"] = base[["WK1", "WK2", "WK3"]].fillna(0).max(axis=1)

    ws = wk_str[["ATTRIBUTE1", "ZONE", "STORE_GRADE", "MIN_WK_STR"]].copy()
    ws["MIN_WK_STR"] = pd.to_numeric(ws["MIN_WK_STR"], errors="coerce")
    ws = ws.drop_duplicates(subset=["ATTRIBUTE1", "ZONE", "STORE_GRADE"])
    left = base.rename(columns={"DISTRICT": "ZONE"}).merge(ws, on=["ATTRIBUTE1", "ZONE", "STORE_GRADE"], how="left")
    base["MIN_WK_STR"] = left["MIN_WK_STR"].values

    pbs_raw = base["PBS"]
    with np.errstate(divide="ignore", invalid="ignore"):
        fill_raw = pd.Series(np.where(pbs_raw == 0, 0.0, base["ADJ_TTL_STK_Q"] / pbs_raw), index=base.index).fillna(0)
    base["PBS"] = pbs_raw.clip(lower=0)

    open_date = pd.to_datetime(base["OPENING_DATE"], errors="coerce") if "OPENING_DATE" in base.columns \
        else pd.Series(pd.NaT, index=base.index)
    null_open = open_date.isna() | (open_date == pd.Timestamp("2000-01-01"))
    nso_cut = pd.Timestamp.now().normalize().replace(day=1) - pd.DateOffset(months=nso_months)
    a_grade = base["STORE_GRADE"].astype(str).str.strip().str.upper().isin(["A", "A+"])
    cap1 = np.where((open_date >= nso_cut) | a_grade, cap_a, cap_other)
    cap2 = np.where(a_grade, cap_a, cap_other)
    hi = np.minimum(np.maximum(achv, floor_hi), cap1)
    lo = np.minimum(np.maximum(achv, floor_def), cap2)
    mult = np.where(null_open, 1.0, np.where(fill_raw > thresh, hi, lo))      # NaN on a target miss

    mc_str = base["MC_STR"]
    def w(off): return np.minimum(np.maximum(mc_str - off, 0), bucket_days)
    p1 = (base["PROJ_1"] * surge).fillna(0)
    term1 = pd.Series(p1 * mult, index=base.index).fillna(0) * w(0)
    tot = term1
    for i in range(2, 7):
        tot = tot + (base[f"PROJ_{i}"] * surge).fillna(0) * w((i - 1) * bucket_days)
    base["PBS_ACHV"] = _ora_round(tot / bucket_days, 0)

    pa = base["PBS_ACHV"].fillna(0)
    plain = np.maximum(base["PBS"].fillna(0), pa)
    with np.errstate(divide="ignore", invalid="ignore"):
        rate = np.where(base["SL_7D_Q"] > 0, base["SL_7D_Q"] * 7 / base["MIN_WK_STR"], 0.0)
    rate = np.where(base["SL_7D_Q"] > 0, np.where(base["MIN_WK_STR"].isna(), np.nan, rate), 0.0)
    winter = base["ATTRIBUTE1"].astype(str).str.upper().str.contains("WINTER", na=False) & base["ATTRIBUTE1"].notna() \
        & base["STORE_NAME"].astype(str).str.upper().isin(win_stores)
    base["FNL_PBS"] = np.where(winter, np.maximum(plain, rate), plain)
    base["REQ"] = np.maximum(base["FNL_PBS"] - base["ADJ_TTL_STK_Q"], 0)
    return base[[c for c in key + ["ATTRIBUTE1", "PBS", "PBS_ACHV", "SL_7D_Q", "MIN_WK_STR", "FNL_PBS", "REQ"]
                 if c in base.columns]]


# ---------------- Step: SPARKY_REQ rules engine, view version 2 ----------------
# Python replication of CK_A2166.V_SPARKY_PBS_REQ_NEW:
#   store x sparky-item universe -> ART_PBS_Q (MAX FNL_PBS of V_ART_REQ_APPS) x total
#   size share x sparky share (from SELF or REF store) - sparky stock.
@_blank_nan_inputs
def compute_sparky_req_v2(art_pbs: pd.DataFrame, store_master: pd.DataFrame, item_base: pd.DataFrame,
                          ytd: pd.DataFrame, stock: pd.DataFrame, spec: dict) -> pd.DataFrame:
    """art_pbs   : compute_art_req_base output (needs STORE_NAME, DEPARTMENT, DISPLAY_TYPE, ARTICLE_NAME, FNL_PBS)
    item_base : sparky_item_base (INVITEM_UDFSTRING06, DEPARTMENT, ARTICLE_NAME, CAT4)
    ytd       : sparky_ytd (STORE_NAME, DEPARTMENT, INVITEM_UDFSTRING06, ARTICLE_NAME, CAT4,
                SPARKY_YTD_SL_Q, TOTAL_YTD_SL_Q)
    stock     : sparky_stock_v2 (STORE_NAME, DEPARTMENT, INVITEM_UDFSTRING06, ARTICLE_NAME, CAT4,
                ADJ_TTL_Q, TTL_Q, MTD_SL_Q, LM_SL_Q)"""
    self_from = pd.Timestamp(spec.get("self_open_from", "2011-01-01"))
    self_months = int(spec.get("self_open_months_ago", 2))
    gkey = ["STORE_NAME", "DEPARTMENT", "INVITEM_UDFSTRING06", "ARTICLE_NAME"]

    # ----- STORE (one row per store: earliest OPENING_DATE, NULLs last) -----
    sm = store_master[store_master["STORE_STATUS"].astype(str).str.upper().isin(["ACTIVE", "UPCOMING_STORE"])].copy()
    sm["OPENING_DATE"] = pd.to_datetime(sm["OPENING_DATE"], errors="coerce")
    sm = sm.sort_values(["STORE_NAME", "OPENING_DATE"], na_position="last").drop_duplicates(subset=["STORE_NAME"])
    sm = sm[["STORE_NAME", "OPENING_DATE", "REF_STORE"]].copy()
    cutoff = pd.Timestamp.now() - pd.DateOffset(months=self_months)
    is_self = (sm["OPENING_DATE"] >= self_from) & (sm["OPENING_DATE"] <= cutoff)
    sm["PBS_SOURCE"] = np.where(is_self, "SELF", "REF_STORE")
    sm["CONTRI_STORE"] = np.where(sm["PBS_SOURCE"] == "REF_STORE",
                                  sm["REF_STORE"].where(sm["REF_STORE"].notna(), sm["STORE_NAME"]), sm["STORE_NAME"])

    ib = item_base[["INVITEM_UDFSTRING06", "DEPARTMENT", "ARTICLE_NAME", "CAT4"]].drop_duplicates()
    sm["_k"] = 1
    ib = ib.assign(_k=1)
    base = sm.merge(ib, on="_k").drop(columns=["_k"])

    # ----- ART_PBS -----
    ap = art_pbs.rename(columns={"DISPLAY_TYPE": "INVITEM_UDFSTRING06"})[gkey + ["FNL_PBS"]]
    ap = ap.groupby(gkey, as_index=False)["FNL_PBS"].max().rename(columns={"FNL_PBS": "ART_PBS_Q"})
    base = base.merge(ap, on=gkey, how="left")

    # ----- CONTRI (sum -> window shares per store/dept/display/article) -----
    cq = ytd.copy()
    for c in ("SPARKY_YTD_SL_Q", "TOTAL_YTD_SL_Q"):
        cq[c] = pd.to_numeric(cq[c], errors="coerce")
    cq = cq.groupby(gkey + ["CAT4"], as_index=False, dropna=False)[["SPARKY_YTD_SL_Q", "TOTAL_YTD_SL_Q"]].sum()
    tot_sum = cq.groupby(gkey, dropna=False)["TOTAL_YTD_SL_Q"].transform("sum")
    spk_sum = cq.groupby(gkey, dropna=False)["SPARKY_YTD_SL_Q"].transform("sum")
    with np.errstate(divide="ignore", invalid="ignore"):
        cq["TOTAL_SZ_CONTRI"] = (cq["TOTAL_YTD_SL_Q"] / tot_sum.where(tot_sum != 0)).fillna(0)
        cq["SPARKY_SZ_CONTRI"] = (cq["SPARKY_YTD_SL_Q"] / spk_sum.where(spk_sum != 0)).fillna(0)
    cq = cq.rename(columns={"STORE_NAME": "CONTRI_STORE"})[["CONTRI_STORE", "DEPARTMENT", "INVITEM_UDFSTRING06",
                                                           "ARTICLE_NAME", "CAT4", "TOTAL_SZ_CONTRI", "SPARKY_SZ_CONTRI"]]
    base = base.merge(cq, on=["CONTRI_STORE", "DEPARTMENT", "INVITEM_UDFSTRING06", "ARTICLE_NAME", "CAT4"], how="left")

    # ----- stock -----
    sk = stock.copy()
    for c in ("ADJ_TTL_Q", "TTL_Q", "MTD_SL_Q", "LM_SL_Q"):
        sk[c] = pd.to_numeric(sk[c], errors="coerce")
    base = base.merge(sk, on=gkey + ["CAT4"], how="left")

    base["TOTAL_SZ_CONTRI_R"] = _ora_round(base["TOTAL_SZ_CONTRI"], 5)
    base["SIZE_PBS"] = _ora_round(base["ART_PBS_Q"] * base["TOTAL_SZ_CONTRI"], 0)
    base["SPARKY_SZ_CONTRI_R"] = _ora_round(base["SPARKY_SZ_CONTRI"], 5)
    spk_pbs = _ora_round(base["ART_PBS_Q"] * base["TOTAL_SZ_CONTRI"] * base["SPARKY_SZ_CONTRI"], 0)
    base["SPARKY_SZ_PBS"] = spk_pbs
    base["SPARKY_TTL_Q"] = base["ADJ_TTL_Q"].fillna(0)
    base["SPARKY_REQ"] = np.maximum(spk_pbs - base["SPARKY_TTL_Q"], 0)          # NaN when PBS or contri is NULL
    base = base.drop(columns=["TOTAL_SZ_CONTRI", "SPARKY_SZ_CONTRI", "ADJ_TTL_Q", "_k"], errors="ignore")
    base = base.rename(columns={"TOTAL_SZ_CONTRI_R": "TOTAL_SZ_CONTRI", "SPARKY_SZ_CONTRI_R": "SPARKY_SZ_CONTRI",
                                "INVITEM_UDFSTRING06": "DISPLAY_TYPE"})
    cols = ["STORE_NAME", "OPENING_DATE", "REF_STORE", "PBS_SOURCE", "CONTRI_STORE", "DISPLAY_TYPE", "DEPARTMENT",
            "ARTICLE_NAME", "CAT4", "ART_PBS_Q", "TOTAL_SZ_CONTRI", "SIZE_PBS", "SPARKY_SZ_CONTRI",
            "SPARKY_SZ_PBS", "SPARKY_TTL_Q", "SPARKY_REQ", "TTL_Q", "MTD_SL_Q", "LM_SL_Q"]
    return base[[c for c in cols if c in base.columns]]
