import unittest
from unittest.mock import patch

from scripts.semester_pdf import SemesterPDFError
from scripts.semester_source import (
    HOME, article_period, audit, collect, compare, discover_article, discover_pdfs, index,
)

ARTICLE = 'https://ttgt.org/novosti/raspisanie-na-1-semestr-2026-2027-uchebnogo-goda'
MENU = '<a href="' + ARTICLE + '?layout=edit">Расписание</a>'
COURSES = ''.join(f'<a href="/images/raspisanie/{i}kurs_1s_26_27.pdf"><b>{i} курс</b></a>' for i in range(1, 5))


def candidate():
    docs = []
    for course in range(1, 5):
        group = f'А-{course}-1'
        cells = [dict(group=group, week=w, weekday=d, pair=p, lessons=[])
                 for w in (1, 2) for d in range(1, 6) for p in range(1, 6)]
        docs.append(dict(course=course, academicYear='2026-2027', semester=1,
                         groups=[group], cells=cells, sourceSha256='x', review=[]))
    return dict(academicYear='2026-2027', semester=1,
                groups=[d['groups'][0] for d in docs], courses=docs, publicationReady=False)


class SourceTests(unittest.TestCase):
    def test_discover_menu_and_course_links(self):
        self.assertEqual(discover_article(MENU), ARTICLE)
        links = discover_pdfs(COURSES, ARTICLE)
        self.assertEqual(list(links), [1, 2, 3, 4])
        self.assertEqual(links[1], 'https://ttgt.org/images/raspisanie/1kurs_1s_26_27.pdf')
        self.assertEqual(article_period(ARTICLE), ('2026-2027', 1))

    def test_menu_rejects_missing_external_and_ambiguous(self):
        for html in ('', MENU.replace('ttgt.org', 'example.com'),
                     MENU + MENU.replace('-1-semestr-', '-2-semestr-')):
            with self.subTest(html=html), self.assertRaises(SemesterPDFError):
                discover_article(html)

    def test_menu_deduplicates_same_article(self):
        self.assertEqual(discover_article(MENU + MENU), ARTICLE)

    def test_course_links_fail_closed(self):
        for html in (COURSES.replace('4 курс', 'other'),
                     COURSES.replace('/images/raspisanie/1kurs', 'https://example.com/images/raspisanie/1kurs'),
                     COURSES.replace('1kurs_', '2kurs_'),
                     COURSES + '<a href="/images/raspisanie/other.pdf">1 курс</a>',
                     COURSES.replace('1kurs_1s_26_27.pdf', '1kurs_1s_26_27.pdf?x=1')):
            with self.subTest(html=html), self.assertRaises(SemesterPDFError):
                discover_pdfs(html, ARTICLE)

    def test_validate_grid_and_distinguish_unknown(self):
        c = candidate()
        self.assertEqual(len(index(c)), 200)
        c['courses'][0]['cells'][0]['lessons'] = None
        self.assertEqual(audit(c)['unresolvedCells'], 1)
        self.assertFalse(audit(c)['publicationReady'])
        c['courses'][0]['cells'].pop()
        with self.assertRaises(SemesterPDFError):
            index(c)

    def test_duplicate_cell_rejected(self):
        c = candidate()
        c['courses'][0]['cells'][1] = c['courses'][0]['cells'][0]
        with self.assertRaises(SemesterPDFError):
            index(c)

    def test_comparison_same_semester_and_new_semester(self):
        old, new = candidate(), candidate()
        new['courses'][0]['cells'][0]['lessons'] = None
        self.assertEqual(compare(old, new)['changedCells'], 1)
        new['semester'] = 2
        for doc in new['courses']:
            doc['semester'] = 2
        self.assertIsNone(compare(old, new)['changedCells'])

    def test_collect_validates_downloaded_course_header_and_period(self):
        import hashlib
        pdfs = {i: f'%PDF-1.7\n{i}\n%%EOF\n'.encode() for i in range(1, 5)}
        calls = []

        def getter(url, *, pdf=False):
            calls.append(url)
            if url == HOME:
                return MENU
            if url == ARTICLE:
                return COURSES
            return pdfs[int(url.split('/')[-1][0])]

        c = candidate()
        for doc in c['courses']:
            doc['sourceSha256'] = hashlib.sha256(pdfs[doc['course']]).hexdigest()
        with patch('scripts.semester_source.extract_bundle', return_value=c):
            result, report = collect(getter=getter)
            self.assertEqual(len(calls), 6)
            self.assertEqual(len(result['source']['pdfs']), 4)
            self.assertFalse(report['publicationReady'])
            c['courses'][0]['sourceSha256'] = c['courses'][1]['sourceSha256']
            with self.assertRaisesRegex(SemesterPDFError, 'header disagree'):
                collect(getter=getter)

    def test_no_download_after_bad_links(self):
        calls = []

        def getter(url, *, pdf=False):
            calls.append(url)
            return MENU if url == HOME else '<p>missing</p>'

        with self.assertRaises(SemesterPDFError):
            collect(getter=getter)
        self.assertEqual(calls, [HOME, ARTICLE])
