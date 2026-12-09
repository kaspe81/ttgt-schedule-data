"""Synthetic independent references exercising the exact Dec 10 printed titles.

Catalog titles except the known truncated title are illustrative canonical
names; the real semester reference is required for a separate release gate.
"""
import unittest
from helpers import example_reference, lesson, row, document
from scripts.resolve import Reference, base_version, resolve
from scripts.subject_keywords import KeywordMatcher

G='Обеспечение грузовых перевозок (по видам транспорта)'
B='Разработка объёмно-планировочных и конструктивных решений различных объектов капитального строительства'
P='Контроль за соблюдением технологической дисциплины при эксплуатации ПТ, С ДМ и оборудования'
U='Управление деят-ю структурного подразделения при выпол. стр.- монтаж. работ, эксплуатации и реконстр'
O='Экономика отрасли'
D='Теоретические основы построения и эксплуатации перегонных систем СЦБ и ЖАТ'
S='Теоретические основы построения и эксплуатации станционных систем СЦБ и ЖАТ'

ROWS=(
 row(group='Д-3-2',pair='4',original='',change='Обесп ГП (по видам транспорта) Тюльпинова Ю.С.',room='232',row=31),
 row(group='С-3-1',pair='1',original='Раз-ка объёмно-планиров и конструкт решений разл объектов капит строительства Березкина Т.А.',change='снят',row=41),
 row(group='ПМ-4-2',pair='5',original='Контр за соблюдением технол дисц при экспл ПТ, С ДМ и обор Сафронова О.В.',change='снят',row=54),
 row(group='С-4-1',pair='1',original='',change='Управление деят-ю структурного подразделения при выпол. стр.-монтаж. работ, эксплуатации и реконструкции зданий и сооружений Березкина Т.А.',room='102',row=56),
 row(group='С-4-1',pair='3',original='Управ деят-ю структ подразделения при выпол. стр.-монтаж. работ, экспл и рекон зданий и сооруж Березкина Т.А.',change='Экономика отрасли Кочеткова Т.Г.',room='103',row=57),
)


def reference(mode='keyword'):
    value=example_reference()
    value['groups']=[dict(id=g,name=g,course=4) for g in ('Д-3-2','С-3-1','ПМ-4-2','С-4-1','А-4-1')]
    value['subjects']=[dict(id=i,name=n) for i,n in zip('gbpuods',(G,B,P,U,O,D,S))]
    value['teachers']=[dict(id=i,name=n) for i,n in (
        ('ty','Тюльпинова Ю.С.'),('be','Березкина Т.А.'),('sa','Сафронова О.В.'),
        ('ko','Кочеткова Т.Г.'),('sy','Сырый А.А.'))]
    value['rooms']=[dict(id=n,name=n) for n in ('232','102','103')]
    value['aliases']={}
    value['bellProfiles'][0]['usual']={f'pair:{i}':[480+100*i,570+100*i] for i in range(1,6)}
    slots=[]
    for group in value['groups']:
        for day in (3,4):
            for i in range(1,6):
                slots.append(dict(groupId=group['id'],slot=f'pair:{i}',weekday=day,
                    week=1,semesterId='2026',lessons=[]))
    def add(group,day,pair,subject,teacher):
        cell=next(x for x in slots if x['groupId']==group and x['weekday']==day and x['slot']==f'pair:{pair}')
        cell['lessons']=[lesson(group+str(day)+str(pair),subject,teacher,'102')]
    add('Д-3-2',3,1,'g','ty')
    add('С-3-1',4,1,'b','be')
    add('ПМ-4-2',4,5,'p','sa')
    add('С-4-1',4,3,'u','be')
    add('А-4-1',3,1,'d','sy')
    add('А-4-1',3,2,'s','sy')
    value['baseSlots']=slots
    value['baseVersion']=base_version(value)
    return Reference(value,subject_mode=mode)


class KeywordTests(unittest.TestCase):
    def test_dec10_printed_rows_with_synthetic_reference(self):
        ref=reference()
        overrides,issues,_=resolve(ref,document(*ROWS,day='2026-12-10',week=1))
        self.assertEqual(issues,[])
        actual={(r['groupId'],r['slot']):[l['subjectId'] for l in r['lessons']] for r in overrides}
        self.assertEqual(actual,{('Д-3-2','pair:4'):['g'],('С-3-1','pair:1'):[],
            ('ПМ-4-2','pair:5'):[],('С-4-1','pair:1'):['u'],('С-4-1','pair:3'):['o']})

    def test_distinguishing_keywords_not_shared_letters(self):
        m=KeywordMatcher(reference())
        allowed={'d','s'}
        common='Теоретич основы построения и эксплуат '
        suffix=' систем СЦБ и ЖАТ'
        self.assertEqual(m.choose(common+'перегон'+suffix,allowed),'d')
        self.assertEqual(m.choose(common+'станц'+suffix,allowed),'s')
        self.assertIsNone(m.choose(common.strip()+suffix,allowed))
        self.assertIsNone(m.choose(common+'станц'+suffix,{'d'}))
        self.assertIsNone(m.choose('Системы СЦБ и ЖАТ',allowed))

    def test_context_is_required_and_no_teacher_only_guess(self):
        m=KeywordMatcher(reference())
        self.assertEqual(m.replacement('Обесп ГП (по видам транспорта)','2026','Д-3-2',['ty'],True),'g')
        self.assertIsNone(m.replacement('Обесп ГП (по видам транспорта)','2026','Д-3-2',['be'],True))
        self.assertIsNone(m.replacement('Обесп ГП (по видам транспорта)','2026','Д-3-2',['ty'],False))
        self.assertIsNone(m.replacement('Неизвестная дисциплина','2026','Д-3-2',['ty'],True))

    def test_wrong_original_slot_still_blocks(self):
        wrong=dict(ROWS[1],pair='2')
        overrides,issues,_=resolve(reference(),document(wrong,day='2026-12-10',week=1))
        self.assertEqual(overrides,[])
        self.assertTrue(issues)

    def test_guarded_default_unchanged(self):
        ref=reference('guarded')
        _,issues,_=resolve(ref,document(*ROWS,day='2026-12-10',week=1))
        self.assertTrue(issues)
        self.assertNotIn('keyword_original',ref.subject_decisions)

if __name__=='__main__':unittest.main()
