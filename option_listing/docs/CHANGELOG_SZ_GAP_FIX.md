# AW26 Prewinter — Fix Pack 2 : SZ_GRP Gap Reconstruction

**Reported case:** Store **MIC**, `KB_T-SHIRT F/S | NON_TABLE | 03-REGULAR [KB25] | MRP 399`
SR REQ 120 → allocated 120. JR PBS 19 exists → **allocated 0**.

---

## 1. Root cause — MIC had no JR row at all

This was never an allocation decision. MIC's JR demand **never entered the pipeline**.

`REQ_RAW_20260731.csv`, MIC / KB25 / 399:

| SZ_GRP | MRP_PBS | MRP_SZ_PBS | REQ |
|--------|---------|------------|-----|
| SR | 139 | 120 | 120 |
| JR | — | — | **row absent** |

`139 − 120 = 19` — exactly the JR PBS you cited. The source view
`CK_A2166.V_MRP_REQ_APPS_PW` emitted only the SR row.

Step 04 allocates against REQ rows. No row → no demand → store never enters
that size group's competition, regardless of available stock. JR GRC for this
article is **1,200 units** — stock was there, MIC just wasn't a claimant.

## 2. Scale — not an edge case

Arithmetic test `MRP_PBS > Σ MRP_SZ_PBS` across the whole file:

| Metric | Value |
|--------|-------|
| store × article × MRP groups | 7,727 |
| groups with a residual | **2,774 (35.9%)** |
| PBS units invisible | **73,134** |
| stated network REQ | 464,296 |
| **REQ understated by** | **15.8%** |

Entirely in KIDS — the only division with SZ_GRP splits. The direction varies:
for MIC the JR row was missing; for AGT/APM/BKR on the same article the **SR**
row was missing.

## 3. Why JR looked empty across the pivot

Two separate things, only one of which is a defect:

| Observation | Cause | Defect? |
|---|---|---|
| MIC, JVC, DBY, CHB, PSM, CTA, BHI, PKM, NLD, PAR, MNP, KND, SBP show `-` on JR | No JR row in source view | **Yes — fixed** |
| Of 96 stores that *did* have JR demand, 92 were served with 717 of 743 units (**96.5%**) | Working correctly | No |
| JR pool capped at 717 | `DISPATCH_RATIO = 0.60` → 1,200 × 0.6 = 720 | No — by design |

So the allocation engine was fine. The **demand feed** was not.

---

## 4. Fix — `sz_gap_recon.py` (new module)

Runs in Step 03, after the sale-floor merge.

**Detection:** per store × dept × display_type × article × MRP,
`residual = MRP_PBS − Σ MRP_SZ_PBS`

**Which size group is missing** — cascading universe, most specific first:

| Level | Used for | Groups resolved |
|-------|----------|-----------------|
| `article_name + mrp` | exact match | 1,646 |
| `article_name` | same article, other price points | 444 |
| `department + display_type` | same merchandising bucket | 223 |

The universe pools **REQ ∪ GRC** size groups — inbound stock is the
authoritative statement of which sizes exist. The cascade matters: for ~26% of
gap groups the counterpart size appears nowhere at article×MRP level (usually
not yet received into GRC) and the residual would otherwise be dropped.
Verified the widest level never mixes INFANT with SR/JR.

**Split:** residual apportioned across missing size groups pro-rata by their
network `MRP_SZ_PBS` share, using largest-remainder so parts sum exactly.

**Tagging:** every synthetic row carries `req_source = "SZ_GAP_RECON"` and
`sz_gap_level`, and is written to `SZ_GAP_Recon_YYYYMMDD.csv`.

### Config — `pipeline_config.py`

```python
SZ_GAP_RECON_ENABLED = True   # master switch
SZ_GAP_HAIRCUT       = 1.0    # scale on residual; 0.8 = conservative
SZ_GAP_MIN_RESIDUAL  = 1      # ignore rounding noise
SZ_GAP_ASSUMED_STOCK = 0      # see risk below
```

---

## 5. Result

**Target case — MIC now correct:**

| SZ_GRP | colours | REQ | allocated |
|--------|---------|-----|-----------|
| SR | 10 | 120 | 120 |
| **JR** | **6** | **19** | **19** ✅ |

**Recovery:** 2,313 rows rebuilt, **70,213 of 73,134** lost PBS units recovered
(**96%**). REQ 464,296 → 534,509 (+15.1%).
461 groups remain skipped — articles genuinely not size-split (`ALL` only).

**Network:**

| Metric | Before | After |
|--------|--------|-------|
| Allocation rows | 20,204 | 25,914 |
| Units allocated | 79,870 | **97,877 (+22.5%)** |
| Stores with JR demand (KB25/399) | 96 | **189** |
| Audit | 7 PASS / 1 INFO / 1 FAIL | 7 PASS / 1 INFO / 1 FAIL |

---

## 6. Read this before you ship

**Fixed pools mean MIC winning is someone else losing.** On KB25/399 JR the
dispatch pool stayed at 717 units while claimants went 96 → 189. Stores served
dropped 92 → 52, because `ALLOCATION_STRATEGY = "concentrate"` gives each
served store close to full REQ rather than spreading tokens.

That is the correct outcome — previously MIC could not compete at all — but
the JR distribution list **will look different** to anyone comparing against
last week. Two levers if you want the old spread back for JR:

- `ALLOCATION_STRATEGY = "fair_share"` — more stores, smaller quantities
- Raise `DISPATCH_RATIO` above 0.60 for size groups where the hold-back has no
  replenishment purpose

**Main assumption / risk:** store stock for a missing size group is unknown —
the row does not exist, so neither does its `TTL_STK_Q`. It is assumed **zero**
(`SZ_GAP_ASSUMED_STOCK = 0`), so REQ = full residual PBS. Where a store *does*
hold that size, REQ is overstated by the stock on hand. Mitigations: audit CSV
lists every synthetic row; `SZ_GAP_HAIRCUT` scales the residual down.

---

## 7. Deployment

```
1. Copy sz_gap_recon.py + store_grade_util.py  ->  Codes\
2. Overwrite pipeline_config.py, 00, 02, 03, 04
3. python 00_DOWNLOAD_ALL.py
4. python 02_PROCESS_GRC.py
5. python 03_PROCESS_REQ.py     <- watch the [SZ-GAP] lines
6. python 04 -> 05 -> 06
```

**Gate checks after Step 03:**
- `store_grade : source=STORE_MASTER (...)` — if `source=none`, stop
- `[SZ-GAP] ... REQ 464,296 -> 534,509` — the uplift should land near +15%.
  A sudden jump to +40% means the view changed; re-inspect before shipping.

---

## 8. Escalate to IT — the real fix

Ask for `V_MRP_REQ_APPS_PW` to **emit a row per SZ_GRP with `REQ = 0`** rather
than omitting the row. Absence and zero are not the same thing: zero is a
statement, absence is a hole. Once that lands, set
`SZ_GAP_RECON_ENABLED = False` and this module becomes a reconciliation check
rather than a dependency.

Supporting evidence for the ticket: `SZ_GAP_Recon_SAMPLE.csv` — 2,313 rows the
view should have produced and did not.

### Standing weekly check

Add to your Monday routine — one line, catches source-view regressions early:

```python
g = req.groupby(["STORE_NAME","DEPARTMENT","DISPLAY_TYPE","ARTICLE_NAME","MRP"]) \
       .agg(pbs=("MRP_PBS","max"), sz=("MRP_SZ_PBS","sum"))
gap_pct = (g.pbs - g.sz).clip(lower=0).sum() / req.REQ.sum() * 100
# baseline 15.8% on 2026-07-31. Trending up = view degrading.
```
