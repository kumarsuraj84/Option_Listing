"""Number-journey engine — powers the Results grid + the click-to-trace popup.

Two jobs:
  1. Discover the final-output files (Module 6 `final_*` / Module 7 `sorted_*`),
     read one, and hand the frontend a paginated slice of rows.
  2. For a single output row + a clicked column, reconstruct that value's
     complete module-by-module trail (M1 raw fetch → M2 grid → M3 system
     filters → M4 manual → M5 requirement joins → M6 ELIGIBLE_QTY formula)
     purely from the row's own columns + the live pipeline_config.json.

Every journey — whether the clicked column is ELIGIBLE_QTY, a requirement
like SZ_REQ, a filter flag, an enrichment or an identity column — walks the
same chronological chain so the user sees the complete picture in one scroll.
"""
from __future__ import annotations
from pathlib import Path
import re

import pandas as pd

import config

M6_DIR = config.OUTPUT_DIR / "module6"
M7_DIR = config.OUTPUT_DIR / "module7"
M1_DIR = config.OUTPUT_DIR / "module1"

# in-memory cache of a loaded results file, keyed by (path, mtime_ns)
_CACHE: dict[tuple[str, int], pd.DataFrame] = {}
# in-memory cache of raw module1 CSVs, keyed by (path, mtime_ns)
_RAW_CACHE: dict[tuple[str, int], pd.DataFrame] = {}


def _load_raw(name: str) -> pd.DataFrame | None:
    """Load output/module1/<name>, cached by file mtime. None if missing."""
    p = M1_DIR / name
    if not p.exists():
        return None
    key = (str(p), p.stat().st_mtime_ns)
    if key in _RAW_CACHE:
        return _RAW_CACHE[key]
    try:
        df = pd.read_csv(p, dtype=str, keep_default_na=False)
    except Exception:
        return None
    if len(_RAW_CACHE) > 24:
        _RAW_CACHE.clear()
    _RAW_CACHE[key] = df
    return df


def _match_one(df: pd.DataFrame | None, cols_vals: list[tuple[str, str]]) -> dict | None:
    """First row of df where every (col, value) matches as a string. None if
    df is None/empty, a required column is missing, or nothing matches."""
    if df is None or df.empty:
        return None
    import pandas as _pd
    mask = _pd.Series(True, index=df.index)
    for c, v in cols_vals:
        if c not in df.columns:
            return None
        mask &= (df[c].astype(str).str.strip() == str(v))
    hit = df[mask]
    return hit.iloc[0].to_dict() if len(hit) else None


def _f(x, default: float = 0.0) -> float:
    try:
        return float(str(x).strip())
    except (TypeError, ValueError):
        return default


def _fmt(x, nd: int = 2) -> str:
    """Nice display formatter: ints as 'N', floats with up to nd decimals."""
    try:
        n = float(x)
    except (TypeError, ValueError):
        return str(x) if x not in (None, "") else "—"
    if n == int(n):
        return f"{int(n):,}"
    return f"{n:,.{nd}f}".rstrip("0").rstrip(".")


# ================================================================ file listing
def _row_count(p: Path) -> int | None:
    """Cheap row count (excludes header) — None if it can't be determined."""
    try:
        if p.suffix.lower() == ".csv":
            with p.open("r", encoding="utf-8", errors="ignore") as fh:
                n = sum(1 for _ in fh)
            return max(0, n - 1)
        from openpyxl import load_workbook
        wb = load_workbook(p, read_only=True)
        try:
            ws = wb.active
            return max(0, (ws.max_row or 1) - 1)
        finally:
            wb.close()
    except Exception:
        return None


def list_result_files() -> list[dict]:
    """Every final/sorted output, newest first, each with a stable id."""
    out: list[dict] = []
    specs = [
        (M7_DIR, "sorted_*.xlsx", "Sorted (Module 7)"),
        (M7_DIR, "sorted_*.csv",  "Sorted (Module 7)"),
        (M6_DIR, "final_*.xlsx",  "Final (Module 6)"),
        (M6_DIR, "final_*.csv",   "Final (Module 6)"),
    ]
    for d, pattern, kind in specs:
        if not d.exists():
            continue
        for p in d.glob(pattern):
            out.append({
                "id": f"{d.name}/{p.name}",
                "name": p.name,
                "kind": kind,
                "mtime": p.stat().st_mtime,
                "path": p,
            })
    out.sort(key=lambda r: r["mtime"], reverse=True)
    from . import req_archive
    for r in out:
        r["rows"] = _row_count(r["path"])
        r["archived"] = req_archive.has_manifest(r["name"])
        r.pop("path", None)
    return out


def _resolve(file_id: str) -> Path | None:
    if not file_id or "/" not in file_id:
        return None
    dirname, name = file_id.split("/", 1)
    if dirname not in ("module6", "module7") or "/" in name or "\\" in name or ".." in name:
        return None
    p = (config.OUTPUT_DIR / dirname / name)
    if not p.exists():
        return None
    if not (p.name.startswith("final_") or p.name.startswith("sorted_")):
        return None
    return p


def load_results(file_id: str) -> pd.DataFrame:
    p = _resolve(file_id)
    if p is None:
        raise FileNotFoundError(f"unknown results file: {file_id}")
    key = (str(p), p.stat().st_mtime_ns)
    if key in _CACHE:
        return _CACHE[key]
    if p.suffix.lower() == ".csv":
        df = pd.read_csv(p, dtype=str, keep_default_na=False)
    else:
        df = pd.read_excel(p, sheet_name=0, dtype=str, engine="openpyxl").fillna("")
    df = df.astype(str)
    while len(_CACHE) >= 3:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[key] = df
    return df


def results_page(file_id: str, offset: int = 0, limit: int = 50, q: str = "") -> dict:
    df = load_results(file_id)
    total_all = len(df)
    if q:
        ql = q.strip().lower()
        search_cols = [c for c in ("BARCODE", "STORE_NAME", "ARTICLE_NAME") if c in df.columns]
        if search_cols:
            mask = False
            for c in search_cols:
                mask = mask | df[c].str.lower().str.contains(ql, regex=False, na=False)
            view = df[mask]
        else:
            view = df[df.apply(lambda r: ql in " ".join(r.values).lower(), axis=1)]
    else:
        view = df
    total = len(view)
    page = view.iloc[offset:offset + limit]
    return {
        "columns": list(df.columns),
        "rows": page.to_dict(orient="records"),
        "total": total,
        "total_all": total_all,
        "offset": offset,
        "limit": limit,
    }


# ======================================================= column-type dictionaries
# Map output column → requirement config key.
REQ_OUT = {
    "BAR_REQ": "barcode_req", "MC_REQ": "mc_req", "ARTICLE_REQ": "article_req",
    "MRP_REQ": "mrp_req", "OPTION_REQ": "option_req", "SPARKY_REQ": "sparky_req",
    "SZ_REQ": "size_req", "TABLE_REQ": "table_req",
}
# Per requirement — (rules_engine_cfg_key, replaced_oracle_view, python_fn).
REQ_ENGINE = {
    "barcode_req": ("barcode_rules", "V_BARCODE_REQ_APPS_GRC_V3", "compute_barcode_req_v3"),
    "mc_req":      ("mc_rules",      "V_MC_REQ_APPS",             "compute_mc_req_v2"),
    "article_req": ("art_rules",     "V_ART_REQ_APPS_2",          "compute_art_req_v2"),
    "mrp_req":     ("mrp_rules",     "V_MRP_REQ_APPS_2",          "compute_mrp_req_v2"),
    "option_req":  ("option_rules",  "V_OPTION_REQ_APPS",         "compute_option_req"),
    "sparky_req":  ("sparky_rules",  "V_SPARKY_PBS_REQ_NEW",      "compute_sparky_req_v2"),
    "size_req":    ("sz_rules",      "V_SZ_REQ_APPS",             "compute_sz_req"),
    "table_req":   (None, None, None),
}
# Raw input CSVs each engine reads from output/module1/ when it is active.
REQ_RAW_INPUTS = {
    "barcode_req": ["barcode_stock_raw.csv", "barcode_alloc_raw.csv",
                    "barcode_last_wk_sl.csv", "barcode_sku_hold.csv",
                    "block_filter.csv", "mc_listing_filter.csv",
                    "cat6_filter.csv", "article_grid.csv", "store_master.csv"],
    "mc_req":      ["mc_alloc_raw.csv", "mc_wk_str.csv", "mc_peak_summer.csv",
                    "mc_sl_tgt.csv", "mc_last_4wk_sl.csv", "mc_mdq.csv",
                    "mc_v3_surge.csv", "store_master.csv"],
    "option_req":  ["option_alloc_level.csv", "option_ppo_raw.csv",
                    "option_grc_raw.csv", "option_item_mv.csv",
                    "option_mc_str.csv", "option_ly_sales.csv",
                    "option_alloc_all.csv", "store_master.csv"],
    "article_req": ["art_alloc_raw.csv", "art_wk_str.csv",
                    "art_peak_summer.csv", "art_sl_tgt.csv",
                    "art_last_4wk_sl.csv", "art_v3_surge.csv",
                    "store_master.csv"],
    "mrp_req":     ["mrp_alloc_raw.csv", "mrp_sl_tgt.csv",
                    "mrp_last_4wk_sl.csv", "store_master.csv"],
    "sparky_req":  ["sparky_sales_raw.csv", "sparky_stock.csv",
                    "sparky_item_mv.csv", "store_master.csv"],
    "size_req":    ["sz_alloc_summary.csv", "sz_store_base.csv",
                    "sz_size_grid.csv", "article_req.csv (dependency)"],
    "table_req":   ["table_req.csv (CSV-only — no Oracle view exists yet)"],
}
FILTER_OUT = {"CAT6_LIST": "cat6", "MC_LISTING": "mc_listing", "CLR_LIST_TAG": "clr_concept"}
LIFECYCLE_COLS = {"PERIOD", "OPTION_LEVEL", "LIFE_CYCLE"}
ARTICLE_GRID_COLS = {"MIN_VALUE", "MAX_VALUE"}
STORE_COLS = {"SITE_CODE", "STORE_NAME", "CLUSTER_TYPE", "STATE", "CITY_NAME",
              "DISTRICT", "STORE_GRADE", "FESTIVAL_GROUPING", "REGION_TYPE", "REF_STORE"}
ITEM_COLS = {"ATTRIBUTE1", "DIVISION", "SECTION", "DEPARTMENT", "DISPLAY_TYPE",
             "ARTICLE_NAME", "MRP", "CAT1", "CAT2", "CAT3", "CAT4", "CAT5", "CAT6",
             "DESC1", "DESC2", "DESC3", "DESC4", "DESC5", "DESC6", "COLOR",
             "CONCEPT_NEW", "SZ_GRP", "SEASON", "TABLE_NO", "ICODE"}


# =================================================================== helpers ===
def _v(row: dict, col: str) -> str:
    val = row.get(col, "")
    return "" if val is None else str(val).strip()


def _is_blank(val: str) -> bool:
    return val == "" or val.upper() in ("NAN", "NONE")


def _clause_matches(row: dict, clause: dict) -> bool:
    """Single-row mirror of steps._clause_mask (uppercase compare)."""
    col = clause.get("col")
    op = (clause.get("op") or "eq").lower()
    if not col or col not in row:
        return False
    s = _v(row, col).upper()
    if op == "eq":
        return s == str(clause.get("value", "")).upper()
    if op == "in":
        return s in {str(v).upper() for v in (clause.get("values") or [])}
    if op == "like":
        pat = str(clause.get("value", "")).upper()
        rx = "^" + pat.replace("%", ".*").replace("_", ".") + "$"
        try:
            return re.match(rx, s) is not None
        except re.error:
            return False
    if op == "nonblank":
        return s not in ("", "NAN", "NONE")
    return False


def _clause_text(clause: dict) -> str:
    col = clause.get("col", "?")
    op = (clause.get("op") or "eq").lower()
    if op == "eq":
        return f"{col} = '{clause.get('value', '')}'"
    if op == "in":
        vals = clause.get("values") or []
        show = ", ".join(str(v) for v in vals[:6]) + (" …" if len(vals) > 6 else "")
        return f"{col} in [{show}]"
    if op == "like":
        return f"{col} like '{clause.get('value', '')}'"
    if op == "nonblank":
        return f"{col} is not blank"
    return col


def _rule_params(rules_cfg: dict) -> list[dict]:
    """Tunable scalar params of a rules engine (skip structural keys)."""
    skip = {"enabled", "label", "rules", "match", "priority_rules"}
    out = []
    for k, v in (rules_cfg or {}).items():
        if k in skip:
            continue
        if isinstance(v, (str, int, float, bool)):
            out.append({"name": k, "value": v})
    return out


def _num(val: str):
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _identity_chips(row: dict) -> list[dict]:
    idcols = [c for c in ("BARCODE", "ARTICLE_NAME", "DEPARTMENT", "DISPLAY_TYPE",
                          "MRP", "STORE_NAME") if c in row]
    return [{"label": c, "value": _v(row, c)} for c in idcols]


def _third_req_for_row(row: dict, cfg: dict) -> tuple[str, str, dict | None]:
    """Pick the 'third value' REQ for this row from eligible_qty.priority_rules."""
    eq = cfg.get("eligible_qty", {})
    default_req = eq.get("default_req") or ""
    for rule in eq.get("priority_rules") or []:
        when = rule.get("when", {})
        if _clause_matches(row, when):
            return rule.get("req_col", ""), rule.get("label", rule.get("req_col", "")), when
    return default_req, "default", None


def _contributing_reqs(row: dict, cfg: dict) -> list[str]:
    eq = cfg.get("eligible_qty", {})
    fixed = list(eq.get("fixed_reqs") or [])
    third, _, _ = _third_req_for_row(row, cfg)
    return list(dict.fromkeys(fixed + ([third] if third else []) + _extra_reqs_for_row(row, cfg)))


def _extra_reqs_for_row(row: dict, cfg: dict) -> list[str]:
    """REQ columns added to the min() by eligible_qty.extra_rules for this row."""
    out: list[str] = []
    for rule in cfg.get("eligible_qty", {}).get("extra_rules") or []:
        if _clause_matches(row, rule.get("when", {})):
            out += list(rule.get("add_reqs") or [])
    return out


# =============================================================== stage builders
# Each produces one dict in the shape the frontend's stageHtml expects.

def _stage_m1_req_source(req_col: str, cfg: dict, row: dict) -> dict:
    """M1 source — SOURCE OF <req>."""
    key = REQ_OUT.get(req_col) or ("mc_req" if req_col == "FILL_RATE" else None)
    val = _v(row, req_col) or "—"
    rules_key, view, fn = REQ_ENGINE.get(key, (None, None, None))
    engine_on = bool(cfg.get(rules_key, {}).get("enabled", False)) if rules_key else False
    params = _rule_params(cfg.get(rules_key, {})) if rules_key else []
    rule_count = len(cfg.get(rules_key, {}).get("rules", []) or []) if rules_key else 0
    if rule_count:
        params = [{"name": "rules", "value": f"{rule_count}"}] + params
    raw = REQ_RAW_INPUTS.get(key) or []
    raw_summary = ", ".join(x for x in raw[:4]) + (f"  (+{len(raw)-4} more)" if len(raw) > 4 else "")

    calc = []
    if engine_on and rules_key:
        calc.append({"label": "Source", "note": f"Python engine steps.{fn}()",
                     "value": rules_key})
        calc.append({"label": "Replaces", "value": view or "—"})
    elif view:
        calc.append({"label": "Source", "note": "Oracle view (fetched directly)",
                     "value": view})
        calc.append({"label": "Engine", "note": "disabled — enable to recompute in Python",
                     "value": rules_key or "—"})
    else:
        calc.append({"label": "Source", "note": "CSV only — no Oracle view", "value": "—"})
    if raw_summary:
        calc.append({"label": "Reads", "value": raw_summary})
    calc.append({"label": f"{req_col} on this row", "value": val, "highlight": True})

    return {
        "eyebrow": f"source of {req_col}",
        "title": f"{req_col} value fetched",
        "calc": calc, "params": params, "engine": rules_key,
        "sql": "" if (engine_on and rules_key) else cfg.get("queries", {}).get(key or "", ""),
    }


def _stage_m2_grid(row: dict, cfg: dict) -> dict:
    """M2 — grid row + enrichments as calc rows."""
    calc = [
        {"label": "Grid row", "note": "BARCODE × active STORE",
         "value": f"{_v(row,'BARCODE')} × {_v(row,'STORE_NAME')}"}
    ]
    ao = cfg.get("enrichments", {}).get("allocation_option", {})
    src = ao.get("source_col", "OPTION_LEVEL")
    if "ALLOCATION_OPTION" in row:
        calc.append({"label": "ALLOCATION_OPTION",
                     "note": f"from {src}='{_v(row, src)}'",
                     "value": _v(row, "ALLOCATION_OPTION") or "—"})
    for col in ("PERIOD", "OPTION_LEVEL", "LIFE_CYCLE"):
        if col in row:
            calc.append({"label": col, "note": "from lifecycle table",
                         "value": _v(row, col) or "—"})
    if "MIN_VALUE" in row or "MAX_VALUE" in row:
        calc.append({"label": "MIN / MAX", "note": "from article grid",
                     "value": f"{_v(row,'MIN_VALUE') or '—'} / {_v(row,'MAX_VALUE') or '—'}"})
    return {
        "eyebrow": "grid built",
        "title": "Grid row + enrichments",
        "calc": calc,
    }


def _stage_m3_filters(row: dict, cfg: dict, highlight: str = "") -> dict:
    """M3 — one calc row per filter: name → value → pass/fail."""
    filters_cfg = cfg.get("filters", {})
    checks = []
    all_pass = True
    for fkey, out_col in FILTER_OUT.items():
        spec = filters_cfg.get(fkey, {})
        passvals = {v.upper() for v in (spec.get("pass_values") or [])} | {"SKIPPED"}
        val = _v(row, out_col)
        ok = val.upper() in passvals
        if not ok:
            all_pass = False
        checks.append({"col": out_col, "value": val, "ok": ok,
                       "hi": out_col == highlight})
    blk = _v(row, "BLOCKED")
    blk_ok = blk in ("N", "SKIPPED")
    if not blk_ok:
        all_pass = False
    checks.append({"col": "BLOCKED", "value": blk, "ok": blk_ok,
                   "hi": "BLOCKED" == highlight})
    manual_val = _v(row, "MANUAL_EXCLUDE")
    manual_ok = (manual_val == "N")
    if not manual_ok:
        all_pass = False
    checks.append({"col": "MANUAL_EXCLUDE", "value": manual_val, "ok": manual_ok,
                   "hi": "MANUAL_EXCLUDE" == highlight})
    return {
        "eyebrow": "filter check",
        "title": "Row passes all filters",
        "checks": checks,
        "outcome": {"text": f"PASS = {'Y → row kept' if all_pass else 'N → row would be dropped'}",
                    "highlight": all_pass},
    }


def _stage_m5_join(req_col: str, row: dict, cfg: dict) -> dict:
    """M5 — join lookup as calc rows."""
    key = REQ_OUT.get(req_col) or ("mc_req" if req_col == "FILL_RATE" else None)
    spec = cfg.get("requirements", {}).get(key, {}) if key else {}
    pairs = spec.get("match") or []
    keyvals = [{"col": m["grid_col"], "value": _v(row, m["grid_col"]),
                "ref": m["ref_col"]} for m in pairs]
    val = _v(row, req_col)
    matched = not _is_blank(val)
    req_source_col = spec.get("req_col", "REQ")
    extra_cols = spec.get("extra_cols") or []
    join_desc = ", ".join(m["grid_col"] for m in pairs) or "—"
    calc = [
        {"label": "Lookup table", "note": f"column {req_source_col}", "value": f"{key}.csv"},
        {"label": "Join keys", "note": "grid column → ref column", "value": join_desc},
    ]
    if extra_cols:
        calc.append({"label": "Also carried", "value": ", ".join(extra_cols)})
    calc.append({"label": "Lookup result",
                 "value": val if matched else "— (no match)",
                 "highlight": True})
    return {
        "eyebrow": f"join {req_col}",
        "title": f"{req_col} joined from {key}.csv",
        "calc": calc, "keyvals": keyvals,
    }


def _stage_m6_formula(row: dict, cfg: dict, highlight_req: str = "") -> dict:
    """M6 — the ELIGIBLE_QTY min() computed as calc rows, with every
    priority rule shown and the matched one highlighted."""
    eq = cfg.get("eligible_qty", {})
    fixed = list(eq.get("fixed_reqs") or [])
    default_req = eq.get("default_req") or ""
    third, rule_label, rule_when = _third_req_for_row(row, cfg)
    extra = _extra_reqs_for_row(row, cfg)
    cand = list(dict.fromkeys(fixed + ([third] if third else []) + extra))
    nums = {c: _num(_v(row, c)) for c in cand}
    final = _v(row, "ELIGIBLE_QTY") or "—"
    matched_rule = next((r for r in (eq.get("priority_rules") or [])
                        if _clause_matches(row, r.get("when", {}))), None)

    calc = []
    # Each contributing REQ as its own row with context note.
    for req in cand:
        if req in fixed:
            note = "fixed input"
        elif req in extra and req != third:
            note = "extra input · extra_rules matched"
        elif req == third:
            note = (f"third input · rule \"{rule_label}\" matched: {_clause_text(rule_when)}"
                    if rule_when is not None else "third input · default_req")
        else:
            note = ""
        calc.append({"label": req, "note": note, "value": _v(row, req) or "—"})
    # Final result as a highlighted chip.
    expr = ", ".join(_v(row, c) or "—" for c in cand)
    calc.append({"label": f"min( {expr} )", "value": final, "highlight": True})

    # Priority rules shown compactly as plain lines (so all 4 fit)
    rules_lines = []
    for i, rule in enumerate(eq.get("priority_rules") or [], start=1):
        rc = rule.get("req_col", "?")
        rlabel = rule.get("label", rc)
        mark = "   ← MATCHED" if rule is matched_rule else ""
        rules_lines.append(
            f"{i}. {rc}  when  {_clause_text(rule.get('when', {}))}  [{rlabel}]{mark}")
    rules_lines.append(f"fixed_reqs = [{', '.join(fixed)}]    default_req = {default_req}")

    outcome_text = f"ELIGIBLE_QTY = {final}"
    if any(v is None for v in nums.values()):
        outcome_text += "   (⚠ one input blank → left blank)"

    return {
        "eyebrow": "eligible qty formula",
        "title": "min( fixed_reqs, third_pick )",
        "calc": calc,
        "lines": rules_lines,
        "outcome": {"text": outcome_text, "highlight": True},
    }


# =============================================================== column traces
# Each returns (subtitle, stages[], related[]).

def _art_req_detailed_stages(row: dict, cfg: dict) -> list[dict]:
    """Enhanced ARTICLE_REQ trace. Reads the raw module1 CSVs this engine
    reads, locates the row for the clicked key, and replays compute_art_req's
    formula step by step so every intermediate (PBS_FILL, achv_multiplier,
    bucket weights, PBS_ACHV, SL_7D_Q, FNL_PBS, REQ, FILL_RATE, EXCESS) is
    shown with the actual numbers that produced this row's ARTICLE_REQ."""
    store = _v(row, "STORE_NAME")
    dept = _v(row, "DEPARTMENT")
    dt = _v(row, "DISPLAY_TYPE")
    article = _v(row, "ARTICLE_NAME")
    spec = cfg.get("art_rules", {}) or {}

    alloc = _load_raw("art_alloc_raw.csv")
    wk_str = _load_raw("art_wk_str.csv")
    peak = _load_raw("art_peak_summer.csv")
    sl_tgt = _load_raw("art_sl_tgt.csv")
    last4 = _load_raw("art_last_4wk_sl.csv")
    v3 = _load_raw("art_v3_surge.csv")
    sm = _load_raw("store_master.csv")

    alloc_row = _match_one(alloc, [("SHRTNAME", store), ("DEPARTMENT", dept),
                                   ("DISPLAYTPE", dt), ("ARTICLE_NAME", article)])
    sm_row = _match_one(sm, [("STORE_NAME", store)])
    attr = (alloc_row or {}).get("ATTRIBUTE1", "") or ""
    zone = (sm_row or {}).get("DISTRICT", "") or ""
    grade = (sm_row or {}).get("STORE_GRADE", "") or ""
    wk_row = _match_one(wk_str, [("ATTRIBUTE1", attr), ("ZONE", zone),
                                 ("STORE_GRADE", grade)])
    peak_row = _match_one(peak, [("DEPARTMENT", dept)])
    sl_row = _match_one(sl_tgt, [("STORE_NAME", store), ("DEPARTMENT", dept),
                                 ("DISPLAY_TYPE", dt), ("ARTICLE_NAME", article)])
    sl4_row = _match_one(last4, [("STORE_NAME", store), ("DEPARTMENT", dept),
                                 ("DISPLAY_TYPE", dt), ("ARTICLE_NAME", article)])
    v3_row = _match_one(v3, [("STORE_NAME", store), ("DEPARTMENT", dept),
                             ("DISPLAY_TYPE", dt)])

    # -------- stage: raw values pulled for this key --------
    pulled: list[dict] = [{
        "label": "Key (grain)",
        "value": f"STORE={store} · DEPT={dept} · DT={dt} · ARTICLE={article}",
    }]
    if alloc_row:
        for a, b in [("PROJ_1", "MC_STR"), ("PROJ_2", "PBS"),
                     ("PROJ_3", "ADJ_TTL_STK_Q"), ("PROJ_4", "TTL_STK_Q"),
                     ("PROJ_5", "LM_SL_Q"), ("PROJ_6", "MTD_SL_Q")]:
            pulled.append({
                "label": f"{a} / {b}", "note": "from art_alloc_raw",
                "value": f"{_fmt(alloc_row.get(a))}   /   {_fmt(alloc_row.get(b))}",
            })
    else:
        pulled.append({"label": "art_alloc_raw",
                       "value": "— no row for this key"})
    if wk_row:
        pulled.append({
            "label": "MIN_WK_STR / MAX_WK_STR",
            "note": f"art_wk_str · ATTR={attr}, ZONE={zone}, GRADE={grade}",
            "value": f"{_fmt(wk_row.get('MIN_WK_STR'))} / {_fmt(wk_row.get('MAX_WK_STR'))}",
        })
    else:
        pulled.append({
            "label": "MIN_WK_STR / MAX_WK_STR",
            "note": "no art_wk_str row → both default to 0",
            "value": "0 / 0",
        })
    if peak_row:
        pulled.append({
            "label": "ATTRIBUTE1 (peak override)",
            "note": "art_peak_summer — LEFT JOIN by DEPARTMENT",
            "value": peak_row.get("ATTRIBUTE1") or "—",
        })
    if sl_row:
        pulled.append({
            "label": "TGT_Q / SL_Q",
            "note": "art_sl_tgt (ACHV_PER hardcoded to 1.0 downstream)",
            "value": f"{_fmt(sl_row.get('TGT_Q'))} / {_fmt(sl_row.get('SL_Q'))}",
        })
    else:
        pulled.append({
            "label": "art_sl_tgt",
            "note": "no row → ACHV_PER = 1.0 (hardcoded in view anyway)",
            "value": "—",
        })
    if sl4_row:
        pulled.append({
            "label": "WK1 / WK2 / WK3",
            "note": "art_last_4wk_sl",
            "value": f"{_fmt(sl4_row.get('WK1'))} / {_fmt(sl4_row.get('WK2'))} / {_fmt(sl4_row.get('WK3'))}",
        })
    else:
        pulled.append({
            "label": "WK1 / WK2 / WK3",
            "note": "no art_last_4wk_sl row → all 0",
            "value": "0 / 0 / 0",
        })
    if v3_row:
        pulled.append({
            "label": "V3_SURGE", "note": "art_v3_surge",
            "value": _fmt(v3_row.get("V3_SURGE")),
        })
    else:
        pulled.append({
            "label": "V3_SURGE",
            "note": f"no row → default_v3_surge = {_fmt(spec.get('default_v3_surge', 1))}",
            "value": _fmt(spec.get("default_v3_surge", 1)),
        })
    if sm_row:
        pulled.append({
            "label": "OPENING_DATE / GRADE / DISTRICT",
            "note": "store_master",
            "value": f"{sm_row.get('OPENING_DATE') or '—'} · {grade or '—'} · {zone or '—'}",
        })

    values_stage = {
        "eyebrow": "m1 · values pulled for this key",
        "title": "Raw numbers this row's ARTICLE_REQ was built from",
        "calc": pulled,
    }

    # -------- stage: formula replayed step by step --------
    achv_floor_pbs_fill = _f(spec.get("achv_floor_pbs_fill", 0.7))
    achv_floor_default  = _f(spec.get("achv_floor_default", 1.0))
    achv_cap_a_grade    = _f(spec.get("achv_cap_a_grade", 1.25))
    achv_cap_other      = _f(spec.get("achv_cap_other", 1.50))
    pbs_fill_threshold  = _f(spec.get("pbs_fill_threshold", 0.85))
    nso_months          = int(_f(spec.get("nso_months", 2)))
    bucket_days         = int(_f(spec.get("bucket_days", 30))) or 30
    default_v3_surge    = _f(spec.get("default_v3_surge", 1))

    pbs    = _f((alloc_row or {}).get("PBS"))
    adj    = _f((alloc_row or {}).get("ADJ_TTL_STK_Q"))
    mc_str = _f((alloc_row or {}).get("MC_STR"))
    projs  = [_f((alloc_row or {}).get(f"PROJ_{i}")) for i in range(1, 7)]
    v3_val = _f((v3_row or {}).get("V3_SURGE"), default_v3_surge) if v3_row else default_v3_surge
    wk1 = _f((sl4_row or {}).get("WK1"))
    wk2 = _f((sl4_row or {}).get("WK2"))
    wk3 = _f((sl4_row or {}).get("WK3"))
    min_wk = _f((wk_row or {}).get("MIN_WK_STR"))
    max_wk = _f((wk_row or {}).get("MAX_WK_STR"))
    achv_per = 1.0  # hardcoded by the view

    pbs_fill = (adj / pbs) if pbs else 0.0
    high_fill = pbs_fill > pbs_fill_threshold

    is_a_grade = str(grade).strip().upper() in ("A", "A+")
    opening = str((sm_row or {}).get("OPENING_DATE") or "").strip()
    is_nso = False
    is_null_open = (not opening)
    try:
        import pandas as _pd
        od = _pd.to_datetime(opening, errors="coerce", dayfirst=True)
        if _pd.isna(od):
            is_null_open = True
        else:
            if od.year <= 2000:
                is_null_open = True
            today = _pd.Timestamp.now().normalize()
            cutoff = today.replace(day=1) - _pd.DateOffset(months=nso_months)
            is_nso = (od >= cutoff) and not is_null_open
    except Exception:
        pass

    cap = achv_cap_a_grade if (is_nso or is_a_grade) else achv_cap_other
    if is_null_open:
        achv_mult = 1.0
        branch = "null-open override → 1.0"
    elif high_fill:
        achv_mult = min(max(achv_per, achv_floor_pbs_fill), cap)
        branch = f"high-fill clamp: min( max({_fmt(achv_per)}, {_fmt(achv_floor_pbs_fill)}), {_fmt(cap)} )"
    else:
        other_cap = achv_cap_a_grade if is_a_grade else achv_cap_other
        achv_mult = min(max(achv_per, achv_floor_default), other_cap)
        branch = f"low-fill clamp: min( max({_fmt(achv_per)}, {_fmt(achv_floor_default)}), {_fmt(other_cap)} )"

    def bw(off: float) -> float:
        return min(max(mc_str - off, 0.0), float(bucket_days))
    bws = [bw(i * bucket_days) for i in range(6)]

    proj1_contrib = projs[0] * v3_val * achv_mult * bws[0]
    other_contribs = [projs[i] * v3_val * bws[i] for i in range(1, 6)]
    pbs_achv = round((proj1_contrib + sum(other_contribs)) / bucket_days)

    is_kdp = str(store).strip().upper() == "KDP"
    sl_7d = max(wk2, wk3) if is_kdp else max(wk1, wk2)

    if sl_7d <= 0:
        fnl_pbs = round(pbs)
        fnl_branch = "SL_7D_Q ≤ 0 → FNL_PBS = PBS"
    else:
        sales_min = sl_7d / 7 * min_wk
        sales_max = sl_7d / 7 * max_wk
        fnl_pbs = round(max(min(sales_min, sales_max), pbs_achv))
        fnl_branch = f"max( min({_fmt(sales_min)}, {_fmt(sales_max)}), PBS_ACHV )"

    req = max(fnl_pbs - adj, 0.0)
    fill_rate = round(adj / fnl_pbs, 2) if fnl_pbs else 0.0
    excess = max(adj - fnl_pbs, 0.0)

    calc: list[dict] = [
        {"label": "PBS_FILL  =  ADJ_TTL_STK_Q / PBS",
         "note": f"{_fmt(adj)} / {_fmt(pbs)}",
         "value": _fmt(pbs_fill, nd=4)},
        {"label": f"PBS_FILL > {_fmt(pbs_fill_threshold)} ?",
         "value": "YES → high-fill branch" if high_fill else "NO → low-fill branch"},
        {"label": "is_nso / is_a_grade",
         "note": f"OPENING_DATE={opening or '—'} · GRADE={grade or '—'} · nso_months={nso_months}",
         "value": f"{'YES' if is_nso else 'NO'} / {'YES' if is_a_grade else 'NO'}"},
        {"label": "cap",
         "note": "achv_cap_a_grade if (NSO or A-grade) else achv_cap_other",
         "value": _fmt(cap)},
        {"label": "achv_multiplier", "note": branch, "value": _fmt(achv_mult)},
        {"label": f"bucket_weights   (MC_STR={_fmt(mc_str)}, bucket_days={bucket_days})",
         "note": "bw(off) = min( max(MC_STR − off, 0), bucket_days )",
         "value": " · ".join(f"bw({i*bucket_days})={_fmt(bws[i])}" for i in range(6))},
        {"label": "PROJ_1_contrib = PROJ_1 × V3_SURGE × achv × bw(0)",
         "note": f"{_fmt(projs[0])} × {_fmt(v3_val)} × {_fmt(achv_mult)} × {_fmt(bws[0])}",
         "value": _fmt(proj1_contrib)},
    ]
    for i in range(1, 6):
        calc.append({
            "label": f"PROJ_{i+1}_contrib = PROJ_{i+1} × V3_SURGE × bw({i*bucket_days})",
            "note": f"{_fmt(projs[i])} × {_fmt(v3_val)} × {_fmt(bws[i])}",
            "value": _fmt(other_contribs[i-1]),
        })
    calc += [
        {"label": "PBS_ACHV  =  round( Σcontribs / bucket_days )",
         "note": f"round( {_fmt(proj1_contrib + sum(other_contribs))} / {bucket_days} )",
         "value": _fmt(pbs_achv), "highlight": True},
        {"label": "SL_7D_Q",
         "note": ("max(WK2, WK3)" if is_kdp else "max(WK1, WK2)") +
                 f"  =  max({_fmt(wk2 if is_kdp else wk1)}, {_fmt(wk3 if is_kdp else wk2)})",
         "value": _fmt(sl_7d)},
        {"label": "FNL_PBS", "note": fnl_branch,
         "value": _fmt(fnl_pbs), "highlight": True},
        {"label": "REQ  =  max( FNL_PBS − ADJ_TTL_STK_Q, 0 )",
         "note": f"max( {_fmt(fnl_pbs)} − {_fmt(adj)}, 0 )",
         "value": _fmt(req), "highlight": True},
        {"label": "FILL_RATE  =  ADJ_TTL_STK_Q / FNL_PBS",
         "note": f"{_fmt(adj)} / {_fmt(fnl_pbs)}",
         "value": _fmt(fill_rate, nd=2)},
        {"label": "EXCESS  =  max( ADJ_TTL_STK_Q − FNL_PBS, 0 )",
         "value": _fmt(excess)},
    ]

    actual = _v(row, "ARTICLE_REQ")
    outcome_text = f"REQ = {_fmt(req)}   (output: {actual or '—'})"
    outcome_hi = True
    actual_num = _num(actual)
    if actual_num is not None and abs(actual_num - req) > 1:
        outcome_text += "   ⚠ differs from output — raw CSVs may be stale (re-run M1)"
        outcome_hi = False

    formula_stage = {
        "eyebrow": "m1 · formula replay",
        "title": "compute_art_req() — step by step",
        "calc": calc,
        "outcome": {"text": outcome_text, "highlight": outcome_hi},
    }

    return [values_stage, formula_stage]


# ---------- MC_REQ detailed replay (also powers FILL_RATE) ----------
def _mc_req_detailed_stages(row: dict, cfg: dict) -> list[dict]:
    """Replay compute_mc_req for the clicked key (STORE × DEPT × DISPLAY_TYPE)."""
    store = _v(row, "STORE_NAME")
    dept = _v(row, "DEPARTMENT")
    dt = _v(row, "DISPLAY_TYPE")
    spec = cfg.get("mc_rules", {}) or {}

    alloc = _load_raw("mc_alloc_raw.csv")
    wk_str = _load_raw("mc_wk_str.csv")
    peak = _load_raw("mc_peak_summer.csv")
    sl_tgt = _load_raw("mc_sl_tgt.csv")
    last4 = _load_raw("mc_last_4wk_sl.csv")
    mdq = _load_raw("mc_mdq.csv")
    v3 = _load_raw("mc_v3_surge.csv")
    sm = _load_raw("store_master.csv")

    alloc_row = _match_one(alloc, [("SHRTNAME", store), ("DEPARTMENT", dept),
                                   ("DISPLAYTPE", dt)])
    sm_row = _match_one(sm, [("STORE_NAME", store)])
    raw_attr = (alloc_row or {}).get("ATTRIBUTE1", "") or ""
    peak_row = _match_one(peak, [("DEPARTMENT", dept)])
    peak_attr = (peak_row or {}).get("ATTRIBUTE1", "") or ""
    attr = peak_attr or raw_attr
    zone = (sm_row or {}).get("DISTRICT", "") or ""
    grade = (sm_row or {}).get("STORE_GRADE", "") or ""
    wk_row = _match_one(wk_str, [("ATTRIBUTE1", attr), ("ZONE", zone),
                                 ("STORE_GRADE", grade)])
    sl_row = _match_one(sl_tgt, [("STORE_NAME", store), ("DEPARTMENT", dept),
                                 ("DISPLAY_TYPE", dt)])
    sl4_row = _match_one(last4, [("STORE_NAME", store), ("DEPARTMENT", dept),
                                 ("DISPLAY_TYPE", dt)])
    mdq_row = _match_one(mdq, [("STORE_NAME", store), ("DEPARTMENT", dept),
                               ("DISPLAY_TYPE", dt)])
    v3_row = _match_one(v3, [("STORE_NAME", store), ("DEPARTMENT", dept),
                             ("DISPLAY_TYPE", dt)])

    pulled = [{"label": "Key (grain)",
               "value": f"STORE={store} · DEPT={dept} · DT={dt}"}]
    if alloc_row:
        for a, b in [("PROJ_1", "MC_STR"), ("PROJ_2", "PBS"),
                     ("PROJ_3", "ADJ_TTL_STK_Q"), ("PROJ_4", "TTL_STK_Q"),
                     ("PROJ_5", "LM_SL_Q"), ("PROJ_6", "MTD_SL_Q")]:
            pulled.append({"label": f"{a} / {b}", "note": "from mc_alloc_raw",
                           "value": f"{_fmt(alloc_row.get(a))}   /   {_fmt(alloc_row.get(b))}"})
    else:
        pulled.append({"label": "mc_alloc_raw", "value": "— no row for this key"})
    pulled.append({"label": "ATTRIBUTE1 (used)",
                   "note": "mc_peak_summer overrides mc_alloc_raw when matched",
                   "value": f"{attr or '—'}   (raw={raw_attr or '—'}, peak_summer={peak_attr or '—'})"})
    if wk_row:
        pulled.append({"label": "MIN_WK_STR / MAX_WK_STR",
                       "note": f"mc_wk_str · ATTR={attr}, ZONE={zone}, GRADE={grade}",
                       "value": f"{_fmt(wk_row.get('MIN_WK_STR'))} / {_fmt(wk_row.get('MAX_WK_STR'))}"})
    else:
        pulled.append({"label": "MIN_WK_STR / MAX_WK_STR",
                       "note": "no mc_wk_str row → both default to 0",
                       "value": "0 / 0"})
    if sl_row:
        pulled.append({"label": "TGT_Q / SL_Q",
                       "note": "mc_sl_tgt (ACHV_PER hardcoded to 1.0)",
                       "value": f"{_fmt(sl_row.get('TGT_Q'))} / {_fmt(sl_row.get('SL_Q'))}"})
    if sl4_row:
        pulled.append({"label": "WK1 / WK2 / WK3",
                       "note": "mc_last_4wk_sl → SL_7D_Q = max(WK1..WK3)",
                       "value": f"{_fmt(sl4_row.get('WK1'))} / {_fmt(sl4_row.get('WK2'))} / {_fmt(sl4_row.get('WK3'))}"})
    else:
        pulled.append({"label": "WK1 / WK2 / WK3",
                       "note": "no mc_last_4wk_sl row → all 0",
                       "value": "0 / 0 / 0"})
    if mdq_row:
        pulled.append({"label": "MDQ",
                       "note": "mc_mdq (min display qty)",
                       "value": _fmt(mdq_row.get("MDQ"))})
    else:
        pulled.append({"label": "MDQ", "note": "no mc_mdq row → 0", "value": "0"})
    default_v3 = _f(spec.get("default_v3_surge", 1))
    if v3_row:
        pulled.append({"label": "V3_SURGE", "note": "mc_v3_surge",
                       "value": _fmt(v3_row.get("V3_SURGE"))})
    else:
        pulled.append({"label": "V3_SURGE",
                       "note": f"no row → default_v3_surge = {_fmt(default_v3)}",
                       "value": _fmt(default_v3)})
    if sm_row:
        pulled.append({"label": "OPENING_DATE / GRADE / DISTRICT",
                       "note": "store_master",
                       "value": f"{sm_row.get('OPENING_DATE') or '—'} · {grade or '—'} · {zone or '—'}"})

    values_stage = {
        "eyebrow": "m1 · values pulled for this key",
        "title": "Raw numbers this row's MC_REQ was built from",
        "calc": pulled,
    }

    # Formula replay
    achv_floor_pbs_fill = _f(spec.get("achv_floor_pbs_fill", 0.7))
    achv_floor_default  = _f(spec.get("achv_floor_default", 1.0))
    achv_cap_a_grade    = _f(spec.get("achv_cap_a_grade", 1.25))
    achv_cap_other      = _f(spec.get("achv_cap_other", 1.50))
    pbs_fill_threshold  = _f(spec.get("pbs_fill_threshold", 0.85))
    nso_months          = int(_f(spec.get("nso_months", 2)))
    new_store_days      = int(_f(spec.get("new_store_days", 60)))
    bucket_days         = int(_f(spec.get("bucket_days", 30))) or 30
    mdq_cap_multiplier  = _f(spec.get("mdq_cap_multiplier", 2))

    pbs    = _f((alloc_row or {}).get("PBS"))
    adj    = _f((alloc_row or {}).get("ADJ_TTL_STK_Q"))
    mc_str = _f((alloc_row or {}).get("MC_STR"))
    projs  = [_f((alloc_row or {}).get(f"PROJ_{i}")) for i in range(1, 7)]
    v3_val = _f((v3_row or {}).get("V3_SURGE"), default_v3) if v3_row else default_v3
    wk1 = _f((sl4_row or {}).get("WK1"))
    wk2 = _f((sl4_row or {}).get("WK2"))
    wk3 = _f((sl4_row or {}).get("WK3"))
    min_wk = _f((wk_row or {}).get("MIN_WK_STR"))
    max_wk = _f((wk_row or {}).get("MAX_WK_STR"))
    mdq_val = _f((mdq_row or {}).get("MDQ"))

    pbs_fill = (adj / pbs) if pbs else 0.0
    high_fill = pbs_fill > pbs_fill_threshold
    is_a_grade = str(grade).strip().upper() in ("A", "A+")
    is_winter = "WINTER" in attr.upper()
    is_peak_summer = attr.strip().upper() == "PEAK_SUMMER"
    opening = str((sm_row or {}).get("OPENING_DATE") or "").strip()
    is_null_open = (not opening)
    is_nso = False
    days_since_open = None
    try:
        import pandas as _pd
        od = _pd.to_datetime(opening, errors="coerce", dayfirst=True)
        if _pd.isna(od):
            is_null_open = True
        else:
            if od.year <= 2000:
                is_null_open = True
            today = _pd.Timestamp.now().normalize()
            cutoff = today.replace(day=1) - _pd.DateOffset(months=nso_months)
            is_nso = (od >= cutoff) and not is_null_open
            if not is_null_open:
                days_since_open = (today - od).days
    except Exception:
        pass

    cap = achv_cap_a_grade if (is_nso or is_a_grade) else achv_cap_other
    high_fill_clamp = min(max(1.0, achv_floor_pbs_fill), cap)
    other_cap = achv_cap_a_grade if is_a_grade else achv_cap_other
    other_clamp = min(max(1.0, achv_floor_default), other_cap)
    if is_null_open:
        achv_mult = 1.0; branch = "null-open override → 1.0"
    elif is_winter:
        achv_mult = 1.0; branch = "WINTER override → 1.0"
    elif high_fill:
        achv_mult = high_fill_clamp; branch = f"high-fill clamp: min( max(1, {_fmt(achv_floor_pbs_fill)}), {_fmt(cap)} )"
    else:
        achv_mult = other_clamp; branch = f"low-fill clamp: min( max(1, {_fmt(achv_floor_default)}), {_fmt(other_cap)} )"

    def bw(off): return min(max(mc_str - off, 0.0), float(bucket_days))
    bws = [bw(i * bucket_days) for i in range(6)]
    projs_surge = [p * v3_val for p in projs]
    proj1_contrib = projs_surge[0] * achv_mult * bws[0]
    other_contribs = [projs_surge[i] * bws[i] for i in range(1, 6)]
    pbs_achv = round((proj1_contrib + sum(other_contribs)) / bucket_days)

    sl_7d = max(wk1, wk2, wk3)
    zero_recent_sales = (sl_7d == 0)
    sales_min = sl_7d / 7 * min_wk
    sales_max = sl_7d / 7 * max_wk
    is_new_store = (days_since_open is not None) and (days_since_open < new_store_days)

    if is_peak_summer:
        fnl_pbs = round(max(pbs, pbs_achv))
        fnl_branch = f"peak_summer → max( PBS={_fmt(pbs)}, PBS_ACHV={_fmt(pbs_achv)} )"
    elif zero_recent_sales:
        fnl_pbs = round(pbs); fnl_branch = "SL_7D_Q = 0 → FNL_PBS = PBS"
    elif is_new_store:
        fnl_pbs = round(max(pbs_achv, sales_min))
        fnl_branch = f"new-store ({days_since_open}d < {new_store_days}d) → max( PBS_ACHV, sales_min={_fmt(sales_min)} )"
    else:
        steady_floor = max(min(sales_min, sales_max), pbs_achv)
        if mdq_val > 0:
            fnl_pbs = round(min(steady_floor, mdq_val * mdq_cap_multiplier))
            fnl_branch = f"steady-state capped: min( floor={_fmt(steady_floor)}, MDQ×{_fmt(mdq_cap_multiplier)}={_fmt(mdq_val * mdq_cap_multiplier)} )"
        else:
            fnl_pbs = round(steady_floor)
            fnl_branch = f"steady-state: max( min({_fmt(sales_min)}, {_fmt(sales_max)}), PBS_ACHV )"

    req = max(fnl_pbs - adj, 0.0)
    fill_rate = round(adj / fnl_pbs, 2) if fnl_pbs else 0.0
    excess = max(adj - fnl_pbs, 0.0)

    calc = [
        {"label": "PBS_FILL = ADJ_TTL_STK_Q / PBS",
         "note": f"{_fmt(adj)} / {_fmt(pbs)}", "value": _fmt(pbs_fill, 4)},
        {"label": f"PBS_FILL > {_fmt(pbs_fill_threshold)} ?",
         "value": "YES → high-fill" if high_fill else "NO → low-fill"},
        {"label": "is_nso / is_a_grade / is_winter / is_peak_summer",
         "note": f"OPENING_DATE={opening or '—'} · GRADE={grade or '—'}",
         "value": f"{'YES' if is_nso else 'NO'} / {'YES' if is_a_grade else 'NO'} / {'YES' if is_winter else 'NO'} / {'YES' if is_peak_summer else 'NO'}"},
        {"label": "achv_multiplier", "note": branch, "value": _fmt(achv_mult)},
        {"label": f"V3_SURGE × PROJ_i",
         "note": "surge-adjusted projections",
         "value": " · ".join(f"P{i+1}={_fmt(projs_surge[i])}" for i in range(6))},
        {"label": f"bucket_weights (MC_STR={_fmt(mc_str)}, bucket_days={bucket_days})",
         "value": " · ".join(f"bw({i*bucket_days})={_fmt(bws[i])}" for i in range(6))},
        {"label": "PROJ_1_surge × achv × bw(0)",
         "note": f"{_fmt(projs_surge[0])} × {_fmt(achv_mult)} × {_fmt(bws[0])}",
         "value": _fmt(proj1_contrib)},
    ]
    for i in range(1, 6):
        calc.append({"label": f"PROJ_{i+1}_surge × bw({i*bucket_days})",
                     "note": f"{_fmt(projs_surge[i])} × {_fmt(bws[i])}",
                     "value": _fmt(other_contribs[i-1])})
    calc += [
        {"label": "PBS_ACHV = round( Σcontribs / bucket_days )",
         "note": f"round( {_fmt(proj1_contrib + sum(other_contribs))} / {bucket_days} )",
         "value": _fmt(pbs_achv), "highlight": True},
        {"label": "SL_7D_Q = max(WK1, WK2, WK3)",
         "note": f"max({_fmt(wk1)}, {_fmt(wk2)}, {_fmt(wk3)})",
         "value": _fmt(sl_7d)},
        {"label": "FNL_PBS", "note": fnl_branch,
         "value": _fmt(fnl_pbs), "highlight": True},
        {"label": "REQ = max( FNL_PBS − ADJ_TTL_STK_Q, 0 )",
         "note": f"max( {_fmt(fnl_pbs)} − {_fmt(adj)}, 0 )",
         "value": _fmt(req), "highlight": True},
        {"label": "FILL_RATE = ADJ_TTL_STK_Q / FNL_PBS",
         "note": f"{_fmt(adj)} / {_fmt(fnl_pbs)}", "value": _fmt(fill_rate, 2)},
        {"label": "EXCESS = max( ADJ_TTL_STK_Q − FNL_PBS, 0 )",
         "value": _fmt(excess)},
    ]
    actual = _v(row, "MC_REQ")
    outcome = f"REQ = {_fmt(req)}   (output: {actual or '—'})"
    outcome_hi = True
    actual_num = _num(actual)
    if actual_num is not None and abs(actual_num - req) > 1:
        outcome += "   ⚠ differs — raw CSVs may be stale (re-run M1)"
        outcome_hi = False

    formula_stage = {
        "eyebrow": "m1 · formula replay",
        "title": "compute_mc_req() — step by step",
        "calc": calc,
        "outcome": {"text": outcome, "highlight": outcome_hi},
    }
    return [values_stage, formula_stage]


# ---------- MRP_REQ detailed replay ----------
def _mrp_req_detailed_stages(row: dict, cfg: dict) -> list[dict]:
    """Replay compute_mrp_req for the clicked key
    (STORE × DEPT × DISPLAY_TYPE × ARTICLE × MRP)."""
    store = _v(row, "STORE_NAME")
    dept = _v(row, "DEPARTMENT")
    dt = _v(row, "DISPLAY_TYPE")
    article = _v(row, "ARTICLE_NAME")
    mrp = _v(row, "MRP")
    spec = cfg.get("mrp_rules", {}) or {}

    alloc = _load_raw("mrp_alloc_raw.csv")
    sl_tgt = _load_raw("mrp_sl_tgt.csv")
    last4 = _load_raw("mrp_last_4wk_sl.csv")
    sm = _load_raw("store_master.csv")

    alloc_row = _match_one(alloc, [("SHRTNAME", store), ("DEPARTMENT", dept),
                                   ("DISPLAYTPE", dt), ("ARTICLE_NAME", article),
                                   ("MRP", mrp)])
    sm_row = _match_one(sm, [("STORE_NAME", store)])
    attr = (alloc_row or {}).get("ATTRIBUTE1", "") or ""
    grade = (sm_row or {}).get("STORE_GRADE", "") or ""
    sl_row = _match_one(sl_tgt, [("STORE_NAME", store), ("DEPARTMENT", dept),
                                 ("DISPLAY_TYPE", dt), ("ARTICLE_NAME", article),
                                 ("MRP", mrp)])
    sl4_row = _match_one(last4, [("STORE_NAME", store), ("DEPARTMENT", dept),
                                 ("DISPLAY_TYPE", dt), ("ARTICLE_NAME", article),
                                 ("MRP", mrp)])

    pulled = [{"label": "Key (grain)",
               "value": f"STORE={store} · DEPT={dept} · DT={dt} · ARTICLE={article} · MRP={mrp}"}]
    if alloc_row:
        for a, b in [("PROJ_1", "MC_STR"), ("PROJ_2", "PBS"),
                     ("PROJ_3", "ADJ_TTL_STK_Q"), ("PROJ_4", "TTL_STK_Q"),
                     ("PROJ_5", "LM_SL_Q"), ("PROJ_6", "MTD_SL_Q")]:
            pulled.append({"label": f"{a} / {b}", "note": "from mrp_alloc_raw",
                           "value": f"{_fmt(alloc_row.get(a))}   /   {_fmt(alloc_row.get(b))}"})
    else:
        pulled.append({"label": "mrp_alloc_raw", "value": "— no row for this key"})
    pulled.append({"label": "ATTRIBUTE1", "note": "mrp_alloc_raw (no peak override)",
                   "value": attr or "—"})
    if sl_row:
        pulled.append({"label": "TGT_Q / SL_Q",
                       "note": "mrp_sl_tgt (ACHV_PER hardcoded to 1.0)",
                       "value": f"{_fmt(sl_row.get('TGT_Q'))} / {_fmt(sl_row.get('SL_Q'))}"})
    if sl4_row:
        pulled.append({"label": "WK1 / WK2 / WK3 / WK4",
                       "note": "mrp_last_4wk_sl → SL_7D_Q = max(WK1..WK4), SL_2W_Q = max(WK1..WK3)",
                       "value": f"{_fmt(sl4_row.get('WK1'))} / {_fmt(sl4_row.get('WK2'))} / {_fmt(sl4_row.get('WK3'))} / {_fmt(sl4_row.get('WK4'))}"})
    else:
        pulled.append({"label": "WK1..WK4", "note": "no row → all 0",
                       "value": "0 / 0 / 0 / 0"})
    if sm_row:
        pulled.append({"label": "OPENING_DATE / GRADE",
                       "note": "store_master",
                       "value": f"{sm_row.get('OPENING_DATE') or '—'} · {grade or '—'}"})

    values_stage = {
        "eyebrow": "m1 · values pulled for this key",
        "title": "Raw numbers this row's MRP_REQ was built from",
        "calc": pulled,
    }

    achv_floor_pbs_fill = _f(spec.get("achv_floor_pbs_fill", 0.7))
    achv_floor_default  = _f(spec.get("achv_floor_default", 1.0))
    achv_cap_a_grade    = _f(spec.get("achv_cap_a_grade", 1.25))
    achv_cap_other      = _f(spec.get("achv_cap_other", 1.50))
    pbs_fill_threshold  = _f(spec.get("pbs_fill_threshold", 0.85))
    nso_months          = int(_f(spec.get("nso_months", 2)))
    bucket_days         = int(_f(spec.get("bucket_days", 30))) or 30
    lookback_cap_days   = _f(spec.get("sales_lookback_cap_days", 7))
    new_store_scale     = _f(spec.get("new_store_scale_days", 60))
    steady_scale        = _f(spec.get("steady_state_scale_days", 90))

    pbs = max(_f((alloc_row or {}).get("PBS")), 0.0)
    adj = _f((alloc_row or {}).get("ADJ_TTL_STK_Q"))
    mc_str = _f((alloc_row or {}).get("MC_STR"))
    projs = [_f((alloc_row or {}).get(f"PROJ_{i}")) for i in range(1, 7)]
    wk1 = _f((sl4_row or {}).get("WK1"))
    wk2 = _f((sl4_row or {}).get("WK2"))
    wk3 = _f((sl4_row or {}).get("WK3"))
    wk4 = _f((sl4_row or {}).get("WK4"))

    pbs_fill = (adj / pbs) if pbs else 0.0
    high_fill = pbs_fill > pbs_fill_threshold
    is_a_grade = str(grade).strip().upper() in ("A", "A+")
    is_winter = attr.strip().upper().endswith(" WINTER")
    opening = str((sm_row or {}).get("OPENING_DATE") or "").strip()
    is_null_open = (not opening)
    is_nso = False
    days_since_open = None
    try:
        import pandas as _pd
        od = _pd.to_datetime(opening, errors="coerce", dayfirst=True)
        if _pd.isna(od):
            is_null_open = True
        else:
            if od.year <= 2000:
                is_null_open = True
            today = _pd.Timestamp.now().normalize()
            cutoff = today.replace(day=1) - _pd.DateOffset(months=nso_months)
            is_nso = (od >= cutoff) and not is_null_open
            if not is_null_open:
                days_since_open = (today - od).days
    except Exception:
        pass

    cap = achv_cap_a_grade if (is_nso or is_a_grade) else achv_cap_other
    other_cap = achv_cap_a_grade if is_a_grade else achv_cap_other
    high_fill_clamp = min(max(1.0, achv_floor_pbs_fill), cap)
    other_clamp = min(max(1.0, achv_floor_default), other_cap)
    if is_winter or is_null_open:
        achv_mult = 1.0; branch = "winter or null-open → 1.0"
    elif high_fill:
        achv_mult = high_fill_clamp; branch = f"high-fill clamp (cap={_fmt(cap)})"
    else:
        achv_mult = other_clamp; branch = f"low-fill clamp (cap={_fmt(other_cap)})"

    def bw(off): return min(max(mc_str - off, 0.0), float(bucket_days))
    bws = [bw(i * bucket_days) for i in range(6)]
    proj1_contrib = projs[0] * achv_mult * bws[0]
    other_contribs = [projs[i] * bws[i] for i in range(1, 6)]
    pbs_achv = round((proj1_contrib + sum(other_contribs)) / bucket_days)

    sl_7d = max(wk1, wk2, wk3, wk4)
    sl_2w = max(wk1, wk2, wk3)
    zero_recent_sales = (sl_7d == 0)
    lookback = min(days_since_open, lookback_cap_days) if days_since_open is not None else lookback_cap_days
    daily_rate_proj = (sl_7d / lookback * new_store_scale) if lookback else 0.0
    new_store_pbs = max(pbs_achv, daily_rate_proj)
    steady_state_pbs = max(min(daily_rate_proj, (sl_2w / 7) * steady_scale), pbs_achv)

    if zero_recent_sales:
        fnl_pbs = round(pbs); fnl_branch = "SL_7D_Q = 0 → FNL_PBS = PBS"
    elif is_nso:
        fnl_pbs = round(new_store_pbs)
        fnl_branch = f"NSO → max( PBS_ACHV, daily_rate_proj={_fmt(daily_rate_proj)} )"
    else:
        fnl_pbs = round(steady_state_pbs)
        fnl_branch = f"steady-state → max( min(daily_rate_proj={_fmt(daily_rate_proj)}, SL_2W/7×{_fmt(steady_scale)}={_fmt((sl_2w/7)*steady_scale)}), PBS_ACHV )"

    req = max(fnl_pbs - adj, 0.0)
    fill_rate = round(adj / fnl_pbs, 2) if fnl_pbs else 0.0
    excess = max(adj - fnl_pbs, 0.0)

    calc = [
        {"label": "PBS_FILL = ADJ_TTL_STK_Q / PBS",
         "note": f"{_fmt(adj)} / {_fmt(pbs)}", "value": _fmt(pbs_fill, 4)},
        {"label": f"PBS_FILL > {_fmt(pbs_fill_threshold)} ?",
         "value": "YES → high-fill" if high_fill else "NO → low-fill"},
        {"label": "is_nso / is_winter / is_null_open",
         "note": f"OPENING_DATE={opening or '—'} · ATTR={attr or '—'}",
         "value": f"{'YES' if is_nso else 'NO'} / {'YES' if is_winter else 'NO'} / {'YES' if is_null_open else 'NO'}"},
        {"label": "achv_multiplier", "note": branch, "value": _fmt(achv_mult)},
        {"label": f"bucket_weights (MC_STR={_fmt(mc_str)}, bucket_days={bucket_days})",
         "value": " · ".join(f"bw({i*bucket_days})={_fmt(bws[i])}" for i in range(6))},
        {"label": "PROJ_1 × achv × bw(0)",
         "note": f"{_fmt(projs[0])} × {_fmt(achv_mult)} × {_fmt(bws[0])}",
         "value": _fmt(proj1_contrib)},
    ]
    for i in range(1, 6):
        calc.append({"label": f"PROJ_{i+1} × bw({i*bucket_days})",
                     "note": f"{_fmt(projs[i])} × {_fmt(bws[i])}",
                     "value": _fmt(other_contribs[i-1])})
    calc += [
        {"label": "PBS_ACHV = round( Σcontribs / bucket_days )",
         "value": _fmt(pbs_achv), "highlight": True},
        {"label": "SL_7D_Q / SL_2W_Q",
         "note": "max(WK1..WK4) / max(WK1..WK3)",
         "value": f"{_fmt(sl_7d)} / {_fmt(sl_2w)}"},
        {"label": "FNL_PBS", "note": fnl_branch,
         "value": _fmt(fnl_pbs), "highlight": True},
        {"label": "REQ = max( FNL_PBS − ADJ_TTL_STK_Q, 0 )",
         "note": f"max( {_fmt(fnl_pbs)} − {_fmt(adj)}, 0 )",
         "value": _fmt(req), "highlight": True},
        {"label": "FILL_RATE", "value": _fmt(fill_rate, 2)},
        {"label": "EXCESS", "value": _fmt(excess)},
    ]
    actual = _v(row, "MRP_REQ")
    outcome = f"REQ = {_fmt(req)}   (output: {actual or '—'})"
    outcome_hi = True
    actual_num = _num(actual)
    if actual_num is not None and abs(actual_num - req) > 1:
        outcome += "   ⚠ differs — raw CSVs may be stale"
        outcome_hi = False

    return [values_stage,
            {"eyebrow": "m1 · formula replay",
             "title": "compute_mrp_req() — step by step",
             "calc": calc,
             "outcome": {"text": outcome, "highlight": outcome_hi}}]


# ---------- SPARKY_REQ detailed replay ----------
def _sparky_req_detailed_stages(row: dict, cfg: dict) -> list[dict]:
    """Replay compute_sparky_req for the clicked key (STORE × DEPT × ARTICLE × CAT4).
    Does NOT re-aggregate 30-day sales — reads the WK1..WKn columns already in
    sparky_req.csv so the popup stays O(1), and formats them with the engine
    constants to show how MAX_SLQ → SPARKY_PBS → SPARKY_REQ landed."""
    store = _v(row, "STORE_NAME")
    dept = _v(row, "DEPARTMENT")
    article = _v(row, "ARTICLE_NAME")
    cat4 = _v(row, "CAT4")
    spec = cfg.get("sparky_rules", {}) or {}

    sparky_out = _load_raw("sparky_req.csv")
    stk = _load_raw("sparky_stock.csv")
    sm = _load_raw("store_master.csv")

    out_row = _match_one(sparky_out, [("STORE_NAME", store), ("DEPARTMENT", dept),
                                      ("ARTICLE_NAME", article), ("CAT4", cat4)])
    stk_row = _match_one(stk, [("STORE_NAME", store), ("DEPARTMENT", dept),
                               ("ARTICLE_NAME", article), ("CAT4", cat4)])
    sm_row = _match_one(sm, [("STORE_NAME", store)])

    weeks = max(1, int(_f(spec.get("lookback_weeks", 4))))
    multiplier = _f(spec.get("pbs_multiplier", 45))
    window = int(_f(spec.get("sales_window_days", 30)))

    pulled = [{"label": "Key (grain)",
               "value": f"STORE={store} · DEPT={dept} · ARTICLE={article} · CAT4={cat4}"}]
    if out_row:
        pulled.append({"label": "REF_STORE / PBS_SOURCE",
                       "note": "store_master.REF_STORE drives the fallback",
                       "value": f"{out_row.get('REF_STORE') or '—'}   /   {out_row.get('PBS_SOURCE') or '—'}"})
        wk_cols = [f"WK{i}" for i in range(1, weeks + 1)]
        wk_vals = " · ".join(f"{c}={_fmt(out_row.get(c))}" for c in wk_cols)
        pulled.append({"label": f"Weekly sales (last {window}d)",
                       "note": f"from sparky_sales_raw, bucketed into {weeks} weeks of {int(window/weeks)}d each",
                       "value": wk_vals})
        pulled.append({"label": "MAX_SLQ / MAX_WEEK",
                       "note": "max across WK1..WKn — the week driving PBS",
                       "value": f"{_fmt(out_row.get('MAX_SLQ'))} ({out_row.get('MAX_WEEK') or '—'})"})
        pulled.append({"label": "LM_SL_Q / MTD_SL_Q / TTL_STK_Q / TO_Q",
                       "note": "from sparky_stock aggregates",
                       "value": f"{_fmt(out_row.get('LM_SL_Q'))} / {_fmt(out_row.get('MTD_SL_Q'))} / "
                                f"{_fmt(out_row.get('TTL_STK_Q'))} / {_fmt(out_row.get('TO_Q'))}"})
    else:
        pulled.append({"label": "sparky_req.csv", "value": "— no row for this key"})
    if stk_row and not out_row:
        pulled.append({"label": "sparky_stock (fallback)",
                       "note": "key found in stock but not in sparky_req output",
                       "value": f"TTL_STK_Q={_fmt(stk_row.get('TTL_STK_Q'))}"})
    if sm_row:
        pulled.append({"label": "STORE_STATUS / REF_STORE",
                       "note": "store_master",
                       "value": f"{sm_row.get('STORE_STATUS') or '—'} / {sm_row.get('REF_STORE') or '—'}"})

    values_stage = {
        "eyebrow": "m1 · values pulled for this key",
        "title": "Raw numbers this row's SPARKY_REQ was built from",
        "calc": pulled,
    }

    # Formula replay — recomputed from WK1..WKn + TTL_STK_Q in the output row.
    if out_row:
        wk_cols = [f"WK{i}" for i in range(1, weeks + 1)]
        wk_nums = [_f(out_row.get(c)) for c in wk_cols]
        max_slq = max(wk_nums) if wk_nums else 0.0
        max_week = out_row.get("MAX_WEEK") or (wk_cols[wk_nums.index(max_slq)] if wk_nums else "—")
        ttl_stk = _f(out_row.get("TTL_STK_Q"))
        sparky_pbs = round(max(max_slq / 7 * multiplier, 0.0))
        sparky_req = round(max(sparky_pbs - ttl_stk, 0.0))
    else:
        max_slq = 0.0; max_week = "—"; ttl_stk = 0.0; sparky_pbs = 0; sparky_req = 0

    calc = [
        {"label": f"MAX_SLQ = max(WK1..WK{weeks})",
         "note": "first-tie-wins (view's CASE WHEN chain)",
         "value": f"{_fmt(max_slq)}   ({max_week})"},
        {"label": f"SPARKY_PBS = max( MAX_SLQ / 7 × pbs_multiplier, 0 )",
         "note": f"max( {_fmt(max_slq)} / 7 × {_fmt(multiplier)}, 0 )",
         "value": _fmt(sparky_pbs), "highlight": True},
        {"label": "SPARKY_REQ = max( SPARKY_PBS − TTL_STK_Q, 0 )",
         "note": f"max( {_fmt(sparky_pbs)} − {_fmt(ttl_stk)}, 0 )",
         "value": _fmt(sparky_req), "highlight": True},
    ]
    actual = _v(row, "SPARKY_REQ")
    outcome = f"REQ = {_fmt(sparky_req)}   (output: {actual or '—'})"
    outcome_hi = True
    actual_num = _num(actual)
    if actual_num is not None and abs(actual_num - sparky_req) > 1:
        outcome += "   ⚠ differs — raw CSVs may be stale"
        outcome_hi = False

    return [values_stage,
            {"eyebrow": "m1 · formula replay",
             "title": "compute_sparky_req() — step by step",
             "calc": calc,
             "outcome": {"text": outcome, "highlight": outcome_hi}}]


# ---------- BARCODE_REQ detailed replay ----------
def _bar_req_detailed_stages(row: dict, cfg: dict) -> list[dict]:
    """Replay compute_barcode_req for the clicked key (BARCODE × STORE)."""
    icode = _v(row, "BARCODE")
    store = _v(row, "STORE_NAME")
    spec = cfg.get("barcode_rules", {}) or {}

    bar_out = _load_raw("barcode_req.csv")
    stock_raw = _load_raw("barcode_stock_raw.csv")
    alloc_raw = _load_raw("barcode_alloc_raw.csv")
    last_wk = _load_raw("barcode_last_wk_sl.csv")
    sku_hold = _load_raw("barcode_sku_hold.csv")
    mc_list = _load_raw("mc_listing_filter.csv")
    cat6_filt = _load_raw("cat6_filter.csv")
    grid = _load_raw("article_grid.csv")
    sm = _load_raw("store_master.csv")

    out_row = _match_one(bar_out, [("ICODE", icode), ("STORE_NAME", store)])
    item_row = _match_one(stock_raw, [("ICODE", icode)])
    alloc_row = _match_one(alloc_raw, [("STORE_NAME", store), ("BARCODE", icode)])
    lw_row = _match_one(last_wk, [("STORE_NAME", store), ("BARCODE", icode)])
    sku_row = _match_one(sku_hold, [("STORE", store), ("ICODE", icode)])
    sm_row = _match_one(sm, [("STORE_NAME", store)])

    dept = (item_row or {}).get("DEPARTMENT", "") or _v(row, "DEPARTMENT")
    article = (item_row or {}).get("ARTICLE_NAME", "") or _v(row, "ARTICLE_NAME")
    dt = (item_row or {}).get("DISPLAY_TYPE", "") or _v(row, "DISPLAY_TYPE")
    cat6 = (item_row or {}).get("CAT6", "") or _v(row, "CAT6")
    cat4 = (item_row or {}).get("CAT4", "") or _v(row, "CAT4")
    attr = (item_row or {}).get("ATTRIBUTE1", "") or _v(row, "ATTRIBUTE1")
    section = (item_row or {}).get("SECTION", "") or _v(row, "SECTION")
    desc4 = _f((item_row or {}).get("DESC4"))
    desc6 = ((item_row or {}).get("DESC6", "") or _v(row, "DESC6") or "").upper()
    grade = (sm_row or {}).get("STORE_GRADE", "") or _v(row, "STORE_GRADE")
    mc_row = _match_one(mc_list, [("STORE_NAME", store), ("DEPARTMENT", dept)])
    cat6_row = _match_one(cat6_filt, [("STORE_NAME", store), ("CAT6", cat6)])
    grid_row = _match_one(grid, [("GRADE", grade), ("ARTICLE_NAME", article),
                                 ("DISPLAY_TYPE", dt)])

    pulled = [{"label": "Key (grain)",
               "value": f"BARCODE={icode} · STORE={store}"},
              {"label": "Item attrs (barcode_stock_raw)",
               "note": "ATTR · DEPT · ARTICLE · DT · CAT4 · CAT6 · DESC6",
               "value": f"{attr or '—'} · {dept or '—'} · {article or '—'} · {dt or '—'} · "
                        f"{cat4 or '—'} · {cat6 or '—'} · {desc6 or '—'}"}]
    if alloc_row:
        pulled.append({"label": "STK/INTR/PRD/TO/TTL_STK_Q",
                       "note": "barcode_alloc_raw",
                       "value": f"{_fmt(alloc_row.get('STK_Q'))} / {_fmt(alloc_row.get('INTR_Q'))} / "
                                f"{_fmt(alloc_row.get('PRD_Q'))} / {_fmt(alloc_row.get('TO_Q'))} / "
                                f"{_fmt(alloc_row.get('TTL_STK_Q'))}"})
    else:
        pulled.append({"label": "barcode_alloc_raw",
                       "note": "no row → TTL_STK_Q = 0",
                       "value": "— (0 everywhere)"})
    pulled.append({"label": "LAST_WK_SL (MAX_SLQ)",
                   "note": "barcode_last_wk_sl",
                   "value": _fmt((lw_row or {}).get("MAX_SLQ")) if lw_row else "0"})
    pulled.append({"label": "SKU hold (barcode_sku_hold)",
                   "value": "HELD → REQ=0" if sku_row else "no hold"})
    pulled.append({"label": "MC_LISTING / CAT6_LIST",
                   "note": "mc_listing_filter · cat6_filter",
                   "value": f"{(mc_row or {}).get('MC_LISTING', '—') or '—'} / "
                            f"{(cat6_row or {}).get('CAT6_LIST', '—') or '—'}"})
    pulled.append({"label": "article_grid MAX_VALUE",
                   "note": f"article_grid lookup (GRADE={grade or '—'})",
                   "value": _fmt((grid_row or {}).get("MAX_VALUE")) if grid_row else
                            f"— → default {_fmt(spec.get('default_max_value', 2))}"})

    values_stage = {
        "eyebrow": "m1 · values pulled for this key",
        "title": "Raw numbers this row's BAR_REQ was built from",
        "calc": pulled,
    }

    size_days    = _f(spec.get("size_bucket_days", 12))
    ready_mult   = _f(spec.get("ready_bucket_multiplier", 4))
    inner_days   = _f(spec.get("inner_bucket_days", 72))
    lower_days   = _f(spec.get("lower_bucket_days", 12))
    default_days = _f(spec.get("default_bucket_days", 48))
    sl_pbs_mult  = _f(spec.get("sl_pbs_multiplier", 30))
    grid_ready   = _f(spec.get("grid_ready_fixed", 4))
    grid_summer  = _f(spec.get("grid_summer_multiplier", 3))
    grid_regular = _f(spec.get("grid_regular_multiplier", 2))
    grid_bplus   = _f(spec.get("grid_bplus_addend", 3))
    grid_default = _f(spec.get("grid_default_addend", 2))
    default_grid = _f(spec.get("default_max_value", 2))
    size_cat4_set = set(spec.get("size_cat4_values") or [
        "26","28","30","32","34","36","38","40","42","80","85","90",
        "95","100","2XL","3XL","4XL","5XL","L","M","S","XL","XS","XXL"])
    lower_depts = set(spec.get("lower_departments") or ["LW_L_JEANS","LW_L_TROUSER"])

    last_wk_sl = _f((lw_row or {}).get("MAX_SLQ"))
    ttl_stk = _f((alloc_row or {}).get("TTL_STK_Q"))
    max_value = _f((grid_row or {}).get("MAX_VALUE"), default_grid) if grid_row else default_grid

    attr_u = attr.upper(); grade_u = grade.upper(); section_u = section.upper()
    is_ap_grade = grade_u in ("A+", "A")
    is_winter = "WINTER" in attr_u
    if desc6 == "READY":
        max_grid = grid_ready; grid_branch = f"DESC6=READY → fixed {_fmt(grid_ready)}"
    elif attr_u == "OCCASIONAL":
        max_grid = max_value; grid_branch = "OCCASIONAL → MAX_VALUE"
    elif is_ap_grade and attr_u == "SUMMER":
        max_grid = max_value * grid_summer; grid_branch = f"A±SUMMER → MAX_VALUE × {_fmt(grid_summer)}"
    elif is_ap_grade and attr_u == "REGULAR":
        max_grid = max_value * grid_regular; grid_branch = f"A±REGULAR → MAX_VALUE × {_fmt(grid_regular)}"
    elif grade_u == "B+":
        max_grid = max_value + grid_bplus; grid_branch = f"B+ → MAX_VALUE + {_fmt(grid_bplus)}"
    elif not is_winter:
        max_grid = max_value + grid_default; grid_branch = f"non-winter → MAX_VALUE + {_fmt(grid_default)}"
    else:
        max_grid = max_value; grid_branch = "winter → MAX_VALUE as-is"

    sl_pbs = round(last_wk_sl / 7 * sl_pbs_mult)

    if cat4 in size_cat4_set:
        bucket = size_days; bucket_src = f"CAT4='{cat4}' is a size → size_bucket_days"
    elif desc6 == "READY":
        bucket = desc4 * ready_mult; bucket_src = f"READY → DESC4({_fmt(desc4)}) × ready_mult({_fmt(ready_mult)})"
    elif "INNER" in section_u:
        bucket = inner_days; bucket_src = "SECTION contains INNER → inner_bucket_days"
    elif section_u == "M_LOWER" or dept in lower_depts:
        bucket = lower_days; bucket_src = "M_LOWER / lower_dept → lower_bucket_days"
    else:
        bucket = default_days; bucket_src = "default_bucket_days"

    grid_floor = max(max_grid * desc4, last_wk_sl / 7 * sl_pbs_mult)
    pbs = round(min(bucket, grid_floor))

    mc_listing_val = (mc_row or {}).get("MC_LISTING", "")
    cat6_listing_val = (cat6_row or {}).get("CAT6_LIST", "")
    upcoming = ((sm_row or {}).get("STORE_STATUS", "") or "").upper() == "UPCOMING_STORE"
    sku_held = sku_row is not None
    mc_ok = (mc_listing_val == "Y")
    cat6_ok = (cat6_listing_val == "Y")
    eligible = (not sku_held) and mc_ok and cat6_ok
    fnl_list = "Y" if (upcoming or eligible) else "N"

    if fnl_list == "Y":
        req = round(max(pbs - ttl_stk, 0.0))
        req_branch = f"FNL_LIST=Y → max( PBS − TTL_STK_Q, 0 ) = max({_fmt(pbs)} − {_fmt(ttl_stk)}, 0)"
    else:
        req = 0
        req_branch = "FNL_LIST=N → REQ forced to 0"

    calc = [
        {"label": "MAX_VALUE (from article_grid)",
         "note": f"default {_fmt(default_grid)} when no match",
         "value": _fmt(max_value)},
        {"label": "MAX_GRID", "note": grid_branch,
         "value": _fmt(max_grid)},
        {"label": "SL_PBS = round( LAST_WK_SL / 7 × sl_pbs_mult )",
         "note": f"round( {_fmt(last_wk_sl)} / 7 × {_fmt(sl_pbs_mult)} )",
         "value": _fmt(sl_pbs)},
        {"label": "bucket_days", "note": bucket_src, "value": _fmt(bucket)},
        {"label": "grid_floor = max( MAX_GRID × DESC4, LAST_WK_SL/7 × sl_pbs_mult )",
         "note": f"max( {_fmt(max_grid)} × {_fmt(desc4)}, {_fmt(last_wk_sl/7*sl_pbs_mult)} )",
         "value": _fmt(grid_floor)},
        {"label": "PBS = round( min( bucket_days, grid_floor ) )",
         "note": f"round( min({_fmt(bucket)}, {_fmt(grid_floor)}) )",
         "value": _fmt(pbs), "highlight": True},
        {"label": "FNL_LIST",
         "note": f"upcoming={upcoming} · sku_held={sku_held} · mc={mc_listing_val or '—'} · cat6={cat6_listing_val or '—'}",
         "value": fnl_list, "highlight": True},
        {"label": "REQ", "note": req_branch,
         "value": _fmt(req), "highlight": True},
    ]
    actual = _v(row, "BAR_REQ")
    outcome = f"REQ = {_fmt(req)}   (output: {actual or '—'})"
    outcome_hi = True
    actual_num = _num(actual)
    if actual_num is not None and abs(actual_num - req) > 1:
        outcome += "   ⚠ differs — raw CSVs may be stale"
        outcome_hi = False

    return [values_stage,
            {"eyebrow": "m1 · formula replay",
             "title": "compute_barcode_req() — step by step",
             "calc": calc,
             "outcome": {"text": outcome, "highlight": outcome_hi}}]


# ---------- OPTION_REQ detailed replay ----------
def _option_req_detailed_stages(row: dict, cfg: dict) -> list[dict]:
    """Replay compute_option_req for the clicked key
    (STORE × DEPT × DISPLAY_TYPE × MRP × OPTION_LEVEL × ALLOCATION_OPTION).

    The engine's internal PBS/PO_PRCT/OPTION_PBS numbers are already written
    to option_req.csv per key — reuse them rather than re-aggregating the
    whole PO/GRC chain from scratch for every popup."""
    store = _v(row, "STORE_NAME")
    dept = _v(row, "DEPARTMENT")
    dt = _v(row, "DISPLAY_TYPE")
    mrp = _v(row, "MRP")
    opt_level = _v(row, "OPTION_LEVEL")
    alloc_opt = _v(row, "ALLOCATION_OPTION")
    spec = cfg.get("option_rules", {}) or {}

    opt_out = _load_raw("option_req.csv")
    mc_str_raw = _load_raw("option_mc_str.csv")

    out_row = _match_one(opt_out, [
        ("STORE_NAME", store), ("DEPARTMENT", dept), ("DISPLAY_TYPE", dt),
        ("MRP", mrp), ("OPTION_LEVEL", opt_level), ("ALLOCATION_OPTION", alloc_opt),
    ])
    ms_row = _match_one(mc_str_raw, [
        ("STORE_NAME", store), ("DEPT", dept), ("TABLE_TYPE", dt),
    ])

    bucket_days = int(_f(spec.get("bucket_days", 30))) or 30

    pulled = [
        {"label": "Key (grain)",
         "value": f"STORE={store} · DEPT={dept} · DT={dt} · MRP={mrp} · OPT_LVL={opt_level} · ALLOC_OPT={alloc_opt}"},
    ]
    if ms_row:
        pulled.append({"label": "MC_STR",
                       "note": "option_mc_str (= T_AUTO_MC_STR_DEPT.NEW_BGT_STR)",
                       "value": _fmt(ms_row.get("NEW_BGT_STR"))})
    else:
        pulled.append({"label": "MC_STR",
                       "note": "no option_mc_str row → MC_STR = 0 → PBS = 0",
                       "value": "0"})
    if out_row:
        pulled.append({"label": "MRP-grain PBS (sales-plan projection)",
                       "note": "6-month LY sales × bucket_weight / bucket_days",
                       "value": _fmt(out_row.get("PBS"))})
        pulled.append({"label": "PO_PRCT",
                       "note": "this option's share of its MRP grain's pending PO+GRC",
                       "value": _fmt(out_row.get("PO_PRCT"))})
        pulled.append({"label": "TTL_STK_Q / TTL_STK_Q_ADJ",
                       "note": "option_alloc_all → store/dept/display/MRP/alloc_option aggregate",
                       "value": f"{_fmt(out_row.get('TTL_STK_Q'))} / {_fmt(out_row.get('TTL_STK_Q_ADJ'))}"})

    values_stage = {
        "eyebrow": "m1 · values pulled for this key",
        "title": "Raw numbers this row's OPTION_REQ was built from",
        "calc": pulled,
    }

    pbs = _f((out_row or {}).get("PBS"))
    po_prct = _f((out_row or {}).get("PO_PRCT"))
    opt_pbs = round(pbs * po_prct)
    ttl_stk_adj = _f((out_row or {}).get("TTL_STK_Q_ADJ"))
    option_req = max(opt_pbs - ttl_stk_adj, 0.0)

    calc = [
        {"label": f"PBS (MRP grain, bucket_days={bucket_days})",
         "note": "Σ Mi × min( max(MC_STR − (i−1)×bucket_days, 0), bucket_days ) / bucket_days",
         "value": _fmt(pbs)},
        {"label": "PO_PRCT (this option's share of MRP PO+GRC)",
         "note": "PPO_GRC_QTY / MRP_PO_GRC_Q",
         "value": _fmt(po_prct, 2)},
        {"label": "OPTION_PBS = round( PBS × PO_PRCT )",
         "note": f"round( {_fmt(pbs)} × {_fmt(po_prct, 2)} )",
         "value": _fmt(opt_pbs), "highlight": True},
        {"label": "TTL_STK_Q_ADJ (stock, adjusted grain)",
         "value": _fmt(ttl_stk_adj)},
        {"label": "OPTION_REQ = max( OPTION_PBS − TTL_STK_Q_ADJ, 0 )",
         "note": f"max( {_fmt(opt_pbs)} − {_fmt(ttl_stk_adj)}, 0 )",
         "value": _fmt(option_req), "highlight": True},
    ]
    actual = _v(row, "OPTION_REQ")
    outcome = f"REQ = {_fmt(option_req)}   (output: {actual or '—'})"
    outcome_hi = True
    actual_num = _num(actual)
    if actual_num is not None and abs(actual_num - option_req) > 1:
        outcome += "   ⚠ differs — re-run OPTION engine"
        outcome_hi = False

    return [values_stage,
            {"eyebrow": "m1 · formula replay",
             "title": "compute_option_req() — step by step",
             "calc": calc,
             "outcome": {"text": outcome, "highlight": outcome_hi}}]


# ---------- SZ_REQ detailed replay ----------
def _sz_req_detailed_stages(row: dict, cfg: dict) -> list[dict]:
    """Replay compute_sz_req for the clicked key
    (STORE × ARTICLE × DISPLAY_TYPE × CAT4 × DEPT). The engine's inputs are
    just stock sums + size-contribution + ARTICLE_REQ's FNL_PBS — no formula
    constants — so the replay walks the join row-by-row."""
    store = _v(row, "STORE_NAME")
    article = _v(row, "ARTICLE_NAME")
    dt = _v(row, "DISPLAY_TYPE")
    cat4 = _v(row, "CAT4")
    dept = _v(row, "DEPARTMENT")

    sz_out = _load_raw("size_req.csv")
    alloc_sum = _load_raw("sz_alloc_summary.csv")
    size_grid = _load_raw("sz_size_grid.csv")
    art_req = _load_raw("article_req.csv")

    out_row = _match_one(sz_out, [("STORE_NAME", store), ("ARTICLE_NAME", article),
                                  ("DISPLAY_TYPE", dt), ("CAT4", cat4),
                                  ("DEPARTMENT", dept)])
    stk_row = _match_one(alloc_sum, [("STORE_NAME", store), ("ARTICLE_NAME", article),
                                      ("DISPLAY_TYPE", dt), ("CAT4", cat4),
                                      ("DEPARTMENT", dept)])
    grid_row = _match_one(size_grid, [("STORE_NAME", store), ("ARTICLE_NAME", article),
                                       ("DISPLAY_TYPE", dt), ("CAT4", cat4),
                                       ("DEPARTMENT", dept)])
    ar_row = _match_one(art_req, [("STORE_NAME", store), ("DEPARTMENT", dept),
                                   ("DISPLAY_TYPE", dt), ("ARTICLE_NAME", article)])

    pulled = [
        {"label": "Key (grain)",
         "value": f"STORE={store} · ARTICLE={article} · DT={dt} · CAT4={cat4} · DEPT={dept}"},
    ]
    if stk_row:
        pulled.append({"label": "Stock aggregates (sz_alloc_summary)",
                       "note": "STK/ADJ_STK/PACK_PEND/TO/INTR → TTL = sum",
                       "value": (f"STK={_fmt(stk_row.get('STK_Q'))} · "
                                 f"ADJ={_fmt(stk_row.get('ADJ_STK_Q'))} · "
                                 f"PRD={_fmt(stk_row.get('PACK_PEND_Q'))} · "
                                 f"TO={_fmt(stk_row.get('TO_Q'))} · "
                                 f"INTR={_fmt(stk_row.get('IN_TRANSIT_Q'))} · "
                                 f"TTL={_fmt(stk_row.get('TOTAL_Q'))}")})
    else:
        pulled.append({"label": "sz_alloc_summary",
                       "note": "no row → all stocks = 0",
                       "value": "—"})
    if grid_row:
        pulled.append({"label": "MC_CONTRIBUTION",
                       "note": "sz_size_grid (size-level share of article)",
                       "value": _fmt(grid_row.get("MC_CONTRIBUTION"))})
    else:
        pulled.append({"label": "MC_CONTRIBUTION",
                       "note": "no sz_size_grid row → 0",
                       "value": "0"})
    if ar_row:
        pulled.append({"label": "Article-level FNL_PBS",
                       "note": "article_req.csv (ARTICLE_REQ engine output)",
                       "value": _fmt(ar_row.get("FNL_PBS"))})
    else:
        pulled.append({"label": "article_req.csv",
                       "note": "no row → FNL_PBS unmatched (NaN) → SZ_REQ falls back to 0",
                       "value": "—"})

    values_stage = {
        "eyebrow": "m1 · values pulled for this key",
        "title": "Raw numbers this row's SZ_REQ was built from",
        "calc": pulled,
    }

    fnl_pbs = _f((ar_row or {}).get("FNL_PBS"))
    mc_contrib = _f((grid_row or {}).get("MC_CONTRIBUTION"))
    ttl = _f((stk_row or {}).get("TOTAL_Q"))
    sz_pbs_raw = fnl_pbs * mc_contrib
    sz_pbs = round(sz_pbs_raw, 2) if ar_row else 0.0
    sz_req_raw = max(sz_pbs_raw - ttl, 0.0) if ar_row else 0.0
    sz_req = round(sz_req_raw, 2)

    calc = [
        {"label": "FNL_PBS (article-level)",
         "note": "from article_req.csv row",
         "value": _fmt(fnl_pbs)},
        {"label": "MC_CONTRIBUTION (size share)",
         "value": _fmt(mc_contrib, 4)},
        {"label": "SZ_PBS = round( FNL_PBS × MC_CONTRIBUTION, 2 )",
         "note": f"round( {_fmt(fnl_pbs)} × {_fmt(mc_contrib, 4)}, 2 )",
         "value": _fmt(sz_pbs), "highlight": True},
        {"label": "TTL (stock)", "value": _fmt(ttl)},
        {"label": "SZ_REQ = max( SZ_PBS − TTL, 0 )",
         "note": f"max( {_fmt(sz_pbs)} − {_fmt(ttl)}, 0 )",
         "value": _fmt(sz_req), "highlight": True},
    ]
    actual = _v(row, "SZ_REQ")
    outcome = f"REQ = {_fmt(sz_req)}   (output: {actual or '—'})"
    outcome_hi = True
    actual_num = _num(actual)
    if actual_num is not None and abs(actual_num - sz_req) > 1:
        outcome += "   ⚠ differs — re-run SZ engine or ARTICLE engine upstream"
        outcome_hi = False

    return [values_stage,
            {"eyebrow": "m1 · formula replay",
             "title": "compute_sz_req() — step by step",
             "calc": calc,
             "outcome": {"text": outcome, "highlight": outcome_hi}}]


# The itemised replays below mirror the OLDER view versions. When an engine is on its
# current version (view_version != the legacy one listed here) the replay would show the
# wrong formula, so a note is shown instead — the engine output itself is Oracle-verified.
_LEGACY_VERSION = {"art_rules": "v1", "mc_rules": "v1", "mrp_rules": "v1",
                   "sparky_rules": "v1", "barcode_rules": "v2"}
_DEFAULT_VERSION = {"art_rules": "v2", "mc_rules": "v2", "mrp_rules": "v2",
                    "sparky_rules": "v2", "barcode_rules": "v3"}


def _replay_is_legacy(rules_key: str, cfg: dict) -> bool:
    legacy = _LEGACY_VERSION.get(rules_key)
    if not legacy:
        return True
    ver = str((cfg.get(rules_key, {}) or {}).get("view_version", _DEFAULT_VERSION.get(rules_key, legacy))).lower()
    return ver == legacy


# ---------- dispatch table ----------
_DETAILED_REPLAY = {
    "ARTICLE_REQ": ("art_rules",     _art_req_detailed_stages),
    "MC_REQ":      ("mc_rules",      _mc_req_detailed_stages),
    "FILL_RATE":   ("mc_rules",      _mc_req_detailed_stages),
    "MRP_REQ":     ("mrp_rules",     _mrp_req_detailed_stages),
    "SPARKY_REQ":  ("sparky_rules",  _sparky_req_detailed_stages),
    "BAR_REQ":     ("barcode_rules", _bar_req_detailed_stages),
    "OPTION_REQ":  ("option_rules",  _option_req_detailed_stages),
    "SZ_REQ":      ("sz_rules",      _sz_req_detailed_stages),
}


def _trace_requirement(row: dict, column: str, cfg: dict) -> tuple[str, list[dict], list[str]]:
    key = "mc_req" if column == "FILL_RATE" else REQ_OUT[column]
    subtitle = f"{column} — how it was calculated"
    stages = [_stage_m1_req_source(column, cfg, row)]
    # Enhanced trace: load raw CSVs for this engine, replay the formula with
    # real numbers, cross-check against the output. Only when the engine is on.
    spec = _DETAILED_REPLAY.get(column)
    if spec:
        rules_key, builder = spec
        if bool(cfg.get(rules_key, {}).get("enabled", False)) and not _replay_is_legacy(rules_key, cfg):
            ver = (cfg.get(rules_key, {}) or {}).get("view_version", "current")
            stages.append({
                "eyebrow": "m1 · formula replay",
                "title": f"{rules_key} · view version {ver}",
                "calc": [{"label": "Step-by-step replay",
                          "value": "not itemised for this view version yet",
                          "note": "the value above is the engine output (checked row-by-row against the Oracle view); "
                                  "see the rules page for the formula"}],
            })
        elif bool(cfg.get(rules_key, {}).get("enabled", False)):
            try:
                stages.extend(builder(row, cfg))
            except Exception as exc:  # never block the popup
                stages.append({
                    "eyebrow": "m1 · formula replay",
                    "title": f"{rules_key} replay skipped",
                    "calc": [{"label": "reason", "value": str(exc)[:160]}],
                })
    stages.extend([
        _stage_m2_grid(row, cfg),
        _stage_m3_filters(row, cfg),
        _stage_m5_join(column if column != "FILL_RATE" else "MC_REQ", row, cfg),
        _stage_m6_formula(row, cfg, highlight_req=(column if column in REQ_OUT else "")),
    ])
    related = ["ELIGIBLE_QTY"] + [c for c in REQ_OUT if c != column]
    return subtitle, stages, related[:6]


def _trace_eligible_qty(row: dict, cfg: dict) -> tuple[str, list[dict], list[str]]:
    subtitle = "ELIGIBLE_QTY — how it was calculated"
    contrib = _contributing_reqs(row, cfg)
    stages = []
    for req in contrib:
        stages.append(_stage_m1_req_source(req, cfg, row))
    stages.append(_stage_m2_grid(row, cfg))
    stages.append(_stage_m3_filters(row, cfg))
    for req in contrib:
        stages.append(_stage_m5_join(req, row, cfg))
    stages.append(_stage_m6_formula(row, cfg))
    return subtitle, stages, contrib


def _simple_source_stage(eyebrow: str, title: str, value: str,
                         source: str, note: str = "",
                         sql: str = "", engine: str = "") -> dict:
    calc = [{"label": "Source", "note": note or "", "value": source},
            {"label": "This row's value", "value": value or "—", "highlight": True}]
    s = {"eyebrow": eyebrow, "title": title, "calc": calc}
    if sql: s["sql"] = sql
    if engine: s["engine"] = engine
    return s


def _trace_filter(row: dict, column: str, cfg: dict) -> tuple[str, list[dict], list[str]]:
    subtitle = f"{column} — how it was set"
    if column == "CAT6_LIST":
        cat6_on = bool(cfg.get("cat6_rules", {}).get("enabled", True))
        if cat6_on:
            n = len(cfg["cat6_rules"].get("rules", []))
            m1_src = _simple_source_stage(
                eyebrow="source of cat6_filter",
                title="cat6_filter.csv built in Python",
                value=_v(row, column),
                source=f"apply_cat6_rules({n} rules)",
                note="Python engine · replaces V_CAT6_LIST",
                engine="cat6_rules")
        else:
            m1_src = _simple_source_stage(
                eyebrow="source of cat6_filter",
                title="cat6_filter.csv fetched from Oracle",
                value=_v(row, column),
                source="V_CAT6_LIST",
                note="Oracle view (direct fetch)",
                sql=cfg.get("queries", {}).get("cat6_filter", ""),
                engine="cat6_rules")
    else:
        src_key = {"MC_LISTING": "mc_listing_filter", "CLR_LIST_TAG": "clr_concept_filter"}[column]
        m1_src = _simple_source_stage(
            eyebrow=f"source of {src_key}",
            title=f"{src_key}.csv fetched from Oracle",
            value=_v(row, column),
            source=src_key,
            note="Oracle view (direct fetch)",
            sql=cfg.get("queries", {}).get(src_key, ""))
    stages = [
        m1_src,
        _stage_m2_grid(row, cfg),
        _stage_m3_filters(row, cfg, highlight=column),
        _stage_m6_formula(row, cfg),
    ]
    return subtitle, stages, ["ELIGIBLE_QTY"]


def _trace_block(row: dict, cfg: dict) -> tuple[str, list[dict], list[str]]:
    subtitle = "BLOCKED — how it was set"
    stages = [
        _simple_source_stage(
            eyebrow="source of block list",
            title="block_filter.csv fetched from Oracle",
            value=_v(row, "BLOCKED"),
            source="REPORT.t_store_item_block_list",
            note="Oracle view (direct fetch)",
            sql=cfg.get("queries", {}).get("block_filter", "")),
        _stage_m2_grid(row, cfg),
        _stage_m3_filters(row, cfg, highlight="BLOCKED"),
        _stage_m6_formula(row, cfg),
    ]
    return subtitle, stages, ["ELIGIBLE_QTY"]


def _trace_manual(row: dict, cfg: dict) -> tuple[str, list[dict], list[str]]:
    subtitle = "MANUAL_EXCLUDE — how it was set"
    stages = [
        _stage_m2_grid(row, cfg),
        _stage_m3_filters(row, cfg, highlight="MANUAL_EXCLUDE"),
        _stage_m6_formula(row, cfg),
    ]
    return subtitle, stages, ["ELIGIBLE_QTY"]


def _trace_allocation_option(row: dict, cfg: dict) -> tuple[str, list[dict], list[str]]:
    ao = cfg.get("enrichments", {}).get("allocation_option", {})
    src_col = ao.get("source_col", "OPTION_LEVEL")
    subtitle = "ALLOCATION_OPTION — how it was built"
    stages = [
        {"eyebrow": "source", "title": "Needs lifecycle + item master",
         "calc": [{"label": "Lifecycle table", "note": f"provides {src_col}",
                   "value": "T_ALLOCATION_LEVEL"},
                  {"label": "Item master", "note": "provides CATs / DEPT / MRP",
                   "value": "V_ITEM_MASTER"}]},
        {"eyebrow": "compute", "title": f"ALLOCATION_OPTION built from {src_col}",
         "calc": [{"label": src_col, "value": _v(row, src_col) or "—"},
                  {"label": "ALLOCATION_OPTION", "note": f"derived from {src_col}",
                   "value": _v(row, 'ALLOCATION_OPTION') or "—", "highlight": True}]},
        _stage_m3_filters(row, cfg),
        _stage_m5_join("OPTION_REQ", row, cfg),
        _stage_m6_formula(row, cfg),
    ]
    return subtitle, stages, [src_col, "OPTION_REQ", "ELIGIBLE_QTY"]


def _trace_enrichment_lookup(row: dict, column: str, cfg: dict,
                             source_table: str, kind: str) -> tuple[str, list[dict], list[str]]:
    subtitle = f"{column} — how it was looked up"
    stages = [
        _simple_source_stage(
            eyebrow=f"source of {source_table}",
            title=f"{source_table}.csv fetched from Oracle",
            value=_v(row, column),
            source=source_table, note=f"Oracle · {kind} table",
            sql=cfg.get("queries", {}).get(source_table, "")),
        {"eyebrow": "enrichment", "title": f"{column} joined onto grid",
         "calc": [{"label": "Lookup table", "value": f"{source_table}.csv"},
                  {"label": column, "value": _v(row, column) or "—", "highlight": True}]},
        _stage_m3_filters(row, cfg),
        _stage_m6_formula(row, cfg),
    ]
    return subtitle, stages, ["ELIGIBLE_QTY"]


def _trace_grc(row: dict, column: str, cfg: dict) -> tuple[str, list[dict], list[str]]:
    grc_on = bool(cfg.get("grc_rules", {}).get("enabled", False))
    src = "CUBE$PURCHASE" if grc_on else "V_GRC"
    note = "grc2_raw bypass (grc_rules enabled)" if grc_on else "Oracle view (direct fetch)"
    stages = [
        _simple_source_stage(
            eyebrow="source of GRC extract",
            title=f"{column} from GRC",
            value=_v(row, column),
            source=src, note=note, engine="grc_rules"),
        _stage_m2_grid(row, cfg),
        _stage_m3_filters(row, cfg),
        _stage_m6_formula(row, cfg),
    ]
    return f"{column} — how it was pulled", stages, ["ELIGIBLE_QTY"]


def _trace_store(row: dict, column: str, cfg: dict) -> tuple[str, list[dict], list[str]]:
    stages = [
        _simple_source_stage(
            eyebrow="store attribute",
            title=f"{column} from store master",
            value=_v(row, column),
            source="T_STORE_OPENING_DATE",
            note="STATUS IN (ACTIVE, UPCOMING_STORE)"),
        _stage_m2_grid(row, cfg),
        _stage_m3_filters(row, cfg),
        _stage_m6_formula(row, cfg),
    ]
    return f"{column} — store attribute", stages, ["ELIGIBLE_QTY"]


def _trace_item(row: dict, column: str, cfg: dict) -> tuple[str, list[dict], list[str]]:
    stages = [
        _simple_source_stage(
            eyebrow="item attribute",
            title=f"{column} from item master",
            value=_v(row, column),
            source="V_ITEM_MASTER",
            note="joined on ICODE = BARCODE"),
        _stage_m2_grid(row, cfg),
        _stage_m3_filters(row, cfg),
        _stage_m6_formula(row, cfg),
    ]
    return f"{column} — item attribute", stages, ["ELIGIBLE_QTY"]


def _trace_fallback(row: dict, column: str, cfg: dict) -> tuple[str, list[dict], list[str]]:
    stages = [
        {"eyebrow": "value", "title": f"{column}",
         "calc": [{"label": column, "value": _v(row, column) or "—", "highlight": True}]},
        _stage_m2_grid(row, cfg),
        _stage_m3_filters(row, cfg),
        _stage_m6_formula(row, cfg),
    ]
    return f"{column} — pipeline flow", stages, ["ELIGIBLE_QTY"]


# ===================================================================== entry ===
def build_journey(row: dict, column: str, cfg: dict) -> dict:
    """Reconstruct the complete module-by-module trail for row[column].
    Every journey walks M1 → M2 → M3 → M4 → (M5) → M6, specialized per
    column type so what each module did for THIS column is shown in detail."""
    value = _v(row, column)
    identity = _identity_chips(row)

    if column == "ELIGIBLE_QTY":
        subtitle, stages, related = _trace_eligible_qty(row, cfg)
    elif column in REQ_OUT or column == "FILL_RATE":
        subtitle, stages, related = _trace_requirement(row, column, cfg)
    elif column in FILTER_OUT:
        subtitle, stages, related = _trace_filter(row, column, cfg)
    elif column == "BLOCKED":
        subtitle, stages, related = _trace_block(row, cfg)
    elif column == "MANUAL_EXCLUDE":
        subtitle, stages, related = _trace_manual(row, cfg)
    elif column == "ALLOCATION_OPTION":
        subtitle, stages, related = _trace_allocation_option(row, cfg)
    elif column in ARTICLE_GRID_COLS:
        subtitle, stages, related = _trace_enrichment_lookup(row, column, cfg,
                                                             "article_grid", "article grid")
    elif column in LIFECYCLE_COLS:
        subtitle, stages, related = _trace_enrichment_lookup(row, column, cfg,
                                                             "lifecycle", "lifecycle")
    elif column in ("BARCODE", "GRC_Q"):
        subtitle, stages, related = _trace_grc(row, column, cfg)
    elif column in STORE_COLS:
        subtitle, stages, related = _trace_store(row, column, cfg)
    elif column in ITEM_COLS:
        subtitle, stages, related = _trace_item(row, column, cfg)
    else:
        subtitle, stages, related = _trace_fallback(row, column, cfg)

    return {
        "column": column, "value": value, "headline": column,
        "subtitle": subtitle, "identity": identity,
        "stages": stages, "related": related,
    }
