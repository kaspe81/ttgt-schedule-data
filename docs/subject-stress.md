# 3.0.2.1 — deterministic subject stress benchmark

10,000 distinct inputs (term/group/teacher/printed text), from the exact
historical production reference with aliases. 7,000 known-source positives:
deletion, transposition, two deletions, prefixes, prefix+typo, Latin
homoglyphs, and substitutions by a known teacher teaching the same subject
on the same course but not in this group. 3,000 negatives: invented content
words (2,000) and dropped informative words (1,000). Negative labels mean
the experiment requires abstention, not that every real abbreviated title
with a missing word is invalid. No automatic labels derived from resolver
outputs. Collision screening excludes mutations shared across different
catalog identities, canonical titles, and explicit aliases for negatives.
Inputs are globally deduplicated.

Seed 20261209; source titles assigned deterministically to calibration
(7,000 cases) or held-out (3,000); spelling-equivalent titles share a split.
The catalog itself is available in both splits; this is a check of threshold
tuning, not a test of entirely unseen catalog identities. Report unique
inputs, corpus hash, counts per family and split, positive correct/review/
wrong identity and negative correct rejection/false accept. Existing
2.1.3 and 3.0 threshold 90/margin 12 run on identical inputs. The threshold
grid is diagnostic only; future tuning uses calibration and evaluates the
frozen holdout once, with a new independent corpus for subsequent tuning.
Generated negative/positive proportions are artificial, so no claimed
real-world accuracy. More than one variant of a subject is intentional.

Trusted-main workflow uses read-only private data, pinned historical
reference preflight, no official site requests, no uploads or writes to
live schedule. Logs are aggregate only. The test corpus is generated in
memory and reproducible; 30 original/synthetic PDFs remain separate
end-to-end regressions. No production parser behavior or thresholds change.
