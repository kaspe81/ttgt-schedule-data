"""Exercise production 3.1.0 PDF extraction, resolver and publication gates offline."""
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import tempfile
import unittest

from generate_stress import CASES, generate
from test_subject_rollout import fixture
from scripts.additional_teachers import extra_id
from scripts.download import Response
from scripts.resolve import base_version, data_bytes
from scripts.update import Publication, run

NOW=datetime(2026,12,1,8,tzinfo=timezone.utc)
EMPTY_APPROVALS={'formatVersion':1,'approvals':[]}

def reference_payload():
    value=json.loads(fixture())
    value['subjects'].append(dict(id='language',name='Иностранный язык в проф.деятельности'))
    value['baseVersion']=base_version(value)
    return data_bytes(value)

def ingest(state, content, now=NOW):
    return run(Publication(state), reference_payload(), now,
               fetcher=lambda **_:Response(content,None,None),
               approvals=EMPTY_APPROVALS,subject_mode=os.environ.get('TTGT_TEST_SUBJECT_MODE','guarded'),layout_mode='adaptive')

class HistoricalFailurePDFTests(unittest.TestCase):
    def test_all_twenty_synthetic_documents(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work);docs=root/'pdfs';manifest=generate(docs)
            self.assertEqual(len(manifest),20)
            self.assertEqual(len({m['sha256'] for m in manifest}),20)
            baseline=(docs/manifest[0]['file']).read_bytes()
            for spec in manifest:
                with self.subTest(case=spec['name']):
                    state=root/spec['name']
                    data=(docs/spec['file']).read_bytes()
                    if spec['expected']!='verified':
                        before_report=ingest(state,baseline)
                        self.assertEqual(before_report['processingStatus'],'verified')
                        prior=(state/'public/latest.json').read_bytes()
                        report=ingest(state,data,NOW+timedelta(minutes=30))
                        codes={i['code'] for i in report['issues']}
                        self.assertIn(spec['expected'],codes)
                        self.assertTrue(set(spec.get('also',[]))<=codes)
                        self.assertIn(report['processingStatus'],('invalid','incomplete'))
                        self.assertEqual((state/'public/latest.json').read_bytes(),prior)
                    else:
                        report=ingest(state,data)
                        self.assertEqual(report['processingStatus'],'verified',report.get('issues'))
                        self.assertEqual(report['resolvedCells'],spec['cells'])
                        body=json.loads((state/'public/latest.json').read_bytes())
                        by_slot={(o['groupId'],o['slot']):o['lessons'] for o in body['overrides']}
                        identity=spec.get('identity')
                        if identity=='split':
                            lessons=by_slot['g2','pair:1']
                            self.assertEqual([(x['subjectId'],x['teacherIds'],x['subgroup']) for x in lessons],
                                             [('s3',['t2'],'1 п/гр'),('s3',['t3'],'2 п/гр')])
                            self.assertEqual(by_slot['g2','pair:2'][0]['subjectId'],'s1')
                        else:
                            a,=by_slot['g1','pair:2'];b,=by_slot['g2','pair:1']
                            self.assertEqual(a['subjectId'],'technical' if identity=='technical' else 's2')
                            self.assertEqual(a['teacherIds'],[extra_id('Фомина К.П.')] if identity=='extra' else ['t1'])
                            self.assertEqual(b['subjectId'],'language' if identity=='room' else 's3')
                            self.assertEqual(b['teacherIds'],['t2'])
                            if identity=='room':
                                self.assertEqual(a['roomIds'],[])
                                self.assertEqual(a['unresolvedRoomLabels'],['100/а'])
                            else:
                                self.assertEqual(a['roomIds'],['r1'])
                            self.assertEqual(b['roomIds'],['r2'])
                    print('STRESS',spec['name'],report['processingStatus'],
                          sorted({x['code'] for x in report.get('issues',[])}),flush=True)

if __name__=='__main__':unittest.main()
