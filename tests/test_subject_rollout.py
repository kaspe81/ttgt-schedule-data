from datetime import datetime,timezone,timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch

from helpers import document,row,example_reference,lesson
from scripts.resolve import Reference,Review,base_version,data_bytes
from scripts.download import Response
from scripts.update import Publication,run,read_json,parser_key
from scripts.subject_similarity import assess

NOW=datetime(2026,12,1,8,tzinfo=timezone.utc)

def fixture():
    value=example_reference()
    value['subjects'] += [
        dict(id='technical',name='Техническое обслуживание оборудования'),
        dict(id='repair',name='Ремонт оборудования'),
        dict(id='other',name='Диагностика оборудование')]
    for group in value['groups']:group['course']=1
    def add(pair,subject):
        target=next(s for s in value['baseSlots'] if s['groupId']=='g1'
                    and s['weekday']==3 and s['slot']==pair)
        target['lessons']=[lesson('base-'+pair,subject=subject)]
    add('pair:2','technical')
    # Context for another subject on a different weekday; Tuesday pair 2 remains empty.
    target=next(s for s in value['baseSlots'] if s['groupId']=='g1' and s['weekday']==1 and s['slot']=='pair:2')
    target['lessons']=[lesson('base-repair',subject='repair')]
    value['baseVersion']=base_version(value)
    return data_bytes(value)


class RolloutTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state=Path(tmp.name)
        self.payload=fixture()

    def update(self,doc,mode='legacy',content=b'pdf',now=NOW):
        fetcher=Mock(return_value=Response(content,'"tag"',None))
        parser=Mock(return_value=doc)
        result=run(Publication(self.state),self.payload,now,fetcher,parser,subject_mode=mode)
        return result,fetcher,parser

    def test_guarded_fallback_uses_confirmed_context_and_preserves_contract(self):
        doc=document(row(pair='2',original='',change='Техническое обслживание оборудованя Петров А.А.'))
        old,_,_=self.update(doc)
        self.assertEqual(old['processingStatus'],'incomplete')
        new,f,p=self.update(doc,'guarded')
        self.assertEqual(new['processingStatus'],'verified')
        self.assertEqual(new['parserVersion'],'3.0.3')
        self.assertIsNone(f.call_args.kwargs['etag'])
        p.assert_called_once()
        data=read_json(self.state/'public/latest.json')
        self.assertEqual(data['overrides'][0]['lessons'][0]['subjectId'],'technical')
        self.assertNotIn('subjectMode',data)
        self.assertNotIn('subjectDecisions',data)
        self.assertTrue(new['subjectDecisions'].get('previous_hybrid') or new['subjectDecisions'].get('direct'))

    def test_guard_veto_same_revision_marks_pending_and_preserves_last_good(self):
        doc=document(row(pair='2',original='',change='Ремонт оборудование Петров А.А.'))
        old,_,_=self.update(doc)
        self.assertEqual(old['processingStatus'],'verified')
        before=read_json(self.state/'public/latest.json')
        new,fetcher,_=self.update(doc,'guarded')
        self.assertEqual(new['issues'],[dict(code='subject_content_conflict',row=1)])
        self.assertEqual(new['newerUnverifiedDates'],['2026-12-01'])
        self.assertTrue(new['hasNewerUnverifiedRevision'])
        self.assertEqual(read_json(self.state/'public/latest.json'),before)
        self.assertIsNone(fetcher.call_args.kwargs['etag'])
        self.assertEqual(new['reviewDetails'][0]['subjects'][0]['printed'],'Ремонт оборудование')
        self.assertEqual(new['subjectDecisions'],{'complete_catalog_word_conflict':1})

    def test_mode_switch_invalidates_cache_and_304_preserves_audit(self):
        doc=document()
        new,_,_=self.update(doc,'guarded')
        self.assertEqual(new['processingStatus'],'verified')
        state=read_json(self.state/'source-state.json')['lastDocument']
        audit=state['subjectDecisions']
        unchanged,f,p=self.update(doc,'guarded',content=None,now=NOW+timedelta(minutes=30))
        p.assert_not_called()
        self.assertEqual(f.call_args.kwargs['etag'],'"tag"')
        self.assertEqual(unchanged['processingStatus'],'unchanged')
        self.assertEqual(read_json(self.state/'source-state.json')['lastDocument']['subjectDecisions'],audit)
        before=read_json(self.state/'public/manifest.json')
        rollback,f,p=self.update(doc,'legacy')
        self.assertIsNone(f.call_args.kwargs['etag'])
        p.assert_called_once()
        self.assertEqual(rollback['parserVersion'],'2.1.3')
        self.assertEqual(read_json(self.state/'public/manifest.json'),before)

    def test_invalid_mode_fails_before_network(self):
        fetcher=Mock()
        with self.assertRaisesRegex(ValueError,'invalid_subject_mode'):
            run(Publication(self.state),self.payload,NOW,fetcher,subject_mode='typo')
        fetcher.assert_not_called()
        self.assertNotEqual(parser_key(self.payload,{},subject_mode='legacy'),
                            parser_key(self.payload,{},subject_mode='guarded'))

    def test_candidate_exception_never_falls_back_to_legacy_or_writes(self):
        self.update(document())
        before=(self.state/'public/manifest.json').read_bytes()
        with patch('scripts.subject_similarity_v3.GuardedMatcher.choose',side_effect=RuntimeError('test')):
            with self.assertRaisesRegex(RuntimeError,'test'):
                self.update(document(row(pair='2',original='',change='История Петров А.А.')),'guarded',content=b'new')
        self.assertEqual((self.state/'public/manifest.json').read_bytes(),before)
        self.assertEqual(read_json(self.state/'source-state.json')['lastDocument']['subjectMode'],'legacy')

    def test_assess_always_uses_authoritative_legacy_baseline(self):
        import json
        ref=Reference(json.loads(self.payload),subject_mode='guarded')
        text='Техническое обслживание оборудованя'
        report=assess(ref,text,'2026','g1',['t1'],printed_teachers=True)
        self.assertIsNone(report['baseline'])
        self.assertEqual(ref.replacement_subject(text,'2026','g1',['t1'],printed_teachers=True),'technical')
        self.assertEqual(ref.legacy_replacement_subject('Математика','2026','g1',['t1']),'s3')

    def test_guarded_mode_does_not_change_original_cancellation(self):
        doc=document(row(pair='1',original='История 1 п/гр Петров А.А.',change='снят',room=''))
        self.update(doc,'guarded')
        state=read_json(self.state/'source-state.json')['lastDocument']
        self.assertEqual(state['subjectDecisions'],{})
