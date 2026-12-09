import unittest

from test_subject_similarity_v2 import reference
from scripts.subject_similarity_v3 import GuardedMatcher
from scripts.subject_similarity_v2 import CandidateMatcher


class GuardTests(unittest.TestCase):
    def choose(self,ref,text,teacher='t1'):
        return GuardedMatcher(ref).choose(text,'2026','g1',[teacher],printed_teachers=True)

    def test_existing_weak_match_cannot_change_real_word(self):
        ref=reference(['Ремонт оборудования','Диагностика оборудование'],rival=True)
        text='Ремонт оборудование'
        self.assertEqual(CandidateMatcher(ref).choose(text,'2026','g1',['t1'],printed_teachers=True)['subjectId'],'new0')
        result=self.choose(ref,text)
        self.assertIsNone(result['subjectId'])
        self.assertEqual(result['method'],'complete_catalog_word_conflict')

    def test_actual_typo_and_full_title_remain_supported(self):
        ref=reference(['Техническое обслуживание оборудования','Диагностика оборудование'])
        for text in ('Техническое обслуживание оборудования',
                     'Техническое обслживание оборудованя'):
            self.assertEqual(self.choose(ref,text)['subjectId'],'new0')

    def test_real_word_used_as_prefix_is_not_automatically_safe(self):
        ref=reference(['Ремонт электродвигателей','Монтаж электродов'],rival=True)
        guard=GuardedMatcher(ref)
        # A non-prefix changed complete word is blocked even if the previous
        # stage claimed the canonical match.
        self.assertEqual(guard.protect('Ремонт электродов','new0'),'complete_catalog_word_conflict')

    def test_duplicate_real_word_does_not_hide_loss(self):
        ref=reference(['Ремонт оборудования','Диагностика оборудование'])
        self.assertEqual(GuardedMatcher(ref).protect('Ремонт ремонт оборудования','new0'),
                         'complete_catalog_word_conflict')

    def test_exact_and_approved_aliases_keep_priority(self):
        ref=reference(['Ремонт оборудования','Ремонт оборудование'],rival=True)
        guard=GuardedMatcher(ref)
        self.assertIsNone(guard.protect('Ремонт оборудование','new1'))
        self.assertEqual(guard.protect('Ремонт оборудование','new0'),'complete_catalog_word_conflict')
        self.assertEqual(self.choose(ref,'Ремонт оборудование')['subjectId'],'new1')

    def test_homoglyph_and_nonword_abbreviations_remain_supported(self):
        ref=reference(['Техническое обслуживание оборудования','Диагностика оборудование'])
        for text in ('Техническое обслуживaние оборудования','Тех обслуживание оборудования'):
            self.assertEqual(self.choose(ref,text)['subjectId'],'new0')
