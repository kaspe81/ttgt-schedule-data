"""Run the five real-document regression tests, without optional skips.

The private repository supplies data only, never executable code. No network
requests, publication, or logging of private timetable contents.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import unittest
from contextlib import redirect_stdout, redirect_stderr

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE_MANIFEST = ROOT / 'tests/fixtures/archive_cases.json'
HISTORICAL_REFERENCE = 'a9eb8d03c4774a9237c69ebea0c30f9d6e5e02a5d82ab80b87914193f7dbaa8f'
ARCHIVE_TESTS = (
    'test_archival_pdfs.ArchivalPDFTests.test_archival_pdf_extraction',
)
OFFICIAL_TESTS = (
    'test_official_teacher_history.OfficialTeacherHistoryTests.test_three_editions_publish_one_new_teacher_with_two_source_records',
    'test_pdf.LocalOfficialTest.test_all_52_rows_and_compatible_overrides',
    'test_pdf.LocalOfficialTest.test_dec4_abbreviations_and_split_slot',
    'test_pdf.LocalOfficialTest.test_dec7_clipped_cells_and_contextual_replacements',
)


class FixtureError(ValueError):
    pass


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def required_file(path, label):
    if path.is_symlink() or not path.is_file() or path.stat().st_size <= 0:
        raise FixtureError('Missing required fixture: ' + label)
    return path.resolve()


def archive_index(root):
    archive = root / 'archive'
    if archive.is_symlink() or not archive.is_dir():
        raise FixtureError('Missing required fixture directory: archive')
    index = {}
    for path in sorted(archive.glob('*.pdf')):
        required_file(path, path.name)
        if path.stat().st_size > 16 * 1024 * 1024:
            raise FixtureError('Archive PDF exceeds size limit')
        index[sha(path)] = path.resolve()
    return index


def archive_environment(root):
    index = archive_index(root)
    manifest = json.loads(ARCHIVE_MANIFEST.read_bytes())
    missing = [case['file'] for case in manifest if case['sha256'] not in index]
    if missing:
        raise FixtureError('Original archive PDFs missing or changed: ' + ', '.join(missing))
    return {'TTGT_ARCHIVE_PDF_DIR': str((root/'archive').resolve())}


def official_environment(root, reference):
    index = archive_index(root)
    manifest = json.loads(ARCHIVE_MANIFEST.read_bytes())
    dates = {case['date']: case['sha256'] for case in manifest if 'date' in case}
    result = {}
    missing = []
    for day, key in [('2026-12-01', 'TTGT_TEST_PDF'), ('2026-12-07', 'TTGT_TEST_DEC7_PDF')]:
        path = index.get(dates[day])
        if path is None:
            missing.append(day + ' original PDF')
        else:
            result[key] = str(path)
    official = root/'official'
    if official.is_symlink():
        raise FixtureError('Invalid official fixture directory')
    for key, name in (
        ('TTGT_TEST_DEC4_PDF', '2026-12-04.pdf'),
        ('TTGT_TEST_TRANSCRIPT', '2026-12-01-transcript.json'),
        ('TTGT_TEST_SNAPSHOT', '2026-12-01-snapshot.json'),
    ):
        try:
            result[key] = str(required_file(official/name, name))
        except FixtureError:
            missing.append(name)
    if missing:
        raise FixtureError('Required original fixtures missing: ' + ', '.join(missing))
    reference = required_file(reference, 'historical reference.json')
    if sha(reference) != HISTORICAL_REFERENCE:
        raise FixtureError('Historical reference SHA-256 mismatch; do not use a new semester base')
    result['TTGT_TEST_REFERENCE'] = str(reference)
    return result


def execute(names, environment):
    # The skipUnless decorators in the old suites read environment at import.
    os.environ.update(environment)
    sys.path.insert(0, str(ROOT/'tests'))
    # Never emit private row contents, even if an assertion fails.
    stream = io.StringIO()
    with redirect_stdout(stream), redirect_stderr(stream):
        suite = unittest.defaultTestLoader.loadTestsFromNames(names)
        result = unittest.TextTestRunner(stream=stream, verbosity=0).run(suite)
    counts = dict(tests=result.testsRun, passed=result.testsRun-len(result.skipped)
                  -len(result.failures)-len(result.errors)-len(result.unexpectedSuccesses),
                  skipped=len(result.skipped), failures=len(result.failures),
                  errors=len(result.errors), unexpectedSuccesses=len(result.unexpectedSuccesses))
    print(json.dumps(counts, sort_keys=True))
    for group in (result.skipped, result.failures, result.errors):
        for test, _ in group:
            print('Non-passing test:', test.id())
    return result.wasSuccessful() and not result.skipped and result.testsRun == len(names)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixtures', type=Path, required=True)
    parser.add_argument('--suite', choices=('archive','official'), required=True)
    parser.add_argument('--reference', type=Path)
    args = parser.parse_args()
    try:
        if args.suite == 'archive':
            environment = archive_environment(args.fixtures)
            names = ARCHIVE_TESTS
        else:
            if args.reference is None:
                raise FixtureError('Historical reference required')
            environment = official_environment(args.fixtures, args.reference)
            names = OFFICIAL_TESTS
    except FixtureError as exc:
        raise SystemExit(str(exc)) from None
    if not execute(names, environment):
        raise SystemExit('Real-document regression failed or skipped; not a passing run')


if __name__ == '__main__':
    main()
