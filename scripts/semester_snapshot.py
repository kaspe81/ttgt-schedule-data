"""Build a content-addressed, verified baseline semester package for staging.

Version 0.4 supports only the approved public APK 1.3.3 baseline. A changed
semester PDF or a different academic period requires a separate approval and
builder; it must never be treated as the already verified baseline.
"""
import argparse
from datetime import date
import json
from pathlib import Path
import tempfile

from scripts.resolve import REFERENCE_FIELDS, Reference, base_version, data_bytes, digest
from scripts.semester_identity import Catalog, FIXTURE_DAY, fixture_slot_comparison, load_seed, reconcile
from scripts.semester_pdf import require
from scripts.semester_source import audit
from scripts.verify_semester_fixture import APK_SHA, BASE_VERSION, CASES

FORMAT = 1
PERIOD = ('2026-2027', 1)
SOURCE_HASHES = [case['sourceSha256'] for case in CASES]


def project(seed):
    """Export the known public reference contract, not arbitrary APK metadata."""
    require(type(seed['formatVersion']) is int and seed['formatVersion'] == FORMAT,
            'unsupported seed format')
    payload = {'formatVersion': FORMAT, **{field: seed[field] for field in REFERENCE_FIELDS}}
    require(base_version(payload) == BASE_VERSION, 'unapproved base version')
    return payload


def describe(payload):
    require(set(payload) == {'formatVersion', *REFERENCE_FIELDS}, 'unexpected seed fields')
    require(type(payload['formatVersion']) is int and payload['formatVersion'] == FORMAT,
            'unsupported snapshot format')
    require(base_version(payload) == BASE_VERSION, 'unapproved base version')
    catalog = Catalog(payload)
    # Exercise the actual replacement reference constructor against the same
    # fields. Private aliases remain separate and are not shipped.
    Reference(dict(payload, baseVersion=BASE_VERSION, aliases={}))
    terms = [t for t in payload['semesters'] if t['from'] <= FIXTURE_DAY <= t['through']]
    require(len(terms) == 1, 'ambiguous baseline semester')
    term = terms[0]
    start, end = date.fromisoformat(term['from']), date.fromisoformat(term['through'])
    anchor = date.fromisoformat(term['firstWeekMonday'])
    require(start <= end and anchor.isoweekday() == 1, 'invalid semester bounds or anchor')
    term_ids = {t['id'] for t in payload['semesters']}
    bells = {b['id'] for b in payload['bellProfiles']}
    require(len(term_ids) == len(payload['semesters']) and len(bells) == len(payload['bellProfiles'])
            and all(t['bellProfileId'] in bells for t in payload['semesters']), 'invalid bell or term reference')
    seen = set()
    pair_cells = set()
    group_ids = set(catalog.by_id['group'])
    lesson_count = 0
    for slot in payload['baseSlots']:
        pos = (slot['semesterId'], slot['groupId'], slot['week'], slot['weekday'], slot['slot'])
        require(pos not in seen and pos[0] in term_ids and pos[1] in group_ids
                and type(pos[2]) is int and pos[2] in (1, 2)
                and type(pos[3]) is int and pos[3] in range(1, 8)
                and isinstance(pos[4], str) and pos[4], 'invalid or duplicate slot')
        seen.add(pos)
        lessons = slot['lessons']
        require(isinstance(lessons, list), 'invalid slot lessons')
        for lesson in lessons:
            require(lesson['subjectId'] is None or lesson['subjectId'] in catalog.by_id['subject'],
                    'unknown subject ID')
            require(all(identity in catalog.by_id['teacher'] for identity in lesson['teacherIds'])
                    and all(identity in catalog.by_id['room'] for identity in lesson['roomIds']),
                    'unknown teacher or room ID')
        if pos[0] == term['id'] and pos[3] <= 5 and pos[4].startswith('pair:'):
            pair_cells.add(pos[1:])
            lesson_count += len(lessons)
    expected = {(group, week, weekday, f'pair:{pair}')
                for group in group_ids for week in (1, 2)
                for weekday in range(1, 6) for pair in range(1, 6)}
    require(pair_cells == expected, 'baseline grid missing or extra positions')
    return {
        'termId': term['id'], 'from': start.isoformat(), 'through': end.isoformat(),
        'firstWeekMonday': anchor.isoformat(), 'bellProfileId': term['bellProfileId'],
        'groups': len(group_ids), 'cells': len(pair_cells), 'lessons': lesson_count,
        'totalSlots': len(seen),
    }


def manifest_for(payload):
    stats = describe(payload)
    content = data_bytes(payload)
    sha = digest(content)
    return {
        'formatVersion': FORMAT, 'kind': 'ttgt-semester-snapshot',
        'status': 'staged', 'academicYear': PERIOD[0], 'semester': PERIOD[1],
        'baseVersion': BASE_VERSION,
        'snapshot': {'file': f'seed-{sha}.json', 'sha256': sha, 'bytes': len(content)},
        'coverage': stats,
        'provenance': {'apkSha256': APK_SHA, 'pdfSha256ByCourse': SOURCE_HASHES,
                       'verification': 'exact-approved-baseline'},
    }


def build(candidate, seed):
    require((candidate['academicYear'], candidate['semester']) == PERIOD,
            'new academic period requires approval')
    report = audit(candidate)
    matches = report['fixtureComparison']
    require(matches and all(row['pdfIdentical'] and row['semanticIdentical'] for row in matches)
            and not report['unresolvedCells'] and not candidate.get('reviewCount', 0)
            and all(not doc['review'] for doc in candidate['courses']),
            'changed or unresolved PDF requires approval')
    payload = project(seed)
    mapped, unresolved, resolved = reconcile(candidate, payload)
    require(not unresolved and not resolved['unresolvedCells'], 'unresolved canonical IDs')
    compared = fixture_slot_comparison(mapped, payload)
    require(compared['matchedCells'] == compared['expectedCells'] == len(mapped)
            and compared['extraCells'] == 0, 'canonical baseline mismatch')
    manifest = manifest_for(payload)
    require(manifest['coverage']['groups'] == report['groups']
            and manifest['coverage']['cells'] == report['cells']
            and manifest['coverage']['lessons'] == report['lessons'],
            'baseline counts disagree')
    return manifest, payload


def verify(directory):
    manifest_path = directory / 'manifest.json'
    require(directory.is_dir() and not directory.is_symlink() and manifest_path.is_file()
            and not manifest_path.is_symlink(), 'invalid snapshot directory')
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)
    require(manifest_bytes == data_bytes(manifest), 'noncanonical manifest')
    metadata = manifest['snapshot']
    expected_name = 'seed-' + metadata['sha256'] + '.json'
    require(len(metadata['sha256']) == 64 and all(c in '0123456789abcdef' for c in metadata['sha256'])
            and metadata['file'] == expected_name, 'invalid snapshot path')
    path = directory / expected_name
    require(path.is_file() and not path.is_symlink()
            and {p.name for p in directory.iterdir()} == {'manifest.json', expected_name},
            'unexpected snapshot files')
    content = path.read_bytes()
    require(len(content) == metadata['bytes'] and digest(content) == metadata['sha256'],
            'snapshot checksum mismatch')
    payload = json.loads(content)
    require(content == data_bytes(payload) and manifest == manifest_for(payload),
            'snapshot manifest or payload mismatch')
    return manifest


def stage(directory, manifest, payload):
    """Create a new verified package. Never overwrite an existing one."""
    require(not directory.exists() and not directory.is_symlink(), 'snapshot destination exists')
    require(manifest == manifest_for(payload), 'invalid snapshot manifest')
    # A private temporary sibling ensures partial packages are not exposed.
    with tempfile.TemporaryDirectory(prefix='.semester-stage-', dir=directory.parent) as tmp:
        package = Path(tmp) / 'package'
        package.mkdir()
        (package / manifest['snapshot']['file']).write_bytes(data_bytes(payload))
        (package / 'manifest.json').write_bytes(data_bytes(manifest))
        verify(package)
        require(not directory.exists() and not directory.is_symlink(), 'snapshot destination exists')
        package.rename(directory)
    return verify(directory)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_subparsers(dest='mode', required=True)
    create = mode.add_parser('build')
    create.add_argument('--candidate', type=Path, required=True)
    create.add_argument('--apk', type=Path, required=True)
    create.add_argument('--output', type=Path, required=True)
    check = mode.add_parser('verify')
    check.add_argument('directory', type=Path)
    args = parser.parse_args()
    if args.mode == 'build':
        manifest, payload = build(json.loads(args.candidate.read_bytes()), load_seed(args.apk))
        result = stage(args.output, manifest, payload)
    else:
        result = verify(args.directory)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
