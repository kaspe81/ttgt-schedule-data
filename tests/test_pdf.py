import io
import json
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import pdfplumber

import pypdfium2

from helpers import PDF
from scripts.pdf_table import InvalidDocument, heading, is_footer_page, parse_pdf
from scripts.pdf_visibility import apply_visible_layout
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

    def test_footer_only_final_page_is_accepted(self):
        # Use a real first table page, then simulate the exact text/geometry
        # classification of the 9 December footer-only overflow page.
        with pdfplumber.open(io.BytesIO(PDF)) as original:
            first = original.pages[0]
            footer = Mock(page_number=2, chars=[{}], images=[])
            footer.find_tables.return_value = []
            footer.extract_text.return_value = (
                'Диспетчер С.Л.Бурова\n'
                'Замены есть на сайте www.ttgt.org в разделе Студентам выставляется в 15.00')
            with patch('scripts.pdf_table.pdfplumber.open') as opener, \
                    patch('scripts.pdf_table.apply_visible_layout',
                          side_effect=lambda page: apply_visible_layout(page) if page is first else None):
                opener.return_value.__enter__.return_value.pages = [first, footer]
                parsed = parse_pdf(PDF)
                self.assertEqual(str(parsed.date), '2026-12-01')
                self.assertEqual([(r['group'], r['pair']) for r in parsed.rows],
                                 [('А-1-1', '1'), ('А-1-1', '2')])

    def test_tableless_page_with_extra_text_or_image_rejected(self):
        page = Mock(images=[])
        for text in ('Диспетчер С.Л.Бурова\nА-4-1 1 Физика',
                     'Лист изменений в расписании 1 неделя',
                     'Диспетчер', 'Замены есть на сайте www.ttgt.org',
                     'Диспетчер С.Л.Бурова\n2 3 4'):
            with self.subTest(text=text):
                page.extract_text.return_value = text
                self.assertFalse(is_footer_page(page))
        page.extract_text.return_value = 'Диспетчер С.Л.Бурова'
        page.images = [{}]
        self.assertFalse(is_footer_page(page))

    def test_footer_only_page_cannot_be_first_or_intermediate(self):
        for placement in ('first', 'middle'):
            with self.subTest(placement=placement):
                with pdfplumber.open(io.BytesIO(PDF)) as original:
                    first = original.pages[0]
                    footer = Mock(page_number=1 if placement == 'first' else 2, chars=[{}], images=[])
                    footer.find_tables.return_value = []
                    footer.extract_text.return_value = 'Диспетчер С.Л.Бурова'
                    pages = [footer, first] if placement == 'first' else [first, footer, original.pages[1]]
                    with patch('scripts.pdf_table.pdfplumber.open') as opener, \
                            patch('scripts.pdf_table.apply_visible_layout',
                                  side_effect=lambda page: apply_visible_layout(page) if page is not footer else None):
                        opener.return_value.__enter__.return_value.pages = pages
                        with self.assertRaisesRegex(InvalidDocument, 'unrecognized_table_layout'):
                            parse_pdf(PDF)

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

    @unittest.skipUnless(all(os.environ.get(key) for key in ('TTGT_TEST_DEC4_PDF', 'TTGT_TEST_REFERENCE')),
                         'local official fixtures only')
    def test_dec4_abbreviations_and_split_slot(self):
        parsed = parse_pdf(Path(os.environ['TTGT_TEST_DEC4_PDF']).read_bytes())
        reference = Reference(json.loads(Path(os.environ['TTGT_TEST_REFERENCE']).read_bytes()))
        self.assertEqual(str(parsed.date), '2026-12-04')
        self.assertEqual(len(parsed.rows), 54)
        self.assertEqual(sum(not row['continuation'] for row in parsed.rows), 53)
        updates, issues, _ = resolve(reference, parsed)
        self.assertEqual(len(updates), 52)
        self.assertEqual(issues, [dict(code='unknown_teacher', row=50)])
        first, second = parsed.rows[19:21]
        self.assertEqual((first['group'], first['change']), (second['group'], second['change']))
        subject, surname, initials = first['change'].rsplit(' ', 2)
        suffix = subject.split(' ', 1)[1]
        subject_id, = [id for name, id in reference.catalog['subject'].items() if name.endswith(suffix)]
        group_id = reference.catalog['group'][first['group']]
        teacher_id = reference.catalog['teacher'][f'{surname} {initials}']
        additions = {update['slot']: update['lessons'] for update in updates if update['groupId'] == group_id}
        for row in (first, second):
            lesson, = additions[f"pair:{row['pair']}"]
            room_id = reference.catalog['room'][row['room']]
            self.assertEqual((lesson['subjectId'], lesson['teacherIds'], lesson['roomIds']),
                             (subject_id, [teacher_id], [room_id]))
        subgroup_row = parsed.rows[22]
        self.assertTrue(parsed.rows[23]['continuation'])
        subgroup_slot = next(update for update in updates
                             if update['groupId'] == reference.catalog['group'][subgroup_row['group']]
                             and update['slot'] == f"pair:{subgroup_row['pair']}")
        self.assertEqual([lesson['subgroup'] for lesson in subgroup_slot['lessons']], ['1 п/гр', '2 п/гр'])

    @unittest.skipUnless(all(os.environ.get(key) for key in ('TTGT_TEST_DEC7_PDF', 'TTGT_TEST_REFERENCE')),
                         'local official fixtures only')
    def test_dec7_clipped_cells_and_contextual_replacements(self):
        pdf = Path(os.environ['TTGT_TEST_DEC7_PDF']).read_bytes()
        parsed = parse_pdf(pdf)
        reference = Reference(json.loads(Path(os.environ['TTGT_TEST_REFERENCE']).read_bytes()))
        self.assertEqual((str(parsed.date), parsed.week, len(parsed.rows)), ('2026-12-07', 1, 49))
        self.assertEqual(sum(not row['continuation'] for row in parsed.rows), 48)
        updates, issues, warnings = resolve(reference, parsed)
        self.assertEqual(len(updates), 47)
        self.assertEqual(issues, [dict(code='unknown_teacher', row=46)])
        self.assertEqual(len(warnings), 10)
        slots, _ = reference.base_on(parsed)
        changed = {(record['groupId'], record['slot']): record['lessons'] for record in updates}
        subject_names = {id: name for name, id in reference.catalog['subject'].items()}
        teacher_names = {id: name for name, id in reference.catalog['teacher'].items()}

        def row_and_key(number):
            row = parsed.rows[number - 1]
            return row, (reference.catalog['group'][row['group']], 'pair:' + row['pair'])

        for number in (11, 44, 45):
            row, key = row_and_key(number)
            original, = slots[key]
            subject = subject_names[original['subjectId']]
            teacher = teacher_names[original['teacherIds'][0]]
            expected = subject if number == 44 else f'{subject} {teacher}'
            self.assertEqual(' '.join(row['original'].split()), expected)

        for number in (21, 22, 23, 36):
            _, key = row_and_key(number)
            self.assertEqual(changed[key], [])

        row, key = row_and_key(35)
        addition, = changed[key]
        targets = reference.ids('subject', 'ИТ в ПД')
        semester = reference.semester_on(parsed.date)['id']
        self.assertEqual(len(targets), 2)
        self.assertEqual(targets & reference.group_teacher_subjects[semester, key[0], addition['teacherIds'][0]],
                         {addition['subjectId']})

        rows = [row_and_key(number) for number in (38, 39)]
        self.assertEqual(rows[0][1], rows[1][1])
        self.assertTrue(rows[1][0]['continuation'])
        for (row, _), replacement in zip(rows, changed[rows[0][1]], strict=True):
            self.assertEqual(replacement['roomIds'], [reference.catalog['room'][row['room']]])
            self.assertTrue(row['change'].endswith(teacher_names[replacement['teacherIds'][0]]))

        _, key47 = row_and_key(47)
        _, key48 = row_and_key(48)
        self.assertEqual(changed[key47][0]['subjectId'], slots[key48][0]['subjectId'])
        self.assertEqual(changed[key47][0]['teacherIds'], slots[key48][0]['teacherIds'])
