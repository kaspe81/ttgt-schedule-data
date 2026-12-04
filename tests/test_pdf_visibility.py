from io import BytesIO
import unittest

import pdfplumber

from scripts.pdf_visibility import UnsupportedTextClipping, apply_visible_layout


def text_pdf(commands):
    stream = commands.encode('ascii')
    objects = [
        b'<< /Type /Catalog /Pages 2 0 R >>',
        b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] '
        b'/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
        b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
        f'<< /Length {len(stream)} >>\nstream\n'.encode() + stream + b'\nendstream',
    ]
    content = bytearray(b'%PDF-1.4\n')
    offsets = []
    for n, value in enumerate(objects, 1):
        offsets.append(len(content))
        content.extend(f'{n} 0 obj\n'.encode() + value + b'\nendobj\n')
    xref = len(content)
    content.extend(b'xref\n0 6\n0000000000 65535 f \n')
    content.extend(''.join(f'{offset:010d} 00000 n \n' for offset in offsets).encode())
    content.extend(f'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode())
    return bytes(content)


class VisibilityTests(unittest.TestCase):
    def test_clipped_text_does_not_leak_into_following_row(self):
        source = text_pdf(
            'q 15 110 170 20 re W* n '
            'BT /F1 10 Tf 20 115 Td (Visible above) Tj 0 -22 Td (Hidden tail) Tj ET Q '
            'q 15 90 170 20 re W n BT /F1 10 Tf 20 101 Td (Visible below) Tj ET Q'
        )
        with pdfplumber.open(BytesIO(source)) as raw:
            self.assertIn('Hidden tail', raw.pages[0].extract_text())
        with pdfplumber.open(BytesIO(source)) as filtered:
            page = filtered.pages[0]
            apply_visible_layout(page)
            self.assertEqual(page.extract_text().splitlines(), ['Visible above', 'Visible below'])

    def test_nested_clips_restore_state_and_remove_invisible_text(self):
        source = text_pdf(
            'q 20 70 150 70 re W n q 20 110 150 25 re W n '
            'BT /F1 10 Tf 30 100 Td (Hidden in inner clip) Tj ET Q '
            'BT /F1 10 Tf 30 100 Td (Visible after restore) Tj '
            '3 Tr 0 -12 Td (Invisible by text mode) Tj ET Q'
        )
        with pdfplumber.open(BytesIO(source)) as pdf:
            page = pdf.pages[0]
            apply_visible_layout(page)
            self.assertEqual(page.extract_text(), 'Visible after restore')

    def test_unknown_text_clip_fails_closed(self):
        source = text_pdf(
            'q 10 10 m 10 100 100 100 100 10 c h W n '
            'BT /F1 10 Tf 30 60 Td (Text) Tj ET Q'
        )
        with pdfplumber.open(BytesIO(source)) as pdf:
            with self.assertRaisesRegex(UnsupportedTextClipping, 'unsupported_text_clip'):
                apply_visible_layout(pdf.pages[0])
