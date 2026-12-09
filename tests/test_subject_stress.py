import unittest

from scripts.subject_stress import variants, verdict, folded, partition, stable, Case, QUOTAS
from scripts.matching import match_key


class SubjectStressTests(unittest.TestCase):
    def test_exact_10000_balanced_labeled_cases(self):
        self.assertEqual(sum(QUOTAS.values()),10000)
        self.assertEqual(QUOTAS['foreign_word']+QUOTAS['missing_content_word'],3000)
        self.assertEqual(QUOTAS['substitute_teacher'],1000)

    def test_mutations_include_each_family(self):
        title='Техническое обслуживание оборудования'
        v=list(variants(title))
        families={family for family,_ in v}
        self.assertEqual(families,{'single_deletion','transposition','double_deletion',
                                  'prefix','prefix_typo','homoglyph','foreign_word','missing_content_word'})
        for family,text in v:
            if family=='homoglyph':
                self.assertEqual(folded(text),folded(title))
            else:
                self.assertNotEqual(match_key(text),match_key(title))

    def test_verdict_distinguishes_rejection_from_wrong_identity(self):
        self.assertEqual(verdict(None,None),'correct_rejection')
        self.assertEqual(verdict(None,'a'),'review')
        self.assertEqual(verdict('a','a'),'correct')
        self.assertEqual(verdict('b','a'),'wrong_identity')
        self.assertEqual(verdict('a',None),'false_accept')

    def test_fold_partition_and_input_identity(self):
        self.assertEqual(partition('Техническая механика'),partition('Техническая механика '))
        self.assertEqual(partition('Физика'),partition('Физикa'))
        c=Case('prefix','calibration','term','group','teacher','Тех механ','s','s')
        d=Case('prefix_typo','holdout','term','group','teacher','Тех механ','s2',None)
        self.assertEqual(c.input_key(),d.input_key())
        self.assertEqual(stable(c.__dict__),stable(c.__dict__.copy()))
