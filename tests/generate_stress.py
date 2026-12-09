"""Twenty isolated synthetic PDF stress cases. Never publish."""
import argparse
import hashlib
import json
from pathlib import Path
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

BASE=(25,90,125,320,500,565)
SHIFT=(37,102,137,332,512,577)
HEAD=('Группа','Пара','Предмет по расписанию','Изменения','Ауд.')
A=('А-1-1','2','','Физика Петров А.А.','101')
B=('К-1-1','1','','Математика Смирнова Н.В.','200')
C=('К-1-1','2','','История Петров А.А.','101')
F='Диспетчер Т.С.Тестов'
SITE='Замены есть на сайте www.ttgt.org в разделе Студентам выставляется в 15.00'

def row(base, **changes):
    return tuple(changes.get(k,v) for k,v in zip(('group','pair','original','change','room'),base))

def table(*rows, **options): return dict(kind='table',rows=rows,**options)
def foot(*lines): return dict(kind='footer',lines=lines)
def case(name, label, expected, *pages, **kw):
    return dict(name=name,label=label,expected=expected,pages=pages,**kw)

CASES=[
 case('01-footer-only','Последняя страница содержит только подпись','verified',table(A,B),foot(F),cells=2),
 case('02-footer-site','Подпись и стандартная строка сайта на отдельной странице','verified',table(A,B),foot(F,SITE),cells=2),
 case('03-footer-extra','Подпись и посторонняя строка вместо таблицы','unrecognized_table_layout',table(A,B),foot(F,'А-1-1 1 Физика')),
 case('04-footer-middle','Страница с подписью между страницами таблицы','unrecognized_table_layout',table(A),foot(F),table(B,footer=True)),
 case('05-truncated','Лист без завершающей подписи','missing_closing_footer',table(A,B)),
 case('06-shifted-grid','Вторая таблица смещена, полный заголовок повторён','verified',table(A),table(B,edges=SHIFT,footer=True),cells=2),
 case('07-shift-no-header','Смещение столбцов без повторного заголовка','inconsistent_page_columns',table(A),table(B,edges=SHIFT,header=False,footer=True)),
 case('08-shift-wrong-header','В смещённой таблице изменён смысл последнего столбца','inconsistent_page_columns',table(A),table(B,edges=SHIFT,head=(*HEAD[:4],'Примечание'),footer=True)),
 case('09-merged-group','Объединённая группа и пара с двумя подгруппами','verified',table(row(B,change='Математика 1 п/гр Смирнова Н.В.'),row(B,change='Математика 2 п/гр Смирнова Н.С.',room='101'),C,merge_group=True,merge_pair=True,footer=True),cells=2,identity='split'),
 case('10-clipped-text','Невидимый текст за границей отсечения ячейки','verified',table(A,B,clip=True,footer=True),cells=2),
 case('11-wrong-weekday','Дата не соответствует напечатанному дню недели','wrong_weekday',table(A,footer=True),weekday='Пятница'),
 case('12-wrong-academic-week','Неверная учебная неделя','wrong_academic_week',table(A,footer=True),week=1),
 case('13-wrong-pair','Отмена существующего занятия указана не на той паре','original_pair_mismatch',table(row(A,original='История 1 п/гр Петров А.А.',change='снят',room=''),B,footer=True)),
 case('14-duplicate','Одна и та же группа и пара указаны дважды','duplicate_or_detached_slot',table(A,A,B,row(A,pair='1'),footer=True),also=['addition_collides_with_base']),
 case('15-unknown-group','Группа отсутствует в эталоне','unknown_group',table(row(A,group='ТЕСТ-9-99'),B,footer=True)),
 case('16-extra-teacher','Новый преподаватель с полным именем','verified',table(row(A,change='Физика Фомина К.П.'),row(B,change='Математика Смирнофа Н.В.'),footer=True),cells=2,identity='extra'),
 case('17-ambiguous-teacher','Неоднозначные инициалы преподавателя','ambiguous_teacher',table(row(A,change='Физика Смирнова Н.К.'),row(B,change='Математика Смирновва Н.В.'),footer=True),also=['possible_teacher_typo']),
 case('18-subject-typos','Две опечатки в названии при подтверждённом контексте','verified',table(row(A,change='Техническое обслживание оборудованя Петров А.А.'),B,footer=True),cells=2,identity='technical'),
 case('19-subject-conflict','Схожие названия и неизвестная дисциплина','subject_content_conflict',table(row(A,change='Ремонт оборудование Петров А.А.'),row(B,change='Несуществующая дисциплина Смирнова Н.В.'),footer=True),also=['unknown_subject']),
 case('20-room-and-alias','Сокращение дисциплины и неоднозначное обозначение кабинета','verified',table(row(A,change='Физ. Петров А.А.',room='100/а'),row(B,change='Ин яз в проф деятельн Смирнова Н.В.'),footer=True),cells=2,identity='room'),
]

def wrap(s,width,font,size):
    lines=[]; line=''
    for w in s.split():
        trial=(line+' '+w).strip()
        if line and pdfmetrics.stringWidth(trial,font,size)>width:
            lines.append(line);line=w
        else:line=trial
    return lines+[line] if line else lines

def render(spec,path):
    font='TTGTStress'
    if font not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(font,'/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'))
    pdf=canvas.Canvas(str(path),pagesize=(595,842),invariant=1,pageCompression=1)
    pdf.setTitle('SYNTHETIC TTGT TEST - NOT OFFICIAL - '+spec['name'])
    pdf.setAuthor('TTGT synthetic QA')
    for index,page in enumerate(spec['pages'],1):
        if page['kind']=='footer':
            pdf.setFont(font,10)
            for i,line in enumerate(page['lines']):pdf.drawString(35,770-i*20,line)
            pdf.showPage();continue
        pdf.setFont(font,9);pdf.drawCentredString(297,820,'СИНТЕТИЧЕСКИЙ ТЕСТ — НЕ ДЛЯ ПУБЛИКАЦИИ — '+spec['name'])
        pdf.setFont(font,13);pdf.drawCentredString(297,795,f'Лист изменений в расписании {spec.get("week",2)} неделя')
        pdf.drawCentredString(297,775,'1 Декабря 2026 г. '+spec.get('weekday','Вторник'))
        edges=page.get('edges',BASE);top=750;h=36;size=8
        header=page.get('header',True);rows=list(page['rows']);grid=([page.get('head',HEAD)] if header else [])+rows
        start=int(header);merge=page.get('merge_group',False);pair_merge=page.get('merge_pair',False)
        pdf.setLineWidth(.7)
        for i in range(len(grid)+1):
            left=edges[3] if pair_merge and i==start+1 else edges[1] if merge and start<i<len(grid) else edges[0]
            pdf.line(left,top-i*h,edges[-1],top-i*h)
        for x in edges:pdf.line(x,top,x,top-len(grid)*h)
        pdf.setFont(font,size)
        for i,data in enumerate(grid):
            for j,value in enumerate(data):
                if merge and i>start and j==0:continue
                if pair_merge and i==start+1 and j in (1,2):continue
                lines=wrap(value,edges[j+1]-edges[j]-8,font,size)
                y=top-i*h-h/2+(len(lines)-1)*5-3
                if merge and i==start and j==0:y-=h*(len(rows)-1)/2
                if pair_merge and i==start and j in (1,2):y-=h/2
                for line in lines:
                    pdf.drawCentredString((edges[j]+edges[j+1])/2,y,line);y-=10
                if page.get('clip') and i==start and j==3:
                    pdf.saveState();p=pdf.beginPath();p.rect(edges[j]+1,top-(i+1)*h+1,edges[j+1]-edges[j]-2,h-2);pdf.clipPath(p,stroke=0,fill=0)
                    pdf.drawString(edges[j]+5,top-(i+1)*h-12,'ЛОЖНЫЙ ТЕКСТ ЗА ГРАНИЦЕЙ');pdf.restoreState()
        if page.get('footer'):
            pdf.setFont(font,9);pdf.drawRightString(565,top-len(grid)*h-20,F)
        pdf.showPage()
    pdf.save()

def generate(out):
    out.mkdir(parents=True,exist_ok=True)
    manifest=[]
    for spec in CASES:
        path=out/(spec['name']+'.pdf');render(spec,path)
        manifest.append({k:v for k,v in spec.items() if k!='pages'}|{'file':path.name,'pages':len(spec['pages']),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
    (out/'manifest.json').write_text(json.dumps({'synthetic':True,'publicationAllowed':False,'cases':manifest},ensure_ascii=False,indent=2)+'\n')
    return manifest

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('out',type=Path);a=p.parse_args();generate(a.out)
