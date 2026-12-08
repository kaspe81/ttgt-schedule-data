from datetime import date, timedelta
import copy
import unittest

from scripts.semester_calendar import load_calendar, validate_calendar, week_on
from scripts.semester_identity import Catalog, reconcile, fixture_slot_comparison, verify_calendar_anchor
from scripts.semester_pdf import SemesterPDFError
from test_semester_source import candidate


def seed():
    return dict(
        formatVersion=1,
        groups=[dict(id=f'g{i}', name=f'А-{i}-1', course=i) for i in range(1, 5)],
        subjects=[dict(id='s1', name='История')],
        teachers=[dict(id='t1', name='Петров А. А.')],
        rooms=[dict(id='r1', name='100 а/1'), dict(id='r2', name='100а/2')],
        semesters=[dict(id='term', **{'from':'2026-09-01', 'through':'2026-12-31',
                                      'firstWeekMonday':'2026-08-31', 'bellProfileId':'b'})],
        bellProfiles=[], baseSlots=[],
    )


class CalendarTests(unittest.TestCase):
    def test_calendar_boundary_and_parity(self):
        value = load_calendar()
        for day, expected in [('2026-11-22', None), ('2026-11-23', 1),
                              ('2026-11-30', 2), ('2026-12-07', 1),
                              ('2026-12-13', 1), ('2026-12-14', 2),
                              ('2027-01-01', 2), ('2027-01-04', 1),
                              ('2027-05-24', 1), ('2027-05-31', 2), ('2027-06-01', 2),
                              ('2027-06-07', 1), ('2027-06-15', 2), ('2027-06-28', 2),
                              ('2027-08-29', 2), ('2027-08-30', 1), ('2027-08-31', 1),
                              ('2027-09-01', None)]:
            with self.subTest(day=day):
                self.assertEqual(week_on(date.fromisoformat(day), value), expected)
        self.assertEqual(value['scope'], 'allGroups')
        self.assertFalse(value['scheduleIncluded'])

    def test_continuous_parity_through_august(self):
        value = load_calendar()
        start, end = date(2026, 11, 23), date(2027, 8, 31)
        self.assertEqual(value['firstWeekMonday'], start.isoformat())
        self.assertEqual(value['through'], end.isoformat())
        self.assertEqual(value['status'], 'provisional')
        for offset in range((end - start).days + 1):
            day = start + timedelta(days=offset)
            self.assertEqual(week_on(day, value), offset // 7 % 2 + 1)
        self.assertIsNone(week_on(end + timedelta(days=1), value))

    def test_bad_calendar_fails_closed(self):
        original = load_calendar()
        for key, value in [('firstWeekMonday', '2026-11-24'), ('through', '2026-11-01'),
                           ('scope', 'oneGroup'), ('scheduleIncluded', True), ('status', 'official'),
                           ('formatVersion', True)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_calendar(dict(original, **{key: value}))

    def test_anchor_matches_reference(self):
        current = seed()
        self.assertEqual(verify_calendar_anchor(current)['fixtureWeek'], 1)
        current['semesters'][0]['firstWeekMonday'] = '2026-09-07'
        with self.assertRaises(SemesterPDFError):
            verify_calendar_anchor(current)


class IdentityTests(unittest.TestCase):
    def test_strict_ids_and_parallel_assignments(self):
        c = candidate()
        c['courses'][0]['cells'][0]['lessons'] = [
            dict(subject='История', teacher='Петров А.А.', room='100а/1', subgroup=None),
            dict(subject='История', teacher='Петров А.А.', room='100а/2', subgroup=None),
        ]
        mapped, unknown, report = reconcile(c, seed())
        self.assertFalse(unknown)
        self.assertEqual(len(mapped), 200)
        self.assertEqual(mapped['g1', 1, 1, 'pair:1'],
                         [('s1', ('t1',), ('r1',), None), ('s1', ('t1',), ('r2',), None)])
        self.assertFalse(report['publicationReady'])

    def test_new_and_ambiguous_names_are_not_invented(self):
        current = seed()
        current['teachers'].append(dict(id='t2', name='Петров А.  А.'))
        self.assertEqual(Catalog(current).match('teacher', 'Петров А.А.')[1], 'ambiguous')
        c = candidate()
        c['courses'][0]['cells'][0]['lessons'] = [
            dict(subject='Истори', teacher='Петров А.А.', room='100а/1', subgroup=None)]
        mapped, unknown, report = reconcile(c, current)
        self.assertEqual(unknown, {('subject','Истори'): 'unknown', ('teacher','Петров А.А.'): 'ambiguous'})
        self.assertEqual(report['unresolvedCells'], 1)
        self.assertNotIn(('g1', 1, 1, 'pair:1'), mapped)

    def test_wrong_course_and_unknown_cell_do_not_become_empty(self):
        c = candidate()
        c['courses'][1]['cells'][0]['lessons'] = None
        current = seed()
        current['groups'][0]['course'] = 2
        mapped, unknown, report = reconcile(c, current)
        self.assertEqual(unknown[('group','А-1-1')], 'course_mismatch')
        self.assertEqual(report['unresolvedCells'], 51)

    def test_canonical_slot_comparison_checks_ids_and_not_only_names(self):
        current = seed()
        current['baseSlots'] = [dict(semesterId='term', groupId='g1', week=1, weekday=1,
                                     slot='pair:1', lessons=[dict(subjectId='s1', teacherIds=['t1'],
                                     roomIds=['r1'], subgroup=None)])]
        pos = ('g1', 1, 1, 'pair:1')
        self.assertEqual(fixture_slot_comparison({pos:[('s1',('t1',),('r1',),None)]}, current)['matchedCells'], 1)
        self.assertEqual(fixture_slot_comparison({pos:[('s1',('t1',),('r2',),None)]}, current)['matchedCells'], 0)
