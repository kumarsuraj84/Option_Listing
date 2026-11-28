# AW26 Prewinter — Fix Pack 3 : Round-Robin Reclaim of Stranded LIST_Tag=NO Units

**Ask:** NO-tag rows ki qty ko round-robin chala kar dobara distribute karo, un stores me
jahan requirement hai — jab tak 60% tak possible ho aur sab criteria match kare.

**Built and shipped.** Plus the measurement that says how far this can actually go, and why.

---

## 1. Problem confirmed

`LIST_Tag = YES` only when `Final_allocate_qty >= grid_pack_min` (GRID × PREPACK).
Below one pack → NO: store gets the goods but cannot build a display, yet those
units still consume the colour's 60% dispatch pool.

Measured before the fix:

| Metric | Units | % of pool |
|--------|-------|-----------|
| Dispatch pool (60% of GRC) | 109,176 | 100% |
| Distributed | 97,877 | 89.6% |
| — of which **listable (YES)** | 87,045 | **79.7%** |
| — of which **stranded (NO)** | 10,832 | 9.9% |

1,638 rows held stranded units; 18,221 rows sat at zero.

---

## 2. What was built — `round_robin_reclaim.py`

Replaces the previously **DISABLED** stage 10f.

Each round:
1. **RECLAIM** — every NO row with qty > 0 is zeroed, units return to that colour's pool
2. **REPLACE** — candidates get offered **exactly one full pack**, priority-ordered
3. **REPEAT** — until nothing more can be placed, or the YES target is hit

### Whole packs only — this is the load-bearing rule

A give happens only when the **full** `grid_pack_min` fits inside every constraint.
A partial give would land below one pack, re-tag the row NO, and the next round would
reclaim it again — the loop would oscillate and never converge. Because every give
lands at or above one pack, placed rows are always YES and can never be reclaimed.
Termination is guaranteed: the pool is finite and strictly decreases.

### Constraints enforced on every give (unchanged)
`colour dispatch pool (60/40)` · `store_MRP_req` · `CONCEPT_CAP[grade]` · `allocated=Y` · `not ly_hold`

### Priority order
1. Stores with **zero** allocation on that article — the "sabhi stores ko distribution" objective
2. `mc_req` descending
3. `color_rank` ascending

### Order bug found and fixed
The reclaim initially ran **before** 10g cap enforcement, which then trimmed its
whole-pack placements back below `grid_pack_min` — re-creating the exact NO rows it
had just cleared. **10g now runs first**; the reclaim enforces both caps itself.

### Second bug found
The 10g demand-cap **verification** grouped by `store × article × mrp × display_type`
without `sz_grp`, while the cap itself enforces per `sz_grp`. It was summing SR+JR
against one size group's REQ and reporting **632 phantom violations**. Fixed → now
`Demand hard-cap VERIFIED`.

---

## 3. Result

| Metric | Before | After | Δ |
|--------|--------|-------|---|
| Listable (YES) units | 87,045 | **89,142** | **+2,097** |
| YES as % of dispatch pool | 79.7% | **81.6%** | +1.9pp |
| Stranded (NO) units | 10,832 | **8,686** | −2,146 |
| Converged in | — | **2 rounds** | — |

**Your target case — `03-REGULAR [KB25] / 399 / JR`:**

| | Dispatched | YES | NO | Listable stores |
|---|---|---|---|---|
| Original (your screenshot) | 717 | 540 | **177** | — |
| After reclaim | 717 | **693** | **24** | 70 |

NO units on that line dropped **177 → 24**.

---

## 4. Why it stops at +2,097 — the number that matters

The engine now reports its own blockers. Of 19,859 candidate rows in round 1:

| Blocker | Rows | What it means | Fixable by redistribution? |
|---------|------|---------------|---------------------------|
| **Store REQ < 1 pack** | **5,567** | The store's *entire* requirement for that article×MRP×size is smaller than one prepack | **No — structural** |
| Colour pool < 1 pack | 7,864 | Freed units are fragmented across colours; can't move BEIGE stock into BLACK | No — physical |
| Demand headroom used | 6,254 | Store already at its full REQ from other colours | No — correct behaviour |
| Concept cap | 0 | — | — |

**The single biggest lever is not redistribution — it is that `grid_pack_min`
(GRID × PREPACK) exceeds many stores' whole requirement.** Round-robin cannot
manufacture demand that isn't there.

---

## 5. The one lever that moves the structural blocker

`RR_TREAT_FULL_REQ_AS_LISTABLE` — when a store's entire requirement is below one
pack, meeting that **full requirement** counts as listable.

This restores the "Full REQ met" path that was **deliberately removed** from LIST_Tag
by an earlier business decision. It changes *what counts as listable*, not just how
units move — so it ships **OFF**, and it is your call, not the pipeline's.

Measured both ways on the same data:

| | Dispatched | YES units | NO units | Listable rows | Listable stores |
|---|---|---|---|---|---|
| **A — default (OFF)** | 97,828 | 89,142 | 8,686 | 6,229 | 221 |
| **B — full-REQ rule ON** | 97,800 | **91,578** | **6,222** | **6,744** | **223** |

On your target line `KB25 / 399 / JR`:

| | YES | NO | Listable stores |
|---|---|---|---|
| A | 693 | 24 | 70 |
| **B** | **717** | **0** | **78** |

Scenario B takes that line to **zero stranded units**. The trade: you are accepting
sub-pack displays in small stores. Merchandising call.

---

## 6. Config — `pipeline_config.py`

```python
RR_RECLAIM_ENABLED            = True   # master switch
RR_MAX_ROUNDS                 = 10     # safety stop; converges in 2-4
RR_TARGET_YES_SHARE           = 1.0    # 1.0 = run until nothing more places
RR_RESTORE_UNPLACEABLE        = True   # leftovers go back to original rows
RR_TREAT_FULL_REQ_AS_LISTABLE = False  # <- the lever in section 5
```

**`RR_RESTORE_UNPLACEABLE`** — units that can't form a pack anywhere:
- `True` (default): handed back to the rows they came from. Physical dispatch preserved; those rows stay NO.
- `False`: left in the 40% hold-back. Higher YES share, lower total dispatch.

---

## 7. Outputs

- `RoundRobin_Log_YYYYMMDD.csv` — per round: units reclaimed, units placed, YES share, and a blocker breakdown. This is your weekly diagnostic; if `blocked_req_below_pack` climbs, the prepack sizing is drifting away from store-level demand.

---

## 8. Deployment

```
1. Copy round_robin_reclaim.py -> Codes\  (plus sz_gap_recon.py, store_grade_util.py
   if Fix Packs 1-2 are not already deployed)
2. Overwrite pipeline_config.py, 00, 02, 03, 04
3. python 00 -> 02 -> 03 -> 04 -> 05 -> 06
```

**Gate checks in Step 04:**
- `[10g] Demand hard-cap VERIFIED` — should now appear (was 632 phantom violations)
- `Reclaim result : N round(s) — converged` — if it says `max_rounds reached`, the whole-pack invariant has been broken by a later edit; investigate before shipping
- `Listable (YES) : ... -> ...` — the uplift should be positive every run

---

## 9. Recommendation

Ship **Scenario A** (current default) this week — it is a pure efficiency gain with
no rule change, and it already takes your JR line from 177 stranded units to 24.

Take **Scenario B** to merchandising as a separate decision with the numbers in
section 5. The real question it forces is upstream of allocation: **is
GRID × PREPACK correctly sized for C and D grade stores?** 5,567 rows where one
prepack exceeds a store's entire requirement suggests the pack is built for A-grade
volumes and pushed down the grade ladder unchanged. Fixing prepack sizing at source
would beat any redistribution logic — it removes the stranding instead of recovering
from it.
