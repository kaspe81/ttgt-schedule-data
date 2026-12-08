from datetime import datetime, timezone
from pathlib import Path
import copy
import tempfile
import unittest
from unittest.mock import Mock

from helpers import document, row
import test_dec9_replacements
from scripts.download import Response
from scripts.replacement_approvals import apply, row_hash, validate
from scripts.resolve import Review, data_bytes, digest
from scripts.update import Publication, run, read_json

NOW = datetime(2026,12,8,13,tzinfo=timezone.utc)
SHA = digest(b'pdf-one')


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.reference,self.value = test_dec9_replacements.Dec9Tests().reference()
        self.document = document(row(group='А-4-1',pair='1',
            original='Физическая культура Тищенко С.Н.',row=32),
            day='2026-12-09',week=1)
        self.approvals = {'formatVersion':1,'approvals':[dict(
            documentSha256=SHA,baseVersion=self.reference.version,date='2026-12-09',
            row=32,group='А-4-1',printedPair=1,confirmedPair=4,
            rowSha256=row_hash(self.document.rows[0]),reason='Verified by operator (synthetic test)')]}
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)

    def test_exact_approval_publishes_and_records_audit(self):
        original = copy.deepcopy(self.document)
        fetcher = Mock(return_value=Response(b'pdf-one','"tag"',None))
        parser = Mock(return_value=self.document)
        before = run(Publication(self.state),data_bytes(self.value),NOW,fetcher,parser,
                     approvals={'formatVersion':1,'approvals':[]})
        self.assertEqual(before['processingStatus'],'incomplete')
        self.assertIsNone(read_json(self.state/'public/latest.json'))
        after = run(Publication(self.state),data_bytes(self.value),NOW,fetcher,parser,
                    approvals=self.approvals)
        self.assertEqual(after['processingStatus'],'verified')
        self.assertEqual(after['resolvedCells'],1)
        self.assertEqual(after['appliedApprovals'],self.approvals['approvals'])
        published = read_json(self.state/'public/latest.json')
        self.assertEqual(published['overrides'][0]['slot'],'pair:4')
        self.assertEqual(published['overrides'][0]['lessons'],[])
        self.assertEqual(published['sourceSha256'],SHA)
        self.assertEqual(read_json(self.state/'source-state.json')['lastDocument']['appliedApprovals'],
                         self.approvals['approvals'])
        self.assertEqual(self.document,original)

    def test_different_pdf_ignores_approval(self):
        d,a = apply(self.reference,self.document,digest(b'pdf-two'),self.approvals)
        self.assertIs(d,self.document)
        self.assertEqual(a,[])

    def test_wrong_date_base_row_hash_and_target_rejected(self):
        for key,value,code in [
            ('date','2026-12-10','context_mismatch'),
            ('baseVersion','sha256:'+'1'*64,'context_mismatch'),
            ('rowSha256','0'*64,'row_mismatch'),
            ('confirmedPair',2,'target_mismatch'),
            ('group','ЭС-2-1','row_mismatch'),
        ]:
            with self.subTest(key=key):
                a = copy.deepcopy(self.approvals)
                a['approvals'][0][key] = value
                with self.assertRaisesRegex(Review,code):
                    apply(self.reference,self.document,SHA,a)

    def test_collision_and_continuation_block_approval(self):
        extra = dict(self.document.rows[0], row=33,pair='4')
        self.document.rows.append(extra)
        with self.assertRaisesRegex(Review,'slot_collision'):
            apply(self.reference,self.document,SHA,self.approvals)
        self.document.rows.pop()
        self.document.rows[0]['continuation'] = True
        self.approvals['approvals'][0]['rowSha256'] = row_hash(self.document.rows[0])
        with self.assertRaisesRegex(Review,'row_mismatch'):
            apply(self.reference,self.document,SHA,self.approvals)

    def test_duplicate_invalid_approval_rejected(self):
        a = copy.deepcopy(self.approvals)
        a['approvals'] *= 2
        with self.assertRaisesRegex(ValueError,'duplicate'):
            validate(a)
        a = copy.deepcopy(self.approvals)
        a['approvals'][0]['confirmedPair'] = True
        with self.assertRaisesRegex(ValueError,'invalid'):
            validate(a)

    def test_cache_invalidated_by_approval_change(self):
        from scripts.update import parser_key
        self.assertNotEqual(parser_key(data_bytes(self.value),{},self.approvals),
                            parser_key(data_bytes(self.value),{},dict(formatVersion=1,approvals=[])))

    def test_failed_approval_keeps_history(self):
        a = copy.deepcopy(self.approvals)
        a['approvals'][0]['confirmedPair'] = 2
        result = run(Publication(self.state),data_bytes(self.value),NOW,
                     Mock(return_value=Response(b'pdf-one',None,None)),
                     Mock(return_value=self.document),approvals=a)
        self.assertEqual(result['processingStatus'],'invalid')
        self.assertEqual(result['issues'],[dict(code='manual_approval_target_mismatch')])
        self.assertIsNone(read_json(self.state/'public/latest.json'))

    def test_unchanged_response_keeps_approval_audit(self):
        run(Publication(self.state),data_bytes(self.value),NOW,
            Mock(return_value=Response(b'pdf-one','"tag"',None)),
            Mock(return_value=self.document),approvals=self.approvals)
        parser = Mock()
        result = run(Publication(self.state),data_bytes(self.value),NOW,
            Mock(return_value=Response(None,'"tag"',None)),
            parser,approvals=self.approvals)
        self.assertEqual(result['processingStatus'],'unchanged')
        parser.assert_not_called()
        self.assertEqual(read_json(self.state/'source-state.json')['lastDocument']['appliedApprovals'],
                         self.approvals['approvals'])
