"""Assemble a reviewed second-semester candidate without changing production.

Only the 2026–27 transition from the verified first-semester baseline is
supported. The package is private staging data, not an activation manifest.
"""
import argparse
import copy
from datetime import date, timedelta
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from scripts.academic_calendar import load as load_annual
from scripts.academic_periods import build as periods
from scripts.resolve import KINDS, REFERENCE_FIELDS, Reference, base_version, data_bytes, digest, source_id
from scripts.semester_calendar import load_calendar, validate_calendar, week_on
from scripts.semester_catalog import apply
from scripts.semester_identity import Catalog, load_seed
from scripts.semester_pdf import require
from scripts.semester_source import ARTICLE, PDF, HOME, article_period, official_url
from scripts.verify_semester_fixture import BASE_VERSION

YEAR = '2026-2027'
TERM = source_id('semester', YEAR + '/2')


def verify_source(candidate):
    require((candidate['academicYear'], candidate['semester']) == (YEAR, 2),
            'only the 2026-2027 second semester is supported')
    require(type(candidate.get('formatVersion')) is int and candidate['formatVersion'] == 1,
            'unsupported candidate format')
    source = candidate.get('source', {})
    article = source.get('article')
    require(article is not None and official_url(HOME, article, ARTICLE) == article
            and article_period(article) == (YEAR, 2), 'missing official second-semester provenance')
    pdfs = source.get('pdfs', [])
    require([r['course'] for r in pdfs] == [1, 2, 3, 4], 'missing source courses')
    for row, doc in zip(pdfs, candidate['courses'], strict=True):
        url = row['url']
        require(official_url(article, url, PDF) == url
                and re.fullmatch(r'[0-9a-f]{64}', row['sha256'])
                and row['sha256'] == doc['sourceSha256']
                and row['course'] == doc['course'], 'invalid PDF provenance')
        require(doc.get('commonClassHour') == {'weekday': 2, 'afterPair': 3},
                'unsupported class hour layout')
    require(len({urlsplit(r['url']).path for r in pdfs}) == 4, 'reused course PDF')
    require(not candidate.get('reviewCount', 0), 'unresolved candidate PDF')


def regular_windows(annual):
    timeline = periods(annual)
    require(timeline['academicYear'] == YEAR, 'annual calendar year mismatch')
    return {
        name: [{'from': p['from'], 'through': p['through']}
               for p in timeline['profiles'][idx]['periods']
               if p['semester'] == 2 and timeline['kinds'][p['activity']]['regularLessonsAllowed']]
        for name, idx in sorted(timeline['groups'].items())
    }


def plan(candidate, parent, decisions, annual, parity, directory=None):
    verify_source(candidate)
    require(base_version(parent) == BASE_VERSION, 'unapproved parent base')
    validate_calendar(parity)
    require(parity['academicYear'] == YEAR, 'week calendar year mismatch')
    stage = apply(candidate, parent, decisions, directory)
    require(stage['status'] == 'staged', 'catalog approval incomplete')
    windows = regular_windows(annual)
    groups = {r['id']: r['name'] for r in stage['catalogs']['groups']}
    present = {groups[c['groupId']] for c in stage['cells']}
    occupied = {groups[c['groupId']] for c in stage['cells'] if c['lessons']}
    expected = {g for g, spans in windows.items() if spans}
    missing = sorted(expected - present)
    empty = sorted((expected & present) - occupied)
    outside = sorted(present - windows.keys())
    conflicts = sorted(occupied - expected)
    require(expected, 'no second-semester theoretical periods')
    require(not missing and not empty and not outside and not conflicts,
            'PDF and annual calendar group coverage disagree: ' +
            json.dumps({'missing': missing, 'empty': empty, 'unknown': outside,
                        'nonTheoryWithLessons': conflicts}, ensure_ascii=False))
    all_spans = [p for spans in windows.values() for p in spans]
    start = min(p['from'] for p in all_spans)
    planned_end = max(p['through'] for p in all_spans)
    end = min(planned_end, parity['through'])
    require(parity['from'] <= start <= end, 'provisional parity does not cover start')
    for term in parent['semesters']:
        require(term['id'] != TERM and term['through'] < start, 'new semester overlaps parent')
        old_day = date.fromisoformat(term['through'])
        old_anchor = date.fromisoformat(term['firstWeekMonday'])
        expected_week = ((old_day - old_anchor).days // 7) % 2 + 1
        require(week_on(old_day, parity) == expected_week, 'parity differs from parent')
    # The existing bell profile is proposed only, explicitly approved later.
    require(len(parent['semesters']) == 1, 'expected single baseline semester')
    bell_id = parent['semesters'][0]['bellProfileId']
    bells = [b for b in parent['bellProfiles'] if b['id'] == bell_id]
    require(len(bells) == 1, 'missing parent bell profile')
    bell = bells[0]
    usual = bell['usual']
    tuesday = bell['byWeekday'].get('2', usual)
    require(all(f'pair:{i}' in usual and f'pair:{i}' in tuesday for i in range(1, 6))
            and 'classHour' in tuesday and tuesday['pair:3'][1] <= tuesday['classHour'][0]
            < tuesday['classHour'][1] <= tuesday['pair:4'][0], 'incompatible bell profile')
    available = {}
    uncovered = {}
    for group in sorted(expected):
        spans = windows[group]
        available[group] = [{'from': p['from'], 'through': min(p['through'], end)}
                            for p in spans if p['from'] <= end]
        later = [{'from': max(p['from'], (date.fromisoformat(end) + timedelta(days=1)).isoformat()),
                  'through': p['through']} for p in spans if p['through'] > end]
        if later:
            uncovered[group] = later
    body = {
        'formatVersion': 1, 'academicYear': YEAR, 'semester': 2,
        'candidateSha256': digest(data_bytes(candidate)), 'catalogReviewId': stage['reviewId'],
        'catalogStageSha256': digest(data_bytes(stage)), 'parentBaseVersion': BASE_VERSION,
        'annualSha256': digest(data_bytes(annual)), 'paritySha256': digest(data_bytes(parity)),
        'proposedTerm': {'id': TERM, 'name': '2026/27, второй семестр',
                         'from': start, 'through': end, 'firstWeekMonday': parity['firstWeekMonday'],
                         'bellProfileId': bell_id},
        'plannedThrough': planned_end, 'parityThrough': parity['through'],
        'groupCoverage': available, 'beyondParity': uncovered,
        'calendarOnlyGroups': sorted(set(windows) - expected),
        'candidateGroups': len(present), 'regularGroups': len(expected),
        'sourceCells': len(stage['cells']), 'publicationReady': False,
    }
    return dict(body, planId='sha256:' + digest(data_bytes(body))), stage


def new_slot(group, week, weekday, slot, lessons):
    identity = source_id('cell', f'{YEAR}/2/{group["name"]}/{week}/{weekday}/{slot}')
    mapped = []
    for i, lesson in enumerate(lessons, 1):
        content = copy.deepcopy(lesson)
        # New term IDs are deterministic and distinct from all old IDs.
        fingerprint = digest(data_bytes(content))[:20]
        mapped.append(dict(content, id=f'{identity}:lesson:{fingerprint}:{i}'))
    return {'id': identity, 'semesterId': TERM, 'groupId': group['id'],
            'week': week, 'weekday': weekday, 'slot': slot, 'lessons': mapped}


def build(candidate, parent, decisions, annual, parity, approval, directory=None):
    p, stage = plan(candidate, parent, decisions, annual, parity, directory)
    require(approval == {'formatVersion': 1, 'planId': p['planId'],
                         'confirmExistingBellProfile': True}
            and type(approval['formatVersion']) is int
            and approval['confirmExistingBellProfile'] is True, 'stale or missing term approval')
    payload = {'formatVersion': 1, **{k: copy.deepcopy(parent[k]) for k in REFERENCE_FIELDS}}
    payload.update(copy.deepcopy(stage['catalogs']))
    payload['semesters'].append(copy.deepcopy(p['proposedTerm']))
    catalog = Catalog(payload)
    class_hour = catalog.by_name['subject'].get('Классный час')
    require(class_hour is not None, 'class hour subject missing')
    rows = []
    regular_names = set(p['groupCoverage'])
    for c in stage['cells']:
        group = catalog.by_id['group'][c['groupId']]
        # For a non-theory group the annual calendar takes precedence; do not
        # create empty lesson rows that would falsely imply available lessons.
        if group['name'] not in regular_names:
            continue
        rows.append(new_slot(group, c['week'], c['weekday'], c['slot'], c['lessons']))
    for name in sorted(regular_names):
        group = catalog.by_name['group'][name]
        for week in (1, 2):
            rows.append(new_slot(group, week, 2, 'classHour', [
                {'subjectId': class_hour['id'], 'teacherIds': [], 'roomIds': [], 'subgroup': None}]))
    require(len(rows) == 52 * len(regular_names), 'incomplete new term grid')
    rows.sort(key=lambda c: (c['groupId'], c['week'], c['weekday'], c['slot']))
    payload['baseSlots'].extend(rows)
    ids = [c['id'] for c in payload['baseSlots']]
    lesson_ids = [l['id'] for c in payload['baseSlots'] for l in c['lessons']]
    require(len(ids) == len(set(ids)) and len(lesson_ids) == len(set(lesson_ids)), 'slot or lesson ID collision')
    for field in REFERENCE_FIELDS:
        require(payload[field][:len(parent[field])] == parent[field], 'parent records changed')
    version = base_version(payload)
    require(version != BASE_VERSION, 'new base did not change')
    Reference(dict(payload, baseVersion=version, aliases={}))
    content = data_bytes(payload)
    manifest = {
        'formatVersion': 1, 'kind': 'ttgt-semester-transition', 'status': 'staged',
        'publicationReady': False, 'parentBaseVersion': BASE_VERSION, 'baseVersion': version,
        'sha256': digest(content), 'bytes': len(content), 'plan': p,
        'newSlots': len(rows), 'newLessons': sum(len(c['lessons']) for c in rows),
        'approvedMappings': stage['approvedMappings'],
        'proposedTeacherMigrations': stage['proposedTeacherMigrations'],
        'replacementMigrationRequired': True,
    }
    return {'manifest': manifest, 'seed': payload}


def verify(package, candidate, parent, decisions, annual, parity, approval, directory=None):
    require(package == build(candidate, parent, decisions, annual, parity, approval, directory),
            'transition package differs from reviewed inputs')
    return package['manifest']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('plan', 'build', 'verify'))
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--apk', type=Path, required=True)
    parser.add_argument('--decisions', type=Path, required=True)
    parser.add_argument('--extra-teachers', type=Path)
    parser.add_argument('--approval', type=Path)
    parser.add_argument('--package', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    def read(path):
        return json.loads(path.read_bytes())
    common = (read(args.candidate), load_seed(args.apk), read(args.decisions),
              load_annual(), load_calendar())
    directory = read(args.extra_teachers) if args.extra_teachers else None
    if args.mode == 'plan':
        result, _ = plan(*common, directory=directory)
        summary = result
    else:
        require(args.approval is not None, 'term approval required')
        approval = read(args.approval)
        if args.mode == 'build':
            require(args.output is not None, 'private output required')
            result = build(*common, approval, directory=directory)
            summary = result['manifest']
        else:
            require(args.package is not None, 'package required')
            result = summary = verify(read(args.package), *common, approval, directory=directory)
    if args.output:
        with args.output.open('xb') as handle:
            handle.write(data_bytes(result))
    p = summary.get('plan', summary)
    print(json.dumps({'planId': p['planId'], 'regularGroups': p['regularGroups'],
                      'sourceCells': p['sourceCells'], 'from': p['proposedTerm']['from'],
                      'through': p['proposedTerm']['through'], 'plannedThrough': p['plannedThrough'],
                      'groupsBeyondParity': len(p['beyondParity']),
                      'baseVersion': summary.get('baseVersion'), 'publicationReady': False},
                     ensure_ascii=False))


if __name__ == '__main__':
    main()
