from pathlib import Path
import subprocess
import tempfile
import unittest

from scripts.additional_teachers import TeacherDirectory, extra_id
from scripts.update import Publication, validate_public

HISTORY = Path(__file__).resolve().parents[1] / 'scripts/history.sh'


class HistoryTests(unittest.TestCase):
    def test_resume_from_git_after_pages_deployment_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            remote = root / 'remote.git'
            clone = root / 'checkout'
            state = root / 'state'
            worktree = root / 'replay'

            def git(*args, cwd=None):
                return subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True).stdout

            def history(action, directory):
                subprocess.run(['bash', str(HISTORY), action, str(directory)],
                               cwd=clone, check=True, capture_output=True)

            git('init', '-q', '--bare', str(remote))
            git('clone', '-q', str(remote), str(clone))
            git('-c', 'user.name=Test', '-c', 'user.email=test@example.test',
                'commit', '--allow-empty', '-m', 'Initial', cwd=clone)
            history('restore', state)
            publication = Publication(state)
            identity = extra_id('Фомина К.П.')
            publication.teacher_directory = TeacherDirectory({
                'formatVersion': 1,
                'teachers': [{'id': identity, 'name': 'Фомина К.П.', 'sources': [{'row': 1}]}],
            })
            publication.save()
            history('save', state)
            saved_head = git('rev-parse', 'HEAD', cwd=state)
            original = (state / 'public/manifest.json').read_bytes()

            # An unsuccessful deploy cannot roll back the committed Git state.
            (state / 'public/latest.json').unlink()
            with self.assertRaisesRegex(RuntimeError, 'missing_public_output'):
                validate_public(state / 'public')
            git('worktree', 'remove', '--force', str(state), cwd=clone)
            history('restore', worktree)
            self.assertEqual(git('rev-parse', 'HEAD', cwd=worktree), saved_head)
            self.assertEqual((worktree / 'public/manifest.json').read_bytes(), original)
            validate_public(worktree / 'public')
            self.assertEqual(Publication(worktree).teacher_directory.as_state(),
                             publication.teacher_directory.as_state())
            history('save', worktree)
            self.assertEqual(git('rev-parse', 'HEAD', cwd=worktree), saved_head)

    def test_app_update_survives_render_and_stale_state_push_is_rejected(self):
        import json
        from scripts.app_update import PACKAGE, apk_url

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            remote, clone, stale, publisher, replay = (
                root / name for name in ('remote.git', 'checkout', 'stale', 'publisher', 'replay')
            )

            def git(*args, cwd=None):
                return subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True).stdout

            def history(action, directory, check=True):
                return subprocess.run(['bash', str(HISTORY), action, str(directory)],
                                      cwd=clone, check=check, capture_output=True)

            git('init', '-q', '--bare', str(remote))
            git('clone', '-q', str(remote), str(clone))
            git('-c', 'user.name=Test', '-c', 'user.email=test@example.test',
                'commit', '--allow-empty', '-m', 'Initial', cwd=clone)
            history('restore', publisher)
            Publication(publisher).save()
            history('save', publisher)
            history('restore', stale)
            version = '1.3.0-rc.7'
            update = publisher / 'public/app-update.json'
            update.write_text(json.dumps({
                'formatVersion': 1, 'version': version, 'build': 17,
                'packageName': PACKAGE, 'channel': 'rc',
                'publishedAt': '2026-12-06T09:00:00Z', 'downloadUrl': apk_url(version),
                'sizeBytes': 123, 'sha256': 'a' * 64, 'minSdk': 24, 'changelog': ['Изменение'],
            }), encoding='utf-8')
            expected = update.read_bytes()
            Publication(publisher).save()
            self.assertEqual(update.read_bytes(), expected)
            history('save', publisher)
            Publication(stale).save()
            self.assertNotEqual(history('save', stale, check=False).returncode, 0)
            history('restore', replay)
            Publication(replay).save()
            self.assertEqual((replay / 'public/app-update.json').read_bytes(), expected)
            (replay / 'public/app-update.json').unlink()
            Publication(replay).save()
            history('save', replay)
            self.assertFalse((replay / 'public/app-update.json').exists())
            self.assertNotEqual(history('save', publisher, check=False).returncode, 0)
