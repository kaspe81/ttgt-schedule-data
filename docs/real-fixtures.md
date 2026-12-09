# Mandatory real-document regressions

The public unittest discovery suite is independent of private documents and
contains no conditional archival skips. The trusted-main workflow **Real
document regression (private fixtures)** separately executes exactly five
mandatory offline regression tests on every main push and on manual runs.
No PDF or reference data is uploaded as a public artifact. The read-only
token TTGT_FIXTURE_READ_TOKEN reads kaspe81/ttgt-schedule-tests only.

## Sources and coverage

- Nine original PDFs (2024–2026) retain the previous exact row hashes,
  including the invalid printed weekday test.
- December 1: a new 52-row transcript was independently transcribed from the
  visible two-page original, not from the parser. All 52 positions, all
  printed fields (text typography normalized), and the actual subject,
  teacher, room and cancellation outcomes are checked against the pinned
  historical timetable. Three partial subgroup cancellations preserve the
  other lesson. Four ambiguous room labels remain unresolved.
- December 7: original clipped cells, acronym, continuation and cancellation
  assertions are retained unchanged in substance.
- December 8 replaces the unavailable December 4 PDF for the real split-pair,
  abbreviation and moved-lesson assertions.
- December 9: footer-only second page, exact approval, before/after
  publication safety, additional-teacher identity and deduplicated evidence.
  End-to-end publication of Dec 1, 7, 8, 9 is exercised in a temporary state.
  All 129 published overrides of Dec 7–9 are compared byte-for-byte against
  the pre-existing frozen server outputs in the private repository.

The lost Dec 4 original and the historical Dec 1 client override snapshot
could not be recovered. The new Dec 1 assertions are an independent
reconstruction from the PDF and the pinned base timetable from APK v1.3.3,
not a claim of recovering the original client snapshot. Previously published
server outputs are regression oracles, not independent proof of correctness.
Do not update goldens simply to make the tests pass.

Fixture files under archive/ are located by SHA-256, including the Dec 9
original. The transcript Git blob and frozen published JSON SHA-256 values
are pinned in scripts/real_fixtures.py. All required files and the historical
reference must exist and match. Missing data, changed data, any failure or
skip in the private suite is a workflow failure. A separate public workflow
success is not evidence that the five private tests ran.

Before rotating TTGT_REFERENCE_1..5, retain the exact historical reference
securely in official/reference.json of the private repository. Its
SHA-256 is a9eb8d03c4774a9237c69ebea0c30f9d6e5e02a5d82ab80b87914193f7dbaa8f.
The current reference secrets are an alternative while the hash matches.
No changes to live publication or Android are made by this test workflow.
