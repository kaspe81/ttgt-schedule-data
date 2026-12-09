import unittest

from helpers import example_reference,lesson
from scripts.resolve import Reference,base_version
from scripts.subject_similarity_v2 import CandidateMatcher,edit_distance,alignment,eligible


def reference(titles,*,alternate=False,rival=False):
    value=example_reference()
    value['subjects'] += [dict(id='new'+str(i),name=name) for i,name in enumerate(titles)]
    for group in value['groups']:group['course']=1
    term='2026'
    def add(group,pair,subject,teacher):
        slot=next(s for s in value['baseSlots'] if s['groupId']==group and s['slot']==pair and s['weekday']==3)
        slot['lessons']=[lesson(group+pair,subject=subject,teacher=teacher)]
    add('g1','pair:2','new0','t1')
    if alternate:add('g2','pair:2','new0','t2')
    if rival:add('g2','pair:1','new1','t3')
    value['baseVersion']=base_version(value)
    return Reference(value)


class CandidateTests(unittest.TestCase):
    def choose(self,ref,text,teacher='t1',confirmed=True):
        return CandidateMatcher(ref).choose(text,'2026','g1',[teacher],printed_teachers=confirmed)

    def test_edit_distance(self):
        for a,b,n in [('абвг','абвг',0),('авбг','абвг',1),('авг','абвг',1),
                      ('ав','абвг',2),('вгба','абвг',3)]:
            self.assertEqual(edit_distance(a,b),n)

    def test_two_missing_letters_in_same_word(self):
        ref=reference(['Техническое обслуживание оборудования'])
        r=self.choose(ref,'Техническое обслжвание оборудования')
        self.assertEqual(r['subjectId'],'new0')
        self.assertEqual(r['method'],'direct')

    def test_one_word(self):
        ref=reference(['Геодезия'])
        self.assertEqual(self.choose(ref,'Геодзия')['subjectId'],'new0')
        self.assertIsNone(self.choose(ref,'Геодзия',confirmed=False)['subjectId'])

    def test_course_substitute_requires_actual_assignment(self):
        title='Техническое обслуживание оборудования'
        ref=reference([title],alternate=True)
        text='Техническое обслживание оборудованя'
        result=self.choose(ref,text,'t2')
        self.assertEqual((result['subjectId'],result['method']),('new0','course'))
        self.assertIsNone(self.choose(ref,text,'t3')['subjectId'])
        self.assertIsNone(self.choose(ref,text,'t2',False)['subjectId'])

    def test_global_ambiguity_even_outside_context(self):
        ref=reference(['Техническое обслуживание оборудования','Техническое обслуживание оборудовании'],rival=True)
        # One deletion in each of two plausible words; neither source identity
        # is independently established by the text. Force comparison of the
        # new fallback, independent of the legacy shadow proposal.
        r=CandidateMatcher(ref).choose('Техническое обслживание оборудовани','2026','g1',['t1'],
            printed_teachers=True,previous=dict(baseline=None,error='unknown_subject',ranked=[],trialEligible=False))
        self.assertIsNone(r['subjectId'])

    def test_content_words_cannot_be_omitted_or_replaced(self):
        ref=reference(['Техническое обслуживание оборудования','Диагностика оборудования'])
        for text in ('Техническое оборудования','Техническое обслуживание квантографии'):
            self.assertIsNone(self.choose(ref,text)['subjectId'])

    def test_existing_real_word_not_a_typo(self):
        path=alignment(('ремонт','оборудование'),('ремонт','оборудования'))
        self.assertIsNotNone(path)
        self.assertFalse(eligible(path,{'оборудование'},'direct'))

    def test_existing_ambiguity_not_overridden(self):
        ref=reference(['Техническое обслуживание оборудования'])
        result=CandidateMatcher(ref).choose('Техническое обслживание оборудования','2026','g1',['t1'],
                    printed_teachers=True,previous=dict(baseline=None,error='ambiguous_subject',ranked=[],trialEligible=False))
        self.assertIsNone(result['subjectId'])
