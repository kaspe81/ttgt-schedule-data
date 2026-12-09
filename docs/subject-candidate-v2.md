# 3.0.2.2 experimental subject candidate

The previous strict resolver and shadow results are preserved for comparison.
New proposals are evaluated only for unresolved, nonambiguous subject titles.
Known printed teachers and an existing group/subject are mandatory. Direct
group assignments have priority; a substitute teacher must teach the same
subject in the same term and course. A course-only match requires stronger
text evidence. The entire title is aligned, in order, with at most two
character edits, known acronyms, and explicit prefixes. Never skip arbitrary
words or use the teacher alone. An existing complete catalog word is not
silently treated as a typo. All catalog titles compete before context is used,
including candidates in other groups. Close global competitors abstain.

No production import, approval changes, or publication. Workflow reads the
same pinned historical reference and verifies the exact frozen 10k corpus
fingerprint. The prior calibration/holdout split has already been observed;
this is a frozen regression, not a new blind holdout. A separate challenge
generates extra-letter, mixed insertion/transposition, substitute-teacher,
unsupported-teacher and changed-real-word inputs with unique input keys,
excluding original spellings and collisions. The challenge sizes are caps,
with actual counts reported; no duplication to meet a quota. Negative labels
are deliberately defined abstention cases, not real-world estimates of how
often an unfamiliar teacher is valid. Compare baseline, previous hybrid and
new candidate; preserve all errors and report any additional wrong identities
or false accepts. A red candidate workflow must not affect live updates.
Thresholds are experimental; no guarantee of perfect matching on real sheets.
