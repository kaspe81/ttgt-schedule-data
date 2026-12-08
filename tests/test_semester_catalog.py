import copy
import unittest

from scripts.additional_teachers import extra_id
from scripts.resolve import source_id
from scripts.semester_catalog import apply, review
from scripts.semester_pdf import SemesterPDFError
from test_semester_identity import seed
from test_semester_source import candidate


def approvals(report, decisions):
    return {'formatVersion': 1, 'reviewId': report['reviewId'], 'decisions': decisions}


def new_candidate():
    c = candidate()
    doc = c['courses'][0]
    doc['groups'][0] = c['groups'][0] = 'П-1-2'
    for cell in doc['cells']:
        cell['group'] = 'П-1-2'
    doc['cells'][0]['lessons'] = [
        dict(subject='Автоматика', teacher='Носкова М.В.', room='222', subgroup=None)]
    return c


class SemesterCatalogTests(unittest.TestCase):
    def test_existing_catalog_no_review_and_no_mutation(self):
        c, s = candidate(), seed()
        before = copy.deepcopy(s)
        report = review(c, s)
        self.assertEqual(report['issues'], [])
        result = apply(c, s, approvals(report, []))
        self.assertEqual(result['status'], 'staged')
        self.assertEqual(len(result['cells']), 200)
        self.assertEqual(result['added'], [])
        self.assertEqual(s, before)
        self.assertFalse(result['publicationReady'])

    def test_new_four_entity_types_require_explicit_approval(self):
        c, s = new_candidate(), seed()
        r = review(c, s)
        self.assertEqual({i['kind'] for i in r['issues']}, {'group', 'subject', 'teacher', 'room'})
        self.assertIn('А-1-1', r['groupsMissingFromPDF'])
        pending = apply(c, s, approvals(r, []))
        self.assertEqual(pending['status'], 'review_required')
        self.assertEqual(len(pending['pending']), 4)
        decisions = [{'kind': i['kind'], 'name': i['name'], 'action': 'add'} for i in r['issues']]
        result = apply(c, s, approvals(r, decisions))
        self.assertEqual(result['status'], 'staged')
        self.assertEqual(len(result['added']), 4)
        self.assertEqual(result['catalogs']['groups'][:4], s['groups'])
        self.assertEqual(result['catalogs']['groups'][-1]['course'], 1)
        self.assertEqual(result['catalogs']['teachers'][-1]['id'], source_id('teacher', 'Носкова М.В.'))
        self.assertEqual(result, apply(c, s, approvals(r, list(reversed(decisions)))))
        self.assertFalse(result['publicationReady'])

    def test_typo_is_only_a_suggestion_until_approved(self):
        c, s = candidate(), seed()
        c['courses'][0]['cells'][0]['lessons'] = [
            dict(subject='Истори', teacher='Петров А.А.', room='100а/1', subgroup=None)]
        r = review(c, s)
        self.assertEqual(len(r['issues']), 1)
        self.assertEqual(r['issues'][0]['suggestions'][0]['id'], 's1')
        d = {'kind': 'subject', 'name': 'Истори', 'action': 'alias', 'targetId': 's1'}
        result = apply(c, s, approvals(r, [d]))
        self.assertEqual(result['added'], [])
        lesson = next(x['lessons'][0] for x in result['cells'] if x['lessons'])
        self.assertEqual(lesson['subjectId'], 's1')
        self.assertEqual(lesson['teacherIds'], ['t1'])

    def test_stale_review_and_wrong_alias_rejected(self):
        c, s = new_candidate(), seed()
        r = review(c, s)
        c['courses'][0]['cells'][0]['lessons'][0]['room'] = '223'
        with self.assertRaisesRegex(SemesterPDFError, 'stale'):
            apply(c, s, approvals(r, []))
        r = review(c, s)
        with self.assertRaisesRegex(SemesterPDFError, 'alias target'):
            apply(c, s, approvals(r, [{'kind':'subject','name':'Автоматика','action':'alias','targetId':'t1'}]))
        with self.assertRaisesRegex(SemesterPDFError, 'group alias course mismatch'):
            apply(c, s, approvals(r, [{'kind':'group','name':'П-1-2','action':'alias','targetId':'g2'}]))

    def test_known_extra_teacher_requires_migration_not_id_collision(self):
        c, s = new_candidate(), seed()
        identity = extra_id('Носкова М.В.')
        directory = {'formatVersion':1, 'teachers':[{'name':'Носкова М.В.', 'id':identity}]}
        r = review(c, s, directory)
        issue = next(i for i in r['issues'] if i['kind'] == 'teacher')
        self.assertEqual(issue['replacementTeacher']['id'], identity)
        decisions = [{'kind':i['kind'],'name':i['name'],'action':'add'} for i in r['issues']]
        result = apply(c, s, approvals(r, decisions), directory)
        self.assertEqual(result['proposedTeacherMigrations'], [
            {'from':identity, 'to':source_id('teacher','Носкова М.В.')}])
        self.assertNotIn(identity, {x['id'] for x in result['catalogs']['teachers']})
        with self.assertRaisesRegex(SemesterPDFError, 'stale'):
            apply(c, s, approvals(r, decisions))

    def test_merged_extra_teacher_cannot_be_split(self):
        c, s = new_candidate(), seed()
        directory = {'formatVersion':1,'teachers':[
            {'id':extra_id('Носкова М.В.'),'name':'Носкова М.В.','mergedInto':'t1'}]}
        r = review(c, s, directory)
        decisions = [{'kind':i['kind'],'name':i['name'],'action':'add'} for i in r['issues']]
        with self.assertRaisesRegex(SemesterPDFError, 'conflicting extra teacher merge'):
            apply(c, s, approvals(r, decisions), directory)

    def test_unknown_cells_and_duplicate_decisions_block_staging(self):
        c, s = new_candidate(), seed()
        c['courses'][0]['cells'][1]['lessons'] = None
        r = review(c, s)
        decisions = [{'kind':i['kind'],'name':i['name'],'action':'add'} for i in r['issues']]
        self.assertEqual(apply(c,s,approvals(r,decisions))['status'], 'review_required')
        with self.assertRaisesRegex(SemesterPDFError, 'unique reviewed entity'):
            apply(c,s,approvals(r,decisions + decisions[:1]))

    def test_normalized_alias_does_not_automatically_approve_other_spelling(self):
        c, s = new_candidate(), seed()
        second = copy.deepcopy(c['courses'][0]['cells'][0]['lessons'][0])
        second['teacher'] = 'Носкова М. В.'
        c['courses'][0]['cells'][1]['lessons'] = [second]
        r = review(c,s)
        decisions = [{'kind':i['kind'],'name':i['name'],'action':'add'} for i in r['issues']
                     if i['name'] != 'Носкова М. В.']
        self.assertEqual(apply(c,s,approvals(r,decisions))['status'], 'review_required')

    def test_course_mismatch_cannot_be_approved(self):
        c,s = candidate(),seed()
        s['groups'][0]['course'] = 2
        r = review(c,s)
        self.assertEqual(r['issues'][0]['reason'],'course_mismatch')
        with self.assertRaisesRegex(SemesterPDFError,'source correction'):
            apply(c,s,approvals(r,[{'kind':'group','name':'А-1-1','action':'add'}]))
