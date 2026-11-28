# Allocation enhancement roadmap

Status: baseline imported; implementation phases not started.
Owner direction: enhance the uploaded Piyush application independently in this
repository. Preserve useful data engines and product features.

## Target behavior

Receipts become eligible once at the configured rate (80% for the requested
replay). An explicit outer option loop distributes each option across eligible
stores. Every assignment consumes shared requirement, color/barcode stock and
grid allowance. Available options receive first-coverage opportunities before
additional family and color expansion. All state carries across arrival days.

## P0 — Baseline and rules inventory (this change)

Deliverables: exact archive import, preserved parent history, provenance, review
findings, reproducible diagnostics, Claude instructions and this roadmap.

Gate: all 77 imported files match the ZIP before documentation changes; Python
syntax and structured-data checks pass; the static XLSX opens successfully.

## P1 — Quantity correctness and regression safety

Scope:

- Convert the 11 review scenarios into executable regression cases with explicit
  owner-rule expectations and separate legacy-behavior observations.
- Validate unique supply and allocation keys, consistent shared requirement
  values, positive pack sizes, nonnegative integer pack limits and MIN <= MAX.
- Replace upward demand rounding with a pack-safe quantity that cannot exceed
  remaining demand, remaining eligible stock or remaining grid allowance.
- Reject inconsistent shared requirement values instead of creating row-private
  budgets. Make missing/unknown listing decisions explicit.
- Define the listing/final-allocation handoff: quantities and flags must reference
  one authoritative assignment plan. Do not simply cap each barcode by a repeated
  color-level OPTION_QTY, which would multiply its budget across size barcodes.
- Protect the configured eligible pool at final allocation. Keep holdback separate
  from reserve and preserve receipt reversals in stock accounting.
- Add independent reconciliation and machine-readable failures.

Gate: no demand/stock/grid overspend, partial qualifying colors, duplicated budgets
or zero-quantity YES listings in covered cases. Invalid inputs fail clearly.
No Oracle formula changes or full UI rewrite are required for this gate.

## P2 — Canonical identities, constraints and distribution kernel

Scope:

- Map canonical option/product IDs separately from legacy concepts, allocation
  planning groups, families, colors, barcodes and size sets.
- Fix joins at their validated grain; include department/MRP/display/size keys
  where necessary. Reject ambiguous mappings instead of collapsing to highest qty.
- Resolve DESC4 versus prepack meaning and barcode versus color grid ceilings;
  store minimum, maximum and cumulative usage as separate fields.
- Implement option-first distribution across stores, followed by family expansion
  and sibling-color expansion. Build full color packs across their required size
  components atomically; do not confuse a scalar minimum with size completeness.
- Unify option/store/family/color priority configuration with stable tie-breaks.
  Distinguish high-demand and low-fill store policies and record the chosen one.
- Choose a feasible family color for each eligible store; avoid a globally chosen
  representative stranding another color's usable stock without an explained rule.
- Keep operational planning and historical actual-sales demand as separate providers.

Gate: tested examples show broader option coverage than color-first behavior,
respect all constraints, preserve deterministic ordering and explain uncovered
targets. Document that a greedy policy is not a global optimality guarantee.

Policy decisions to settle before affected behavior changes: READY inclusion and
multiplier; canonical product identity; exact pack/grid units; optional extras;
priority precedence. Continue independent engineering work while flagging these.

## P3 — Immutable runs and daily historical replay

Scope:

- Introduce a run manifest with source hashes, extraction times, code revision,
  policy version and explicit upstream artifacts. Replace latest-file inference.
- Persist opening/closing stock, supply lots, listing state, grid use, requirement
  balances and allocation/consumption events. Isolate concurrent runs.
- Initialize February-May 2026 actual net sales units once at store × department ×
  MRP; retain monthly detail and reconcile finer constraints to this parent budget.
- Replay every date from 1 January through 15 February 2026, inclusive (46 days).
  Use only receipts available by each date. Process no-receipt days consistently.
- Parameterize date/season/warehouse scopes and historical rule selection. Do not
  use current SYSDATE queries or today's master status without a disclosed basis.
- Preserve receipt corrections and carried stock. Add checkpoints, idempotent
  ingestion and crash-safe resume. Apply the 80% release once, with deterministic
  cumulative/fractional rounding so source-row splitting cannot change totals.
- Report opening-stock/listing assumptions; do not invent historical snapshots.

Gate: all 46 dates complete and reconcile independently from persisted events.
Uninterrupted and resumed runs agree. Repeated input does not duplicate receipts,
assignments or set-offs. Missing critical real data produces a blocked/partial
status, never a fabricated complete replay.

## P4 — Operational listings, reserves and replenishment

Scope: persistent listing lifecycle; assigned/initial-dispatch/store-reserve split;
transactional commitments; reserve consumption; cancellation/release/reassignment;
warehouse separation; downstream integration and operational reconciliation.

Gate: assignment is counted once against demand; dispatch from reserve does not
consume demand twice; concurrent requests cannot spend the same stock; historical
replay remains isolated from operational tables. Confirm the reserve split first.

## P5 — Business workflow, explainability and exports

Preserve and improve the existing rule editors, filters and journey screens.
Present scope -> data validation -> demand -> policies -> preview -> exceptions ->
accepted plan/export. Add option/store/day drill-downs, source/policy context,
before/after balances, coverage stages, unallocated reasons and scenario comparison.

Export a workbook covering assumptions, monthly demand, daily GRC, allocation
events, daily set-offs, store-option listings, family/color coverage, residual stock,
exceptions and reconciliations. Distinguish network options from store-option
counts and barcode rows. Never show demo quantities as actual results.

Gate: screens and exports agree with ledger events; practical desktop/mobile flows
are verified; each uncovered option and unused stock balance has an explanation.

## P6 — Scale and controlled operational pilot

Reduce unnecessary full barcode × store cartesian products, repeated dataframe
copies and shared CSV overwrites. Index/scope data, reuse immutable snapshots and
recompute affected stages. Keep cancellation/progress reliable. Pin tested runtime
dependencies, add CI and exercise representative 200+ store / barcode / 46-day loads.

Gate: measured runtime/memory and failure recovery, no reconciliation failures and
a controlled real-data pilot. No production rollout follows automatically from a
synthetic test or a static review.

## Conservation rules

1. Opening eligible stock + new eligible release + signed adjustments = assignment
   + closing eligible stock, with release rounding tracked explicitly.
2. Original requirement = cumulative assigned + remaining requirement.
3. Opening daily requirement - today's assignment = closing daily requirement.
4. Cumulative store-option-color usage <= its validated grid maximum.
5. Each qualifying color satisfies its minimum and required size composition.
6. General holdback, store reserve, unassigned eligible stock and dispatched stock
   are distinct balances and must not be double-counted.

## Implementation order and handover

Start with P1 regression/validation in `docs/CLAUDE_NEXT_TASK.md`; do not implement
the whole roadmap in one unreviewable change. P2 and P3 form the first historical
pilot together with P1. P4 operational transactions follow explicit policy/data
confirmation. P5/P6 can progress where independent of unresolved business rules.

For every phase record code changes, exact tests, before/after examples, data
basis, reconciliation, known limits and whether commit/push/deploy was authorized.
