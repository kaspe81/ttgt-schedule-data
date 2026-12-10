"""Synthetic independent references exercising the exact Dec 10 printed titles.

Catalog titles except the known truncated title are illustrative canonical
names; the real semester reference is required for a separate release gate.
"""
import unittest
from helpers import example_reference, lesson, row, document
from scripts.resolve import Reference, base_version, resolve
from scripts.subject_keywords import KeywordMatcher
from scripts.cancellation_context import evidence, relaxed_evidence, retry_cancellations

G='Обеспечение грузовых перевозок (по видам транспорта)'
B='Разработка объёмно-планировочных и конструктивных решений различных объектов капитального строительства'
P='Контроль за соблюдением технологической дисциплины при эксплуатации ПТ, С ДМ и оборудования'
U='Управление деят-ю структурного подразделения при выпол. стр.- монтаж. работ, эксплуатации и реконстр'
O='Экономика отрасли'
D='Теоретические основы построения и эксплуатации перегонных систем СЦБ и ЖАТ'
S='Теоретические основы построения и эксплуатации станционных систем СЦБ и ЖАТ'

B_WITNESS='Разраб объёмно-планировочных и констр решений различных объектов кап строит'
P_WITNESS='Контроль за соблюдением технол дисциплиныпри экспл ПТ, С ДМ и оборудования'

ROWS=(
 row(group='Д-3-2',pair='4',original='',change='Обесп ГП (по видам транспорта) Тюльпинова Ю.С.',room='232',row=31),
 row(group='С-3-1',pair='1',original='Раз-ка объёмно-планиров и конструкт решений разл объектов капит строительства Березкина Т.А.',change='снят',row=41),
 row(group='ПМ-4-2',pair='5',original='Контр за соблюдением технол дисц при экспл ПТ, С ДМ и обор Сафронова О.В.',change='снят',row=54),
 row(group='С-4-1',pair='1',original='',change='Управление деят-ю структурного подразделения при выпол. стр.-монтаж. работ, эксплуатации и реконструкции зданий и сооружений Березкина Т.А.',room='102',row=56),
 row(group='С-4-1',pair='3',original='Управ деят-ю структ подразделения при выпол. стр.-монтаж. работ, экспл и рекон зданий и сооруж Березкина Т.А.',change='Экономика отрасли Кочеткова Т.Г.',room='103',row=57),
)


def reference(mode='keyword', abbreviated_catalog=False, prefix_collision=False, rival_assignment=False):
    value=example_reference()
    value['groups']=[dict(id=g,name=g,course=4) for g in ('Д-3-2','С-3-1','ПМ-4-2','С-4-1','А-4-1')]
    value['subjects']=[dict(id=i,name=n) for i,n in zip('gbpuods',(G,B,P,U,O,D,S))]
    if abbreviated_catalog:
        next(s for s in value['subjects'] if s['id']=='b')['name']=B_WITNESS
        next(s for s in value['subjects'] if s['id']=='p')['name']=P_WITNESS
    if prefix_collision or rival_assignment:
        value['subjects'].append(dict(id='rival',name='Основы планиров'))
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
    if rival_assignment:add('С-3-1',3,2,'rival','be')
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

    def test_corroboration_two_shortened_titles(self):
        ref=reference(abbreviated_catalog=True)
        a=ROWS[1];b=ROWS[2]
        witnesses=[
            row(group='С-3-1',pair='4',original='',change=B_WITNESS+' Березкина Т.А.',room='102',row=42),
            row(group='ПМ-4-2',pair='1',original='',change=P_WITNESS+' Сафронова О.В.',room='102',row=50)]
        overrides,issues,_=resolve(ref,document(a,b,*witnesses,day='2026-12-10',week=1))
        self.assertEqual(issues,[])
        actual={(r['groupId'],r['slot']):[l['subjectId'] for l in r['lessons']] for r in overrides}
        self.assertEqual(actual,{('С-3-1','pair:1'):[],('С-3-1','pair:4'):['b'],
            ('ПМ-4-2','pair:5'):[],('ПМ-4-2','pair:1'):['p']})
        self.assertEqual(ref.subject_decisions['corroborated_cancellation'],2)

    def test_corroboration_negative_controls(self):
        witness=row(group='С-3-1',pair='4',original='',change=B_WITNESS+' Березкина Т.А.',room='102',row=42)
        for label,original,addition in (
            ('foreign title',dict(ROWS[1],original='Раз-ка объёмно-планиров и конструкт решений разл объектов капит ремонта Березкина Т.А.'),[witness]),
            ('wrong teacher',dict(ROWS[1],original=ROWS[1]['original'].replace('Березкина Т.А.','Сафронова О.В.')),[witness]),
            ('wrong pair',dict(ROWS[1],pair='2'),[witness]),
            ('no witness',ROWS[1],[]),
            ('wrong group',ROWS[1],[dict(witness,group='С-4-1')]),
        ):
            with self.subTest(label=label):
                ref=reference(abbreviated_catalog=True)
                overrides,issues,_=resolve(ref,document(original,*addition,day='2026-12-10',week=1))
                self.assertTrue(any(i.get('row')==41 for i in issues))
                self.assertEqual(ref.subject_decisions['corroborated_cancellation'],0)

    def test_distinctive_witness_words(self):
        vocab=KeywordMatcher(reference()).vocabulary
        self.assertFalse(evidence('Теоретические основы построения и эксплуатации перегонных систем СЦБ и ЖАТ',
                                  'Теоретические основы построения и эксплуатации станционных систем СЦБ и ЖАТ',vocab))
        self.assertFalse(evidence('Системы СЦБ и ЖАТ','Системы СЦБ и ЖАТ',vocab))

    def test_relaxed_prefix_collision_only_with_independent_witness(self):
        witness=row(group='С-3-1',pair='4',original='',change=B_WITNESS+' Березкина Т.А.',room='102',row=42)
        ref=reference(abbreviated_catalog=True,prefix_collision=True)
        text=ROWS[1]['original'].rsplit(' ',2)[0]
        self.assertFalse(evidence(text,B_WITNESS,KeywordMatcher(ref).vocabulary))
        self.assertTrue(relaxed_evidence(text,B_WITNESS,frozenset()))
        overrides,issues,_=resolve(ref,document(ROWS[1],witness,day='2026-12-10',week=1))
        self.assertEqual(issues,[])
        self.assertEqual(ref.subject_decisions['cancellation_relaxed_prefix'],1)
        self.assertEqual(next(o for o in overrides if o['slot']=='pair:1')['lessons'],[])

    def test_relaxed_prefix_conflict_remains_blocked(self):
        witness=row(group='С-3-1',pair='4',original='',change=B_WITNESS+' Березкина Т.А.',room='102',row=42)
        for label,original,addition,rival in (
            ('rival keyword',ROWS[1],[witness],True),
            ('no witness',ROWS[1],[],False),
            ('different discipline',dict(ROWS[1],original=ROWS[1]['original'].replace('строительства','ремонта')),[witness],False),
            ('wrong slot',dict(ROWS[1],pair='2'),[witness],False),
        ):
            with self.subTest(label=label):
                ref=reference(abbreviated_catalog=True,prefix_collision=True,rival_assignment=rival)
                _,issues,_=resolve(ref,document(original,*addition,day='2026-12-10',week=1))
                self.assertTrue(any(i.get('row')==41 for i in issues))
                self.assertEqual(ref.subject_decisions['cancellation_relaxed_prefix'],0)
        self.assertFalse(relaxed_evidence('Системы СЦБ и ЖАТ','Системы СЦБ и ЖАТ',frozenset()))

    def test_guarded_default_unchanged(self):
        ref=reference('guarded')
        _,issues,_=resolve(ref,document(*ROWS,day='2026-12-10',week=1))
        self.assertTrue(issues)
        self.assertNotIn('keyword_original',ref.subject_decisions)

class Dec11CancellationTests(unittest.TestCase):
    def make_ref(self, rival=False):
        value=example_reference()
        value['groups']=[dict(id='pm',name='ПМ-4-2',course=4),dict(id='r',name='Р-4-1',course=4)]
        value['subjects']=[
            dict(id='diag',name='Диагностика технического состояния машин'),
            dict(id='repair',name='Основы технического обслуживания и ремонта оборудования оперативно- технологической связи на транспор'),
        ]
        if rival:
            value['subjects'].append(dict(id='rival',name='Диагностика ТС машин'))
        value['teachers']=[dict(id='ku',name='Кулешин С.С.'),dict(id='dr',name='Дребизов Н.В.')]
        value['rooms']=[dict(id='102',name='102')]
        value['aliases']={}
        value['bellProfiles'][0]['usual']['pair:3']=[710,800]
        value['baseSlots']=[
            dict(groupId='pm',slot='pair:1',weekday=5,week=1,semesterId='2026',
                 lessons=[lesson('l1','diag','ku','102')]),
            dict(groupId='pm',slot='pair:2',weekday=5,week=1,semesterId='2026',lessons=[]),
            dict(groupId='r',slot='pair:3',weekday=5,week=1,semesterId='2026',
                 lessons=[lesson('l3','repair','dr','102')]),
        ]
        value['baseVersion']=base_version(value)
        return Reference(value,subject_mode='keyword')

    def test_dec11_exact_cancellations(self):
        ref=self.make_ref()
        rows=[
            row(group='ПМ-4-2',pair='1',original='Диагностика ТС машин Кулешин С.С.',change='снят',row=40),
            row(group='Р-4-1',pair='3',original='Основы ТО и ремонта оборудования оперативно-технологической связи на транспорте Дребизов Н.В.',change='снят',row=44),
        ]
        overrides,issues,_=resolve(ref,document(*rows,day='2026-12-11',week=1))
        self.assertEqual(issues,[])
        self.assertEqual({(o['groupId'],o['slot']):o['lessons'] for o in overrides},
                         {('pm','pair:1'):[],('r','pair:3'):[]})
        self.assertEqual(ref.subject_decisions['keyword_original'],2)

    def test_wrong_teacher_pair_title_or_competing_catalog_still_blocks(self):
        printed='Диагностика ТС машин Кулешин С.С.'
        base=row(group='ПМ-4-2',pair='1',original=printed,change='снят',row=40)
        for label,record,rival in (
            ('wrong teacher',dict(base,original=printed.replace('Кулешин С.С.','Дребизов Н.В.')),False),
            ('wrong pair',dict(base,pair='2'),False),
            ('wrong title',dict(base,original=printed.replace('Диагностика','Ремонт')),False),
            ('competing catalog',base,True),
        ):
            with self.subTest(label=label):
                overrides,issues,_=resolve(self.make_ref(rival),document(record,day='2026-12-11',week=1))
                self.assertEqual(overrides,[])
                self.assertTrue(issues)


if __name__=='__main__':unittest.main()
