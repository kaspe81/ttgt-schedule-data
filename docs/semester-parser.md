# Semester parser — experimental extraction 0.1

Independent from the active replacement parser. Does not publish or mutate any state, reference, secrets, or Android release.

The supported source format is the TTGT text-layer PDF first-semester timetable for four courses, with five numbered pairs on five weekdays, a common Tuesday class hour, and white or green/red split cells. Coordinates and vector fills are extracted, the rotated day labels checked independently, and raw text retained. White cells apply to both weeks; empty cells remain explicit. Unknown fill or geometry fails closed. Unsupported lesson content is returned with lessons=null and a review entry, never as an empty period. Several teacher/room assignments within a subject remain distinct; subgroup numbers are not invented. Spelling is preserved except whitespace and teacher initial punctuation. New layouts, explicit subgroup tags, several subjects in one cell and other unsupported formats require review.

Local run (no network, original PDFs not committed):

~~~sh
python -m scripts.semester_pdf /path/{1,2,3,4}kurs_1s_26_27.pdf --output candidate.json
python -m scripts.verify_semester_fixture --pdfs /path/{1,2,3,4}kurs_1s_26_27.pdf
~~~

Reference verification downloads the pinned public Android APK 1.3.3 and independently compares normalized group/week/day/pair subject/teacher/room lists for all 3800 weekday positions using SHA-256 digests. This is separate from original PDF regression, which requires the four real PDFs locally. The fixture hashes were calculated from the locally extracted original PDFs; their raw cells and parsed fields were also compared to the existing draft JSON (3800/3800 match with teacher punctuation normalization). The originals, draft, names of roster members and actual timetable are not uploaded to this repository as new fixtures.

The candidate is not yet a production seed: no canonical ID reconciliation, semester dates, parity anchor, bell profile, practice calendar, source discovery/downloading, change detection, or publishing. Next steps: independently verify the APK comparison, define explicit normalization and review rules, and assemble versioned snapshots without altering the replacement parser. A valid candidate cannot authorize publishing by itself. Existing five skipped replacement-parser integration tests are unchanged.

## 0.2 — official source and candidate audit (first stage)

`python -m scripts.semester_source` discovers the current semester article from the official homepage menu, follows only the four explicitly labelled whole-course PDF links, verifies PDF signatures and that each downloaded PDF matches its course and academic period, and audits the complete grid. Six bounded GETs, no redirects or retries. Unknown layouts, missing or ambiguous links, duplicate courses and mismatched periods stop processing. Only aggregate counts and fixture comparison are printed; optional `--output /private/new-candidate.json` creates a new local file without overwriting existing files. Use `--previous /private/previous.json` for change counts. `--article` allows an explicit official semester article if the menu changes. A different semester is not treated as an edit of the previous semester.

The result remains a non-publishable candidate. Canonical IDs, explicit date ranges and parity, and production snapshot integration are deliberately deferred. No changes to replacements, reference secrets, published data or Android.

## 0.3 — canonical ID audit and provisional week calendar

The server calendar is a separate `week-calendar.json` metadata file generated from `reference/week-calendar.json` on normal Pages publication. It applies to all groups from 23 November 2026 (week 1) through 31 May 2027 inclusive, with continuous Monday–Sunday alternation across holidays. It is provisional, not an official term or class calendar. No second-semester lessons, practice or vacations are inferred; the first-semester dates, base version and manifest schema are not extended. Existing APK integration is deferred. The calendar anchor is independently checked against the pinned Android fixture.

`python -m scripts.semester_identity --candidate /private/candidate.json --apk /path/fixture.apk` audits canonical IDs using exact names or narrow normalization (whitespace, teacher initial punctuation, room whitespace). Unknown and ambiguous names need review; no ID is invented. Group course must agree. Parallel teacher/room assignments and unknown cells remain distinct. The independent public APK comparison verifies every cell's IDs when the candidate matches the known semester fixture. The combined CI job downloads the four official PDFs once and the pinned APK once and reuses them; only summary counts are logged. No candidate data is published. Android integration deferred until 11 December 2026.

## Annual academic calendar (2026–2027)

`reference/academic-calendar.json` is a scan transcription of the supplied 3-page annual academic calendar PDF; the SHA-256 is recorded. Extracted 77 group rows × 52 source columns (4004), 47 distinct profiles; all printed theoretical-week counts agree with the extracted activities (current control counted within theoretical weeks). Colored cells were sampled and diagonal current-control marks visually checked. Р-4-1 spans pages 2 and 3. Source week 1 is 1–7 September 2026 (Tuesday–Monday), and source week 52 is 24–31 August 2027 (8 days); do not conflate source-week indices with Monday–Sunday application parity. The annual plan includes П-4-1, which is not an Android baseline group; retain its source row without inventing an ID. Exam subject lists were not transcribed. No lesson data is included. This is the annual plan, not confirmation of individual class dates or future changes. `academic-calendar.json` is a separate Pages metadata endpoint, without modification of the semester bounds, replacement manifest or Android baseVersion. Unknown groups/dates return None, not vacation. Existing APK does not consume this endpoint yet.

## Client-facing academic period timeline

The normal publication produces `academic-periods.json`, a compact, versioned projection of the annual plan. The exact client contract is in [academic-periods.md](academic-periods.md). All 77 group calendars are available, even when a group has no lesson base. This does not publish second-semester lessons, change the existing baseVersion, or modify Android. The projection is checked against the source calendar before every publication.

## 0.4 — versioned baseline snapshot, staging only

The approved first-semester baseline is staged as a canonical JSON reference-compatible payload containing formatVersion and the existing seven reference fields (groups, subjects, teachers, rooms, semesters, bellProfiles, baseSlots). It preserves the exact Android baseVersion and original lesson/entity IDs, bell profiles and term bounds. This is not a new semester, not an arbitrary complete Flutter seed schema, and not a production reference-secret rotation. The artifact includes a content-addressed seed file and a separate manifest with its byte length, SHA-256, baseVersion, coverage and PDF/APK provenance. Private aliases, secrets, raw PDFs and unrelated APK metadata are excluded.

```sh
python -m scripts.semester_snapshot build --candidate /private/candidate.json --apk /path/fixture.apk --output /private/new-snapshot
python -m scripts.semester_snapshot verify /private/new-snapshot
```

The builder requires the pinned APK, all four approved PDF hashes and matching semantic cells, exact canonical IDs, complete pair grid and zero unresolved records. It rejects changed PDFs even when the extracted lessons match, new academic periods, missing cells and invalid or altered base checksums. The staging directory is verified before moving into place and existing destinations are not reused. Verification requires canonical serialization, a strictly derived manifest and exact file inventory. This stage uses the existing regression download, no additional official-site requests. CI uploads only the two verified snapshot files as a seven-day Actions artifact; no Pages publication, automatic activation, rollback registry or Android integration yet. Before activating new snapshots, implement version-scoped replacement references and coordinated rollback. New or changed data must never silently become the approved baseline.

## 0.5 — approved baseline publication and withdrawal

Explicitly publish the 0.4 snapshot with the existing Update TTGT replacement data workflow, main, mode `semester-publish`. No source-site request is needed: the workflow downloads the pinned public APK, rechecks its SHA-256 and the approved 0.4 output SHA-256 (d2b217ea861ad6fc8adc107e76fa2cda556a252720f16cbdc4f3096333210ec3, verified in run 48041210465). The active replacement manifest baseVersion must match the snapshot. The workflow retains the existing shared publication lock and gates. It does not publish an unapproved or new-semester base, alter the replacement reference secrets, modify existing replacement entries, or extend semester dates. State is committed before the Pages deployment, as for existing replacements; a failed deployment can be retried by bootstrap.

New namespace: `semester-snapshots/index.json` and immutable SHA-256 package directories. The index contains formatVersion, kind, active (entry or null) and available (verified package entries). Paths are relative to the Pages root; each entry includes baseVersion, academicYear, semester, bytes, sha256, manifestPath and coverage. The per-package manifest retains its original staged status as provenance; only the index declares active state. The ordinary replacement manifest is unchanged. Normal live/bootstrap publication validates and preserves this namespace, and never activates a snapshot automatically. Repeated activation is idempotent. Do not activate if the replacement base is unknown or incompatible. No public source aliases or secrets are included.

Mode `semester-rollback` withdraws the server pointer (active=null) while retaining the approved immutable package, so clients can fall back to their compatible bundled/last verified baseline, and an operator can reactivate it. This is withdrawal of the only real approved base, not yet rollback among different production semesters. Version-scoped references and new base migration remain later work. Synthetic regression tests are supplemented by an isolated read-only CI smoke test using the real pinned APK; it exercises publication, repeat activation, withdrawal, ordinary bootstrap and reactivation, checks unchanged replacement and calendar bytes, and never modifies Pages or contacts the college site. Real Pages publication/withdrawal requires a manual workflow run. The current Android app is unchanged and does not use the index yet.
