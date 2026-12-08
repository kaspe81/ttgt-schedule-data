"""Conservative TTGT semester extraction. No publication or date guessing."""
import argparse
import hashlib
import json
import re
from pathlib import Path

import pdfplumber

TITLE = re.compile(r'Расписание\s+учебных\s+занятий\s+([1-4])\s+курса\s+на\s+([12])\s+семестр\s+(\d{4})\s*[-–—]\s*(\d{4})\s+учебного\s+года', re.I)
GROUP = re.compile(r'[А-ЯЁ]{1,4}-([1-4])-\d+')
COLORS = {1:(.886,.937,.855),2:(.988,.894,.839)}
DAYS = ('ПОНЕДЕЛЬНИК','ВТОРНИК','СРЕДА','ЧЕТВЕРГ','ПЯТНИЦА')
TEACHER = r'[А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)*\s+[А-ЯЁ]\.\s*[А-ЯЁ]\.?'
ROOM = r'\d{2,4}\s*[а-яёА-ЯЁ]?(?:\s*/\s*\d+)?'
ASSIGNMENT = re.compile(r'('+TEACHER+r')\s+('+ROOM+r')(?=\s|$)')


class SemesterPDFError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise SemesterPDFError(message)


def close(a,b,tol=1.5):
    return abs(a-b)<=tol


def text_in(page, box):
    x0,y0,x1,y1=box
    # Keep characters by centre, not by bbox overlap across adjacent cells.
    return (page.filter(lambda o: o['object_type']=='char' and x0 <= (o['x0']+o['x1'])/2 < x1 and y0 <= (o['top']+o['bottom'])/2 < y1).extract_text(x_tolerance=1,y_tolerance=1) or '').strip()


def color_at(page,box):
    x0,y0,x1,y1=box
    # Classify vector fills over several interior points, not a single pixel.
    points=[(x0+(x1-x0)*a,y0+(y1-y0)*b) for a,b in ((.5,.5),(.25,.25),(.75,.25),(.25,.75),(.75,.75))]
    colors=[fill_at(page,x,y,box) for x,y in points]
    require(len(set(colors))==1,f'mixed fill inside cell {box}')
    return colors[0]


def fill_at(page,x,y,box):
    hits=[]
    for r in page.rects:
        if r['x0']+.2<x<r['x1']-.2 and r['top']+.2<y<r['bottom']-.2 and r.get('fill'):
            if r['width']<2 or r['height']<2:continue
            if r['height']<=3.5 and r['width']>2*(box[2]-box[0]):continue
            c=r.get('non_stroking_color')
            if c==1 or c==(1,1,1):hits.append(0);continue
            if isinstance(c,(list,tuple)) and len(c)==3:
                match=[w for w,rgb in COLORS.items() if max(abs(a-b) for a,b in zip(c,rgb))<.025]
                require(len(match)==1,f'unsupported fill {c} at {box}')
                hits.append(match[0])
            else:require(False,f'unsupported fill {c} at {box}')
    require(len(set(hits))<=1,f'overlapping fills at {box}')
    return hits[-1] if hits else 0


def page_table(page):
    tables=page.find_tables()
    require(bool(tables),'no table')
    return max(tables,key=lambda t:len(t.cells))


def pair_rows(page,table,number_x0,number_x1,start_y):
    x=(number_x0+number_x1)/2
    numbers=[w for w in page.crop((number_x0,start_y,number_x1,table.bbox[3])).extract_words(x_tolerance=1,y_tolerance=1) if w['text'] in '12345' and len(w['text'])==1]
    # The PDF represents rules as thin filled rectangles; collapse paired edges.
    ys=sorted(e['top'] for e in page.edges if e['orientation']=='h' and e['x0']<x<e['x1'] and e['x1']-e['x0']>3 and start_y-3<=e['top']<=table.bbox[3]+3)
    clusters=[]
    for y in ys:
        if clusters and y-clusters[-1][-1]<=2:clusters[-1].append(y)
        else:clusters.append([y])
    bounds=[sum(c)/len(c) for c in clusters]
    bounds += [start_y,table.bbox[3]]
    bounds=sorted(bounds)
    rows=[]
    for w in numbers:
        mid=(w['top']+w['bottom'])/2
        top=max(y for y in bounds if y<mid);bottom=min(y for y in bounds if y>mid)
        corners=sorted({c[1] for c in table.cells}|{c[3] for c in table.cells})
        top=min(corners,key=lambda y:abs(y-top));bottom=min(corners,key=lambda y:abs(y-bottom))
        require(bottom>top,'zero pair height')
        rows.append((int(w['text']),top,bottom))
    return rows


def split_lesson(raw):
    if not raw.strip():return []
    hits=list(ASSIGNMENT.finditer(raw))
    require(bool(hits),'no teacher/room assignment')
    subject=' '.join(raw[:hits[0].start()].split())
    require(bool(subject),'missing subject')
    require(not re.search(r'\b\d+\s*(?:п\s*/\s*гр|подгрупп)',subject,re.I),'explicit subgroup needs review')
    end=hits[0].start();lessons=[]
    for hit in hits:
        require(not raw[end:hit.start()].strip(),'unparsed text between assignments')
        name=' '.join(hit[1].split());name=re.sub(r'\.\s+','.',name)
        if not name.endswith('.'):name+='.'
        room=re.sub(r'\s+','',hit[2])
        lessons.append(dict(subject=subject,teacher=name,room=room,subgroup=None))
        end=hit.end()
    require(not raw[end:].strip(),'unparsed text after assignment')
    return lessons


def extract(path):
    path=Path(path);out=[];issues=[]
    with pdfplumber.open(path) as pdf:
        require(bool(pdf.pages),'empty PDF')
        first=pdf.pages[0];title=TITLE.search(first.extract_text() or '')
        require(title,'missing semester header')
        course,semester,year,endyear=map(int,title.groups());require(endyear==year+1,'invalid academic year')
        groups=[];prev_columns=None;counter=0;class_count=0
        for number,page in enumerate(pdf.pages,1):
            table=page_table(page)
            head=table.rows[0].cells
            if number==1:
                require(len(head)>2 and all(head),'invalid header')
                for box in head[2:]:
                    matches=GROUP.findall(text_in(page,box));names=[m.group(0) for m in GROUP.finditer(text_in(page,box))]
                    require(len(names)==1 and matches==[str(course)],f'invalid group header {box}')
                    groups.append(names[0])
                require(len(set(groups))==len(groups),'duplicate group')
                columns=[(c[0],c[2]) for c in head];start=head[0][3]
            else:
                xs=sorted({c[0] for c in table.cells}|{c[2] for c in table.cells})
                prev_x=[c[0] for c in prev_columns]+[prev_columns[-1][1]]
                require(len(xs)==len(prev_x) and all(close(a,b) for a,b in zip(xs,prev_x)),'continuation columns changed')
                columns=list(zip(xs,xs[1:]));start=table.bbox[1]
            prev_columns=columns
            rows=pair_rows(page,table,*columns[1],start)
            # Rotated weekday labels are independent evidence of day ordering.
            require(len(rows)%5==0,'weekday split across pages')
            for k in range(0,len(rows),5):
                top,bottom=rows[k][1],rows[k+4][2]
                left,right=columns[0]
                chars=[c for c in page.chars if left<(c['x0']+c['x1'])/2<right and top<(c['top']+c['bottom'])/2<bottom]
                label=''.join(c['text'] for c in sorted(chars,key=lambda c:-c['top'])).replace(' ','').upper()
                require(counter//5+k//5<len(DAYS) and label==DAYS[counter//5+k//5],f'invalid weekday label {label!r}')
            for pair,top,bottom in rows:
                require(pair==counter%5+1,f'unexpected pair {pair} at page {number}')
                day=counter//5+1;counter+=1
                require(day<=5,'too many weekdays')
                for group,(left,right) in zip(groups,columns[2:]):
                    cells=sorted([c for c in table.cells if close(c[0],left) and close(c[2],right) and c[1]>=top-1.5 and c[3]<=bottom+1.5],key=lambda c:c[1])
                    require(len(cells) in (1,2) and close(cells[0][1],top) and close(cells[-1][3],bottom),f'bad cell coverage {group} day {day} pair {pair}: {cells}, {top,bottom}')
                    if len(cells)==2:require(close(cells[0][3],cells[1][1]),'gap in split cell')
                    colors=[color_at(page,c) for c in cells]
                    require(colors==[0] or colors==[1,2],f'bad week colors {group} {day} {pair} {colors}')
                    for c,color in zip(cells,colors):
                        raw=text_in(page,c)
                        try:lessons=split_lesson(raw)
                        except SemesterPDFError as exc:
                            lessons=None
                            issues.append(dict(group=group,weekday=day,pair=pair,page=number,color=color,reason=str(exc),raw=raw))
                        for week in ([1,2] if color==0 else [color]):
                            out.append(dict(group=group,week=week,weekday=day,pair=pair,raw=raw,page=number,color=color,lessons=lessons))
            for c in table.cells:
                if close(c[0],columns[1][0]) and close(c[2],columns[-1][1]):
                    label=text_in(page,c)
                    if 'КЛАССНЫЙ ЧАС' in label.upper():
                        require(number==1 and len(rows)>=8 and close(c[1],rows[7][2]) and close(c[3],rows[8][1]),'unexpected class hour position')
                        class_count+=1
        require(counter==25,'expected exactly 25 weekday pairs')
        require(class_count==1,'expected one common class hour')
    return dict(formatVersion=1,course=course,semester=semester,academicYear=f'{year}-{endyear}',sourceSha256=hashlib.sha256(path.read_bytes()).hexdigest(),groups=groups,commonClassHour={'weekday':2,'afterPair':3},cells=out,review=issues)


def extract_bundle(paths):
    """Require a coherent four-course set. Return candidate data, not a seed."""
    docs=sorted((extract(path) for path in paths),key=lambda d:d['course'])
    require([d['course'] for d in docs]==[1,2,3,4],'incomplete or duplicate courses')
    require(len({(d['academicYear'],d['semester']) for d in docs})==1,'mixed academic periods')
    groups=[g for d in docs for g in d['groups']]
    require(len(set(groups))==len(groups),'duplicate group across courses')
    return dict(formatVersion=1,semester=docs[0]['semester'],academicYear=docs[0]['academicYear'],
                groups=groups,courses=docs,reviewCount=sum(len(d['review']) for d in docs),
                publicationReady=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pdf',type=Path,nargs='+')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    result=extract(args.pdf[0]) if len(args.pdf)==1 else extract_bundle(args.pdf)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    if result.get('reviewCount',len(result.get('review',[]))):
        raise SystemExit(2)


if __name__=='__main__':
    main()
