# Claude handover — first implementation increment

Use this task after the owner authorizes starting improvements. The baseline import
itself does not execute this task.

---

Read `CLAUDE.md`, `docs/BASELINE_IMPORT.md`, `docs/REVIEW_FINDINGS.md` and
`docs/ENHANCEMENT_PLAN.md`. Inspect the current branch and local changes before
editing. Work on a dedicated development branch for P1; preserve unrelated changes.

Our active application is now Piyush's imported Flask pipeline. Do not rebuild the
old FastAPI/React preview or discard the existing requirement/filter/UI work.

Implement the first P1 increment end to end:

1. Establish a local automated-test harness that does not contact Oracle, require
   credentials, start production jobs or alter real output folders. Read
   `tools/review_probes.py` as reproducible review evidence, not production UAT.
2. Turn the known failures into focused tests. Clearly separate tests documenting
   current behavior from acceptance tests expressing the desired behavior. Do not
   make a bad allocation the new desired result merely to obtain a green suite.
3. Add final-engine input validation: duplicate business keys, conflicting shared
   requirements, missing packs, fractional/negative pack limits and MIN > MAX.
   Fail clearly; do not clone a shared demand budget into private row budgets.
4. Fix upward rounding so quantities remain whole packs and never exceed remaining
   demand, eligible supply or cumulative maximum. A requirement of 18 with pack 12
   must not allocate 24. A color unable to meet its minimum is not a YES listing.
5. Add independent stock and requirement reconciliation and clear error results.
6. Preserve configuration/UI compatibility where practical. Record deferred P1
   work: authoritative Module 8/9 quantity handoff, 80% receipt release, reversals
   and unknown listing handling. Inspect their actual grains before changing them;
   never apply a repeated color quantity independently to every size barcode.
7. Run the changed tests and relevant checks. Report files changed, exact commands,
   before/after examples, remaining limitations and the next small increment.

Use synthetic fixtures. No Oracle source-formula redesign, live listing writes,
deployment or restart is needed. Commit/push only if authorized by the owner's
current instruction. Complete this increment rather than returning another plan.

The end goal remains the 46-day actual-sales-based arrival replay. Do not label
this first correctness increment as completion of that simulation.
