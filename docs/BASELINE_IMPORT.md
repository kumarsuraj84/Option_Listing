# Independent development baseline — 28 November 2026

## Source

- Owner-supplied archive: `allocation-option-listing-main.zip`.
- Source repository identified by the owner:
  https://github.com/piyushgupta-ck/allocation-option-listing
- ZIP SHA-256:
  `f2fe554d85e51d798d32f475d9feece7dbaf81bfd39e8bb176c9a6061a086b4a`.
- Archive contains 77 regular files, including the static allocation-grid XLSX.
- No upstream Git commit SHA was available in the archive. Do not claim this
  snapshot represents an identified upstream commit or its subsequent changes.

The first import commit preserves all 77 files byte-for-byte at the repository
root. The following documentation commit adds project instructions, the roadmap,
review probes and a README entry point. No allocation formula, policy setting,
Oracle query, UI logic or static grid is changed during the import.

## Earlier application

The earlier preview application remains reachable through Git history at:
`ea7f405360d25f01063ce26dea2e7f9a88483577`.

The import commit is a descendant of that main revision; it does not force-push
or erase history. Its active tree replaces the previous preview layout with the
uploaded application. This avoids mixing two unrelated `app` entry points,
dependency sets and frontend structures in one active application.

Our development repository is https://github.com/kumarsuraj84/Option_Listing.
This is an independent continuation of the supplied snapshot. No change is made
to Piyush's repository.

## What the baseline actually contains

- A Flask application with nine modules in the current code (the original README
  still describes an earlier four-module stage).
- Several requirement engines and configurable system/manual filters.
- A legacy color-distribution/listing pipeline under `option_listing/`.
- A separate final barcode allocation engine in `pipeline/allocation.py`.
- Rule/query editors, exports, row explanations and result comparisons.
- File-based intermediates and partial parameter/requirement archives.

This is not yet the agreed daily-arrival replay engine or a certified operational
stock/reserve ledger. Do not interpret imported changelog assertions as validation
performed by this project.

## Import validation

The review parsed all 36 Python files successfully and executed 11 isolated
synthetic diagnostic probes. It did not connect to Oracle, execute the full
pipeline, verify production quantities or perform browser UAT. The probe evidence
and limitations are in `docs/REVIEW_FINDINGS.md`.

The archive was checked for embedded credential literals before import. Runtime
credentials and operational extracts are not part of the imported archive.

## Development entry points

- Project rules: `CLAUDE.md`.
- Roadmap and phase gates: `docs/ENHANCEMENT_PLAN.md`.
- Verified defects/policy mismatches: `docs/REVIEW_FINDINGS.md`.
- First-task handover: `docs/CLAUDE_NEXT_TASK.md`.

The baseline is deliberately preserved before enhancement. Fixes must be explicit,
tested changes in later commits, not undisclosed edits to the imported snapshot.
