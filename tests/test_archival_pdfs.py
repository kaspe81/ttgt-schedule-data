"""Offline regression of uploaded historical PDFs; never publishes replacements."""
import hashlib
import json
import os
from pathlib import Path
import unittest

from scripts.pdf_table import InvalidDocument, parse_pdf

CASES = json.loads(Path(__file__).with_name('fixtures').joinpath('archive_cases.json').read_text(encoding='utf-8'))


def digest(data):
    return hashlib.sha256(data).hexdigest()


class ArchivalPDFTests(unittest.TestCase):
    def test_manifest_has_unique_pdf_hashes(self):
        self.assertEqual(len(CASES), len({case['sha256'] for case in CASES}))
        self.assertTrue(any('error' in case for case in CASES))
        for case in CASES:
            self.assertRegex(case['sha256'], r'^[0-9a-f]{64}$')
            if 'error' not in case:
                self.assertRegex(case['rows_sha256'], r'^[0-9a-f]{64}$')
                self.assertGreaterEqual(case['rows'], case['positions'])

    @unittest.skipUnless(os.environ.get('TTGT_ARCHIVE_PDF_DIR'), 'local archive fixtures only')
    def test_archival_pdf_extraction(self):
        directory = Path(os.environ['TTGT_ARCHIVE_PDF_DIR'])
        self.assertTrue(directory.is_dir(), 'archive directory not found')
        files = {digest(path.read_bytes()): path for path in directory.rglob('*.pdf')}
        for case in CASES:
            with self.subTest(pdf=case['file']):
                self.assertIn(case['sha256'], files, 'required original PDF missing')
                content = files[case['sha256']].read_bytes()
                if 'error' in case:
                    with self.assertRaisesRegex(InvalidDocument, '^' + case['error'] + '$'):
                        parse_pdf(content)
                    continue
                document = parse_pdf(content)
                self.assertEqual(str(document.date), case['date'])
                self.assertEqual(document.week, case['week'])
                self.assertEqual(len(document.rows), case['rows'])
                self.assertEqual(len({(r['group'], r['pair']) for r in document.rows}), case['positions'])
                serialized = json.dumps(document.rows, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
                self.assertEqual(digest(serialized.encode()), case['rows_sha256'], 'extracted row content changed')
