"""Offline regression of uploaded historical PDFs; never publishes replacements."""
import json
from pathlib import Path
import unittest

CASES = json.loads(Path(__file__).with_name('fixtures').joinpath('archive_cases.json').read_text(encoding='utf-8'))


class ArchivalPDFTests(unittest.TestCase):
    def test_manifest_has_unique_pdf_hashes(self):
        self.assertEqual(len(CASES), len({case['sha256'] for case in CASES}))
        self.assertTrue(any('error' in case for case in CASES))
        for case in CASES:
            self.assertRegex(case['sha256'], r'^[0-9a-f]{64}$')
            if 'error' not in case:
                self.assertRegex(case['rows_sha256'], r'^[0-9a-f]{64}$')
                self.assertGreaterEqual(case['rows'], case['positions'])

