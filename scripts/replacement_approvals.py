"""Explicit, revision-bound approvals for a wrong printed pair number.

Approval is repository configuration reviewed by the operator. No automatic
approval, no issue-comment commands, no change to the original source bytes.
"""
from dataclasses import replace
from datetime import date
import json
from pathlib import Path
import re

from scripts.resolve import Review, data_bytes, digest, original_ids, original_pair_candidates

APPROVALS = Path(__file__).resolve().parents[1] / 'reference/replacement-approvals.json'
FIELDS = {'documentSha256', 'baseVersion', 'date', 'row', 'group', 'printedPair',
          'confirmedPair', 'rowSha256', 'reason'}


def validate(value):
    if (not isinstance(value, dict) or set(value) != {'formatVersion', 'approvals'}
            or type(value['formatVersion']) is not int or value['formatVersion'] != 1
            or not isinstance(value['approvals'], list) or len(value['approvals']) > 1000):
        raise ValueError('invalid replacement approvals schema')
    seen = set()
    for entry in value['approvals']:
        if not isinstance(entry, dict) or set(entry) != FIELDS:
            raise ValueError('invalid replacement approval fields')
        if not all(isinstance(entry[k], str) for k in FIELDS - {'row','printedPair','confirmedPair'}):
            raise ValueError('invalid replacement approval types')
        if (not re.fullmatch(r'[0-9a-f]{64}', entry['documentSha256'])
                or not re.fullmatch(r'[0-9a-f]{64}', entry['rowSha256'])
                or not re.fullmatch(r'sha256:[0-9a-f]{64}', entry['baseVersion'])
                or date.fromisoformat(entry['date']).isoformat() != entry['date']
                or not re.fullmatch(r'[А-ЯЁA-Z]{1,6}-\d{1,2}-\d{1,3}', entry['group'])
                or type(entry['row']) is not int or not 1 <= entry['row'] <= 10000
                or any(type(entry[k]) is not int or not 1 <= entry[k] <= 99
                       for k in ('printedPair','confirmedPair'))
                or entry['printedPair'] == entry['confirmedPair']
                or not entry['reason'].strip() or len(entry['reason']) > 500):
            raise ValueError('invalid replacement approval value')
        identity = (entry['documentSha256'], entry['row'])
        if identity in seen:
            raise ValueError('duplicate replacement approval')
        seen.add(identity)
    return value


def load():
    return validate(json.loads(APPROVALS.read_bytes()))


def row_hash(row):
    return digest(data_bytes(row))


def apply(reference, document, sha, approvals):
    """Return a corrected copy and audit records; reject stale active approvals.

    A correction applies only to a single non-continuation row, with the exact
    reviewed original subject/teacher in the confirmed slot. All other resolver
    validation still runs after this function, including duplicate slot checks.
    """
    validate(approvals)
    selected = [a for a in approvals['approvals'] if a['documentSha256'] == sha]
    if not selected:
        return document, []
    base, dateslots = reference.base_on(document)
    rows = [dict(r) for r in document.rows]
    audit = []
    # Work against the original printed rows so one approval cannot free a
    # position for another or hide a duplicate/change in the source.
    original_rows = document.rows
    targets = set()
    for entry in selected:
        if entry['baseVersion'] != reference.version or entry['date'] != str(document.date):
            raise Review('manual_approval_context_mismatch')
        matches = [(i,r) for i,r in enumerate(original_rows) if r['row'] == entry['row']]
        if len(matches) != 1:
            raise Review('manual_approval_row_mismatch')
        i, row = matches[0]
        if (row['group'] != entry['group'] or row['pair'] != str(entry['printedPair'])
                or row_hash(row) != entry['rowSha256'] or row.get('continuation', False)):
            raise Review('manual_approval_row_mismatch')
        _, group = reference.unique('group', row['group'])
        source = 'pair:' + row['pair']
        target = f"pair:{entry['confirmedPair']}"
        if (group, source) not in base or source not in dateslots:
            raise Review('manual_approval_source_missing')
        for other in original_rows:
            if other is row:
                continue
            if group in reference.ids('group', other['group']) and other['pair'] in (row['pair'], str(entry['confirmedPair'])):
                raise Review('manual_approval_slot_collision')
        if (group, target) in targets:
            raise Review('manual_approval_slot_collision')
        # It must still be a genuine unresolved original match at printed slot.
        try:
            original_ids(reference, base[group, source], row['original'])
        except Review as exc:
            if str(exc) != 'original_not_uniquely_identified':
                raise Review('manual_approval_original_mismatch') from exc
        else:
            raise Review('manual_approval_not_required')
        candidates = original_pair_candidates(reference, base, dateslots, group, source, [row])
        if entry['confirmedPair'] not in candidates:
            raise Review('manual_approval_target_mismatch')
        rows[i]['pair'] = str(entry['confirmedPair'])
        targets.add((group, target))
        audit.append(dict(entry))
    return replace(document, rows=rows), sorted(audit, key=lambda a:a['row'])
