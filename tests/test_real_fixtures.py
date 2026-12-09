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

    def add_official_files(self):
        cases=[]
        for day in ('01','07','08','09'):
            path=self.root/'archive'/f'2026-12-{day}.pdf'
            path.write_bytes(day.encode())
            if day=='09':
                patcher=patch.object(fixtures,'DEC9_SHA',fixtures.sha(path))
                patcher.start()
                self.addCleanup(patcher.stop)
            else:
                cases.append(dict(date='2026-12-'+day,file=path.name,sha256=fixtures.sha(path)))
        self.manifest.write_text(json.dumps(cases))

    def test_official_reports_missing_without_creating_data(self):
        self.add_official_files()
        with self.assertRaisesRegex(fixtures.FixtureError,'transcript.json.*07-published.json.*08-published.json.*09-published.json'):
            fixtures.official_environment(self.root,self.root/'reference.json')

    def test_historical_reference_must_match(self):
        self.add_official_files()
        for name in ('2026-12-01-transcript.json','2026-12-07-published.json',
                     '2026-12-08-published.json','2026-12-09-published.json'):
            (self.root/'official'/name).write_bytes(b'test only')
        reference=self.root/'reference.json'
        reference.write_bytes(b'wrong version')
        with self.assertRaisesRegex(fixtures.FixtureError,'SHA-256 mismatch'):
            fixtures.official_environment(self.root,reference)

    def test_official_frozen_fixture_checksums(self):
        import hashlib
        self.add_official_files()
        transcript=self.root/'official/2026-12-01-transcript.json'
        transcript.write_bytes(b'original')
        reference=self.root/'reference.json'
        reference.write_bytes(b'reference')
        expected={}
        for day in ('07','08','09'):
            p=self.root/'official'/f'2026-12-{day}-published.json'
            p.write_bytes(day.encode())
            expected[day]=fixtures.sha(p)
        with patch.object(fixtures,'HISTORICAL_REFERENCE',fixtures.sha(reference)), \
                patch.object(fixtures,'TRANSCRIPT_BLOB',hashlib.sha1(b'blob 8\0original').hexdigest()), \
                patch.object(fixtures,'PUBLISHED',expected):
            self.assertIn('TTGT_TEST_09',fixtures.official_environment(self.root,reference))
            (self.root/'official/2026-12-08-published.json').write_bytes(b'changed')
            with self.assertRaisesRegex(fixtures.FixtureError,'payload SHA-256 mismatch'):
                fixtures.official_environment(self.root,reference)
