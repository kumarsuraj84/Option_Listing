"""
params_schema.py
----------------
Single definition of the Option Listing business-rule parameters: defaults,
types, ranges and help text.

Used by BOTH sides:
  * option_listing/pipeline_config.py  (inside the step scripts) — builds the
    constants the scripts import (DISPATCH_RATIO, CONCEPT_CAP, RR_*, ...).
  * the Flask app (pipeline/option_listing.py) — drives the Parameters page.

Values live in option_listing/ol_params.json (written by the Parameters page).
A missing file or missing key means "use the default here", so the scripts run
the same with no JSON at all. Keys are dotted paths into a nested dict, e.g.
"dispatch_ratio_by_phase.PLANNED" -> {"dispatch_ratio_by_phase": {"PLANNED": ..}}.

Pure Python, no third-party imports.
"""
from __future__ import annotations
import copy
import json
from pathlib import Path

PARAMS_PATH = Path(__file__).resolve().parent / "ol_params.json"

GRADES = ["A+", "A", "B+", "B", "C", "D"]

# group, path, label, type, default, (min, max, step), help, steps-that-read-it
SCHEMA: list[dict] = [
    # ---- Dispatch ----------------------------------------------------------
    dict(group="Dispatch", path="dispatch_ratio_by_phase.PLANNED", label="PLANNED dispatch ratio",
         type="float", default=0.60, min=0.10, max=1.0, step=0.05, steps=["02", "04", "06"],
         help="Share of PLANNED stock that ships now; the rest is held back for replenishment. "
              "(Run page's 'dispatch ratio override' replaces this for one run.)"),
    dict(group="Dispatch", path="dispatch_ratio_by_phase.READY", label="READY dispatch ratio",
         type="float", default=1.00, min=0.10, max=1.0, step=0.05, steps=["02", "04", "06"],
         help="INACTIVE — the READY phase was retired on 2026-11-28: READY stock is now excluded "
              "from the run (pipeline_config.EXCLUDE_READY_GRC = True), so no row uses this ratio. "
              "Historic meaning: share of READY (finished goods) stock that ships now."),
    dict(group="Dispatch", path="dispatch_ratio", label="Fallback dispatch ratio",
         type="float", default=0.60, min=0.10, max=1.0, step=0.05, steps=["02", "04"],
         help="Used for any supply phase not listed above."),
    # ---- Allocation --------------------------------------------------------
    dict(group="Allocation", path="allocation_strategy", label="Allocation strategy",
         type="choice", default="concentrate", choices=["concentrate", "fair_share"], steps=["04"],
         help="concentrate = serve fewer stores in full (priority: mc_req, sell-through). "
              "fair_share = spread proportionally across all eligible stores."),
    dict(group="Allocation", path="allocation_min_fill", label="Min-fill target (engine)",
         type="float", default=0.85, min=0.0, max=1.0, step=0.05, steps=["04"],
         help="Target fill the step-04 min-fill top-up (stage 10d) aims for per store-article-MRP."),
    dict(group="Allocation", path="min_fill_rate", label="Min-fill threshold (audit)",
         type="float", default=0.60, min=0.0, max=1.0, step=0.05, steps=["06"],
         help="Threshold audit check A1 tests the result against. Kept separate from the engine target on purpose."),
    # ---- Fallback concept caps --------------------------------------------
    *[dict(group="Concept cap (fallback)", path=f"concept_cap.{g}", label=f"Grade {g}",
           type="int", default=d, min=0, max=100000, step=5, steps=["04", "05", "06"],
           help="Flat concept cap for this store grade. Used ONLY when ART_GRID has no match for the article/grade.")
      for g, d in zip(GRADES, [120, 100, 80, 60, 40, 30])],
    # ---- Last-year hold + READY colour cap (step 04) ----------------------
    dict(group="Last-year hold & colour cap", path="ly_st_poor_threshold", label="LY hold: sell-through below",
         type="float", default=0.15, min=0.0, max=1.0, step=0.01, steps=["04"],
         help="A store x department x colour is held (quantity 0) when its last-year sell-through is below this AND "
              "its contribution is below the next limit AND the colour has history."),
    dict(group="Last-year hold & colour cap", path="ly_contrib_poor_threshold", label="LY hold: contribution below",
         type="float", default=0.02, min=0.0, max=1.0, step=0.005, steps=["04"],
         help="Share of the store-department's sales volume below which a colour counts as negligible."),
    dict(group="Last-year hold & colour cap", path="ready_cat1_top_n", label="READY: colours kept per CAT1",
         type="int", default=2, min=1, max=50, step=1, steps=["04"],
         help="INACTIVE — the READY phase was retired on 2026-11-28 and READY stock is excluded "
              "from the run (pipeline_config.EXCLUDE_READY_GRC = True), so this cap never fires. "
              "Historic meaning: READY stock only — within each CAT1 (after keeping one colour per "
              "colour family) only the top N ranked colours may be allocated."),
    # ---- Sell-through & eligibility (steps 07, 08) -------------------------
    dict(group="Sell-through & eligibility", path="sellthrough_months", label="Sell-through window (months)",
         type="int", default=12, min=1, max=60, step=1, steps=["07"],
         help="Trailing months of sales/stock history used for the last-year sell-through (step 07)."),
    dict(group="Sell-through & eligibility", path="st_high", label="HIGH sell-through at or above",
         type="float", default=0.60, min=0.0, max=1.0, step=0.05, steps=["08"],
         help="Sell-through at or above this -> eligibility Y (always list)."),
    dict(group="Sell-through & eligibility", path="st_medium", label="MEDIUM sell-through at or above",
         type="float", default=0.30, min=0.0, max=1.0, step=0.05, steps=["08"],
         help="Between this and HIGH -> CONDITIONAL (list for A+/A stores). Below -> N."),
    dict(group="Sell-through & eligibility", path="min_months_history", label="Months of history to trust",
         type="int", default=1, min=0, max=24, step=1, steps=["08"],
         help="Fewer months of history than this -> treated as NEW (list, give it a chance)."),
    # ---- Round-robin reclaim ----------------------------------------------
    dict(group="Round-robin reclaim", path="rr_reclaim_enabled", label="Reclaim enabled",
         type="bool", default=True, steps=["04"],
         help="Zero LIST_Tag=NO rows, return the units to the colour pool, re-offer them as whole packs."),
    dict(group="Round-robin reclaim", path="rr_max_rounds", label="Max rounds",
         type="int", default=10, min=1, max=50, step=1, steps=["04"],
         help="Safety stop; convergence is normally reached in 2-4 rounds."),
    dict(group="Round-robin reclaim", path="rr_target_yes_share", label="Target YES share of pool",
         type="float", default=1.0, min=0.0, max=1.0, step=0.05, steps=["04"],
         help="Stop early once listable (YES) units reach this share of the dispatch pool. 1.0 = until nothing more can be placed."),
    dict(group="Round-robin reclaim", path="rr_restore_unplaceable", label="Restore unplaceable units",
         type="bool", default=True, steps=["04"],
         help="True: hand units that cannot form a pack anywhere back to the rows they came from (stay NO). "
              "False: leave them in the 40% hold-back reserve."),
    dict(group="Round-robin reclaim", path="rr_treat_full_req_as_listable", label="Full REQ below one pack counts as listable",
         type="bool", default=False, steps=["04"],
         help="If a store's whole requirement is smaller than one pack, meeting it counts as YES. "
              "Changes what 'listable' means - decide with merchandising before switching on."),
    # ---- Size-group gap reconstruction ------------------------------------
    dict(group="Size-gap reconstruction", path="sz_gap_recon_enabled", label="Reconstruction enabled",
         type="bool", default=True, steps=["03"],
         help="Rebuild the size-group demand the Oracle view omits (MRP_PBS > SUM(MRP_SZ_PBS)). "
              "Turn off only if IT fixes the view."),
    dict(group="Size-gap reconstruction", path="sz_gap_haircut", label="Haircut factor",
         type="float", default=1.0, min=0.0, max=1.0, step=0.05, steps=["03"],
         help="Scale on the reconstructed residual. 1.0 = take the full gap; lower = more conservative."),
    dict(group="Size-gap reconstruction", path="sz_gap_min_residual", label="Min residual (units)",
         type="int", default=1, min=0, max=1000, step=1, steps=["03"],
         help="Ignore residuals smaller than this (rounding noise in the view)."),
    dict(group="Size-gap reconstruction", path="sz_gap_assumed_stock", label="Assumed store stock",
         type="int", default=0, min=0, max=100000, step=1, steps=["03"],
         help="Assumed stock for the missing size group. 0 = none on hand, so REQ = full residual (the module's main risk)."),
]

# Plain-language "what is this & why" for each group (card). Shown as a note
# under the card header on the Parameters page — kept deliberately non-technical
# so a merchandiser can read it. The per-parameter help above stays precise.
GROUP_HELP: dict[str, str] = {
    "Dispatch":
        "How much stock leaves the warehouse for stores right now, and how much is "
        "held back for later refills. Pre-winter buys (PLANNED) keep a reserve; "
        "finished goods (READY) are sent in full.",
    "Allocation":
        "How the engine shares stock between stores — fill a few stores completely, "
        "or spread a little to many — and how full it tries to make each store.",
    "Concept cap (fallback)":
        "A safety limit on how many pieces of one concept a store may get, by store "
        "grade. Only used as a backup when the size-grid file has no number for that "
        "article.",
    "Last-year hold & colour cap":
        "Holds back colours that sold badly last year so we don't push dead stock, "
        "and limits how many colours a finished (READY) article can spread into.",
    "Sell-through & eligibility":
        "Turns last year's sell-through into a simple Yes / Maybe / No listing "
        "decision, and sets how much sales history a colour needs before we trust it.",
    "Round-robin reclaim":
        "After the first pass, takes stock back from stores that only got a part-pack "
        "(a NO) and re-offers it as whole packs to stores that can actually use it.",
    "Size-gap reconstruction":
        "Adds back size-group demand (INFANT / JR / SR in kids) that the Oracle view "
        "leaves out. Note: this can re-add demand for stock a store already holds — "
        "turn it off if the view is fixed.",
}


def group_help() -> dict:
    return dict(GROUP_HELP)


BY_PATH = {s["path"]: s for s in SCHEMA}


# ---------------------------------------------------------------- helpers ----
def _set(d: dict, path: str, value) -> None:
    keys = path.split(".")
    for k in keys[:-1]:
        d = d.setdefault(k, {})
    d[keys[-1]] = value


def _get(d: dict, path: str, default=None):
    for k in path.split("."):
        if not isinstance(d, dict) or k not in d:
            return default
        d = d[k]
    return d


def defaults() -> dict:
    out: dict = {}
    for s in SCHEMA:
        _set(out, s["path"], s["default"])
    return out


def coerce(spec: dict, value):
    """Validate + convert one value to the schema type. Raises ValueError."""
    t = spec["type"]
    label = spec["label"]
    if t == "bool":
        if isinstance(value, bool):
            return value
        if str(value).strip().lower() in ("true", "1", "yes", "y"):
            return True
        if str(value).strip().lower() in ("false", "0", "no", "n"):
            return False
        raise ValueError(f"{label}: expected true/false")
    if t == "choice":
        if value not in spec["choices"]:
            raise ValueError(f"{label}: must be one of {', '.join(spec['choices'])}")
        return value
    try:
        v = float(value) if t == "float" else int(float(value))
    except (TypeError, ValueError):
        raise ValueError(f"{label}: '{value}' is not a number")
    if "min" in spec and v < spec["min"]:
        raise ValueError(f"{label}: must be at least {spec['min']}")
    if "max" in spec and v > spec["max"]:
        raise ValueError(f"{label}: must be at most {spec['max']}")
    return v


def merge_valid(raw: dict | None) -> dict:
    """defaults + every known, valid key from `raw`. Unknown/invalid keys are
    ignored (a hand-edited JSON must never stop a step script from starting)."""
    out = defaults()
    for s in SCHEMA:
        v = _get(raw or {}, s["path"], None)
        if v is None:
            continue
        try:
            _set(out, s["path"], coerce(s, v))
        except ValueError:
            pass
    return out


def load_params(path: Path = PARAMS_PATH) -> dict:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    return merge_valid(raw)


def validate_all(raw: dict) -> dict:
    """Strict version for the Parameters page: raises ValueError on the first
    bad value, so a typo is reported instead of silently reverting to default."""
    out = defaults()
    for s in SCHEMA:
        v = _get(raw or {}, s["path"], None)
        if v is None:
            continue
        _set(out, s["path"], coerce(s, v))
    return out


def save_params(params: dict, path: Path = PARAMS_PATH) -> None:
    clean = validate_all(params)
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(clean, indent=2), encoding="utf-8")
    tmp.replace(path)


def schema_for_ui() -> list[dict]:
    return copy.deepcopy(SCHEMA)
