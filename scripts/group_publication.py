"""Build a candidate group-scoped snapshot; not wired into production yet."""
from collections import defaultdict

from scripts.resolve import Review, data_bytes, digest
from scripts.additional_teachers import PREFIX

FORMAT = 1


def build_group_snapshot(reference, document, overrides, issues, source_sha, teachers=()):
    """Fail closed for document-wide or unattributable problems.

    Only complete group snapshots are usable. The legacy resolver still owns
    the meaning of individual overrides. This builder never invents them.
    """
    base, slots = reference.base_on(document)
    eligible = {group for group, _ in base}
    expected = defaultdict(set)
    row_groups = {}
    blocked = defaultdict(set)
    for row in document.rows:
        number = row['row']
        if number in row_groups:
            raise ValueError('duplicate_document_row')
        try:
            group = reference.unique('group', row['group'])[1]
            slot = 'pair:' + str(int(row['pair']))
        except (Review, ValueError):
            raise ValueError('unattributable_document_row') from None
        if group not in eligible:
            raise ValueError('unknown_group_scope')
        row_groups[number] = group
        expected[group].add(slot)
        if slot not in slots or (group, slot) not in base:
            blocked[group].add('missing_base_slot')

    if not row_groups:
        raise ValueError('empty_document')

    for issue in issues:
        numbers = issue.get('rows', [issue.get('row')])
        if not numbers or any(number not in row_groups for number in numbers):
            raise ValueError('document_wide_review')
        for number in numbers:
            blocked[row_groups[number]].add(issue['code'])

    by_group = defaultdict(dict)
    for override in overrides:
        group, slot = override['groupId'], override['slot']
        if group not in eligible or slot not in expected[group]:
            raise ValueError('unexpected_override_scope')
        if override['date'] != str(document.date) or slot in by_group[group]:
            raise ValueError('invalid_override_identity')
        by_group[group][slot] = override

    teacher_records = {t['id']: t for t in teachers}
    groups = []
    used_teachers = set()
    for group in sorted(eligible):
        if set(by_group[group]) != expected[group]:
            blocked[group].add('unresolved_group_slots')
        if blocked[group]:
            groups.append(dict(groupId=group, status='under_review',
                               reviewCodes=sorted(blocked[group]), overrides=[]))
            continue
        verified = [by_group[group][slot] for slot in sorted(by_group[group])]
        extra = {identity for override in verified for lesson in override['lessons']
                 for identity in lesson['teacherIds'] if identity.startswith(PREFIX)}
        if not extra <= teacher_records.keys():
            raise ValueError('missing_additional_teacher')
        used_teachers.update(extra)
        groups.append(dict(groupId=group, status='verified', reviewCodes=[], overrides=verified))

    body = dict(formatVersion=FORMAT, baseVersion=reference.version,
                date=str(document.date), week=document.week, sourceSha256=source_sha,
                status='partial' if blocked and any(g['status']=='under_review' for g in groups) else 'verified',
                groups=groups,
                additionalTeachers=[teacher_records[t] for t in sorted(used_teachers)])
    return dict(body, revision=digest(data_bytes(body)))
