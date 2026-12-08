from unittest import TestCase
from unittest.mock import Mock

from scripts.review_alert import BOT, issue_for, publish


class ReviewAlertTests(TestCase):
    def report(self, **changes):
        return dict(processingStatus='incomplete', documentSha256='a'*64,
                    lastDocumentDate='2026-12-08', parserVersion='2.0.0',
                    issues=[dict(code='unknown_subject', row=19)],
                    reviewDetails=[dict(row=19, group='В-2-1', pair='3',
                                        code='unknown_subject', subjects=[
                        dict(field='change', printed='Ин яз @all <test>',
                             candidates=['Иностранный язык'])])]) | changes

    def test_verified_or_stale_never_opens_issue(self):
        api = Mock()
        for status in ('verified', 'unchanged', 'stale_document', 'network_error'):
            self.assertEqual(publish(self.report(processingStatus=status), api), 'not_needed')
        api.assert_not_called()

    def test_body_contains_only_bounded_public_snippets(self):
        report = self.report(rows=[{'private': 'DO_NOT_PUBLISH'}], additionalTeachers=['SECRET'])
        _, body, marker = issue_for(report)
        for part in ('В-2-1', '19', 'Ин яз', 'Иностранный язык', marker):
            self.assertIn(part, body)
        for part in ('@all', '<test>', 'DO_NOT_PUBLISH', 'SECRET'):
            self.assertNotIn(part, body)

    def test_dedup_across_pages_even_when_closed(self):
        report = self.report()
        marker = issue_for(report)[2]
        api = Mock(return_value=[[], [{'user': {'login': BOT}, 'body': marker, 'state': 'closed'}]])
        self.assertEqual(publish(report, api), 'existing')
        api.assert_called_once_with('list')

    def test_new_revision_or_untrusted_marker_does_not_suppress(self):
        api = Mock(return_value=[[{'user': {'login': 'someone'}, 'body': issue_for(self.report())[2]}]])
        self.assertEqual(publish(self.report(), api), 'created')
        self.assertEqual(api.call_args.args, ('create',))
        self.assertIn('Замены', api.call_args.kwargs['title'])

    def test_existing_open_issue_refreshed_only_when_report_changes(self):
        report = self.report()
        title, body, marker = issue_for(report)
        old = {'number':13,'user':{'login':BOT},'body':marker+'\nold diagnostics','state':'open'}
        api = Mock(return_value=[[old]])
        self.assertEqual(publish(report,api),'updated')
        self.assertEqual(api.call_args.args,('update',))
        self.assertEqual(api.call_args.kwargs,dict(number=13,title=title,body=body))
        old['body'] = body
        api.reset_mock()
        self.assertEqual(publish(report,api),'existing')
        api.assert_called_once_with('list')

    def test_pair_mismatch_shows_candidate_pairs_without_private_cells(self):
        report = self.report(issues=[dict(code='original_pair_mismatch',row=32,candidatePairs=[4])],
            reviewDetails=[dict(row=32,group='А-4-1',pair='1',code='original_pair_mismatch',
                                candidatePairs=[4],subjects=[],private='DO_NOT_PUBLISH')])
        _,body,_ = issue_for(report)
        self.assertIn('Возможные номера пар в основной базе: 4',body)
        self.assertIn('номер пары автоматически не изменён',body)
        self.assertNotIn('DO_NOT_PUBLISH',body)
