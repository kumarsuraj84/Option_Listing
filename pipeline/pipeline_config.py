"""Editable pipeline configuration — everything about the pipeline that can be
tweaked from the UI without touching Python code.

Stored as pipeline_config.json next to app.py. Every module re-loads the file
on each run, so an edit + save takes effect on the next "Run module" click.

Sections
--------
- queries          — SQL text per dataset (edited in the Queries drawer view)
- csv_files        — CSV filename per dataset (for CSV mode)
- source_mode      — per-dataset "inherit" | "db" | "csv" override
- filters          — Module 3 system filters (cat6, mc_listing, clr_concept, block)
- enrichments      — Module 2 lifecycle, article_grid, allocation_option specs
- requirements     — Module 5 requirement-table joins (8 entries)
- eligible_qty     — Module 6 ELIGIBLE_QTY formula config (priority-rule based)
"""
from __future__ import annotations
import json
import copy

import config as app_config
from .cat6_rules_default import DEFAULT_CAT6_RULES

CONFIG_PATH = app_config.BASE_DIR / "pipeline_config.json"

DEFAULT_CONFIG = {
    # ----------------- Queries -----------------
    "queries": {
        "grc":                "SELECT BARCODE, GRC_Q FROM CK_A2166.V_GRC WHERE GRC_DATE >= TRUNC(SYSDATE-2,'DD')",
        # Bypasses V_GRC when grc_rules.enabled — reads MISRETAIL."CUBE$PURCHASE"
        # directly. Verified equivalent: BARCODE/GRC_Q/GRC_DATE in the view all
        # come straight from this table's own columns (P.BARCODE, P.ENTRY_QTY,
        # P.ENTRY_DATE) — the view's LEFT JOINs to ITEM_MV/SITE_MASTER contribute
        # no column this app ever selects, so skipping them changes nothing.
        "grc2_raw":           "SELECT BARCODE, ENTRY_QTY AS GRC_Q FROM MISRETAIL.\"CUBE$PURCHASE\" "
                              "WHERE CUBENAME='GRC_ANA' AND SITECODE IN (123,420) AND ENTRY_DATE >= TRUNC(SYSDATE-2,'DD')",
        "store_master":       (
            "SELECT SITE_CODE, STORE_NAME, STORE_STATUS, STORE_TYPE, "
            "       CLUSTER_TYPE, STATE, CITY_NAME, DISTRICT, STORE_GRADE, "
            "       FESTIVAL_GROUPING, REGION_TYPE, REF_STORE, "
            "       OPENING_DATE, STORE_TAG, PLNG_STORE_TAG "
            "FROM MISRETAIL.t_store_opening_date"
        ),
        "item_master":        "SELECT * FROM REPORT.V_ITEM_MASTER",
        "cat6_filter":        "SELECT CAT6, STORE_NAME, CAT6_LIST FROM CK_A2166.v_cat6_list",
        "cat6_rule_base":     (
            "WITH base_cat6 AS ("
            "  SELECT DISTINCT CAT6 FROM SSRK.ITEM_MV"
            "  WHERE DIVISION IN ('KIDS','LADIES','MENS')"
            "    AND SUBSTR(INVITEM_UDFSTRING03, 1, 4) IN ('AW26','SS26')"
            ") "
            "SELECT b.CAT6, s.SITE_CODE, s.STORE_NAME, s.STATE, s.DISTRICT, "
            "       s.STORE_GRADE, s.CLUSTER_TYPE, s.FESTIVAL_GROUPING "
            "FROM base_cat6 b "
            "CROSS JOIN MISRETAIL.T_STORE_OPENING_DATE s "
            "WHERE s.STORE_STATUS IN ('ACTIVE','UPCOMING_STORE')"
        ),
        "mc_listing_filter":  "SELECT STORE_NAME, DEPARTMENT, MC_LISTING FROM MISRETAIL.t_store_mc_listing",
        "block_filter":       "SELECT * FROM REPORT.t_store_item_block_list",
        "clr_concept_filter": "SELECT * FROM REPORT.T_CLR_CONCEPT_AW26_V1",
        "lifecycle":          "SELECT * FROM T_ALLOCATION_LEVEL WHERE START_DATE <= TRUNC(SYSDATE) AND END_DATE >= TRUNC(SYSDATE)",
        "article_grid":       "SELECT * FROM t_article_grid_lxmi",
        "barcode_req":        "SELECT * FROM ck_a2166.v_barcode_req_apps_grc_v3",
        "mc_req":             "SELECT * FROM ck_a2166.v_mc_req_apps",
        "article_req":        "SELECT * FROM ck_a2166.v_art_req_apps_2",
        "mrp_req":            "SELECT * FROM ck_a2166.v_mrp_req_apps_2",
        "option_req":         "SELECT * FROM ck_a2166.v_option_req_apps",
        "sparky_req":         "SELECT * FROM ck_a2166.v_sparky_pbs_req_new",
        "size_req":           "SELECT * FROM ck_a2166.v_sz_req_apps",
        # No Oracle view exists for this yet — it currently comes from the
        # table_req.csv Excel export only (source_mode pinned to "csv" below).
        # Fill in the real view here once it exists, then flip source_mode.
        "table_req":          "-- TODO: no Oracle view yet, CSV-only\nSELECT * FROM table_req",
        # ----- SPARKY_REQ rules-engine raw inputs (see "sparky_rules" below) -----
        # Only fetched by Module 1 when sparky_rules.enabled is True — replaces
        # the direct sparky_req view fetch above with a Python recomputation of
        # CK_A2166.V_SPARKY_PBS_REQ from these 3 raw tables.
        # Wide 90-day window on purpose — sparky_rules.sales_window_days trims
        # further in Python, so tuning it from the UI never needs a SQL edit.
        "sparky_sales_raw":   (
            "SELECT SL.BARCODE, SL.SITECODE, SL.BILLDATE, SL.CUSTOM_SL_Q "
            "FROM MISRETAIL.T_CUSTOM_COGS SL "
            "WHERE SL.BILLDATE >= TRUNC(SYSDATE) - 90"
        ),
        "sparky_stock":       (
            "SELECT STORE_NAME, ATTRIBUTE1, DIVISION, SECTION, DISPLAY_TYPE, DEPARTMENT, "
            "       ARTICLE_NAME, CAT4, CAT2, LM_SL_Q, MTD_SL_Q, TTL_STK_Q, TO_Q "
            "FROM CK_A2166.V_ALLOCATION "
            "WHERE DIVISION = 'MENS' AND CAT2 = 'SPARKY'"
        ),
        "sparky_item_mv":     (
            "SELECT ICODE, DIVISION, CAT2, DEPARTMENT, ARTICLE_NAME, CAT4 "
            "FROM SSRK.ITEM_MV "
            "WHERE DIVISION = 'MENS' AND CAT2 = 'SPARKY'"
        ),
        # view_version v2 (V_SPARKY_PBS_REQ_NEW): item universe, YTD sales shares, and sparky stock
        # (SPARKY_STORE_STOCK CTE), each aggregated in Oracle exactly as the view does.
        "sparky_item_base":   (
            "SELECT DISTINCT INVITEM_UDFSTRING06, DEPARTMENT, ARTICLE_NAME, CAT4 FROM SSRK.ITEM_MV WHERE CAT2 = "
            "'SPARKY' AND SUBSTR(INVITEM_UDFSTRING03,1,4) IN ('SS26','AW26')"
        ),
        "sparky_ytd":         (
            "SELECT C.STORE_NAME, B.DEPARTMENT, B.INVITEM_UDFSTRING06, B.ARTICLE_NAME, B.CAT4, SUM(CASE WHEN B.CAT2 = "
            "'SPARKY' THEN A.CUSTOM_SL_Q ELSE 0 END) SPARKY_YTD_SL_Q, SUM(A.CUSTOM_SL_Q) TOTAL_YTD_SL_Q FROM "
            "MISRETAIL.T_CUSTOM_COGS A LEFT JOIN SSRK.ITEM_MV B ON A.BARCODE = B.ICODE LEFT JOIN "
            "MISRETAIL.T_STORE_OPENING_DATE C ON A.SITECODE = C.SITE_CODE WHERE A.BILLDATE >= DATE '2026-02-01' AND "
            "SUBSTR(B.INVITEM_UDFSTRING03,1,4) IN ('AW26','SS26') AND B.CAT2 IS NOT NULL AND B.ATTRIBUTE1 IN "
            "('REGULAR') AND B.DIVISION IN ('MENS','LADIES') GROUP BY C.STORE_NAME, B.DEPARTMENT, "
            "B.INVITEM_UDFSTRING06, B.ARTICLE_NAME, B.CAT4"
        ),
        "sparky_stock_v2":    (
            "SELECT A.STORE_NAME, A.DEPARTMENT, B.INVITEM_UDFSTRING06, A.ARTICLE_NAME, A.CAT4, SUM(A.STK_Q) + "
            "SUM(A.ADJ_IN_TRANSIT_Q) + SUM(A.ADJ_PACK_PEND_Q) + SUM(A.ADJ_TO_Q) ADJ_TTL_Q, SUM(A.ADJ_STK_Q) + "
            "SUM(A.IN_TRANSIT_Q) + SUM(A.PACK_PEND_Q) + SUM(A.TO_Q) TTL_Q, SUM(A.MTD_SL_Q) MTD_SL_Q, SUM(A.LM_SL_Q) "
            "LM_SL_Q FROM MISRETAIL.T_ALLOCATION_FOR_ALL_DIVISION A LEFT JOIN SSRK.ITEM_MV B ON A.BARCODE = B.ICODE "
            "WHERE A.CAT2 = 'SPARKY' GROUP BY A.STORE_NAME, A.DEPARTMENT, B.INVITEM_UDFSTRING06, A.ARTICLE_NAME, A.CAT4"
        ),
        # ----- BARCODE_REQ rules-engine raw inputs (see "barcode_rules" below) -----
        # Only fetched by Module 1 when barcode_rules.enabled is True — replaces
        # the direct barcode_req view fetch above with a Python recomputation of
        # CK_A2166.V_BARCODE_REQ_APPS_GRC_V2. 4 raw tables are genuinely new;
        # the other 4 tables the view needs (block_filter, mc_listing_filter,
        # cat6_filter, article_grid) are already fetched elsewhere in Module 1
        # and reused as-is — no duplicate fetch.
        # view_version v3 (V_BARCODE_REQ_APPS_GRC_V3): stock = TODAY's GRC receipts joined to the item
        # master (T_GRC + T_WMS_STK of the view). v2 used CK_A2166.V_WH_STOCK instead.
        "barcode_stock_raw":  (
            "WITH T_GRC AS (SELECT D.ICODE, SUM(D.ACQTY) AS GRC_Q FROM invgrcmain G INNER JOIN invgrcdet D ON G.GRCCODE "
            "= D.GRCCODE INNER JOIN invsetdet S ON D.INVSETMAIN_CODE = S.SETCODE AND D.ICODE = S.ICODE INNER JOIN "
            "purordmain M ON D.ORDCODE = M.ORDCODE WHERE TRUNC(G.GRCDT) = TRUNC(SYSDATE,'DD') GROUP BY D.ICODE HAVING "
            "SUM(D.ACQTY) > 0) SELECT GR.ICODE, I.ATTRIBUTE1, CASE WHEN I.DIVISION IN ('MENS','LADIES','KIDS') THEN "
            "'APPS' ELSE 'GM' END AS CAT, I.DIVISION, I.SECTION, I.DEPARTMENT, I.DISPLAY_TYPE, I.ARTICLE_NAME, I.MRP, "
            "I.CAT2, I.CAT4, I.CAT6, I.CAT3, I.CAT5, I.CAT1, I.DESC1, '-' DESC2, I.DESC3, I.DESC5, I.DESC6, I.SEASON, "
            "I.CONCEPT_NEW CONCEPT, I.COLOR, I.DESC4, GR.GRC_Q FROM T_GRC GR INNER JOIN REPORT.V_ITEM_MASTER I ON "
            "I.ICODE = GR.ICODE WHERE I.DIVISION IN ('MENS','LADIES','KIDS')"
        ),
        "barcode_alloc_raw":  (
            "SELECT STORE_NAME, BARCODE, STK_Q, INTR_Q, PRD_Q, TO_Q, TD_TO_Q, "
            "       TTL_STK_Q, LM_SL_Q, MTD_SL_Q "
            "FROM CK_A2166.V_ALLOCATION"
        ),
        "barcode_last_wk_sl": (
            "SELECT STORE_NAME, BARCODE, MAX_SLQ "
            "FROM CK_A2166.V_LAST_4WK_SL_ST_ICODE"
        ),
        "barcode_sku_hold":   (
            "SELECT STORE, ICODE, ST_SKU_LIST "
            "FROM CK_A2166.V_STORE_ICODE_BLOCK_LIST"
        ),
        "barcode_big_size":   (
            "SELECT DEPARTMENT, CAT4, STORE_NAME, BIG_SIZE_LIST "
            "FROM REPORT.T_BIG_SIZE_LIST_PBS"
        ),
        # ----- MC_REQ rules-engine raw inputs (see "mc_rules" below) -----
        # Only fetched when mc_rules.enabled is True — replaces the direct
        # mc_req view fetch above with a Python recomputation of V_MC_REQ_APPS_2.
        # 7 new raw tables. The view's other 3 upstream tables (V_FRESH_STK,
        # T_STK_CONSIDER_LAXMI, t_top_mc_filter) only feed cosmetic output
        # columns (FRESH_TTL_STK_Q, SS_AW25_CONSIDER, TOP_MC_FILTER) — REQ
        # and FILL_RATE don't depend on them, so they're intentionally skipped.
        "mc_alloc_raw":       (
            "SELECT SHRTNAME, ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, DISPLAYTPE, MC_LISTING, "
            "       PROJ_1, PROJ_2, PROJ_3, PROJ_4, PROJ_5, PROJ_6, MC_STR, PBS, "
            "       LM_SL_Q, MTD_SL_Q, ADJ_TTL_STK_Q, TTL_STK_Q, "
            "       STK_Q, INTR_Q, PRD_Q, TO_Q, ADJ_STK_Q, ADJ_INTR_Q, ADJ_PRD_Q, ADJ_TO_Q, LY_STK_Q "
            "FROM V_MC_ALLOCATION "
            "WHERE DIVISION IN ('MENS','LADIES','KIDS')"
        ),
        "mc_wk_str":          (
            "SELECT ATTRIBUTE1, ZONE, STORE_GRADE, MIN_WK_STR, MAX_WK_STR "
            "FROM REPORT.T_WEEK_STR"
        ),
        "mc_peak_summer":     (
            "SELECT DEPARTMENT, ATTRIBUTE1 "
            "FROM REPORT.t_peak_summer_mc"
        ),
        "mc_sl_tgt":          (
            "SELECT STORE_NAME, DEPARTMENT, DISPLAY_TYPE, TGT_Q, TGT_V, SL_Q, SL_V, ACHV_PER "
            "FROM CK_A2166.v_sl_tgt_mc"
        ),
        "mc_last_4wk_sl":     (
            "SELECT STORE_NAME, DEPARTMENT, DISPLAY_TYPE, WK1, WK2, WK3 "
            "FROM CK_A2166.V_LAST_4WK_SL_ST_MC"
        ),
        # V_MDQ_STR, decomposed. The real view computes a LOT more than this
        # (BGT_MC_STR, DIFF_STR, MAX_CAP, SAFETY_DAYS, M1_DAYS..M6_DAYS,
        # MDQ_STR_ACTUAL — a hardcoded-store-list day-remaining calculation
        # comparable in size to MC_REQ on its own) — but mc_mdq's own query
        # only ever selected STORE_NAME/DIVISION/DEPARTMENT/DISPLAY_TYPE/MDQ,
        # and tracing the view confirms MDQ is just NVL(F.MDQ,0), a plain
        # LEFT JOIN lookup on T_ALLOCATION_FIXTURE_BASE_1 against the
        # store×item universe — every later CTE in the view is provably dead
        # code from this app's perspective (same precedent as V_FRESH_STK /
        # PROJ_x_V / LY_STK_Q / USE_ACH). Replicated mechanically here — no
        # Python compute layer needed, no new toggle (mc_mdq is already
        # behind mc_rules' existing toggle).
        "mc_mdq":             (
            "WITH ITEM_BASE AS ( "
            "  SELECT DISTINCT ATTRIBUTE1, DIVISION, DEPARTMENT, "
            "         CASE WHEN INVITEM_UDFSTRING06 = 'TABLE' THEN 'TABLE' ELSE 'NON_TABLE' END AS DISPLAY_TYPE "
            "  FROM ssrk.ITEM_MV WHERE DIVISION IN ('KIDS','LADIES','MENS') "
            ") "
            ",STORE_BASE AS ( "
            "  SELECT SITE_CODE, STORE_NAME, STORE_STATUS FROM MISRETAIL.T_STORE_OPENING_DATE "
            "  WHERE STORE_STATUS IN ('ACTIVE','UPCOMING_STORE') "
            ") "
            "SELECT S.STORE_NAME, I.DIVISION, I.DEPARTMENT, I.DISPLAY_TYPE, NVL(F.MDQ,0) AS MDQ "
            "FROM STORE_BASE S "
            "JOIN ITEM_BASE I ON 1=1 "
            "LEFT JOIN MISRETAIL.T_ALLOCATION_FIXTURE_BASE_1 F "
            "  ON S.STORE_NAME=F.STORE AND I.DIVISION=F.DIVISION AND I.DEPARTMENT=F.DEPARTMENT "
            "  AND I.ATTRIBUTE1=F.ATTRIBUTE1 AND I.DISPLAY_TYPE=F.DISPLAY_TYPE"
        ),
        "mc_v3_surge":        (
            "SELECT DEPARTMENT, DISPLAY_TYPE, STORE_NAME, V3_SURGE "
            "FROM REPORT.T_V3_SURGE"
        ),
        # view_version v2 (V_MC_REQ_APPS): achievement grid, winter surge, and the
        # sales-rate (ROS) floor. mc_ros is fetched LAST — compute fires on it.
        "mc_achv_grid":       (
            "SELECT ATTRIBUTE1, STORE_TAG, STORE_GRADE, PBS_FILL_RATE_CAP, ACHIV_GRID_MIN, ACHIV_GRID_MAX "
            "FROM REPORT.T_ACHIV_GRID"
        ),
        "mc_aw_surge":        (
            "SELECT STORE AS STORE_NAME, DEPARTMENT, PROJ_QTY_CONT AS PROJ_SURGE "
            "FROM REPORT.T_WINTER_SURGE_SHUBHAM"
        ),
        "mc_ros":             (
            "SELECT STORE_NAME, DEPARTMENT, DISPLAY_TYPE, WK1, WK2, WK3, WK4 "
            "FROM CK_A2166.V_LAST_4WK_SL_ST_MC_NEW"
        ),
        # ----- OPTION_REQ rules-engine raw inputs (see "option_rules" below) -----
        # Only fetched when option_rules.enabled is True — replaces the direct
        # option_req view fetch above with a Python recomputation of
        # V_OPTION_REQ_APPS. 7 new raw tables. Season / warehouse-site /
        # excluded-store / excluded-grade filters are fixed Python constants
        # (OPTION_SEASONS etc. in steps.py) — not exposed as UI-tunables,
        # same treatment as BARCODE_REQ's size-CAT4 list.
        "option_alloc_level": (
            "SELECT ICODE, ATTRIBUTE1, DIVISION, SECTION, DISPLAY_TYPE, DEPARTMENT, "
            "       MRP, SEASON, OPTION_LEVEL, ALLOCATION_OPTION "
            "FROM CK_A2166.V_ALLOCATION_LEVEL"
        ),
        "option_ppo_raw":     (
            "SELECT BARCODE, PENDING_ON_AMENDED_QTY "
            "FROM MISRETAIL.CUBE$ORDSTAT "
            "WHERE CUBENAME = 'PO_ANA' AND PENDING_ON_AMENDED_QTY > 0"
        ),
        "option_grc_raw":     (
            "SELECT P.BARCODE, P.ENTRY_QTY "
            "FROM MISRETAIL.\"CUBE$PURCHASE\" P "
            "JOIN MISRETAIL.SITE_MASTER S ON S.SITECODE = P.SITECODE AND S.SITEALIAS IN ('CKSPL-WH-KHETAWAS','CKSPL-WH-FARUKHNAGAR')"
        ),
        "option_item_mv":     (
            "SELECT ICODE, ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, MRP, INVITEM_UDFSTRING06 "
            "FROM MISRETAIL.ITEM_MV "
            "WHERE DIVISION IN ('MENS','LADIES','KIDS')"
        ),
        "option_mc_str":      (
            "SELECT STORE_NAME, DIVISION, DEPT, TABLE_TYPE, NEW_BGT_STR "
            "FROM MISRETAIL.T_AUTO_MC_STR_DEPT"
        ),
        "option_ly_sales":    (
            "SELECT BARCODE, STORE, MONTH_1, MONTH_1A, MONTH_2, MONTH_2A, MONTH_3, MONTH_3A "
            "FROM MISRETAIL.T_ALLOCATION_LY_SL_Q_NEW"
        ),
        "option_alloc_all":   (
            "SELECT BARCODE, STORE_NAME, DIVISION, SECTION, DEPARTMENT, MRP, "
            "       LM_SL_Q, MTD_SL_Q, ADJ_STK_Q, PACK_PEND_Q, TO_Q, "
            "       STK_Q, ADJ_IN_TRANSIT_Q, ADJ_PACK_PEND_Q, ADJ_TO_Q "
            "FROM MISRETAIL.t_allocation_for_all_division"
        ),
        # ----- ART_REQ rules-engine raw inputs (see "art_rules" below) -----
        # Only fetched when art_rules.enabled is True — replaces the direct
        # article_req view fetch above with a Python recomputation of
        # V_ART_REQ_APPS. 6 new raw tables. Self-contained on purpose: 3 of
        # them (art_wk_str/art_peak_summer/art_v3_surge) duplicate the exact
        # same queries as mc_wk_str/mc_peak_summer/mc_v3_surge rather than
        # reusing those datasets, since those are only fetched when mc_rules
        # is separately enabled — coupling the two toggles would break
        # ART_REQ rules whenever MC_REQ rules are off.
        "art_alloc_raw":      (
            "SELECT SHRTNAME, ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, DISPLAYTPE, ARTICLE_NAME, MC_LISTING, "
            "       PROJ_1, PROJ_2, PROJ_3, PROJ_4, PROJ_5, PROJ_6, MC_STR, PBS, "
            "       LM_SL_Q, MTD_SL_Q, ADJ_TTL_STK_Q, TTL_STK_Q, "
            "       STK_Q, INTR_Q, PRD_Q, TO_Q, ADJ_STK_Q, ADJ_INTR_Q, ADJ_PRD_Q, ADJ_TO_Q, LY_STK_Q "
            "FROM V_ART_ALLOCATION "
            "WHERE DIVISION IN ('MENS','LADIES','KIDS')"
        ),
        "art_wk_str":         (
            "SELECT ATTRIBUTE1, ZONE, STORE_GRADE, MIN_WK_STR, MAX_WK_STR "
            "FROM REPORT.T_WEEK_STR"
        ),
        "art_peak_summer":    (
            "SELECT DEPARTMENT, ATTRIBUTE1 "
            "FROM REPORT.t_peak_summer_mc"
        ),
        "art_sl_tgt":         (
            "SELECT STORE_NAME, DEPARTMENT, DISPLAY_TYPE, ARTICLE_NAME, TGT_Q, TGT_V, SL_Q, SL_V, ACHV_PER "
            "FROM CK_A2166.v_sl_tgt_art"
        ),
        "art_last_4wk_sl":    (
            "SELECT STORE_NAME, DEPARTMENT, ARTICLE_NAME, DISPLAY_TYPE, WK1, WK2, WK3, MAX_SLQ "
            "FROM CK_A2166.V_LAST_4WK_SL_ST_ART"
        ),
        "art_v3_surge":       (
            "SELECT DEPARTMENT, DISPLAY_TYPE, STORE_NAME, V3_SURGE "
            "FROM REPORT.T_V3_SURGE"
        ),
        # view_version v2 (V_ART_REQ_APPS_2): achievement grid + winter surge.
        # Fetched LAST of the art_* raw tables — the compute step fires on the
        # final one, art_aw_surge.
        "art_achv_grid":      (
            "SELECT ATTRIBUTE1, STORE_TAG, STORE_GRADE, PBS_FILL_RATE_CAP, ACHIV_GRID_MIN, ACHIV_GRID_MAX "
            "FROM REPORT.T_ACHIV_GRID"
        ),
        "art_aw_surge":       (
            "SELECT STORE AS STORE_NAME, DEPARTMENT, PROJ_QTY_CONT AS PROJ_SURGE "
            "FROM REPORT.T_WINTER_SURGE_SHUBHAM"
        ),
        # ----- MRP_REQ rules-engine raw inputs (see "mrp_rules" below) -----
        # Only fetched when mrp_rules.enabled is True — replaces the direct
        # mrp_req view fetch above with a Python recomputation of
        # V_MRP_REQ_APPS. Only 3 raw tables — the simplest rules engine yet:
        # V_MRP_REQ_APPS has no peak-summer join (ATTRIBUTE1 is used exactly
        # as V_MRP_ALLOCATION returns it) and no V3_SURGE join at all, and its
        # own T_WK_STR CTE (MIN_WK_STR/MAX_WK_STR) is defined but never
        # actually joined anywhere downstream — genuinely dead, not fetched.
        "mrp_alloc_raw":      (
            "SELECT SHRTNAME, ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, DISPLAYTPE, ARTICLE_NAME, MRP, MC_LISTING, "
            "       PROJ_1, PROJ_2, PROJ_3, PROJ_4, PROJ_5, PROJ_6, MC_STR, PBS, "
            "       LM_SL_Q, MTD_SL_Q, ADJ_TTL_STK_Q, TTL_STK_Q, "
            "       STK_Q, INTR_Q, PRD_Q, TO_Q, ADJ_STK_Q, ADJ_INTR_Q, ADJ_PRD_Q, ADJ_TO_Q, LY_STK_Q "
            "FROM V_MRP_ALLOCATION "
            "WHERE DIVISION IN ('MENS','LADIES','KIDS')"
        ),
        "mrp_sl_tgt":         (
            "SELECT STORE_NAME, DEPARTMENT, ARTICLE_NAME, DISPLAY_TYPE, MRP, TGT_Q, TGT_V, SL_Q, SL_V "
            "FROM CK_A2166.V_SL_TGT_MRP"
        ),
        "mrp_last_4wk_sl":    (
            "SELECT STORE_NAME, DEPARTMENT, ARTICLE_NAME, MRP, DISPLAY_TYPE, WK1, WK2, WK3, WK4, MAX_SLQ "
            "FROM CK_A2166.V_LAST_4WK_SL_ST_MRP"
        ),
        # ----- SZ_REQ rules-engine raw inputs (see "sz_rules" below) -----
        # Only fetched when sz_rules.enabled is True — replaces the direct
        # size_req view fetch above with a Python recomputation of
        # V_SZ_REQ_APPS. Only 3 new raw tables — SZ_REQ's 4th real input is
        # article_req.csv, already sitting on disk from earlier in this same
        # Module 1 run (whichever path produced it: the Oracle view, or
        # ARTICLE_REQ's own rules engine if that's separately enabled) — SZ_REQ
        # is composed on top of it rather than re-deriving ARTICLE_REQ's logic.
        # No formula constants at all — every threshold in the real view is a
        # plain join/sum/ratio, so "sz_rules" has no tunable fields, unlike
        # every other rules engine here.
        "sz_alloc_summary":   (
            "SELECT A.STORE_NAME, I.ATTRIBUTE1, I.DIVISION, I.SECTION, I.DEPARTMENT, I.ARTICLE_NAME, "
            "       I.INVITEM_UDFSTRING06 AS DISPLAY_TYPE, I.CAT4, "
            "       SUM(A.STK_Q) AS STK_Q, SUM(A.ADJ_STK_Q) AS ADJ_STK_Q, "
            "       SUM(A.PACK_PEND_Q) AS PACK_PEND_Q, SUM(A.TO_Q) AS TO_Q, SUM(A.IN_TRANSIT_Q) AS IN_TRANSIT_Q, "
            "       SUM(A.ADJ_STK_Q + A.PACK_PEND_Q + A.TO_Q + A.IN_TRANSIT_Q) AS TOTAL_Q, "
            "       SUM(A.STK_Q + A.ADJ_PACK_PEND_Q + A.ADJ_TO_Q + A.ADJ_IN_TRANSIT_Q) AS TTL_Q, "
            "       SUM(A.MTD_SL_Q) AS MTD_SL_Q, SUM(A.LM_SL_Q) AS LM_SL_Q "
            "FROM MISRETAIL.T_ALLOCATION_FOR_ALL_DIVISION A "
            "JOIN ssrk.ITEM_MV I ON I.ICODE = A.BARCODE "
            "GROUP BY A.STORE_NAME, I.ATTRIBUTE1, I.DIVISION, I.SECTION, I.DEPARTMENT, I.ARTICLE_NAME, "
            "         I.INVITEM_UDFSTRING06, I.CAT4"
        ),
        # ST_SZ_MSTR, replicated verbatim (mechanical WHERE filter + CROSS
        # JOIN + LEFT JOIN, no per-row formula — no separate Python compute
        # step needed, same treatment as a2_st_stk_raw / mc2_store_mstr_raw).
        # This directly replaces the old "FROM CK_A2166.ST_SZ_MSTR" fetch —
        # sz_store_base is already gated behind sz_rules' existing toggle,
        # so no new toggle or wiring is needed for this one.
        "sz_store_base":      (
            "WITH ITEM_SELECT AS ("
            "  SELECT DISTINCT ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, ARTICLE_NAME, CAT4, "
            "         CASE WHEN TRIM(INVITEM_UDFSTRING06) = 'TABLE' THEN 'TABLE' ELSE 'NON_TABLE' END AS DISPLAY_TYPE "
            "  FROM ssrk.ITEM_MV "
            "  WHERE (SECTION IN ('M_LOWER','M_SHIRTS') OR DEPARTMENT IN ('LW_L_JEANS','LW_L_TROUSER')) "
            "  AND (INVITEM_UDFSTRING03 LIKE '%26%' OR INVITEM_UDFSTRING03 LIKE '%25%') "
            "  AND CAT4 IN ('24','26','28','30','32','34','36','38','40','42','44','46','XS','S','M','L','XL','XXL','2XL') "
            ") "
            ",STORE_ACTIVE AS ( "
            "  SELECT STORE_NAME, OPENING_DATE, STATE, STORE_STATUS, DISTRICT, AREA, STORE_GRADE "
            "  FROM MISRETAIL.T_STORE_OPENING_DATE WHERE STORE_STATUS IN ('ACTIVE','UPCOMING_STORE') "
            ") "
            ",MC_LIST AS ( "
            "  SELECT STORE_NAME, DEPARTMENT, MC_LISTING FROM MISRETAIL.T_STORE_MC_LISTING "
            ") "
            "SELECT DISTINCT I.ATTRIBUTE1, I.DIVISION, I.SECTION, I.DEPARTMENT, I.ARTICLE_NAME, I.DISPLAY_TYPE, I.CAT4, "
            "       S.STORE_NAME, S.OPENING_DATE, S.STATE, S.STORE_STATUS, S.DISTRICT, S.AREA, S.STORE_GRADE, M.MC_LISTING "
            "FROM ITEM_SELECT I "
            "CROSS JOIN STORE_ACTIVE S "
            "LEFT JOIN MC_LIST M ON M.STORE_NAME = S.STORE_NAME AND M.DEPARTMENT = I.DEPARTMENT"
        ),
        "sz_size_grid":       (
            # Size share now comes from V_SIZE_YTD_SIZE_CONTRI (YTD sales share), not T_SANTOSH_SIZE_GRID.
            "SELECT ARTICLE_NAME, INVITEM_UDFSTRING06 AS DISPLAY_TYPE, STORE_NAME, CAT4, DEPARTMENT, "
            "       SZ_YTD_CONTRI AS MC_CONTRIBUTION "
            "FROM CK_A2166.V_SIZE_YTD_SIZE_CONTRI"
        ),
        # ----- Base-view rules engines (see "alloc_rules" / "wh_stock_rules" / -----
        # "wk_sl_icode_rules" / "block_list_rules" below). These replicate the 4
        # leaf Oracle views that SPARKY_REQ's and BARCODE_REQ's OWN rules engines
        # still read directly today (V_ALLOCATION, V_WH_STOCK,
        # V_LAST_4WK_SL_ST_ICODE, V_STORE_ICODE_BLOCK_LIST) — the last remaining
        # Oracle-view dependencies once sparky_rules/barcode_rules are enabled.
        # Each is independently toggleable; when on, Module 1 fetches these raw
        # inputs instead and computes the equivalent of the view in Python, then
        # sparky_stock / barcode_stock_raw / barcode_alloc_raw /
        # barcode_last_wk_sl / barcode_sku_hold are DERIVED from that computed
        # result instead of a fresh Oracle SELECT against the view.
        "alloc_base_raw":     (
            "SELECT STORE_NAME, BARCODE, STK_Q, ADJ_STK_Q, ADJ_IN_TRANSIT_Q, ADJ_PACK_PEND_Q, ADJ_TO_Q, "
            "       IN_TRANSIT_Q, PACK_PEND_Q, TO_Q, LM_SL_Q, LM_SL_V, MTD_SL_Q, MTD_SL_V "
            "FROM MISRETAIL.T_ALLOCATION_FOR_ALL_DIVISION WHERE LOCATION='STORE'"
        ),
        "alloc_td_sto_raw":   (
            "SELECT ADMSITE_CODE_DES, BARCODE, PENDING_ON_ORIGINAL_QTY "
            "FROM MISRETAIL.CUBE$SALORD "
            "WHERE CUBE_CODE=25 AND ORDER_TYPE='Transfer Order' AND ADMSITE_CODE_SRC=123 "
            "AND TRUNC(SO_DATE)=TRUNC(SYSDATE)"
        ),
        "alloc_item_mv":      (
            "SELECT ICODE, ATTRIBUTE1, DIVISION, SECTION, INVITEM_UDFSTRING06, DEPARTMENT, ARTICLE_NAME, MRP, "
            "       INVITEM_UDFSTRING03, INVITEM_UDFNUM01, CAT1, CAT2, CAT3, CAT4, CAT5, CAT6, "
            "       DESC1, DESC2, DESC3, DESC4, DESC5, DESC6, LAST_IN_RATE "
            "FROM ssrk.ITEM_MV"
        ),
        "wh_stk_report_raw":  (
            "SELECT ICODE, STOCKPOINT, DIVISION, SECTION, DEPARTMENT, ARTICLE_NAME, ATTRIBUTE1, CAT2, SITECODE, "
            "       NVL(SUM(CASE WHEN STOCKPOINT IN ('01-REC-KHTWS','01-REC-FRKNGR') THEN STOCK_QTY END),0) AS GRC_Q, "
            "       NVL(SUM(CASE WHEN STOCKPOINT='02-MSA-KHTWS' THEN STOCK_QTY END),0) AS MSA_Q, "
            "       NVL(SUM(CASE WHEN STOCKPOINT IN ('03-ALLOCATED-KHTWS','03-ALLOCATED-FRKNGR') THEN STOCK_QTY END),0) AS ALLOC_Q, "
            "       NVL(SUM(CASE WHEN STOCKPOINT='WMS Stock point' THEN STOCK_QTY END),0) AS WMS_Q, "
            "       NVL(SUM(CASE WHEN STOCKPOINT NOT IN ('01-REC-FRKNGR','WMS Stock point','01-REC-KHTWS','02-MSA-KHTWS','03-ALLOCATED-KHTWS','03-ALLOCATED-FRKNGR','PACKAGE') THEN STOCK_QTY END),0) AS REST_DC_Q "
            "FROM MISRETAIL.T_STK_REPORT_DC_STOCK "
            "WHERE SITECODE IN (123,420) "
            "GROUP BY ICODE, STOCKPOINT, DIVISION, SECTION, DEPARTMENT, ARTICLE_NAME, ATTRIBUTE1, CAT2, SITECODE "
            "HAVING SUM(CASE WHEN STOCKPOINT <> 'PACKAGE' THEN STOCK_QTY END) > 0"
        ),
        "wh_item_mv":         (
            # CAT2 deliberately omitted — the real view's final SELECT always reads
            # A.CAT2 (from the stock table), never B.CAT2 (item master); including
            # it here would collide with stk_report_raw's own CAT2 on the join.
            "SELECT ICODE, INVITEM_UDFSTRING06, INVITEM_UDFNUM01, MRP, CAT1, CAT3, CAT4, CAT5, CAT6, "
            "       DESC1, DESC2, DESC3, DESC4, DESC5, DESC6, INVITEM_UDFSTRING03 "
            "FROM ssrk.ITEM_MV"
        ),
        "wk_sl_icode_sales_raw": (
            "SELECT BARCODE, SITECODE, BILLDATE, CUSTOM_SL_Q "
            "FROM MISRETAIL.T_CUSTOM_COGS "
            "WHERE BILLDATE >= TRUNC(SYSDATE) - 30"
        ),
        "wk_sl_icode_item_mv": (
            "SELECT ICODE, DIVISION, DEPARTMENT, ARTICLE_NAME, MRP, INVITEM_UDFSTRING06 "
            "FROM ssrk.ITEM_MV "
            "WHERE DIVISION IN ('MENS','LADIES','KIDS')"
        ),
        "block_list_raw":     (
            "SELECT K.SHRTNAME AS STORE, I.ICODE "
            "FROM MISRETAIL.T_DLT_STR S "
            "JOIN MISRETAIL.T_DLT_ICODE I ON S.STR_DLT_ID = I.ICODE_DLT_ID "
            "JOIN ADMSITE K ON S.STR_CODE = K.CODE "
            "JOIN MISRETAIL.T_DLT_BAR B ON S.STR_DLT_ID = B.DLT_ID "
            "WHERE S.STR_DLT_ID >= 22"
        ),
        # ----- ART chain-2 rules engine (see "art2_rules" below) -----
        # Replicates V_PROJ_ART / V_ST_STK_ART / ST_ART_MSTR (mechanical —
        # fetched as one faithful SQL query each, no separate Python compute)
        # plus V_PBS_ART / V_ART_ALLOCATION / V_SL_TGT_ART / V_LAST_4WK_SL_ST_ART
        # (real formulas — computed in Python). art_alloc_raw / art_sl_tgt /
        # art_last_4wk_sl derive from these instead of hitting Oracle views —
        # completing ARTICLE_REQ's self-containment (art_rules already removed
        # the article_req-view dependency; this removes ITS OWN raw-fetch
        # view dependencies).
        # V_PROJ_ART, replicated verbatim (mechanical GROUP BY + JOIN) — no
        # separate Python compute needed, same treatment as a2_st_stk_raw.
        "a2_proj_raw":        (
            "SELECT ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, INVITEM_UDFSTRING06, ARTICLE_NAME, A.STORE, "
            "       SUM(MONTH_1) PROJ_1, SUM(MONTH_1A) PROJ_2, SUM(MONTH_2) PROJ_3, "
            "       SUM(MONTH_2A) PROJ_4, SUM(MONTH_3) PROJ_5, SUM(MONTH_3A) PROJ_6 "
            "FROM MISRETAIL.T_ALLOCATION_LY_SL_Q_NEW A "
            "LEFT JOIN (SELECT ICODE, ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, INVITEM_UDFSTRING06, ARTICLE_NAME FROM ssrk.ITEM_MV) B "
            "ON A.BARCODE=B.ICODE "
            "GROUP BY ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, INVITEM_UDFSTRING06, ARTICLE_NAME, A.STORE"
        ),
        "a2_mc_str":          (
            "SELECT DISTINCT COALESCE(B.STORE_NAME, C.STORE_NAME) AS STORE_NAME, COALESCE(B.DEPT, C.DEPT) AS DEPT, COALESCE(B.TABLE_TYPE, C.TABLE_TYPE) AS TABLE_TYPE, NVL(C.NEW_BGT_STR, B.NEW_BGT_STR) AS NEW_BGT_STR FROM MISRETAIL.T_AUTO_MC_STR_DEPT B FULL OUTER JOIN MISRETAIL.T_AUTO_MC_STR_DEPT_GM C ON B.STORE_NAME = C.STORE_NAME AND B.DEPT = C.DEPT AND B.TABLE_TYPE = C.TABLE_TYPE"
        ),
        # V_ST_STK_ART, replicated verbatim (mechanical GROUP BY + JOIN) —
        # this whole dataset IS the view's output, no further Python needed
        # beyond the rename compute_allocation_combine() already does.
        "a2_st_stk_raw":      (
            "SELECT ATTRIBUTE1, DIVISION, SECTION, DISPLAY_TYPE, DEPARTMENT, ARTICLE_NAME, STORE_NAME, "
            "       SUM(LM_SL_Q) LM_SL_Q, SUM(MTD_SL_Q) MTD_SL_Q, SUM(ADJ_STK_Q) STK_Q, SUM(IN_TRANSIT_Q) INTR_Q, "
            "       SUM(PACK_PEND_Q) PRD_Q, SUM(TO_Q) TO_Q, SUM(STK_Q) ADJ_STK_Q, SUM(ADJ_IN_TRANSIT_Q) ADJ_INTR_Q, "
            "       SUM(ADJ_PACK_PEND_Q) ADJ_PRD_Q, SUM(ADJ_TO_Q) ADJ_TO_Q "
            "FROM (SELECT A.*, B.INVITEM_UDFSTRING06 DISPLAY_TYPE FROM MISRETAIL.T_ALLOCATION_FOR_ALL_DIVISION A "
            "      LEFT JOIN ssrk.ITEM_MV B ON A.BARCODE=B.ICODE) "
            "WHERE LOCATION='STORE' "
            "GROUP BY ATTRIBUTE1, DIVISION, SECTION, DISPLAY_TYPE, DEPARTMENT, ARTICLE_NAME, STORE_NAME"
        ),
        # ST_ART_MSTR, replicated verbatim (filtered base + a synthetic
        # 'CKSPL-WH-KHETAWAS' warehouse row cloned from store 'ALC').
        "a2_store_mstr_raw":  (
            "SELECT SHRTNAME, ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, ARTICLE_NAME, DISPLAYTPE "
            "FROM MISRETAIL.MV_STORE_ARTICLE_MASTER "
            "WHERE DIVISION NOT IN ('NON-TRADING','FIXED ASSETS','DND') AND DISPLAYTPE IN ('NON_TABLE','TABLE') "
            "AND SHRTNAME IN (SELECT STORE_NAME FROM MISRETAIL.T_STORE_OPENING_DATE WHERE STORE_STATUS IN ('ACTIVE','UPCOMING_STORE')) "
            "AND DEPARTMENT IN (SELECT DEPARTMENT FROM MISRETAIL.T_STORE_MC_STATUS WHERE MC_STATUS<>'INACTIVE') "
            "GROUP BY SHRTNAME, ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, ARTICLE_NAME, DISPLAYTPE "
            "UNION ALL "
            "SELECT 'CKSPL-WH-KHETAWAS' SHRTNAME, ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, ARTICLE_NAME, DISPLAYTPE FROM ("
            "  SELECT DISTINCT SHRTNAME, ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, ARTICLE_NAME, DISPLAYTPE "
            "  FROM MISRETAIL.MV_STORE_ARTICLE_MASTER "
            "  WHERE DIVISION NOT IN ('NON-TRADING','FIXED ASSETS','DND') AND DISPLAYTPE IN ('NON_TABLE','TABLE') "
            "  AND DEPARTMENT IN (SELECT DEPARTMENT FROM MISRETAIL.T_STORE_MC_STATUS WHERE MC_STATUS<>'INACTIVE') "
            "  AND SHRTNAME = 'ALC')"
        ),
        # T_TGT — this month-to-yesterday target sums, grouped in SQL (mechanical).
        "a2_tgt_raw":         (
            "SELECT STORE_NAME, DEPARTMENT, DISPLAY_TYPE, ARTICLE_NAME, SUM(TGT_Q) AS TGT_Q, SUM(TGT_V) AS TGT_V "
            "FROM REPORT.T_ALLOCATION_TGT_DATA "
            "WHERE TARGET_DT >= TRUNC(SYSDATE,'MM') AND TARGET_DT <= TRUNC(SYSDATE)-1 "
            "GROUP BY STORE_NAME, DISPLAY_TYPE, DEPARTMENT, ARTICLE_NAME"
        ),
        # T_SALE — this month-to-yesterday sales sums, grouped in SQL
        # (mechanical). NOTE: DISPLAY_TYPE here is V_SALE's raw
        # INVITEM_UDFSTRING06 passthrough (NOT normalized to TABLE/NON_TABLE
        # like ST_ART_MSTR's DISPLAYTPE) — replicated exactly as the real
        # view does, not "fixed".
        "a2_sale_raw":        (
            "SELECT D.STORE_NAME, B.DEPARTMENT, B.INVITEM_UDFSTRING06 AS DISPLAY_TYPE, B.ARTICLE_NAME, "
            "       SUM(A.CUSTOM_SL_Q) AS SL_Q, SUM(A.CUSTOM_SL_V) AS SL_V "
            "FROM MISRETAIL.T_CUSTOM_COGS A "
            "LEFT JOIN SSRK.ITEM_MV B ON A.BARCODE=B.ICODE "
            "LEFT JOIN MISRETAIL.T_STORE_OPENING_DATE D ON A.SITECODE=D.SITE_CODE "
            "WHERE A.BILLDATE >= TRUNC(SYSDATE,'MM') AND A.BILLDATE <= TRUNC(SYSDATE)-1 "
            "GROUP BY D.STORE_NAME, B.DEPARTMENT, B.INVITEM_UDFSTRING06, B.ARTICLE_NAME"
        ),
        "a2_last4wk_sales_raw": (
            "SELECT BARCODE, SITECODE, BILLDATE, CUSTOM_SL_Q FROM MISRETAIL.T_CUSTOM_COGS "
            "WHERE BILLDATE >= TRUNC(SYSDATE) - 30"
        ),
        "a2_last4wk_item_mv": (
            "SELECT ICODE, DEPARTMENT, ARTICLE_NAME, INVITEM_UDFSTRING06 FROM ssrk.ITEM_MV"
        ),
        # ----- MC chain-2 rules engine (see "mc2_rules" below) — same shape -----
        # as art2_rules (see comment there), for V_PROJ_MC / V_PBS_MC /
        # V_ST_STK_MC / ST_MC_MSTR / V_MC_ALLOCATION / V_SL_TGT_MC /
        # V_LAST_4WK_SL_ST_MC. No ARTICLE_NAME grain (department-level only).
        "mc2_proj_raw":       (
            "SELECT ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, INVITEM_UDFSTRING06, A.STORE, "
            "       SUM(MONTH_1) PROJ_1, SUM(MONTH_1A) PROJ_2, SUM(MONTH_2) PROJ_3, "
            "       SUM(MONTH_2A) PROJ_4, SUM(MONTH_3) PROJ_5, SUM(MONTH_3A) PROJ_6 "
            "FROM MISRETAIL.T_ALLOCATION_LY_SL_Q_NEW A "
            "LEFT JOIN (SELECT ICODE, ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, INVITEM_UDFSTRING06 FROM ssrk.ITEM_MV) B "
            "ON A.BARCODE=B.ICODE "
            "GROUP BY ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, INVITEM_UDFSTRING06, A.STORE"
        ),
        "mc2_mc_str":         (
            "SELECT DISTINCT COALESCE(B.STORE_NAME, C.STORE_NAME) AS STORE_NAME, COALESCE(B.DEPT, C.DEPT) AS DEPT, COALESCE(B.TABLE_TYPE, C.TABLE_TYPE) AS TABLE_TYPE, NVL(C.NEW_BGT_STR, B.NEW_BGT_STR) AS NEW_BGT_STR FROM MISRETAIL.T_AUTO_MC_STR_DEPT B FULL OUTER JOIN MISRETAIL.T_AUTO_MC_STR_DEPT_GM C ON B.STORE_NAME = C.STORE_NAME AND B.DEPT = C.DEPT AND B.TABLE_TYPE = C.TABLE_TYPE"
        ),
        "mc2_st_stk_raw":     (
            "SELECT DISPLAY_TYPE, DEPARTMENT, STORE_NAME, "
            "       SUM(LM_SL_Q) LM_SL_Q, SUM(MTD_SL_Q) MTD_SL_Q, SUM(ADJ_STK_Q) STK_Q, SUM(IN_TRANSIT_Q) INTR_Q, "
            "       SUM(PACK_PEND_Q) PRD_Q, SUM(TO_Q) TO_Q, SUM(STK_Q) ADJ_STK_Q, SUM(ADJ_IN_TRANSIT_Q) ADJ_INTR_Q, "
            "       SUM(ADJ_PACK_PEND_Q) ADJ_PRD_Q, SUM(ADJ_TO_Q) ADJ_TO_Q "
            "FROM (SELECT A.*, B.INVITEM_UDFSTRING06 DISPLAY_TYPE FROM MISRETAIL.T_ALLOCATION_FOR_ALL_DIVISION A "
            "      LEFT JOIN ssrk.ITEM_MV B ON A.BARCODE=B.ICODE) "
            "WHERE LOCATION='STORE' "
            "GROUP BY DISPLAY_TYPE, DEPARTMENT, STORE_NAME"
        ),
        # ST_MC_MSTR, replicated verbatim — DISPLAYTPE is normalized to
        # TABLE/NON_TABLE here (unlike ST_ART_MSTR, which passes it through
        # unnormalized) and the active-store filter includes the warehouse
        # code directly (OR SHRTNAME='CKSPL-WH-KHETAWAS') rather than a
        # separate UNION ALL branch reusing a differently-filtered subquery —
        # both genuine, faithfully-replicated differences from ST_ART_MSTR.
        "mc2_store_mstr_raw": (
            "SELECT DISTINCT SHRTNAME, ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, "
            "       CASE WHEN DISPLAYTPE='TABLE' THEN 'TABLE' ELSE 'NON_TABLE' END AS DISPLAYTPE "
            "FROM MISRETAIL.MV_STORE_ARTICLE_MASTER "
            "WHERE DIVISION NOT IN ('NON-TRADING','FIXED ASSETS','DND') "
            "AND (SHRTNAME IN (SELECT DISTINCT STORE_NAME FROM MISRETAIL.T_STORE_OPENING_DATE WHERE STORE_STATUS IN ('ACTIVE','UPCOMING_STORE')) OR SHRTNAME = 'CKSPL-WH-KHETAWAS') "
            "AND DEPARTMENT IN (SELECT DISTINCT DEPARTMENT FROM MISRETAIL.T_STORE_MC_STATUS WHERE MC_STATUS<>'INACTIVE') "
            "UNION ALL "
            "SELECT 'CKSPL-WH-KHETAWAS' SHRTNAME, ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, "
            "       CASE WHEN DISPLAYTPE='TABLE' THEN 'TABLE' ELSE 'NON_TABLE' END AS DISPLAYTPE FROM ("
            "  SELECT DISTINCT SHRTNAME, ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, DISPLAYTPE "
            "  FROM MISRETAIL.MV_STORE_ARTICLE_MASTER "
            "  WHERE DIVISION NOT IN ('NON-TRADING','FIXED ASSETS','DND') "
            "  AND DEPARTMENT IN (SELECT DEPARTMENT FROM MISRETAIL.T_STORE_MC_STATUS WHERE MC_STATUS<>'INACTIVE') "
            "  AND SHRTNAME = 'ALC')"
        ),
        "mc2_tgt_raw":        (
            "SELECT STORE_NAME, DEPARTMENT, DISPLAY_TYPE, SUM(TGT_Q) AS TGT_Q, SUM(TGT_V) AS TGT_V "
            "FROM REPORT.T_ALLOCATION_TGT_DATA "
            "WHERE TARGET_DT >= TRUNC(SYSDATE,'MM') AND TARGET_DT <= TRUNC(SYSDATE)-1 "
            "GROUP BY STORE_NAME, DISPLAY_TYPE, DEPARTMENT"
        ),
        "mc2_sale_raw":       (
            "SELECT D.STORE_NAME, B.DEPARTMENT, B.INVITEM_UDFSTRING06 AS DISPLAY_TYPE, "
            "       SUM(A.CUSTOM_SL_Q) AS SL_Q, SUM(A.CUSTOM_SL_V) AS SL_V "
            "FROM MISRETAIL.T_CUSTOM_COGS A "
            "LEFT JOIN SSRK.ITEM_MV B ON A.BARCODE=B.ICODE "
            "LEFT JOIN MISRETAIL.T_STORE_OPENING_DATE D ON A.SITECODE=D.SITE_CODE "
            "WHERE A.BILLDATE >= TRUNC(SYSDATE,'MM') AND A.BILLDATE <= TRUNC(SYSDATE)-1 "
            "GROUP BY D.STORE_NAME, B.DEPARTMENT, B.INVITEM_UDFSTRING06"
        ),
        "mc2_last4wk_sales_raw": (
            "SELECT BARCODE, SITECODE, BILLDATE, CUSTOM_SL_Q FROM MISRETAIL.T_CUSTOM_COGS "
            "WHERE BILLDATE >= TRUNC(SYSDATE) - 30"
        ),
        "mc2_last4wk_item_mv": (
            "SELECT ICODE, DEPARTMENT, INVITEM_UDFSTRING06 FROM ssrk.ITEM_MV"
        ),
        # ----- MRP chain-2 rules engine (see "mrp2_rules" below) — same shape -----
        # as art2_rules/mc2_rules, for V_PROJ_MRP / V_PBS_MRP / V_ST_STK_MRP /
        # ST_MRP_MSTR / V_MRP_ALLOCATION / V_SL_TGT_MRP / V_LAST_4WK_SL_ST_MRP.
        # Two real quirks, faithfully replicated (see steps.py comments):
        # V_ST_STK_MRP has NO "WHERE LOCATION='STORE'" filter (unlike ART/MC —
        # every location is included, not just stores), and ST_MRP_MSTR's own
        # UNION ALL warehouse-row branch has a genuine column-order bug in the
        # production view (its SELECT list doesn't match the first branch's
        # column order) — see mrp2_store_mstr_raw below.
        "mrp2_proj_raw":      (
            "SELECT ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, INVITEM_UDFSTRING06, ARTICLE_NAME, MRP, A.STORE, "
            "       SUM(MONTH_1) PROJ_1, SUM(MONTH_1A) PROJ_2, SUM(MONTH_2) PROJ_3, "
            "       SUM(MONTH_2A) PROJ_4, SUM(MONTH_3) PROJ_5, SUM(MONTH_3A) PROJ_6 "
            "FROM MISRETAIL.T_ALLOCATION_LY_SL_Q_NEW A "
            "LEFT JOIN (SELECT ICODE, ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, INVITEM_UDFSTRING06, ARTICLE_NAME, MRP FROM ssrk.ITEM_MV) B "
            "ON A.BARCODE=B.ICODE "
            "GROUP BY ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, INVITEM_UDFSTRING06, ARTICLE_NAME, MRP, A.STORE"
        ),
        "mrp2_mc_str":        (
            "SELECT DISTINCT STORE_NAME, DEPT, TABLE_TYPE, NEW_BGT_STR FROM MISRETAIL.T_AUTO_MC_STR_DEPT"
        ),
        # V_ST_STK_MRP, replicated verbatim — NO WHERE LOCATION='STORE' filter
        # here (the real view's own FROM subquery has no WHERE at all).
        "mrp2_st_stk_raw":    (
            "SELECT ATTRIBUTE1, DIVISION, SECTION, DISPLAY_TYPE, DEPARTMENT, ARTICLE_NAME, MRP, STORE_NAME, "
            "       SUM(LM_SL_Q) LM_SL_Q, SUM(MTD_SL_Q) MTD_SL_Q, SUM(ADJ_STK_Q) STK_Q, SUM(IN_TRANSIT_Q) INTR_Q, "
            "       SUM(PACK_PEND_Q) PRD_Q, SUM(TO_Q) TO_Q, SUM(STK_Q) ADJ_STK_Q, SUM(ADJ_IN_TRANSIT_Q) ADJ_INTR_Q, "
            "       SUM(ADJ_PACK_PEND_Q) ADJ_PRD_Q, SUM(ADJ_TO_Q) ADJ_TO_Q "
            "FROM (SELECT A.*, B.INVITEM_UDFSTRING06 DISPLAY_TYPE FROM MISRETAIL.T_ALLOCATION_FOR_ALL_DIVISION A "
            "      LEFT JOIN ssrk.ITEM_MV B ON A.BARCODE=B.ICODE) "
            "GROUP BY ATTRIBUTE1, DIVISION, SECTION, DISPLAY_TYPE, DEPARTMENT, ARTICLE_NAME, MRP, STORE_NAME"
        ),
        # ST_MRP_MSTR — the base branch is verbatim. The UNION ALL warehouse-
        # row branch is written here with explicit AS-aliases that replicate
        # the REAL view's positional-UNION-ALL bug: its raw SELECT list reads
        # "SHRTNAME,ATTRIBUTE1,DIVISION,SECTION,DEPARTMENT,ARTICLE_NAME,RSP,DISPLAYTPE"
        # but the FIRST branch's column order is
        # "SHRTNAME,DIVISION,SECTION,DEPARTMENT,ARTICLE_NAME,DISPLAYTPE,RSP,ATTRIBUTE1"
        # — Oracle's UNION ALL binds by POSITION, not name, so for every
        # 'CKSPL-WH-KHETAWAS' row the production view's DIVISION column
        # actually holds ATTRIBUTE1's value, SECTION holds DIVISION's,
        # DEPARTMENT holds SECTION's, ARTICLE_NAME holds DEPARTMENT's, and
        # DISPLAYTPE holds ARTICLE_NAME's (only RSP/MRP and SHRTNAME land
        # correctly). Faithfully replicated below, not "fixed".
        "mrp2_store_mstr_raw": (
            "SELECT SHRTNAME, DIVISION, SECTION, DEPARTMENT, ARTICLE_NAME, DISPLAYTPE, RSP AS MRP, ATTRIBUTE1 "
            "FROM MISRETAIL.mv_store_article_master "
            "WHERE DIVISION NOT IN ('NON-TRADING','FIXED ASSETS','DND') AND DISPLAYTPE IN ('NON_TABLE','TABLE') "
            "AND SHRTNAME IN (SELECT STORE_NAME FROM MISRETAIL.T_STORE_OPENING_DATE WHERE STORE_STATUS IN ('ACTIVE','UPCOMING_STORE')) "
            "AND DEPARTMENT IN (SELECT DEPARTMENT FROM MISRETAIL.T_STORE_MC_STATUS WHERE MC_STATUS<>'INACTIVE') "
            "UNION ALL "
            "SELECT 'CKSPL-WH-KHETAWAS' AS SHRTNAME, ATTRIBUTE1 AS DIVISION, DIVISION AS SECTION, SECTION AS DEPARTMENT, "
            "       DEPARTMENT AS ARTICLE_NAME, ARTICLE_NAME AS DISPLAYTPE, RSP AS MRP, DISPLAYTPE AS ATTRIBUTE1 FROM ("
            "  SELECT DISTINCT SHRTNAME, ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, ARTICLE_NAME, RSP, DISPLAYTPE "
            "  FROM MISRETAIL.MV_STORE_ARTICLE_MASTER "
            "  WHERE DIVISION NOT IN ('NON-TRADING','FIXED ASSETS','DND') AND DISPLAYTPE IN ('NON_TABLE','TABLE') "
            "  AND DEPARTMENT IN (SELECT DEPARTMENT FROM MISRETAIL.T_STORE_MC_STATUS WHERE MC_STATUS<>'INACTIVE') "
            "  AND SHRTNAME = 'ALC')"
        ),
        "mrp2_tgt_raw":       (
            "SELECT STORE_NAME, DEPARTMENT, DISPLAY_TYPE, ARTICLE_NAME, TO_NUMBER(TRIM(MRP)) AS MRP, "
            "       SUM(TGT_Q) AS TGT_Q, SUM(TGT_V) AS TGT_V "
            "FROM REPORT.T_ALLOCATION_TGT_DATA "
            "WHERE TARGET_DT >= TRUNC(SYSDATE,'MM') AND TARGET_DT <= TRUNC(SYSDATE)-1 "
            "AND REGEXP_LIKE(TRIM(MRP), '^[0-9]+(\\.[0-9]+)?$') "
            "GROUP BY STORE_NAME, DISPLAY_TYPE, DEPARTMENT, ARTICLE_NAME, TO_NUMBER(TRIM(MRP))"
        ),
        "mrp2_sale_raw":      (
            "SELECT D.STORE_NAME, B.DEPARTMENT, B.INVITEM_UDFSTRING06 AS DISPLAY_TYPE, B.ARTICLE_NAME, "
            "       TO_NUMBER(TRIM(B.MRP)) AS MRP, SUM(A.CUSTOM_SL_Q) AS SL_Q, SUM(A.CUSTOM_SL_V) AS SL_V "
            "FROM MISRETAIL.T_CUSTOM_COGS A "
            "LEFT JOIN SSRK.ITEM_MV B ON A.BARCODE=B.ICODE "
            "LEFT JOIN MISRETAIL.T_STORE_OPENING_DATE D ON A.SITECODE=D.SITE_CODE "
            "WHERE A.BILLDATE >= TRUNC(SYSDATE,'MM') AND A.BILLDATE <= TRUNC(SYSDATE)-1 "
            "AND REGEXP_LIKE(TRIM(B.MRP), '^[0-9]+(\\.[0-9]+)?$') "
            "GROUP BY D.STORE_NAME, B.DEPARTMENT, B.INVITEM_UDFSTRING06, B.ARTICLE_NAME, TO_NUMBER(TRIM(B.MRP))"
        ),
        "mrp2_last4wk_sales_raw": (
            "SELECT BARCODE, SITECODE, BILLDATE, CUSTOM_SL_Q FROM MISRETAIL.T_CUSTOM_COGS "
            "WHERE BILLDATE >= TRUNC(SYSDATE) - 30"
        ),
        "mrp2_last4wk_item_mv": (
            "SELECT ICODE, DEPARTMENT, ARTICLE_NAME, MRP, INVITEM_UDFSTRING06 FROM ssrk.ITEM_MV"
        ),
        # ----- V_ALLOCATION_LEVEL rules engine (see "alloc_level_rules" below) -----
        # Feeds OPTION_REQ's own option_alloc_level raw fetch. The real view
        # computes a lot more than this — SZ_GRP (a ~90-entry size lookup,
        # dead even within the view itself: never selected past T_ITEM_1),
        # CONCEPT / CONCEPT_NEW (also dead — dropped by T_ITEM's own column
        # list), and SIZE_GROUP / MRP_SZ_GP_KEY (computed but unused by
        # option_alloc_level's query, which only ever selected ICODE,
        # ATTRIBUTE1, DIVISION, SECTION, DISPLAY_TYPE, DEPARTMENT, MRP,
        # SEASON, OPTION_LEVEL, ALLOCATION_OPTION) — none of that is
        # replicated. What IS genuinely needed: the item columns that feed
        # the 25-branch ALLOCATION_OPTION CASE (ARTICLE_NAME, CAT2, CAT4,
        # CAT6, DESC1, DESC2, DESC3, TABLE_NO) even though most of those
        # never appear in the final output themselves.
        "alloc_level_item_raw": (
            "SELECT ICODE, ATTRIBUTE1, DIVISION, SECTION, DEPARTMENT, ARTICLE_NAME, MRP, "
            "       INVITEM_UDFSTRING06, INVITEM_UDFSTRING03, INVITEM_UDFNUM01, "
            "       CAT2, CAT4, CAT6, DESC1, DESC2, DESC3 "
            "FROM ssrk.ITEM_MV WHERE DIVISION IN ('LADIES','MENS','KIDS')"
        ),
        "alloc_level_tgt_raw": (
            "SELECT DEPARTMENT, DISPLAY_TYPE, OPTION_LEVEL FROM REPORT.T_ALLOCATION_LEVEL WHERE START_DATE <= TRUNC(SYSDATE) AND END_DATE >= TRUNC(SYSDATE)"
        ),
    },
    # ----------------- CSV filenames -----------------
    "csv_files": {
        "grc":                "grc_data.csv",
        # Same 2 columns (BARCODE, GRC_Q) as "grc" — the sample export already
        # matches grc2_raw's shape, so it's reused rather than duplicated.
        "grc2_raw":           "grc_data.csv",
        "store_master":       "store_master.csv",
        "item_master":        "item_master.csv",
        "cat6_filter":        "cat6_filter.csv",
        "cat6_rule_base":     "cat6_rule_base.csv",
        "mc_listing_filter":  "mc_listing_filter.csv",
        "block_filter":       "store_item_block_filter.csv",
        "clr_concept_filter": "clr_concept_filter.csv",
        "lifecycle":          "lifecycle.csv",
        "article_grid":       "article_grid.csv",
        "barcode_req":        "barcode_req.csv",
        "mc_req":             "mc_req.csv",
        "article_req":        "article_req.csv",
        "mrp_req":            "mrp_req.csv",
        "option_req":         "option_req.csv",
        "sparky_req":         "sparky_req.csv",
        "size_req":           "size_req.csv",
        "table_req":          "table_req.csv",
        "sparky_sales_raw":   "sparky_sales_raw.csv",
        "sparky_stock":       "sparky_stock.csv",
        "sparky_item_mv":     "sparky_item_mv.csv",
        "sparky_item_base":   "sparky_item_base.csv",
        "sparky_ytd":         "sparky_ytd.csv",
        "sparky_stock_v2":    "sparky_stock_v2.csv",
        "barcode_stock_raw":  "barcode_stock_raw.csv",
        "barcode_alloc_raw":  "barcode_alloc_raw.csv",
        "barcode_last_wk_sl": "barcode_last_wk_sl.csv",
        "barcode_sku_hold":   "barcode_sku_hold.csv",
        "barcode_big_size":   "barcode_big_size.csv",
        "mc_alloc_raw":       "mc_alloc_raw.csv",
        "mc_wk_str":          "mc_wk_str.csv",
        "mc_peak_summer":     "mc_peak_summer.csv",
        "mc_sl_tgt":          "mc_sl_tgt.csv",
        "mc_last_4wk_sl":     "mc_last_4wk_sl.csv",
        "mc_mdq":             "mc_mdq.csv",
        "mc_v3_surge":        "mc_v3_surge.csv",
        "mc_achv_grid":       "mc_achv_grid.csv",
        "mc_aw_surge":        "mc_aw_surge.csv",
        "mc_ros":             "mc_ros.csv",
        "option_alloc_level": "option_alloc_level.csv",
        "option_ppo_raw":     "option_ppo_raw.csv",
        "option_grc_raw":     "option_grc_raw.csv",
        "option_item_mv":     "option_item_mv.csv",
        "option_mc_str":      "option_mc_str.csv",
        "option_ly_sales":    "option_ly_sales.csv",
        "option_alloc_all":   "option_alloc_all.csv",
        "art_alloc_raw":      "art_alloc_raw.csv",
        "art_wk_str":         "art_wk_str.csv",
        "art_peak_summer":    "art_peak_summer.csv",
        "art_sl_tgt":         "art_sl_tgt.csv",
        "art_last_4wk_sl":    "art_last_4wk_sl.csv",
        "art_v3_surge":       "art_v3_surge.csv",
        "art_achv_grid":      "art_achv_grid.csv",
        "art_aw_surge":       "art_aw_surge.csv",
        "mrp_alloc_raw":      "mrp_alloc_raw.csv",
        "mrp_sl_tgt":         "mrp_sl_tgt.csv",
        "mrp_last_4wk_sl":    "mrp_last_4wk_sl.csv",
        "sz_alloc_summary":   "sz_alloc_summary.csv",
        "sz_store_base":      "sz_store_base.csv",
        "sz_size_grid":       "sz_size_grid.csv",
        "alloc_base_raw":     "alloc_base_raw.csv",
        "alloc_td_sto_raw":   "alloc_td_sto_raw.csv",
        "alloc_item_mv":      "alloc_item_mv.csv",
        "wh_stk_report_raw":  "wh_stk_report_raw.csv",
        "wh_item_mv":         "wh_item_mv.csv",
        "wk_sl_icode_sales_raw": "wk_sl_icode_sales_raw.csv",
        "wk_sl_icode_item_mv":   "wk_sl_icode_item_mv.csv",
        "block_list_raw":     "block_list_raw.csv",
        "a2_proj_raw":          "a2_proj_raw.csv",
        "a2_mc_str":            "a2_mc_str.csv",
        "a2_st_stk_raw":        "a2_st_stk_raw.csv",
        "a2_store_mstr_raw":    "a2_store_mstr_raw.csv",
        "a2_tgt_raw":           "a2_tgt_raw.csv",
        "a2_sale_raw":          "a2_sale_raw.csv",
        "a2_last4wk_sales_raw": "a2_last4wk_sales_raw.csv",
        "a2_last4wk_item_mv":   "a2_last4wk_item_mv.csv",
        "mc2_proj_raw":         "mc2_proj_raw.csv",
        "mc2_mc_str":           "mc2_mc_str.csv",
        "mc2_st_stk_raw":       "mc2_st_stk_raw.csv",
        "mc2_store_mstr_raw":   "mc2_store_mstr_raw.csv",
        "mc2_tgt_raw":          "mc2_tgt_raw.csv",
        "mc2_sale_raw":         "mc2_sale_raw.csv",
        "mc2_last4wk_sales_raw":"mc2_last4wk_sales_raw.csv",
        "mc2_last4wk_item_mv":  "mc2_last4wk_item_mv.csv",
        "mrp2_proj_raw":        "mrp2_proj_raw.csv",
        "mrp2_mc_str":          "mrp2_mc_str.csv",
        "mrp2_st_stk_raw":      "mrp2_st_stk_raw.csv",
        "mrp2_store_mstr_raw":  "mrp2_store_mstr_raw.csv",
        "mrp2_tgt_raw":         "mrp2_tgt_raw.csv",
        "mrp2_sale_raw":        "mrp2_sale_raw.csv",
        "mrp2_last4wk_sales_raw":"mrp2_last4wk_sales_raw.csv",
        "mrp2_last4wk_item_mv": "mrp2_last4wk_item_mv.csv",
        "alloc_level_item_raw": "alloc_level_item_raw.csv",
        "alloc_level_tgt_raw":  "alloc_level_tgt_raw.csv",
    },
    # ----------------- Per-dataset source override -----------------
    # "inherit" = follow the top-bar radio (csv/db).
    # "db"      = always fetch this dataset from Oracle.
    # "csv"     = always read this dataset from the local CSV.
    "source_mode": {
        "grc":                "inherit",
        "grc2_raw":           "inherit",
        "store_master":       "inherit",
        "item_master":        "inherit",
        "cat6_filter":        "inherit",
        "cat6_rule_base":     "inherit",
        "mc_listing_filter":  "inherit",
        "block_filter":       "inherit",
        "clr_concept_filter": "inherit",
        "lifecycle":          "inherit",
        "article_grid":       "inherit",
        "barcode_req":        "inherit",
        "mc_req":             "inherit",
        "article_req":        "inherit",
        "mrp_req":            "inherit",
        "option_req":         "inherit",
        "sparky_req":         "inherit",
        "size_req":           "inherit",
        # Pinned to csv — no Oracle view exists for table_req yet, so
        # "inherit" would break Module 1 whenever Oracle DB mode is chosen.
        "table_req":          "csv",
        "sparky_sales_raw":   "inherit",
        "sparky_stock":       "inherit",
        "sparky_item_mv":     "inherit",
        "sparky_item_base":   "inherit",
        "sparky_ytd":         "inherit",
        "sparky_stock_v2":    "inherit",
        "barcode_stock_raw":  "inherit",
        "barcode_alloc_raw":  "inherit",
        "barcode_last_wk_sl": "inherit",
        "barcode_sku_hold":   "inherit",
        "barcode_big_size":   "inherit",
        "mc_alloc_raw":       "inherit",
        "mc_wk_str":          "inherit",
        "mc_peak_summer":     "inherit",
        "mc_sl_tgt":          "inherit",
        "mc_last_4wk_sl":     "inherit",
        "mc_mdq":             "inherit",
        "mc_v3_surge":        "inherit",
        "mc_achv_grid":       "inherit",
        "mc_aw_surge":        "inherit",
        "mc_ros":             "inherit",
        "option_alloc_level": "inherit",
        "option_ppo_raw":     "inherit",
        "option_grc_raw":     "inherit",
        "option_item_mv":     "inherit",
        "option_mc_str":      "inherit",
        "option_ly_sales":    "inherit",
        "option_alloc_all":   "inherit",
        "art_alloc_raw":      "inherit",
        "art_wk_str":         "inherit",
        "art_peak_summer":    "inherit",
        "art_sl_tgt":         "inherit",
        "art_last_4wk_sl":    "inherit",
        "art_v3_surge":       "inherit",
        "art_achv_grid":      "inherit",
        "art_aw_surge":       "inherit",
        "mrp_alloc_raw":      "inherit",
        "mrp_sl_tgt":         "inherit",
        "mrp_last_4wk_sl":    "inherit",
        "sz_alloc_summary":   "inherit",
        "sz_store_base":      "inherit",
        "sz_size_grid":       "inherit",
        "alloc_base_raw":     "inherit",
        "alloc_td_sto_raw":   "inherit",
        "alloc_item_mv":      "inherit",
        "wh_stk_report_raw":  "inherit",
        "wh_item_mv":         "inherit",
        "wk_sl_icode_sales_raw": "inherit",
        "wk_sl_icode_item_mv":   "inherit",
        "block_list_raw":     "inherit",
        "a2_proj_raw":          "inherit",
        "a2_mc_str":            "inherit",
        "a2_st_stk_raw":        "inherit",
        "a2_store_mstr_raw":    "inherit",
        "a2_tgt_raw":           "inherit",
        "a2_sale_raw":          "inherit",
        "a2_last4wk_sales_raw": "inherit",
        "a2_last4wk_item_mv":   "inherit",
        "mc2_proj_raw":         "inherit",
        "mc2_mc_str":           "inherit",
        "mc2_st_stk_raw":       "inherit",
        "mc2_store_mstr_raw":   "inherit",
        "mc2_tgt_raw":          "inherit",
        "mc2_sale_raw":         "inherit",
        "mc2_last4wk_sales_raw":"inherit",
        "mc2_last4wk_item_mv":  "inherit",
        "mrp2_proj_raw":        "inherit",
        "mrp2_mc_str":          "inherit",
        "mrp2_st_stk_raw":      "inherit",
        "mrp2_store_mstr_raw":  "inherit",
        "mrp2_tgt_raw":         "inherit",
        "mrp2_sale_raw":        "inherit",
        "mrp2_last4wk_sales_raw":"inherit",
        "mrp2_last4wk_item_mv": "inherit",
        "alloc_level_item_raw": "inherit",
        "alloc_level_tgt_raw":  "inherit",
    },
    # ----------------- Module 3 system filters -----------------
    "filters": {
        "cat6": {
            "label": "CAT6 filter",
            "enabled": True,
            "out_col": "CAT6_LIST",
            "match": [
                {"grid_col": "CAT6", "ref_col": "CAT6"},
                {"grid_col": "STORE_NAME", "ref_col": "STORE_NAME"},
            ],
            "value_col": "CAT6_LIST",
            "pass_values": ["Y"],
            "default_value": "N",
        },
        "mc_listing": {
            "label": "MC listing filter",
            "enabled": True,
            "out_col": "MC_LISTING",
            "match": [
                {"grid_col": "STORE_NAME", "ref_col": "STORE_NAME"},
                {"grid_col": "DEPARTMENT", "ref_col": "DEPARTMENT"},
            ],
            "value_col": "MC_LISTING",
            "pass_values": ["Y"],
            "default_value": "N",
        },
        "clr_concept": {
            "label": "CLR concept filter",
            "enabled": True,
            "out_col": "CLR_LIST_TAG",
            "match": [
                {"grid_col": "STORE_NAME", "ref_col": "STORE"},
                {"grid_col": "DEPARTMENT", "ref_col": "DEPARTMENT"},
                {"grid_col": "DISPLAY_TYPE", "ref_col": "DISPLAY_TYPE"},
                {"grid_col": "ARTICLE_NAME", "ref_col": "ARTICLE_NAME"},
                {"grid_col": "MRP", "ref_col": "MRP"},
                {"grid_col": "CONCEPT_NEW", "ref_col": "CONCEPT_NEW"},
            ],
            "value_col": "LIST_TAG",
            "pass_values": ["YES"],
            "default_value": "NO",
        },
        "block": {
            "label": "Store-item block filter",
            "enabled": True,
        },
    },
    # ----------------- Module 2 enrichments -----------------
    "enrichments": {
        "lifecycle": {
            "label": "Lifecycle enrichment",
            "enabled": True,
            "match": [
                {"grid_col": "DEPARTMENT",   "ref_col": "DEPARTMENT"},
                {"grid_col": "DISPLAY_TYPE", "ref_col": "DISPLAY_TYPE"},
            ],
            "add_cols": ["PERIOD", "OPTION_LEVEL", "LIFE_CYCLE"],
            "defaults": {
                "PERIOD":       "LEVEL_11",
                "OPTION_LEVEL": "DISPLAY_TYPE,MC,MRP",
                "LIFE_CYCLE":   "MC - MRP",
            },
        },
        "article_grid": {
            "label": "Article grid enrichment",
            "enabled": True,
            "match": [
                {"grid_col": "DEPARTMENT",   "ref_col": "DEPARTMENT"},
                {"grid_col": "ARTICLE_NAME", "ref_col": "ARTICLE_NAME"},
                {"grid_col": "DISPLAY_TYPE", "ref_col": "DISPLAY_TYPE"},
                {"grid_col": "STORE_GRADE",  "ref_col": "GRADE"},
            ],
            "add_cols": ["MIN_VALUE", "MAX_VALUE"],
        },
        # NOTE — OPTION_LEVEL has two possible sources and this is deliberate:
        #   * lifecycle (T_ALLOCATION_LEVEL), per DEPARTMENT × DISPLAY_TYPE  <- WE USE THIS
        #   * item_master, per item (it also carries a precomputed ALLOCATION_OPTION)
        # They disagree on most dept/display-type combos; lifecycle is the newer
        # override and is the intended source of truth for allocation.
        # Oracle's v_option_req_apps still builds ALLOCATION_OPTION from
        # item_master, so the Module 5 OPTION_REQ join will match only a small
        # fraction of rows until that view is updated to use lifecycle too.
        # This is expected — do not "fix" it by switching back to item_master
        # without confirming the business intent first.
        "allocation_option": {
            "label": "Compute ALLOCATION_OPTION",
            "enabled": True,
            "source_col": "OPTION_LEVEL",
            "out_col":    "ALLOCATION_OPTION",
            "separator":  " | ",
            # Alias tokens found in OPTION_LEVEL → actual grid column to read.
            "aliases": {"MC": "DEPARTMENT"},
        },
    },
    # ----------------- Module 5 requirement joins -----------------
    "requirements": {
        "barcode_req": {
            "label":   "BAR_REQ  (barcode + store)",
            "enabled": True,
            "out_col": "BAR_REQ",
            "req_col": "REQ",
            "match":   [
                {"grid_col": "BARCODE",    "ref_col": "ICODE"},
                {"grid_col": "STORE_NAME", "ref_col": "STORE_NAME"},
            ],
        },
        "mc_req": {
            "label":      "MC_REQ  (display type, dept, store)",
            "enabled":    True,
            "out_col":    "MC_REQ",
            "req_col":    "REQ",
            # FILL_RATE is also carried in from the same join — it is already
            # present on v_mc_req_apps_2 / mc_req.csv alongside REQ.
            "extra_cols": ["FILL_RATE"],
            "match":   [
                {"grid_col": "DISPLAY_TYPE", "ref_col": "DISPLAY_TYPE"},
                {"grid_col": "DEPARTMENT",   "ref_col": "DEPARTMENT"},
                {"grid_col": "STORE_NAME",   "ref_col": "STORE_NAME"},
            ],
        },
        "article_req": {
            "label":   "ARTICLE_REQ  (display type, dept, store, article)",
            "enabled": True,
            "out_col": "ARTICLE_REQ",
            "req_col": "REQ",
            "match":   [
                {"grid_col": "DISPLAY_TYPE", "ref_col": "DISPLAY_TYPE"},
                {"grid_col": "DEPARTMENT",   "ref_col": "DEPARTMENT"},
                {"grid_col": "STORE_NAME",   "ref_col": "STORE_NAME"},
                {"grid_col": "ARTICLE_NAME", "ref_col": "ARTICLE_NAME"},
            ],
        },
        "mrp_req": {
            "label":   "MRP_REQ  (display type, dept, store, article, mrp)",
            "enabled": True,
            "out_col": "MRP_REQ",
            "req_col": "REQ",
            "match":   [
                {"grid_col": "DISPLAY_TYPE", "ref_col": "DISPLAY_TYPE"},
                {"grid_col": "DEPARTMENT",   "ref_col": "DEPARTMENT"},
                {"grid_col": "STORE_NAME",   "ref_col": "STORE_NAME"},
                {"grid_col": "ARTICLE_NAME", "ref_col": "ARTICLE_NAME"},
                {"grid_col": "MRP",          "ref_col": "MRP"},
            ],
        },
        "option_req": {
            "label":   "OPTION_REQ  (display type, dept, store, mrp, allocation option)",
            "enabled": True,
            "out_col": "OPTION_REQ",
            "req_col": "OPTION_REQ",
            "match":   [
                {"grid_col": "DISPLAY_TYPE",     "ref_col": "DISPLAY_TYPE"},
                {"grid_col": "DEPARTMENT",       "ref_col": "DEPARTMENT"},
                {"grid_col": "STORE_NAME",       "ref_col": "STORE_NAME"},
                {"grid_col": "MRP",              "ref_col": "MRP"},
                {"grid_col": "ALLOCATION_OPTION", "ref_col": "ALLOCATION_OPTION"},
            ],
        },
        "sparky_req": {
            "label":   "SPARKY_REQ  (store, dept, article, size/cat4)",
            "enabled": True,
            "out_col": "SPARKY_REQ",
            "req_col": "SPARKY_REQ",
            "match":   [
                {"grid_col": "STORE_NAME",   "ref_col": "STORE_NAME"},
                {"grid_col": "DEPARTMENT",   "ref_col": "DEPARTMENT"},
                {"grid_col": "ARTICLE_NAME", "ref_col": "ARTICLE_NAME"},
                {"grid_col": "CAT4",         "ref_col": "CAT4"},
            ],
        },
        "size_req": {
            "label":   "SZ_REQ  (dept, article, display type, size/cat4, store)",
            "enabled": True,
            "out_col": "SZ_REQ",
            "req_col": "SZ_REQ",
            "match":   [
                {"grid_col": "DEPARTMENT",   "ref_col": "DEPARTMENT"},
                {"grid_col": "ARTICLE_NAME", "ref_col": "ARTICLE_NAME"},
                {"grid_col": "DISPLAY_TYPE", "ref_col": "DISPLAY_TYPE"},
                {"grid_col": "CAT4",         "ref_col": "CAT4"},
                {"grid_col": "STORE_NAME",   "ref_col": "STORE_NAME"},
            ],
        },
        "table_req": {
            "label":   "TABLE_REQ  (display type, dept, store, table no)",
            "enabled": True,
            "out_col": "TABLE_REQ",
            # table_req.csv's requirement value column is TABLE_NO_REQ, and its
            # display-type column is named DISP_TYPE (not DISPLAY_TYPE) — that's
            # just this one Excel export's own naming, not a typo.
            "req_col": "TABLE_NO_REQ",
            "match":   [
                {"grid_col": "DISPLAY_TYPE", "ref_col": "DISP_TYPE"},
                {"grid_col": "DEPARTMENT",   "ref_col": "DEPARTMENT"},
                {"grid_col": "STORE_NAME",   "ref_col": "STORE_NAME"},
                {"grid_col": "TABLE_NO",     "ref_col": "TABLE_NO"},
            ],
        },
    },
    # ----------------- CAT6 rules engine (replaces V_CAT6_LIST CASE) -----------------
    # When enabled, Module 1 fetches the SIMPLE cat6_rule_base cross-join
    # (CAT6 × store), evaluates the rules below in Python, and writes the
    # resulting CAT6 / STORE_NAME / CAT6_LIST frame as cat6_filter.csv — so
    # Module 3 doesn't care that the logic moved. Toggle off to fall back to
    # the Oracle view (fetch cat6_filter directly).
    "cat6_rules": DEFAULT_CAT6_RULES,

    # ----------------- SPARKY_REQ rules engine (replaces V_SPARKY_PBS_REQ) -----------------
    # When enabled, Module 1 fetches 3 raw tables (sparky_sales_raw, sparky_stock,
    # sparky_item_mv) instead of the sparky_req Oracle view, and recomputes
    # SPARKY_REQ in Python — same pattern as cat6_rules, but replicating
    # CK_A2166.V_SPARKY_PBS_REQ instead of V_CAT6_LIST.
    #
    # Formula: for each STORE_NAME × DEPARTMENT × ARTICLE_NAME × CAT4:
    #   - Bucket the last `lookback_weeks` weeks of sales into WK1..WKn
    #     (WK1 = most recent 7 days). If the store had zero sales this month
    #     (MTD_SL_Q = 0), use its REF_STORE's weekly sales instead.
    #   - SPARKY_PBS = round(max(WK1..WKn) / 7 * pbs_multiplier, 0)
    #   - SPARKY_REQ = round(max(SPARKY_PBS - TTL_STK_Q, 0), 0)
    # `sales_window_days` trims the raw sales fetch in Python — should stay
    # >= lookback_weeks * 7 or recent weeks will have incomplete data.
    #
    # Default OFF: this is a new Python replication of a complex Oracle view —
    # verify it against the view's output before enabling in production.
    "sparky_rules": {
        "label":             "SPARKY_REQ rules (Python recompute of V_SPARKY_PBS_REQ_NEW)",
        "enabled":           False,
        # "v2" = V_SPARKY_PBS_REQ_NEW (app default): ART_PBS x size share x sparky share - sparky stock.
        # "v1" = the older sales-run-rate replica (V_SPARKY_PBS_REQ); lookback_weeks / pbs_multiplier /
        # sales_window_days below are v1-only.
        "view_version":      "v2",
        "self_open_from":    "2011-01-01",   # stores opened on/after this and >= self_open_months_ago use their own sales
        "self_open_months_ago": 2,
        # base-article (V_ART_REQ_APPS) constants feeding ART_PBS_Q:
        "art_floor_high_fill": 0.8,
        "art_floor_default":   1.0,
        "art_cap_a_grade":     1.25,
        "art_cap_other":       1.5,
        "art_pbs_fill_threshold": 0.85,
        "art_bucket_days":     30,
        "art_default_v3_surge": 1,
        "art_winter_stores":   ["ANG", "SPN", "KDC", "BDG"],
        "lookback_weeks":    4,
        "pbs_multiplier":    45,
        "sales_window_days": 30,
    },

    # ----------------- BARCODE_REQ rules engine (replaces V_BARCODE_REQ_APPS_GRC_V2) -----------------
    # When enabled, Module 1 fetches 4 new raw tables (barcode_stock_raw,
    # barcode_alloc_raw, barcode_last_wk_sl, barcode_sku_hold) instead of the
    # barcode_req view — plus REUSES 4 tables already fetched elsewhere for
    # other purposes (block_filter, mc_listing_filter, cat6_filter,
    # article_grid) — and recomputes BAR_REQ in Python.
    #
    # Eligibility (FNL_LIST): Y if the store is UPCOMING_STORE, OR if the SKU
    # is not store-blocked, not item-blocked, MC_LISTING='Y' and CAT6_LIST='Y'.
    # PBS = min(bucket_days, max(MAX_GRID × DESC4, last-4wk-sales/7 × sl_pbs_multiplier)).
    # bucket_days depends on CAT4/DESC6/SECTION/DEPARTMENT (first match wins):
    #   size CAT4 → size_bucket_days · READY → DESC4 × ready_bucket_multiplier ·
    #   INNER section → inner_bucket_days · M_LOWER/LW_L_JEANS/LW_L_TROUSER →
    #   lower_bucket_days · else → default_bucket_days.
    # MAX_GRID depends on DESC6/ATTRIBUTE1/STORE_GRADE (first match wins):
    #   READY → grid_ready_fixed · OCCASIONAL → article grid value ·
    #   A/A+ + SUMMER → grid × grid_summer_multiplier ·
    #   A/A+ + REGULAR → grid × grid_regular_multiplier ·
    #   B+ → grid + grid_bplus_addend · non-winter → grid + grid_default_addend ·
    #   else → grid value as-is. Article-grid misses default to default_max_value.
    # BAR_REQ = FNL_LIST='Y' ? max(PBS − TTL_STK_Q, 0) : 0.
    #
    # Default OFF: verify against the view's output before enabling in production.
    "barcode_rules": {
        "label":                  "BARCODE_REQ rules (Python recompute of V_BARCODE_REQ_APPS_GRC_V3)",
        "enabled":                False,
        # "v3" = V_BARCODE_REQ_APPS_GRC_V3 (today's GRC stock; app default).
        # "v2" = older warehouse-stock V2 replica. The keys below ending _v3 / size_big_days
        # only apply to v3 (grid: REGULAR = grid x3 for any grade; A/A+/B+ non-winter = grid+3).
        "view_version":           "v3",
        "v3_grid_regular_multiplier": 3,
        "v3_grid_ap_bplus_addend": 3,
        "v3_grid_default_addend": 2,
        "size_big_days":          6,
        "size_bucket_days":       12,
        "ready_bucket_multiplier": 4,
        "inner_bucket_days":      72,
        "lower_bucket_days":      12,
        "default_bucket_days":    48,
        "sl_pbs_multiplier":      30,
        "grid_ready_fixed":       4,
        "grid_summer_multiplier": 3,
        "grid_regular_multiplier": 2,
        "grid_bplus_addend":      3,
        "grid_default_addend":    2,
        "default_max_value":      2,
    },

    # ----------------- MC_REQ rules engine (replaces V_MC_REQ_APPS_2) -----------------
    # When enabled, Module 1 fetches 7 new raw tables instead of the mc_req
    # view and recomputes REQ + FILL_RATE in Python. This is the most
    # intricate of the 3 replicated views — a 6-month projection weighted by
    # MC_STR days, an achievement-ratio clamp with date-conditional branches,
    # and a 4-branch FNL_PBS CASE with an MDQ cap.
    #
    # Achievement multiplier (applies ONLY to the first month's projection):
    #   opening_date null/epoch OR ATTRIBUTE1 contains WINTER → 1
    #   PBS_FILL (ADJ_TTL_STK_Q/PBS) > pbs_fill_threshold →
    #       min(max(ACHV_PER, achv_floor_pbs_fill),
    #           A/A+ grade OR opened within nso_months → achv_cap_a_grade else achv_cap_other)
    #   else → min(max(ACHV_PER, achv_floor_default),
    #              A/A+ grade → achv_cap_a_grade else achv_cap_other)
    # PBS_ACHV = round( (proj1×achv_mult×bucket(0) + proj2×bucket(30) + … + proj6×bucket(150)) / bucket_days )
    #   where bucket(offset) = min(max(MC_STR − offset, 0), bucket_days)
    # FNL_PBS (first match wins):
    #   ATTRIBUTE1 = PEAK_SUMMER → max(PBS, PBS_ACHV)
    #   last-7-day sales = 0 → PBS
    #   opened < new_store_days ago → max(PBS_ACHV, sales-min-projection)
    #   else → max(min(sales-min-projection, sales-max-projection), PBS_ACHV),
    #          capped at MDQ × mdq_cap_multiplier when MDQ > 0
    # REQ = max(FNL_PBS − ADJ_TTL_STK_Q, 0). FILL_RATE = ADJ_TTL_STK_Q / FNL_PBS (0 if FNL_PBS=0).
    #
    # Default OFF: verify against the view's output before enabling in production.
    "mc_rules": {
        "label":                "MC_REQ rules (Python recompute of V_MC_REQ_APPS)",
        "enabled":              False,
        # "v2" = live V_MC_REQ_APPS (grid-driven + ROS floor; app default). "v1" = the older V_MC_REQ_APPS_2 replica.
        "view_version":         "v2",
        "default_aw_surge":     1,
        "achv_no_grid_default": 1,
        "mdq_cap_multiplier_other": 1.5,
        "ros_mult_low_states":  2,
        "ros_mult_other":       4,
        "pbs_fill_threshold":   0.85,
        "achv_floor_pbs_fill":  0.7,
        "achv_floor_default":   1.0,
        "achv_cap_a_grade":     1.25,
        "achv_cap_other":       1.50,
        "nso_months":           2,
        "bucket_days":          30,
        "new_store_days":       60,
        "mdq_cap_multiplier":   2,
        "default_v3_surge":     1,
    },

    # ----------------- OPTION_REQ rules engine (replaces V_OPTION_REQ_APPS) -----------------
    # When enabled, Module 1 fetches 7 new raw tables instead of the
    # option_req view and recomputes OPTION_REQ in Python. Two independent
    # chains combine: (1) PO/GRC percentage-contribution — what share of a
    # MRP-grain's pending purchase-orders + warehouse receipts belongs to
    # each ALLOCATION_OPTION (this share is store-independent — see
    # compute_option_req's note on the view's own tautological join), and
    # (2) a sales-plan PBS projection (same 6-month weighted-bucket shape as
    # MC_REQ, no achievement clamp). OPTION_REQ = max(PBS×PO_PRCT − stock, 0).
    #
    # Season filter (SS26/AW26/AW25), warehouse site alias, excluded stores
    # (AMB/LMN) and excluded grade (CLS) are fixed Python constants, not
    # exposed here — see OPTION_SEASONS etc. in steps.py.
    #
    # Default OFF: verify against the view's output before enabling in production.
    "option_rules": {
        "label":       "OPTION_REQ rules (Python recompute of V_OPTION_REQ_APPS)",
        "enabled":     False,
        "bucket_days": 30,
    },

    # ----------------- ART_REQ rules engine (replaces V_ART_REQ_APPS) -----------------
    # When enabled, Module 1 fetches 6 new raw tables instead of the
    # article_req view and recomputes ARTICLE_REQ in Python (per store ×
    # department × display_type × article). Same 6-month weighted-bucket PBS
    # projection shape as MC_REQ, but ART_REQ's own formula is genuinely
    # simpler: FNL_PBS is only a 2-branch CASE (no peak-summer override, no
    # new-store branch, no MDQ cap — V_ART_REQ_APPS has no MDQ join at all),
    # and PBS_ACHV's achievement clamp has no separate WINTER branch (that
    # only appears in the view's own dead USE_ACH column, which — like
    # MC_REQ's — is never read downstream and isn't replicated).
    #
    # One fixed business rule (not a tunable, not exposed here): store 'KDP'
    # computes SL_7D_Q from GREATEST(WK2, WK3) instead of GREATEST(WK1, WK2)
    # — see ART_KDP_STORE in steps.py.
    #
    # Default OFF: verify against the view's output before enabling in production.
    "art_rules": {
        "label":               "ARTICLE_REQ rules (Python recompute of V_ART_REQ_APPS_2)",
        "enabled":              False,
        # view_version "v2" = V_ART_REQ_APPS_2 (grid-driven; the app default).
        # "v1" = the older sales-driven V_ART_REQ_APPS, kept for comparison.
        "view_version":         "v2",
        # v2-only constants (the achv_* / pbs_fill_threshold keys below are v1-only):
        "default_aw_surge":     1,
        "achv_no_grid_default": 1,
        "special_store":        "BWR",
        "special_store_days":   45,
        "pbs_fill_threshold":   0.85,
        "achv_floor_pbs_fill":  0.7,
        "achv_floor_default":   1.0,
        "achv_cap_a_grade":     1.25,
        "achv_cap_other":       1.50,
        "nso_months":           2,
        "bucket_days":          30,
        "default_v3_surge":     1,
    },

    # ----------------- MRP_REQ rules engine (replaces V_MRP_REQ_APPS) -----------------
    # When enabled, Module 1 fetches 3 new raw tables instead of the mrp_req
    # view and recomputes MRP_REQ in Python (per store × department ×
    # display_type × article × MRP — one level finer-grained than ART_REQ).
    # Simplest rules engine of the 5: no peak-summer join, no V3_SURGE, and
    # the view's own T_WK_STR CTE is defined but never joined — dead, not
    # replicated. PBS_ACHV's achievement clamp DOES have a WINTER branch here
    # (unlike ART_REQ, where WINTER only affects the dead USE_ACH column) —
    # a WINTER-attribute row's PROJ_1 multiplier is forced to 1.
    #
    # FNL_PBS is a 3-branch CASE keyed on the same new-store cutoff
    # (ADD_MONTHS(TRUNC(SYSDATE,'MM'), -nso_months)) used by the achievement
    # clamp — reusing nso_months rather than a separate day-count constant:
    #   zero recent sales (SL_7D_Q=0)      → PBS
    #   new store (opened within nso_months) → max(PBS_ACHV, daily-rate × new_store_scale_days)
    #   else (steady state)                → max(PBS_ACHV, min(daily-rate × new_store_scale_days,
    #                                                            SL_2W_Q/7 × steady_state_scale_days))
    # where daily-rate = SL_7D_Q ÷ min(days-since-open, sales_lookback_cap_days).
    #
    # Default OFF: verify against the view's output before enabling in production.
    "mrp_rules": {
        "label":                   "MRP_REQ rules (Python recompute of V_MRP_REQ_APPS_2)",
        "enabled":                  False,
        # "v2" = V_MRP_REQ_APPS_2 (app default; flat achv clamp floor 1 / cap 2). "v1" = older V_MRP_REQ_APPS replica.
        "view_version":             "v2",
        "achv_floor_v2":            1,
        "achv_cap_v2":              2,
        "pbs_fill_threshold":       0.85,
        "achv_floor_pbs_fill":      0.7,
        "achv_floor_default":       1.0,
        "achv_cap_a_grade":         1.25,
        "achv_cap_other":           1.50,
        "nso_months":               2,
        "bucket_days":              30,
        "sales_lookback_cap_days":  7,
        "new_store_scale_days":     60,
        "steady_state_scale_days":  90,
    },

    # ----------------- SZ_REQ rules engine (replaces V_SZ_REQ_APPS) -----------------
    # When enabled, Module 1 fetches 3 new raw tables instead of the size_req
    # view and recomputes SZ_REQ in Python. Unlike every other rules engine
    # here, SZ_REQ has NO formula constants to tune — it's a straight
    # store×article×display-type×CAT4 stock aggregation, joined to a
    # size-contribution table and to ARTICLE_REQ's own FNL_PBS (read from
    # article_req.csv, already on disk from earlier in this same Module 1
    # run — not re-derived): SZ_REQ = max(ARTICLE_REQ.FNL_PBS × MC_CONTRIBUTION
    # − stock, 0), restricted to a fixed set of sections/departments
    # (M_LOWER, M_SHIRTS, LW_L_JEANS, LW_L_TROUSER — a fixed Python constant,
    # same treatment as OPTION_REQ's excluded-store list).
    #
    # Default OFF: verify against the view's output before enabling in production.
    "sz_rules": {
        "label":   "SZ_REQ rules (Python recompute of V_SZ_REQ_APPS)",
        "enabled": False,
    },

    # ----------------- Base-view rules engines -----------------
    # These replicate the 4 leaf Oracle views SPARKY_REQ's and BARCODE_REQ's
    # OWN rules engines still read directly (V_ALLOCATION, V_WH_STOCK,
    # V_LAST_4WK_SL_ST_ICODE, V_STORE_ICODE_BLOCK_LIST) — the last hop that
    # keeps them from being fully self-contained (raw tables only, no Oracle
    # views at all) once sparky_rules/barcode_rules are enabled. Each is
    # independent; turning one on only matters if a consuming rules engine
    # (sparky_rules and/or barcode_rules) is also on — otherwise these raw
    # tables are never fetched at all. No formula constants — same treatment
    # as sz_rules.
    # V_GRC — the very first Module-1 fetch, root of the whole allocation
    # grid. Unlike every _rules engine above, it's not gated behind another
    # engine's own toggle — "grc" is always produced (view or Python), same
    # shape either way. No formula constants: the view is a plain join+filter,
    # and BARCODE/GRC_Q/the date filter all resolve to columns straight off
    # MISRETAIL."CUBE$PURCHASE" itself, so ON just swaps the source table.
    "grc_rules": {
        "label":   "V_GRC bypass (reads MISRETAIL.\"CUBE$PURCHASE\" directly, no Oracle view)",
        "enabled": False,
    },
    "alloc_rules": {
        "label":   "V_ALLOCATION rules (Python recompute, feeds SPARKY_REQ + BARCODE_REQ)",
        "enabled": False,
    },
    "wh_stock_rules": {
        "label":   "V_WH_STOCK rules (Python recompute, feeds BARCODE_REQ)",
        "enabled": False,
    },
    "wk_sl_icode_rules": {
        "label":   "V_LAST_4WK_SL_ST_ICODE rules (Python recompute, feeds BARCODE_REQ)",
        "enabled": False,
    },
    "block_list_rules": {
        "label":   "V_STORE_ICODE_BLOCK_LIST rules (Python recompute, feeds BARCODE_REQ)",
        "enabled": False,
    },
    "alloc_level_rules": {
        "label":   "V_ALLOCATION_LEVEL rules (Python recompute, feeds OPTION_REQ's option_alloc_level)",
        "enabled": False,
    },

    # ----------------- ART chain-2 rules engine -----------------
    # Replicates the 7 views ARTICLE_REQ's own raw fetches (art_alloc_raw,
    # art_sl_tgt, art_last_4wk_sl) still hit as live Oracle views: V_PROJ_ART,
    # V_ST_STK_ART, ST_ART_MSTR (mechanical, fetched as one faithful SQL query
    # each) plus V_PBS_ART, V_ART_ALLOCATION, V_SL_TGT_ART,
    # V_LAST_4WK_SL_ST_ART (real formulas, computed in Python). One shared
    # toggle covers the whole chain — these views are never useful
    # independently, only together. One tunable: the PBS projection's bucket
    # width (same 30-day default used throughout this app).
    "art2_rules": {
        "label":       "ART chain-2 rules (V_PROJ_ART/V_PBS_ART/V_ST_STK_ART/ST_ART_MSTR/V_ART_ALLOCATION/V_SL_TGT_ART/V_LAST_4WK_SL_ST_ART)",
        "enabled":     False,
        "bucket_days": 30,
    },

    # ----------------- MC chain-2 rules engine -----------------
    # Same shape as art2_rules (see that comment) for V_PROJ_MC / V_PBS_MC /
    # V_ST_STK_MC / ST_MC_MSTR / V_MC_ALLOCATION / V_SL_TGT_MC /
    # V_LAST_4WK_SL_ST_MC — feeds MC_REQ's own mc_alloc_raw / mc_sl_tgt /
    # mc_last_4wk_sl raw fetches instead of those hitting Oracle views.
    "mc2_rules": {
        "label":       "MC chain-2 rules (V_PROJ_MC/V_PBS_MC/V_ST_STK_MC/ST_MC_MSTR/V_MC_ALLOCATION/V_SL_TGT_MC/V_LAST_4WK_SL_ST_MC)",
        "enabled":     False,
        "bucket_days": 30,
    },

    # ----------------- MRP chain-2 rules engine -----------------
    # Same shape as art2_rules/mc2_rules for V_PROJ_MRP / V_PBS_MRP /
    # V_ST_STK_MRP / ST_MRP_MSTR / V_MRP_ALLOCATION / V_SL_TGT_MRP /
    # V_LAST_4WK_SL_ST_MRP — feeds MRP_REQ's own mrp_alloc_raw / mrp_sl_tgt /
    # mrp_last_4wk_sl raw fetches. Two real quirks faithfully replicated —
    # see the query comments above: V_ST_STK_MRP has no LOCATION='STORE'
    # filter, and ST_MRP_MSTR's warehouse-row branch has a genuine
    # column-order bug in the production view.
    "mrp2_rules": {
        "label":       "MRP chain-2 rules (V_PROJ_MRP/V_PBS_MRP/V_ST_STK_MRP/ST_MRP_MSTR/V_MRP_ALLOCATION/V_SL_TGT_MRP/V_LAST_4WK_SL_ST_MRP)",
        "enabled":     False,
        "bucket_days": 30,
    },

    # ----------------- Module 7 output sorting -----------------
    # Keys are applied in order — first key is primary sort, second is tie-breaker, etc.
    # Each key sorts one of three ways:
    #   * "priority": [...]  — custom value order (e.g. put specific departments
    #     first, in a chosen sequence). Values not listed always sort last.
    #     "order": "desc" reverses the listed values' order.
    #   * no "priority", numeric column  — sorts numerically.
    #   * no "priority", text column     — sorts lexicographically (case-insensitive).
    "sorting": {
        "label":   "Sort output",
        "enabled": True,
        "keys": [
            {"col": "DEPARTMENT",   "order": "asc", "priority": []},
            {"col": "STORE_NAME",   "order": "asc", "priority": []},
            {"col": "ARTICLE_NAME", "order": "asc", "priority": []},
        ],
    },

    # ----------------- Module 6 ELIGIBLE_QTY formula -----------------
    # ELIGIBLE_QTY = min(<fixed_reqs...>, <third req>).
    # The "third req" is picked per row by walking `priority_rules` top to
    # bottom — the FIRST rule whose `when` clause matches wins and its
    # req_col is used. A row matched by no rule falls back to `default_req`
    # (the generic "any article/desc" case).
    "eligible_qty": {
        "label":       "Compute ELIGIBLE_QTY",
        "enabled":     True,
        "out_col":     "ELIGIBLE_QTY",
        # These REQ columns are ALWAYS included in the min() — fixed by
        # business rule, never overridden by the priority rules below.
        "fixed_reqs":  ["BAR_REQ", "MC_REQ"],
        "priority_rules": [
            {
                "label": "Size-driven departments",
                "when": {"col": "DEPARTMENT", "op": "in", "values": [
                    "LW_L_JEANS", "LW_L_TROUSER", "ML_JEANS", "ML_CASUAL TROUSER",
                    "ML_JOGGERS", "ML_FORMAL TROUSER", "MU_CASUAL SHIRT F/S",
                    "MU_CASUAL SHIRT H/S", "MU_SEMI CASUAL SHIRT F/S", "ME_KURTA",
                    "MU_FORMAL SHIRT F/S", "MU_KNITTED SHIRT H/S", "MU_CORD SETS",
                ]},
                "req_col": "SZ_REQ",
            },
            {
                "label": "Sparky category",
                "when": {"col": "CAT2", "op": "eq", "value": "SPARKY"},
                "req_col": "SPARKY_REQ",
            },
            {
                # TABLE display type only — NON_TABLE rows must not take TABLE_REQ
                # (TABLE_NO is filled on every row, so TABLE_NO alone can't tell them apart).
                "label": "Table-level (TABLE display type only)",
                "when": {"col": "DISPLAY_TYPE", "op": "eq", "value": "TABLE"},
                "req_col": "TABLE_REQ",
            },
            {
                "label": "Article-level",
                "when": {"col": "ARTICLE_NAME", "op": "nonblank"},
                "req_col": "ARTICLE_REQ",
            },
        ],
        # Fallback when no priority rule matches (any DESC-level / generic row).
        "default_req": "OPTION_REQ",
        # Conditional EXTRA inputs: rows matching `when` also include `add_reqs`
        # in the min() (on top of fixed_reqs and the third req).
        "extra_rules": [
            {
                "label": "MC - MRP life cycle",
                "when": {"col": "LIFE_CYCLE", "op": "eq", "value": "MC - MRP"},
                "add_reqs": ["MRP_REQ", "ARTICLE_REQ"],
            },
        ],
    },

    # ----------------- Module 9: final allocation engine -----------------
    # Reads Module 8's for_allocation.csv. See pipeline/allocation.py for the rules.
    "allocation": {
        "label":   "Final allocation",
        "enabled": True,
        # Groups are served in this order (low -> high), fixed for the whole run.
        "group_cols": ["STORE_NAME", "DEPARTMENT", "DISPLAY_TYPE"],
        "order_col":  "FILL_RATE",
        "order":      "asc",
        # Rows take part only when OPTION_LIST_TAG is one of these ("" = no option listing).
        "include_option_tags": ["YES", ""],
        # Rows matching ANY of these get nothing.
        "exclude_when": [
            {"col": "BLOCKED",        "op": "eq", "value": "Y"},
            {"col": "MANUAL_EXCLUDE", "op": "eq", "value": "Y"},
            {"col": "CAT6_LIST",      "op": "eq", "value": "N"},
            {"col": "MC_LISTING",     "op": "eq", "value": "N"},
        ],
        # DESC4 = pieces per pack; MIN_VALUE / MAX_VALUE are in packs per barcode x store.
        "barcode_col": "BARCODE",
        "pack_col":    "DESC4",
        "min_col":     "MIN_VALUE",
        "max_col":     "MAX_VALUE",
        "grc_col":     "GRC_Q",
        # Round 1 gives MIN packs, later rounds top up towards MAX. Stops early
        # when a round gives nothing.
        "max_rounds":  3,
        # What to do when a requirement the row's ELIGIBLE_QTY formula uses is blank:
        #   "skip"   - the row gets nothing (same as ELIGIBLE_QTY being blank in Module 6)
        #   "ignore" - leave that requirement out of the minimum
        "blank_req_policy": "skip",
    },
}


REQUIRED_FILTER_KEYS = {"cat6", "mc_listing", "clr_concept", "block"}
REQUIRED_ENRICHMENT_KEYS = {"lifecycle", "article_grid", "allocation_option"}
REQUIRED_REQUIREMENT_KEYS = {
    "barcode_req", "mc_req", "article_req", "mrp_req",
    "option_req", "sparky_req", "size_req", "table_req",
}


def _validate(cfg: dict) -> None:
    if not isinstance(cfg, dict):
        raise ValueError("config must be a JSON object")
    for section in ("queries", "csv_files", "filters",
                    "enrichments", "requirements", "eligible_qty",
                    "sorting", "source_mode", "grc_rules", "cat6_rules", "sparky_rules",
                    "barcode_rules", "mc_rules", "option_rules", "art_rules", "mrp_rules", "sz_rules",
                    "alloc_rules", "wh_stock_rules", "wk_sl_icode_rules", "block_list_rules", "art2_rules",
                    "mc2_rules", "mrp2_rules", "alloc_level_rules"):
        if section not in cfg or not isinstance(cfg[section], dict):
            raise ValueError(f"config.{section} must be an object")
    if "rules" not in cfg["cat6_rules"] or not isinstance(cfg["cat6_rules"]["rules"], list):
        raise ValueError("config.cat6_rules.rules must be a list")

    missing = REQUIRED_FILTER_KEYS - set(cfg["filters"].keys())
    if missing:
        raise ValueError(f"config.filters missing required keys: {sorted(missing)}")
    for key in ("cat6", "mc_listing", "clr_concept"):
        spec = cfg["filters"][key]
        for field in ("out_col", "match", "value_col", "pass_values", "default_value"):
            if field not in spec:
                raise ValueError(f"config.filters.{key} missing '{field}'")
        if not isinstance(spec["match"], list) or not spec["match"]:
            raise ValueError(f"config.filters.{key}.match must be a non-empty list")

    missing = REQUIRED_ENRICHMENT_KEYS - set(cfg["enrichments"].keys())
    if missing:
        raise ValueError(f"config.enrichments missing required keys: {sorted(missing)}")

    missing = REQUIRED_REQUIREMENT_KEYS - set(cfg["requirements"].keys())
    if missing:
        raise ValueError(f"config.requirements missing required keys: {sorted(missing)}")
    for key, spec in cfg["requirements"].items():
        for field in ("out_col", "req_col", "match"):
            if field not in spec:
                raise ValueError(f"config.requirements.{key} missing '{field}'")


def _deep_backfill(cfg: dict, defaults: dict) -> None:
    """Merge missing keys from `defaults` into `cfg` recursively.
    Does NOT overwrite existing values — only fills gaps.
    """
    for k, v in defaults.items():
        if k not in cfg:
            cfg[k] = copy.deepcopy(v)
        elif isinstance(v, dict) and isinstance(cfg[k], dict):
            _deep_backfill(cfg[k], v)


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        save_config(DEFAULT_CONFIG)
        return copy.deepcopy(DEFAULT_CONFIG)
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    # Deep backfill so existing config files pick up newly added sections
    # (enrichments, requirements, source_mode, eligible_qty) automatically.
    _deep_backfill(cfg, DEFAULT_CONFIG)
    _validate(cfg)
    return cfg


def save_config(cfg: dict, source: str = "ui") -> None:
    _validate(cfg)
    # Snapshot the previous config BEFORE we overwrite, so the param log can
    # record a precise diff ("sparky_rules.pbs_multiplier: 45 → 90"). Wrapped
    # in try/except so a logging failure never blocks the save itself.
    old_cfg: dict = {}
    try:
        if CONFIG_PATH.exists():
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                old_cfg = json.load(f)
    except Exception:
        old_cfg = {}
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    try:
        from .logging_util import log_config_change
        log_config_change(old_cfg, cfg, source=source)
    except Exception:
        pass


def reset_config() -> dict:
    save_config(DEFAULT_CONFIG)
    return copy.deepcopy(DEFAULT_CONFIG)


def get_dataset_columns(key: str) -> list[str]:
    """Read just the header row of a dataset's sample CSV, so the UI can
    offer a real dropdown of the table's actual columns instead of free text.
    """
    cfg = load_config()
    fname = cfg["csv_files"].get(key)
    if not fname:
        return []
    path = app_config.CSV_DIR / fname
    if not path.exists():
        return []
    import pandas as pd
    for enc in ("utf-8", "cp1252", "latin1"):
        try:
            df = pd.read_csv(path, nrows=0, encoding=enc)
            return [str(c).strip().upper() for c in df.columns]
        except UnicodeDecodeError:
            continue
    return []


# Fixed schema of the barcode×store grid + enrichment output columns —
# used to populate "grid column" dropdowns in the config UI.
GRID_COLUMNS = [
    "BARCODE", "ICODE", "GRC_Q", "ATTRIBUTE1", "DIVISION", "SECTION",
    "DEPARTMENT", "DISPLAY_TYPE", "ARTICLE_NAME", "MRP",
    "CAT1", "CAT2", "CAT3", "CAT4", "CAT5", "CAT6",
    "DESC1", "DESC2", "DESC3", "DESC4", "DESC5", "DESC6",
    "COLOR", "CONCEPT_NEW", "SZ_GRP", "SEASON", "TABLE_NO",
    # Store master columns (joined via active_stores in Module 2)
    "SITE_CODE", "STORE_NAME", "CLUSTER_TYPE", "STATE",
    "CITY_NAME", "DISTRICT", "STORE_GRADE", "FESTIVAL_GROUPING", "REGION_TYPE",
    # Added by later enrichment steps — usable as grid_col in downstream joins.
    "PERIOD", "OPTION_LEVEL", "LIFE_CYCLE", "ALLOCATION_OPTION",
    "MIN_VALUE", "MAX_VALUE",
    "CAT6_LIST", "MC_LISTING", "CLR_LIST_TAG", "BLOCKED",
    "MANUAL_EXCLUDE", "PASS",
    "BAR_REQ", "MC_REQ", "FILL_RATE",
    "ARTICLE_REQ", "MRP_REQ",
    "OPTION_REQ", "SPARKY_REQ", "SZ_REQ", "TABLE_REQ",
]


def get_grid_columns() -> list[str]:
    return list(GRID_COLUMNS)
