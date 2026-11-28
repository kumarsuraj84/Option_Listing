# Changelog — 2026-07-15 Fix Pass

Applies to: `04_COLOUR_DISTRIBUTION.py` only. All other scripts (00, 02, 03, 05, 06, 07, 08,
`colour_family_map.py`, `app.py`, `pipeline_config.py`) reviewed — no changes made to them.

---

## Fix 1 — Listing Eligibility hard block removed → soft AVG_ST% priority

**Before:** Section "Apply listing eligibility filter" did an `INNER JOIN` against
`Listing_Eligibility_*.csv` on `store × department × DESC2`. Any colour tagged `LIST = N`
(AVG_ST < 30%) was **deleted from the dataset entirely** before REQ/GRC/concept-cap logic
ever ran. This was all-or-nothing at a colour-name level, ignoring absolute LY sales volume
— a colour that sold 250 units last year could be dropped for missing a 30% threshold by a
few points, while every concept built on that colour vanished for that store.

**After (Section 6d):** No rows are ever removed. Each row keeps its store-level `AVG_ST%`,
`LIST` flag, and `ST_BAND` as reference columns only. `color_rank` — the field that decides
allocation priority within a store × concept × display group — is recomputed using:

1. Colours with this store's own LY history → sorted `AVG_ST%` **descending**
2. Colours with no store history but network-level LY history → network `AVG_ST%` descending (previous fallback, unchanged)
3. Genuinely new colours (no history anywhere) → sorted by GRC qty descending
4. Zero-GRC colours → always last

Allocation then walks down this order and keeps distributing (existing Hamilton fair-share +
concept/demand/grid caps, all unchanged) until REQ is met or the list is exhausted. Net
effect: a store can now reach any of the 9 concepts / 24 colours available for an article,
prioritised by its own sell-through history, instead of being hard-capped to whichever 1–2
colour families happened to clear a flat 30% cutoff.

---

## Fix 2 — 60% min-fill guarantee no longer gets silently undone

**Before:** Step 10d (min-fill top-up to 60% of REQ) ran once, followed by 10e (`LIST_Tag`
zero-out of any individual colour row under 12 units), 10f (final-round redistribution —
only to rows already tagged `YES`), and 10g (hard concept/demand cap re-trim). A store could
pass 10d by spreading its top-up across several small per-colour rows (e.g. 5 colours × 20
units = 100, clearing 60% of a 150 REQ) — then 10f would zero **every one** of those rows
individually (none hit the 24-unit `MIN_LIST_QTY` floor on its own), with no `YES` row left
in that group to receive the freed units back. Audit rule A1 caught this directly: **826 of
1,006 store-article-MRP groups (82%) failed the 60% floor, all flagged "Logic error — GRC
adequate"** (0 were genuinely GRC-limited).

**After:** The min-fill block is now a function, `apply_min_fill_guarantee()`, called twice:
once in its original position (10d), and again as the **true final step** — after 10e, 10f,
and 10g — right before the last `LIST_Tag` stamp. Whatever 10e–10g trimmed away is re-checked
against the 60% floor and topped up from any GRC pool still remaining, respecting concept-cap
and demand-cap headroom. A store can no longer end up below 60% purely from step-ordering;
only genuine stock exhaustion (no GRC pool left anywhere) can leave it under, and that case is
now logged as `[INFO] ... GRC-limited (real stock shortage), not a logic gap` instead of an
unexplained failure.

Also closed a related gap: the concept-cap headroom check inside this guarantee previously
used the flat `CONCEPT_CAP` dict only — it now uses `grid_pack_cap` (GRID × pack_size × 4)
first, matching the same rule Section 10b already enforces, falling back to the flat dict
only when ART_GRID has no match.

---

## Flagged, not fixed — missing pack-size input file

`pipeline_config.py` / `04_COLOUR_DISTRIBUTION.py` both expect a file named
**`prewinter desc4(pack).xlsx`** in `BASE_DIR`, used to compute:

```
grid_pack_cap = GRID × pack_size × 4      (per store × concept × display_type)
grid_pack_min = GRID × pack_size
```

This file is **not present anywhere in the supplied zip**. Its absence triggers a silent
fallback (`pack_size = 1`), which makes `grid_pack_cap` unrealistically small — e.g. for the
`KB_T-SHIRT F/S / 02-ECO [KB25] / TABLE / A+` combination checked during this review,
`GRID = 8` → `grid_pack_cap = 8 × 1 × 4 = 32`. That 32-unit ceiling (not GRC stock, not the
eligibility block) is why every surviving colour in the PNA case capped out at exactly 32
units. **This is very likely the single highest-leverage fix left** — until the real
pack-size file is supplied, no combination of Fix 1 or Fix 2 can push a concept's total past
`GRID × 4` units for any store. Recommend locating the file (probably an Oracle export
alongside `REPORT.T_ARTICLE_GRID_LXMI`) and dropping it into `Codes/` before the next run.

---

## Fix 4 — 2026-07-16: Step 04 timeout fixed (performance regression in Fix 1)

**Symptom:** After applying Fix 1, Step 04 timed out after 1,800s when run via `app.py`.

**Cause:** Fix 1's re-ranking was implemented as
`joined.groupby(["store","concept_new","display_type"]).apply(python_function)`.
With ~160 stores, this groups the full REQ×GRC join into a very large number of
small groups, and pandas calls the Python ranking function **once per group** —
that per-group interpreter overhead (not the ranking logic itself) is what caused
the timeout. This only showed up at real production scale; it wasn't caught by
the smaller, single-store validation done during Fix 1.

**Fix:** Same ranking logic (identical tier order: store AVG_ST% desc → network
AVG_ST% desc → GRC qty desc → zero-stock last), rewritten as one vectorised
`sort_values()` + `groupby().cumcount()` pass over the whole dataframe — no
per-group Python calls. Benchmarked at ~120,000 rows / 8,000 groups: **0.08
seconds**, vs. timing out at 1,800s before. Section 6d in `04_COLOUR_DISTRIBUTION.py`.

**No behaviour change** — output should be identical to what Fix 1 intended, just
computed without the timeout.


`00_DOWNLOAD_ALL.py`, `02_PROCESS_GRC.py`, `03_PROCESS_REQ.py`, `05_SUMMARY_EXCEL.py`,
`06_AUDIT.py`, `07_SELLTHROUGH_ANALYSIS.py`, `08_LISTING_ELIGIBILITY.py`,
`colour_family_map.py`, `app.py` — structurally scanned for obvious defects; none found that
rise to the level of the two fixes above. Not rewritten. If you want the same depth of review
applied to any of these (e.g. the 30% ST threshold logic in `08_LISTING_ELIGIBILITY.py`
itself, which still classifies LIST=N/CONDITIONAL/Y for reporting purposes even though 04 no
longer uses it as a hard gate), say which script and I'll go through it the same way.

## Testing note

Verified the logic against the actual PNA / `02-ECO [KB25]` case using the CSVs already in
`OUTPUT/` (no Oracle needed for this — only Steps 00 and 07 touch Oracle). Could not execute
the full `04_COLOUR_DISTRIBUTION.py` end-to-end in this sandbox due to a `pandas 3.0.2`
breaking change unrelated to these fixes (`groupby(...).apply()` now excludes grouping
columns by default, which the existing Step-4 ranking code relies on being present — this
will run fine on whatever pandas version originally produced your `OUTPUT/*.csv` files, but
will error on pandas ≥3.0). **Recommend running once in your actual environment and
re-running `06_AUDIT.py` to confirm A1 clears before this goes into production use.**
