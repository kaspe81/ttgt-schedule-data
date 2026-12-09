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
ARCHIVE_TESTS = ('real_documents.ArchiveTests.test_exact_archival_pdf_extraction',)
OFFICIAL_TESTS = (
    'real_documents.OfficialTests.test_dec1_independent_transcript_and_all_52_semantics',
    'real_documents.OfficialTests.test_dec7_clipped_cells_and_contextual_replacements',
    'real_documents.OfficialTests.test_dec8_split_pair_and_abbreviations',
    'real_documents.OfficialTests.test_dec9_approval_and_four_document_publication_history',
)
DEC9_SHA = '93a9e92392da206d6de9d6d68cea372237c42b454addd35f9a453a4dc5a07c95'
TRANSCRIPT_BLOB = 'fdbc87877f675bca839e80725beb26f9f5494d0a'
PUBLISHED = {
    '07':'45c0df6c6c177435d033068f6e47c32d673b07e980bcb23c5006fc1e876dac4f',
    '08':'7b546cf4c162b18a10229e9d3693540fad266ec91b720afcc629ae7f88ad33e9',
    '09':'d1a8274c89b7c60d6816d575d9a851f568af097f291685ae18496398def73c8d',
}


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
    dates['2026-12-09'] = DEC9_SHA
    result = {}
    missing = []
    for day in ('01','07','08','09'):
        path = index.get(dates.get('2026-12-'+day))
        if path is None:
            missing.append('2026-12-'+day+' original PDF')
        else:
            result['TTGT_TEST_'+day] = str(path)
    official = root/'official'
    if official.is_symlink():
        raise FixtureError('Invalid official fixture directory')
    files = {'TTGT_TEST_TRANSCRIPT':'2026-12-01-transcript.json',
             **{'TTGT_TEST_PUBLISHED_'+day:'2026-12-'+day+'-published.json' for day in PUBLISHED}}
    for key,name in files.items():
        try:
            result[key] = str(required_file(official/name,name))
        except FixtureError:
            missing.append(name)
    if missing:
        raise FixtureError('Required original fixtures missing: '+', '.join(missing))
    reference = required_file(reference,'historical reference.json')
    if sha(reference) != HISTORICAL_REFERENCE:
        raise FixtureError('Historical reference SHA-256 mismatch; do not use a new semester base')
    data = Path(result['TTGT_TEST_TRANSCRIPT']).read_bytes()
    blob = hashlib.sha1(f'blob {len(data)}\0'.encode()+data).hexdigest()
    if blob != TRANSCRIPT_BLOB:
        raise FixtureError('Independent transcript Git blob mismatch')
    for day,expected in PUBLISHED.items():
        if sha(Path(result['TTGT_TEST_PUBLISHED_'+day])) != expected:
            raise FixtureError('Previously published payload SHA-256 mismatch: 2026-12-'+day)
    result['TTGT_TEST_REFERENCE'] = str(reference)
    return result


def execute(names, environment):
    # Private regressions are explicit, mandatory, and not public test discovery.
    os.environ.update(environment)
    sys.path.insert(0, str(ROOT/'private_tests'))
    # Never emit private row contents, even if an assertion fails.
    stream = io.StringIO()
    with redirect_stdout(stream), redirect_stderr(stream):
        suite = unittest.defaultTestLoader.loadTestsFromNames(names)
        result = unittest.TextTestRunner(stream=stream, verbosity=0).run(suite)
    failed_parents = {getattr(test, 'test_case', test).id()
                      for test, _ in result.failures + result.errors + result.skipped}
    counts = dict(tests=result.testsRun, passed=max(0,result.testsRun-len(failed_parents)
                  -len(result.unexpectedSuccesses)),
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
