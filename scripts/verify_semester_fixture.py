"""Explicit offline PDF regression or independent comparison with the public Android APK."""
import argparse
import hashlib
import json
import re
import zipfile
from pathlib import Path

from scripts.semester_pdf import extract_bundle, require
from scripts.resolve import base_version, data_bytes, digest

CASES = json.loads(Path(__file__).resolve().parents[1].joinpath('tests/fixtures/semester_cases.json').read_text())
APK_SHA = 'eb657466070f619baae43c59d07740dd1ba78d6fcb16ad1118ed7849727a5cc2'
APK_SIZE = 57378431
BASE_VERSION = 'sha256:4a28f4930a09bb4be70f459f65668a2560205336c73fa9247bd58ce28b399d5e'


def normalize_teacher(value):
    return re.sub(r'\.\s+','.', ' '.join(value.split())).rstrip('.')+'.'


def semantic_row(cell):
    return [cell['group'],cell['week'],cell['weekday'],cell['pair'],
            [[l['subject'],l['teacher'],l['room']] for l in cell['lessons']]]


def verify_pdfs(paths):
    result=extract_bundle(paths)
    require(result['reviewCount']==0,'unresolved PDF cells')
    require((result['academicYear'],result['semester'])==('2026-2027',1),'wrong fixture period')
    for doc,case in zip(result['courses'],CASES,strict=True):
        cells=doc['cells']
        actual=dict(course=doc['course'],sourceSha256=doc['sourceSha256'],groups=len(doc['groups']),
                    cells=len(cells),nonempty=sum(bool(c['lessons']) for c in cells),
                    lessons=sum(len(c['lessons']) for c in cells),
                    rawSha256=digest(data_bytes(sorted([c['group'],c['week'],c['weekday'],c['pair'],c['raw']] for c in cells))),
                    semanticSha256=digest(data_bytes(sorted(map(semantic_row,cells)))))
        require(actual==case,f'PDF regression in course {doc["course"]}: {actual}')
        print(f'PDF course {doc["course"]}: {actual["cells"]} exact text and lesson positions')
    return result


def verify_apk(path):
    require(path.stat().st_size==APK_SIZE and digest(path.read_bytes())==APK_SHA,'unexpected APK')
    with zipfile.ZipFile(path) as archive:
        seed=json.loads(archive.read('assets/flutter_assets/assets/schedule_seed.json'))
    require(seed['formatVersion']==1 and base_version(seed)==BASE_VERSION,'incompatible Android base')
    groups={e['id']:e for e in seed['groups']}
    teachers={e['id']:e['name'] for e in seed['teachers']}
    subjects={e['id']:e['name'] for e in seed['subjects']}
    rooms={e['id']:e['name'] for e in seed['rooms']}
    terms=[t['id'] for t in seed['semesters'] if t['from']<='2026-12-08'<=t['through']]
    require(len(terms)==1,'ambiguous fixture semester')
    rows={i:[] for i in range(1,5)}
    for cell in seed['baseSlots']:
        if cell['semesterId']!=terms[0] or cell['weekday']>5 or not cell['slot'].startswith('pair:'):
            continue
        group=groups[cell['groupId']]
        lessons=[]
        for lesson in cell['lessons']:
            require(lesson.get('subgroup') is None,'unexpected subgroup number in seed')
            require(len(lesson['teacherIds'])==1 and len(lesson['roomIds'])==1,'nonparallel seed assignment')
            lessons.append([' '.join(subjects[lesson['subjectId']].split()),
                            normalize_teacher(teachers[lesson['teacherIds'][0]]),
                            re.sub(r'\s+','',rooms[lesson['roomIds'][0]])])
        rows[group['course']].append([group['name'],cell['week'],cell['weekday'],int(cell['slot'][5:]),lessons])
    for case in CASES:
        course=case['course'];current=rows[course]
        require(len(current)==case['cells'],'wrong seed cell count')
        require(len({tuple(c[:4]) for c in current})==len(current),'duplicate seed cells')
        require(len({c[0] for c in current})==case['groups'],'wrong seed group count')
        actual=digest(data_bytes(sorted(current)))
        require(actual==case['semanticSha256'],f'Android semantic hash differs in course {course}: {actual}')
        print(f'Android course {course}: {len(current)} exact normalized lesson positions')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--pdfs',nargs=4,type=Path)
    mode.add_argument('--apk',type=Path)
    args=parser.parse_args()
    if args.pdfs:verify_pdfs(args.pdfs)
    else:verify_apk(args.apk)


if __name__=='__main__':
    main()
