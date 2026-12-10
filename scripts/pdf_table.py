"""Read the ruled table and validate its layout using the PDF text layer."""
from dataclasses import dataclass
from datetime import date
from io import BytesIO
import re

import pdfplumber
from pdfplumber.utils.exceptions import PdfminerException
from pdfminer.psparser import PSException
from pdfminer.pdfdocument import PDFException

from scripts.pdf_visibility import UnsupportedTextClipping, apply_visible_layout

MONTHS = 'января февраля марта апреля мая июня июля августа сентября октября ноября декабря'.split()
WEEKDAYS = 'понедельник вторник среда четверг пятница суббота воскресенье'.split()
COLUMN_NAMES = ('группа', 'пара', 'предметпорасписанию', 'изменения')
DASHES = str.maketrans('‐‑‒–—−', '------')
GROUP = re.compile(r'[А-ЯЁA-Z]{1,6}\s*-\s*\d{1,2}\s*-\s*\d{1,3}', re.I)
PAIR = re.compile(r'\d{1,2}')


class InvalidDocument(ValueError):
    date = None


@dataclass(frozen=True)
class Document:
    date: date
    week: int
    rows: list[dict]


def tidy(value):
    return ' '.join((value or '').split())


def raw_cell(value):
    return '\n'.join(' '.join(line.split()) for line in (value or '').splitlines()).strip()


def key(value):
    return ''.join(c for c in value.casefold() if c.isalnum())


def heading(text):
    if not re.search(r'лист\s+изменений\s+в\s+расписании', text, re.I):
        raise InvalidDocument('unrecognized_title')
    dates = re.findall(
        rf'\b(\d{{1,2}})\s+({"|".join(MONTHS)})\s+(\d{{4}})\s*г?\.?\s+([а-яё]+)',
        text.casefold(),
    )
    weeks = re.findall(r'\b([12])\s*(?:-\s*[ая]+\s*)?недел[яию]\b', text.casefold())
    if len(dates) != 1 or len(weeks) != 1:
        raise InvalidDocument('missing_or_ambiguous_date_or_week')
    day, month, year, weekday = dates[0]
    try:
        school_date = date(int(year), MONTHS.index(month) + 1, int(day))
    except ValueError as exc:
        raise InvalidDocument('invalid_date') from exc
    if WEEKDAYS[school_date.weekday()] != weekday:
        raise InvalidDocument('wrong_weekday')
    return school_date, int(weeks[0])


def is_header(values):
    return tuple(map(key, values[:4])) == COLUMN_NAMES


def extract_rows(table, columns, *, signature_column=False):
    """Reuse a vertically merged cell only when it geometrically covers the row."""
    matrix = table.extract()
    spans = list(zip(table.rows, matrix))
    for row, values in spans:
        if len(values) != (6 if signature_column else 5):
            raise InvalidDocument('wrong_number_of_columns')
        if signature_column:
            if is_header([v or '' for v in values]):
                if header_signature(values) != (*COLUMN_NAMES, 'ауд', 'подпись'):
                    raise InvalidDocument('unrecognized_signature_header')
            elif not (key(values[0] or '').startswith('диспетчер') and all(v is None for v in values[1:])):
                if tidy(values[5]) or row.cells[5] is None:
                    raise InvalidDocument('nonempty_or_merged_signature_cell')
                box = row.cells[5]
                if not (box[0] < columns[5] < box[2]) or abs(box[0] - table.columns[5].bbox[0]) > 4:
                    raise InvalidDocument('inconsistent_signature_geometry')
        if is_header([v or '' for v in values]):
            yield row, [tidy(v) for v in values[:5]], True, False
            continue
        if key(values[0] or '').startswith('диспетчер') and all(v is None for v in values[1:]):
            continue
        anchors = [box for box in row.cells[1:5] if box]
        if not anchors:
            raise InvalidDocument('missing_row_geometry')
        bottom = min(box[3] for box in anchors)
        top = min(box[1] for box in anchors)
        midpoint = (top + bottom) / 2
        merged_pair = row.cells[1] is None
        for index in range(5):
            if row.cells[index] is not None:
                continue
            center = columns[index]
            for prior, other_values in spans:
                box = prior.cells[index]
                if box and box[0] < center < box[2] and box[1] < midpoint < box[3]:
                    values[index] = other_values[index]
                    break
        yield row, [raw_cell(v) if i >= 2 else tidy(v) for i, v in enumerate(values[:5])], row.cells[0] is not None, merged_pair



def is_footer_page(page):
    """Recognize only the standard dispatcher footer, never arbitrary tableless pages."""
    if page.images:
        return False
    text = tidy(page.extract_text()).casefold()
    return bool(re.fullmatch(
        r'диспетчер\s+[а-яё]\.\s*[а-яё]\.\s*[а-яё]+(?:-[а-яё]+)*'
        r'(?:\s+замены есть на сайте (?:www\.)?ttgt\.org в разделе студентам'
        r'\s+выставляется в 15[.:]00)?\.?',
        text,
    ))


def header_signature(values):
    return tuple(key(v or '') for v in values)


def can_reanchor_columns(table, expected_header):
    """A changed grid needs its own complete, identical header and group anchor.

    Never infer a column mapping from lesson text or carry a group across a
    changed grid. This candidate intentionally handles only ruled tables.
    """
    if not expected_header or len(expected_header) != 5 or not all(expected_header):
        return False
    matrix = table.extract()
    if len(matrix) < 2 or len(table.rows) != len(matrix):
        return False
    if len(matrix[0]) != 5 or header_signature(matrix[0]) != expected_header:
        return False
    if len(table.rows[0].cells) != 5 or not all(table.rows[0].cells):
        return False
    if len(matrix[1]) != 5 or len(table.rows[1].cells) != 5:
        return False
    if not table.rows[1].cells[0] or not table.rows[1].cells[1]:
        return False
    group = re.sub(r'\s+', '', tidy(matrix[1][0]).translate(DASHES))
    return bool(GROUP.fullmatch(group) and PAIR.fullmatch(tidy(matrix[1][1])))


def parse_pdf(content, *, adaptive_layout=False):
    document_date = None
    try:
        with pdfplumber.open(BytesIO(content)) as pdf:
            if not 1 <= len(pdf.pages) <= 25:
                raise InvalidDocument('unexpected_number_of_pages')
            rows = []
            document_date = week = previous_group = columns = None
            footer_found = False
            clipped_tail_group = None
            reference_header = None
            signature_column = False
            for page in pdf.pages:
                apply_visible_layout(page)
                if not page.chars:
                    raise InvalidDocument('missing_text_layer')
                tables = page.find_tables()
                if (not tables and page.page_number == len(pdf.pages) and rows
                        and not footer_found and not clipped_tail_group and is_footer_page(page)):
                    footer_found = True
                    continue
                if len(tables) != 1:
                    raise InvalidDocument('unrecognized_table_layout')
                table = tables[0]
                header_text = page.crop((0, 0, page.width, table.bbox[1])).extract_text() or ''
                if page.page_number == 1:
                    document_date, week = heading(header_text)
                elif 'лист изменений' in header_text.casefold() and heading(header_text) != (document_date, week):
                    raise InvalidDocument('inconsistent_page_heading')
                col_objects = table.columns
                if page.page_number == 1 and adaptive_layout and len(col_objects) == 6:
                    matrix = table.extract()
                    signature_column = bool(matrix and header_signature(matrix[0]) == (*COLUMN_NAMES, 'ауд', 'подпись')
                                            and all(table.rows[0].cells))
                if len(col_objects) != (6 if signature_column else 5):
                    raise InvalidDocument('wrong_number_of_columns')
                centers = []
                for index, col in enumerate(col_objects):
                    boxes = [box for box in col.cells if box and box[2] - box[0] < table.bbox[2] - table.bbox[0] - 4]
                    if index == 0 and not boxes and columns is not None:
                        centers.append(columns[0])
                    elif boxes:
                        left, _, right, _ = min(boxes, key=lambda box: box[2] - box[0])
                        centers.append((left + right) / 2)
                    else:
                        raise InvalidDocument('missing_column_geometry')
                if columns is not None and any(abs(a - b) > 4 for a, b in zip(columns, centers)):
                    if (not adaptive_layout or clipped_tail_group
                            or signature_column or not can_reanchor_columns(table, reference_header)):
                        raise InvalidDocument('inconsistent_page_columns')
                columns = centers
                group_right = min(box[0] for box in col_objects[1].cells if box)
                footer_found = bool(re.search(r'\bдиспетчер\b', (page.extract_text() or '').casefold()))
                tail_group = None
                needs_next_page_confirmation = False
                if page.page_number < len(pdf.pages) and table.bbox[3] < page.height:
                    tail_box = (table.bbox[0], table.bbox[3], group_right, page.height)
                    tail = tidy(page.crop(tail_box).extract_text())
                    if not tail and not table.rows[-1].cells[0]:
                        raw = pdfplumber.page.Page(pdf, page.page_obj, page.page_number, page.initial_doctop)
                        tail = tidy(raw.crop(tail_box).extract_text())
                        needs_next_page_confirmation = True
                    if GROUP.fullmatch(tail.translate(DASHES)):
                        tail_group = re.sub(r'\s+', '', tail.translate(DASHES))
                group_spans = [
                    row.cells[0] for row in table.rows if row.cells[0] and row.cells[0][2] < columns[1]
                ]
                last_group_bottom = max((box[3] for box in group_spans), default=0)
                first_group_top = min((box[1] for box in group_spans), default=page.height)
                if clipped_tail_group:
                    if first_group_top <= table.bbox[1]:
                        raise InvalidDocument('unconfirmed_clipped_group')
                    leading = page.crop((table.bbox[0], table.bbox[1], group_right, first_group_top))
                    label = re.sub(r'\s+', '', tidy(leading.extract_text()).translate(DASHES))
                    if label != clipped_tail_group:
                        raise InvalidDocument('unconfirmed_clipped_group')
                clipped_tail_group = tail_group if needs_next_page_confirmation else None
                pending_group = False
                found_header = False
                page_count = 0
                for geometry, values, group_box, merged_pair in extract_rows(table, columns, signature_column=signature_column):
                    group, pair, original, change, room = values
                    if is_header(values) and not page_count and not found_header:
                        found_header = True
                        if page.page_number == 1:
                            reference_header = header_signature(values)
                        continue
                    if page.page_number == 1 and not found_header:
                        raise InvalidDocument('missing_table_header')
                    group = re.sub(r'\s+', '', group.translate(DASHES))
                    if group:
                        if not GROUP.fullmatch(group):
                            raise InvalidDocument('unreadable_group_cell')
                        previous_group = group
                    elif tail_group and not group_box and geometry.cells[1] and geometry.cells[1][1] >= last_group_bottom - .1:
                        previous_group = tail_group
                        pending_group = True
                    else:
                        pair_box = geometry.cells[1]
                        continuing_page = (
                            page.page_number > 1 and not group_box and previous_group
                            and pair_box and pair_box[1] < first_group_top
                        )
                        if not continuing_page:
                            raise InvalidDocument('missing_group_cell')
                    if not PAIR.fullmatch(pair) or not (change or room):
                        raise InvalidDocument('incomplete_table_row')
                    page_count += 1
                    rows.append(dict(page=page.page_number, row=len(rows) + 1,
                                     group=previous_group, pair=pair, original=original,
                                     change=change, room=room, continuation=merged_pair))
                if tail_group and not pending_group:
                    raise InvalidDocument('orphan_group_label')
                if not page_count:
                    raise InvalidDocument('empty_table_page')
            if not footer_found:
                raise InvalidDocument('missing_closing_footer')
            return Document(document_date, week, rows)
    except UnsupportedTextClipping as exc:
        error = InvalidDocument(str(exc))
        error.date = document_date
        raise error from exc
    except InvalidDocument as exc:
        exc.date = document_date
        raise
    except (PdfminerException, PDFException, PSException, ValueError, OSError, TypeError, IndexError) as exc:
        error = InvalidDocument('corrupt_pdf')
        error.date = document_date
        raise error from exc
