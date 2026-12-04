import json
import unittest

from scripts.prepare_reference import CHUNK_COUNT, chunks
from scripts.reference_preflight import verify_reference
from scripts.resolve import digest
from helpers import REFERENCE


class ReferencePreflightTests(unittest.TestCase):
    def setUp(self):
        parts = chunks(REFERENCE)
        self.expected = dict(parts=[digest(part.encode()) for part in parts], payloadSha256=digest(REFERENCE),
                             baseVersion=json.loads(REFERENCE)['baseVersion'])
        self.parts = parts + [''] * (CHUNK_COUNT - len(parts))

    def test_exact_reference_accepted(self):
        self.assertEqual(verify_reference(self.parts, self.expected), REFERENCE)

    def test_missing_and_modified_parts_stop_before_download(self):
        for changed, reason in [('', 'missing'), ('wrong', 'SHA-256')]:
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                verify_reference([changed, *self.parts[1:]], self.expected)

    def test_extra_parts_rejected(self):
        with self.assertRaisesRegex(ValueError, 'extra'):
            verify_reference(self.parts[:-1] + ['unexpected'], self.expected)

    def test_approved_payload_and_base_checksums_are_both_required(self):
        for field, reason in [('payloadSha256', 'approved SHA-256'), ('baseVersion', 'approved base version')]:
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, reason):
                verify_reference(self.parts, self.expected | {field: 'invalid'})
