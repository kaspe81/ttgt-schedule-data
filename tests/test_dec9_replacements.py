"""Regression for the two remaining unresolved rows on 9 December 2026."""
import copy
import unittest

from helpers import document, example_reference, lesson, row
from scripts.resolve import Reference, base_version, resolve, review_details

TITLE = 'Техническое обслуживание и ремонт оборудования электрических подстанций и сетей'
PRINTED = 'ТО и ремонт оборуд эл подст и сетей'


class Dec9Tests(unittest.TestCase):
    def reference(self, *, repeated=False):
        value = example_reference()
        value['subjects'] += [dict(id='s4',name=TITLE),dict(id='s5',name='Физическая культура')]
        value['teachers'] += [dict(id='t5',name='Есипенко С.Н.'),dict(id='t6',name='Тищенко С.Н.')]
        value['groups'] += [dict(id='g3',name='ЭС-2-1',course=2),dict(id='g4',name='А-4-1',course=4)]
        value['bellProfiles'][0]['usual']['pair:4'] = [810,900]
        def slot(group,pair,lessons,weekday=3):
            return dict(groupId=group,slot=f'pair:{pair}',weekday=weekday,week=1,semesterId='2026',lessons=lessons)
        value['baseSlots'] += [
            slot('g3',4,[]),slot('g3',2,[lesson('es-lesson',subject='s4',teacher='t5')],weekday=1),
            slot('g4',1,[]),slot('g4',4,[lesson('a-lesson',subject='s5',teacher='t6')]),
            slot('g4',2,[lesson('other-lesson',subject='s5',teacher='t6')] if repeated else []),
            slot('g3',1,[]),
        ]
        value['baseVersion'] = base_version(value)
        return Reference(value),value

    def test_confirmed_abbreviation(self):
        reference,_ = self.reference()
        d = document(row(group='ЭС-2-1',pair='4',original='',change=PRINTED+' Есипенко С.Н.',room='101'),day='2026-12-09',week=1)
        self.assertEqual(reference.matchers['subject'].resolve(PRINTED).candidates,())
        self.assertEqual(reference.contextual_subject_ids(PRINTED),{'s4'})
        updates,issues,_ = resolve(reference,d)
        self.assertEqual(issues,[])
        self.assertEqual(updates[0]['lessons'][0]['subjectId'],'s4')
        self.assertEqual(updates[0]['lessons'][0]['teacherIds'],['t5'])

    def test_no_context_no_guess(self):
        reference,_ = self.reference()
        for group,teacher,pair in [('ЭС-2-1','Петров А.А.','4'),('А-4-1','Есипенко С.Н.','1')]:
            updates,issues,_ = resolve(reference,document(row(group=group,pair=pair,original='',change=PRINTED+' '+teacher),day='2026-12-09',week=1))
            self.assertEqual(updates,[])
            self.assertEqual(issues[0]['code'],'unconfirmed_subject')
        self.assertFalse(reference.contextual_subject_ids('ТО и ремонт оборуд эл подст и машин'))

    def test_wrong_pair_is_diagnostic_not_cancellation(self):
        reference,value = self.reference()
        original = copy.deepcopy(value)
        d = document(row(group='А-4-1',pair='1',original='Физическая культура Тищенко С.Н.',row=32),day='2026-12-09',week=1)
        updates,issues,_ = resolve(reference,d)
        self.assertEqual(updates,[])
        self.assertEqual(issues,[dict(code='original_pair_mismatch',row=32,candidatePairs=[4])])
        self.assertEqual(review_details(reference,d.rows,issues)[0]['candidatePairs'],[4])
        self.assertEqual(value,original)
        d.rows[0]['pair'] = '4'
        updates,issues,_ = resolve(reference,d)
        self.assertEqual(issues,[])
        self.assertEqual(updates[0]['slot'],'pair:4')
        self.assertEqual(updates[0]['lessons'],[])

    def test_multiple_candidates_are_never_auto_selected(self):
        reference,_ = self.reference(repeated=True)
        updates,issues,_ = resolve(reference,document(row(group='А-4-1',pair='1',original='Физическая культура Тищенко С.Н.'),day='2026-12-09',week=1))
        self.assertEqual(updates,[])
        self.assertEqual(issues[0]['candidatePairs'],[2,4])

    def test_mismatch_does_not_suggest_other_group_or_fuzzy_teacher(self):
        reference,_ = self.reference()
        for group,original in [('ЭС-2-1','Физическая культура Тищенко С.Н.'),('А-4-1','Физическая культура Тищенкo С.К.')]:
            updates,issues,_ = resolve(reference,document(row(group=group,pair='1',original=original),day='2026-12-09',week=1))
            self.assertEqual(updates,[])
            self.assertEqual(issues[0]['code'],'original_not_uniquely_identified')
