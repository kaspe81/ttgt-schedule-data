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
