import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import real_fixtures as fixtures


class RealFixturesSetupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root/'archive').mkdir()
        (self.root/'official').mkdir()
        self.manifest = self.root/'archive_cases.json'
        self.manifest.write_text('[]')
        self.patcher = patch.object(fixtures, 'ARCHIVE_MANIFEST', self.manifest)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def test_missing_original_is_not_accepted(self):
        self.manifest.write_text(json.dumps([dict(file='missing.pdf', sha256='0'*64)]))
        with self.assertRaisesRegex(fixtures.FixtureError, 'missing.pdf'):
            fixtures.archive_environment(self.root)

    def test_archive_uses_exact_hash_not_filename(self):
        path = self.root/'archive'/'renamed.pdf'
        path.write_bytes(b'example')
        self.manifest.write_text(json.dumps([dict(file='original.pdf', sha256=fixtures.sha(path))]))
        self.assertEqual(fixtures.archive_environment(self.root)['TTGT_ARCHIVE_PDF_DIR'],
                         str(self.root/'archive'))
        path.write_bytes(b'changed')
        with self.assertRaisesRegex(fixtures.FixtureError, 'original.pdf'):
            fixtures.archive_environment(self.root)

    def test_official_reports_missing_without_creating_data(self):
        cases = []
        for day in ('2026-12-01', '2026-12-07'):
            path = self.root/'archive'/f'{day}.pdf'
            path.write_bytes(day.encode())
            cases.append(dict(date=day, file=path.name, sha256=fixtures.sha(path)))
        self.manifest.write_text(json.dumps(cases))
        with self.assertRaisesRegex(fixtures.FixtureError, '2026-12-04.pdf.*transcript.json.*snapshot.json'):
            fixtures.official_environment(self.root, self.root/'reference.json')

    def test_historical_reference_must_match(self):
        cases = []
        for day in ('2026-12-01', '2026-12-07'):
            path = self.root/'archive'/f'{day}.pdf'
            path.write_bytes(day.encode())
            cases.append(dict(date=day, file=path.name, sha256=fixtures.sha(path)))
        self.manifest.write_text(json.dumps(cases))
        for name in ('2026-12-04.pdf','2026-12-01-transcript.json','2026-12-01-snapshot.json'):
            (self.root/'official'/name).write_bytes(b'test only')
        reference = self.root/'reference.json'
        reference.write_bytes(b'wrong version')
        with self.assertRaisesRegex(fixtures.FixtureError, 'SHA-256 mismatch'):
            fixtures.official_environment(self.root, reference)
