"""Read the independent 61-row transcript of the exact owner-supplied PDF.

No source fetch, no production state, no manual approvals. Require previous
56 cells to be unchanged and verify all five new cells against actual IDs.
This is a semantic replay, not an end-to-end replay of the original PDF bytes.
"""
import argparse
from datetime import date
import hashlib
import json
from pathlib import Path
from scripts.pdf_table import Document
from scripts.resolve import Reference, resolve

PDF_SHA='518cc5371872d26c9cd138f9a68076e5064607a0f8309d809dd195b1d51f35ea'
TRANSCRIPT_BLOB='c10c5d547dbd6209df536f38fdd83ebb5324dee5'
OLD_ISSUES={31:'unknown_subject',41:'original_not_uniquely_identified',
    54:'original_not_uniquely_identified',56:'unknown_subject',57:'original_not_uniquely_identified'}

def check(condition,label):
    if not condition:raise AssertionError(label)

def replay(value,doc):
    old=Reference(value,subject_mode='guarded')
    new=Reference(value,subject_mode='keyword')
    a,old_issues,_=resolve(old,doc)
    b,new_issues,_=resolve(new,doc)
    print('DEC10_REPLAY '+json.dumps(dict(old=len(a),new=len(b),
          oldIssues=[(x.get('row'),x['code']) for x in old_issues],
          newIssues=[(x.get('row'),x['code']) for x in new_issues],
          decisions=dict(new.subject_decisions)),sort_keys=True),flush=True)
    check(len(a)==56 and {x['row']:x['code'] for x in old_issues}==OLD_ISSUES,'baseline_differs_from_live_3.1.0')
    before={(x['groupId'],x['slot']):x['lessons'] for x in a}
    after={(x['groupId'],x['slot']):x['lessons'] for x in b}
    check(all(after.get(k)==v for k,v in before.items()),'previously_resolved_cells_changed')
    check(len(b)==61 and not new_issues,'new_sheet_not_fully_resolved')
    base,_=new.base_on(doc)
    def key(n):
        r=doc.rows[n-1]
        return new.catalog['group'][r['group']], 'pair:'+r['pair']
    def teacher(name):return new.catalog['teacher'][name]
    def subject(name):return new.catalog['subject'][name]
    def room(label):return new.catalog['room'][label]
    def added(n,identity,person,location):
        lessons=after[key(n)]
        check(len(lessons)==1,'unexpected_lesson_count_'+str(n))
        check(lessons[0]['subjectId']==identity and lessons[0]['teacherIds']==[teacher(person)]
              and lessons[0]['roomIds']==[room(location)],'wrong_identity_'+str(n))
    def original(n,person):
        candidates=[l for l in base[key(n)] if teacher(person) in l['teacherIds']]
        check(len(candidates)==1,'ambiguous_original_reference_'+str(n))
        return candidates[0]
    def cancelled(n,other,person):
        prior=original(n,person)
        check(prior['subjectId']==after[key(other)][0]['subjectId'],'cross_row_subject_mismatch_'+str(n))
        check(after[key(n)]==[l for l in base[key(n)] if l['id']!=prior['id']],'wrong_cancellation_'+str(n))
    added(31,subject('Обеспечение грузовых перевозок (по видам транспорта)'),'Тюльпинова Ю.С.','232')
    cancelled(41,42,'Березкина Т.А.')
    cancelled(54,50,'Сафронова О.В.')
    added(56,original(57,'Березкина Т.А.')['subjectId'],'Березкина Т.А.','102')
    added(57,subject('Экономика отрасли'),'Кочеткова Т.Г.','103')
    print('DEC10_VERIFIED '+json.dumps(dict(unchanged=56,new=5,rows=61,publication=False)),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--fixtures',type=Path,required=True)
    p.add_argument('--reference',type=Path,required=True)
    args=p.parse_args()
    raw=(args.fixtures/'official/2026-12-10-transcript.json').read_bytes()
    check(hashlib.sha1(f'blob {len(raw)}\0'.encode()+raw).hexdigest()==TRANSCRIPT_BLOB,'transcript_checksum')
    data=json.loads(raw)
    check(data['sourceSha256']==PDF_SHA and len(data['rows'])==61,'source_mismatch')
    check([x['row'] for x in data['rows']]==list(range(1,62)),'row_sequence')
    doc=Document(date.fromisoformat(data['date']),data['week'],data['rows'])
    replay(json.loads(args.reference.read_bytes()),doc)

if __name__=='__main__':main()
