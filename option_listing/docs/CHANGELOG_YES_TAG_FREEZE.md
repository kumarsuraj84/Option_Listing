# AW26 Prewinter (MAIN) — Fix Pack 7 : YES-tag + Colour-Family Freeze

Full zip, ready to unzip and run. The uploaded pipeline already had Fix Packs 1–4;
this adds **Hotfix 6** (empty-GRC guard) and the **YES-tag / colour-family freeze**
you asked for.

---

## 1. What you hit, and why 05 failed

```
STEP 04 — OK        GRC loaded : 0 rows   ->  NO GRC ROWS, no output file written
STEP 05 — FAILED    FileNotFoundError: No ColourDist_Final_*.csv
```

Step 04 was **right** to exit — no stock, nothing to allocate. But 05 and 06 still
treated a missing file as a crash, so a correct outcome looked like a failure.

**Fixed:** 05 and 06 now detect the same condition and exit **0** with a plain
message. The whole chain is now quiet on a no-stock day instead of red.

---

## 2. The freeze — what was built

New stage **6b** in `04_COLOUR_DISTRIBUTION.py`, fed by `PREV_ALLOCATION_*.csv`
(new **Q2a3** fetch in `00` from `REPORT.T_CLR_CONCEPT_AW26_V1`).

| Rule | Behaviour |
|---|---|
| **1. Colour freeze** | A row already `LIST_TAG='YES'` keeps what it had and does **not** compete for this run's stock |
| **2. Family freeze** | If **any** colour of a family was YES, the **whole family** freezes — WHITE was YES, so **OFF WHITE gets nothing new** |
| **3. REQ reduction** | `store_MRP_req` drops by what frozen rows already received, so this cycle chases only the **true remaining** need |

Frozen rows are excluded by setting `allocated='N'` — every downstream stage
(allocator, gpm top-up, min-fill, round-robin, family-cycle) already gates on
`allocated=='Y'`, so that one flag covers all of them.

---

## 3. **The family rule was a no-op as normally written — read this**

The obvious key for "same family" is `store + concept_new + colour_family`. On your
data that key does **nothing**, because `concept_new` **embeds the colour name**:

```
KB_T-SHIRT F/S|BOBS|NON_TABLE|TWINKLE|HUD|LYCRA|OFF WHITE|15-TW|03-REGULAR [KB25]|549|10-15 YRS
                                                  ^^^^^^^^^ the colour is inside the concept
```

One concept therefore always resolves to exactly **one** colour, and rule 2
collapses into rule 1.

Measured on your 2026-08-03 data:

| Family key | Groups | With >1 colour | Max colours |
|---|---|---|---|
| `store + concept_new + colour_family` | 40,796 | **0** | 1 |
| `store + article + mrp + sz_grp + display + colour_family` | 24,810 | **8,201** | 6 |

So the key ships as **`FREEZE_FAMILY_KEY = "article"`** — which is what the rule
actually means: WHITE and OFF WHITE are two colours of the **same article**, so a
YES on one satisfies the family.

**Live result:** `10,199` colour-frozen **+ 8,064 sibling colours frozen**. With the
concept key those 8,064 would have been zero and you would have re-allocated stock
into families already satisfied — silently, with no error.

---

## 4. Two bugs found in my own code during testing

**a) Index-bound mask.** The freeze first tracked frozen rows as a boolean mask.
Later stages re-merge and reset the index, so the mask silently pointed at the
wrong rows: 10,199 frozen rows read back as **4,596** at output time. Now stamped
as **columns** (`freeze_status`, `_freeze_qty`) which travel with their rows
through every merge. Counts now reconcile exactly.

**b) Double-subtracted demand.** If the Oracle record has **no SZ_GRP**, the merge
copies the same `_prev_qty` onto every size-group row. Grouping by `sz_grp` would
subtract those units **once per size group** — a previous 120 stripping 120 from SR
*and* 120 from JR, erasing demand never fulfilled. Now each previous allocation is
counted **once** and **apportioned across size groups by REQ share**. Both paths
tested.

---

## 5. Config — `pipeline_config.py`

```python
FREEZE_ENABLED     = True       # False = full from-scratch re-allocation
FREEZE_FAMILY_KEY  = "article"  # "concept" makes rule 2 a no-op — see §3
FREEZE_OUTPUT_MODE = "delta"    # see below
```

**`FREEZE_OUTPUT_MODE` — get this right or you double-count shipped stock:**

| Mode | Frozen row shows | Use when |
|---|---|---|
| `"delta"` *(default)* | **0** — this cycle's dispatch only | you **APPEND** output to `T_CLR_CONCEPT_AW26_V1` |
| `"carry"` | its **previous qty** — season-to-date cumulative | you **REPLACE** that table |

Both tested. The mode is printed in the run log every time.

---

## 6. Test results

| Scenario | Result |
|---|---|
| No `PREV_ALLOCATION` (first cycle) | runs fresh, warns loudly |
| Freeze active, record **with** SZ_GRP | 18,263 rows frozen, REQ 458,274 → 301,513 |
| Freeze active, record **without** SZ_GRP | apportioned over 4,272 groups, REQ → 293,283 |
| `"carry"` mode | frozen rows carry 351,069 units; total 412,050 |
| `"delta"` mode | frozen rows 0; frozen-with-qty = **0** ✓ |
| Empty GRC → 04 → 05 → 06 | all three exit **0**, clean messages |
| Full run 04 → 05 → 06 | audit **7 PASS / 1 INFO / 1 FAIL** (A1 is stock-limited, not a code fault) |

New output column **`freeze_status`**: `ACTIVE` / `FROZEN_COLOUR` / `FROZEN_FAMILY`
— pivot on it to see exactly what the freeze held back.

---

## 7. Run order

```
python 00_DOWNLOAD_ALL.py      <- now also fetches PREV_ALLOCATION
python 02_PROCESS_GRC.py
python 03_PROCESS_REQ.py
python 04_COLOUR_DISTRIBUTION.py
python 05_SUMMARY_EXCEL.py
python 06_AUDIT.py
```

**Gate checks in Step 04:**
- `[FREEZE] previous allocation record: ...` — if it says *no PREV_ALLOCATION found*, the freeze is **off** and already-shipped stock **will be re-allocated**. Stop.
- `[FREEZE] family key = article (...)` — if this says `concept`, rule 2 is doing nothing (§3)
- `[FREEZE] output mode = delta|carry` — must match how you write to Oracle (§5)
- `[FREEZE] in output: ACTIVE=... FROZEN_COLOUR=... FROZEN_FAMILY=...` — the two frozen counts must match the freeze-time line above

---

## 8. One thing still worth deciding

`FREEZE_OUTPUT_MODE` is a genuine business choice I cannot make for you: it depends
on whether your load into `T_CLR_CONCEPT_AW26_V1` is an append or a replace. The
default (`delta`) assumes **append**. If your load actually replaces the table,
switch to `carry` before the next cycle — otherwise every previously shipped unit
disappears from the record.
