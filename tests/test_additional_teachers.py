from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest

from helpers import REFERENCE, document, row
from scripts.additional_teachers import PREFIX, TeacherDirectory, extra_id
from scripts.download import Response
from scripts.resolve import Reference, digest
from scripts.update import Publication, run, validate_public


class AdditionalTeachersTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.state = Path(directory.name)
        self.at = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)

    def update(self, metadata, data=b'first-sheet', now=None):
        def fetcher(**_):
            return Response(data, None, None)

        return run(Publication(self.state), REFERENCE, now or self.at, fetcher=fetcher,
                   parser=lambda _: metadata)

    def read(self, name):
        return json.loads((self.state / name).read_bytes())

    def addition(self, teacher, **kwargs):
        return row(pair='2', original='', change=f'Физика {teacher}', room='200', **kwargs)

    def test_publishes_new_teacher_as_extra_with_source_and_compatible_overrides(self):
        result = self.update(document(self.addition('Фомина К.П.')))
        identity = extra_id('Фомина К.П.')
        self.assertTrue(identity.startswith(PREFIX))
        self.assertEqual(result['processingStatus'], 'verified')
        self.assertEqual(result['additionalTeachers'], [{'id': identity, 'name': 'Фомина К.П.'}])
        latest = self.read('public/latest.json')
        self.assertEqual(latest['additionalTeachers'], result['additionalTeachers'])
        self.assertEqual(latest['overrides'][0]['lessons'][0]['teacherIds'], [identity])
        self.assertEqual(latest['baseVersion'], json.loads(REFERENCE)['baseVersion'])
        ledger = self.read('additional-teachers.json')['teachers']
        self.assertEqual(ledger[0]['sources'], [
            {'date': '2026-12-01', 'url': latest['sourceUrl'], 'sha256': digest(b'first-sheet'),
             'page': 1, 'row': 1, 'printedName': 'Фомина К.П.'}
        ])
        directory = self.read('public/additional-teachers.json')
        self.assertEqual(directory['teachers'], latest['additionalTeachers'])
        self.assertNotIn('sources', directory['teachers'][0])
        manifest = self.read('public/manifest.json')
        self.assertEqual(manifest['teacherDirectory']['sha256'],
                         digest((self.state / 'public/additional-teachers.json').read_bytes()))
        validate_public(self.state / 'public')

    def test_repeated_teacher_uses_same_id_across_dates_and_reloads(self):
        self.update(document(self.addition('Фомина К.П.')))
        for _ in range(2):
            self.update(document(self.addition('Фомина К. П.'), day='2026-12-02'),
                        b'next-sheet', self.at + timedelta(days=1))
        record, = self.read('additional-teachers.json')['teachers']
        self.assertEqual(record['id'], extra_id('Фомина К. П.'))
        self.assertEqual(len(record['sources']), 2)
        self.assertEqual(record['sources'][1]['printedName'], 'Фомина К. П.')
        dates = self.read('public/manifest.json')['dates']
        self.assertEqual([self.read(f"public/{entry['path']}")['additionalTeachers'][0]['id']
                          for entry in dates], [record['id'], record['id']])

    def test_known_typo_reuses_base_identity_without_additional_record(self):
        report = self.update(document(self.addition('Смирнофа Н.В.')))
        self.assertEqual(report['processingStatus'], 'verified')
        self.assertEqual(self.read('additional-teachers.json')['teachers'], [])
        self.assertEqual(self.read('public/latest.json')['overrides'][0]['lessons'][0]['teacherIds'], ['t2'])

    def test_ambiguous_initials_and_possible_inserted_letter_stay_in_review(self):
        for name, code in [('Смирнова Н.К.', 'ambiguous_teacher'),
                           ('Смирновва Н.В.', 'possible_teacher_typo')]:
            with self.subTest(name=name):
                report = self.update(document(self.addition(name)))
                self.assertEqual(report['issues'], [{'code': code, 'row': 1}])
                self.assertEqual(self.read('additional-teachers.json')['teachers'], [])
                self.assertIsNone(self.read('public/latest.json'))

    def test_typo_of_a_recorded_additional_teacher_is_not_a_new_identity(self):
        self.update(document(self.addition('Фомина К.П.')))
        report = self.update(document(self.addition('Фомниа К.П.'), day='2026-12-02'),
                             b'next-sheet', self.at + timedelta(days=1))
        self.assertEqual(report['issues'], [{'code': 'possible_teacher_typo', 'row': 1}])
        self.assertEqual(len(self.read('additional-teachers.json')['teachers']), 1)
        self.assertEqual(self.read('public/latest.json')['date'], '2026-12-01')

    def test_invalid_document_does_not_persist_a_candidate_discovery(self):
        report = self.update(document(
            self.addition('Фомина К.П.'),
            row(group='К-1-1', pair='2', original='', change='Неизвестная дисциплина Петров А.А.', row=2),
        ))
        self.assertEqual(report['processingStatus'], 'incomplete')
        self.assertEqual(self.read('additional-teachers.json')['teachers'], [])
        self.assertIsNone(self.read('public/latest.json'))

    def test_new_identity_allowed_only_from_explicit_replacement_teacher(self):
        report = self.update(document(row(original='История Фомина К.П.', change='снят')))
        self.assertEqual(report['issues'], [{'code': 'original_not_uniquely_identified', 'row': 1}])
        self.assertEqual(self.read('additional-teachers.json')['teachers'], [])
        malformed = self.update(document(self.addition('Фомiна К.П.')))
        self.assertEqual(malformed['issues'], [{'code': 'unconfirmed_teacher_spelling', 'row': 1}])

    def test_existing_unambiguous_typo_uses_reference_id(self):
        result = self.update(document(self.addition('Смирнофа Н.В.')))
        self.assertEqual(result['processingStatus'], 'verified')
        self.assertEqual(self.read('public/latest.json')['overrides'][0]['lessons'][0]['teacherIds'], ['t2'])
        self.assertEqual(self.read('additional-teachers.json')['teachers'], [])

    def test_confirmed_merge_keeps_published_references_and_resolves_future_replacements(self):
        self.update(document(self.addition('Фомина К.П.')))
        original = self.read('public/latest.json')
        publication = Publication(self.state)
        identity = extra_id('Фомина К.П.')
        with self.assertRaisesRegex(ValueError, 'unknown_teacher_merge_target'):
            publication.teacher_directory.confirm_merge(identity, 'unknown', Reference(json.loads(REFERENCE)))
        publication.teacher_directory.confirm_merge(identity, 't1', Reference(json.loads(REFERENCE)))
        publication.save()
        self.assertEqual(self.read('public/latest.json'), original)
        self.assertEqual(self.read('public/additional-teachers.json')['teachers'][0]['mergedInto'], 't1')
        result = self.update(document(self.addition('Фомина К.П.'), day='2026-12-02'),
                             b'next-sheet', self.at + timedelta(days=1))
        self.assertEqual(result['processingStatus'], 'verified')
        latest = self.read('public/latest.json')
        self.assertEqual(latest['overrides'][0]['lessons'][0]['teacherIds'], ['t1'])
        self.assertNotIn('additionalTeachers', latest)
        validate_public(self.state / 'public')

    def test_directory_has_stable_sorted_ids_independent_of_discovery_order(self):
        first = TeacherDirectory()
        second = TeacherDirectory()
        ref = Reference(json.loads(REFERENCE))
        names = ('Фомина К.П.', 'Корнеева З.Е.')
        for name in names:
            first.replacement_id(ref, name, name, {'row': 1})
        for name in reversed(names):
            second.replacement_id(ref, name, name, {'row': 1})
        self.assertEqual(first.as_state(), second.as_state())
