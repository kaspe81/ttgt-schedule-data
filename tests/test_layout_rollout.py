from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from helpers import REFERENCE, document
from scripts.download import Response
from scripts.pdf_table import InvalidDocument
from scripts.update import Publication, parser_key, read_json, run

NOW = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)


class LayoutRolloutTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)

    def update(self, mode, content=b'pdf', now=NOW, **kwargs):
        fetcher = Mock(return_value=Response(content, '"etag"', None))
        result = run(Publication(self.state), REFERENCE, now, fetcher=fetcher,
                     subject_mode='guarded', layout_mode=mode, **kwargs)
        return result, fetcher

    def test_strict_adaptive_and_rollback_recheck_same_bytes(self):
        with patch('scripts.update.parse_pdf', return_value=document()) as parser:
            for mode, version, time in [
                ('strict', '3.0.3', NOW),
                ('adaptive', '3.1.0', NOW + timedelta(minutes=30)),
                ('strict', '3.0.3', NOW + timedelta(hours=1)),
            ]:
                report, fetcher = self.update(mode, now=time)
                self.assertEqual(report['processingStatus'], 'verified')
                self.assertEqual(report['parserVersion'], version)
                self.assertIsNone(fetcher.call_args.kwargs['etag'])
                parser.assert_called_with(b'pdf', adaptive_layout=mode == 'adaptive')
                last = read_json(self.state/'source-state.json')['lastDocument']
                self.assertEqual(last['layoutMode'], mode)
                self.assertNotIn('layoutMode', read_json(self.state/'public/latest.json'))
            self.assertEqual(parser.call_count, 3)

    def test_adaptive_304_retains_verified_state(self):
        with patch('scripts.update.parse_pdf', return_value=document()) as parser:
            self.update('adaptive')
            report, fetcher = self.update('adaptive', content=None,
                                          now=NOW + timedelta(minutes=30))
            self.assertEqual(report['processingStatus'], 'unchanged')
            self.assertEqual(report['parserVersion'], '3.1.0')
            self.assertEqual(fetcher.call_args.kwargs['etag'], '"etag"')
            self.assertEqual(parser.call_count, 1)

    def test_rejection_retains_published_payload(self):
        with patch('scripts.update.parse_pdf', return_value=document()):
            self.update('strict')
        before = (self.state/'public/latest.json').read_bytes()
        exc = InvalidDocument('inconsistent_page_columns')
        exc.date = document().date
        with patch('scripts.update.parse_pdf', side_effect=exc):
            report, _ = self.update('adaptive')
        self.assertEqual(report['issues'], [{'code':'inconsistent_page_columns'}])
        self.assertTrue(report['hasNewerUnverifiedRevision'])
        self.assertEqual((self.state/'public/latest.json').read_bytes(), before)

    def test_invalid_mode_fails_before_network(self):
        fetcher = Mock()
        with self.assertRaisesRegex(ValueError, 'invalid_layout_mode'):
            run(Publication(self.state), REFERENCE, NOW, fetcher=fetcher, layout_mode='unknown')
        fetcher.assert_not_called()

    def test_all_mode_keys_distinct(self):
        self.assertEqual(len({parser_key(REFERENCE, {}, subject_mode=s, layout_mode=l)
                             for s in ('legacy','guarded') for l in ('strict','adaptive')}), 4)


if __name__ == '__main__':
    unittest.main()
