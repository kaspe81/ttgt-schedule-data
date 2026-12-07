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
