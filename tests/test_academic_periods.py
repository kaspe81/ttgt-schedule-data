from datetime import date, timedelta
import copy
import unittest

from scripts.academic_calendar import AcademicCalendar, load
from scripts.academic_periods import activity_on, build, validate
from scripts.resolve import data_bytes, digest
from scripts.semester_calendar import load_calendar, week_on


class AcademicPeriodsTests(unittest.TestCase):
    def setUp(self):
        self.annual = load()
        self.value = build(self.annual)

    def test_all_dates_and_groups_match_source(self):
        source = AcademicCalendar(self.annual)
        checked = 0
        for group in source.groups:
            day = source.start
            while day <= source.end:
                expected = source.activity_on(group, day)
                actual = activity_on(self.value, group, day)
                self.assertEqual(actual['activity'], expected['activity'])
                self.assertTrue(actual['from'] <= day.isoformat() <= actual['through'])
                checked += 1
                day += timedelta(days=1)
        self.assertEqual(checked, 77 * 365)

    def test_a41_transitions_and_future_base_not_available(self):
        def get(day, semesters=()):
            return activity_on(self.value, 'А-4-1', date.fromisoformat(day),
                               available_semesters=semesters)
        self.assertEqual(get('2026-12-08', (1,))['displayMode'], 'schedule')
        self.assertEqual(get('2026-12-15', (1,))['label'], 'Текущий контроль знаний')
        self.assertEqual(get('2027-01-12', (1,))['displayMode'], 'schedule_unavailable')
        self.assertEqual(get('2027-01-12', (1, 2))['displayMode'], 'schedule')
        self.assertEqual(get('2027-01-12')['weeks'], 7)
        self.assertEqual(get('2027-01-12')['nextPeriod']['from'], '2027-03-02')
        for day, label, weeks in [
            ('2027-03-02', 'Производственная практика', 10),
            ('2027-05-11', 'Промежуточная аттестация', 1),
            ('2027-05-18', 'Подготовка к ГИА', 4),
            ('2027-06-15', 'ГИА', 2),
        ]:
            with self.subTest(day=day):
                state = get(day, (1, 2))
                self.assertEqual((state['label'], state['displayMode'], state['weeks']),
                                 (label, 'period', weeks))

    def test_activity_can_change_midweek_without_resetting_parity(self):
        parity = load_calendar()
        cases = [
            ('2026-12-28', 2, 'theory'),
            ('2026-12-29', 2, 'vacation'),
            ('2027-01-03', 2, 'vacation'),
            ('2027-01-04', 1, 'vacation'),
            ('2027-01-11', 2, 'vacation'),
            ('2027-01-12', 2, 'theory'),
            ('2027-03-01', 1, 'theory'),
            ('2027-03-02', 1, 'industrial_practice'),
            ('2027-03-07', 1, 'industrial_practice'),
            ('2027-03-08', 2, 'industrial_practice'),
            ('2027-05-10', 1, 'industrial_practice'),
            ('2027-05-11', 1, 'intermediate_assessment'),
            ('2027-05-17', 2, 'intermediate_assessment'),
            ('2027-05-18', 2, 'final_assessment_preparation'),
            ('2027-05-31', 2, 'final_assessment_preparation'),
            ('2027-06-01', 2, 'final_assessment_preparation'),
            ('2027-06-15', 2, 'final_assessment'),
            ('2027-06-29', 2, 'absent_week'),
            ('2027-08-29', 2, 'absent_week'),
            ('2027-08-30', 1, 'absent_week'),
            ('2027-08-31', 1, 'absent_week'),
        ]
        for raw, week, activity in cases:
            with self.subTest(day=raw):
                day = date.fromisoformat(raw)
                self.assertEqual(week_on(day, parity), week)
                self.assertEqual(activity_on(self.value, 'А-4-1', day)['activity'], activity)

    def test_all_groups_keep_exact_source_boundaries_independent_of_parity(self):
        parity = load_calendar()
        source = AcademicCalendar(self.annual)
        checked = 0
        for group, profile in source.groups.items():
            for begin, end, code in profile['periods']:
                start = source.start + timedelta(days=(begin - 1) * 7)
                actual = activity_on(self.value, group, start)
                self.assertEqual(actual['from'], start.isoformat())
                self.assertEqual(actual['activity'], self.annual['activityCodes'][code])
                if begin > 1:
                    previous = start - timedelta(days=1)
                    self.assertEqual(start.isoweekday(), 2)
                    self.assertEqual(previous.isoweekday(), 1)
                    self.assertEqual(week_on(start, parity), week_on(previous, parity)
                                     if start.isoformat() <= parity['through'] else None)
                    checked += 1
        self.assertGreater(checked, 0)

    def test_calendar_only_group_is_included(self):
        result = activity_on(self.value, 'П-4-1', date(2026, 12, 8))
        self.assertEqual(result['label'], 'Производственная практика')
        self.assertEqual(result['weeks'], 17)
        future = activity_on(self.value, 'П-4-1', date(2027, 1, 12))
        self.assertEqual(future['displayMode'], 'schedule_unavailable')
        self.assertEqual(future['weeks'], 12)

    def test_unknown_does_not_infer_vacation_or_empty_schedule(self):
        self.assertIsNone(activity_on(self.value, 'А-9-9', date(2027, 1, 1)))
        self.assertIsNone(activity_on(self.value, 'А-4-1', date(2027, 9, 1)))
        result = activity_on(self.value, 'А-4-1', date(2027, 8, 31))
        self.assertEqual(result['activity'], 'absent_week')
        self.assertIsNone(result['nextPeriod'])
        self.assertEqual(result['through'], '2027-08-31')

    def test_profiles_are_compact_and_revision_deterministic(self):
        self.assertEqual(len(self.value['profiles']), 47)
        self.assertEqual(len(self.value['groups']), 77)
        self.assertEqual(self.value, build(self.annual))
        body = {k: v for k, v in self.value.items() if k != 'revision'}
        self.assertEqual(self.value['revision'], 'sha256:' + digest(data_bytes(body)))
        self.assertFalse(self.value['scheduleIncluded'])
        self.assertEqual(validate(self.value, self.annual), self.value)
        damaged = copy.deepcopy(self.value)
        damaged['profiles'][0]['periods'][0]['through'] = '2026-12-31'
        with self.assertRaisesRegex(ValueError, 'projection mismatch'):
            validate(damaged, self.annual)
