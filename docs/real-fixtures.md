# Automatic real-document regression

The public parser repository deliberately excludes original replacement PDFs,
manual transcriptions and the historical full reference. The five conditional
tests in the ordinary pull-request suite are not proof of real-PDF coverage.

A separate trusted-main workflow, Real document regression (private fixtures),
runs on every push to main and manually. It must not be enabled on pull-request
code or publish files/artifacts. The five specific tests must execute without
skips to pass. Missing files, missing read access, changed archive hashes, a
wrong historical base, errors or skips fail the workflow. The existing live
publication workflow is independent until this setup has been verified.

## One-time setup

1. Create a PRIVATE repository kaspe81/ttgt-schedule-tests with a main branch.
   Put the unchanged original archive PDFs in archive/ (filenames are not
   significant; their exact SHA-256 hashes are in tests/fixtures/archive_cases.json).
2. Put the original PDF of 4 December 2026 in official/2026-12-04.pdf, the
   original independently checked 1 December transcription in
   official/2026-12-01-transcript.json and the original independently checked
   app comparison snapshot in official/2026-12-01-snapshot.json. Do not create
   replacements for these two JSON files using the parser being tested.
3. Create a fine-grained GitHub token restricted to that private repository,
   Contents read-only. Save it as TTGT_FIXTURE_READ_TOKEN in the Actions
   secrets of ttgt-schedule-data. Never paste the token into chat or Git.
4. Trigger Real document regression (private fixtures) on main. The exact
   archive test is independent of the four official regressions.

Existing TTGT_REFERENCE_1..5 and checksums reconstruct the approved historical
reference without copying it to the public repository. Before rotating those
secrets, store the exact historical reference in the private repository as
official/reference.json. Its SHA-256 must be
a9eb8d03c4774a9237c69ebea0c30f9d6e5e02a5d82ab80b87914193f7dbaa8f.
The workflow will prefer that file and never accept a different reference
for these historical tests. It does not expose the reference or assertion
contents in public output.

Local diagnosis may use the existing documented environment variables and
unittest commands, against the same immutable originals. Do not regenerate
expected data merely to make a failing test pass. Extend the archive only
with independently reviewed expected extraction/semantic results.

The new workflow is a separate check, not a proof of pre-merge or live
publication gating. After its first fully successful run, connect it to the
trusted release gate; do not disrupt current publication while the private
inputs are absent.
