"""Offline integration fixtures. Run with reportlab==4.4.9 installed."""
import io
import unittest

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from scripts.pdf_table import InvalidDocument, parse_pdf

HEADER = ('Группа', 'Пара', 'Предмет по расписанию', 'Изменения', 'Ауд.')
BASE = (25, 90, 125, 320, 500, 565)
ROWS = (
    ('А-1-1', '1', 'История', 'Физика', '101'),
    ('А-1-1', '2', 'Физика', 'Математика', '102'),
    ('К-1-1', '1', 'Математика', 'История', '201'),
    ('К-1-1', '2', 'История', 'Физика', '202'),
)


def make_pdf(second_edges=BASE, second_header=HEADER,
             first_group=True, second_date='1 Декабря 2026 г. Вторник',
             footer=True, signature=False, signature_header='Подпись', signature_value='',
             second_signature=True):
    output = io.BytesIO()
    font = 'LayoutFixture'
    if font not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(
            font, '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'))
    pdf = canvas.Canvas(output, pagesize=(595, 842), invariant=1)
    pdf.setTitle('SYNTHETIC LAYOUT TEST - NOT OFFICIAL')
    for index, edges in enumerate((BASE, second_edges)):
        pdf.setFont(font, 12)
        pdf.drawCentredString(297, 805, 'Лист изменений в расписании 2 неделя')
        pdf.drawCentredString(297, 785, second_date if index else '1 Декабря 2026 г. Вторник')
        header = second_header if index else HEADER
        extra_column = signature and (not index or second_signature)
        if extra_column:
            edges = (*edges[:-2], edges[-2]-25, edges[-1]-50, edges[-1])
            if header is not None:
                header = (*header, signature_header)
        data = list(ROWS[index * 2:index * 2 + 2])
        if index and not first_group:
            data[0] = ('', *data[0][1:])
        if extra_column:
            data = [(*r, signature_value) for r in data]
        grid = [header, *data] if header is not None else data
        top, h = 750, 30
        pdf.setLineWidth(0.7)
        for i in range(len(grid) + 1):
            pdf.line(edges[0], top - i*h, edges[-1], top - i*h)
        for x in edges:
            pdf.line(x, top, x, top - len(grid)*h)
        pdf.setFont(font, 8)
        for i, row in enumerate(grid):
            for j, value in enumerate(row):
                pdf.drawCentredString((edges[j]+edges[j+1])/2,
                                      top-i*h-18, value)
        if index and footer:
            pdf.drawString(400, top-len(grid)*h-20, 'Диспетчер Т.С.Тестов')
        pdf.showPage()
    pdf.save()
    return output.getvalue()


class GeneratedLayoutTests(unittest.TestCase):
    def assert_rows(self, doc):
        self.assertEqual(str(doc.date), '2026-12-01')
        self.assertEqual(doc.week, 2)
        self.assertEqual([tuple(r[k] for k in ('group','pair','original','change','room'))
                          for r in doc.rows], list(ROWS))
        self.assertEqual([r['page'] for r in doc.rows], [1,1,2,2])
        self.assertEqual([r['row'] for r in doc.rows], [1,2,3,4])

    def test_control(self):
        pdf = make_pdf()
        self.assert_rows(parse_pdf(pdf))
        self.assertEqual(parse_pdf(pdf), parse_pdf(pdf, adaptive_layout=True))

    def test_positive_layout_variants(self):
        for edges in (
            tuple(x+12 for x in BASE),
            tuple(x-12 for x in BASE),
            (25, 105, 145, 300, 490, 565),
            (35, 100, 145, 340, 510, 555),
        ):
            with self.subTest(edges=edges):
                pdf = make_pdf(second_edges=edges)
                with self.assertRaisesRegex(InvalidDocument, '^inconsistent_page_columns$'):
                    parse_pdf(pdf)
                self.assert_rows(parse_pdf(pdf, adaptive_layout=True))

    def test_negative_layout_variants(self):
        edges = tuple(x+12 for x in BASE)
        for options in (
            {'second_header': None},
            {'second_header': (*HEADER[:4], 'Примечание')},
            {'second_header': (*HEADER[:2], HEADER[3], HEADER[2], HEADER[4])},
            {'first_group': False},
        ):
            with self.subTest(options=options):
                with self.assertRaises(InvalidDocument):
                    parse_pdf(make_pdf(second_edges=edges, **options), adaptive_layout=True)

    def test_other_validation_remains_active(self):
        edges = tuple(x+12 for x in BASE)
        for options, error in (
            ({'second_date': '2 Декабря 2026 г. Среда'}, 'inconsistent_page_heading'),
            ({'footer': False}, 'missing_closing_footer'),
        ):
            with self.subTest(options=options):
                with self.assertRaisesRegex(InvalidDocument, '^'+error+'$'):
                    parse_pdf(make_pdf(second_edges=edges, **options), adaptive_layout=True)

    def test_explicit_blank_signature_column(self):
        for header in (HEADER, None):
            with self.subTest(header=header):
                pdf = make_pdf(signature=True, second_header=header)
                self.assert_rows(parse_pdf(pdf, adaptive_layout=True))
                with self.assertRaisesRegex(InvalidDocument, 'wrong_number_of_columns'):
                    parse_pdf(pdf)

    def test_signature_column_rejects_unknown_content_or_inconsistent_grid(self):
        for options in (
            {'signature_header': 'Примечание'},
            {'signature_value': 'Физика'},
            {'second_signature': False},
            {'second_edges': tuple(x+12 for x in BASE)},
        ):
            with self.subTest(options=options):
                with self.assertRaises(InvalidDocument):
                    parse_pdf(make_pdf(signature=True, **options), adaptive_layout=True)


if __name__ == '__main__':
    unittest.main()
