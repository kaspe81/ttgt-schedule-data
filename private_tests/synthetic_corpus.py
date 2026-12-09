"""Reproduce the 20 synthetic sheets from the ten immutable original PDFs."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import random
import re
from collections import Counter

import pdfplumber
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

SEED = 20261209
SOURCES = {
    '2024-02-03':'c54bba7625a0a4663931ee97c496d7ac8ccc29cd7433ef583bb8bfbcaad2cb56',
    '2025-01-20':'1499598490777fa4564adf7b71aa922974a8d4de99b227c819f51f249b42f45d',
    '2025-02-19':'eddcc1dbaf1314b0ecaa56a9f0443f425a15ce989d65dff4941809c37978e280',
    '2025-02-24':'ae67362bf5d348e4e48116393f77c8b9fdf6c2b116054c94959bb2203400d035',
    '2025-03-03':'4d4f858d05fffa947b2437af7d81397cdb3c887ae0d44107bd5ddc74e7c7078d',
    '2025-10-27':'7276eea62c01c4ecde5f1afecdf627d35dd070b811991b57e2b8ddffb85b4c2e',
    '2026-12-01':'214857f1c896036369b61858b278cd0fb6c4b4fdd2f9029020e51f7693109504',
    '2026-12-07':'de5d144bbaa90c4215dd3ef20161ac4d730ff47f109191127292ea0d5ed14455',
    '2026-12-08':'09ca9470db814ffe86fd43a08b9433da2cc91a9381345550cbfe105b20ace0e9',
    '2026-12-09':'93a9e92392da206d6de9d6d68cea372237c42b454addd35f9a453a4dc5a07c95',
}
GROUP = re.compile(r'[А-ЯЁA-Z]{1,6}-\d{1,2}-\d{1,3}')
FIELDS = ('group','pair','original','change','room','continuation')
D7,D8,D9 = '2026-12-07','2026-12-08','2026-12-09'

def digest(data): return hashlib.sha256(data).hexdigest()
def tidy(value): return ' '.join((value or '').split())
def key(row): return row['group'], row['pair']

def source_rows(path, day):
    blocks=[]; group=None; pair=None
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            for table in page.extract_tables():
                for cells in table:
                    if len(cells)!=5: continue
                    g,p,o,c,r=cells
                    if g and GROUP.fullmatch(tidy(g)): group=tidy(g)
                    elif g: continue
                    if p is not None and not re.fullmatch(r'\d{1,2}',tidy(p)): continue
                    if not group or not tidy(c): continue
                    if p is not None:
                        pair=tidy(p)
                        blocks.append([])
                    elif not blocks or key(blocks[-1][0])!=(group,pair): continue
                    original=tidy(o) if o is not None else (blocks[-1][0]['original'] if blocks[-1] else '')
                    row=dict(group=group,pair=pair,original=original,change=tidy(c),room=tidy(r),
                             continuation=bool(blocks[-1]),sourceDate=day,
                             sourceRow=sum(map(len,blocks))+1)
                    blocks[-1].append(row)
    if not blocks: raise ValueError('empty source archive: '+day)
    return blocks

def load_sources(archive):
    index={digest(p.read_bytes()):p for p in archive.rglob('*.pdf')}
    return {day:source_rows(index[sha],day) for day,sha in SOURCES.items()}

def case(name,day,blocks,mode='diagnostic',**kw):
    return dict(name=name,date=day,week=1,mode=mode,blocks=copy.deepcopy(blocks),**kw)

def make_cases(sources):
    rng=random.Random(SEED); cases=[]
    for i in range(1,9):
        blocks=[]; seen=set(); dates=list(sources); rng.shuffle(dates)
        for day in dates:
            pool=[b for b in sources[day] if key(b[0]) not in seen]
            rng.shuffle(pool)
            if not pool: raise ValueError('source not represented: '+day)
            for block in pool[:(3 if i<=4 else 5)]:
                k=key(block[0])
                if k not in seen: blocks.append(copy.deepcopy(block));seen.add(k)
        rng.shuffle(blocks)
        changed=[]
        if i>=3:
            for block in blocks:
                for row in block:
                    old=row['change']
                    if 'Математика' in old and len(changed)<2:
                        row['change']=old.replace('Математика','Математка',1)
                    elif 'Физика' in old and len(changed)<2:
                        row['change']=old.replace('Физика','Физка',1)
                    if row['change']!=old: changed.append(dict(rowSource=row['sourceRow'],sourceDate=row['sourceDate'],before=old,after=row['change']))
        if i>=5:
            for block in blocks:
                row=block[0]
                if re.fullmatch(r'\d{3}',row['room']):
                    old=row['room'];row['room']='9999' if i%2 else old+'а'
                    changed.append(dict(rowSource=row['sourceRow'],sourceDate=row['sourceDate'],field='room',before=old,after=row['room']));break
        if i>=7:
            for block in blocks:
                row=block[0];old=row['change']
                if re.search(r'[А-ЯЁ]\.[А-ЯЁ]\.',old):
                    row['change']=re.sub(r'([А-ЯЁ])\.([А-ЯЁ])\.',r'\1. \2',old,count=1)
                    changed.append(dict(rowSource=row['sourceRow'],sourceDate=row['sourceDate'],field='change',before=old,after=row['change']));break
        cases.append(case(f'{i:02d}-mixed',D8 if i%2 else D9,blocks,mutations=changed,
                          forceTwoPages=i>=5,mergeGroups=i%2==0))
    def byrow(day,n):
        return next(b for b in sources[day] if b[0]['sourceRow']==n)
    def selected(day,nums): return [copy.deepcopy(byrow(day,n)) for n in nums]
    def swapped(name,day,nums,other,swaps,**kw):
        blocks=selected(day,nums)
        for block in blocks:
            n=block[0]['sourceRow']
            if n not in swaps: continue
            donor=byrow(other,swaps[n]); assert len(block)==len(donor)==1
            row=block[0]; d=donor[0]
            row['change'],row['room']=d['change'],d['room']
            row['donor']=dict(date=other,group=d['group'],pair=d['pair'],sourceRow=d['sourceRow'])
        return case(name,day,blocks,'verified',**kw)
    n8=[1,2,3,5,6,7,8,9,13,14,17,19,20,21,24,25,26,27,31,33,36,37,38,39]
    n9=[2,3,4,5,6,7,8,9,10,11,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31,33,34,35,36,37,38,39,40,41,42,43]
    n7=[3,4,5,6,7,8,9,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31,32,33,34,35,36,37,38,40,41,42,43]
    cases += [swapped('09-clean-8-from-9',D8,n8,D9,{1:2,3:3,8:10},mergeGroups=True),
              swapped('10-clean-9-from-8',D9,n9,D8,{2:1,3:7,10:14},forceTwoPages=True),
              swapped('11-clean-7-from-8',D7,n7,D8,{3:1,7:7,12:14},forceTwoPages=True,mergeGroups=True),
              swapped('12-clean-8-from-9',D8,[b[0]['sourceRow'] for b in sources[D8]],D9,{1:2,3:3,8:10},forceTwoPages=True)]
    for i,base in enumerate(cases[8:11],13):
        c=copy.deepcopy(base);c.update(name=f'{i:02d}-typos',mode='typos',mutations=[])
        replacements=[('Математика','Математка'),('Физика','Физка'),('История','Истoрия'),
                      ('Техническая эксплуатация','Техничская эксплутация'),
                      ('Основы бережливого производства','Основы бережливго произвдства')]
        for before,after in replacements:
            for block in c['blocks']:
                row=block[0]
                if len(block)==1 and not row.get('mutated') and before in row['change']:
                    old=row['change'];row['change']=old.replace(before,after,1);row['mutated']=True
                    c['mutations'].append(dict(sourceRow=row['sourceRow'],before=old,after=row['change']));break
        assert c['mutations']
        cases.append(c)
    base=copy.deepcopy(cases[8]['blocks'])
    cases.append(case('16-wrong-weekday',D8,base,'invalid',wrongWeekday=True,expectedError='wrong_weekday'))
    cases.append(case('17-wrong-academic-week',D8,base,'reject',expectedIssues=['wrong_academic_week']))
    cases[-1]['week']=2
    duplicate=copy.deepcopy(base);duplicate.insert(2,copy.deepcopy(duplicate[0]))
    cases.append(case('18-duplicate-slot',D8,duplicate,'reject',expectedIssues=['duplicate_or_detached_slot']))
    unknown=copy.deepcopy(base);unknown[0][0]['group']='ТЕСТ-9-99'
    cases.append(case('19-unknown-group',D8,unknown,'reject',expectedIssues=['unknown_group']))
    bad=selected(D9,[2,3,4,7,9,10,18,20,21,24,25,28,29,32,35,38,39,42])
    bad[0][0]['change']='Несуществующая дисциплина Биркина Н.И.'
    cases.append(case('20-wrong-pair-and-title',D9,bad,'reject',expectedIssues=['original_pair_mismatch','unknown_subject']))
    assert len(cases)==20
    return cases

def wrapped(text,font,size,width):
    lines=[];line=''
    for word in text.split():
        trial=(line+' '+word).strip()
        if pdfmetrics.stringWidth(trial,font,size)<=width: line=trial
        else:
            if line: lines.append(line)
            if pdfmetrics.stringWidth(word,font,size)>width: raise ValueError('unbreakable cell word')
            line=word
    if line: lines.append(line)
    return lines

def render(c,path):
    font='TTGTTest';font_path='/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
    if font not in pdfmetrics.getRegisteredFontNames(): pdfmetrics.registerFont(TTFont(font,font_path))
    size=8.1;leading=10; shift=int(c['name'][:2])%5*2; x=[22,86+shift,115+shift,323-shift,530,573]; headers=['Группа','Пара','Предмет по расписанию','Изменения','Ауд.']
    def layout(block):
        rows=[]
        for row in block:
            cells=[wrapped(str(row[field]),font,size,x[j+1]-x[j]-8) for j,field in enumerate(FIELDS[:5])]
            rows.append((row,cells,max(18,max(map(len,cells))*leading+8)))
        return rows
    layouts=[layout(b) for b in c['blocks']]
    total=sum(h for b in layouts for _,_,h in b);cap=700
    if total>2*cap: raise ValueError(f'{c["name"]}: too many rows for two pages')
    cut=len(layouts)
    if total>cap or c.get('forceTwoPages'):
        running=0;best=None
        for j,b in enumerate(layouts[:-1],1):
            running+=sum(h for _,_,h in b)
            if running<=cap and total-running<=cap:
                if best is None or abs(total-2*running)<best[0]: best=(abs(total-2*running),j)
        if best is None: raise ValueError('cannot paginate')
        cut=best[1]
    pages=[layouts[:cut]]+([layouts[cut:]] if cut<len(layouts) else [])
    pdf=canvas.Canvas(str(path),pagesize=(595.28,841.89),invariant=1,pageCompression=1)
    pdf.setTitle('SYNTHETIC TTGT TEST - '+c['name']);pdf.setAuthor('TTGT parser test corpus - NOT OFFICIAL')
    date=int(c['date'][-2:]);weekday={7:'Понедельник',8:'Вторник',9:'Среда'}[date]
    if c.get('wrongWeekday'): weekday='Пятница'
    flat=[]
    def celltext(lines,j,top,height):
        pdf.setFont(font,size)
        y=top-(height-(len(lines)-1)*leading)/2-2.5
        for line in lines:
            pdf.drawCentredString((x[j]+x[j+1])/2,y,line);y-=leading
    for pno,blocks in enumerate(pages,1):
        pdf.setFont(font,10);pdf.drawCentredString(297.64,820,'СИНТЕТИЧЕСКИЙ ТЕСТ — НЕ ДЛЯ ПУБЛИКАЦИИ — '+c['name']+' / '+str(pno))
        pdf.setFont(font,15);pdf.drawCentredString(297.64,795,f'Лист изменений в расписании {c["week"]} неделя')
        pdf.drawCentredString(297.64,775,f'{date} Декабря 2026 г. {weekday}')
        top=758; header_h=20;pdf.setLineWidth(.65)
        for j,label in enumerate(headers):celltext([label],j,top,header_h)
        y=top-header_h;pdf.line(x[0],top,x[-1],top);pdf.line(x[0],y,x[-1],y)
        for bi,block in enumerate(blocks):
            block_h=sum(h for _,_,h in block);block_top=y
            g=block[0][0]['group'];merge=c.get('mergeGroups',False)
            before=merge and bi>0 and blocks[bi-1][0][0]['group']==g
            after=merge and bi+1<len(blocks) and blocks[bi+1][0][0]['group']==g
            if not before:
                group_h=block_h
                if merge:
                    for following in blocks[bi+1:]:
                        if following[0][0]['group']!=g:break
                        group_h+=sum(h for _,_,h in following)
                celltext(block[0][1][0],0,block_top,group_h)
            for idx,(row,cells,h) in enumerate(block):
                if idx==0:
                    for j in (1,2):celltext(cells[j],j,block_top,block_h)
                for j in (3,4):celltext(cells[j],j,y,h)
                y-=h
                start=x[1 if after else 0] if idx==len(block)-1 else x[3]
                pdf.line(start,y,x[-1],y)
                flat.append(dict(**row,page=pno,row=len(flat)+1))
        for xx in x:pdf.line(xx,top,xx,y)
        if pno==len(pages):
            pdf.setFont(font,9);pdf.drawRightString(570,y-16,'Диспетчер Т.С.Тестов')
        pdf.showPage()
    pdf.save()
    return flat,len(pages)

def generate(archive,out):
    sources=load_sources(archive);out.mkdir(parents=True,exist_ok=True)
    if any(out.iterdir()):raise ValueError('output directory must be empty')
    manifest=[]
    for c in make_cases(sources):
        path=out/(c['name']+'.pdf');rows,pages=render(c,path)
        manifest.append({**{k:v for k,v in c.items() if k!='blocks'},'file':path.name,
                         'sha256':digest(path.read_bytes()),'pages':pages,'rows':rows})
    result=dict(formatVersion=1,seed=SEED,synthetic=True,publicationAllowed=False,
                sourceHashes=SOURCES,cases=manifest)
    (out/'manifest.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--archive',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();m=generate(a.archive,a.out);print(json.dumps({'documents':len(m['cases']),'pages':sum(c['pages'] for c in m['cases']),'rows':sum(len(c['rows']) for c in m['cases']),'modes':dict(Counter(c['mode'] for c in m['cases']))},ensure_ascii=False))
if __name__=='__main__':main()
