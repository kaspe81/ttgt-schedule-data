import io
import json
import os
from pathlib import Path
import unittest

import pypdfium2

from helpers import PDF
from scripts.pdf_table import InvalidDocument, heading, parse_pdf
from scripts.resolve import Reference, resolve


def new_pdf(*pages):
    output = io.BytesIO()
    with pypdfium2.PdfDocument.new() as pdf:
        if pages:
            with pypdfium2.PdfDocument(PDF) as source:
                pdf.import_pages(source, list(pages))
        else:
            pdf.new_page(200, 300).close()
        pdf.save(output)
    return output.getvalue()


class PDFTests(unittest.TestCase):
    def test_extracts_two_pages_and_merged_group(self):
        actual = parse_pdf(PDF)
        self.assertEqual(str(actual.date), '2026-12-01')
        self.assertEqual(actual.week, 2)
        self.assertEqual([(r['page'], r['group'], r['pair']) for r in actual.rows],
                         [(1, 'А-1-1', '1'), (1, 'А-1-1', '2'), (2, 'К-1-1', '1')])
        self.assertIn('\n', actual.rows[0]['original'])
        self.assertEqual(actual.rows[1]['room'], '100/а')

    def test_incomplete_page_sequence_rejected_and_date_retained(self):
        with self.assertRaisesRegex(InvalidDocument, 'missing_closing_footer') as ctx:
            parse_pdf(new_pdf(0))
        self.assertEqual(str(ctx.exception.date), '2026-12-01')

    def test_without_text_layer_rejected(self):
        with self.assertRaisesRegex(InvalidDocument, 'missing_text_layer'):
            parse_pdf(new_pdf())

    def test_corrupt_container(self):
        with self.assertRaisesRegex(InvalidDocument, 'corrupt_pdf'):
            parse_pdf(b'%PDF-1.6\nonsense\n%%EOF')

    def test_invalid_calendar_date(self):
        with self.assertRaisesRegex(InvalidDocument, 'invalid_date'):
            heading('Лист изменений в расписании 2 неделя\n31 Ноября 2026 г. Вторник')

    def test_conflicting_day_of_week(self):
        with self.assertRaisesRegex(InvalidDocument, 'wrong_weekday'):
            heading('Лист изменений в расписании 2 неделя\n1 Декабря 2026 г. Пятница')

    def test_unknown_title(self):
        with self.assertRaisesRegex(InvalidDocument, 'unrecognized_title'):
            heading('Календарь на 1 Декабря 2026 г. Вторник')

    def test_augmented_header_supports_hyphen_in_week_ordinal(self):
        self.assertEqual(heading('Лист изменений в расписании 2-я неделя\n1 декабря 2026г. Вторник')[1], 2)


class LocalOfficialTest(unittest.TestCase):
    @unittest.skipUnless(all(os.environ.get(key) for key in ('TTGT_TEST_PDF', 'TTGT_TEST_TRANSCRIPT', 'TTGT_TEST_REFERENCE', 'TTGT_TEST_SNAPSHOT')),
                         'local official fixtures only')
    def test_all_52_rows_and_compatible_overrides(self):
        parse = parse_pdf(Path(os.environ['TTGT_TEST_PDF']).read_bytes())
        manual = json.loads(Path(os.environ['TTGT_TEST_TRANSCRIPT']).read_bytes())
        reference = Reference(json.loads(Path(os.environ['TTGT_TEST_REFERENCE']).read_bytes()))
        snapshot = json.loads(Path(os.environ['TTGT_TEST_SNAPSHOT']).read_bytes())
        self.assertEqual(str(parse.date), manual['date'])
        self.assertEqual(len(parse.rows), 52)
        per_page = {}
        for actual, expected in zip(parse.rows, manual['rows'], strict=True):
            expected = expected['source']
            per_page[actual['page']] = per_page.get(actual['page'], 0) + 1
            actual = actual | {'row': per_page[actual['page']]}
            for key, value in expected.items():
                with self.subTest(page=actual['page'], row=actual['row'], column=key):
                    self.assertEqual(' '.join(str(actual[key]).split()), ' '.join(str(value).split()))
        self.assertEqual(per_page, {1: 45, 2: 7})
        updates, issues, warnings = resolve(reference, parse)
        self.assertEqual(issues, [])
        self.assertEqual(len(updates), 52)
        by_id = {entry['id']: entry for entry in updates}
        originals = [entry for entry in snapshot['overrides'] if entry['date'] == manual['date']]
        self.assertEqual(len(originals), 48)
        for expected in originals:
            with self.subTest(position=expected['id']):
                actual = by_id.pop(expected['id'])
                self.assertEqual(actual | {'lessons': []}, {k: v for k, v in expected.items() if k != 'source'} | {'lessons': []})
                for a, b in zip(actual['lessons'], expected['lessons'], strict=True):
                    self.assertEqual(a | {'id': None}, b | {'id': None})
        self.assertEqual(len(by_id), 4)
        self.assertEqual(sum(w['code'] == 'unresolved_room' for w in warnings), 4)
        for change in by_id.values():
            self.assertTrue(any(l.get('unresolvedRoomLabels') == ['100/а'] and l['roomIds'] == []
                                for l in change['lessons']))
        normal_teacher = reference.unique('teacher', 'Дребезов Н.В.')[1]
        self.assertEqual(reference.unique('teacher', 'Дребизов Н.В.')[1], normal_teacher)
