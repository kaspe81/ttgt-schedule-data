import copy
import unittest

from helpers import document, example_reference, lesson, row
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

    def test_verified_professional_language_abbreviation(self):
        canonical = 'Иностранный язык в проф.деятельности'
        self.value['subjects'].append(dict(id='s4', name=canonical))
        self.value['baseVersion'] = base_version(self.value)
        reference = Reference(self.value)
        updates, issues, _ = resolve(reference, document(row(
            pair='2', original='', change='Ин яз в проф деятельн Петров А.А.', room='101',
        )))
        self.assertEqual(issues, [])
        self.assertEqual(updates[0]['lessons'][0]['subjectId'], 's4')
        self.assertEqual(updates[0]['lessons'][0]['teacherIds'], ['t1'])
        self.assertEqual(updates[0]['lessons'][0]['roomIds'], ['r1'])
        self.assertEqual(reference.matchers['subject'].resolve('Ин яз в проф деятельн').method,
                         'verified_subject_alias')

    def test_verified_alias_never_invents_missing_subject_or_guesses_other_shortening(self):
        printed = 'Ин яз в проф деятельн'
        canonical = 'Иностранный язык в проф.деятельности'
        self.assertEqual(ReferenceMatcher(['Иностранный язык'], {}, subject=True).resolve(printed).candidates, ())
        matcher = ReferenceMatcher([canonical], {}, subject=True)
        self.assertEqual(matcher.resolve('Ин яз в проф дисциплин').candidates, ())
        self.assertEqual(ReferenceMatcher([printed], {}).resolve(printed).method, 'exact')
        explicit = ReferenceMatcher([canonical, 'Иностранный язык'],
                                    {printed: ['Иностранный язык']}, subject=True)
        self.assertEqual(explicit.resolve(printed).value, 'Иностранный язык')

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

    def test_multiple_prefixes_and_printed_middle_contractions(self):
        names = ['Технология механического производства строительных материалов',
                 'Технология механического проектирования строительных материалов']
        matcher = ReferenceMatcher(names, {}, subject=True)
        self.assertEqual(matcher.resolve('Техн мех пр-ва строит материалов').value, names[0])
        self.assertCountEqual(matcher.resolve('Техн мех про строит материалов').candidates, names)
        self.assertFalse(matcher.resolve('Техн мех материалов').candidates)
        self.assertFalse(matcher.resolve('Техн мех строит пр-ва материалов').candidates)

    def test_ambiguous_subject_uses_same_group_and_printed_teacher(self):
        self.value['aliases']['subject']['Наука'] = ['История', 'Физика']
        next(slot for slot in self.value['baseSlots']
             if slot['groupId'] == 'g1' and slot['weekday'] == 1 and slot['slot'] == 'pair:2'
             )['lessons'] = [lesson('l3', subject='s2', teacher='t3')]
        self.value['baseVersion'] = base_version(self.value)
        reference = Reference(self.value)
        additions = document(row(pair='2', original='', change='Наука Смирнова Н.С.'))
        updates, issues, _ = resolve(reference, additions)
        self.assertEqual(issues, [])
        self.assertEqual(updates[0]['lessons'][0]['subjectId'], 's2')
        self.assertEqual(updates[0]['lessons'][0]['teacherIds'], ['t3'])
        _, issues, _ = resolve(reference, document(row(pair='2', original='', change='Наука Смирнова М.В.')))
        self.assertEqual(issues[0]['code'], 'ambiguous_subject')

    def test_course_context_requires_subject_studied_by_group(self):
        for group in self.value['groups']:
            group['course'] = 1
        self.value['aliases']['subject']['Наука'] = ['История', 'Физика']
        for group, teacher in [('g1', 't2'), ('g2', 't4')]:
            next(slot for slot in self.value['baseSlots']
                 if slot['groupId'] == group and slot['weekday'] == 1 and slot['slot'] == 'pair:2'
                 )['lessons'] = [lesson(f'l-{teacher}', subject='s2', teacher=teacher)]
        self.value['baseVersion'] = base_version(self.value)
        reference = Reference(self.value)
        self.assertEqual(reference.replacement_subject('Наука', '2026', 'g1', ['t4']), 's2')
        # A course assignment cannot select a subject absent from the recipient group.
        with self.assertRaisesRegex(Review, 'ambiguous_subject'):
            reference.replacement_subject('Наука', '2026', 'g2', ['t1'])

    def contextual_reference(self, *, ambiguous=False):
        titles = ['Технология механического производства строительных материалов',
                  'Технология механического проектирования строительных материалов']
        for i, title in enumerate(titles):
            self.value['subjects'].append(dict(id=f'context{i}', name=title))
        slot = next(s for s in self.value['baseSlots']
                    if s['groupId'] == 'g1' and s['weekday'] == 1 and s['slot'] == 'pair:2')
        slot['lessons'] = [lesson('context-lesson', subject='context0', teacher='t1')]
        if ambiguous:
            slot['lessons'].append(lesson('context-other', subject='context1', teacher='t1'))
        self.value['baseVersion'] = base_version(self.value)
        return Reference(self.value)

    def test_all_words_shortened_with_independent_group_teacher_context(self):
        reference = self.contextual_reference()
        text = 'Техн мех про строит матер'
        self.assertEqual(reference.matchers['subject'].resolve(text).candidates, ())
        self.assertEqual(len(reference.matchers['subject'].contextual_candidates(text)), 2)
        updates, issues, _ = resolve(reference, document(row(
            pair='2', original='', change=text + ' Петров А.А.', room='101')))
        self.assertEqual(issues, [])
        self.assertEqual(updates[0]['lessons'][0]['subjectId'], 'context0')

    def test_weak_match_without_context_or_with_ambiguity_is_not_published(self):
        reference = self.contextual_reference()
        text = 'Техн мех про строит матер'
        for change in (text + ' Смирнова Н.В.', text):
            _, issues, _ = resolve(reference, document(row(pair='2', original='', change=change)))
            self.assertTrue(issues)
        _, issues, _ = resolve(reference, document(row(
            group='К-1-1', pair='2', original='', change=text + ' Петров А.А.')))
        self.assertEqual(issues[0]['code'], 'unconfirmed_subject')
        # Separate context with both subjects taught by the same teacher.
        slot = next(s for s in self.value['baseSlots']
                    if s['groupId'] == 'g1' and s['weekday'] == 1 and s['slot'] == 'pair:2')
        slot['lessons'].append(lesson('context-other', subject='context1', teacher='t1'))
        self.value['baseVersion'] = base_version(self.value)
        _, issues, _ = resolve(Reference(self.value), document(row(
            pair='2', original='', change=text + ' Петров А.А.')))
        self.assertEqual(issues[0]['code'], 'ambiguous_subject')

    def test_weak_matching_requires_complete_ordered_words_and_enough_evidence(self):
        matcher = self.contextual_reference().matchers['subject']
        for printed in ('Техн мех про матер', 'Техн про мех строит матер',
                        'Те ме пр ст ма', 'Техн мех про строит детали'):
            self.assertEqual(matcher.contextual_candidates(printed), (), printed)
        self.assertEqual(ReferenceMatcher(['Иностранный язык в профессиональной деятельности'], {},
                                          subject=True).contextual_candidates('Ин яз в проф деятельн'),
                         ('Иностранный язык в профессиональной деятельности',))

    def test_weak_original_cancellation_requires_printed_teacher_and_unique_cell(self):
        reference = self.contextual_reference()
        text = 'Техн мех про строит матер'
        # Monday is used for the independently known original slot.
        updates, issues, _ = resolve(reference, document(row(
            pair='2', original=text + ' Петров А.А.', change='снят'),
            day='2026-11-30'))
        self.assertEqual(issues, [])
        self.assertEqual(updates[0]['lessons'], [])
        for original in (text, text + ' Смирнова Н.В.'):
            _, issues, _ = resolve(reference, document(row(pair='2', original=original,
                                                          change='снят'), day='2026-11-30'))
            self.assertTrue(issues)

    def test_exact_subject_without_teacher_requires_single_original_lesson(self):
        change = document(row(original='История', change='История Смирнова М.В.'))
        _, issues, _ = resolve(self.reference, change)
        self.assertEqual(issues[0]['code'], 'original_teacher_missing')
        next(slot for slot in self.value['baseSlots']
             if slot['groupId'] == 'g1' and slot['weekday'] == 2 and slot['slot'] == 'pair:1'
             )['lessons'] = [lesson()]
        self.value['baseVersion'] = base_version(self.value)
        updates, issues, _ = resolve(Reference(self.value), change)
        self.assertEqual(issues, [])
        self.assertEqual(updates[0]['lessons'][0]['teacherIds'], ['t4'])
