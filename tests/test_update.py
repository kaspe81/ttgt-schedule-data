from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from helpers import REFERENCE, document, row
from scripts.download import Response, SourceError
from scripts.pdf_table import InvalidDocument
from scripts.update import Publication, read_json, run, validate_public

NOW = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)


class UpdateTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def run_update(self, payload=b'rev1', current=None, now=NOW, etag='"test"', error=None):
        parser = Mock(return_value=current or document())
        fetcher = Mock(return_value=Response(payload, etag, None), side_effect=error)
        report = run(Publication(self.directory), REFERENCE, now, fetcher=fetcher, parser=parser)
        return report, fetcher, parser

    def read(self, file):
        return read_json(self.directory / 'public' / file)

    def test_calendar_is_independent_of_replacements_and_base_version(self):
        publication = Publication(self.directory)
        publication.save()
        calendar = self.read('week-calendar.json')
        self.assertEqual(calendar['through'], '2027-05-31')
        self.assertEqual(calendar['scope'], 'allGroups')
        self.assertFalse(calendar['scheduleIncluded'])
        annual = self.read('academic-calendar.json')
        self.assertFalse(annual['scheduleIncluded'])
        self.assertEqual(sum(len(p['groups']) for p in annual['profiles']), 77)
        periods = self.read('academic-periods.json')
        self.assertEqual(len(periods['groups']), 77)
        self.assertFalse(periods['scheduleIncluded'])
        self.assertIn('П-4-1', periods['groups'])
        self.assertEqual(self.read('manifest.json')['dates'], [])
        self.assertIsNone(self.read('manifest.json')['baseVersion'])
        self.assertIsNone(self.read('latest.json'))
        validate_public(self.directory / 'public')

    def test_damaged_period_projection_is_rejected(self):
        import json
        Publication(self.directory).save()
        path = self.directory / 'public' / 'academic-periods.json'
        data = self.read('academic-periods.json')
        data['groups']['А-4-1'] = -1
        path.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'projection mismatch'):
            validate_public(self.directory / 'public')

    def test_first_bootstrap_does_not_invent_entries(self):
        publication = Publication(self.directory)
        publication.save()
        self.assertEqual(self.read('manifest.json')['dates'], [])
        self.assertIsNone(self.read('latest.json'))
        self.assertEqual(self.read('status.json')['processingStatus'], 'awaiting_data')

    def test_unchanged_304_variants_do_not_reparse(self):
        self.run_update()
        before = self.read('manifest.json')
        result, fetcher, parser = self.run_update(payload=None, etag=None, now=NOW + timedelta(hours=1))
        parser.assert_not_called()
        self.assertEqual(fetcher.call_args.kwargs['etag'], '"test"')
        self.assertEqual(result['processingStatus'], 'unchanged')
        self.assertEqual(result['lastSuccessfulDownloadAt'], '2026-12-01T08:00:00Z')
        self.assertEqual(self.read('manifest.json'), before)
        result, _, parser = self.run_update(now=NOW + timedelta(hours=2), etag='"different tag"')
        parser.assert_not_called()
        self.assertEqual(result['lastSuccessfulDownloadAt'], '2026-12-01T10:00:00Z')

    def test_different_parser_context_disables_conditional_request(self):
        self.run_update()
        import json
        from scripts.resolve import data_bytes
        context = json.loads(REFERENCE)
        context['aliases']['subject']['Геом.'] = ['Математика']
        fetcher = Mock(return_value=Response(b'rev1', None, None))
        parser = Mock(return_value=document())
        run(Publication(self.directory), data_bytes(context), NOW, fetcher=fetcher, parser=parser)
        self.assertIsNone(fetcher.call_args.kwargs['etag'])
        parser.assert_called_once()

    def test_same_date_replaces_exactly_one_entry_and_changes_revision(self):
        self.run_update()
        before = self.read('latest.json')
        self.run_update(b'rev2', document(row(change='Физика Смирнова Н.В.', room='200')),
                        now=NOW + timedelta(hours=1))
        self.assertEqual(len(self.read('manifest.json')['dates']), 1)
        after = self.read('latest.json')
        self.assertNotEqual(before['revision'], after['revision'])
        self.assertEqual(after['overrides'][0]['lessons'][1]['subjectId'], 's2')
        validate_public(self.directory / 'public')

    def test_archive_survives_new_day_and_source_error(self):
        self.run_update()
        before = self.read('latest.json')
        self.run_update(b'rev-next', document(day='2026-12-02'), now=NOW + timedelta(days=1))
        report, _, parser = self.run_update(error=SourceError('network_error'), now=NOW + timedelta(days=2))
        parser.assert_not_called()
        self.assertEqual(report['processingStatus'], 'network_error')
        self.assertEqual(len(self.read('manifest.json')['dates']), 2)
        self.assertEqual(self.read('replacements/2026-12-01.json'), before)
        self.assertEqual(self.read('latest.json')['date'], '2026-12-02')

    def test_previous_day_stale_is_never_relabelled(self):
        report, _, _ = self.run_update(now=datetime(2026, 12, 1, 21, tzinfo=timezone.utc))
        self.assertEqual(report['processingStatus'], 'stale_document')
        self.assertEqual(report['lastDocumentDate'], '2026-12-01')
        self.assertIsNone(self.read('latest.json'))

    def test_unchanged_document_becomes_stale_at_moscow_midnight(self):
        self.run_update()
        report, _, parser = self.run_update(payload=None, now=datetime(2026, 12, 1, 21, tzinfo=timezone.utc))
        parser.assert_not_called()
        self.assertEqual(report['processingStatus'], 'stale_document')
        self.assertEqual(self.read('latest.json')['date'], '2026-12-01')

    def test_revision_to_known_historical_date_does_not_replace_later_latest(self):
        self.run_update()
        before = self.read('replacements/2026-12-01.json')
        self.run_update(b'next', document(day='2026-12-02'), now=NOW + timedelta(days=1))
        report, _, _ = self.run_update(b'old-edited', now=NOW + timedelta(days=1))
        self.assertEqual(report['processingStatus'], 'stale_document')
        self.assertNotEqual(self.read('replacements/2026-12-01.json')['revision'], before['revision'])
        self.assertEqual(self.read('latest.json')['date'], '2026-12-02')

    def test_incomplete_edits_leave_old_version_visible_with_warning(self):
        self.run_update()
        before = self.read('latest.json')
        result, _, _ = self.run_update(b'rev2', document(row(change='Физика Смирнова С.В.')),
                                      now=NOW + timedelta(minutes=10))
        self.assertEqual(result['processingStatus'], 'incomplete')
        self.assertEqual(result['newerUnverifiedDates'], ['2026-12-01'])
        self.assertTrue(result['hasNewerUnverifiedRevision'])
        self.assertEqual(self.read('latest.json'), before)
        state = read_json(self.directory / 'source-state.json')
        self.assertEqual(state['lastDocument']['review'], [dict(code='ambiguous_teacher', row=1)])
        self.run_update(b'rev3', now=NOW + timedelta(minutes=20))
        self.assertEqual(self.read('status.json')['newerUnverifiedDates'], [])

    def test_review_report_describes_public_row_without_changing_persisted_state(self):
        report, _, _ = self.run_update(current=document(row(
            pair='2', original='', change='Неизвестный предмет Петров А.А.', room='101')))
        self.assertEqual(report['issues'], [dict(code='unknown_subject', row=1)])
        self.assertEqual(report['reviewDetails'], [dict(
            row=1, group='А-1-1', pair='2', code='unknown_subject',
            subjects=[dict(field='change', printed='Неизвестный предмет', candidates=[])])])
        state = read_json(self.directory / 'source-state.json')
        self.assertNotIn('reviewDetails', state['lastDocument'])
        self.assertIsNone(self.read('latest.json'))

    def test_unknown_structure_does_not_publish_and_keeps_known_date(self):
        self.run_update()
        before = self.read('latest.json')
        parse_error = InvalidDocument('unrecognized_table_layout')
        parse_error.date = document().date
        result = run(Publication(self.directory), REFERENCE, NOW,
                     fetcher=Mock(return_value=Response(b'bad', None, None)), parser=Mock(side_effect=parse_error))
        self.assertEqual(result['processingStatus'], 'invalid')
        self.assertEqual(result['newerUnverifiedDates'], ['2026-12-01'])
        self.assertEqual(self.read('latest.json'), before)

    def test_backoff_respects_retry_after_across_runs(self):
        error = SourceError('http_429', NOW + timedelta(hours=3))
        self.run_update(error=error)
        result, fetcher, _ = self.run_update(now=NOW + timedelta(hours=2))
        self.assertEqual(result['processingStatus'], 'backoff')
        fetcher.assert_not_called()
        self.run_update(now=NOW + timedelta(hours=3))
        self.assertEqual(self.read('status.json')['processingStatus'], 'verified')

    def test_corrupted_published_archive_is_not_silently_overwritten(self):
        self.run_update()
        self.directory.joinpath('public', 'replacements', '2026-12-01.json').write_text('{}')
        with self.assertRaisesRegex(RuntimeError, 'history_checksum_mismatch'):
            Publication(self.directory)

    def test_distinguishes_pdf_rows_from_schedule_positions_in_status(self):
        current = document(
            row(pair='2', original='', change='Физика 1 п/гр Петров А.А.'),
            row(pair='2', original='', change='Математика 2 п/гр Смирнова Н.В.',
                row=2, continuation=True),
            row(group='К-1-1', original='', change='Физика Смирнова С.В.', row=3),
        )
        self.run_update(current=current)
        status = self.read('status.json')
        self.assertEqual(status['recognizedRows'], 3)
        self.assertEqual(status['recognizedCells'], 2)
        self.assertEqual(status['resolvedCells'], 1)
        self.assertEqual(status['reviewRows'], 1)
        self.assertEqual(status['reviewCount'], 1)
        self.assertIsNone(self.read('latest.json'))

    def test_issue_in_merged_cell_marks_all_its_rows_as_pending(self):
        current = document(
            row(pair='2', original='', change='Физика 1 п/гр Петров А.А.'),
            row(pair='2', original='', change='Математика 2 п/гр Смирнова С.В.',
                row=2, continuation=True),
        )
        report, _, _ = self.run_update(current=current)
        self.assertEqual(report['reviewCount'], 1)
        self.assertEqual(report['reviewRows'], 2)
        self.assertEqual(report['recognizedCells'], 1)
        self.assertEqual(report['resolvedCells'], 0)
        self.assertEqual(report['issues'][0]['rows'], [1, 2])
