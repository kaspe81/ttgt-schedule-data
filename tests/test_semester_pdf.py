import unittest
from types import SimpleNamespace
from unittest.mock import patch

from scripts.semester_pdf import COLORS, SemesterPDFError, color_at, split_lesson, extract_bundle
from scripts.verify_semester_fixture import CASES


def rect(x0,top,x1,bottom,color):
    return dict(x0=x0,top=top,x1=x1,bottom=bottom,width=x1-x0,height=bottom-top,
                fill=True,non_stroking_color=color)


class SemesterPDFTests(unittest.TestCase):
    def test_whitespace_empty_is_not_unknown(self):
        self.assertEqual(split_lesson(' \n '),[])

    def test_multiline_subject_and_teacher_room(self):
        self.assertEqual(split_lesson('Основы технического\nобслуживания\nСырый А.А.\n229'),
            [dict(subject='Основы технического обслуживания',teacher='Сырый А.А.',room='229',subgroup=None)])

    def test_parallel_teachers_keep_room_relationship_and_no_invented_subgroup(self):
        result=split_lesson('Иностранный язык\nАкиева Н.В. 236\nСамсонова Н.В. 323')
        self.assertEqual([(l['teacher'],l['room'],l['subgroup']) for l in result],
                         [('Акиева Н.В.','236',None),('Самсонова Н.В.','323',None)])

    def test_room_space_and_missing_period(self):
        self.assertEqual(split_lesson('Физическая культура\nПетров М.И 100 а/4')[0],
            dict(subject='Физическая культура',teacher='Петров М.И.',room='100а/4',subgroup=None))

    def test_unknown_text_not_treated_as_empty(self):
        for raw in ('Физика','Физика\nПетров А.А.','Петров А.А. 101','Физика\nПетров А.А. 101\nНеизвестный текст',
                    'Физика 1 п/гр\nПетров А.А. 101','Физика\nПетров А.А. 101\nХимия\nИванова Н.В. 102'):
            with self.subTest(raw=raw),self.assertRaises(SemesterPDFError):
                split_lesson(raw)

    def test_vector_colors(self):
        box=(0,0,40,40)
        self.assertEqual(color_at(SimpleNamespace(rects=[]),box),0)
        for week,color in COLORS.items():
            self.assertEqual(color_at(SimpleNamespace(rects=[rect(*box,color)]),box),week)
        self.assertEqual(color_at(SimpleNamespace(rects=[rect(*box,(1,1,1))]),box),0)

    def test_unknown_and_mixed_fill(self):
        box=(0,0,40,40)
        for fills in ([rect(*box,(.4,.4,.8))],
                      [rect(0,0,40,20,COLORS[1]),rect(0,20,40,40,COLORS[2])],
                      [rect(*box,COLORS[1]),rect(*box,COLORS[2])]):
            with self.assertRaises(SemesterPDFError):
                color_at(SimpleNamespace(rects=fills),box)

    def test_full_width_divider_does_not_change_week(self):
        box=(0,0,40,8)
        self.assertEqual(color_at(SimpleNamespace(rects=[rect(-40,5,120,8,(.753,0,0))]),box),0)

    def test_manifest_baseline_counts(self):
        self.assertEqual([x['course'] for x in CASES],[1,2,3,4])
        self.assertEqual(sum(x['groups'] for x in CASES),76)
        self.assertEqual(sum(x['cells'] for x in CASES),3800)
        self.assertEqual(sum(x['nonempty'] for x in CASES),2246)
        self.assertEqual(sum(x['lessons'] for x in CASES),2406)

    def test_bundle_requires_all_courses_and_consistent_period(self):
        def doc(course):
            return dict(course=course,semester=1,academicYear='2026-2027',groups=[f'А-{course}-1'],review=[])
        docs=[doc(i) for i in range(1,5)]
        with patch('scripts.semester_pdf.extract',side_effect=docs):
            self.assertFalse(extract_bundle([1,2,3,4])['publicationReady'])
        with patch('scripts.semester_pdf.extract',side_effect=docs[:3]):
            with self.assertRaises(SemesterPDFError):extract_bundle([1,2,3])
        docs[-1]['semester']=2
        with patch('scripts.semester_pdf.extract',side_effect=docs):
            with self.assertRaises(SemesterPDFError):extract_bundle([1,2,3,4])
