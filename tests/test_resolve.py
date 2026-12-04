import copy
import unittest

from helpers import document, example_reference, row
from scripts.matching import ReferenceMatcher
from scripts.prepare_reference import chunks, restore
from scripts.resolve import Reference, Review, base_version, data_bytes, resolve


class ResolveTests(unittest.TestCase):
    def setUp(self):
        self.value = example_reference()
        self.reference = Reference(self.value)

    def test_cancellation_keeps_other_subgroup_and_base(self):
        original = copy.deepcopy(self.value)
        updates, issues, _ = resolve(self.reference, document(row(group='A-1-1')))
        self.assertEqual(issues, [])
        self.assertEqual([x['id'] for x in updates[0]['lessons']], ['l2'])
        self.assertEqual(self.value, original)

    def test_addition_with_ambiguous_room_uses_raw_label(self):
        updates, issues, warnings = resolve(self.reference, document(
            row(pair='2', original='', change='Физ. Петров АА', room='100/а')
        ))
        self.assertEqual(issues, [])
        self.assertEqual(warnings[0]['code'], 'unresolved_room')
        lesson = updates[0]['lessons'][0]
        self.assertEqual((lesson['subjectId'], lesson['teacherIds']), ('s2', ['t1']))
        self.assertEqual(lesson['roomIds'], [])
        self.assertEqual(lesson['unresolvedRoomLabels'], ['100/а'])

    def test_room_only_and_exact_new_value(self):
        updates, issues, _ = resolve(self.reference, document(row(change='', room='200')))
        self.assertEqual(issues, [])
        revised = updates[0]['lessons'][1]
        self.assertEqual((revised['subjectId'], revised['teacherIds'], revised['roomIds']),
                         ('s1', ['t1'], ['r2']))

    def test_original_subgroup_cannot_be_overwritten_by_new_wrong_label(self):
        updates, issues, _ = resolve(self.reference, document(row(change='Физика 2 п/гр Петров А.А.')))
        self.assertEqual(updates, [])
        self.assertEqual(issues[0]['code'], 'replacement_overlaps_preserved_subgroup')

    def test_simultaneous_subject_teacher_and_room_change(self):
        updates, issues, _ = resolve(self.reference, document(row(change='Физика Смирнова Н.В.', room='200')))
        self.assertEqual(issues, [])
        revised = updates[0]['lessons'][1]
        self.assertEqual((revised['subjectId'], revised['teacherIds'], revised['roomIds']),
                         ('s2', ['t2'], ['r2']))

    def test_multiple_line_replacements_for_one_pair(self):
        updates, issues, _ = resolve(self.reference, document(
            row(pair='2', original='', change='Физика 1 п/гр Петров А.А.', room='101'),
            row(pair='2', original='', change='Математика 2 п/гр Смирнова Н.В.', room='200',
                row=2, continuation=True),
        ))
        self.assertEqual(issues, [])
        self.assertEqual([x['subgroup'] for x in updates[0]['lessons']], ['1 п/гр', '2 п/гр'])

    def test_multiple_teachers_for_shared_subject(self):
        updates, issues, _ = resolve(self.reference, document(
            row(pair='2', original='', change='Физика Петров А.А.; Смирнова Н.В.')
        ))
        self.assertEqual(issues, [])
        self.assertEqual(updates[0]['lessons'][0]['teacherIds'], ['t1', 't2'])

    def test_ambiguous_teacher_does_not_apply(self):
        updates, issues, _ = resolve(self.reference, document(row(change='Физика Смирнова С.В.')))
        self.assertEqual(updates, [])
        self.assertEqual(issues[0]['code'], 'ambiguous_teacher')

    def test_unknown_group_does_not_apply(self):
        updates, issues, _ = resolve(self.reference, document(row(group='Б-1-1')))
        self.assertEqual(updates, [])
        self.assertEqual(issues[0]['code'], 'unknown_group')

    def test_duplicate_slot_rejected_for_publication(self):
        _, issues, _ = resolve(self.reference, document(row(), row(row=2)))
        self.assertEqual(issues, [dict(code='duplicate_or_detached_slot', row=2)])

    def test_wrong_week_and_semester_rejected(self):
        for item, pattern in [(document(week=1), 'wrong_academic_week'),
                              (document(day='2026-12-29'), 'date_outside_semester')]:
            with self.assertRaisesRegex(Review, pattern):
                resolve(self.reference, item)

    def test_unknown_pair(self):
        _, issues, _ = resolve(self.reference, document(row(pair='6')))
        self.assertEqual(issues[0]['code'], 'missing_base_slot')

    def test_conflict_detects_changed_assignment_only(self):
        _, issues, warnings = resolve(self.reference, document(
            row(group='К-1-1', original='', change='Математика Петров А.А.', room='101')
        ))
        self.assertEqual(issues, [])
        self.assertEqual({w['code'] for w in warnings},
                         {'potential_teacherIds_conflict', 'potential_roomIds_conflict'})

    def test_cannot_add_on_nonempty_slot_without_target(self):
        _, issues, _ = resolve(self.reference, document(row(original='', change='Физика Петров А.А.')))
        self.assertEqual(issues[0]['code'], 'addition_collides_with_base')

    def test_missing_original_is_not_implicit_cancellation(self):
        _, issues, _ = resolve(self.reference, document(row(pair='2', original='')))
        self.assertEqual(issues[0]['code'], 'ambiguous_cancellation')

    def test_reference_is_versioned_and_roundtrips_through_secrets(self):
        self.assertEqual(restore(chunks(data_bytes(self.value))), data_bytes(self.value))
        self.value['groups'].append(dict(id='g3', name='Б-1-1'))
        self.assertNotEqual(base_version(self.value), self.value['baseVersion'])
        with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
            Reference(self.value)

    def test_expands_leading_subject_abbreviation_to_existing_id(self):
        self.value['subjects'].append(dict(id='s4', name='Прикладная механика (по видам транспорта)'))
        self.value['baseVersion'] = base_version(self.value)
        reference = Reference(self.value)
        updates, issues, _ = resolve(reference, document(row(
            pair='2', original='', change='Прикл. механика (по видам транспорта) Петров А.А.',
        )))
        self.assertEqual(issues, [])
        self.assertEqual(updates[0]['lessons'][0]['subjectId'], 's4')

    def test_abbreviation_requires_exact_remaining_words_and_one_candidate(self):
        names = ['Экономический анализ перевозок', 'Эконометрический анализ перевозок']
        matcher = ReferenceMatcher(names, {}, subject=True)
        match = matcher.resolve('Эконом. анализ перевозок')
        self.assertCountEqual(match.candidates, names)
        self.assertIsNone(match.value)
        self.assertEqual(matcher.resolve('Эконом. анализ').candidates, ())
        self.assertEqual(matcher.resolve('Эконом. анализ предприятий').candidates, ())
        self.assertEqual(matcher.resolve(names[0]).value, names[0])

    def test_abbreviation_never_guesses_an_unknown_teacher(self):
        _, issues, _ = resolve(self.reference, document(row(change='Физика Смирнова Н.К.')))
        # Two known names cannot be chosen by similarity or by their assignment.
        self.assertEqual(issues[0]['code'], 'unknown_teacher')
