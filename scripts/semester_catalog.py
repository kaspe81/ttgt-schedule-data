"""Review and explicitly approve semester catalog changes, without publishing.

A review binds the complete parsed candidate, parent base and optional existing
replacement teacher directory. Approved additions and aliases are staging data.
"""
import argparse
from collections import defaultdict
import copy
from difflib import SequenceMatcher
import json
from pathlib import Path
import re
import unicodedata

from scripts.additional_teachers import NAME as TEACHER_NAME, extra_id
from scripts.resolve import KINDS, base_version, data_bytes, digest, source_id
from scripts.semester_identity import Catalog, key, load_seed, reconcile
from scripts.semester_pdf import GROUP, ROOM, require
from scripts.semester_source import index


def clean_name(kind, name):
    require(isinstance(name, str) and 0 < len(name) <= 512
            and not any(unicodedata.category(c).startswith('C') for c in name),
            'invalid entity name')
    return key(kind, name)


def extras(directory, catalog):
    if directory is None:
        return {}
    require(type(directory.get('formatVersion')) is int and directory['formatVersion'] == 1
            and isinstance(directory.get('teachers'), list), 'invalid extra teacher directory')
    rows = {}
    seen = set()
    for row in directory['teachers']:
        require(isinstance(row, dict) and set(row) in ({'id', 'name'}, {'id', 'name', 'mergedInto'}),
                'invalid extra teacher record')
        name = row['name']
        identity = row['id']
        require(TEACHER_NAME.fullmatch(name) and identity == extra_id(name)
                and identity not in seen and identity not in catalog.by_id['teacher'],
                'invalid extra teacher identity')
        target = row.get('mergedInto')
        require(target is None or target in catalog.by_id['teacher'], 'invalid extra teacher merge')
        seen.add(identity)
        rows.setdefault(clean_name('teacher', name), []).append(row)
    require(all(len(items) == 1 for items in rows.values()), 'ambiguous extra teacher directory')
    return {k: v[0] for k, v in rows.items()}


def inventory(candidate):
    """Collect every entity, including lessons in not-yet-known groups."""
    cells = index(candidate)
    courses = {g: d['course'] for d in candidate['courses'] for g in d['groups']}
    records = defaultdict(list)
    for group, course in sorted(courses.items()):
        records['group', group].append({'course': course, 'group': group})
    for (group, week, weekday, pair), lessons in sorted(cells.items()):
        if lessons is None:
            continue
        for lesson in lessons:
            evidence = {'course': courses[group], 'group': group, 'week': week,
                        'weekday': weekday, 'pair': pair}
            for kind in ('subject', 'teacher', 'room'):
                records[kind, lesson[kind]].append(evidence)
    for kind, name in records:
        clean_name(kind, name)
    return records, courses


def review(candidate, seed, directory=None):
    catalog = Catalog(seed)
    additional = extras(directory, catalog)
    records, courses = inventory(candidate)
    issues = []
    for (kind, name), locations in sorted(records.items()):
        row, reason = catalog.match(kind, name)
        if kind == 'group' and row is not None and row.get('course') != courses[name]:
            row, reason = None, 'course_mismatch'
        if row is not None:
            continue
        normalized = clean_name(kind, name)
        possible = []
        # Suggestions are for human review only, never automatic mappings.
        for existing in catalog.by_id[kind].values():
            if kind == 'group' and existing.get('course') != courses[name]:
                continue
            ratio = SequenceMatcher(None, normalized.casefold(),
                                    clean_name(kind, existing['name']).casefold(),
                                    autojunk=False).ratio()
            if ratio >= .72:
                possible.append((ratio, existing['id'], existing['name']))
        possible.sort(key=lambda item: (-item[0], item[1]))
        issue = {
            'kind': kind, 'name': name, 'reason': reason,
            'occurrences': len(locations), 'examples': locations[:5],
            'suggestions': [{'id': i, 'name': n} for _, i, n in possible[:5]],
        }
        if kind == 'teacher' and normalized in additional:
            issue['replacementTeacher'] = additional[normalized]
        issues.append(issue)
    missing = sorted(row['name'] for row in seed['groups']
                     if not any(catalog.match('group', g)[0] == row for g in courses))
    body = {
        'formatVersion': 1, 'academicYear': candidate['academicYear'], 'semester': candidate['semester'],
        'candidateSha256': digest(data_bytes(candidate)), 'parentBaseVersion': base_version(seed),
        'teacherDirectorySha256': digest(data_bytes(directory)) if directory is not None else None,
        'issues': issues, 'groupsMissingFromPDF': missing,
        'unresolvedCells': sum(v is None for v in index(candidate).values()),
        'publicationReady': False,
    }
    return dict(body, reviewId='sha256:' + digest(data_bytes(body)))


def addition(kind, name, course=None):
    canonical = clean_name(kind, name)
    row = {'id': source_id(kind, canonical), 'name': canonical}
    if kind == 'group':
        match = GROUP.fullmatch(canonical)
        require(match is not None and int(match[1]) == course, 'new group course mismatch')
        row['course'] = course
    elif kind == 'teacher':
        require(TEACHER_NAME.fullmatch(canonical), 'unconfirmed teacher spelling')
    elif kind == 'room':
        require(re.fullmatch(ROOM, canonical), 'unsupported room spelling')
    return row


def apply(candidate, seed, decisions, directory=None):
    reviewed = review(candidate, seed, directory)
    require(isinstance(decisions, dict) and set(decisions) == {'formatVersion', 'reviewId', 'decisions'}
            and type(decisions['formatVersion']) is int and decisions['formatVersion'] == 1
            and decisions['reviewId'] == reviewed['reviewId'] and isinstance(decisions['decisions'], list),
            'stale or invalid review approval')
    _, courses = inventory(candidate)
    expanded = copy.deepcopy(seed)
    original = Catalog(seed)
    issues = {(i['kind'], i['name']): i for i in reviewed['issues']}
    approved = {}
    added = []
    migrations = {}
    for decision in decisions['decisions']:
        require(isinstance(decision, dict), 'invalid approval entry')
        kind, name = decision.get('kind'), decision.get('name')
        identity = (kind, name)
        require(identity in issues and identity not in approved, 'approval is not a unique reviewed entity')
        issue = issues[identity]
        action = decision.get('action')
        require(issue['reason'] != 'course_mismatch', 'course mismatch requires source correction')
        if action == 'add':
            require(set(decision) == {'kind', 'name', 'action'}, 'invalid addition approval')
            catalog = Catalog(expanded)
            row = addition(kind, name, courses.get(name))
            require(not catalog.by_key[kind].get(clean_name(kind, name))
                    and row['id'] not in catalog.by_id[kind], 'new entity collides with existing catalog')
            expanded[KINDS[kind]].append(row)
            added.append({'kind': kind, **row})
            target = row['id']
        elif action == 'alias':
            require(set(decision) == {'kind', 'name', 'action', 'targetId'}, 'invalid alias approval')
            target = decision['targetId']
            row = original.by_id[kind].get(target)
            require(row is not None, 'alias target is not an existing entity of this kind')
            require(kind != 'group' or row.get('course') == courses[name], 'group alias course mismatch')
        else:
            require(False, 'unsupported approval action')
        if 'replacementTeacher' in issue:
            extra = issue['replacementTeacher']
            require(extra.get('mergedInto', target) == target, 'conflicting extra teacher merge')
            require(migrations.get(extra['id'], target) == target, 'conflicting extra teacher migration')
            migrations[extra['id']] = target
        approved[identity] = target
    # Keep all old records and their IDs; deterministic ordering for additions.
    for kind, field in KINDS.items():
        old_count = len(seed[field])
        expanded[field][old_count:] = sorted(expanded[field][old_count:], key=lambda row: row['id'])
    pending = sorted(set(issues) - set(approved))
    # Do not let an unapproved spelling silently match an entity added during
    # this very review, even when the normalized spelling is identical.
    if pending or reviewed['unresolvedCells'] or any(doc['review'] for doc in candidate['courses']):
        return {'formatVersion': 1, 'reviewId': reviewed['reviewId'], 'publicationReady': False,
                'status': 'review_required', 'pending': [{'kind': k, 'name': n} for k, n in pending],
                'unresolvedCells': reviewed['unresolvedCells'], 'added': added}
    mapped, unresolved, summary = reconcile(candidate, expanded, approved=approved)
    require(not unresolved and summary['unresolvedCells'] == 0, 'approved catalog did not resolve all cells')
    return {
        'formatVersion': 1, 'reviewId': reviewed['reviewId'], 'publicationReady': False,
        'status': 'staged', 'academicYear': candidate['academicYear'], 'semester': candidate['semester'],
        'parentBaseVersion': reviewed['parentBaseVersion'],
        'catalogs': {field: expanded[field] for field in KINDS.values()},
        'added': sorted(added, key=lambda row: (row['kind'], row['id'])),
        'approvedMappings': [{'kind': k, 'name': n, 'id': v} for (k, n), v in sorted(approved.items())],
        'proposedTeacherMigrations': [{'from': k, 'to': v} for k, v in sorted(migrations.items())],
        'groupsMissingFromPDF': reviewed['groupsMissingFromPDF'],
        'cells': [{'groupId': group, 'week': week, 'weekday': weekday, 'slot': slot,
                   'lessons': [{'subjectId': s, 'teacherIds': list(t), 'roomIds': list(r), 'subgroup': sub}
                               for s, t, r, sub in lessons]}
                  for (group, week, weekday, slot), lessons in sorted(mapped.items())],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('review', 'apply'))
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--apk', type=Path, required=True)
    parser.add_argument('--extra-teachers', type=Path)
    parser.add_argument('--decisions', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    candidate = json.loads(args.candidate.read_bytes())
    seed = load_seed(args.apk)
    directory = json.loads(args.extra_teachers.read_bytes()) if args.extra_teachers else None
    if args.mode == 'review':
        require(args.decisions is None, 'review does not apply decisions')
        result = review(candidate, seed, directory)
    else:
        require(args.decisions is not None, 'explicit decisions required')
        result = apply(candidate, seed, json.loads(args.decisions.read_bytes()), directory)
    if args.output:
        with args.output.open('xb') as out:
            out.write(data_bytes(result))
    # Never echo catalogs or raw names in CI logs.
    print(json.dumps({'reviewId': result['reviewId'],
                      'status': result.get('status', 'review'),
                      'issues': len(result.get('issues', [])),
                      'pending': len(result.get('pending', [])),
                      'added': len(result.get('added', [])),
                      'cells': len(result.get('cells', [])),
                      'unresolvedCells': result.get('unresolvedCells', 0),
                      'publicationReady': False}, ensure_ascii=False))
    if args.mode == 'apply' and result['status'] != 'staged':
        raise SystemExit(2)


if __name__ == '__main__':
    main()
