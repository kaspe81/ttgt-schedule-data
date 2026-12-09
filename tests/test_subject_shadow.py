from datetime import datetime, timezone, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from helpers import document, row, example_reference, lesson
from scripts.download import Response
from scripts.resolve import Reference, base_version, data_bytes, resolve
from scripts.subject_shadow import observe, remember, MAX_HISTORY
from scripts.update import Publication, run, read_json
from scripts.review_alert import issue_for


TITLE = 'Техническое обслуживание оборудования'
PRINTED = 'Техническое обслживание оборудованя'
NOW = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)


def fixture():
    value = example_reference()
    value['subjects'].append(dict(id='technical', name=TITLE))
    target = next(x for x in value['baseSlots'] if x['groupId']=='g1'
                  and x['weekday']==1 and x['slot']=='pair:2')
    target['lessons'] = [lesson('technical-base', subject='technical')]
    value['baseVersion'] = base_version(value)
    return value


def unknown():
    return document(row(pair='2', original='', change=PRINTED+' Петров А.А.'))


class SubjectShadowTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.reference = fixture()

    def update(self, doc, payload=b'rev1', now=NOW):
        return run(Publication(self.directory), data_bytes(self.reference), now,
                   fetcher=Mock(return_value=Response(payload, '"etag"', None)),
                   parser=Mock(return_value=doc))

    def test_shadow_proposal_never_publishes(self):
        report = self.update(unknown())
        self.assertEqual(report['processingStatus'], 'incomplete')
        self.assertEqual(report['issues'], [dict(code='unknown_subject', row=1)])
        shadow = report['subjectShadow']
        self.assertEqual(shadow['counts']['proposed'], 1)
        self.assertEqual(shadow['details'][0]['proposedSubjectId'], 'technical')
        self.assertFalse(shadow['publicationReady'])
        self.assertIsNone(read_json(self.directory/'public/latest.json'))
        state = read_json(self.directory/'source-state.json')
        record = state['subjectShadow']['history'][0]
        self.assertEqual(record['counts']['proposed'], 1)
        self.assertNotIn('details', record)
        self.assertNotIn('subjectShadow', read_json(self.directory/'public/status.json'))
        self.assertIn('экспериментальный кандидат', issue_for(report)[1])

    def test_repeated_revision_not_counted_twice(self):
        self.update(unknown())
        self.update(unknown(), now=NOW+timedelta(minutes=30))
        state = read_json(self.directory/'source-state.json')
        self.assertEqual(len(state['subjectShadow']['history']), 1)
        self.update(unknown(), payload=b'rev2')
        state = read_json(self.directory/'source-state.json')
        self.assertEqual(len(state['subjectShadow']['history']), 2)

    def test_verified_document_is_unchanged_and_304_keeps_history(self):
        report = self.update(document())
        self.assertEqual(report['processingStatus'], 'verified')
        self.assertEqual(report['subjectShadow']['counts']['evaluated'], 0)
        before = read_json(self.directory/'public/manifest.json')
        state = read_json(self.directory/'source-state.json')['subjectShadow']
        parser = Mock()
        result = run(Publication(self.directory), data_bytes(self.reference),
                     NOW+timedelta(hours=1),
                     fetcher=Mock(return_value=Response(None, None, None)), parser=parser)
        parser.assert_not_called()
        self.assertEqual(result['processingStatus'], 'unchanged')
        self.assertEqual(read_json(self.directory/'public/manifest.json'), before)
        self.assertEqual(read_json(self.directory/'source-state.json')['subjectShadow'], state)

    def test_shadow_exception_does_not_block_verified_publication(self):
        with patch('scripts.update.observe_subjects', side_effect=RuntimeError('test')):
            report = self.update(document())
        self.assertEqual(report['processingStatus'], 'verified')
        self.assertEqual(report['subjectShadow']['status'], 'error')
        self.assertIsNotNone(read_json(self.directory/'public/latest.json'))

    def test_no_confirmed_teacher_no_proposal(self):
        ref = Reference(self.reference)
        doc = document(row(pair='2', original='', change=PRINTED))
        result = observe(ref, doc, [dict(code='unknown_subject', row=1)])
        self.assertEqual(result['counts']['proposed'], 0)
        self.assertEqual(result['counts']['noContext'], 1)

    def test_original_pair_errors_not_reinterpreted_as_subject_errors(self):
        result = observe(Reference(self.reference), unknown(),
                         [dict(code='original_pair_mismatch', row=1)])
        self.assertEqual(result['counts']['otherIssues'], 1)
        self.assertEqual(result['counts']['evaluated'], 0)

    def test_history_is_bounded(self):
        state = {}
        for n in range(MAX_HISTORY+5):
            remember(state, dict(status='observed', counts={}), sha=str(n),
                     base_version='base', parser_key='parser', day='2026-12-01')
        self.assertEqual(len(state['subjectShadow']['history']), MAX_HISTORY)
        self.assertEqual(state['subjectShadow']['history'][0]['documentSha256'], '5')
