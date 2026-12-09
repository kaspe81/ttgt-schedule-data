# 3.0.2.3 — semantic guard (experimental)

The 3.0.2.2 candidate preserved previous baseline accepts, including 268
labeled false accepts on altered real-word titles. Apply a single veto to
every proposed identity, including legacy accepts. A complete informative
word of at least five letters already present in the catalog cannot be
silently discarded or interpreted as a different word. Compare token
multiplicity. Exact names, format/homoglyph equivalence and explicitly
verified aliases keep priority; reviewed contextual spellings remain
context-bound. Veto means review, never a new identity.

This is a lexical safety rule, not semantic understanding. Different
grammatical forms can be legitimate; blocking one is a conservative
decision requiring evidence, not proof the source is erroneous. Exact
catalog matches with inconsistent real-world context require a separate
policy. The 12,600 frozen tests measure defined synthetic labels only.
Report attribution of legacy false accepts, residual errors, and any loss
of previously correct positives. Never suppress a failed evaluation.

A separate trusted-main workflow executes the full guarded candidate in a
temporary process against all five private real-document regressions and
twenty deterministic synthetic PDFs, including exact expected publication
payloads, original-pair approval, and unchanged cells. No production import,
real source requests, live state writes, or Android changes. If a valid
official spelling is blocked, investigate before changing rules or
activating this candidate. All three suites run even if one fails.
