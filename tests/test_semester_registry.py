import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.resolve import base_version, data_bytes, digest
from scripts.semester_pdf import SemesterPDFError
from scripts.semester_snapshot import project
from scripts.semester_registry import publish, rollback, validate_registry, empty_index
from scripts.update import Publication, validate_public
from test_semester_snapshot import fixture


class RegistryTests(unittest.TestCase):
    def setUp(self):
        _, self.seed = fixture()
        self.version = base_version(self.seed)
        for target in ('scripts.semester_snapshot.BASE_VERSION', 'scripts.semester_registry.BASE_VERSION'):
            p = patch(target, self.version)
            p.start()
            self.addCleanup(p.stop)
        self.sha = digest(data_bytes(project(self.seed)))
        p = patch('scripts.semester_registry.APPROVED_SHA', self.sha)
        p.start()
        self.addCleanup(p.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        self.public = self.state / 'public'
        Publication(self.state).save(self.version)
        self.root = self.public / 'semester-snapshots'

    def test_publish_is_compatible_and_idempotent(self):
        original = (self.public / 'manifest.json').read_bytes()
        self.assertEqual(validate_registry(self.root, self.version), empty_index())
        activated = publish(self.root, self.seed, self.version)
        self.assertEqual(activated['result'], 'activated')
        entry = activated['active']
        self.assertEqual(entry['sha256'], self.sha)
        self.assertEqual(digest((self.public / entry['path']).read_bytes()), self.sha)
        self.assertEqual(publish(self.root, self.seed, self.version)['result'], 'unchanged')
        self.assertEqual((self.public / 'manifest.json').read_bytes(), original)
        validate_public(self.public)

    def test_rollback_retains_package_and_can_reactivate(self):
        original = publish(self.root, self.seed, self.version)['active']
        payload = self.public / original['path']
        before = payload.read_bytes()
        result = rollback(self.root, self.version)
        self.assertEqual(result['result'], 'withdrawn')
        self.assertIsNone(result['active'])
        self.assertEqual(result['available'], [original])
        self.assertEqual(payload.read_bytes(), before)
        self.assertEqual(rollback(self.root, self.version)['result'], 'unchanged')
        self.assertEqual(publish(self.root, self.seed, self.version)['active'], original)
        self.assertEqual(payload.read_bytes(), before)

    def test_rollback_absent_is_noop(self):
        self.assertEqual(rollback(self.root, self.version)['result'], 'unchanged')
        self.assertFalse(self.root.exists())

    def test_incompatible_activation_does_not_change_files(self):
        with self.assertRaisesRegex(SemesterPDFError, 'replacement base is not approved'):
            publish(self.root, self.seed, 'wrong')
        self.assertFalse(self.root.exists())
        publish(self.root, self.seed, self.version)
        before = (self.root / 'index.json').read_bytes()
        with self.assertRaisesRegex(SemesterPDFError, 'replacement base is not approved'):
            publish(self.root, self.seed, 'wrong')
        self.assertEqual((self.root / 'index.json').read_bytes(), before)
        with self.assertRaisesRegex(SemesterPDFError, 'incompatible with replacement base'):
            validate_registry(self.root, 'wrong')

    def test_corrupted_payload_and_pointer_are_rejected(self):
        result = publish(self.root, self.seed, self.version)
        path = self.public / result['active']['path']
        before = path.read_bytes()
        path.write_bytes(before + b' ')
        with self.assertRaisesRegex(SemesterPDFError, 'checksum mismatch'):
            validate_public(self.public)
        path.write_bytes(before)
        index = {k: v for k, v in result.items() if k != 'result'}
        index['active'] = copy.deepcopy(index['active'])
        index['active']['path'] = '../other.json'
        (self.root / 'index.json').write_bytes(data_bytes(index))
        with self.assertRaisesRegex(SemesterPDFError, 'active snapshot is missing'):
            validate_public(self.public)

    def test_regular_bootstrap_keeps_active_and_withdrawn_state(self):
        publish(self.root, self.seed, self.version)
        first = (self.root / 'index.json').read_bytes()
        Publication(self.state).save()
        self.assertEqual((self.root / 'index.json').read_bytes(), first)
        rollback(self.root, self.version)
        second = (self.root / 'index.json').read_bytes()
        Publication(self.state).save()
        self.assertEqual((self.root / 'index.json').read_bytes(), second)
        validate_public(self.public)

    def test_unapproved_snapshot_even_if_valid_base_is_rejected(self):
        with patch('scripts.semester_registry.APPROVED_SHA', '0' * 64):
            with self.assertRaisesRegex(SemesterPDFError, 'not approved'):
                publish(self.root, self.seed, self.version)
        self.assertFalse(self.root.exists())

    def test_unexpected_registry_file_is_rejected(self):
        publish(self.root, self.seed, self.version)
        (self.root / 'unexpected.json').write_text('{}')
        with self.assertRaisesRegex(SemesterPDFError, 'unapproved registry entry'):
            validate_public(self.public)
