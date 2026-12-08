import copy
from datetime import date
import unittest

from scripts.academic_calendar import AcademicCalendar, load, validate


class AnnualCalendarTests(unittest.TestCase):
    def setUp(self):
        self.data = load()
        self.calendar = AcademicCalendar(self.data)

    def test_inventory_and_all_theory_totals(self):
        self.assertEqual(len(self.calendar.groups), 77)
        self.assertEqual(len(self.data['profiles']), 47)
        self.assertEqual([sum(g.split('-')[1] == str(n) for g in self.calendar.groups)
                          for n in range(1, 5)], [19, 18, 20, 20])
        self.assertEqual(len(self.calendar.groups) * self.data['sourceWeek']['count'], 4004)
        self.assertFalse(self.data['scheduleIncluded'])

    def test_a41_exact_source_boundaries(self):
        expected = [
            ('2026-12-14', 'theory', 15), ('2026-12-15', 'current_control', 16),
            ('2026-12-28', 'theory', 17), ('2026-12-29', 'vacation', 18),
            ('2027-01-11', 'vacation', 19), ('2027-01-12', 'theory', 20),
            ('2027-03-01', 'theory', 26), ('2027-03-02', 'industrial_practice', 27),
            ('2027-05-10', 'industrial_practice', 36), ('2027-05-11', 'intermediate_assessment', 37),
            ('2027-05-18', 'final_assessment_preparation', 38), ('2027-06-14', 'final_assessment_preparation', 41),
            ('2027-06-15', 'final_assessment', 42), ('2027-06-28', 'final_assessment', 43),
            ('2027-06-29', 'absent_week', 44), ('2027-08-31', 'absent_week', 52),
        ]
        for day, kind, week in expected:
            with self.subTest(day=day):
                result = self.calendar.activity_on('А-4-1', date.fromisoformat(day))
                self.assertEqual((result['activity'], result['sourceWeek']), (kind, week))
        self.assertEqual(self.calendar.groups['А-4-1']['theoryWeeks'], [17, 7])

    def test_last_week_has_eight_days_and_unknown_is_not_absent(self):
        self.assertEqual(self.calendar.activity_on('А-1-1', date(2027, 8, 31))['sourceWeek'], 52)
        self.assertIsNone(self.calendar.activity_on('А-1-1', date(2027, 9, 1)))
        self.assertIsNone(self.calendar.activity_on('А-9-9', date(2027, 1, 1)))

    def test_practice_kinds_remain_distinct(self):
        self.assertEqual(self.calendar.activity_on('Р-4-1', date(2027, 2, 23))['activity'], 'educational_practice')
        self.assertEqual(self.calendar.activity_on('Д-4-1', date(2027, 4, 20))['activity'], 'pre_diploma_practice')
        self.assertEqual(self.calendar.activity_on('А-4-1', date(2027, 4, 20))['activity'], 'industrial_practice')

    def test_validation_rejects_gaps_bad_counts_duplicates_and_schedule(self):
        for mutation in ('gap', 'count', 'duplicate', 'schedule'):
            value = copy.deepcopy(self.data)
            if mutation == 'gap':
                value['profiles'][0]['periods'][0][0] = 2
            elif mutation == 'count':
                value['profiles'][0]['theoryWeeks'][0] = 18
            elif mutation == 'duplicate':
                value['profiles'][1]['groups'].append(value['profiles'][0]['groups'][0])
            else:
                value['scheduleIncluded'] = True
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                validate(value)

    def test_extra_group_is_not_assigned_an_android_id(self):
        result = self.calendar.compare_groups(set(self.calendar.groups) - {'П-4-1'})
        self.assertEqual(result, {'matchedGroups': 76, 'onlyInAnnualCalendar': ['П-4-1'],
                                  'missingFromAnnualCalendar': []})
