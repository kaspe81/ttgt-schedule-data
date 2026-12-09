"""Run the current parser on the reproducible synthetic PDFs. Offline only."""
import argparse
from collections import Counter
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

from scripts import update
from scripts.download import Response
from scripts.pdf_table import parse_pdf
from scripts.resolve import Reference, resolve
from scripts.real_fixtures import HISTORICAL_REFERENCE, PUBLISHED, required_file, sha
from private_tests.synthetic_corpus import generate, FIELDS, tidy

EXPECTED_MANIFEST='560df0af40ac7c4a58bb50a879ee88ba14b183327682cc47ea5bf6cb38e21d68'
PDF_HASHES={
'01-mixed':'e65d6c63d117a01a71bdb092dc6ee9ce31ba090d4c59b37015cc2aba198089c9',
'02-mixed':'684d69df0661980d36d19489f4deedbbc1786e8a5e53a74327bd206368ccc96b',
'03-mixed':'c6611c23e55aa42f7a582b812a17bf80331e10cbb2632a636276521d98d7e9a5',
'04-mixed':'9fcc5fd7da45e123f506c3e27c888846c53a8148d6001fcb59ec6d36a15e57e3',
'05-mixed':'73de7f9524e4f8ece2d197bd27d7b5d821755b5808204c1e6a8b1a42582d1b1a',
'06-mixed':'061fcceea1422c8257b13e8958106aa1dd5a9922667bac91dcbe43d3a94467c3',
'07-mixed':'95c5c319fabfd1dfcaea9f9127ac24cd7e8a369f01dee9861c8a3c706e20e2de',
'08-mixed':'cb5e419448a3dd55e499970919cef3f15f3cf6912a12c0eb8b23cf43c16b7bc7',
'09-clean-8-from-9':'0f40468186fd7886813c5dd02f9f13c8e6a2b509f8bcfcd1cda123d2b1bb5adf',
'10-clean-9-from-8':'0670f01c70e01e29ac4c45eaa1b6f64984ea9f383d60510ab1e403354a66813e',
'11-clean-7-from-8':'39dc921ba5bf79421d7873328dadf22ad5ccd90c7ec277cda194ba7cbb729ccb',
'12-clean-8-from-9':'09a389951ae8f214709dc25d14bf56a0c86bfc9e5ffa72e09279c1ab70e63557',
'13-typos':'2d5f00043458d22e787a08a943cee3ccb4369d9375b1ff1cb4116ffa2fa298b1',
'14-typos':'f3ba281d262aca06ae6a9011ff5cde5669e8d5e53bc0cf13ca0de1079b431f7b',
'15-typos':'b04fd83c10b177b0ab4c96ea23247342dc51acd4e5753e2a3cb73bd984cebe59',
'16-wrong-weekday':'6fa5e8d8d6fab418ddf7282205f6d81e3cf87d577fc50c691661ee32d3282fd1',
'17-wrong-academic-week':'b3aad2a409e280e4b25b931a57cf4f60920e2ac8e3ed1e00b283f244339663a6',
'18-duplicate-slot':'55fbc0b7cdc4fb9196ca4600d2b586cdc9132e08f10a34ec02aa142df587102f',
'19-unknown-group':'57a15c3b98c5c46d4c845d976de7a5dba8027a7a3013eb944887d15b26b462eb',
'20-wrong-pair-and-title':'a478c91c7a5eafd26a6376bd1f70c7243011b59a358b34a2b87d22f2af3f8ee7',
}

def canonical_hash(obj):
    return hashlib.sha256(json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def semantics(lessons):
    return [{k:v for k,v in item.items() if k!='id'} for item in lessons]

def key_for(ref,row):
    return (ref.catalog['group'][row['group']],'pair:'+str(row['pair']))

def goldens(fixtures):
    result={}
    for day,expected in PUBLISHED.items():
        p=required_file(fixtures/'official'/f'2026-12-{day}-published.json','frozen published JSON')
        if sha(p)!=expected:raise ValueError('frozen published JSON changed')
        obj=json.loads(p.read_bytes())
        result[obj['date']]={(o['groupId'],o['slot']):semantics(o['lessons']) for o in obj['overrides']}
    return result

def expected_cells(c,ref,golden):
    result={}
    for row in c['rows']:
        if row['continuation']:continue
        origin=row.get('donor',row)
        day=origin.get('date',row['sourceDate'])
        result[key_for(ref,row)]=golden[day][key_for(ref,origin)]
    return result

def execute_case(c,p,ref_bytes,ref,golden):
    captured={}
    def parser(data):
        doc=parse_pdf(data, adaptive_layout=os.environ.get('TTGT_TEST_LAYOUT_MODE','strict')=='adaptive')
        captured['document']=doc
        return doc
    def track(*args,**kwargs):
        result=resolve(*args,**kwargs)
        captured['overrides']=result[0]
        return result
    content=p.read_bytes()
    with tempfile.TemporaryDirectory(prefix='ttgt-synthetic-state-') as tmp:
        state=Path(tmp)
        with patch.object(update,'resolve',track):
            result=update.run(update.Publication(state),ref_bytes,
                datetime.fromisoformat(c['date']+'T10:00:00+03:00'),
                fetcher=lambda **_:Response(content,None,None),parser=parser,
                approvals={'formatVersion':1,'approvals':[]},
                subject_mode=os.environ.get('TTGT_TEST_SUBJECT_MODE','legacy'),
                layout_mode=os.environ.get('TTGT_TEST_LAYOUT_MODE','strict'))
        local_published=(state/'public'/'replacements'/f"{c['date']}.json").exists()
    actual=captured.get('document')
    issues=Counter(x['code'] for x in result.get('issues',[]))
    errors=[]
    row_matches=0
    mismatch_fields=Counter()
    if actual:
        if str(actual.date)!=c['date'] or actual.week!=c['week']:errors.append('header_mismatch')
        for a,b in zip(actual.rows,c['rows']):
            fields=[]
            for field in (*FIELDS,'page','row'):
                av,bv=a[field],b[field]
                if field in ('original','change','room'):av,bv=tidy(av),tidy(bv)
                if av!=bv:fields.append(field)
            if fields:mismatch_fields.update(fields)
            else:row_matches+=1
        if len(actual.rows)!=len(c['rows']) or mismatch_fields:errors.append('row_extraction_mismatch')
    elif c['mode']!='invalid':
        errors.append('unexpected_parse_rejection')
    if c['mode']=='invalid' and (actual or c['expectedError'] not in issues or local_published):
        errors.append('expected_header_rejection_missing')
    if c['mode']=='reject' and (local_published or not set(c['expectedIssues'])<=set(issues)):
        errors.append('expected_semantic_rejection_missing')
    overrides={(x['groupId'],x['slot']):semantics(x['lessons']) for x in captured.get('overrides',[])}
    comparison=None
    shadow=result.get('subjectShadow') or {}
    shadow_counts=shadow.get('counts',{})
    if shadow.get('status')=='error':errors.append('shadow_exception')
    if c['mode'] in ('verified','typos'):
        expected=expected_cells(c,ref,golden)
        good=sum(overrides.get(k)==v for k,v in expected.items() if k in overrides)
        wrong=len(set(overrides)-set(expected))+sum(overrides[k]!=v for k,v in expected.items() if k in overrides)
        unresolved=len(set(expected)-set(overrides))
        mutations={key_for(ref,row):row for row in c['rows'] if row.get('mutated')}
        typo_good=sum(k in overrides and overrides[k]==expected[k] for k in mutations)
        typo_wrong=sum(k in overrides and overrides[k]!=expected[k] for k in mutations)
        typo_review=sum(k not in overrides for k in mutations)
        proposed=Counter()
        for detail in shadow.get('details',[]):
            cand=detail.get('proposedSubjectId')
            if not cand:continue
            k=key_for(ref,detail)
            if k not in mutations:proposed['unlabeled']+=1;continue
            if len(expected[k])==1 and cand==expected[k][0]['subjectId']:proposed['correct']+=1
            else:proposed['wrong']+=1
        comparison=dict(expected=len(expected),correct=good,wrong=wrong,review=unresolved,
                        typoTotal=len(mutations),typoCorrect=typo_good,typoWrong=typo_wrong,
                        typoReview=typo_review,shadowLabeled=dict(proposed))
        if wrong or proposed['wrong']:errors.append('incorrect_semantic_identity')
        if c['mode']=='verified' and (unresolved or not local_published):errors.append('clean_sheet_not_verified')
        if c['mode']=='typos' and any(k not in overrides for k in set(expected)-set(mutations)):
            errors.append('unchanged_cell_unresolved')
    return dict(name=c['name'],mode=c['mode'],pdfByteIdentical=c['sha256']==PDF_HASHES[c['name']],
                pages=c['pages'],expectedRows=len(c['rows']),recognizedRows=result.get('recognizedRows',0),
                matchedRows=row_matches,mismatchFields=dict(mismatch_fields),
                recognizedCells=result.get('recognizedCells',0),resolvedCells=result.get('resolvedCells',0),
                status=result['processingStatus'],issues=dict(issues),warnings=result.get('warningCount',0),
                warningCodes=dict(Counter(x['code'] for x in result.get('warnings',[]))),
                localPublished=local_published,shadow=shadow_counts,comparison=comparison,
                errors=errors)

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--fixtures',type=Path,required=True)
    p.add_argument('--reference',type=Path,required=True)
    p.add_argument('--corpus',type=Path,required=True)
    p.add_argument('--report',type=Path,required=True)
    a=p.parse_args()
    if sha(a.reference)!=HISTORICAL_REFERENCE:raise SystemExit('wrong pinned reference')
    payload=a.reference.read_bytes();ref=Reference(json.loads(payload))
    golden=goldens(a.fixtures)
    m=generate(a.fixtures/'archive',a.corpus)
    logical=dict(m,cases=[{k:v for k,v in c.items() if k!='sha256'} for c in m['cases']])
    fingerprint=canonical_hash(logical)
    print('CORPUS '+json.dumps(dict(fingerprint=fingerprint,expected=EXPECTED_MANIFEST,
          logicalIdentical=fingerprint==EXPECTED_MANIFEST,documents=len(m['cases']),
          rows=sum(len(c['rows']) for c in m['cases']),pages=sum(c['pages'] for c in m['cases'])),sort_keys=True))
    if fingerprint!=EXPECTED_MANIFEST:raise SystemExit('Synthetic corpus content/layout differs from original archive')
    reports=[]
    for c in m['cases']:
        try:
            report=execute_case(c,a.corpus/c['file'],payload,ref,golden)
        except Exception as exc:
            # Do not log reference data or exception contents.
            report=dict(name=c['name'],mode=c['mode'],expectedRows=len(c['rows']),
                        errors=['unexpected_exception:'+type(exc).__name__])
        reports.append(report)
        print('CASE '+json.dumps(report,ensure_ascii=True,sort_keys=True),flush=True)
    summary=dict(documents=len(reports),passed=sum(not r['errors'] for r in reports),
                 failed=sum(bool(r['errors']) for r in reports),
                 byteIdentical=sum(r.get('pdfByteIdentical',False) for r in reports),
                 recognizedRows=sum(r.get('recognizedRows',0) for r in reports),
                 resolvedCells=sum(r.get('resolvedCells',0) for r in reports),
                 status=dict(Counter(r.get('status','exception') for r in reports)),
                 issues=dict(sum((Counter(r.get('issues',{})) for r in reports),Counter())),
                 shadow=dict(sum((Counter(r.get('shadow',{})) for r in reports),Counter())))
    a.report.write_text(json.dumps(dict(summary=summary,cases=reports),indent=2)+'\n')
    print('SUMMARY '+json.dumps(summary,sort_keys=True))
    if summary['failed']:raise SystemExit('Synthetic regression findings require review')

if __name__=='__main__':main()
