# 3.0.3 controlled replacement-subject rollout

The production pipeline has two explicit modes. Legacy (2.1.3) keeps the
old replacement subject resolver. Guarded (3.0.3) calls the tested 3.0.2.3
candidate only for replacement titles, not original titles, cancellation
targets, date/pair validation, rooms, teachers or subgroup structure.
The original legacy method is still the baseline used by all experiments.
No fallback on unexpected errors; the job fails before saving new state.

The workflow variable TTGT_SUBJECT_MODE accepts guarded or legacy. The scheduled and manual live workflow defaults to guarded after the
successful integration gate (run 48262388977, commit abfbc3dbac1e5f5eeec8f00d6267f57270e83a62).
Local Python callers and the standalone CLI still default to legacy unless
explicitly selected. An explicit repository variable overrides the workflow default. Invalid values
fail before source access. The selected mode and code are included in the
parser key, so a change requires an ordinary unconditional recheck rather
than trusting a stale HTTP 304. Public parserVersion identifies the running
mode. Aggregate decision counts are persisted with the current document and
retained on 304. Counts are attempts, not proof of committed overrides;
no private title, row or ID is added to the audit. Public replacement
payloads, manifest, and calendar schemas are unchanged.

If guarded revalidation detects an issue in an already published PDF,
including identical source bytes, retain the last verified payload and
mark that date pending. No new unverified payload is published. This is
not automatic retraction of historic data. Setting TTGT_SUBJECT_MODE=legacy
rolls back the matching policy on the next live check; already published
history is retained and only the current official document can be
re-evaluated. Correcting historical data requires a separately reviewed
operation. Do not remove the legacy mode until a later release.

The private guard workflow now exercises explicit production mode rather
than replacing the resolver method in tests. Frozen 12,600-case corpus,
all five real PDF regressions, and 20 synthetic PDF tests are required
before default activation. A green experiment is not a guarantee of
future correctness. No Android changes, extra site requests or partial
publication in this release.
