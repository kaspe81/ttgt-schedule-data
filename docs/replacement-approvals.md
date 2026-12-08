# Manual replacement approval (2.1.3)

The operator may confirm a wrong printed pair number in `reference/replacement-approvals.json` through a reviewed commit/PR to main. No approval is created by this release. Issue comments, issue closure and candidate suggestions are not authorization. Obtain confirmation from an authoritative timetable/dispatcher before creating an entry.

Copy the exact PDF SHA-256, baseVersion, date, row number, group, printed pair, confirmed pair, and row SHA-256 from the diagnostic report. The row hash is SHA-256 of canonical parsed source row JSON (including printed group, pair, subject, change and room). Include a brief reason explaining the confirmation. Example schema (placeholders, not a valid approval):

```json
{"formatVersion":1,"approvals":[{"documentSha256":"<64 hex>","baseVersion":"sha256:<64 hex>","date":"YYYY-MM-DD","row":32,"group":"А-4-1","printedPair":1,"confirmedPair":4,"rowSha256":"<64 hex>","reason":"Confirmed by dispatcher"}]}
```

The same PDF revision and reference base must match. A new PDF revision ignores old approvals and is parsed normally. A changed base or row for the approved PDF blocks publication. Only a single standalone row with an independently recognized original subject and teacher, a genuine original-match failure, and a confirmed candidate pair in the same group/day can be corrected. Existing changes at either source or destination block correction. No automatic correction, skipping, subject invention or partial publication. The full normal resolver runs afterwards; any remaining issue prevents publication. Approval changes invalidate the parser cache. Successful applications are recorded in the existing source-state audit; public replacement JSON schema and original PDF hash remain unchanged. The source PDF is never edited. To process an approved document, run existing live workflow on main or use next scheduled run. Removing an approval does not automatically retract previously published history: the ordinary last-verified-data policy remains, and a correction/withdrawal requires separate review.

Current 9 December case remains unapproved. No Android changes.
