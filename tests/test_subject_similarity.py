import unittest

from test_adaptive_subjects import reference_for
from scripts.subject_similarity import assess, propose, rank_subjects


class SimilarityTests(unittest.TestCase):
    def test_multiple_typoes_with_anchor_and_context(self):
        title='Техническое обслуживание оборудования'
        text='Техническое обслживание оборудованя'
        reference,ids=reference_for(title)
        report=assess(reference,text,'2026','g1',['t1'],printed_teachers=True)
        self.assertEqual(report['error'],'unknown_subject')
        self.assertTrue(report['trialEligible'])
        self.assertEqual(propose(report['ranked']),ids[0])
        self.assertGreaterEqual(report['ranked'][0].score,90)

    def test_no_context_no_candidate(self):
        reference,_=reference_for('Техническое обслуживание оборудования')
        text='Техническое обслживание оборудованя'
        for group,teachers,confirmed in [('g1',['t2'],True),('g2',['t1'],True),
                                         ('g1',['t1'],False),('g1',[],True)]:
            result=assess(reference,text,'2026',group,teachers,printed_teachers=confirmed)
            self.assertIsNone(propose(result['ranked']))

    def test_equal_candidates_never_guess(self):
        ranked=rank_subjects('Технческие средста управлени',
             {'a':'Технические средства управления','b':'Технические средства управление'})
        self.assertEqual(ranked[0].score,ranked[1].score)
        self.assertIsNone(propose(ranked))

    def test_different_critical_word_and_omission_are_not_eligible(self):
        candidates={'a':'Техническая эксплуатация железнодорожного пути'}
        for text in ('Техническая эксплуатация железнодорожного состава',
                     'Техническая эксплуатация пути',
                     'Техническая эксплуатация железнодорожного'):
            ranked=rank_subjects(text,candidates)
            self.assertFalse(ranked[0].eligible)
            self.assertIsNone(propose(ranked,70,0))

    def test_short_prefixes_can_be_suggested_not_selected(self):
        ranked=rank_subjects('Те обслуживание оборудования',
                             {'a':'Техническое обслуживание оборудования'})
        self.assertTrue(ranked[0].aligned)
        self.assertFalse(ranked[0].eligible)
        self.assertIsNone(propose(ranked,70,0))

    def test_known_acronym_expansion_and_abbreviation_score(self):
        ranked=rank_subjects('ТО и ремонт оборуд электрич подст и сетей',
          {'a':'Техническое обслуживание и ремонт оборудования электрических подстанций и сетей'})
        self.assertTrue(ranked[0].aligned)
        self.assertGreaterEqual(ranked[0].score,90)

    def test_strict_baseline_keeps_priority(self):
        reference,ids=reference_for('Техническое обслуживание оборудования')
        result=assess(reference,'Техническое обслуживание оборудования',
                      '2026','g1',['t1'],printed_teachers=True)
        self.assertEqual(result['baseline'],ids[0])
        self.assertFalse(result['trialEligible'])

    def test_existing_ambiguity_is_never_overridden(self):
        reference,_=reference_for('Технические средства','Технические следства',ambiguous=True)
        result=assess(reference,'Технические седства','2026','g1',['t1'],printed_teachers=True)
        self.assertEqual(result['error'],'ambiguous_subject')
        self.assertFalse(result['trialEligible'])

    def test_deterministic_ranking(self):
        a={'b':'Физическая культура','a':'Физическая культура'}
        self.assertEqual([x.subjectId for x in rank_subjects('Физ культура',a)],['a','b'])

    def test_high_raw_similarity_is_not_enough(self):
        ranked=rank_subjects('Техническое обслуживание квантографии',
                             {'a':'Техническое обслуживание оборудования'})
        self.assertGreaterEqual(ranked[0].rawScore,70)
        self.assertFalse(ranked[0].aligned)
        self.assertIsNone(propose(ranked,70,0))
