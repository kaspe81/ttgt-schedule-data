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
