# Baseline review evidence — 28 November 2026

Basis: owner-supplied ZIP; our previous preview at `ea7f405` used as a comparison.
No upstream Git SHA was available. No live Oracle/full-pipeline/production UAT run.
All 36 Python files passed syntax parsing. No automated test files were bundled
in the source archive. The following 11 synthetic probes were executed directly
against isolated functions without querying Oracle.

| ID | Scenario | Observed baseline behavior | Required improvement / interpretation |
| --- | --- | --- | --- |
| R01 | Demand 18, pack 12 | Assigns 24; demand closes at -6 | Nearest-pack rounding is documented legacy behavior but conflicts with strict demand ceilings |
| R02 | Demand 24; A Black, A White, B Black each available | A receives 12+12; B receives 0 | Explicit first-option coverage before extra colors |
| R03 | Same shared MC key has values 12 and 24 | Separate private budgets permit 36 assigned | Reject/quarantine inconsistent requirement data |
| R04 | GRC 2,000; sufficient demand/grid | Module 9 assigns 2,000 | Final engine does not independently enforce 80% eligible release |
| R05 | Listing OPTION_QTY 12; final maximum 60 | Module 9 assigns 60 | Decide one authoritative quantity handoff; currently listing quantity is informational |
| R06 | Duplicate store-barcode rows, each maximum 12 | Each row gets 12; business key gets 24 | Validate unique keys and cumulative business-level ceilings |
| R07 | Minimum 2 packs, maximum 1 pack | Gives 1 pack | Reject invalid MIN/MAX instead of lowering the minimum |
| R08 | Blank option-listing tag | Row still allocates | Distinguish unmatched/unevaluated from approved listing decisions |
| R09 | MRP requirement zero; normal article-level formula | Allocates 12 using BAR/MC/ARTICLE constraints | Historical replay needs MRP parent demand as a binding ceiling; legacy policy is conditional |
| R10 | Color-independent option key; Black YES12, White NO0 | Module 8 collapses to highest quantity and joins YES onto both colors | Canonical product and color join grain must be separated |
| R11 | Receipt +100 and reversal -20 | Intake drops reversal and retains 100 rather than net 80 | Reversals must be represented in stock accounting |

The default config was used for Module 9's filters/grid fields. Most probes use
a minimal explicit MC+barcode requirement formula to isolate allocation behavior;
R09 uses the shipped eligible-quantity policy. Thus these probes demonstrate
reachable behavior, not its frequency in real production inputs.

## Useful functionality to preserve

Multiple requirement-engine replicas, configurable filters, rule/query editors,
MIN/MAX first-round/top-up mechanics, round balances, row journeys, parameter
history and requirement archives provide a stronger integration workbench than
our previous preview.

Recent listing changes found in code include frozen-quantity pool subtraction,
shared demand headroom during top-ups, minimum-fill eligibility filtering,
date/site/barcode receipt uniqueness and zero-quantity listing protections.
These are not a complete historical ledger; some documentation predates the fixes.

## Material policy and architecture differences

- Module 9 serves store/department/display groups by fixed FILL_RATE order and
  barcode rows by remaining eligibility. It has no option/family/color coverage loop.
- Listing and final allocation use different stock windows/quantity decisions.
  Listing uses 85% PLANNED in shipped parameters; final allocation accepts full GRC.
- READY is now excluded and its separate phase disabled in the uploaded listing
  config. This conflicts with the earlier READY x2 owner discussion and needs an
  explicit policy decision before a change.
- One global representative color per family is not a per-store feasible-choice
  mechanism or the later optional sibling-color expansion policy.
- The main listing GRC query ignores its computed selected-date filter and uses a
  rolling 365-day window. Current SYSDATE and winter scopes cannot simply be reused
  as a January historical snapshot.
- No daily replay controller, complete reserve ledger or operational requirement
  carry-forward exists. Shared fixed-name intermediates and latest-by-mtime reads
  do not establish consistent run lineage.
- DESC4 pack units in the final allocator and prepack/size-set units in listing
  require a validated mapping. Barcode maxima do not inherently cap a whole color.
- Snapshot support is partial: several helpers only snapshot final/sorted files,
  and exceptions in archival helpers can be swallowed.

## Reproduce

From the repository root, with the Python dependencies available:

```bash
python tools/review_probes.py
```

This reports baseline observations; it is not a passing acceptance suite. The P1
task must add independent business-rule assertions and convert failures into
fixed, permanent regressions. Generated results go under ignored `output/review/`.
The source engine is called directly; Module 8's pure join and the intake helpers
are extracted from their AST to avoid running module/Oracle startup code.
