"""Audit canonical IDs against a pinned Android seed. Never invent or publish IDs."""
import argparse
from collections import defaultdict
from datetime import date
import json
from pathlib import Path
import re
import unicodedata
import zipfile

from scripts.resolve import KINDS, base_version, digest
from scripts.semester_calendar import load_calendar, week_on
from scripts.academic_calendar import AcademicCalendar, load as load_academic
from scripts.semester_source import audit, index
from scripts.semester_pdf import require
from scripts.verify_semester_fixture import APK_SHA, APK_SIZE, BASE_VERSION, normalize_teacher

FIXTURE_DAY = '2026-12-08'


def key(kind, name):
    text = ' '.join(unicodedata.normalize('NFC', name).split())
    if kind == 'teacher':
        return normalize_teacher(text)
    if kind == 'room':
        return re.sub(r'\s+', '', text)
    return text


def load_seed(apk):
    require(apk.stat().st_size == APK_SIZE and digest(apk.read_bytes()) == APK_SHA, 'unexpected APK')
    with zipfile.ZipFile(apk) as archive:
        seed = json.loads(archive.read('assets/flutter_assets/assets/schedule_seed.json'))
    require(seed['formatVersion'] == 1 and base_version(seed) == BASE_VERSION, 'incompatible Android base')
    return seed


class Catalog:
    def __init__(self, seed):
        self.by_name = {}
        self.by_key = {}
        self.by_id = {}
        for kind, field in KINDS.items():
            rows = seed[field]
            names = {row['name']: row for row in rows}
            ids = {row['id']: row for row in rows}
            require(len(names) == len(ids) == len(rows), 'duplicate canonical catalog entries')
            normalized = defaultdict(list)
            for row in rows:
                require(isinstance(row['name'], str) and bool(row['name'].strip())
                        and isinstance(row['id'], str) and bool(row['id']), 'invalid canonical catalog entry')
                normalized[key(kind, row['name'])].append(row)
            self.by_name[kind] = names
            self.by_key[kind] = normalized
            self.by_id[kind] = ids

    def match(self, kind, name):
        if name in self.by_name[kind]:
            return self.by_name[kind][name], 'exact'
        rows = self.by_key[kind].get(key(kind, name), [])
        if len(rows) == 1:
            return rows[0], 'normalized'
        return None, 'ambiguous' if rows else 'unknown'


def reconcile(candidate, seed, *, approved=None):
    approved = approved or {}
    entries = index(candidate)
    catalog = Catalog(seed)
    matches = {kind: {} for kind in KINDS}
    unresolved = {}
    groups = {}
    group_courses = {group: doc['course'] for doc in candidate['courses'] for group in doc['groups']}

    def resolve(kind, name):
        if name in matches[kind]:
            return matches[kind][name]
        if (kind, name) in approved:
            row = catalog.by_id[kind].get(approved[kind, name])
            require(row is not None, 'approved mapping target missing')
            reason = 'approved'
        else:
            row, reason = catalog.match(kind, name)
        if kind == 'group' and row is not None and row.get('course') != group_courses[name]:
            row, reason = None, 'course_mismatch'
        if row is None:
            unresolved[kind, name] = reason
            return None
        identity = row['id']
        matches[kind][name] = identity
        return identity

    for group in candidate['groups']:
        groups[group] = resolve('group', group)
    mapped = {}
    failed = 0
    for (group, week, weekday, pair), lessons in entries.items():
        group_id = groups[group]
        if group_id is None or lessons is None:
            failed += 1
            continue
        result = []
        complete = True
        for lesson in lessons:
            subject = resolve('subject', lesson['subject'])
            teacher = resolve('teacher', lesson['teacher'])
            room = resolve('room', lesson['room'])
            if None in (subject, teacher, room):
                complete = False
                continue
            result.append((subject, (teacher,), (room,), lesson['subgroup']))
        if not complete:
            failed += 1
            continue
        position = (group_id, week, weekday, f'pair:{pair}')
        require(position not in mapped, 'two candidate groups resolved to one canonical position')
        mapped[position] = result
    summary = {
        'baseVersion': base_version(seed),
        'matchedEntities': {kind: len(values) for kind, values in matches.items()},
        'unresolvedEntities': {kind: sum(k == kind for k, _ in unresolved) for kind in KINDS},
        'resolvedCells': len(mapped), 'unresolvedCells': failed,
        'publicationReady': False,
    }
    return mapped, unresolved, summary


def fixture_slot_comparison(mapped, seed):
    terms = [t for t in seed['semesters'] if t['from'] <= FIXTURE_DAY <= t['through']]
    require(len(terms) == 1, 'ambiguous fixture semester')
    term = terms[0]
    expected = {}
    for slot in seed['baseSlots']:
        if slot['semesterId'] != term['id'] or slot['weekday'] > 5 or not slot['slot'].startswith('pair:'):
            continue
        position = (slot['groupId'], slot['week'], slot['weekday'], slot['slot'])
        require(position not in expected, 'duplicate canonical fixture position')
        expected[position] = [(l['subjectId'], tuple(l['teacherIds']), tuple(l['roomIds']), l.get('subgroup'))
                              for l in slot['lessons']]
    return {'expectedCells': len(expected), 'matchedCells': sum(mapped.get(k) == v for k, v in expected.items()),
            'extraCells': len(mapped.keys() - expected.keys())}


def verify_calendar_anchor(seed):
    terms = [t for t in seed['semesters'] if t['from'] <= FIXTURE_DAY <= t['through']]
    require(len(terms) == 1, 'ambiguous fixture semester')
    day = date.fromisoformat(FIXTURE_DAY)
    anchor = date.fromisoformat(terms[0]['firstWeekMonday'])
    expected = ((day - anchor).days // 7) % 2 + 1
    calendar = load_calendar()
    require(week_on(day, calendar) == expected, 'provisional calendar disagrees with Android anchor')
    return {'scope': calendar['scope'], 'from': calendar['from'], 'through': calendar['through'],
            'fixtureWeek': expected, 'lastWeek': week_on(date.fromisoformat(calendar['through']), calendar)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--apk', type=Path, required=True)
    args = parser.parse_args()
    candidate = json.loads(args.candidate.read_bytes())
    seed = load_seed(args.apk)
    mapped, unresolved, report = reconcile(candidate, seed)
    report['calendar'] = verify_calendar_anchor(seed)
    annual = AcademicCalendar(load_academic())
    report['annualCalendar'] = annual.compare_groups(row['name'] for row in seed['groups'])
    require(report['annualCalendar'] == {'matchedGroups': 76, 'onlyInAnnualCalendar': ['П-4-1'],
                                        'missingFromAnnualCalendar': []}, 'annual calendar group inventory changed')
    fixture = audit(candidate)['fixtureComparison']
    if fixture and all(row['semanticIdentical'] for row in fixture):
        report['fixtureSlots'] = fixture_slot_comparison(mapped, seed)
        slots = report['fixtureSlots']
        require(slots['expectedCells'] == slots['matchedCells'] and slots['extraCells'] == 0,
                'canonical IDs differ from Android fixture')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if unresolved or report['unresolvedCells']:
        raise SystemExit(2)


if __name__ == '__main__':
    main()
