from unittest import TestCase

from helpers import example_reference, document, row
from scripts.resolve import Reference, resolve
from scripts.group_publication import build_group_snapshot

SHA = 'a' * 64


class GroupPublicationTests(TestCase):
    def setUp(self):
        self.ref = Reference(example_reference(), subject_mode='keyword')
        self.good = row(group='А-1-1', pair='1', row=1)
        self.bad = row(group='К-1-1', pair='2', original='',
                       change='Несуществующая дисциплина Петров А.А.', room='101', row=2)

    def build(self, *rows):
        doc = document(*rows)
        overrides, issues, _ = resolve(self.ref, doc)
        return build_group_snapshot(self.ref, doc, overrides, issues, SHA)

    def test_partial_group_keeps_complete_verified_subgroup_cancellation(self):
        result = self.build(self.good, self.bad)
        groups = {g['groupId']: g for g in result['groups']}
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(groups['g1']['status'], 'verified')
        self.assertEqual([l['teacherIds'] for l in groups['g1']['overrides'][0]['lessons']], [['t2']])
        self.assertEqual(groups['g2']['status'], 'under_review')
        self.assertEqual(groups['g2']['overrides'], [])

    def test_one_error_withholds_entire_group_including_good_slot(self):
        result = self.build(self.good, dict(self.bad, group='А-1-1'))
        groups = {g['groupId']: g for g in result['groups']}
        self.assertEqual(groups['g1']['status'], 'under_review')
        self.assertEqual(groups['g1']['overrides'], [])
        self.assertEqual(groups['g2']['status'], 'verified')
        self.assertEqual(groups['g2']['overrides'], [])

    def test_explicit_verified_no_changes_and_stable_revision(self):
        result = self.build(self.good)
        self.assertEqual(result, self.build(self.good))
        self.assertEqual(result['status'], 'verified')
        self.assertEqual(result['groups'][1], dict(groupId='g2', status='verified',
                                                   reviewCodes=[], overrides=[]))

    def test_document_wide_and_unmapped_issue_blocks_snapshot(self):
        doc = document(self.good)
        for issues in ([dict(code='invalid_pdf')], [dict(code='unknown_group', row=99)]):
            with self.subTest(issues=issues), self.assertRaisesRegex(ValueError, 'document_wide_review'):
                build_group_snapshot(self.ref, doc, [], issues, SHA)
        with self.assertRaisesRegex(ValueError, 'unattributable_document_row'):
            self.build(self.good, dict(self.bad, group='НЕ-1-1'))

    def test_duplicate_slot_withholds_group(self):
        result = self.build(self.good, dict(self.good, row=2))
        self.assertEqual(result['groups'][0]['status'], 'under_review')
        self.assertEqual(result['groups'][0]['overrides'], [])

    def test_missing_override_not_treated_as_no_changes(self):
        result = build_group_snapshot(self.ref, document(self.good), [], [], SHA)
        self.assertEqual(result['groups'][0]['status'], 'under_review')
        self.assertIn('unresolved_group_slots', result['groups'][0]['reviewCodes'])

    def test_unexpected_override_blocks_snapshot(self):
        doc = document(self.good)
        overrides, issues, _ = resolve(self.ref, doc)
        with self.assertRaisesRegex(ValueError, 'unexpected_override_scope'):
            build_group_snapshot(self.ref, doc, [dict(overrides[0], groupId='g2')], issues, SHA)
