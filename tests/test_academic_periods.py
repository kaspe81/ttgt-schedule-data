from datetime import date, timedelta
import copy
import unittest

from scripts.academic_calendar import AcademicCalendar, load
from scripts.academic_periods import activity_on, build, validate
from scripts.resolve import data_bytes, digest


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
