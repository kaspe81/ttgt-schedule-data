import copy
import unittest
from unittest.mock import patch

from scripts.academic_calendar import load
from scripts.resolve import base_version, data_bytes, digest
from scripts.semester_calendar import load_calendar
from scripts.semester_catalog import review
from scripts.semester_pdf import SemesterPDFError
from scripts.semester_transition import TERM, build, plan, regular_windows, verify
from test_semester_snapshot import fixture


def synthetic_candidate(parent, annual):
    """Deliberately fabricated data ONLY for isolated tests, not official lessons."""
    regular = regular_windows(annual)
    docs = []
    subject = next(r['name'] for r in parent['subjects'] if r['name'] != 'Классный час')
    teacher = parent['teachers'][0]['name']
    room = parent['rooms'][0]['name']
    for course in range(1, 5):
        names = [g for g, spans in regular.items() if spans and int(g.split('-')[1]) == course]
        cells = []
        for g in names:
            for w in (1, 2):
                for d in range(1, 6):
                    for p in range(1, 6):
                        lessons = ([dict(subject=subject, teacher=teacher, room=room, subgroup=None)]
                                   if (w, d, p) == (1, 1, 1) else [])
                        cells.append(dict(group=g, week=w, weekday=d, pair=p, lessons=lessons))
        docs.append(dict(course=course, academicYear='2026-2027', semester=2, groups=names,
                         cells=cells, sourceSha256=str(course)*64, review=[],
                         commonClassHour={'weekday':2,'afterPair':3}))
    return dict(formatVersion=1, academicYear='2026-2027', semester=2,
                groups=[g for d in docs for g in d['groups']], courses=docs, reviewCount=0,
                publicationReady=False, source={
                    'article':'https://ttgt.org/novosti/raspisanie-na-2-semestr-2026-2027-uchebnogo-goda',
                    'pdfs':[dict(course=i, url=f'https://ttgt.org/images/raspisanie/synthetic{i}.pdf',
                                 sha256=str(i)*64) for i in range(1,5)]})


def approvals(candidate, parent):
    r = review(candidate, parent)
    return dict(formatVersion=1, reviewId=r['reviewId'],
                decisions=[dict(kind=x['kind'],name=x['name'],action='add') for x in r['issues']])


def term_approval(p):
    return {'formatVersion':1, 'planId':p['planId'], 'confirmExistingBellProfile':True}


class TransitionTests(unittest.TestCase):
    def setUp(self):
        _, self.parent = fixture()
        for i, slot in enumerate(self.parent['baseSlots']):
            slot['id'] = f'old-cell-{i}'
        self.parent['subjects'].append(dict(id='class',name='Классный час'))
        self.parent['semesters'][0].update({'from':'2026-11-23','through':'2026-12-28',
                                            'firstWeekMonday':'2026-11-23'})
        times = {f'pair:{i}':[480+100*(i-1),570+100*(i-1)] for i in range(1,6)}
        tuesday = copy.deepcopy(times)
        tuesday['classHour'] = [770,815]
        tuesday['pair:4'] = [825,915]
        tuesday['pair:5'] = [925,1015]
        self.parent['bellProfiles'] = [{'id':'b','usual':times,'byWeekday':{'2':tuesday}}]
        p = patch('scripts.semester_transition.BASE_VERSION', base_version(self.parent))
        p.start()
        self.addCleanup(p.stop)
        self.annual, self.parity = load(), load_calendar()
        self.c = synthetic_candidate(self.parent,self.annual)
        self.decisions = approvals(self.c,self.parent)

    def inputs(self):
        return (self.c,self.parent,self.decisions,self.annual,self.parity)

    def test_build_preserves_parent_and_covers_all_planned_theory(self):
        before = copy.deepcopy(self.parent)
        p, _ = plan(*self.inputs())
        self.assertEqual(p['regularGroups'],75)
        self.assertEqual(p['proposedTerm']['from'],'2027-01-12')
        self.assertEqual(p['proposedTerm']['through'],'2027-06-28')
        self.assertEqual(p['plannedThrough'],'2027-06-28')
        self.assertEqual(p['groupCoverage']['А-4-1'],[{'from':'2027-01-12','through':'2027-03-01'}])
        self.assertEqual(p['groupCoverage']['П-4-1'],[{'from':'2027-01-12','through':'2027-04-05'}])
        self.assertEqual(p['parityThrough'],'2027-08-31')
        self.assertEqual(p['beyondParity'],{})
        self.assertEqual(p['groupCoverage']['Р-2-1'][-1]['through'],'2027-06-28')
        self.assertEqual(set(p['calendarOnlyGroups']),{'ЭС-4-1','СП-4-1'})
        a = term_approval(p)
        result = build(*self.inputs(),a)
        seed = result['seed']
        self.assertEqual(seed['baseSlots'][:len(before['baseSlots'])], before['baseSlots'])
        self.assertEqual(seed['semesters'][0],before['semesters'][0])
        self.assertEqual(self.parent,before)
        self.assertEqual(result['manifest']['newSlots'],3900)
        self.assertFalse(result['manifest']['publicationReady'])
        self.assertTrue(result['manifest']['replacementMigrationRequired'])
        self.assertEqual(result['manifest']['sha256'],digest(data_bytes(seed)))
        self.assertEqual(verify(result,*self.inputs(),a),result['manifest'])
        self.assertEqual(result,build(*self.inputs(),a))
        self.assertEqual(len([s for s in seed['baseSlots'] if s['semesterId']==TERM and s['slot']=='classHour']),150)

    def test_shorter_parity_still_caps_coverage(self):
        self.parity['through'] = '2027-05-31'
        p, _ = plan(*self.inputs())
        self.assertEqual(p['proposedTerm']['through'], '2027-05-31')
        self.assertEqual(p['plannedThrough'], '2027-06-28')
        self.assertIn('Р-2-1', p['beyondParity'])

    def test_missing_group_not_silently_removed(self):
        doc=self.c['courses'][0]
        g=doc['groups'].pop()
        self.c['groups'].remove(g)
        doc['cells']=[x for x in doc['cells'] if x['group']!=g]
        self.decisions=approvals(self.c,self.parent)
        with self.assertRaisesRegex(SemesterPDFError,'coverage disagree'):
            plan(*self.inputs())

    def test_empty_group_not_silently_accepted(self):
        doc=self.c['courses'][0]
        g=doc['groups'][0]
        for cell in doc['cells']:
            if cell['group']==g:
                cell['lessons']=[]
        self.decisions=approvals(self.c,self.parent)
        with self.assertRaisesRegex(SemesterPDFError,'coverage disagree'):
            plan(*self.inputs())

    def test_stale_approval_or_tamper_fails(self):
        p,_=plan(*self.inputs())
        a=term_approval(p)
        with self.assertRaisesRegex(SemesterPDFError,'term approval'):
            build(*self.inputs(),dict(a,confirmExistingBellProfile=False))
        result=build(*self.inputs(),a)
        result['seed']['semesters'][-1]['through']='2027-08-31'
        with self.assertRaisesRegex(SemesterPDFError,'differs'):
            verify(result,*self.inputs(),a)

    def test_reject_wrong_provenance_and_unconfirmed_class_hour(self):
        self.c['source']['pdfs'][0]['url']='https://example.com/a.pdf'
        with self.assertRaisesRegex(SemesterPDFError,'PDF provenance'):
            plan(*self.inputs())
        self.c['source']['pdfs'][0]['url']='https://ttgt.org/images/raspisanie/synthetic1.pdf'
        self.c['courses'][0]['commonClassHour']['afterPair']=2
        with self.assertRaisesRegex(SemesterPDFError,'class hour'):
            plan(*self.inputs())

    def test_reject_unknown_parity_or_overlapping_semester(self):
        self.parity['through']='2027-01-01'
        with self.assertRaisesRegex(SemesterPDFError,'does not cover start'):
            plan(*self.inputs())
        self.parity=load_calendar()
        self.parent['semesters'][0]['through']='2027-01-12'
        self.decisions=approvals(self.c,self.parent)
        with patch('scripts.semester_transition.BASE_VERSION',base_version(self.parent)):
            with self.assertRaisesRegex(SemesterPDFError,'overlaps'):
                plan(*self.inputs())

    def test_first_semester_is_not_second(self):
        self.c['semester']=1
        with self.assertRaisesRegex(SemesterPDFError,'second semester'):
            plan(*self.inputs())
