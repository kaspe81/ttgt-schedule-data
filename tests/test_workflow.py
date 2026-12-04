from pathlib import Path
import re
import unittest

CONFIG = Path(__file__).resolve().parents[1] / '.github/workflows/update.yml'


class WorkflowTests(unittest.TestCase):
    def test_eighteen_moscow_triggers_and_explicit_gates(self):
        yaml = CONFIG.read_text()
        actual = []
        for minute, field in re.findall(r"^\s*- cron: '(\d+) ([\d,-]+) \* \* \*'$", yaml, re.M):
            for value in field.split(','):
                begin, *end = value.split('-')
                actual.extend(f'{(hour + 3) % 24:02}:{int(minute):02}'
                              for hour in range(int(begin), int(end[0] if end else begin) + 1))
        expected = ['08:07', '10:07', '12:07', '14:07', '14:37', '15:07', '15:37', '16:07',
                    '16:37', '17:07', '17:37', '18:07', '18:37', '19:07', '19:37', '20:07',
                    '21:07', '22:07']
        self.assertEqual(sorted(actual), expected)
        for gate in ('TTGT_ALLOW_PUBLICATION', 'TTGT_ALLOW_SOURCE', 'TTGT_ENABLE_SCHEDULE'):
            self.assertIn(f"vars.{gate} == 'true'", yaml)
        self.assertIn("github.ref == 'refs/heads/main'", yaml)
        self.assertIn('cancel-in-progress: false', yaml)
