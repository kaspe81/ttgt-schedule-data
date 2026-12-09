import io
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import pdfplumber

from helpers import PDF
from scripts.pdf_table import (
    InvalidDocument, can_reanchor_columns, header_signature, parse_pdf,
)
from scripts.pdf_visibility import apply_visible_layout


HEADER = ['Группа', 'Пара', 'Предмет по расписанию', 'Изменения', 'Кабинет']
DATA = ['К-1-1', '1', 'История', 'Физика', '101']


def table_for(header, data, edges=None):
    edges = edges or [20, 70, 100, 250, 400, 460]
    matrix = [list(header), list(data)]
    rows = [SimpleNamespace(cells=[
        (left, 80 + i * 30, right, 110 + i * 30)
        for left, right in zip(edges, edges[1:])
    ]) for i in range(2)]
    columns = [SimpleNamespace(cells=[row.cells[i] for row in rows])
               for i in range(5)]
    return SimpleNamespace(rows=rows, columns=columns,
                           bbox=(edges[0], 80, edges[-1], 140),
                           extract=lambda: [row[:] for row in matrix])


class AdaptiveLayoutTests(unittest.TestCase):
    def test_candidate_requires_exact_full_header_and_explicit_anchor(self):
        expected = header_signature(HEADER)
        self.assertTrue(can_reanchor_columns(table_for(HEADER, DATA), expected))
        for header, data in [
            (HEADER[:-1] + ['Примечание'], DATA),
            (HEADER[:2] + [HEADER[3], HEADER[2], HEADER[4]], DATA),
            (HEADER, ['', *DATA[1:]]),
            (HEADER, [DATA[0], '', *DATA[2:]]),
        ]:
            with self.subTest(header=header, data=data):
                self.assertFalse(can_reanchor_columns(table_for(header, data), expected))
        table = table_for(HEADER, DATA)
        table.rows[1].cells[0] = None
        self.assertFalse(can_reanchor_columns(table, expected))
        self.assertFalse(can_reanchor_columns(table_for(HEADER, DATA), None))
        self.assertFalse(can_reanchor_columns(table_for(HEADER, DATA), (*expected[:4], '')))

    def test_existing_pdf_result_is_identical_in_both_modes(self):
        self.assertEqual(parse_pdf(PDF), parse_pdf(PDF, adaptive_layout=True))

    def test_shifted_grid_requires_opt_in_and_matching_header(self):
        with pdfplumber.open(io.BytesIO(PDF)) as original:
            first = original.pages[0]
            apply_visible_layout(first)
            original_table = first.find_tables()[0]
            header = original_table.extract()[0]
            self.assertTrue(all(header_signature(header)))
            # The first page is a real fixture. The second page models the
            # detected grid and text of an independently shifted ruled table.
            edges = []
            for col in original_table.columns:
                box = min((b for b in col.cells if b),
                          key=lambda b: b[2] - b[0])
                edges.append(box[0] + 15)
            edges.append(original_table.bbox[2] + 15)
            second = Mock(page_number=2, chars=[{}], images=[],
                          width=first.width, height=first.height)
            second.crop.return_value.extract_text.return_value = ''
            second.extract_text.return_value = 'Диспетчер С.Л.Бурова'
            second.find_tables.return_value = [table_for(header, DATA, edges)]
            with patch('scripts.pdf_table.pdfplumber.open') as opener, \
                    patch('scripts.pdf_table.apply_visible_layout'):
                opener.return_value.__enter__.return_value.pages = [first, second]
                with self.assertRaisesRegex(InvalidDocument, '^inconsistent_page_columns$'):
                    parse_pdf(PDF)
                parsed = parse_pdf(PDF, adaptive_layout=True)
                self.assertEqual([(r['page'], r['group'], r['pair']) for r in parsed.rows],
                                 [(1, 'А-1-1', '1'), (1, 'А-1-1', '2'), (2, 'К-1-1', '1')])
                self.assertEqual(parsed.rows[-1]['room'], '101')
                second.find_tables.return_value = [
                    table_for(header[:-1] + ['Примечание'], DATA, edges)]
                with self.assertRaisesRegex(InvalidDocument, '^inconsistent_page_columns$'):
                    parse_pdf(PDF, adaptive_layout=True)


if __name__ == '__main__':
    unittest.main()
