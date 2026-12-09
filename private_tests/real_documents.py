"""Mandatory offline regressions. Run only via scripts.real_fixtures.

The PDFs, independent Dec 1 transcript and earlier published JSON are private
test inputs. Never regenerate expected values from the parser under test.
"""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
import unicodedata

from scripts.pdf_table import InvalidDocument, parse_pdf as read_pdf
from scripts.resolve import Reference, digest, resolve
from scripts.download import Response
from scripts.update import Publication, run, validate_public

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT/'tests/fixtures/archive_cases.json').read_bytes())

def pdf(day):
    return Path(os.environ['TTGT_TEST_' + day]).read_bytes()

def reference():
    return Path(os.environ['TTGT_TEST_REFERENCE']).read_bytes()

def subject_mode():
    return os.environ.get('TTGT_TEST_SUBJECT_MODE', 'legacy')

def layout_mode():
    return os.environ.get('TTGT_TEST_LAYOUT_MODE', 'strict')


def parse_pdf(content):
    return read_pdf(content, adaptive_layout=layout_mode() == 'adaptive')


def publish(work, ref, day, *, approvals=None):
    data = pdf(day)
    return run(Publication(work), ref, datetime.fromisoformat('2026-12-'+day+'T10:00:00+03:00'),
               fetcher=lambda **_: Response(data, None, None), approvals=approvals,
               subject_mode=subject_mode(), layout_mode=layout_mode())

def normalized(value):
    # Compare visible letters and digits independently of PDF line breaks,
    # punctuation and spaces. Group, pair and room are compared separately.
    return ''.join(c for c in unicodedata.normalize('NFKC', value).casefold() if c.isalnum())

class ArchiveTests(unittest.TestCase):
    def test_exact_archival_pdf_extraction(self):
        directory = Path(os.environ['TTGT_ARCHIVE_PDF_DIR'])
        self.assertTrue(directory.is_dir())
        files = {hashlib.sha256(path.read_bytes()).hexdigest(): path
                 for path in directory.glob('*.pdf')}
        for case in CASES:
            with self.subTest(pdf=case['file']):
                self.assertIn(case['sha256'], files)
                content = files[case['sha256']].read_bytes()
                if 'error' in case:
                    with self.assertRaisesRegex(InvalidDocument, '^'+case['error']+'$'):
                        parse_pdf(content)
                    continue
                doc = parse_pdf(content)
                self.assertEqual((str(doc.date), doc.week, len(doc.rows)),
                                 (case['date'], case['week'], case['rows']))
                self.assertEqual(len({(r['group'],r['pair']) for r in doc.rows}),case['positions'])
                serialized=json.dumps(doc.rows,ensure_ascii=False,sort_keys=True,separators=(',',':'))
                self.assertEqual(digest(serialized.encode()),case['rows_sha256'])

class OfficialTests(unittest.TestCase):
    def assert_counts(self, report, rows, slots):
        self.assertEqual(report['processingStatus'],'verified')
        self.assertEqual((report['recognizedRows'],report['recognizedCells'],
                          report['resolvedCells'],report['reviewCount']),(rows,slots,slots,0))

    def test_dec1_independent_transcript_and_all_52_semantics(self):
        data=pdf('01')
        doc=parse_pdf(data)
        manual=json.loads(Path(os.environ['TTGT_TEST_TRANSCRIPT']).read_bytes())
        self.assertEqual((str(doc.date),doc.week,len(doc.rows)),('2026-12-01',2,52))
        self.assertEqual(manual['sourceSha256'],digest(data))
        self.assertEqual(manual['date'],str(doc.date))
        self.assertEqual(len(manual['rows']),52)
        for actual, expected in zip(doc.rows,manual['rows'],strict=True):
            for field in ('page','row','group','pair','room','continuation','original','change'):
                with self.subTest(row=expected['row'],field=field):
                    a,b=actual[field],expected[field]
                    if field in ('original','change'):
                        a,b=normalized(a),normalized(b)
                    self.assertEqual(a,b)
        ref=Reference(json.loads(reference()), subject_mode=subject_mode())
        updates,issues,warnings=resolve(ref,doc)
        self.assertEqual(issues,[])
        self.assertEqual(len(updates),52)
        cells={(x['groupId'],x['slot']):x['lessons'] for x in updates}
        base,_=ref.base_on(doc)
        expected_keys=set()
        # Explicit canonical titles for each abbreviated/erroneous replacement
        # on the independently read original; exact printed titles for others.
        expansions={
            26:'Основы проектирования цифровых систем',
            32:'Иностранный язык в проф.деятельности',
            33:'Информационные технологии и автоматизированные системы управления(по видам транспорта)',
            36:'Техническая эксплуатация железнодорожного пути и сооружений',
            39:'Основы анализа бухгалтерской отчетности',
            40:'Транспортно-экспедиционная деятельность(по видам транспорта)',
            41:'Настройка и обеспечение функционирования программных систем и комплексов',
        }
        kept={27:'Исаева Е.С.',30:'Исаева Е.С.',34:'Новикова И.В.'}
        for row in manual['rows']:
            n=row['row']
            with self.subTest(semantic_row=n):
                key=(ref.catalog['group'][row['group']],'pair:'+row['pair'])
                expected_keys.add(key)
                lessons=cells[key]
                if row['change']=='снят':
                    # Three partial subgroup cancellations preserve the other
                    # teacher's original lesson, not just its subject name.
                    expected=[l for l in base[key] if ref.catalog['teacher'][kept[n]]
                              in l['teacherIds']] if n in kept else []
                    if n in kept:
                        self.assertEqual(len(expected),1)
                    self.assertEqual(lessons,expected)
                    continue
                title,surname,initials=row['change'].rsplit(' ',2)
                title=expansions.get(n,title)
                # Exact historical APK spelling, including the missing final dot.
                teacher={29:'Дребезов Н.В.',41:'Неминущий М.И '}.get(n,surname+' '+initials)
                self.assertEqual(len(lessons),1)
                item=lessons[0]
                self.assertEqual(item['subjectId'],ref.catalog['subject'][title])
                self.assertEqual(item['teacherIds'],[ref.catalog['teacher'][teacher]])
                self.assertEqual(item['subgroup'],'1 п/гр' if n==32 else None)
                if row['room']=='100/а':
                    self.assertEqual(item['roomIds'],[])
                    self.assertEqual(item['unresolvedRoomLabels'],['100/а'])
                else:
                    self.assertEqual(item['roomIds'],[ref.catalog['room'][row['room']]])
                    self.assertNotIn('unresolvedRoomLabels',item)
        self.assertEqual(set(cells),expected_keys)
        self.assertEqual(sum(w['code']=='unresolved_room' for w in warnings),4)

    def test_dec7_clipped_cells_and_contextual_replacements(self):
        doc=parse_pdf(pdf('07'))
        ref=Reference(json.loads(reference()), subject_mode=subject_mode())
        self.assertEqual((str(doc.date),doc.week,len(doc.rows)),('2026-12-07',1,49))
        self.assertEqual(sum(not row['continuation'] for row in doc.rows),48)
        updates,issues,warnings=resolve(ref,doc)
        self.assertEqual(len(updates),47)
        self.assertEqual(issues,[dict(code='unknown_teacher',row=46)])
        self.assertEqual(len(warnings),10)
        slots,_=ref.base_on(doc)
        changed={(record['groupId'],record['slot']):record['lessons'] for record in updates}
        subjects={v:k for k,v in ref.catalog['subject'].items()}
        teachers={v:k for k,v in ref.catalog['teacher'].items()}
        def row_and_key(number):
            row=doc.rows[number-1]
            return row,(ref.catalog['group'][row['group']],'pair:'+row['pair'])
        for number in (11,44,45):
            row,key=row_and_key(number)
            original,=slots[key]
            subject=subjects[original['subjectId']]
            teacher=teachers[original['teacherIds'][0]]
            expected=subject if number==44 else f'{subject} {teacher}'
            self.assertEqual(' '.join(row['original'].split()),expected)
        for number in (21,22,23,36):
            _,key=row_and_key(number)
            self.assertEqual(changed[key],[])
        row,key=row_and_key(35)
        addition,=changed[key]
        targets=ref.ids('subject','ИТ в ПД')
        semester=ref.semester_on(doc.date)['id']
        self.assertEqual(len(targets),2)
        self.assertEqual(targets & ref.group_teacher_subjects[semester,key[0],addition['teacherIds'][0]],
                         {addition['subjectId']})
        rows=[row_and_key(number) for number in (38,39)]
        self.assertEqual(rows[0][1],rows[1][1])
        self.assertTrue(rows[1][0]['continuation'])
        for (row,_),replacement in zip(rows,changed[rows[0][1]],strict=True):
            self.assertEqual(replacement['roomIds'],[ref.catalog['room'][row['room']]])
            self.assertTrue(row['change'].endswith(teachers[replacement['teacherIds'][0]]))
        _,key47=row_and_key(47)
        _,key48=row_and_key(48)
        self.assertEqual(changed[key47][0]['subjectId'],slots[key48][0]['subjectId'])
        self.assertEqual(changed[key47][0]['teacherIds'],slots[key48][0]['teacherIds'])

    def test_dec8_split_pair_and_abbreviations(self):
        doc=parse_pdf(pdf('08'))
        ref=Reference(json.loads(reference()), subject_mode=subject_mode())
        self.assertEqual((str(doc.date),doc.week,len(doc.rows)),('2026-12-08',1,39))
        self.assertEqual(sum(not row['continuation'] for row in doc.rows),38)
        updates,issues,_=resolve(ref,doc)
        self.assertEqual(issues,[])
        self.assertEqual(len(updates),38)
        changed={(r['groupId'],r['slot']):r['lessons'] for r in updates}
        def cell(group,pair):
            return changed[ref.catalog['group'][group],f'pair:{pair}']
        split=cell('С-1-1',2)
        self.assertEqual(len(split),2)
        for item,teacher,room in zip(split,('Бурлакова Т.А.','Червякова Т.Т.'),('212','213'),strict=True):
            self.assertEqual(item['subjectId'],ref.catalog['subject']['Информатика'])
            self.assertEqual(item['teacherIds'],[ref.catalog['teacher'][teacher]])
            self.assertEqual(item['roomIds'],[ref.catalog['room'][room]])
        language,=cell('В-2-1',3)
        self.assertEqual(language['subjectId'],ref.catalog['subject']['Иностранный язык в проф.деятельности'])
        self.assertEqual(language['teacherIds'],[ref.catalog['teacher']['Акиева Н.В.']])
        self.assertEqual(language['roomIds'],[ref.catalog['room']['236']])
        self.assertEqual(cell('Л-2-3',2),[])
        transferred,=cell('Л-2-3',4)
        self.assertEqual(transferred['subjectId'],ref.catalog['subject']['ЭПС. Механическая часть'])
        self.assertEqual(transferred['teacherIds'],[ref.catalog['teacher']['Кустов И.В.']])
        self.assertEqual(transferred['roomIds'],[ref.catalog['room']['113']])

    def test_dec9_approval_and_four_document_publication_history(self):
        ref_data=reference()
        ref=Reference(json.loads(ref_data), subject_mode=subject_mode())
        doc=parse_pdf(pdf('09'))
        self.assertEqual((str(doc.date),doc.week,len(doc.rows)),('2026-12-09',1,43))
        self.assertTrue(all(r['page']==1 for r in doc.rows))
        self.assertEqual((doc.rows[31]['group'],doc.rows[31]['pair'],doc.rows[31]['change']),
                         ('А-4-1','1','снят'))
        with tempfile.TemporaryDirectory() as work:
            state=Path(work)
            for day,rows,slots in (('01',52,52),('07',49,48),('08',39,38)):
                with self.subTest(day=day):
                    report=publish(state,ref_data,day)
                    self.assert_counts(report,rows,slots)
            # Original wrong pair must never become an automatic cancellation.
            result=publish(state,ref_data,'09',approvals={'formatVersion':1,'approvals':[]})
            self.assertEqual((result['processingStatus'],result['resolvedCells'],result['reviewCount']),
                             ('incomplete',42,1))
            self.assertEqual(result['issues'],[dict(code='original_pair_mismatch',row=32,candidatePairs=[4])])
            self.assertFalse((state/'public/replacements/2026-12-09.json').exists())
            result=publish(state,ref_data,'09')
            self.assert_counts(result,43,43)
            audit,=result['appliedApprovals']
            self.assertEqual((audit['row'],audit['printedPair'],audit['confirmedPair']),(32,1,4))
            # The prior server payloads are frozen, never generated by this test.
            for day in ('07','08','09'):
                with self.subTest(published_day=day):
                    actual=(state/f'public/replacements/2026-12-{day}.json').read_bytes()
                    expected=Path(os.environ['TTGT_TEST_PUBLISHED_'+day]).read_bytes()
                    self.assertEqual(actual,expected)
            payload=json.loads((state/'public/replacements/2026-12-09.json').read_bytes())
            cells={(x['groupId'],x['slot']):x['lessons'] for x in payload['overrides']}
            group=ref.catalog['group']['А-4-1']
            self.assertNotIn((group,'pair:1'),cells)
            self.assertEqual(cells[group,'pair:4'],[])
            lesson,=cells[ref.catalog['group']['ЭС-2-1'],'pair:4']
            self.assertEqual(lesson['subjectId'],ref.catalog['subject']['Техническое обслуживание и ремонт оборудования электрических подстанций и сетей'])
            self.assertEqual(lesson['teacherIds'],[ref.catalog['teacher']['Есипенко С.Н.']])
            self.assertEqual(lesson['roomIds'],[ref.catalog['room']['400']])
            teacher,=Publication(state).teacher_directory.as_state()['teachers']
            self.assertEqual(teacher['name'],'Носкова М.В.')
            self.assertNotIn(teacher['name'],ref.catalog['teacher'])
            self.assertEqual([(s['date'],s['row'],s['sha256']) for s in teacher['sources']],
                             [('2026-12-07',46,digest(pdf('07'))),('2026-12-09',39,digest(pdf('09')))])
            validate_public(state/'public')
