# Claude Code — Inventory_Options Listing

## Project and development baseline

This repository now develops independently from the owner-supplied ZIP of
`piyushgupta-ck/allocation-option-listing`. The active application is the Flask
application at `app.py`, with `pipeline/`, `option_listing/`, `static/` and
`templates/`. The earlier FastAPI/React preview remains in Git history at
`ea7f405360d25f01063ce26dea2e7f9a88483577`; it is reference material, not the current
application to launch or rebuild.

Read these before making changes:

1. `docs/BASELINE_IMPORT.md` — exact source, scope and validation limits.
2. `docs/ENHANCEMENT_PLAN.md` — phases, dependencies and acceptance gates.
3. `docs/REVIEW_FINDINGS.md` — verified behavior and reproducible examples.
4. `docs/CLAUDE_NEXT_TASK.md` — the first authorized development task to use
   when the owner asks you to proceed with implementation.

The baseline import and plan do not themselves authorize production execution.
Follow the owner's current task. A request for review/planning is not a request
to implement all roadmap phases. When implementation is authorized, continue
through the requested phase's code, tests and report rather than returning only
a plan. Commit, push or deploy only when authorized for that task.

## Authoritative business direction

- Distribute stock as it arrives. Use one authoritative stock, requirement and
  allocation state. Listing tags must agree with the final committed quantities.
- Pick an option, distribute it across eligible stores, then move to the next
  option. Give available options their first qualifying coverage opportunity
  before spending remaining requirement on extra families and sibling colors.
- Priority order is option coverage, additional family coverage, then additional
  colors within covered families. Option, store, family and color priority are
  separate concepts; do not silently substitute one for another.
- Every assignment immediately consumes its shared store requirement and supply.
  Do not allocate above remaining demand. Never round demand upward into an
  oversupply merely to reach a pack multiple.
- Every allocated color must independently meet the qualifying minimum and valid
  pack/size composition. Two partial colors do not make a qualifying full color.
- For the owner's requested historical replay, 80% of receipts is eligible and
  20% is general holdback. Make the rate configurable; apply it once per receipt,
  with an auditable rounding policy. General holdback is not a store reserve.
- Maintain separate minimum and maximum grid allowances at their validated
  business grain. Previous assignments consume the cumulative allowance.
- Keep option/product, family, color, barcode and pack identities separate. Do
  not assume legacy `CONCEPT_NEW` or `ALLOCATION_OPTION` is a canonical product ID.
- Preserve one parent store × department × MRP budget across relevant options and
  colors for the historical replay. Finer demand constraints must reconcile to it.
- Existing YES listings stay active and do not create duplicate new-listing counts.
  Replenishment consumes the store's reserve once; it does not consume demand twice.
- The dispatch/store-reserve split has not been finalized. Do not invent it.

## Policies requiring explicit resolution

The uploaded baseline excludes READY GRC and disables its separate phase, while
the earlier owner discussion supported READY with grid × pack × 2 minimums.
Preserve the imported behavior until a scope-specific decision resolves this;
document it prominently. Do not remove READY or restore it silently.

Similarly, establish the authoritative pack units (`DESC4` versus prepack and
size composition), grid grain, optional family/color expansion, store priority,
opening stock/listings and historical grid versions from evidence. Flag material
ambiguities rather than coding an invented commercial rule. Keep configurable
decisions in one versioned policy object.

## Historical replay specification

Demand: actual net SALES UNITS from 2026-02-01 through 2026-05-31 inclusive,
initialized once by store × department × MRP; retain monthly subtotals.

Supply replay: 2026-01-01 through 2026-02-15 inclusive, all 46 calendar days.
Consume only receipts available by each date. Carry stock, remaining demand,
listings and grid usage forward, including no-receipt days. No future receipts.
The later sales window is authorized as the retrospective demand reference, not
as an unstated future-ranking signal or an unbiased historical forecast.

Keep receipt reversals and warehouse transfers explicit. Parameterize business
dates throughout SQL and rules instead of relying on `SYSDATE`. Use an isolated
simulation run; never write replay results into operational listing/dispatch tables.

## Implementation discipline

- Preserve the useful requirement engines, filters, query/parameter editors,
  investigation screens and exports. Avoid an unrelated full rewrite.
- Before altering a formula, identify its source, grain, NULL behavior, units and
  joins. Existing documentation and changelogs can be stale; verify actual code.
- Distinguish legacy production-planning demand from the actual-sales replay
  demand provider; do not mix their calculations without an explicit policy.
- Keep pure allocation decisions testable without Oracle or Flask. Read-only
  discovery should use the provided source access; do not print credentials.
- Reject duplicate/conflicting business keys and invalid MIN/MAX values. Do not
  fix inconsistent shared demand by creating independent row budgets.
- Bind every stage to a run ID, source snapshot and policy version. Do not use
  a latest-by-mtime file as an implicit dependency. Make retries idempotent.
- Reconcile from emitted/persisted events independently of the allocator's own
  running totals. A failed reconciliation must not produce a successful run.
- Run meaningful tests for the changed phase. Existing audit workbooks are not
  a substitute for automated regression tests.
- Keep runtime outputs, exports, local databases, credentials and production
  extracts out of Git. Synthetic fixtures belong in tests.

## Phase completion report

Report the behavior changed, files touched, tests and exact commands, before/after
examples, reconciliation results, unresolved policy/data gaps and the next phase.
State clearly whether data was synthetic or real, whether Oracle was contacted,
and whether anything was committed, pushed or deployed. Never describe a synthetic
probe or a syntax check as production UAT.
