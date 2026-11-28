"""Fetch each dataset from Oracle or from the sample CSVs.

Queries and CSV filenames come from pipeline_config.json (editable via the
Settings panel in the UI), so a table/view rename only needs a config edit —
no code change. Every fetcher returns a pandas DataFrame with UPPER_CASE
column names, so downstream code doesn't care where the data came from.
"""
from __future__ import annotations
import pandas as pd
import config
from .pipeline_config import load_config

# Dataset keys — must match pipeline_config.json's "queries"/"csv_files" keys
DATASET_KEYS = [
    "grc", "grc2_raw", "store_master", "item_master", "cat6_filter", "cat6_rule_base",
    "mc_listing_filter", "block_filter", "clr_concept_filter",
    "lifecycle", "article_grid",
    "barcode_req", "mc_req", "article_req", "mrp_req",
    "option_req", "sparky_req", "size_req", "table_req",
    "sparky_sales_raw", "sparky_stock", "sparky_item_mv",
    "barcode_stock_raw", "barcode_alloc_raw", "barcode_last_wk_sl", "barcode_sku_hold",
    "mc_alloc_raw", "mc_wk_str", "mc_peak_summer", "mc_sl_tgt",
    "mc_last_4wk_sl", "mc_mdq", "mc_v3_surge",
    "option_alloc_level", "option_ppo_raw", "option_grc_raw", "option_item_mv",
    "option_mc_str", "option_ly_sales", "option_alloc_all",
    "art_alloc_raw", "art_wk_str", "art_peak_summer", "art_sl_tgt",
    "art_last_4wk_sl", "art_v3_surge",
    "mrp_alloc_raw", "mrp_sl_tgt", "mrp_last_4wk_sl",
    "sz_alloc_summary", "sz_store_base", "sz_size_grid",
    "alloc_base_raw", "alloc_td_sto_raw", "alloc_item_mv",
    "wh_stk_report_raw", "wh_item_mv",
    "wk_sl_icode_sales_raw", "wk_sl_icode_item_mv",
    "block_list_raw",
    "a2_proj_raw", "a2_mc_str", "a2_st_stk_raw", "a2_store_mstr_raw",
    "a2_tgt_raw", "a2_sale_raw", "a2_last4wk_sales_raw", "a2_last4wk_item_mv",
    "mc2_proj_raw", "mc2_mc_str", "mc2_st_stk_raw", "mc2_store_mstr_raw",
    "mc2_tgt_raw", "mc2_sale_raw", "mc2_last4wk_sales_raw", "mc2_last4wk_item_mv",
    "mrp2_proj_raw", "mrp2_mc_str", "mrp2_st_stk_raw", "mrp2_store_mstr_raw",
    "mrp2_tgt_raw", "mrp2_sale_raw", "mrp2_last4wk_sales_raw", "mrp2_last4wk_item_mv",
    "alloc_level_item_raw", "alloc_level_tgt_raw",
    # view-version sync (Nov 2026): inputs of the v2/v3 engines
    "barcode_big_size", "art_achv_grid", "art_aw_surge", "mc_achv_grid", "mc_aw_surge", "mc_ros", "sparky_item_base", "sparky_ytd", "sparky_stock_v2",
]

# --------- DB pool (lazy) ---------
_pool = None

def _get_pool():
    global _pool
    if _pool is None:
        import oracledb  # import here so CSV mode doesn't need it installed
        # The DB account uses an old (10G) password verifier that thin mode
        # rejects, so initialize thick mode against the Instant Client if one
        # is configured. Safe to skip if already initialized.
        lib_dir = getattr(config, "ORACLE_CLIENT_LIB_DIR", "")
        if lib_dir:
            try:
                oracledb.init_oracle_client(lib_dir=lib_dir)
            except Exception:
                pass  # already initialized, or thin mode already active
        _pool = oracledb.create_pool(
            user=config.ORACLE_USER,
            password=config.ORACLE_PASSWORD,
            dsn=config.ORACLE_DSN,
            min=config.ORACLE_POOL_MIN,
            max=config.ORACLE_POOL_MAX,
            increment=config.ORACLE_POOL_INCREMENT,
        )
    return _pool


def _db_query(sql: str) -> pd.DataFrame:
    pool = _get_pool()
    conn = pool.acquire()
    try:
        df = pd.read_sql(sql, conn)
    finally:
        pool.release(conn)
    df.columns = [c.upper() for c in df.columns]
    return df


def _csv_read(name: str) -> pd.DataFrame:
    path = config.CSV_DIR / name
    # Sample exports come from Windows tooling — utf-8 with a few cp1252 bytes.
    # Try utf-8 first, fall back to cp1252 (tolerates 0x80-0xFF).
    for enc in ("utf-8", "cp1252", "latin1"):
        try:
            df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding=enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise
    df.columns = [c.upper() for c in df.columns]
    return df


class DataSource:
    """Route each fetch to DB or CSV based on `mode`, using the current
    pipeline_config.json for queries / filenames.
    """

    def __init__(self, mode: str):
        assert mode in ("db", "csv"), f"unknown mode {mode!r}"
        self.mode = mode
        self.cfg = load_config()

    def _resolved_mode(self, key: str) -> str:
        """Return "db" or "csv" — the effective source for this dataset,
        honoring the per-dataset source_mode override in config.
        """
        override = self.cfg.get("source_mode", {}).get(key, "inherit")
        if override in ("db", "csv"):
            return override
        return self.mode

    def _fetch(self, key: str) -> pd.DataFrame:
        mode = self._resolved_mode(key)
        if mode == "db":
            sql = self.cfg["queries"][key]
            return _db_query(sql)
        else:
            fname = self.cfg["csv_files"][key]
            return _csv_read(fname)

    def grc(self) -> pd.DataFrame:
        return self._fetch("grc")

    def grc2_raw(self) -> pd.DataFrame:
        """Bypasses V_GRC — reads MISRETAIL."CUBE$PURCHASE" directly. Used
        instead of grc() when cfg["grc_rules"]["enabled"] is True."""
        return self._fetch("grc2_raw")

    def store_master(self) -> pd.DataFrame:
        return self._fetch("store_master")

    def item_master(self) -> pd.DataFrame:
        return self._fetch("item_master")

    def cat6_filter(self) -> pd.DataFrame:
        return self._fetch("cat6_filter")

    def cat6_rule_base(self) -> pd.DataFrame:
        """CAT6 × active-store cross-join (for the rules engine).

        In CSV mode, if the cat6_rule_base.csv sample doesn't exist, synthesize
        it on the fly from item_master.csv + store_master.csv — same as the
        Oracle base view does. This means the rules engine works out-of-the-box
        with the standard sample files.
        """
        mode = self._resolved_mode("cat6_rule_base")
        if mode == "db":
            return _db_query(self.cfg["queries"]["cat6_rule_base"])

        fname = self.cfg["csv_files"]["cat6_rule_base"]
        path = config.CSV_DIR / fname
        if path.exists():
            return _csv_read(fname)

        # Fallback: synthesize CAT6 × store cross-join from item_master + store_master.
        im = _csv_read(self.cfg["csv_files"]["item_master"])
        sm = _csv_read(self.cfg["csv_files"]["store_master"])
        if "CAT6" not in im.columns:
            raise RuntimeError("cat6_rule_base fallback needs CAT6 in item_master")
        # Mirror the Oracle base query's filters so CSV mode matches production:
        #   DIVISION IN ('KIDS','LADIES','MENS') AND season starts with AW26/SS26
        items = im
        if "DIVISION" in items.columns:
            items = items[items["DIVISION"].astype(str).str.upper()
                          .isin(("KIDS", "LADIES", "MENS"))]
        if "SEASON" in items.columns:
            items = items[items["SEASON"].astype(str).str.upper().str[:4]
                          .isin(("AW26", "SS26"))]
        # Distinct non-empty CAT6 values.
        cat6 = items[["CAT6"]].dropna()
        cat6 = cat6[cat6["CAT6"].astype(str).str.strip() != ""].drop_duplicates()
        # Only include the store columns the rules actually reference (mirrors the base view).
        keep = [c for c in ("SITE_CODE","STORE_NAME","STATE","DISTRICT",
                            "STORE_GRADE","CLUSTER_TYPE","FESTIVAL_GROUPING",
                            "STORE_STATUS") if c in sm.columns]
        stores = sm[keep].copy()
        if "STORE_STATUS" in stores.columns:
            stores = stores[stores["STORE_STATUS"].astype(str).str.upper().isin(("ACTIVE","UPCOMING_STORE"))]
        cat6["_k"] = 1
        stores["_k"] = 1
        base = cat6.merge(stores, on="_k").drop(columns=["_k"])
        return base

    def mc_listing_filter(self) -> pd.DataFrame:
        return self._fetch("mc_listing_filter")

    def block_filter(self) -> pd.DataFrame:
        return self._fetch("block_filter")

    def clr_concept_filter(self) -> pd.DataFrame:
        return self._fetch("clr_concept_filter")

    def lifecycle(self) -> pd.DataFrame:
        return self._fetch("lifecycle")

    def article_grid(self) -> pd.DataFrame:
        return self._fetch("article_grid")

    def barcode_req(self) -> pd.DataFrame:
        return self._fetch("barcode_req")

    def mc_req(self) -> pd.DataFrame:
        return self._fetch("mc_req")

    def article_req(self) -> pd.DataFrame:
        return self._fetch("article_req")

    def mrp_req(self) -> pd.DataFrame:
        return self._fetch("mrp_req")

    def option_req(self) -> pd.DataFrame:
        return self._fetch("option_req")

    def sparky_req(self) -> pd.DataFrame:
        return self._fetch("sparky_req")

    def size_req(self) -> pd.DataFrame:
        return self._fetch("size_req")

    def table_req(self) -> pd.DataFrame:
        return self._fetch("table_req")

    # ----- SPARKY_REQ rules-engine raw inputs (only fetched when enabled) -----
    def sparky_sales_raw(self) -> pd.DataFrame:
        return self._fetch("sparky_sales_raw")

    def sparky_stock(self) -> pd.DataFrame:
        return self._fetch("sparky_stock")

    def sparky_item_mv(self) -> pd.DataFrame:
        return self._fetch("sparky_item_mv")

    # ----- BARCODE_REQ rules-engine raw inputs (only fetched when enabled) -----
    def barcode_stock_raw(self) -> pd.DataFrame:
        return self._fetch("barcode_stock_raw")

    def barcode_alloc_raw(self) -> pd.DataFrame:
        return self._fetch("barcode_alloc_raw")

    def barcode_last_wk_sl(self) -> pd.DataFrame:
        return self._fetch("barcode_last_wk_sl")

    def barcode_sku_hold(self) -> pd.DataFrame:
        return self._fetch("barcode_sku_hold")

    # ----- MC_REQ rules-engine raw inputs (only fetched when enabled) -----
    def mc_alloc_raw(self) -> pd.DataFrame:
        return self._fetch("mc_alloc_raw")

    def mc_wk_str(self) -> pd.DataFrame:
        return self._fetch("mc_wk_str")

    def mc_peak_summer(self) -> pd.DataFrame:
        return self._fetch("mc_peak_summer")

    def mc_sl_tgt(self) -> pd.DataFrame:
        return self._fetch("mc_sl_tgt")

    def mc_last_4wk_sl(self) -> pd.DataFrame:
        return self._fetch("mc_last_4wk_sl")

    def mc_mdq(self) -> pd.DataFrame:
        return self._fetch("mc_mdq")

    def mc_v3_surge(self) -> pd.DataFrame:
        return self._fetch("mc_v3_surge")

    # ----- OPTION_REQ rules-engine raw inputs (only fetched when enabled) -----
    def option_alloc_level(self) -> pd.DataFrame:
        return self._fetch("option_alloc_level")

    def option_ppo_raw(self) -> pd.DataFrame:
        return self._fetch("option_ppo_raw")

    def option_grc_raw(self) -> pd.DataFrame:
        return self._fetch("option_grc_raw")

    def option_item_mv(self) -> pd.DataFrame:
        return self._fetch("option_item_mv")

    def option_mc_str(self) -> pd.DataFrame:
        return self._fetch("option_mc_str")

    def option_ly_sales(self) -> pd.DataFrame:
        return self._fetch("option_ly_sales")

    def option_alloc_all(self) -> pd.DataFrame:
        return self._fetch("option_alloc_all")

    # ----- ART_REQ rules-engine raw inputs (only fetched when enabled) -----
    def art_alloc_raw(self) -> pd.DataFrame:
        return self._fetch("art_alloc_raw")

    def art_wk_str(self) -> pd.DataFrame:
        return self._fetch("art_wk_str")

    def art_peak_summer(self) -> pd.DataFrame:
        return self._fetch("art_peak_summer")

    def art_sl_tgt(self) -> pd.DataFrame:
        return self._fetch("art_sl_tgt")

    def art_last_4wk_sl(self) -> pd.DataFrame:
        return self._fetch("art_last_4wk_sl")

    def art_v3_surge(self) -> pd.DataFrame:
        return self._fetch("art_v3_surge")

    def barcode_big_size(self) -> pd.DataFrame:
        return self._fetch("barcode_big_size")

    def art_achv_grid(self) -> pd.DataFrame:
        return self._fetch("art_achv_grid")

    def art_aw_surge(self) -> pd.DataFrame:
        return self._fetch("art_aw_surge")

    def mc_achv_grid(self) -> pd.DataFrame:
        return self._fetch("mc_achv_grid")

    def mc_aw_surge(self) -> pd.DataFrame:
        return self._fetch("mc_aw_surge")

    def mc_ros(self) -> pd.DataFrame:
        return self._fetch("mc_ros")

    def sparky_item_base(self) -> pd.DataFrame:
        return self._fetch("sparky_item_base")

    def sparky_ytd(self) -> pd.DataFrame:
        return self._fetch("sparky_ytd")

    def sparky_stock_v2(self) -> pd.DataFrame:
        return self._fetch("sparky_stock_v2")

    # ----- MRP_REQ rules-engine raw inputs (only fetched when enabled) -----
    def mrp_alloc_raw(self) -> pd.DataFrame:
        return self._fetch("mrp_alloc_raw")

    def mrp_sl_tgt(self) -> pd.DataFrame:
        return self._fetch("mrp_sl_tgt")

    def mrp_last_4wk_sl(self) -> pd.DataFrame:
        return self._fetch("mrp_last_4wk_sl")

    # ----- SZ_REQ rules-engine raw inputs (only fetched when enabled) -----
    def sz_alloc_summary(self) -> pd.DataFrame:
        return self._fetch("sz_alloc_summary")

    def sz_store_base(self) -> pd.DataFrame:
        return self._fetch("sz_store_base")

    def sz_size_grid(self) -> pd.DataFrame:
        return self._fetch("sz_size_grid")

    # ----- Base-view rules-engine raw inputs (only fetched when enabled) -----
    def alloc_base_raw(self) -> pd.DataFrame:
        return self._fetch("alloc_base_raw")

    def alloc_td_sto_raw(self) -> pd.DataFrame:
        return self._fetch("alloc_td_sto_raw")

    def alloc_item_mv(self) -> pd.DataFrame:
        return self._fetch("alloc_item_mv")

    def wh_stk_report_raw(self) -> pd.DataFrame:
        return self._fetch("wh_stk_report_raw")

    def wh_item_mv(self) -> pd.DataFrame:
        return self._fetch("wh_item_mv")

    def wk_sl_icode_sales_raw(self) -> pd.DataFrame:
        return self._fetch("wk_sl_icode_sales_raw")

    def wk_sl_icode_item_mv(self) -> pd.DataFrame:
        return self._fetch("wk_sl_icode_item_mv")

    def block_list_raw(self) -> pd.DataFrame:
        return self._fetch("block_list_raw")

    # ----- ART chain-2 rules-engine raw inputs (only fetched when enabled) -----
    def a2_proj_raw(self) -> pd.DataFrame:
        return self._fetch("a2_proj_raw")

    def a2_mc_str(self) -> pd.DataFrame:
        return self._fetch("a2_mc_str")

    def a2_st_stk_raw(self) -> pd.DataFrame:
        return self._fetch("a2_st_stk_raw")

    def a2_store_mstr_raw(self) -> pd.DataFrame:
        return self._fetch("a2_store_mstr_raw")

    def a2_tgt_raw(self) -> pd.DataFrame:
        return self._fetch("a2_tgt_raw")

    def a2_sale_raw(self) -> pd.DataFrame:
        return self._fetch("a2_sale_raw")

    def a2_last4wk_sales_raw(self) -> pd.DataFrame:
        return self._fetch("a2_last4wk_sales_raw")

    def a2_last4wk_item_mv(self) -> pd.DataFrame:
        return self._fetch("a2_last4wk_item_mv")

    # ----- MC chain-2 rules-engine raw inputs (only fetched when enabled) -----
    def mc2_proj_raw(self) -> pd.DataFrame:
        return self._fetch("mc2_proj_raw")

    def mc2_mc_str(self) -> pd.DataFrame:
        return self._fetch("mc2_mc_str")

    def mc2_st_stk_raw(self) -> pd.DataFrame:
        return self._fetch("mc2_st_stk_raw")

    def mc2_store_mstr_raw(self) -> pd.DataFrame:
        return self._fetch("mc2_store_mstr_raw")

    def mc2_tgt_raw(self) -> pd.DataFrame:
        return self._fetch("mc2_tgt_raw")

    def mc2_sale_raw(self) -> pd.DataFrame:
        return self._fetch("mc2_sale_raw")

    def mc2_last4wk_sales_raw(self) -> pd.DataFrame:
        return self._fetch("mc2_last4wk_sales_raw")

    def mc2_last4wk_item_mv(self) -> pd.DataFrame:
        return self._fetch("mc2_last4wk_item_mv")

    # ----- MRP chain-2 rules-engine raw inputs (only fetched when enabled) -----
    def mrp2_proj_raw(self) -> pd.DataFrame:
        return self._fetch("mrp2_proj_raw")

    def mrp2_mc_str(self) -> pd.DataFrame:
        return self._fetch("mrp2_mc_str")

    def mrp2_st_stk_raw(self) -> pd.DataFrame:
        return self._fetch("mrp2_st_stk_raw")

    def mrp2_store_mstr_raw(self) -> pd.DataFrame:
        return self._fetch("mrp2_store_mstr_raw")

    def mrp2_tgt_raw(self) -> pd.DataFrame:
        return self._fetch("mrp2_tgt_raw")

    def mrp2_sale_raw(self) -> pd.DataFrame:
        return self._fetch("mrp2_sale_raw")

    def mrp2_last4wk_sales_raw(self) -> pd.DataFrame:
        return self._fetch("mrp2_last4wk_sales_raw")

    def mrp2_last4wk_item_mv(self) -> pd.DataFrame:
        return self._fetch("mrp2_last4wk_item_mv")

    # ----- V_ALLOCATION_LEVEL rules-engine raw inputs (only fetched when enabled) -----
    def alloc_level_item_raw(self) -> pd.DataFrame:
        return self._fetch("alloc_level_item_raw")

    def alloc_level_tgt_raw(self) -> pd.DataFrame:
        return self._fetch("alloc_level_tgt_raw")
