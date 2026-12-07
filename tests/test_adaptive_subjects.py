"""Archive-inspired regression cases using synthetic, non-secret references."""
import unittest

from helpers import document, example_reference, lesson, row
from scripts.matching import ReferenceMatcher, one_edit
from scripts.resolve import Reference, base_version, resolve


# These expected names are test fixtures, not additions to the production
# catalog; the current semester reference may not include an old discipline.
CASES = (
    ('ОБЗР', 'Основы безопасности и защиты Родины'),
    ('ИТ в ПД', 'Информационные технологии в профессиональной деятельности'),
    ('АСУЖТ', 'Автоматизированные системы управления на железнодорожном транспорте'),
    ('Технология НК рельсов', 'Технология неразрушающего контроля рельсов'),
    ('Тех экспл ж.д пути и сооружений', 'Техническая эксплуатация железнодорожного пути и сооружений'),
    ('Уст-во и ТО электрич подстанций', 'Устройство и техническое обслуживание электрических подстанций'),
    ('Слесарь по ремонту ПМ и механизм', 'Слесарь по ремонту путевых машин и механизмов'),
    ('ИТ и автоматизированные системы управления', 'Информационные технологии и автоматизированные системы управления'),
    ('Иностр язык', 'Иностранный язык'),
    ('Безоп жизнедеятельн', 'Безопасность жизнедеятельности'),
    ('Технические стредства', 'Технические средства'),
    ('Програмиров микроконтролеров', 'Программирование микроконтролеров'),
    ('Настройка прошраммных систем', 'Настройка программных систем'),
    ('Основы технической экплуатации', 'Основы технической эксплуатации'),
    ('Математка', 'Математика'),
    ('Механическая часть ЭПС', 'ЭПС. Механическая часть'),
    ('Технология перевозочного процесса', 'Технология перевозочного процесса (по видам транспорта)'),
    ('Обеспечение грузовых перевозок', 'Обеспечение грузовых перевозок (по видам транспорта)'),
)


def reference_for(*titles, support=True, ambiguous=False):
    value = example_reference()
    # Existing fixture already has Математика.
    known = {x['name']: x['id'] for x in value['subjects']}
    ids = []
    for index, title in enumerate(titles):
        identity = known.get(title, f'adaptive{index}')
        if title not in known:
            value['subjects'].append(dict(id=identity, name=title))
            known[title] = identity
        ids.append(identity)
    slot = next(s for s in value['baseSlots']
                if s['groupId'] == 'g1' and s['weekday'] == 1 and s['slot'] == 'pair:2')
    if support:
        slot['lessons'] = [lesson('adaptive-base', subject=ids[0], teacher='t1')]
        if ambiguous:
            slot['lessons'].append(lesson('adaptive-other', subject=ids[1], teacher='t1'))
    value['baseVersion'] = base_version(value)
    return Reference(value), ids


class AdaptiveSubjectTests(unittest.TestCase):
    def test_archive_examples_are_candidates_not_global_aliases(self):
        for printed, canonical in CASES:
            with self.subTest(printed=printed):
                matcher = ReferenceMatcher([canonical], {}, subject=True)
                self.assertIn(canonical, matcher.contextual_candidates(printed))

    def test_archive_examples_resolve_to_existing_id_with_context(self):
        for printed, canonical in CASES:
            with self.subTest(printed=printed):
                reference, ids = reference_for(canonical)
                updates, issues, _ = resolve(reference, document(row(
                    pair='2', original='', change=printed + ' Петров А.А.', room='101')))
                self.assertEqual(issues, [])
                self.assertEqual(updates[0]['lessons'][0]['subjectId'], ids[0])
                self.assertEqual(updates[0]['lessons'][0]['teacherIds'], ['t1'])
                self.assertEqual(updates[0]['lessons'][0]['roomIds'], ['r1'])

    def test_weak_rules_require_independent_context(self):
        for printed, canonical in CASES:
            matcher = ReferenceMatcher([canonical], {}, subject=True)
            if matcher.resolve(printed).candidates:
                continue  # Existing strict behavior is intentionally unchanged.
            reference, _ = reference_for(canonical, support=False)
            with self.subTest(printed=printed):
                updates, issues, _ = resolve(reference, document(row(
                    pair='2', original='', change=printed + ' Петров А.А.')))
                self.assertEqual(updates, [])
                self.assertEqual(issues[0]['code'], 'unconfirmed_subject')

    def test_unknown_subject_and_unknown_acronym_stay_unknown(self):
        reference, _ = reference_for('Техническая эксплуатация железнодорожного пути')
        for printed in ('Техническая эксплуатация ЖБ пути', 'Тех экспл', 'ТО', 'ТЭЖП'):
            with self.subTest(printed=printed):
                updates, issues, _ = resolve(reference, document(row(
                    pair='2', original='', change=printed + ' Петров А.А.')))
                self.assertEqual(updates, [])
                self.assertTrue(issues)

    def test_two_different_matching_disciplines_are_not_guessed(self):
        # Exact/punctuation matches retain their priority. For a typo that
        # yields two real candidates, neither can be guessed.
        reference, _ = reference_for('Технические средства',
                                     'Технические следства', ambiguous=True)
        updates, issues, _ = resolve(reference, document(row(
            pair='2', original='', change='Технические седства Петров А.А.')))
        self.assertEqual(updates, [])
        self.assertEqual(issues[0]['code'], 'ambiguous_subject')

    def test_alias_proposals_do_not_create_absent_entities(self):
        matcher = ReferenceMatcher(['История'], {}, subject=True)
        self.assertEqual(matcher.contextual_candidates('ОБЗР'), ())
        self.assertEqual(matcher.contextual_candidates('АСУЖТ'), ())

    def test_exact_and_reference_aliases_have_priority(self):
        exact = 'Механическая часть ЭПС'
        reordered = 'ЭПС. Механическая часть'
        matcher = ReferenceMatcher([exact, reordered], {}, subject=True)
        self.assertEqual(matcher.resolve(exact).value, exact)
        matcher = ReferenceMatcher([reordered, 'История'],
                                   {exact: ['История']}, subject=True)
        self.assertEqual(matcher.resolve(exact).value, 'История')

    def test_no_arbitrary_missing_words_or_fuzzy_reordering(self):
        title = 'Технология перевозочного процесса (по видам транспорта)'
        matcher = ReferenceMatcher([title], {}, subject=True)
        for printed in ('Технология процесса', 'Процесса перевозоч технология',
                        'Техн процесса', 'Технология перевозочного'):
            self.assertEqual(matcher.contextual_candidates(printed), (), printed)
        matcher = ReferenceMatcher(['Основы безопасности движения поездов'], {}, subject=True)
        self.assertEqual(matcher.contextual_candidates('Основы движения безопасности'), ())
        matcher = ReferenceMatcher(['Безопасность движения поездов (для машинистов)'], {}, subject=True)
        self.assertEqual(matcher.contextual_candidates('Безопасность движения поездов'), ())

    def test_typo_budget_and_no_short_fuzzy_words(self):
        matcher = ReferenceMatcher(['Технические средства управления'], {}, subject=True)
        for printed in ('Технческые стредства управления', 'Технические средства ремонта',
                        'Технические средства', 'Технические стредства управленя'):
            self.assertEqual(matcher.contextual_candidates(printed), (), printed)
        self.assertFalse(one_edit('abcd', 'badc'))
        self.assertTrue(one_edit('средства', 'стредства'))
        self.assertTrue(one_edit('абвг', 'абгв'))
        self.assertFalse(one_edit('абвг', 'абвг'))

    def test_no_combining_fuzzy_teacher_and_fuzzy_subject(self):
        reference, _ = reference_for('Технические средства')
        self.assertFalse(reference.confirmed_teacher('Петрав А.А.'))
        updates, issues, _ = resolve(reference, document(row(
            pair='2', original='', change='Технические стредства Петрав А.А.')))
        self.assertEqual(updates, [])
        self.assertTrue(issues)

    def test_original_cancellation_requires_unique_printed_teacher(self):
        reference, _ = reference_for('Технические средства')
        updates, issues, _ = resolve(reference, document(row(
            pair='2', original='Технические стредства Петров А.А.', change='снят'),
            day='2026-11-30'))
        self.assertEqual(issues, [])
        self.assertEqual(updates[0]['lessons'], [])
        for original in ('Технические стредства', 'Технические стредства Петрав А.А.'):
            updates, issues, _ = resolve(reference, document(row(
                pair='2', original=original, change='снят'), day='2026-11-30'))
            self.assertEqual(updates, [])
            self.assertTrue(issues)
