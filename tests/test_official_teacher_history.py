"""Private source regression. The official documents stay outside Git."""
from datetime import datetime
import json
import os
from pathlib import Path
import tempfile
import unittest

from scripts.download import Response
from scripts.resolve import Reference, digest
from scripts.update import Publication, run, validate_public


class OfficialTeacherHistoryTests(unittest.TestCase):
    @unittest.skipUnless(all(os.environ.get(key) for key in
                            ('TTGT_TEST_PDF', 'TTGT_TEST_DEC4_PDF', 'TTGT_TEST_DEC7_PDF', 'TTGT_TEST_REFERENCE')),
                         'local official fixtures only')
    def test_three_editions_publish_one_new_teacher_with_two_source_records(self):
        reference = Path(os.environ['TTGT_TEST_REFERENCE']).read_bytes()
        base = Reference(json.loads(reference))
        specs = [
            ('TTGT_TEST_PDF', '2026-12-01T10:00:00+03:00', 52, 52, 7),
            ('TTGT_TEST_DEC4_PDF', '2026-12-04T10:00:00+03:00', 54, 53, 19),
            ('TTGT_TEST_DEC7_PDF', '2026-12-04T17:54:45+03:00', 49, 48, 10),
        ]
        digests = []
        with tempfile.TemporaryDirectory() as work:
            state = Path(work)
            for key, clock, rows, slots, warnings in specs:
                with self.subTest(pdf=key):
                    data = Path(os.environ[key]).read_bytes()
                    digests.append(digest(data))
                    result = run(Publication(state), reference, datetime.fromisoformat(clock),
                                 fetcher=lambda **_: Response(data, None, None))
                    self.assertEqual(result['processingStatus'], 'verified')
                    self.assertEqual((result['recognizedRows'], result['resolvedCells'], result['reviewCount'],
                                      result['warningCount']), (rows, slots, 0, warnings))
            directory = Publication(state).teacher_directory
            teacher, = directory.as_state()['teachers']
            self.assertNotIn(teacher['name'], base.catalog['teacher'])
            self.assertEqual([(source['date'], source['row'], source['sha256']) for source in teacher['sources']],
                             [('2026-12-04', 50, digests[1]), ('2026-12-07', 46, digests[2])])
            for day in ('2026-12-04', '2026-12-07'):
                schedule = json.loads((state / f'public/replacements/{day}.json').read_bytes())
                self.assertEqual(schedule['additionalTeachers'], [{'id': teacher['id'], 'name': teacher['name']}])
                self.assertEqual(schedule['baseVersion'], base.version)
            validate_public(state / 'public')
