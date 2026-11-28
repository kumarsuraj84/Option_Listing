# AW26 Prewinter — Fix Pack 4 : Supply Phase (PLANNED first, READY 100%)

**Ask:** PLANNED pehle distribute ho, READY baad me. READY 100% distribute ho sakta hai.
DESC6_FILTER me ye filter hai; READY ke alawa sab PLANNED.

Both rules implemented and wired through every stage.

---

## 1. Source of truth

`DESC6_FILTER` on GRC: **PLANNED 165 rows, READY 50 rows**. The `READY` token
inside `concept_new` and the `DESC6_FILTER` value were cross-checked on all GRC
rows — **zero mismatches**. So either source gives the same answer.

New helper `phase_of()` prefers the `DESC6_FILTER` column when present and falls
back to the `concept_new` token, so the phase resolves correctly whichever file
carries it. The result is stamped once as `supply_phase` and every downstream
stage reads that one column.

---

## 2. Rule 1 — READY dispatches 100%

Previously both phases used the flat 60/40 split. Now the ceiling is per phase.

```python
SUPPLY_PHASE_ORDER      = ["PLANNED", "READY"]
DISPATCH_RATIO_BY_PHASE = {
    "PLANNED": 0.60,   # 60% distribute / 40% hold
    "READY":   1.00,   # full dispatch — nothing to hold back
}
```

Every pool computation is now `grc_qty × phase_ratio`, not `grc_qty × DISPATCH_RATIO`.
That covers the main allocator, `grid_pack_min` top-up (10c-2), min-fill (10d),
the round-robin reclaim (10f), and the family-cycle stage.

**Effect:** dispatch pool grew **109,176 → 115,187** (+6,011 — exactly the 40%
previously held back on READY's 14,996 units).

The `--dispatch-ratio` CLI flag now overrides **PLANNED only**; READY stays at
whatever the config says. Passing `--dispatch-ratio 0.5` no longer silently
throttles READY.

---

## 3. Rule 2 — PLANNED claims the REQ budget first

`store_MRP_req` is a **single budget shared across every concept** of an
article × MRP × size × display type. Whichever phase is processed first claims
it. So "PLANNED pehle" is enforced by making phase the **first sort key**, not a
separate pass:

| Stage | Order now |
|-------|-----------|
| Main concentrate allocator | `_phase_ord` → `mc_req` desc → `ly_st` desc |
| grid_pack_min top-up (10c-2) | `_phase_ord` → `mc_req` desc → `color_rank` |
| Min-fill 60% (10d) | `_phase_ord` → `color_rank` |
| Round-robin reclaim (10f) | never-served store → `_phase_ord` → `mc_req` → `color_rank` |
| fair_share allocator | pre-sorted by `_phase_ord` |

READY only ever sees the REQ budget PLANNED did not consume.

---

## 4. Result

```
Dispatch ratio  : PLANNED=60%  READY=100%
Phase order     : PLANNED -> READY  (earlier phase claims store REQ budget first)
Supply phase    : PLANNED=17,488 rows @ 60%   READY=8,426 rows @ 100%

By supply phase (allocation order: PLANNED -> READY):
  PLANNED  GRC 167,034  x60%  = pool 100,220  |  dispatched 91,978 (91.8% of pool)  |  listable 83,856
  READY    GRC  14,996  x100% = pool  14,996  |  dispatched  8,123 (54.2% of pool)  |  listable  6,387
```

| Metric | Before | After |
|--------|--------|-------|
| Dispatch pool | 109,176 | **115,187** |
| Total dispatched | 97,828 | **100,101** |
| READY dispatched | 5,850 | **8,123 (+39%)** |
| PLANNED dispatched | 91,978 | 91,978 (unchanged) |

Audit: **7 PASS / 1 INFO / 1 FAIL** — same as before, no regression.

---

## 5. Be straight about what the ordering did *this run*

**PLANNED's numbers did not move.** That is not a bug — it means PLANNED was not
being crowded out by READY in this dataset to begin with.

Measured: only **189 of 5,115** store × article × MRP × size groups have PLANNED
and READY competing for the same REQ budget. Within those, the contested budget
is 8,947 units and only **76.9%** is consumed — so in most contested groups there
was enough REQ for both. **24 groups** fully exhaust their budget; those are the
only ones where sort order actually decided a winner today.

So the ordering is a **guarantee for future runs**, not a change you will see in
this week's output. It matters the moment READY GRC grows or REQ tightens — which
is exactly when you would not want to discover the rule was missing.

The number you *will* see this week is READY's +2,273 units from the 100% ceiling.

---

## 6. Audit A7 rewritten — it was too loose to catch this

Old A7 compared **network total dispatched vs total GRC**. That passes even when
one colour ships 300% of its pool, offset by others shipping nothing. With two
different ceilings in play it would have been actively misleading.

New A7 binds **per colour pool, per phase**: `dispatched <= grc_qty × phase_ratio`,
across 130 pools, and prints the phase split. It now names the worst breaching
pools when it fails.

```
A7 Pool Ceiling  : PASS  (130 pools checked)
                   PLANNED: 91,978/100,191 (92% of pool)
                   READY: 8,123/14,996 (54% of pool)
```

---

## 7. Output

`ColourDist_Final_*.csv` now carries a **`supply_phase`** column — pivot on it
directly instead of parsing the `READY` token out of `concept_new`.

---

## 8. Deployment

```
1. Copy round_robin_reclaim.py, sz_gap_recon.py, store_grade_util.py -> Codes\
2. Overwrite pipeline_config.py, 00, 02, 03, 04, 06
3. python 00 -> 02 -> 03 -> 04 -> 05 -> 06
```

**Gate checks in Step 04:**
- `Dispatch ratio : PLANNED=60%  READY=100%`
- `Supply phase : PLANNED=... READY=...` — if READY shows 0 rows, `DESC6_FILTER`
  did not come through; the phase silently collapsed to all-PLANNED
- `A7 Pool Ceiling : PASS` in Step 06 — the real guard on the 60/40 rule

---

## 9. Open question for you

READY dispatched only 54.2% of its now-100% pool. The binding constraint is no
longer the ratio — it is **store REQ headroom**, most of which PLANNED has already
claimed by design.

If you want READY moving faster, the ratio is not the lever any more. The real
question is whether READY stock should be allowed to fill REQ that PLANNED cannot
currently cover — i.e. should READY top up *unmet* PLANNED demand rather than
waiting behind it? That is a merchandising decision about substitutability, and
it would be a different rule from the one implemented here. Tell me which way you
want it and I will wire it.
