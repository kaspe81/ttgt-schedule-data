import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.resolve import base_version, data_bytes
from scripts.semester_pdf import SemesterPDFError
from scripts.semester_snapshot import build, manifest_for, project, stage, verify
from test_semester_identity import seed
from test_semester_source import candidate


def fixture():
    c, s = candidate(), seed()
    s['bellProfiles'] = [{'id': 'b', 'usual': {}, 'byWeekday': {}}]
    for doc in c['courses']:
        group = doc['groups'][0]
        for cell in doc['cells']:
            s['baseSlots'].append(dict(semesterId='term', groupId=f'g{doc["course"]}',
                week=cell['week'], weekday=cell['weekday'], slot=f'pair:{cell["pair"]}', lessons=[]))
    lesson = {'subject': 'История', 'teacher': 'Петров А.А.', 'room': '100а/1', 'subgroup': None}
    c['courses'][0]['cells'][0]['lessons'] = [lesson]
    s['baseSlots'][0]['lessons'] = [dict(id='l1', subjectId='s1', teacherIds=['t1'], roomIds=['r1'], subgroup=None)]
    c['reviewCount'] = 0
    return c, s


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.c, self.seed = fixture()
        self.version = base_version(self.seed)
        patcher = patch('scripts.semester_snapshot.BASE_VERSION', self.version)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.report = dict(fixtureComparison=[dict(pdfIdentical=True, semanticIdentical=True)] * 4,
                           groups=4, cells=200, lessons=1, unresolvedCells=0)
        audit = patch('scripts.semester_snapshot.audit', return_value=self.report)
        audit.start()
        self.addCleanup(audit.stop)

    def test_exact_baseline_preserves_ids_and_ignores_private_metadata(self):
        self.seed['privateExample'] = 'not part of public reference'
        manifest, payload = build(self.c, self.seed)
        self.assertNotIn('privateExample', payload)
        self.assertEqual(manifest['baseVersion'], self.version)
        self.assertEqual(manifest['status'], 'staged')
        self.assertEqual(manifest['coverage']['cells'], 200)
        self.assertEqual(payload['baseSlots'], self.seed['baseSlots'])
        self.assertEqual(manifest, manifest_for(payload))
        self.assertEqual(base_version(payload), self.version)
        self.assertEqual((manifest, payload), build(self.c, self.seed))

    def test_new_semester_or_changed_pdf_is_not_approved(self):
        self.c['semester'] = 2
        with self.assertRaisesRegex(SemesterPDFError, 'new academic period'):
            build(self.c, self.seed)
        self.c['semester'] = 1
        self.report['fixtureComparison'][0] = dict(pdfIdentical=False, semanticIdentical=True)
        with self.assertRaisesRegex(SemesterPDFError, 'changed or unresolved'):
            build(self.c, self.seed)

    def test_unknown_and_mismatched_canonical_lesson_rejected(self):
        lesson = self.c['courses'][0]['cells'][0]['lessons'][0]
        lesson['subject'] = 'unknown'
        with self.assertRaisesRegex(SemesterPDFError, 'unresolved canonical'):
            build(self.c, self.seed)
        lesson['subject'] = 'История'
        lesson['room'] = '100а/2'
        with self.assertRaisesRegex(SemesterPDFError, 'canonical baseline mismatch'):
            build(self.c, self.seed)

    def test_unapproved_seed_changes_are_rejected(self):
        self.seed['baseSlots'][0]['lessons'][0]['roomIds'] = ['r2']
        with self.assertRaisesRegex(SemesterPDFError, 'unapproved base version'):
            project(self.seed)

    def test_incomplete_grid_rejected_even_with_matching_hash(self):
        self.seed['baseSlots'].pop()
        with patch('scripts.semester_snapshot.BASE_VERSION', base_version(self.seed)):
            with self.assertRaisesRegex(SemesterPDFError, 'grid missing or extra'):
                manifest_for(project(self.seed))

    def test_stage_verify_and_reject_overwrite_or_corruption(self):
        manifest, payload = build(self.c, self.seed)
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / 'snapshot'
            self.assertEqual(stage(directory, manifest, payload), manifest)
            self.assertEqual(verify(directory), manifest)
            with self.assertRaisesRegex(SemesterPDFError, 'destination exists'):
                stage(directory, manifest, payload)
            path = directory / manifest['snapshot']['file']
            original = path.read_bytes()
            path.write_bytes(original + b' ')
            with self.assertRaisesRegex(SemesterPDFError, 'checksum mismatch'):
                verify(directory)
            path.write_bytes(original)
            damaged = copy.deepcopy(manifest)
            damaged['status'] = 'published'
            (directory / 'manifest.json').write_bytes(data_bytes(damaged))
            with self.assertRaisesRegex(SemesterPDFError, 'manifest or payload mismatch'):
                verify(directory)

    def test_path_traversal_and_extra_files_rejected(self):
        manifest, payload = build(self.c, self.seed)
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / 'snapshot'
            stage(directory, manifest, payload)
            (directory / 'unexpected.json').write_text('{}')
            with self.assertRaisesRegex(SemesterPDFError, 'unexpected snapshot files'):
                verify(directory)
            (directory / 'unexpected.json').unlink()
            manifest['snapshot']['file'] = '../other.json'
            (directory / 'manifest.json').write_bytes(data_bytes(manifest))
            with self.assertRaisesRegex(SemesterPDFError, 'invalid snapshot path'):
                verify(directory)
