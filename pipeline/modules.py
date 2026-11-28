"""Six independent modules. Each writes to output/module<N>/ and
reads from the previous module's output on disk.

M1 → fetch all raw data (respects per-dataset source_mode override)
M2 → build BARCODE × STORE grid, enrich with lifecycle / article grid,
     compute ALLOCATION_OPTION
M3 → annotate system filters (CAT6 / MC / CLR / Block)
M4 → apply manual filters, compute PASS, save base.csv + full_grid.csv
M5 → join 8 requirement tables (each enable/disable + editable join cols)
M6 → compute ELIGIBLE_QTY per config formula, round to 2dp, export Excel

All modules re-load pipeline_config.json on every run — an edit + save takes
effect on the next Run click, no restart needed for config-only changes.
"""
from __future__ import annotations
from pathlib import Path
from datetime import datetime
import pandas as pd

import config
from . import steps
from .data_source import DataSource
from .pipeline_config import load_config


M1_DIR = config.OUTPUT_DIR / "module1"
M2_DIR = config.OUTPUT_DIR / "module2"
M3_DIR = config.OUTPUT_DIR / "module3"
M4_DIR = config.OUTPUT_DIR / "module4"
M5_DIR = config.OUTPUT_DIR / "module5"
M6_DIR = config.OUTPUT_DIR / "module6"
for d in (M1_DIR, M2_DIR, M3_DIR, M4_DIR, M5_DIR, M6_DIR):
    d.mkdir(parents=True, exist_ok=True)


# Names line up with DataSource methods.
M1_DATASETS = [
    ("grc",              "grc.csv"),
    ("grc2_raw",         "grc2_raw.csv"),
    ("store_master",     "store_master.csv"),
    ("item_master",      "item_master.csv"),
    ("alloc_base_raw",    "alloc_base_raw.csv"),
    ("alloc_td_sto_raw",  "alloc_td_sto_raw.csv"),
    ("alloc_item_mv",     "alloc_item_mv.csv"),
    ("wh_stk_report_raw", "wh_stk_report_raw.csv"),
    ("wh_item_mv",        "wh_item_mv.csv"),
    ("wk_sl_icode_sales_raw", "wk_sl_icode_sales_raw.csv"),
    ("wk_sl_icode_item_mv",   "wk_sl_icode_item_mv.csv"),
    ("block_list_raw",    "block_list_raw.csv"),
    ("cat6_filter",      "cat6_filter.csv"),
    ("cat6_rule_base",   "cat6_rule_base.csv"),
    ("mc_listing_filter","mc_listing_filter.csv"),
    ("block_filter",     "block_filter.csv"),
    ("clr_concept_filter","clr_concept_filter.csv"),
    ("lifecycle",        "lifecycle.csv"),
    ("article_grid",     "article_grid.csv"),
    ("barcode_req",      "barcode_req.csv"),
    ("barcode_stock_raw","barcode_stock_raw.csv"),
    ("barcode_alloc_raw","barcode_alloc_raw.csv"),
    ("barcode_last_wk_sl","barcode_last_wk_sl.csv"),
    ("barcode_sku_hold", "barcode_sku_hold.csv"),
    ("barcode_big_size", "barcode_big_size.csv"),
    ("mc_req",           "mc_req.csv"),
    ("mc2_proj_raw",         "mc2_proj_raw.csv"),
    ("mc2_mc_str",           "mc2_mc_str.csv"),
    ("mc2_st_stk_raw",       "mc2_st_stk_raw.csv"),
    ("mc2_store_mstr_raw",   "mc2_store_mstr_raw.csv"),
    ("mc2_tgt_raw",          "mc2_tgt_raw.csv"),
    ("mc2_sale_raw",         "mc2_sale_raw.csv"),
    ("mc2_last4wk_sales_raw","mc2_last4wk_sales_raw.csv"),
    ("mc2_last4wk_item_mv",  "mc2_last4wk_item_mv.csv"),
    ("mc_alloc_raw",     "mc_alloc_raw.csv"),
    ("mc_wk_str",        "mc_wk_str.csv"),
    ("mc_peak_summer",   "mc_peak_summer.csv"),
    ("mc_sl_tgt",        "mc_sl_tgt.csv"),
    ("mc_last_4wk_sl",   "mc_last_4wk_sl.csv"),
    ("mc_mdq",           "mc_mdq.csv"),
    ("mc_v3_surge",      "mc_v3_surge.csv"),
    ("mc_achv_grid",     "mc_achv_grid.csv"),
    ("mc_aw_surge",      "mc_aw_surge.csv"),
    ("mc_ros",           "mc_ros.csv"),
    ("article_req",      "article_req.csv"),
    ("a2_proj_raw",         "a2_proj_raw.csv"),
    ("a2_mc_str",           "a2_mc_str.csv"),
    ("a2_st_stk_raw",       "a2_st_stk_raw.csv"),
    ("a2_store_mstr_raw",   "a2_store_mstr_raw.csv"),
    ("a2_tgt_raw",          "a2_tgt_raw.csv"),
    ("a2_sale_raw",         "a2_sale_raw.csv"),
    ("a2_last4wk_sales_raw","a2_last4wk_sales_raw.csv"),
    ("a2_last4wk_item_mv",  "a2_last4wk_item_mv.csv"),
    ("art_alloc_raw",     "art_alloc_raw.csv"),
    ("art_wk_str",        "art_wk_str.csv"),
    ("art_peak_summer",   "art_peak_summer.csv"),
    ("art_sl_tgt",        "art_sl_tgt.csv"),
    ("art_last_4wk_sl",   "art_last_4wk_sl.csv"),
    ("art_v3_surge",      "art_v3_surge.csv"),
    ("art_achv_grid",     "art_achv_grid.csv"),
    ("art_aw_surge",      "art_aw_surge.csv"),
    ("mrp_req",          "mrp_req.csv"),
    ("mrp2_proj_raw",         "mrp2_proj_raw.csv"),
    ("mrp2_mc_str",           "mrp2_mc_str.csv"),
    ("mrp2_st_stk_raw",       "mrp2_st_stk_raw.csv"),
    ("mrp2_store_mstr_raw",   "mrp2_store_mstr_raw.csv"),
    ("mrp2_tgt_raw",          "mrp2_tgt_raw.csv"),
    ("mrp2_sale_raw",         "mrp2_sale_raw.csv"),
    ("mrp2_last4wk_sales_raw","mrp2_last4wk_sales_raw.csv"),
    ("mrp2_last4wk_item_mv",  "mrp2_last4wk_item_mv.csv"),
    ("mrp_alloc_raw",     "mrp_alloc_raw.csv"),
    ("mrp_sl_tgt",        "mrp_sl_tgt.csv"),
    ("mrp_last_4wk_sl",   "mrp_last_4wk_sl.csv"),
    ("option_req",       "option_req.csv"),
    ("alloc_level_item_raw", "alloc_level_item_raw.csv"),
    ("alloc_level_tgt_raw",  "alloc_level_tgt_raw.csv"),
    ("option_alloc_level","option_alloc_level.csv"),
    ("option_ppo_raw",   "option_ppo_raw.csv"),
    ("option_grc_raw",   "option_grc_raw.csv"),
    ("option_item_mv",   "option_item_mv.csv"),
    ("option_mc_str",    "option_mc_str.csv"),
    ("option_ly_sales",  "option_ly_sales.csv"),
    ("option_alloc_all", "option_alloc_all.csv"),
    ("sparky_req",       "sparky_req.csv"),
    ("sparky_sales_raw", "sparky_sales_raw.csv"),
    ("sparky_stock",     "sparky_stock.csv"),
    ("sparky_item_mv",   "sparky_item_mv.csv"),
    ("sparky_item_base", "sparky_item_base.csv"),
    ("sparky_ytd",       "sparky_ytd.csv"),
    ("sparky_stock_v2",  "sparky_stock_v2.csv"),
    ("size_req",         "size_req.csv"),
    ("sz_alloc_summary",  "sz_alloc_summary.csv"),
    ("sz_store_base",     "sz_store_base.csv"),
    ("sz_size_grid",      "sz_size_grid.csv"),
    ("table_req",        "table_req.csv"),
]

# Fixed order in which requirement joins run in Module 5.
REQUIREMENT_KEYS = [
    "barcode_req", "mc_req", "article_req", "mrp_req",
    "option_req",  "sparky_req", "size_req", "table_req",
]


def _read_csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def _spec_to_pairs(spec: dict) -> list[tuple[str, str]]:
    return [(m["grid_col"], m["ref_col"]) for m in (spec.get("match") or [])]



# ---- which Module 1 datasets are active under the current config toggles ----
_MC_RAW = ("mc_alloc_raw", "mc_wk_str", "mc_peak_summer", "mc_sl_tgt", "mc_last_4wk_sl",
           "mc_mdq", "mc_v3_surge", "mc_achv_grid", "mc_aw_surge", "mc_ros")
_OPTION_RAW = ("option_alloc_level", "option_ppo_raw", "option_grc_raw", "option_item_mv",
               "option_mc_str", "option_ly_sales", "option_alloc_all")
_ART_RAW = ("art_alloc_raw", "art_wk_str", "art_peak_summer", "art_sl_tgt", "art_last_4wk_sl",
            "art_v3_surge", "art_achv_grid", "art_aw_surge")
_ALLOC_RAW = ("alloc_base_raw", "alloc_td_sto_raw", "alloc_item_mv")
_WH_RAW = ("wh_stk_report_raw", "wh_item_mv")
_WKSL_RAW = ("wk_sl_icode_sales_raw", "wk_sl_icode_item_mv")
_MRP_RAW = ("mrp_alloc_raw", "mrp_sl_tgt", "mrp_last_4wk_sl")
_SZ_RAW = ("sz_alloc_summary", "sz_store_base", "sz_size_grid")
_ART2_RAW = ("a2_proj_raw", "a2_mc_str", "a2_st_stk_raw", "a2_store_mstr_raw",
             "a2_tgt_raw", "a2_sale_raw", "a2_last4wk_sales_raw", "a2_last4wk_item_mv")
_MC2_RAW = tuple(k.replace("a2_", "mc2_") for k in _ART2_RAW)
_MRP2_RAW = tuple(k.replace("a2_", "mrp2_") for k in _ART2_RAW)
_ALLOC_LEVEL_RAW = ("alloc_level_item_raw", "alloc_level_tgt_raw")
_BARCODE_RAW = ("barcode_stock_raw", "barcode_alloc_raw", "barcode_last_wk_sl",
                "barcode_sku_hold", "barcode_big_size")


def _m1_skipped(name: str, cfg: dict) -> bool:
    """True when `name` is not fetched under the current rules toggles."""
    on = lambda k, d=False: bool(cfg.get(k, {}).get("enabled", d))
    sparky_on = on("sparky_rules")
    sparky_v2 = str(cfg.get("sparky_rules", {}).get("view_version", "v2")).lower() != "v1"
    if name == "grc":            return on("grc_rules")
    if name == "grc2_raw":       return not on("grc_rules")
    if name == "cat6_filter":    return on("cat6_rules", True)
    if name == "cat6_rule_base": return not on("cat6_rules", True)
    if name == "sparky_req":     return sparky_on
    if name in ("sparky_sales_raw", "sparky_stock", "sparky_item_mv"):
        return (not sparky_on) or sparky_v2
    if name in ("sparky_item_base", "sparky_ytd", "sparky_stock_v2"):
        return not (sparky_on and sparky_v2)
    if name == "option_req":     return on("option_rules")
    if name in _OPTION_RAW:      return not on("option_rules")
    if name == "mc_req":         return on("mc_rules")
    if name in _MC_RAW:          return not on("mc_rules")
    if name == "barcode_req":    return on("barcode_rules")
    if name in _BARCODE_RAW:     return not on("barcode_rules")
    if name == "article_req":    return on("art_rules")
    if name in _ART_RAW:         return not (on("art_rules") or (sparky_on and sparky_v2))
    if name == "mrp_req":        return on("mrp_rules")
    if name in _MRP_RAW:         return not on("mrp_rules")
    if name == "size_req":       return on("sz_rules")
    if name in _SZ_RAW:          return not on("sz_rules")
    if name in _ALLOC_RAW:       return not on("alloc_rules")
    if name in _WH_RAW:          return not on("wh_stock_rules")
    if name in _WKSL_RAW:        return not on("wk_sl_icode_rules")
    if name == "block_list_raw": return not on("block_list_rules")
    if name in _ART2_RAW:        return not on("art2_rules")
    if name in _MC2_RAW:         return not on("mc2_rules")
    if name in _MRP2_RAW:        return not on("mrp2_rules")
    if name in _ALLOC_LEVEL_RAW: return not on("alloc_level_rules")
    return False


# Groups shown in the Module 1 panel. A group run fetches every active dataset of
# the group, which also triggers the Python computation of that requirement.
M1_GROUPS = [
    ("base",    "Base views (shared by several requirements)",
        list(_ALLOC_RAW) + list(_WH_RAW) + list(_WKSL_RAW) + ["block_list_raw"]),
    ("masters", "Masters, GRC and filters",
        ["grc", "grc2_raw", "store_master", "item_master", "cat6_filter", "cat6_rule_base",
         "mc_listing_filter", "block_filter", "clr_concept_filter", "lifecycle", "article_grid"]),
    ("barcode_req", "Barcode requirement (BAR_REQ)", ["barcode_req"] + list(_BARCODE_RAW)),
    ("mc_req",      "MC requirement (MC_REQ)", ["mc_req"] + list(_MC2_RAW) + list(_MC_RAW)),
    ("article_req", "Article requirement (ARTICLE_REQ)", ["article_req"] + list(_ART2_RAW) + list(_ART_RAW)),
    ("mrp_req",     "MRP requirement (MRP_REQ)", ["mrp_req"] + list(_MRP2_RAW) + list(_MRP_RAW)),
    ("option_req",  "Option requirement (OPTION_REQ)",
        ["option_req"] + list(_ALLOC_LEVEL_RAW) + list(_OPTION_RAW)),
    ("sparky_req",  "Sparky requirement (SPARKY_REQ)",
        ["sparky_req", "sparky_sales_raw", "sparky_stock", "sparky_item_mv",
         "sparky_item_base", "sparky_ytd", "sparky_stock_v2"]),
    ("size_req",    "Size requirement (SZ_REQ)", ["size_req"] + list(_SZ_RAW)),
    ("table_req",   "Table requirement (TABLE_REQ)", ["table_req"]),
]


def m1_dataset_overview() -> list[dict]:
    """Groups of Module 1 datasets with their active flag and file status."""
    import datetime as _dt
    cfg = load_config()
    files = dict(M1_DATASETS)
    out = []
    for gid, label, names in M1_GROUPS:
        items = []
        for n in names:
            f = files.get(n)
            if not f:
                continue
            path = M1_DIR / f
            item = {"name": n, "file": f, "active": not _m1_skipped(n, cfg), "exists": path.exists()}
            if path.exists():
                st = path.stat()
                item["size"] = st.st_size
                item["modified"] = _dt.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
            items.append(item)
        out.append({"id": gid, "label": label, "datasets": items})
    return out


def m1_preview(file: str, n: int = 15) -> dict:
    """First rows of a Module 1 CSV plus row count and numeric totals."""
    names = {f for _, f in M1_DATASETS}
    if file not in names:
        raise ValueError("unknown file")
    path = M1_DIR / file
    if not path.exists():
        raise FileNotFoundError(file)
    rows = 0
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 22):
            rows += chunk.count(b"\n")
    rows = max(0, rows - 1)
    head = pd.read_csv(path, dtype=str, keep_default_na=False, nrows=n)
    totals = {}
    if path.stat().st_size < 80_000_000 and rows:
        df = pd.read_csv(path, dtype=str, keep_default_na=False)
        for c in df.columns:
            cu = c.upper()
            if cu in ("REQ", "GRC_Q", "ELIGIBLE_QTY") or cu.endswith("_REQ"):
                v = pd.to_numeric(df[c], errors="coerce")
                totals[c] = {"sum": float(v.sum()), "positive": int((v > 0).sum()), "blank": int(v.isna().sum())}
    return {"file": file, "rows": rows, "columns": list(head.columns),
            "sample": head.values.tolist(), "totals": totals}


# ================= Module 1 =================
def run_module1(emit, source_mode: str, reuse_cache: bool = False, only: list | None = None) -> list[dict]:
    """Fetch every raw dataset and save each to output/module1/*.csv.
    Honors per-dataset source_mode override from pipeline_config.json.

    Special-cases `cat6_filter`: when config.cat6_rules.enabled is True, the
    simple `cat6_rule_base` cross-join is fetched and the rules engine emits
    cat6_filter.csv in Python (no dependency on the Oracle view's CASE).

    Special-cases `sparky_req` the same way: when config.sparky_rules.enabled
    is True, the 3 raw tables (sparky_sales_raw, sparky_stock, sparky_item_mv)
    are fetched instead of the sparky_req view, and the rules engine emits
    sparky_req.csv in Python (replicates V_SPARKY_PBS_REQ).

    Special-cases `barcode_req` the same way: when config.barcode_rules.enabled
    is True, the 4 raw tables (barcode_stock_raw, barcode_alloc_raw,
    barcode_last_wk_sl, barcode_sku_hold) are fetched instead of the
    barcode_req view — reusing block_filter/mc_listing_filter/cat6_filter/
    article_grid already fetched above — and the rules engine emits
    barcode_req.csv in Python (replicates V_BARCODE_REQ_APPS_GRC_V2).

    Special-cases `mc_req` the same way: when config.mc_rules.enabled is True,
    7 raw tables (mc_alloc_raw, mc_wk_str, mc_peak_summer, mc_sl_tgt,
    mc_last_4wk_sl, mc_mdq, mc_v3_surge) are fetched instead of the mc_req
    view, and the rules engine emits mc_req.csv in Python (replicates
    V_MC_REQ_APPS_2's REQ + FILL_RATE — its purely-cosmetic output columns
    are intentionally not replicated, see compute_mc_req's docstring).

    Special-cases `option_req` the same way: when config.option_rules.enabled
    is True, 7 raw tables (option_alloc_level, option_ppo_raw, option_grc_raw,
    option_item_mv, option_mc_str, option_ly_sales, option_alloc_all) are
    fetched instead of the option_req view, and the rules engine emits
    option_req.csv in Python (replicates V_OPTION_REQ_APPS).

    Special-cases `article_req` the same way: when config.art_rules.enabled
    is True, 6 raw tables (art_alloc_raw, art_wk_str, art_peak_summer,
    art_sl_tgt, art_last_4wk_sl, art_v3_surge) are fetched instead of the
    article_req view, and the rules engine emits article_req.csv in Python
    (replicates V_ART_REQ_APPS's REQ + FILL_RATE).

    Special-cases `mrp_req` the same way: when config.mrp_rules.enabled is
    True, 3 raw tables (mrp_alloc_raw, mrp_sl_tgt, mrp_last_4wk_sl) are
    fetched instead of the mrp_req view, and the rules engine emits
    mrp_req.csv in Python (replicates V_MRP_REQ_APPS's REQ + FILL_RATE).

    Special-cases `size_req` the same way: when config.sz_rules.enabled is
    True, 3 raw tables (sz_alloc_summary, sz_store_base, sz_size_grid) are
    fetched instead of the size_req view, and the rules engine emits
    size_req.csv in Python (replicates V_SZ_REQ_APPS) — composed on top of
    article_req.csv, already on disk from earlier in this same run.

    Base-view rules engines (alloc_rules / wh_stock_rules / wk_sl_icode_rules
    / block_list_rules): unlike every rules engine above, these don't gate a
    `_req` view — they gate the 4 leaf Oracle views (V_ALLOCATION, V_WH_STOCK,
    V_LAST_4WK_SL_ST_ICODE, V_STORE_ICODE_BLOCK_LIST) that sparky_stock /
    barcode_stock_raw / barcode_alloc_raw / barcode_last_wk_sl /
    barcode_sku_hold themselves read from. Each is computed early (right
    after item_master) so it's ready before barcode_req's/sparky_req's own
    raw-fetch steps run; when its toggle is on, those 5 datasets are DERIVED
    from the computed result (steps.derive_*) instead of a fresh Oracle
    SELECT, applying the same WHERE/column-subset each original query used.
    """
    cfg = load_config()
    grc_rules_on     = cfg.get("grc_rules", {}).get("enabled", False)
    cat6_rules_on    = cfg.get("cat6_rules", {}).get("enabled", True)
    sparky_rules_on  = cfg.get("sparky_rules", {}).get("enabled", False)
    sparky_v2        = str(cfg.get("sparky_rules", {}).get("view_version", "v2")).lower() != "v1"
    barcode_rules_on = cfg.get("barcode_rules", {}).get("enabled", False)
    mc_rules_on      = cfg.get("mc_rules", {}).get("enabled", False)
    option_rules_on  = cfg.get("option_rules", {}).get("enabled", False)
    art_rules_on     = cfg.get("art_rules", {}).get("enabled", False)
    mrp_rules_on     = cfg.get("mrp_rules", {}).get("enabled", False)
    sz_rules_on      = cfg.get("sz_rules", {}).get("enabled", False)
    barcode_v3       = str(cfg.get("barcode_rules", {}).get("view_version", "v3")).lower() != "v2"
    alloc_rules_on       = cfg.get("alloc_rules", {}).get("enabled", False)
    wh_stock_rules_on    = cfg.get("wh_stock_rules", {}).get("enabled", False)
    wk_sl_icode_rules_on = cfg.get("wk_sl_icode_rules", {}).get("enabled", False)
    block_list_rules_on  = cfg.get("block_list_rules", {}).get("enabled", False)
    art2_rules_on         = cfg.get("art2_rules", {}).get("enabled", False)
    mc2_rules_on          = cfg.get("mc2_rules", {}).get("enabled", False)
    mrp2_rules_on         = cfg.get("mrp2_rules", {}).get("enabled", False)
    alloc_level_rules_on  = cfg.get("alloc_level_rules", {}).get("enabled", False)
    ds = DataSource(source_mode)
    files: list[dict] = []
    step_num = 0
    mc_raw_keys = ("mc_alloc_raw", "mc_wk_str", "mc_peak_summer", "mc_sl_tgt",
                   "mc_last_4wk_sl", "mc_mdq", "mc_v3_surge",
                   "mc_achv_grid", "mc_aw_surge", "mc_ros")
    option_raw_keys = ("option_alloc_level", "option_ppo_raw", "option_grc_raw",
                       "option_item_mv", "option_mc_str", "option_ly_sales", "option_alloc_all")
    art_raw_keys = ("art_alloc_raw", "art_wk_str", "art_peak_summer",
                     "art_sl_tgt", "art_last_4wk_sl", "art_v3_surge",
                     "art_achv_grid", "art_aw_surge")
    alloc_raw_keys = ("alloc_base_raw", "alloc_td_sto_raw", "alloc_item_mv")
    wh_stock_raw_keys = ("wh_stk_report_raw", "wh_item_mv")
    wk_sl_icode_raw_keys = ("wk_sl_icode_sales_raw", "wk_sl_icode_item_mv")
    block_list_raw_keys = ("block_list_raw",)
    mrp_raw_keys = ("mrp_alloc_raw", "mrp_sl_tgt", "mrp_last_4wk_sl")
    sz_raw_keys = ("sz_alloc_summary", "sz_store_base", "sz_size_grid")
    art2_raw_keys = ("a2_proj_raw", "a2_mc_str", "a2_st_stk_raw", "a2_store_mstr_raw",
                      "a2_tgt_raw", "a2_sale_raw", "a2_last4wk_sales_raw", "a2_last4wk_item_mv")
    mc2_raw_keys = ("mc2_proj_raw", "mc2_mc_str", "mc2_st_stk_raw", "mc2_store_mstr_raw",
                     "mc2_tgt_raw", "mc2_sale_raw", "mc2_last4wk_sales_raw", "mc2_last4wk_item_mv")
    mrp2_raw_keys = ("mrp2_proj_raw", "mrp2_mc_str", "mrp2_st_stk_raw", "mrp2_store_mstr_raw",
                      "mrp2_tgt_raw", "mrp2_sale_raw", "mrp2_last4wk_sales_raw", "mrp2_last4wk_item_mv")
    alloc_level_raw_keys = ("alloc_level_item_raw", "alloc_level_tgt_raw")
    only_set = set(only) if only else None
    for fetcher_name, out_name in M1_DATASETS:
        # Config toggles decide which datasets exist at all (see _m1_skipped);
        # `only` narrows a run to the datasets picked in the Module 1 panel.
        if _m1_skipped(fetcher_name, cfg):
            continue
        if only_set is not None and fetcher_name not in only_set:
            continue

        step_num += 1
        # sparky_stock / barcode_stock_raw / barcode_alloc_raw /
        # barcode_last_wk_sl / barcode_sku_hold: when the matching base-view
        # rules engine is on, derive from its computed CSV instead of a fresh
        # Oracle SELECT against the leaf view — the whole point of converting
        # V_ALLOCATION/V_WH_STOCK/V_LAST_4WK_SL_ST_ICODE/V_STORE_ICODE_BLOCK_LIST.
        base_source = None
        if fetcher_name == "sparky_stock" and alloc_rules_on:
            base_source = ("v_allocation.csv", steps.derive_sparky_stock)
        elif fetcher_name == "barcode_alloc_raw" and alloc_rules_on:
            base_source = ("v_allocation.csv", steps.derive_barcode_alloc_raw)
        elif fetcher_name == "barcode_stock_raw" and wh_stock_rules_on and not barcode_v3:
            base_source = ("v_wh_stock.csv", steps.derive_barcode_stock_raw)
        elif fetcher_name == "barcode_last_wk_sl" and wk_sl_icode_rules_on:
            base_source = ("v_last_4wk_sl_icode.csv", steps.derive_barcode_last_wk_sl)
        elif fetcher_name == "barcode_sku_hold" and block_list_rules_on:
            base_source = ("v_store_icode_block_list.csv", steps.derive_barcode_sku_hold)
        elif fetcher_name == "art_alloc_raw" and art2_rules_on:
            base_source = ("v_art_allocation.csv", steps.derive_art_alloc_raw)
        elif fetcher_name == "art_sl_tgt" and art2_rules_on:
            base_source = ("v_sl_tgt_art.csv", steps.derive_art_sl_tgt)
        elif fetcher_name == "art_last_4wk_sl" and art2_rules_on:
            base_source = ("v_last_4wk_sl_art.csv", steps.derive_art_last_4wk_sl)
        elif fetcher_name == "mc_alloc_raw" and mc2_rules_on:
            base_source = ("v_mc_allocation.csv", steps.derive_mc_alloc_raw)
        elif fetcher_name == "mc_sl_tgt" and mc2_rules_on:
            base_source = ("v_sl_tgt_mc.csv", steps.derive_mc_sl_tgt)
        elif fetcher_name == "mc_last_4wk_sl" and mc2_rules_on:
            base_source = ("v_last_4wk_sl_mc.csv", steps.derive_mc_last_4wk_sl)
        elif fetcher_name == "mrp_alloc_raw" and mrp2_rules_on:
            base_source = ("v_mrp_allocation.csv", steps.derive_mrp_alloc_raw)
        elif fetcher_name == "mrp_sl_tgt" and mrp2_rules_on:
            base_source = ("v_sl_tgt_mrp.csv", steps.derive_mrp_sl_tgt)
        elif fetcher_name == "mrp_last_4wk_sl" and mrp2_rules_on:
            base_source = ("v_last_4wk_sl_mrp.csv", steps.derive_mrp_last_4wk_sl)
        elif fetcher_name == "option_alloc_level" and alloc_level_rules_on:
            base_source = ("v_allocation_level.csv", steps.derive_option_alloc_level)

        if base_source:
            base_file, derive_fn = base_source
            emit(step_num, f"Fetch {fetcher_name}", "running", detail=f"derived from {base_file} (Python)")
            base_df = _read_csv(M1_DIR / base_file)
            df = derive_fn(base_df)
            resolved = f"python ({base_file})"
        elif reuse_cache and (M1_DIR / out_name).exists():
            # Skip the Oracle fetch — reuse the CSV already on disk from the
            # last run. The Python compute steps below (CAT6 rules, SPARKY
            # compute, etc.) still run, so they pick up any newly-saved rule
            # config even when the raw data hasn't changed.
            df = _read_csv(M1_DIR / out_name)
            resolved = "cache"
            emit(step_num, f"Fetch {fetcher_name}", "running",
                 detail=f"source=cache (reusing {out_name} from previous run)")
        else:
            resolved = ds._resolved_mode(fetcher_name)
            emit(step_num, f"Fetch {fetcher_name}", "running",
                 detail=f"source={resolved}" + (f" (default={source_mode})" if resolved != source_mode else ""))
            fetcher = getattr(ds, fetcher_name)
            df = fetcher()

        # grc2_raw already has the exact 2 columns grc.csv needs (BARCODE,
        # GRC_Q come straight off CUBE$PURCHASE in the real view too) — no
        # Python transform, just written through as grc.csv as well.
        if fetcher_name == "grc2_raw":
            raw_path = M1_DIR / out_name
            df.to_csv(raw_path, index=False)
            emit(step_num, f"Fetch {fetcher_name}", "done", rows=len(df),
                 detail=f"{out_name} (source={resolved})")
            files.append({"name": out_name, "path": str(raw_path), "rows": len(df)})

            step_num += 1
            grc_path = M1_DIR / "grc.csv"
            df.to_csv(grc_path, index=False)
            emit(step_num, "Write grc.csv (V_GRC bypass)", "done", rows=len(df),
                 detail="grc.csv — same columns as grc2_raw, no transform needed")
            files.append({"name": grc_path.name, "path": str(grc_path), "rows": len(df)})
            continue

        # alloc_item_mv is fetched last of the 3 alloc raw inputs (see
        # M1_DATASETS order) — compute v_allocation.csv right here.
        if fetcher_name == "alloc_item_mv":
            raw_path = M1_DIR / out_name
            df.to_csv(raw_path, index=False)
            emit(step_num, f"Fetch {fetcher_name}", "done", rows=len(df),
                 detail=f"{out_name} (source={resolved})")
            files.append({"name": out_name, "path": str(raw_path), "rows": len(df)})

            step_num += 1
            emit(step_num, "Compute V_ALLOCATION (Python)", "running",
                 detail="replicating V_ALLOCATION from 3 raw tables")
            alloc_base = _read_csv(M1_DIR / "alloc_base_raw.csv")
            alloc_td_sto = _read_csv(M1_DIR / "alloc_td_sto_raw.csv")
            store_master = _read_csv(M1_DIR / "store_master.csv")
            allocation_df = steps.compute_allocation(alloc_base, alloc_td_sto, df, store_master)
            alloc_path = M1_DIR / "v_allocation.csv"
            allocation_df.to_csv(alloc_path, index=False)
            emit(step_num, "Compute V_ALLOCATION (Python)", "done", rows=len(allocation_df),
                 detail=f"v_allocation.csv ({len(allocation_df)} rows)")
            files.append({"name": alloc_path.name, "path": str(alloc_path), "rows": len(allocation_df)})
            continue

        # wh_item_mv is fetched last of the 2 wh_stock raw inputs — compute
        # v_wh_stock.csv right here.
        if fetcher_name == "wh_item_mv":
            raw_path = M1_DIR / out_name
            df.to_csv(raw_path, index=False)
            emit(step_num, f"Fetch {fetcher_name}", "done", rows=len(df),
                 detail=f"{out_name} (source={resolved})")
            files.append({"name": out_name, "path": str(raw_path), "rows": len(df)})

            step_num += 1
            emit(step_num, "Compute V_WH_STOCK (Python)", "running",
                 detail="replicating V_WH_STOCK from 2 raw tables")
            wh_stk_report = _read_csv(M1_DIR / "wh_stk_report_raw.csv")
            wh_stock_df = steps.compute_wh_stock(wh_stk_report, df)
            wh_path = M1_DIR / "v_wh_stock.csv"
            wh_stock_df.to_csv(wh_path, index=False)
            emit(step_num, "Compute V_WH_STOCK (Python)", "done", rows=len(wh_stock_df),
                 detail=f"v_wh_stock.csv ({len(wh_stock_df)} rows)")
            files.append({"name": wh_path.name, "path": str(wh_path), "rows": len(wh_stock_df)})
            continue

        # wk_sl_icode_item_mv is fetched last of the 2 wk_sl_icode raw inputs
        # — compute v_last_4wk_sl_icode.csv right here.
        if fetcher_name == "wk_sl_icode_item_mv":
            raw_path = M1_DIR / out_name
            df.to_csv(raw_path, index=False)
            emit(step_num, f"Fetch {fetcher_name}", "done", rows=len(df),
                 detail=f"{out_name} (source={resolved})")
            files.append({"name": out_name, "path": str(raw_path), "rows": len(df)})

            step_num += 1
            emit(step_num, "Compute V_LAST_4WK_SL_ST_ICODE (Python)", "running",
                 detail="replicating V_LAST_4WK_SL_ST_ICODE from 2 raw tables")
            wk_sales = _read_csv(M1_DIR / "wk_sl_icode_sales_raw.csv")
            store_master = _read_csv(M1_DIR / "store_master.csv")
            wk_sl_df = steps.compute_last_4wk_sl_icode(wk_sales, df, store_master)
            wk_path = M1_DIR / "v_last_4wk_sl_icode.csv"
            wk_sl_df.to_csv(wk_path, index=False)
            emit(step_num, "Compute V_LAST_4WK_SL_ST_ICODE (Python)", "done", rows=len(wk_sl_df),
                 detail=f"v_last_4wk_sl_icode.csv ({len(wk_sl_df)} rows)")
            files.append({"name": wk_path.name, "path": str(wk_path), "rows": len(wk_sl_df)})
            continue

        # block_list_raw is the sole raw input for this base view — compute
        # v_store_icode_block_list.csv right here.
        if fetcher_name == "block_list_raw":
            raw_path = M1_DIR / out_name
            df.to_csv(raw_path, index=False)
            emit(step_num, f"Fetch {fetcher_name}", "done", rows=len(df),
                 detail=f"{out_name} (source={resolved})")
            files.append({"name": out_name, "path": str(raw_path), "rows": len(df)})

            step_num += 1
            emit(step_num, "Compute V_STORE_ICODE_BLOCK_LIST (Python)", "running",
                 detail="replicating V_STORE_ICODE_BLOCK_LIST from 1 raw table")
            block_list_df = steps.compute_store_icode_block_list(df)
            block_path = M1_DIR / "v_store_icode_block_list.csv"
            block_list_df.to_csv(block_path, index=False)
            emit(step_num, "Compute V_STORE_ICODE_BLOCK_LIST (Python)", "done", rows=len(block_list_df),
                 detail=f"v_store_icode_block_list.csv ({len(block_list_df)} rows)")
            files.append({"name": block_path.name, "path": str(block_path), "rows": len(block_list_df)})
            continue

        # a2_last4wk_item_mv is fetched last of the 8 art2 raw inputs (see
        # M1_DATASETS order) — once it lands, compute the 4 formula-bearing
        # sub-views (V_PBS_ART, V_ART_ALLOCATION, V_SL_TGT_ART,
        # V_LAST_4WK_SL_ST_ART). V_PROJ_ART/V_ST_STK_ART/ST_ART_MSTR are
        # already the correct output as-fetched (mechanical) — nothing to
        # compute for those three.
        if fetcher_name == "a2_last4wk_item_mv":
            raw_path = M1_DIR / out_name
            df.to_csv(raw_path, index=False)
            emit(step_num, f"Fetch {fetcher_name}", "done", rows=len(df),
                 detail=f"{out_name} (source={resolved})")
            files.append({"name": out_name, "path": str(raw_path), "rows": len(df)})

            step_num += 1
            emit(step_num, "Compute ART chain-2 (Python)", "running",
                 detail="replicating V_PBS_ART / V_ART_ALLOCATION / V_SL_TGT_ART / V_LAST_4WK_SL_ST_ART")
            a2_proj = _read_csv(M1_DIR / "a2_proj_raw.csv")
            a2_mc_str = _read_csv(M1_DIR / "a2_mc_str.csv")
            a2_st_stk = _read_csv(M1_DIR / "a2_st_stk_raw.csv")
            a2_store_mstr = _read_csv(M1_DIR / "a2_store_mstr_raw.csv")
            a2_tgt = _read_csv(M1_DIR / "a2_tgt_raw.csv")
            a2_sale = _read_csv(M1_DIR / "a2_sale_raw.csv")
            a2_last4wk_sales = _read_csv(M1_DIR / "a2_last4wk_sales_raw.csv")
            mc_listing_filter = _read_csv(M1_DIR / "mc_listing_filter.csv")
            store_master = _read_csv(M1_DIR / "store_master.csv")
            bucket_days = int(cfg["art2_rules"].get("bucket_days", 30))

            pbs_df = steps.compute_pbs(a2_proj, a2_mc_str, bucket_days=bucket_days)
            pbs_df.to_csv(M1_DIR / "v_pbs_art.csv", index=False)

            alloc_df = steps.compute_allocation_combine(a2_store_mstr, pbs_df, a2_st_stk, mc_listing_filter, ["ARTICLE_NAME"])
            alloc_df.to_csv(M1_DIR / "v_art_allocation.csv", index=False)

            sl_tgt_df = steps.compute_sl_tgt(a2_tgt, a2_sale, ["ARTICLE_NAME"])
            sl_tgt_df.to_csv(M1_DIR / "v_sl_tgt_art.csv", index=False)

            last4wk_df = steps.compute_last_4wk_sl_grain(a2_last4wk_sales, df, store_master, ["ARTICLE_NAME"], max_slq_weeks=(1, 2, 3, 4, 5))
            last4wk_df.to_csv(M1_DIR / "v_last_4wk_sl_art.csv", index=False)

            emit(step_num, "Compute ART chain-2 (Python)", "done", rows=len(alloc_df),
                 detail=f"v_art_allocation.csv ({len(alloc_df)} rows), v_sl_tgt_art.csv ({len(sl_tgt_df)} rows), "
                        f"v_last_4wk_sl_art.csv ({len(last4wk_df)} rows)")
            files.append({"name": "v_art_allocation.csv", "path": str(M1_DIR / "v_art_allocation.csv"), "rows": len(alloc_df)})
            files.append({"name": "v_sl_tgt_art.csv", "path": str(M1_DIR / "v_sl_tgt_art.csv"), "rows": len(sl_tgt_df)})
            files.append({"name": "v_last_4wk_sl_art.csv", "path": str(M1_DIR / "v_last_4wk_sl_art.csv"), "rows": len(last4wk_df)})
            continue

        # mc2_last4wk_item_mv is fetched last of the 8 mc2 raw inputs — same
        # shape as the a2_last4wk_item_mv branch above, no ARTICLE_NAME grain.
        if fetcher_name == "mc2_last4wk_item_mv":
            raw_path = M1_DIR / out_name
            df.to_csv(raw_path, index=False)
            emit(step_num, f"Fetch {fetcher_name}", "done", rows=len(df),
                 detail=f"{out_name} (source={resolved})")
            files.append({"name": out_name, "path": str(raw_path), "rows": len(df)})

            step_num += 1
            emit(step_num, "Compute MC chain-2 (Python)", "running",
                 detail="replicating V_PBS_MC / V_MC_ALLOCATION / V_SL_TGT_MC / V_LAST_4WK_SL_ST_MC")
            mc2_proj = _read_csv(M1_DIR / "mc2_proj_raw.csv")
            mc2_mc_str = _read_csv(M1_DIR / "mc2_mc_str.csv")
            mc2_st_stk = _read_csv(M1_DIR / "mc2_st_stk_raw.csv")
            mc2_store_mstr = _read_csv(M1_DIR / "mc2_store_mstr_raw.csv")
            mc2_tgt = _read_csv(M1_DIR / "mc2_tgt_raw.csv")
            mc2_sale = _read_csv(M1_DIR / "mc2_sale_raw.csv")
            mc2_last4wk_sales = _read_csv(M1_DIR / "mc2_last4wk_sales_raw.csv")
            mc_listing_filter = _read_csv(M1_DIR / "mc_listing_filter.csv")
            store_master = _read_csv(M1_DIR / "store_master.csv")
            bucket_days = int(cfg["mc2_rules"].get("bucket_days", 30))

            pbs_df = steps.compute_pbs(mc2_proj, mc2_mc_str, bucket_days=bucket_days)
            pbs_df.to_csv(M1_DIR / "v_pbs_mc.csv", index=False)

            alloc_df = steps.compute_allocation_combine(mc2_store_mstr, pbs_df, mc2_st_stk, mc_listing_filter, [])
            alloc_df.to_csv(M1_DIR / "v_mc_allocation.csv", index=False)

            sl_tgt_df = steps.compute_sl_tgt(mc2_tgt, mc2_sale, [])
            sl_tgt_df.to_csv(M1_DIR / "v_sl_tgt_mc.csv", index=False)

            last4wk_df = steps.compute_last_4wk_sl_grain(mc2_last4wk_sales, df, store_master, [], max_slq_weeks=(1, 2, 3))
            last4wk_df.to_csv(M1_DIR / "v_last_4wk_sl_mc.csv", index=False)

            emit(step_num, "Compute MC chain-2 (Python)", "done", rows=len(alloc_df),
                 detail=f"v_mc_allocation.csv ({len(alloc_df)} rows), v_sl_tgt_mc.csv ({len(sl_tgt_df)} rows), "
                        f"v_last_4wk_sl_mc.csv ({len(last4wk_df)} rows)")
            files.append({"name": "v_mc_allocation.csv", "path": str(M1_DIR / "v_mc_allocation.csv"), "rows": len(alloc_df)})
            files.append({"name": "v_sl_tgt_mc.csv", "path": str(M1_DIR / "v_sl_tgt_mc.csv"), "rows": len(sl_tgt_df)})
            files.append({"name": "v_last_4wk_sl_mc.csv", "path": str(M1_DIR / "v_last_4wk_sl_mc.csv"), "rows": len(last4wk_df)})
            continue

        # mrp2_last4wk_item_mv is fetched last of the 8 mrp2 raw inputs —
        # same shape as art2/mc2 above, with the ARTICLE_NAME+MRP grain.
        if fetcher_name == "mrp2_last4wk_item_mv":
            raw_path = M1_DIR / out_name
            df.to_csv(raw_path, index=False)
            emit(step_num, f"Fetch {fetcher_name}", "done", rows=len(df),
                 detail=f"{out_name} (source={resolved})")
            files.append({"name": out_name, "path": str(raw_path), "rows": len(df)})

            step_num += 1
            emit(step_num, "Compute MRP chain-2 (Python)", "running",
                 detail="replicating V_PBS_MRP / V_MRP_ALLOCATION / V_SL_TGT_MRP / V_LAST_4WK_SL_ST_MRP")
            mrp2_proj = _read_csv(M1_DIR / "mrp2_proj_raw.csv")
            mrp2_mc_str = _read_csv(M1_DIR / "mrp2_mc_str.csv")
            mrp2_st_stk = _read_csv(M1_DIR / "mrp2_st_stk_raw.csv")
            mrp2_store_mstr = _read_csv(M1_DIR / "mrp2_store_mstr_raw.csv")
            mrp2_tgt = _read_csv(M1_DIR / "mrp2_tgt_raw.csv")
            mrp2_sale = _read_csv(M1_DIR / "mrp2_sale_raw.csv")
            mrp2_last4wk_sales = _read_csv(M1_DIR / "mrp2_last4wk_sales_raw.csv")
            mc_listing_filter = _read_csv(M1_DIR / "mc_listing_filter.csv")
            store_master = _read_csv(M1_DIR / "store_master.csv")
            bucket_days = int(cfg["mrp2_rules"].get("bucket_days", 30))

            pbs_df = steps.compute_pbs(mrp2_proj, mrp2_mc_str, bucket_days=bucket_days)
            pbs_df.to_csv(M1_DIR / "v_pbs_mrp.csv", index=False)

            alloc_df = steps.compute_allocation_combine(mrp2_store_mstr, pbs_df, mrp2_st_stk, mc_listing_filter, ["ARTICLE_NAME", "MRP"])
            alloc_df.to_csv(M1_DIR / "v_mrp_allocation.csv", index=False)

            sl_tgt_df = steps.compute_sl_tgt(mrp2_tgt, mrp2_sale, ["ARTICLE_NAME", "MRP"])
            sl_tgt_df.to_csv(M1_DIR / "v_sl_tgt_mrp.csv", index=False)

            last4wk_df = steps.compute_last_4wk_sl_grain(mrp2_last4wk_sales, df, store_master, ["ARTICLE_NAME", "MRP"], max_slq_weeks=(1, 2, 3, 4))
            last4wk_df.to_csv(M1_DIR / "v_last_4wk_sl_mrp.csv", index=False)

            emit(step_num, "Compute MRP chain-2 (Python)", "done", rows=len(alloc_df),
                 detail=f"v_mrp_allocation.csv ({len(alloc_df)} rows), v_sl_tgt_mrp.csv ({len(sl_tgt_df)} rows), "
                        f"v_last_4wk_sl_mrp.csv ({len(last4wk_df)} rows)")
            files.append({"name": "v_mrp_allocation.csv", "path": str(M1_DIR / "v_mrp_allocation.csv"), "rows": len(alloc_df)})
            files.append({"name": "v_sl_tgt_mrp.csv", "path": str(M1_DIR / "v_sl_tgt_mrp.csv"), "rows": len(sl_tgt_df)})
            files.append({"name": "v_last_4wk_sl_mrp.csv", "path": str(M1_DIR / "v_last_4wk_sl_mrp.csv"), "rows": len(last4wk_df)})
            continue

        # alloc_level_tgt_raw is fetched last of the 2 alloc_level raw
        # inputs — compute v_allocation_level.csv right here.
        if fetcher_name == "alloc_level_tgt_raw":
            raw_path = M1_DIR / out_name
            df.to_csv(raw_path, index=False)
            emit(step_num, f"Fetch {fetcher_name}", "done", rows=len(df),
                 detail=f"{out_name} (source={resolved})")
            files.append({"name": out_name, "path": str(raw_path), "rows": len(df)})

            step_num += 1
            emit(step_num, "Compute V_ALLOCATION_LEVEL (Python)", "running",
                 detail="replicating V_ALLOCATION_LEVEL's ALLOCATION_OPTION from 2 raw tables")
            alloc_level_item = _read_csv(M1_DIR / "alloc_level_item_raw.csv")
            alloc_level_df = steps.compute_alloc_level(alloc_level_item, df)
            alloc_level_path = M1_DIR / "v_allocation_level.csv"
            alloc_level_df.to_csv(alloc_level_path, index=False)
            emit(step_num, "Compute V_ALLOCATION_LEVEL (Python)", "done", rows=len(alloc_level_df),
                 detail=f"v_allocation_level.csv ({len(alloc_level_df)} rows)")
            files.append({"name": alloc_level_path.name, "path": str(alloc_level_path), "rows": len(alloc_level_df)})
            continue

        # cat6_rule_base → evaluate rules → also write cat6_filter.csv so
        # Module 3 doesn't need to know about this branch.
        if fetcher_name == "cat6_rule_base":
            base_path = M1_DIR / out_name
            df.to_csv(base_path, index=False)
            emit(step_num, f"Fetch {fetcher_name}", "done", rows=len(df),
                 detail=f"{out_name} (source={resolved})")
            files.append({"name": out_name, "path": str(base_path), "rows": len(df)})

            step_num += 1
            emit(step_num, "Apply CAT6 rules", "running",
                 detail=f"{len(cfg['cat6_rules'].get('rules', []))} rules")
            cat6_df = steps.apply_cat6_rules(df, cfg["cat6_rules"])
            filter_path = M1_DIR / "cat6_filter.csv"
            cat6_df.to_csv(filter_path, index=False)
            y = (cat6_df["CAT6_LIST"] == "Y").sum() if "CAT6_LIST" in cat6_df else 0
            emit(step_num, "Apply CAT6 rules", "done", rows=len(cat6_df),
                 detail=f"cat6_filter.csv · {y} Y / {len(cat6_df)-y} N")
            files.append({"name": filter_path.name, "path": str(filter_path), "rows": len(cat6_df)})
            continue

        # view_version v2 (V_SPARKY_PBS_REQ_NEW): sparky_stock_v2 is the last of its 3 raw inputs.
        # ART_PBS_Q comes from the base-article replica, which reads the art_* raw CSVs
        # fetched earlier in this same run (they sit before the sparky datasets in M1_DATASETS).
        if fetcher_name == "sparky_stock_v2":
            raw_path = M1_DIR / out_name
            df.to_csv(raw_path, index=False)
            emit(step_num, f"Fetch {fetcher_name}", "done", rows=len(df),
                 detail=f"{out_name} (source={resolved})")
            files.append({"name": out_name, "path": str(raw_path), "rows": len(df)})

            step_num += 1
            emit(step_num, "Compute SPARKY_REQ (Python)", "running",
                 detail="replicating V_SPARKY_PBS_REQ_NEW (ART_PBS from V_ART_REQ_APPS logic)")
            store_master = _read_csv(M1_DIR / "store_master.csv")
            art_base = steps.compute_art_req_base(
                _read_csv(M1_DIR / "art_alloc_raw.csv"), _read_csv(M1_DIR / "art_wk_str.csv"),
                _read_csv(M1_DIR / "art_peak_summer.csv"), _read_csv(M1_DIR / "art_sl_tgt.csv"),
                _read_csv(M1_DIR / "art_last_4wk_sl.csv"), _read_csv(M1_DIR / "art_v3_surge.csv"),
                store_master, cfg["sparky_rules"])
            sparky_df = steps.compute_sparky_req_v2(
                art_base, store_master, _read_csv(M1_DIR / "sparky_item_base.csv"),
                _read_csv(M1_DIR / "sparky_ytd.csv"), _read_csv(M1_DIR / "sparky_stock_v2.csv"),
                cfg["sparky_rules"])
            sparky_path = M1_DIR / "sparky_req.csv"
            sparky_df.to_csv(sparky_path, index=False)
            emit(step_num, "Compute SPARKY_REQ (Python)", "done", rows=len(sparky_df),
                 detail=f"sparky_req.csv ({len(sparky_df)} rows)")
            files.append({"name": sparky_path.name, "path": str(sparky_path), "rows": len(sparky_df)})
            continue

        # sparky_item_mv is fetched last of the 3 sparky raw inputs (see
        # M1_DATASETS order) — once it lands, all 3 are on disk, so compute
        # sparky_req.csv right here, same shape as the CAT6 branch above.
        if fetcher_name == "sparky_item_mv" and not sparky_v2:
            raw_path = M1_DIR / out_name
            df.to_csv(raw_path, index=False)
            emit(step_num, f"Fetch {fetcher_name}", "done", rows=len(df),
                 detail=f"{out_name} (source={resolved})")
            files.append({"name": out_name, "path": str(raw_path), "rows": len(df)})

            step_num += 1
            emit(step_num, "Compute SPARKY_REQ (Python)", "running",
                 detail="replicating V_SPARKY_PBS_REQ from raw sales/stock/item tables")
            sales = _read_csv(M1_DIR / "sparky_sales_raw.csv")
            stock = _read_csv(M1_DIR / "sparky_stock.csv")
            item_mv = _read_csv(M1_DIR / "sparky_item_mv.csv")
            store_master = _read_csv(M1_DIR / "store_master.csv")
            sparky_df = steps.compute_sparky_req(sales, stock, item_mv, store_master, cfg["sparky_rules"])
            sparky_path = M1_DIR / "sparky_req.csv"
            sparky_df.to_csv(sparky_path, index=False)
            emit(step_num, "Compute SPARKY_REQ (Python)", "done", rows=len(sparky_df),
                 detail=f"sparky_req.csv ({len(sparky_df)} rows)")
            files.append({"name": sparky_path.name, "path": str(sparky_path), "rows": len(sparky_df)})
            continue

        # barcode_sku_hold is fetched last of the 4 barcode raw inputs (see
        # M1_DATASETS order) — once it lands, all 4 are on disk (plus the 4
        # reused datasets fetched earlier this same run), so compute
        # barcode_req.csv right here, same shape as the CAT6/SPARKY branches.
        if fetcher_name == "barcode_big_size":
            raw_path = M1_DIR / out_name
            df.to_csv(raw_path, index=False)
            emit(step_num, f"Fetch {fetcher_name}", "done", rows=len(df),
                 detail=f"{out_name} (source={resolved})")
            files.append({"name": out_name, "path": str(raw_path), "rows": len(df)})

            step_num += 1
            emit(step_num, "Compute BARCODE_REQ (Python)", "running",
                 detail="replicating V_BARCODE_REQ_APPS_GRC_V3 from raw + reused tables")
            stock_raw = _read_csv(M1_DIR / "barcode_stock_raw.csv")
            alloc_raw = _read_csv(M1_DIR / "barcode_alloc_raw.csv")
            last_wk_sl = _read_csv(M1_DIR / "barcode_last_wk_sl.csv")
            sku_hold = _read_csv(M1_DIR / "barcode_sku_hold.csv")
            item_hold = _read_csv(M1_DIR / "block_filter.csv")
            mc_hold = _read_csv(M1_DIR / "mc_listing_filter.csv")
            cat6_hold = _read_csv(M1_DIR / "cat6_filter.csv")
            article_grid = _read_csv(M1_DIR / "article_grid.csv")
            store_master = _read_csv(M1_DIR / "store_master.csv")
            barcode_df = steps.compute_barcode_req_auto(
                stock_raw, alloc_raw, last_wk_sl, sku_hold, item_hold, mc_hold,
                cat6_hold, article_grid, store_master, cfg["barcode_rules"],
                big_size=_read_csv(M1_DIR / "barcode_big_size.csv"))
            barcode_path = M1_DIR / "barcode_req.csv"
            barcode_df.to_csv(barcode_path, index=False)
            emit(step_num, "Compute BARCODE_REQ (Python)", "done", rows=len(barcode_df),
                 detail=f"barcode_req.csv ({len(barcode_df)} rows)")
            files.append({"name": barcode_path.name, "path": str(barcode_path), "rows": len(barcode_df)})
            continue

        # mc_v3_surge is fetched last of the 7 mc raw inputs (see M1_DATASETS
        # order) — once it lands, all 7 are on disk, so compute mc_req.csv
        # right here, same shape as the CAT6/SPARKY/BARCODE branches.
        if fetcher_name == "mc_ros":
            raw_path = M1_DIR / out_name
            df.to_csv(raw_path, index=False)
            emit(step_num, f"Fetch {fetcher_name}", "done", rows=len(df),
                 detail=f"{out_name} (source={resolved})")
            files.append({"name": out_name, "path": str(raw_path), "rows": len(df)})

            step_num += 1
            emit(step_num, "Compute MC_REQ (Python)", "running",
                 detail="replicating V_MC_REQ_APPS from 10 raw tables")
            mc_alloc = _read_csv(M1_DIR / "mc_alloc_raw.csv")
            wk_str = _read_csv(M1_DIR / "mc_wk_str.csv")
            peak_summer = _read_csv(M1_DIR / "mc_peak_summer.csv")
            sl_tgt = _read_csv(M1_DIR / "mc_sl_tgt.csv")
            last_4wk_sl = _read_csv(M1_DIR / "mc_last_4wk_sl.csv")
            mdq = _read_csv(M1_DIR / "mc_mdq.csv")
            v3_surge = _read_csv(M1_DIR / "mc_v3_surge.csv")
            store_master = _read_csv(M1_DIR / "store_master.csv")
            mc_df = steps.compute_mc_req_auto(
                mc_alloc, wk_str, peak_summer, sl_tgt, last_4wk_sl, mdq,
                v3_surge, store_master, cfg["mc_rules"],
                achv_grid=_read_csv(M1_DIR / "mc_achv_grid.csv"),
                aw_surge=_read_csv(M1_DIR / "mc_aw_surge.csv"),
                ros=_read_csv(M1_DIR / "mc_ros.csv"))
            mc_path = M1_DIR / "mc_req.csv"
            mc_df.to_csv(mc_path, index=False)
            emit(step_num, "Compute MC_REQ (Python)", "done", rows=len(mc_df),
                 detail=f"mc_req.csv ({len(mc_df)} rows)")
            files.append({"name": mc_path.name, "path": str(mc_path), "rows": len(mc_df)})
            continue

        # option_alloc_all is fetched last of the 7 option raw inputs (see
        # M1_DATASETS order) — once it lands, all 7 are on disk, so compute
        # option_req.csv right here, same shape as the other rules branches.
        if fetcher_name == "option_alloc_all":
            raw_path = M1_DIR / out_name
            df.to_csv(raw_path, index=False)
            emit(step_num, f"Fetch {fetcher_name}", "done", rows=len(df),
                 detail=f"{out_name} (source={resolved})")
            files.append({"name": out_name, "path": str(raw_path), "rows": len(df)})

            step_num += 1
            emit(step_num, "Compute OPTION_REQ (Python)", "running",
                 detail="replicating V_OPTION_REQ_APPS from 7 raw tables")
            alloc_level = _read_csv(M1_DIR / "option_alloc_level.csv")
            ppo_raw = _read_csv(M1_DIR / "option_ppo_raw.csv")
            grc_raw = _read_csv(M1_DIR / "option_grc_raw.csv")
            item_mv = _read_csv(M1_DIR / "option_item_mv.csv")
            mc_str_raw = _read_csv(M1_DIR / "option_mc_str.csv")
            ly_sales = _read_csv(M1_DIR / "option_ly_sales.csv")
            alloc_all = _read_csv(M1_DIR / "option_alloc_all.csv")
            store_master = _read_csv(M1_DIR / "store_master.csv")
            option_df = steps.compute_option_req(
                alloc_level, ppo_raw, grc_raw, item_mv, mc_str_raw, ly_sales,
                alloc_all, store_master, cfg["option_rules"])
            option_path = M1_DIR / "option_req.csv"
            option_df.to_csv(option_path, index=False)
            emit(step_num, "Compute OPTION_REQ (Python)", "done", rows=len(option_df),
                 detail=f"option_req.csv ({len(option_df)} rows)")
            files.append({"name": option_path.name, "path": str(option_path), "rows": len(option_df)})
            continue

        # art_v3_surge is fetched last of the 6 art raw inputs (see M1_DATASETS
        # order) — once it lands, all 6 are on disk, so compute article_req.csv
        # right here, same shape as the other rules branches.
        if fetcher_name == "art_aw_surge":
            raw_path = M1_DIR / out_name
            df.to_csv(raw_path, index=False)
            emit(step_num, f"Fetch {fetcher_name}", "done", rows=len(df),
                 detail=f"{out_name} (source={resolved})")
            files.append({"name": out_name, "path": str(raw_path), "rows": len(df)})

            step_num += 1
            emit(step_num, "Compute ARTICLE_REQ (Python)", "running",
                 detail="replicating V_ART_REQ_APPS_2 from 8 raw tables")
            art_alloc = _read_csv(M1_DIR / "art_alloc_raw.csv")
            art_wk_str = _read_csv(M1_DIR / "art_wk_str.csv")
            art_peak_summer = _read_csv(M1_DIR / "art_peak_summer.csv")
            art_sl_tgt = _read_csv(M1_DIR / "art_sl_tgt.csv")
            art_last_4wk_sl = _read_csv(M1_DIR / "art_last_4wk_sl.csv")
            art_v3_surge = _read_csv(M1_DIR / "art_v3_surge.csv")
            store_master = _read_csv(M1_DIR / "store_master.csv")
            if str(cfg["art_rules"].get("view_version", "v2")).lower() == "v1":
                art_df = steps.compute_art_req(
                    art_alloc, art_wk_str, art_peak_summer, art_sl_tgt,
                    art_last_4wk_sl, art_v3_surge, store_master, cfg["art_rules"])
            else:
                art_df = steps.compute_art_req_v2(
                    art_alloc, art_sl_tgt, art_last_4wk_sl, art_v3_surge,
                    _read_csv(M1_DIR / "art_achv_grid.csv"),
                    _read_csv(M1_DIR / "art_aw_surge.csv"),
                    store_master, cfg["art_rules"])
            art_path = M1_DIR / "article_req.csv"
            art_df.to_csv(art_path, index=False)
            emit(step_num, "Compute ARTICLE_REQ (Python)", "done", rows=len(art_df),
                 detail=f"article_req.csv ({len(art_df)} rows)")
            files.append({"name": art_path.name, "path": str(art_path), "rows": len(art_df)})
            continue

        # mrp_last_4wk_sl is fetched last of the 3 mrp raw inputs (see
        # M1_DATASETS order) — once it lands, all 3 are on disk, so compute
        # mrp_req.csv right here, same shape as the other rules branches.
        if fetcher_name == "mrp_last_4wk_sl":
            raw_path = M1_DIR / out_name
            df.to_csv(raw_path, index=False)
            emit(step_num, f"Fetch {fetcher_name}", "done", rows=len(df),
                 detail=f"{out_name} (source={resolved})")
            files.append({"name": out_name, "path": str(raw_path), "rows": len(df)})

            step_num += 1
            emit(step_num, "Compute MRP_REQ (Python)", "running",
                 detail="replicating V_MRP_REQ_APPS from 3 raw tables")
            mrp_alloc = _read_csv(M1_DIR / "mrp_alloc_raw.csv")
            mrp_sl_tgt = _read_csv(M1_DIR / "mrp_sl_tgt.csv")
            mrp_last_4wk_sl = _read_csv(M1_DIR / "mrp_last_4wk_sl.csv")
            store_master = _read_csv(M1_DIR / "store_master.csv")
            mrp_df = steps.compute_mrp_req_auto(
                mrp_alloc, mrp_sl_tgt, mrp_last_4wk_sl, store_master, cfg["mrp_rules"])
            mrp_path = M1_DIR / "mrp_req.csv"
            mrp_df.to_csv(mrp_path, index=False)
            emit(step_num, "Compute MRP_REQ (Python)", "done", rows=len(mrp_df),
                 detail=f"mrp_req.csv ({len(mrp_df)} rows)")
            files.append({"name": mrp_path.name, "path": str(mrp_path), "rows": len(mrp_df)})
            continue

        # sz_size_grid is fetched last of the 3 sz raw inputs (see
        # M1_DATASETS order) — once it lands, all 3 are on disk, and
        # article_req.csv is already there from earlier in this same run, so
        # compute size_req.csv right here, same shape as the other branches.
        if fetcher_name == "sz_size_grid":
            raw_path = M1_DIR / out_name
            df.to_csv(raw_path, index=False)
            emit(step_num, f"Fetch {fetcher_name}", "done", rows=len(df),
                 detail=f"{out_name} (source={resolved})")
            files.append({"name": out_name, "path": str(raw_path), "rows": len(df)})

            step_num += 1
            emit(step_num, "Compute SZ_REQ (Python)", "running",
                 detail="replicating V_SZ_REQ_APPS from 3 raw tables + article_req.csv")
            art_req_path = M1_DIR / "article_req.csv"
            if not art_req_path.exists():
                raise RuntimeError("SZ_REQ rules engine needs article_req.csv — it should already be on disk "
                                    "from earlier in this same Module 1 run. Re-run Module 1.")
            sz_alloc_summary = _read_csv(M1_DIR / "sz_alloc_summary.csv")
            sz_store_base = _read_csv(M1_DIR / "sz_store_base.csv")
            sz_size_grid = _read_csv(M1_DIR / "sz_size_grid.csv")
            article_req_df = _read_csv(art_req_path)
            sz_df = steps.compute_sz_req(sz_alloc_summary, sz_store_base, sz_size_grid, article_req_df)
            sz_path = M1_DIR / "size_req.csv"
            sz_df.to_csv(sz_path, index=False)
            emit(step_num, "Compute SZ_REQ (Python)", "done", rows=len(sz_df),
                 detail=f"size_req.csv ({len(sz_df)} rows)")
            files.append({"name": sz_path.name, "path": str(sz_path), "rows": len(sz_df)})
            continue

        out_path = M1_DIR / out_name
        df.to_csv(out_path, index=False)
        emit(step_num, f"Fetch {fetcher_name}", "done", rows=len(df),
             detail=f"{out_name} (source={resolved})")
        files.append({"name": out_name, "path": str(out_path), "rows": len(df)})
    return files


# ================= Module 2 =================
def run_module2(emit) -> list[dict]:
    """Enrich GRC + active stores + BARCODE × STORE grid + lifecycle / article
    grid enrichments + ALLOCATION_OPTION. All enrichment specs come from
    pipeline_config.enrichments.
    """
    cfg = load_config()
    grc_rules_on     = cfg.get("grc_rules", {}).get("enabled", False)
    cat6_rules_on    = cfg.get("cat6_rules", {}).get("enabled", True)
    sparky_rules_on  = cfg.get("sparky_rules", {}).get("enabled", False)
    sparky_v2        = str(cfg.get("sparky_rules", {}).get("view_version", "v2")).lower() != "v1"
    barcode_rules_on = cfg.get("barcode_rules", {}).get("enabled", False)
    mc_rules_on      = cfg.get("mc_rules", {}).get("enabled", False)
    option_rules_on  = cfg.get("option_rules", {}).get("enabled", False)
    art_rules_on     = cfg.get("art_rules", {}).get("enabled", False)
    mrp_rules_on     = cfg.get("mrp_rules", {}).get("enabled", False)
    sz_rules_on      = cfg.get("sz_rules", {}).get("enabled", False)
    barcode_v3       = str(cfg.get("barcode_rules", {}).get("view_version", "v3")).lower() != "v2"
    alloc_rules_on       = cfg.get("alloc_rules", {}).get("enabled", False)
    wh_stock_rules_on    = cfg.get("wh_stock_rules", {}).get("enabled", False)
    wk_sl_icode_rules_on = cfg.get("wk_sl_icode_rules", {}).get("enabled", False)
    block_list_rules_on  = cfg.get("block_list_rules", {}).get("enabled", False)
    art2_rules_on         = cfg.get("art2_rules", {}).get("enabled", False)
    mc2_rules_on          = cfg.get("mc2_rules", {}).get("enabled", False)
    mrp2_rules_on         = cfg.get("mrp2_rules", {}).get("enabled", False)
    alloc_level_rules_on  = cfg.get("alloc_level_rules", {}).get("enabled", False)
    mc_raw_keys = ("mc_alloc_raw", "mc_wk_str", "mc_peak_summer", "mc_sl_tgt",
                   "mc_last_4wk_sl", "mc_mdq", "mc_v3_surge",
                   "mc_achv_grid", "mc_aw_surge", "mc_ros")
    option_raw_keys = ("option_alloc_level", "option_ppo_raw", "option_grc_raw",
                       "option_item_mv", "option_mc_str", "option_ly_sales", "option_alloc_all")
    art_raw_keys = ("art_alloc_raw", "art_wk_str", "art_peak_summer",
                     "art_sl_tgt", "art_last_4wk_sl", "art_v3_surge",
                     "art_achv_grid", "art_aw_surge")
    mrp_raw_keys = ("mrp_alloc_raw", "mrp_sl_tgt", "mrp_last_4wk_sl")
    sz_raw_keys = ("sz_alloc_summary", "sz_store_base", "sz_size_grid")
    alloc_raw_keys = ("alloc_base_raw", "alloc_td_sto_raw", "alloc_item_mv")
    wh_stock_raw_keys = ("wh_stk_report_raw", "wh_item_mv")
    wk_sl_icode_raw_keys = ("wk_sl_icode_sales_raw", "wk_sl_icode_item_mv")
    block_list_raw_keys = ("block_list_raw",)
    art2_raw_keys = ("a2_proj_raw", "a2_mc_str", "a2_st_stk_raw", "a2_store_mstr_raw",
                      "a2_tgt_raw", "a2_sale_raw", "a2_last4wk_sales_raw", "a2_last4wk_item_mv")
    mc2_raw_keys = ("mc2_proj_raw", "mc2_mc_str", "mc2_st_stk_raw", "mc2_store_mstr_raw",
                     "mc2_tgt_raw", "mc2_sale_raw", "mc2_last4wk_sales_raw", "mc2_last4wk_item_mv")
    mrp2_raw_keys = ("mrp2_proj_raw", "mrp2_mc_str", "mrp2_st_stk_raw", "mrp2_store_mstr_raw",
                      "mrp2_tgt_raw", "mrp2_sale_raw", "mrp2_last4wk_sales_raw", "mrp2_last4wk_item_mv")
    alloc_level_raw_keys = ("alloc_level_item_raw", "alloc_level_tgt_raw")
    for key, name in M1_DATASETS:
        # grc.csv is produced either way (view or bypass); only grc2_raw.csv
        # itself is conditional on the toggle.
        if key == "grc2_raw" and not grc_rules_on: continue
        # Only one of cat6_filter / cat6_rule_base is fetched per run,
        # based on the CAT6 rules toggle — skip the inactive one.
        if key == "cat6_filter" and cat6_rules_on: continue
        if key == "cat6_rule_base" and not cat6_rules_on: continue
        # sparky_req.csv / barcode_req.csv / mc_req.csv / option_req.csv /
        # article_req.csv / mrp_req.csv / size_req.csv are produced either way
        # (view fetch or Python compute); only their raw inputs are conditional.
        if key in ("sparky_sales_raw", "sparky_stock", "sparky_item_mv") and (not sparky_rules_on or sparky_v2): continue
        if key in ("sparky_item_base", "sparky_ytd", "sparky_stock_v2") and not (sparky_rules_on and sparky_v2): continue
        if key in ("barcode_stock_raw", "barcode_alloc_raw",
                   "barcode_last_wk_sl", "barcode_sku_hold", "barcode_big_size") and not barcode_rules_on: continue
        if key in mc_raw_keys and not mc_rules_on: continue
        if key in option_raw_keys and not option_rules_on: continue
        if key in art_raw_keys and not (art_rules_on or (sparky_rules_on and sparky_v2)): continue
        if key in mrp_raw_keys and not mrp_rules_on: continue
        if key in sz_raw_keys and not sz_rules_on: continue
        if key in alloc_raw_keys and not alloc_rules_on: continue
        if key in wh_stock_raw_keys and not wh_stock_rules_on: continue
        if key in wk_sl_icode_raw_keys and not wk_sl_icode_rules_on: continue
        if key in block_list_raw_keys and not block_list_rules_on: continue
        if key in art2_raw_keys and not art2_rules_on: continue
        if key in mc2_raw_keys and not mc2_rules_on: continue
        if key in mrp2_raw_keys and not mrp2_rules_on: continue
        if key in alloc_level_raw_keys and not alloc_level_rules_on: continue
        if not (M1_DIR / name).exists():
            raise RuntimeError(f"Module 1 output missing: {name}. Run Module 1 first.")

    enr = cfg["enrichments"]

    emit(1, "Load module-1 data", "running")
    grc = _read_csv(M1_DIR / "grc.csv")
    im = _read_csv(M1_DIR / "item_master.csv")
    sm = _read_csv(M1_DIR / "store_master.csv")
    emit(1, "Load module-1 data", "done",
         detail=f"grc {len(grc)}, item {len(im)}, store {len(sm)}")

    emit(2, "Enrich GRC with item master", "running")
    grc_e = steps.enrich_grc(grc, im)
    emit(2, "Enrich GRC with item master", "done", rows=len(grc_e))

    emit(3, "Filter to active stores", "running")
    stores = steps.active_stores(sm)
    emit(3, "Filter to active stores", "done", rows=len(stores))

    emit(4, "Build BARCODE × STORE grid", "running")
    grid = steps.barcode_store_grid(grc_e, stores)
    emit(4, "Build BARCODE × STORE grid", "done", rows=len(grid))

    lc_spec = enr["lifecycle"]
    emit(5, lc_spec.get("label", "Enrich grid with lifecycle"), "running")
    if lc_spec.get("enabled", True):
        lifecycle = _read_csv(M1_DIR / "lifecycle.csv")
        grid = steps.enrich_lifecycle(grid, lifecycle, lc_spec)
        add = lc_spec.get("add_cols") or []
        detail = f"joined on {', '.join(m['grid_col'] for m in lc_spec.get('match', []))}, added {', '.join(add)}"
    else:
        grid = steps.enrich_lifecycle(grid, pd.DataFrame(), lc_spec)
        detail = "disabled — added default values"
    emit(5, lc_spec.get("label", "Enrich grid with lifecycle"), "done",
         rows=len(grid), detail=detail)

    ao_spec = enr["allocation_option"]
    emit(6, ao_spec.get("label", "Compute ALLOCATION_OPTION"), "running")
    grid = steps.compute_allocation_option(grid, ao_spec)
    if ao_spec.get("enabled", True):
        detail = f"→ {ao_spec.get('out_col')} from {ao_spec.get('source_col')}"
    else:
        detail = "disabled — blank column added"
    emit(6, ao_spec.get("label", "Compute ALLOCATION_OPTION"), "done",
         rows=len(grid), detail=detail)

    ag_spec = enr["article_grid"]
    emit(7, ag_spec.get("label", "Enrich grid with article grid"), "running")
    if ag_spec.get("enabled", True):
        ag = _read_csv(M1_DIR / "article_grid.csv")
        grid = steps.enrich_article_grid(grid, ag, ag_spec)
        add = ag_spec.get("add_cols") or []
        detail = f"joined on {', '.join(m['grid_col'] for m in ag_spec.get('match', []))}, added {', '.join(add)}"
    else:
        grid = steps.enrich_article_grid(grid, pd.DataFrame(), ag_spec)
        detail = "disabled — blank columns added"
    emit(7, ag_spec.get("label", "Enrich grid with article grid"), "done",
         rows=len(grid), detail=detail)

    grid_path = M2_DIR / "grid.csv"
    grid.to_csv(grid_path, index=False)
    return [{"name": grid_path.name, "path": str(grid_path), "rows": len(grid)}]


# ================= Module 3 =================
def run_module3(emit) -> list[dict]:
    """Annotate grid with CAT6 / MC / CLR / BLOCKED Y-N-SKIPPED columns."""
    grid_path = M2_DIR / "grid.csv"
    if not grid_path.exists():
        raise RuntimeError("Module 2 output missing: grid.csv. Run Module 2 first.")

    cfg = load_config()
    filters_cfg = cfg["filters"]

    emit(1, "Load grid + filter tables", "running")
    grid = _read_csv(grid_path)
    cat6 = _read_csv(M1_DIR / "cat6_filter.csv")
    mc = _read_csv(M1_DIR / "mc_listing_filter.csv")
    block = _read_csv(M1_DIR / "block_filter.csv")
    clr = _read_csv(M1_DIR / "clr_concept_filter.csv")
    emit(1, "Load grid + filter tables", "done", rows=len(grid))

    def _detail(spec, y_label, n_label, col, pass_vals):
        if not spec.get("enabled", True):
            return "disabled — pass-through"
        skipped = (grid[col] == steps.SKIPPED).sum()
        if skipped:
            return (f"match columns not found on grid/table — "
                    f"{skipped} rows SKIPPED (treated as pass, check Settings)")
        y = grid[col].isin(pass_vals).sum()
        return f"{y} {y_label} / {len(grid)-y} {n_label}"

    spec = filters_cfg["cat6"]
    emit(2, spec["label"], "running")
    grid = steps.annotate_match_filter(grid, cat6, spec)
    emit(2, spec["label"], "done", rows=len(grid),
         detail=_detail(spec, "Y", "N", spec["out_col"], set(spec["pass_values"])))

    spec = filters_cfg["mc_listing"]
    emit(3, spec["label"], "running")
    grid = steps.annotate_match_filter(grid, mc, spec)
    emit(3, spec["label"], "done", rows=len(grid),
         detail=_detail(spec, "Y", "N", spec["out_col"], set(spec["pass_values"])))

    spec = filters_cfg["clr_concept"]
    emit(4, spec["label"], "running")
    grid = steps.annotate_match_filter(grid, clr, spec)
    emit(4, spec["label"], "done", rows=len(grid),
         detail=_detail(spec, "YES", "NO", spec["out_col"], set(spec["pass_values"])))

    spec = filters_cfg["block"]
    emit(5, spec["label"], "running")
    grid = steps.annotate_block(grid, block, enabled=spec.get("enabled", True))
    if spec.get("enabled", True):
        y = (grid[steps.COL_BLOCK] == "Y").sum()
        detail = f"{y} blocked"
    else:
        detail = "disabled — pass-through"
    emit(5, spec["label"], "done", rows=len(grid), detail=detail)

    emit(6, "Save annotated grid", "running")
    out_path = M3_DIR / "annotated.csv"
    grid.to_csv(out_path, index=False)
    emit(6, "Save annotated grid", "done", rows=len(grid), detail=out_path.name)
    return [{"name": out_path.name, "path": str(out_path), "rows": len(grid)}]


# ================= Module 4 =================
def run_module4(emit, manual_filters: list[dict]) -> list[dict]:
    """Apply manual filters, compute PASS, save base.csv + full_grid.csv."""
    in_path = M3_DIR / "annotated.csv"
    if not in_path.exists():
        raise RuntimeError("Module 3 output missing: annotated.csv. Run Module 3 first.")

    cfg = load_config()

    emit(1, "Load annotated grid", "running")
    grid = _read_csv(in_path)
    emit(1, "Load annotated grid", "done", rows=len(grid))

    emit(2, "Annotate manual filters", "running")
    grid = steps.annotate_manual(grid, manual_filters)
    y = (grid[steps.COL_MANUAL] == "Y").sum()
    emit(2, "Annotate manual filters", "done", rows=len(grid),
         detail=f"{y} manually excluded")

    emit(3, "Compute PASS flag & slice base", "running")
    grid = steps.compute_pass(grid, cfg["filters"])
    base = steps.base_only(grid)
    emit(3, "Compute PASS flag & slice base", "done", rows=len(grid),
         detail=f"base {len(base)} passing / {len(grid)} total")

    emit(4, "Save base + full grid", "running")
    base_path = M4_DIR / "base.csv"
    grid_path = M4_DIR / "full_grid.csv"
    base.to_csv(base_path, index=False)
    grid.to_csv(grid_path, index=False)
    emit(4, "Save base + full grid", "done", rows=len(base),
         detail=f"base.csv ({len(base)} rows) · full_grid.csv ({len(grid)} rows)")
    return [
        {"name": base_path.name,  "path": str(base_path),  "rows": len(base)},
        {"name": grid_path.name,  "path": str(grid_path),  "rows": len(grid)},
    ]


# ================= Module 5 =================
# Map requirement config key → CSV file name in M1 output.
_REQ_FILE = {
    "barcode_req": "barcode_req.csv",
    "mc_req":      "mc_req.csv",
    "article_req": "article_req.csv",
    "mrp_req":     "mrp_req.csv",
    "option_req":  "option_req.csv",
    "sparky_req":  "sparky_req.csv",
    "size_req":    "size_req.csv",
    "table_req":   "table_req.csv",
}


def run_module5(emit) -> list[dict]:
    """Join the 7 requirement tables onto the base rows per config specs.
    Each requirement is individually enable/disable-able and its join columns
    are editable in the UI.
    """
    base_path = M4_DIR / "base.csv"
    if not base_path.exists():
        raise RuntimeError("Module 4 output missing: base.csv. Run Module 4 first.")

    cfg = load_config()
    req_cfg = cfg["requirements"]

    emit(1, "Load base rows", "running")
    base = _read_csv(base_path)
    emit(1, "Load base rows", "done", rows=len(base))

    for step_num, key in enumerate(REQUIREMENT_KEYS, start=2):
        spec = req_cfg[key]
        label = spec.get("label", key)
        emit(step_num, label, "running")

        if not spec.get("enabled", True):
            base[spec["out_col"]] = ""
            emit(step_num, label, "done", rows=len(base),
                 detail="disabled — blank column added")
            continue

        req_path = M1_DIR / _REQ_FILE[key]
        if not req_path.exists():
            base[spec["out_col"]] = ""
            emit(step_num, label, "done", rows=len(base),
                 detail="file missing in module1 — skipped")
            continue

        req_df = _read_csv(req_path)
        extra_cols = spec.get("extra_cols") or []
        base = steps.join_requirement(
            base,
            req_df,
            join_pairs=_spec_to_pairs(spec),
            req_col=spec["req_col"],
            out_col=spec["out_col"],
            extra_cols=extra_cols,
        )
        matched = (base[spec["out_col"]] != "").sum()
        pct = (matched / len(base) * 100) if len(base) else 0
        extra_str = f" + {', '.join(extra_cols)}" if extra_cols else ""
        detail = f"{matched} rows matched ({pct:.1f}%) → {spec['out_col']}{extra_str}"
        # A near-zero match rate almost always means a join-key format mismatch
        # rather than genuinely absent data — surface it instead of hiding it.
        if len(base) and pct < 5:
            keys = ", ".join(m["grid_col"] for m in spec["match"])
            detail += f"  ⚠ very low — check join keys ({keys})"
        emit(step_num, label, "done", rows=len(base), detail=detail)

    save_step = len(REQUIREMENT_KEYS) + 2  # one step per requirement, starting at 2
    emit(save_step, "Save grid with requirements", "running")
    out_path = M5_DIR / "with_requirements.csv"
    base.to_csv(out_path, index=False)
    emit(save_step, "Save grid with requirements", "done", rows=len(base), detail=out_path.name)
    return [{"name": out_path.name, "path": str(out_path), "rows": len(base)}]


# ================= Module 6 =================
def run_module6(emit) -> list[dict]:
    """Compute ELIGIBLE_QTY per config.eligible_qty, round numerics to 2dp,
    export final Excel.
    """
    in_path = M5_DIR / "with_requirements.csv"
    if not in_path.exists():
        raise RuntimeError("Module 5 output missing: with_requirements.csv. Run Module 5 first.")

    cfg = load_config()
    eq_spec = cfg["eligible_qty"]

    emit(1, "Load grid with requirements", "running")
    grid = _read_csv(in_path)
    emit(1, "Load grid with requirements", "done", rows=len(grid))

    emit(2, eq_spec.get("label", "Compute ELIGIBLE_QTY"), "running")
    grid = steps.compute_eligible_qty(grid, eq_spec)
    out_col = eq_spec.get("out_col", "ELIGIBLE_QTY")
    if eq_spec.get("enabled", True):
        computed = (grid[out_col] != "").sum()
        fixed = ", ".join(eq_spec.get("fixed_reqs", []))
        priority = " → ".join(r["req_col"] for r in eq_spec.get("priority_rules", []))
        default_req = eq_spec.get("default_req", "")
        detail = f"{computed} rows computed — min({fixed}, third picked from [{priority}] else {default_req})"
    else:
        detail = "disabled — blank column added"
    emit(2, eq_spec.get("label", "Compute ELIGIBLE_QTY"), "done",
         rows=len(grid), detail=detail)

    emit(3, "Export final Excel", "running")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    grid_out = steps.round_numerics(grid)
    # Always write a fixed-name intermediate so Module 7 can sort it.
    sort_path = M6_DIR / "for_sort.csv"
    grid_out.to_csv(sort_path, index=False)
    if len(grid_out) > 1_000_000:
        out_path = M6_DIR / f"final_{stamp}.csv"
        grid_out.to_csv(out_path, index=False)
        emit(3, "Export final Excel", "done", rows=len(grid_out),
             detail=f"{out_path.name} (CSV — row count > 1M)")
    else:
        out_path = M6_DIR / f"final_{stamp}.xlsx"
        with pd.ExcelWriter(out_path, engine="openpyxl") as xw:
            grid_out.to_excel(xw, sheet_name="base", index=False)
        emit(3, "Export final Excel", "done", rows=len(grid_out),
             detail=f"{out_path.name}")
    return [{"name": out_path.name, "path": str(out_path), "rows": len(grid_out)}]


# ================= Module 7 =================
M7_DIR = config.OUTPUT_DIR / "module7"
M7_DIR.mkdir(parents=True, exist_ok=True)


def run_module7(emit) -> list[dict]:
    """Sort the final grid by config.sorting keys and export a sorted Excel.

    Reads from Module 6's fixed-name intermediate (for_sort.csv) so sorting
    can be re-run independently without re-running Modules 1-6.
    """
    in_path = M6_DIR / "for_sort.csv"
    if not in_path.exists():
        raise RuntimeError("Module 6 output missing: for_sort.csv. Run Module 6 first.")

    cfg = load_config()
    sort_spec = cfg.get("sorting", {})

    emit(1, "Load Module 6 output", "running")
    grid = _read_csv(in_path)
    emit(1, "Load Module 6 output", "done", rows=len(grid))

    emit(2, sort_spec.get("label", "Sort output"), "running")
    if sort_spec.get("enabled", True):
        all_keys = sort_spec.get("keys") or []
        grid_cols = set(grid.columns)
        keys    = [k for k in all_keys if k.get("col") in grid_cols]
        skipped = [k["col"] for k in all_keys if k.get("col") not in grid_cols]
        grid = steps.sort_grid(grid, sort_spec)

        def _fmt_key(k):
            arrow = "↑" if k.get("order", "asc") != "desc" else "↓"
            if k.get("priority"):
                return f"{k['col']} (custom order, {len(k['priority'])} values {arrow})"
            return f"{k['col']} {arrow}"

        key_strs = [_fmt_key(k) for k in keys]
        detail = "sorted by: " + ", ".join(key_strs) if key_strs else "no valid keys — order unchanged"
        if skipped:
            detail += f"  ⚠ skipped (not in grid): {', '.join(skipped)}"
    else:
        detail = "disabled — order unchanged"
    emit(2, sort_spec.get("label", "Sort output"), "done", rows=len(grid), detail=detail)

    emit(3, "Export sorted Excel", "running")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    if len(grid) > 1_000_000:
        out_path = M7_DIR / f"sorted_{stamp}.csv"
        grid.to_csv(out_path, index=False)
        emit(3, "Export sorted Excel", "done", rows=len(grid),
             detail=f"{out_path.name} (CSV — row count > 1M)")
    else:
        out_path = M7_DIR / f"sorted_{stamp}.xlsx"
        with pd.ExcelWriter(out_path, engine="openpyxl") as xw:
            grid.to_excel(xw, sheet_name="base", index=False)
        emit(3, "Export sorted Excel", "done", rows=len(grid), detail=f"{out_path.name}")
    return [{"name": out_path.name, "path": str(out_path), "rows": len(grid)}]


# ================= Module 8 — Option Listing (YES/NO flag) =================
M8_DIR = config.OUTPUT_DIR / "module8"
M8_DIR.mkdir(parents=True, exist_ok=True)

# Match key between the Module 6 grid and Option Listing's ColourDist_Final.
# concept_new already carries article, MRP and colour; SZ_GRP completes the
# grain (the triple is unique in ColourDist_Final).
_OL_KEY_GRID = ["STORE_NAME", "CONCEPT_NEW", "SZ_GRP"]
_OL_KEY_FINAL = ["store", "concept_new", "SZ_GRP"]
_OL_NEW_COLS = ["OPTION_LIST_TAG", "OPTION_QTY", "OPTION_REMARK"]


def _attach_option_flags(grid: pd.DataFrame, final_path: Path) -> tuple[pd.DataFrame, dict]:
    """Add OPTION_LIST_TAG / OPTION_QTY / OPTION_REMARK from Option Listing's
    ColourDist_Final onto the Module 6 grid. Rows with no match stay blank."""
    use = _OL_KEY_FINAL + ["LIST_Tag", "Final_allocate_qty", "Alloc_Remark"]
    ol = pd.read_csv(final_path, usecols=use, dtype=str, keep_default_na=False)
    for c in _OL_KEY_FINAL:
        ol[c] = ol[c].str.strip()
    dup = int(ol.duplicated(_OL_KEY_FINAL).sum())
    if dup:                                   # not expected; keep the row with the most units
        ol["_q"] = pd.to_numeric(ol["Final_allocate_qty"], errors="coerce").fillna(0)
        ol = ol.sort_values("_q", ascending=False).drop_duplicates(_OL_KEY_FINAL).drop(columns="_q")
    ol = ol.rename(columns=dict(zip(_OL_KEY_FINAL, _OL_KEY_GRID)))
    ol["OPTION_LIST_TAG"] = ol["LIST_Tag"].str.strip().str.upper()
    ol = ol.rename(columns={"Final_allocate_qty": "OPTION_QTY", "Alloc_Remark": "OPTION_REMARK"})
    ol = ol[_OL_KEY_GRID + _OL_NEW_COLS]

    g = grid.drop(columns=[c for c in _OL_NEW_COLS if c in grid.columns])
    keys = pd.DataFrame({c: g[c].astype(str).str.strip() for c in _OL_KEY_GRID})
    merged = keys.merge(ol, on=_OL_KEY_GRID, how="left")
    for c in _OL_NEW_COLS:
        g[c] = merged[c].fillna("").to_numpy()
    tag = g["OPTION_LIST_TAG"]
    stats = {"rows": len(g), "yes": int((tag == "YES").sum()), "no": int((tag == "NO").sum()),
             "unmatched": int((tag == "").sum()), "dup_keys_collapsed": dup}
    return g, stats


def run_module8(emit, source_mode: str = "db", ol_steps: list | None = None,
                ol_options: dict | None = None) -> list[dict]:
    """Run the Option Listing pipeline, then add its YES/NO flag to the grid.

    The Option Listing steps (00 download -> 02/03 GRC+REQ -> 07/08 sell-through
    and eligibility -> 04 engine -> 05/06 reports) run as subprocesses via
    pipeline/option_listing.py. Afterwards the Module 6 output
    (for_sort.csv) is joined to ColourDist_Final on STORE_NAME + CONCEPT_NEW +
    SZ_GRP and written to output/module8/.
    """
    import time
    from . import option_listing as ol

    in_path = M6_DIR / "for_sort.csv"
    if not in_path.exists():
        raise RuntimeError("Module 6 output missing: for_sort.csv. Run Modules 1–6 first.")

    steps_sel = [s for s in ol.ORDER if s in set(ol.ORDER if ol_steps is None else ol_steps)]
    skipped_oracle = []
    if source_mode == "csv":                       # sample mode must never touch Oracle
        skipped_oracle = [s for s in steps_sel if ol.STEPS[s]["oracle"]]
        steps_sel = [s for s in steps_sel if not ol.STEPS[s]["oracle"]]

    n = len(steps_sel)
    names = {s: f"Option Listing step {s} — {ol.STEPS[s]['label']}" for s in steps_sel}
    num = {s: i + 1 for i, s in enumerate(steps_sel)}
    join_no = n + 1

    if steps_sel:
        try:
            ol.start_job(steps_sel, ol_options or {})
        except ol.JobBusy as e:
            raise RuntimeError(str(e))
        seen: dict[str, str] = {}
        last_detail = 0.0
        try:
            while True:
                st = ol.job_state(0)["job"]
                for s in st["steps"]:
                    sid, status, prev = s["id"], s["status"], seen.get(s["id"])
                    if status == "running":
                        now = time.time()
                        if prev != "running" or now - last_detail > 2:
                            last_detail = now
                            tail = next((ln.strip() for ln in reversed(st["log"]) if ln.strip()), "")
                            emit(num[sid], names[sid], "running", detail=tail[:140])
                    elif status != prev and status in ("done", "error"):
                        emit(num[sid], names[sid], "done" if status == "done" else "error",
                             detail=f"{s['duration']}s" if s["duration"] is not None else "")
                    seen[sid] = status
                if st["status"] != "running":
                    break
                time.sleep(1)
        except BaseException:
            ol.cancel_job()                        # Cancel (or any failure) must not leave Oracle steps running
            raise
        if st["status"] == "cancelled":
            raise RuntimeError("Option Listing run was cancelled")
        if st["status"] == "error":
            raise RuntimeError(st["error"] or "Option Listing run failed")

    emit(join_no, "Join YES/NO flag onto Module 6 grid", "running")
    finals = sorted(ol.OUT_DIR.glob("ColourDist_Final_????????.csv"), key=lambda p: p.stat().st_mtime)
    if not finals:
        raise RuntimeError("No ColourDist_Final file in output/option_listing/ — run Option Listing step 04 first.")
    final_path = finals[-1]
    grid = _read_csv(in_path)
    grid, stats = _attach_option_flags(grid, final_path)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    grid_out = steps.round_numerics(grid)
    grid_out.to_csv(M8_DIR / "for_allocation.csv", index=False)      # fixed name for the allocation engine (later)
    if len(grid_out) > 1_000_000:
        out_path = M8_DIR / f"option_listing_{stamp}.csv"
        grid_out.to_csv(out_path, index=False)
    else:
        out_path = M8_DIR / f"option_listing_{stamp}.xlsx"
        with pd.ExcelWriter(out_path, engine="openpyxl") as xw:
            grid_out.to_excel(xw, sheet_name="base", index=False)
    detail = (f"{out_path.name} · YES {stats['yes']:,} / NO {stats['no']:,} / no match {stats['unmatched']:,} "
              f"· flags from {final_path.name}")
    if skipped_oracle:
        detail += f" · sample mode: skipped Oracle steps {', '.join(skipped_oracle)}"
    emit(join_no, "Join YES/NO flag onto Module 6 grid", "done", rows=len(grid_out), detail=detail)
    return [{"name": out_path.name, "path": str(out_path), "rows": len(grid_out)}]


# ================= Module 9 — Final allocation =================
M9_DIR = config.OUTPUT_DIR / "module9"
M9_DIR.mkdir(parents=True, exist_ok=True)


def run_module9(emit, use_option_listing: bool = True) -> list[dict]:
    """Final allocation engine: serves store x dept x display groups by FILL_RATE
    (lowest first), gives MIN packs in round 1 and tops up towards MAX in the
    next rounds, never beyond the GRC pool or the requirements left. Rules are
    in pipeline/allocation.py and config.allocation.
    """
    from . import allocation

    if use_option_listing:
        in_path = M8_DIR / "for_allocation.csv"
        if not in_path.exists():
            raise RuntimeError("Module 8 output missing: for_allocation.csv. Run Module 8 first, "
                               "or run Module 9 without option listing.")
        src_label = "Load Module 8 grid"
    else:   # option listing skipped: no YES/NO flag, every row is in scope
        in_path = M6_DIR / "for_sort.csv"
        if not in_path.exists():
            raise RuntimeError("Module 6 output missing: for_sort.csv. Run Module 6 first.")
        src_label = "Load Module 6 grid (option listing skipped)"

    cfg = load_config()
    spec = {**cfg["allocation"], **({} if use_option_listing else {"include_option_tags": None})}
    label = spec.get("label", "Final allocation")

    emit(1, src_label, "running")
    grid = _read_csv(in_path)
    if not use_option_listing:       # drop any stale option columns so every row counts as in scope
        grid = grid.drop(columns=[c for c in ("OPTION_LIST_TAG", "OPTION_QTY", "OPTION_REMARK") if c in grid.columns])
    emit(1, src_label, "done", rows=len(grid))

    emit(2, label, "running")
    if not spec.get("enabled", True):
        emit(2, label, "done", rows=len(grid), detail="disabled in config.allocation.enabled — nothing allocated")
        return []
    req_levels = {s["out_col"]: [m["grid_col"] for m in s.get("match", [])]
                  for s in cfg["requirements"].values()}
    result, by_barcode, st = allocation.allocate(grid, spec, cfg["eligible_qty"], req_levels)
    rounds = " + ".join(f"R{i + 1} {int(q):,}" for i, q in enumerate(st["per_round"]))
    pct = st["grc_used"] / st["grc_pool"] * 100 if st["grc_pool"] else 0
    detail = (f"{st['rows_allocated']:,} of {st['in_scope']:,} rows in scope got stock · "
              f"{int(st['pieces']):,} pcs ({rounds}) · GRC used {int(st['grc_used']):,} / "
              f"{int(st['grc_pool']):,} ({pct:.1f}%) · {st['groups']:,} groups by {spec.get('order_col', 'FILL_RATE')}")
    if st["req_key_conflicts"]:
        detail += f" · ⚠ requirement not constant within its key: {st['req_key_conflicts']}"
    emit(2, label, "done", rows=len(result), detail=detail)

    emit(3, "Export allocation", "running")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    new_cols = [c for c in result.columns if c.startswith("ALLOC_") and c != "ALLOC_REMARK"] + \
               [c for c in result.columns if "_LEFT" in c]
    out = result.copy()
    out[new_cols] = out[new_cols].round(2)
    out.to_csv(M9_DIR / "allocation_result.csv", index=False)            # fixed name for whatever reads it next
    summary = pd.DataFrame(
        [("Rows in file", st["rows"]), ("Rows in scope (YES / blank tag, not excluded, pack+MIN+MAX present, requirement present)", st["in_scope"]),
         ("Store x dept x display groups", st["groups"]), ("Rows allocated", st["rows_allocated"]),
         ("Pieces allocated", st["pieces"]), ("Rounds run", st["rounds_run"]),
         *[(f"  pieces in round {i + 1}", q) for i, q in enumerate(st["per_round"])],
         ("GRC pool (pcs)", st["grc_pool"]), ("GRC used (pcs)", st["grc_used"]),
         *[(f"  rows: {k}", v) for k, v in st["remarks"].items()]],
        columns=["Item", "Value"])
    if len(out) > 1_000_000:
        out_path = M9_DIR / f"allocation_{stamp}.csv"
        out.to_csv(out_path, index=False)
    else:
        out_path = M9_DIR / f"allocation_{stamp}.xlsx"
        with pd.ExcelWriter(out_path, engine="openpyxl") as xw:
            out.to_excel(xw, sheet_name="allocation", index=False)
            by_barcode.round(2).to_excel(xw, sheet_name="barcode_summary", index=False)
            st["round_summary"].round(2).to_excel(xw, sheet_name="round_balances", index=False)
            summary.to_excel(xw, sheet_name="summary", index=False)
    emit(3, "Export allocation", "done", rows=len(out), detail=out_path.name)
    return [{"name": out_path.name, "path": str(out_path), "rows": len(out)}]


MODULES = {
    "1": {"name": "Fetch raw data",             "func": run_module1, "params": ["source_mode", "reuse_cache", "only"]},
    "2": {"name": "Build BARCODE × STORE grid",  "func": run_module2, "params": []},
    "3": {"name": "Apply system filters",         "func": run_module3, "params": []},
    "4": {"name": "Manual filters",              "func": run_module4, "params": ["manual_filters"]},
    "5": {"name": "Join requirements",            "func": run_module5, "params": []},
    "6": {"name": "Eligible qty + final export", "func": run_module6, "params": []},
    "7": {"name": "Sort + export",               "func": run_module7, "params": []},
    "8": {"name": "Option listing (YES/NO flag)", "func": run_module8, "params": ["source_mode", "ol_steps", "ol_options"]},
    "9": {"name": "Final allocation",            "func": run_module9, "params": ["use_option_listing"]},
}
