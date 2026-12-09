# 3.1.0 adaptive PDF layout candidate

The live workflow defaults to adaptive after successful private regression run 48266863332 (commit 21acb1efdce8138c75f1aa7e51e0e371df921f28). The local CLI default remains strict. In adaptive mode only,
a changed ruled-table grid may be reanchored when its first row has the same
complete five-column header as page one, and its first data row explicitly
identifies the group and pair. A pending clipped group prevents reanchoring.
All other document and semantic checks still apply.

The independent TTGT_LAYOUT_MODE workflow variable accepts strict or adaptive.
The CLI accepts --layout-mode with the same values. A mode change invalidates
the cached parser key. With guarded subject matching, adaptive mode reports
parserVersion 3.1.0. Strict mode retains 3.0.3. Legacy subject matching with
adaptive layout reports 3.1.0-layout-legacy. No replacement payload schema
changes. A failed revalidation preserves the last verified revision.

Default activation requires public generated-PDF integration checks,
all five private real-document regressions and the frozen 20-PDF corpus
through adaptive mode. All passed in the integration gate. Do not expose private fixtures in PR workflows.
Rollback uses TTGT_LAYOUT_MODE=strict on the next authorized live check;
published history is retained. No additional requests to the official source.
