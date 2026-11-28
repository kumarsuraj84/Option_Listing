"""Per-engine fast re-runs — the backend of the "Re-run this engine → final
Excel" button that lives on each rules editor page.

The idea: once a full Module 1 → Module 7 run has happened once (so every raw
CSV is sitting in output/module1/), tweaking a single rule engine's parameters
should only re-execute THAT engine's Python compute step on the on-disk raw
data, then chain the smallest set of downstream modules needed to produce a
fresh final Excel.

Each engine has its own fast path — e.g. SPARKY/BARCODE/MC/… only need
Modules 5 → 6 → 7 after their recompute (filter outputs are untouched), while
CAT6 needs Modules 3 → 4 → 5 → 6 → 7 because it changes a system-filter table.
"""
from __future__ import annotations
from pathlib import Path

import pandas as pd

import config
from . import steps
from .pipeline_config import load_config

M1_DIR = config.OUTPUT_DIR / "module1"


def _read(name: str) -> pd.DataFrame:
    return pd.read_csv(M1_DIR / name, dtype=str, keep_default_na=False)


# ===================== individual engine computes =====================
# Each takes (cfg, emit_fn, step_no) and writes exactly ONE output CSV in
# output/module1/, matching what run_module1's inline chain-trigger branch
# would have produced. These are the EXACT same compute calls as in
# pipeline/modules.py — kept in sync here so a single engine can be re-run
# without touching Oracle or any other dataset.

def _compute_cat6(cfg, emit, step):
    rules = cfg["cat6_rules"].get("rules", []) or []
    emit(step, "Apply CAT6 rules", "running", detail=f"{len(rules)} rules")
    base = _read("cat6_rule_base.csv")
    df = steps.apply_cat6_rules(base, cfg["cat6_rules"])
    df.to_csv(M1_DIR / "cat6_filter.csv", index=False)
    y = int((df["CAT6_LIST"] == "Y").sum()) if "CAT6_LIST" in df else 0
    emit(step, "Apply CAT6 rules", "done", rows=len(df),
         detail=f"cat6_filter.csv · {y} Y / {len(df)-y} N")


def _compute_sparky(cfg, emit, step):
    emit(step, "Compute SPARKY_REQ", "running", detail="using cached raw sparky inputs")
    if str(cfg["sparky_rules"].get("view_version", "v2")).lower() != "v1":
        sm = _read("store_master.csv")
        art_base = steps.compute_art_req_base(
            _read("art_alloc_raw.csv"), _read("art_wk_str.csv"), _read("art_peak_summer.csv"),
            _read("art_sl_tgt.csv"), _read("art_last_4wk_sl.csv"), _read("art_v3_surge.csv"),
            sm, cfg["sparky_rules"])
        df = steps.compute_sparky_req_v2(art_base, sm, _read("sparky_item_base.csv"),
                                         _read("sparky_ytd.csv"), _read("sparky_stock_v2.csv"),
                                         cfg["sparky_rules"])
        df.to_csv(M1_DIR / "sparky_req.csv", index=False)
        emit(step, "Compute SPARKY_REQ", "done", rows=len(df), detail="sparky_req.csv")
        return
    sales = _read("sparky_sales_raw.csv")
    stock = _read("sparky_stock.csv")
    item_mv = _read("sparky_item_mv.csv")
    sm = _read("store_master.csv")
    df = steps.compute_sparky_req(sales, stock, item_mv, sm, cfg["sparky_rules"])
    df.to_csv(M1_DIR / "sparky_req.csv", index=False)
    emit(step, "Compute SPARKY_REQ", "done", rows=len(df), detail="sparky_req.csv")


def _compute_barcode(cfg, emit, step):
    emit(step, "Compute BARCODE_REQ", "running", detail="using cached raw barcode inputs")
    stock_raw = _read("barcode_stock_raw.csv")
    alloc_raw = _read("barcode_alloc_raw.csv")
    last_wk_sl = _read("barcode_last_wk_sl.csv")
    sku_hold = _read("barcode_sku_hold.csv")
    item_hold = _read("block_filter.csv")
    mc_hold = _read("mc_listing_filter.csv")
    cat6_hold = _read("cat6_filter.csv")
    article_grid = _read("article_grid.csv")
    sm = _read("store_master.csv")
    df = steps.compute_barcode_req_auto(
        stock_raw, alloc_raw, last_wk_sl, sku_hold, item_hold, mc_hold,
        cat6_hold, article_grid, sm, cfg["barcode_rules"],
        big_size=_read("barcode_big_size.csv"))
    df.to_csv(M1_DIR / "barcode_req.csv", index=False)
    emit(step, "Compute BARCODE_REQ", "done", rows=len(df), detail="barcode_req.csv")


def _compute_mc(cfg, emit, step):
    emit(step, "Compute MC_REQ", "running", detail="using cached raw mc inputs")
    df = steps.compute_mc_req_auto(
        _read("mc_alloc_raw.csv"), _read("mc_wk_str.csv"), _read("mc_peak_summer.csv"),
        _read("mc_sl_tgt.csv"), _read("mc_last_4wk_sl.csv"), _read("mc_mdq.csv"),
        _read("mc_v3_surge.csv"), _read("store_master.csv"), cfg["mc_rules"],
        achv_grid=_read("mc_achv_grid.csv"), aw_surge=_read("mc_aw_surge.csv"), ros=_read("mc_ros.csv"))
    df.to_csv(M1_DIR / "mc_req.csv", index=False)
    emit(step, "Compute MC_REQ", "done", rows=len(df), detail="mc_req.csv")


def _compute_option(cfg, emit, step):
    emit(step, "Compute OPTION_REQ", "running", detail="using cached raw option inputs")
    df = steps.compute_option_req(
        _read("option_alloc_level.csv"), _read("option_ppo_raw.csv"),
        _read("option_grc_raw.csv"), _read("option_item_mv.csv"),
        _read("option_mc_str.csv"), _read("option_ly_sales.csv"),
        _read("option_alloc_all.csv"), _read("store_master.csv"), cfg["option_rules"])
    df.to_csv(M1_DIR / "option_req.csv", index=False)
    emit(step, "Compute OPTION_REQ", "done", rows=len(df), detail="option_req.csv")


def _compute_article(cfg, emit, step):
    emit(step, "Compute ARTICLE_REQ", "running", detail="using cached raw article inputs")
    if str(cfg["art_rules"].get("view_version", "v2")).lower() == "v1":
        df = steps.compute_art_req(
            _read("art_alloc_raw.csv"), _read("art_wk_str.csv"),
            _read("art_peak_summer.csv"), _read("art_sl_tgt.csv"),
            _read("art_last_4wk_sl.csv"), _read("art_v3_surge.csv"),
            _read("store_master.csv"), cfg["art_rules"])
    else:
        df = steps.compute_art_req_v2(
            _read("art_alloc_raw.csv"), _read("art_sl_tgt.csv"),
            _read("art_last_4wk_sl.csv"), _read("art_v3_surge.csv"),
            _read("art_achv_grid.csv"), _read("art_aw_surge.csv"),
            _read("store_master.csv"), cfg["art_rules"])
    df.to_csv(M1_DIR / "article_req.csv", index=False)
    emit(step, "Compute ARTICLE_REQ", "done", rows=len(df), detail="article_req.csv")


def _compute_mrp(cfg, emit, step):
    emit(step, "Compute MRP_REQ", "running", detail="using cached raw mrp inputs")
    df = steps.compute_mrp_req_auto(
        _read("mrp_alloc_raw.csv"), _read("mrp_sl_tgt.csv"),
        _read("mrp_last_4wk_sl.csv"), _read("store_master.csv"), cfg["mrp_rules"])
    df.to_csv(M1_DIR / "mrp_req.csv", index=False)
    emit(step, "Compute MRP_REQ", "done", rows=len(df), detail="mrp_req.csv")


def _compute_sz(cfg, emit, step):
    emit(step, "Compute SZ_REQ", "running",
         detail="using cached raw sz inputs + current article_req.csv")
    art_req_path = M1_DIR / "article_req.csv"
    if not art_req_path.exists():
        raise RuntimeError("SZ_REQ engine needs article_req.csv on disk — run a full "
                           "Module 1 first (or re-run the ARTICLE_REQ engine).")
    df = steps.compute_sz_req(
        _read("sz_alloc_summary.csv"), _read("sz_store_base.csv"),
        _read("sz_size_grid.csv"), pd.read_csv(art_req_path, dtype=str, keep_default_na=False))
    df.to_csv(M1_DIR / "size_req.csv", index=False)
    emit(step, "Compute SZ_REQ", "done", rows=len(df), detail="size_req.csv")


# ===================== engine registry =====================
# "then_modules" is the smallest set of downstream modules needed to produce
# a fresh final Excel after this engine's output changed. For SPARKY/BARCODE/
# MC/OPTION/ART/MRP/SZ, the base.csv on disk from the previous run stays
# valid (none of those outputs feeds a filter), so we skip straight to
# Module 5 (requirement joins) → Module 6 (eligible qty) → Module 7 (sort).
# For CAT6, cat6_filter changes → Module 3 must re-annotate → Module 4 must
# recompute PASS and re-slice base.csv → then 5, 6, 7.
ENGINES = {
    "cat6_rules": {
        "label": "CAT6 rules",
        "compute": _compute_cat6,
        "requires": ["cat6_rule_base.csv"],
        "then_modules": ["3", "4", "5", "6", "7"],
    },
    "sparky_rules": {
        "label": "SPARKY_REQ rules",
        "compute": _compute_sparky,
        "requires": ["sparky_item_base.csv", "sparky_ytd.csv", "sparky_stock_v2.csv",
                     "art_alloc_raw.csv", "art_wk_str.csv", "art_peak_summer.csv", "art_sl_tgt.csv",
                     "art_last_4wk_sl.csv", "art_v3_surge.csv", "store_master.csv"],
        "then_modules": ["5", "6", "7"],
    },
    "barcode_rules": {
        "label": "BARCODE_REQ rules",
        "compute": _compute_barcode,
        "requires": ["barcode_stock_raw.csv", "barcode_alloc_raw.csv",
                     "barcode_last_wk_sl.csv", "barcode_sku_hold.csv", "barcode_big_size.csv",
                     "block_filter.csv", "mc_listing_filter.csv",
                     "cat6_filter.csv", "article_grid.csv", "store_master.csv"],
        "then_modules": ["5", "6", "7"],
    },
    "mc_rules": {
        "label": "MC_REQ rules",
        "compute": _compute_mc,
        "requires": ["mc_alloc_raw.csv", "mc_wk_str.csv", "mc_peak_summer.csv",
                     "mc_sl_tgt.csv", "mc_last_4wk_sl.csv", "mc_mdq.csv",
                     "mc_v3_surge.csv", "store_master.csv"],
        "then_modules": ["5", "6", "7"],
    },
    "option_rules": {
        "label": "OPTION_REQ rules",
        "compute": _compute_option,
        "requires": ["option_alloc_level.csv", "option_ppo_raw.csv",
                     "option_grc_raw.csv", "option_item_mv.csv",
                     "option_mc_str.csv", "option_ly_sales.csv",
                     "option_alloc_all.csv", "store_master.csv"],
        "then_modules": ["5", "6", "7"],
    },
    "art_rules": {
        "label": "ARTICLE_REQ rules",
        "compute": _compute_article,
        "requires": ["art_alloc_raw.csv", "art_wk_str.csv",
                     "art_peak_summer.csv", "art_sl_tgt.csv",
                     "art_last_4wk_sl.csv", "art_v3_surge.csv",
                     "art_achv_grid.csv", "art_aw_surge.csv",
                     "store_master.csv"],
        "then_modules": ["5", "6", "7"],
    },
    "mrp_rules": {
        "label": "MRP_REQ rules",
        "compute": _compute_mrp,
        "requires": ["mrp_alloc_raw.csv", "mrp_sl_tgt.csv",
                     "mrp_last_4wk_sl.csv", "store_master.csv"],
        "then_modules": ["5", "6", "7"],
    },
    "sz_rules": {
        "label": "SZ_REQ rules",
        "compute": _compute_sz,
        "requires": ["sz_alloc_summary.csv", "sz_store_base.csv",
                     "sz_size_grid.csv", "article_req.csv"],
        "then_modules": ["5", "6", "7"],
    },
}


def missing_prereqs(engine_key: str) -> list[str]:
    """Return any required raw CSVs that aren't on disk — the engine-rerun
    shortcut only works after a full Module 1 run has produced them."""
    spec = ENGINES.get(engine_key)
    if not spec:
        return []
    return [name for name in spec["requires"] if not (M1_DIR / name).exists()]


# Compute order when several engines run together: an engine must come after
# anything whose output file it reads (barcode reads cat6_filter.csv, sz reads
# article_req.csv).
ENGINE_ORDER = ["cat6_rules", "barcode_rules", "mc_rules", "option_rules",
                "art_rules", "mrp_rules", "sparky_rules", "sz_rules"]
# Changing X also invalidates these engines' outputs.
ENGINE_DEPENDENTS = {"cat6_rules": ["barcode_rules"], "art_rules": ["sz_rules"]}


def plan_engines(config_keys: list[str]) -> dict:
    """Turn the config sections whose parameters changed into an ordered engine
    list. `skipped` = changed sections that have no fast path (e.g. the
    chain-2 / base-view engines that shape Module 1's raw tables)."""
    wanted = {k for k in config_keys if k in ENGINES}
    skipped = sorted(k for k in config_keys if k not in ENGINES)
    for k in list(wanted):
        wanted.update(ENGINE_DEPENDENTS.get(k, []))
    ordered = [k for k in ENGINE_ORDER if k in wanted]
    mods = ["3", "4", "5", "6", "7"] if "cat6_rules" in wanted else ["5", "6", "7"]
    return {"engines": ordered, "skipped": skipped, "modules": mods,
            "added": sorted(wanted - {k for k in config_keys if k in ENGINES})}


def rerun_engines_chain(emit, engine_keys: list[str],
                        manual_filters: list[dict] | None = None) -> list[dict]:
    """Recompute several engines once each (dependency order), then run the
    union of their downstream modules ONCE — one final Excel at the end."""
    from .modules import MODULES

    plan = plan_engines(engine_keys)
    engines = plan["engines"]
    if not engines:
        raise ValueError("no re-runnable engines in the request")
    for k in engines:
        missing = missing_prereqs(k)
        if missing:
            raise RuntimeError(
                f"Can't re-run {ENGINES[k]['label']} — raw files missing from "
                f"output/module1/: {', '.join(missing)}. Run a full Module 1 first.")

    cfg = load_config()
    step = 0
    for k in engines:
        step += 1
        ENGINES[k]["compute"](cfg, emit, step)

    files: list[dict] = []
    for mod_id in plan["modules"]:
        mod = MODULES[mod_id]
        step += 1
        emit(step, f"Module {mod_id} · {mod['name']}", "running", detail="chained from engine re-run")
        kwargs = {}
        if "manual_filters" in mod["params"]:
            kwargs["manual_filters"] = manual_filters or []
        def _sink(*a, **kw): pass
        result = mod["func"](_sink, **kwargs)
        if result:
            files = result
        rows = sum((f.get("rows") or 0) for f in (result or []))
        emit(step, f"Module {mod_id} · {mod['name']}", "done",
             rows=rows if rows else None, detail=result[-1]["name"] if result else "(no output)")
    return files


def rerun_engine_chain(emit, engine_key: str,
                       manual_filters: list[dict] | None = None) -> list[dict]:
    """Run one engine's compute, then chain its needed downstream modules.

    emit(step, name, status, **extra) is called with monotonically-increasing
    step numbers so the frontend can render a single progress list.
    """
    from .modules import MODULES  # local import avoids a circular dep at module load

    spec = ENGINES.get(engine_key)
    if not spec:
        raise ValueError(f"unknown engine_key: {engine_key}")

    missing = missing_prereqs(engine_key)
    if missing:
        raise RuntimeError(
            f"Can't re-run {spec['label']} — these raw files are missing from "
            f"output/module1/: {', '.join(missing)}. "
            f"Run a full Module 1 first (any source), then come back here.")

    cfg = load_config()
    step = [0]

    # 1 — the engine recompute itself. Compute functions take the emit used
    # by the rest of the pipeline (step, name, status, **extra), and we pass
    # them a step number we own so running/done events pair up cleanly.
    step[0] += 1
    spec["compute"](cfg, emit, step[0])

    # 2 … N — chain the downstream modules. Each becomes ONE step in the
    # top-level progress list (its inner emits are discarded).
    files: list[dict] = []
    for mod_id in spec["then_modules"]:
        mod = MODULES[mod_id]
        step[0] += 1
        emit(step[0], f"Module {mod_id} · {mod['name']}", "running",
             detail="chained from engine re-run")
        kwargs = {}
        if "manual_filters" in mod["params"]:
            # Engine re-run shortcut always applies ZERO manual filters.
            # If the user needs manual filters, they should use the Create
            # Allocation flow instead — surfaced in the UI's info line.
            kwargs["manual_filters"] = manual_filters or []
        # Discard the inner module's own emits — each downstream module
        # becomes one step in our top-level progress list.
        def _sink(*a, **kw): pass
        result = mod["func"](_sink, **kwargs)
        if result:
            files = result
        rows = sum((f.get("rows") or 0) for f in (result or []))
        last_name = result[-1]["name"] if result else "(no output)"
        emit(step[0], f"Module {mod_id} · {mod['name']}", "done",
             rows=rows if rows else None, detail=last_name)

    return files
