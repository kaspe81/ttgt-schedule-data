from datetime import datetime
import unittest

from scripts.watchdog_slot import latest_slot, should_check, SLOTS


def dt(s):
    return datetime.fromisoformat(s.replace('Z', '+00:00'))


class WatchdogSlotTests(unittest.TestCase):
    def test_schedule(self):
        self.assertEqual(len(SLOTS), 18)
        self.assertEqual(latest_slot(dt('2026-12-10T12:09:00Z')), dt('2026-12-10T12:07:00Z'))
        self.assertEqual(latest_slot(dt('2026-12-10T04:59:00Z')), dt('2026-12-09T19:07:00Z'))

    def test_same_slot_duplicate(self):
        now = dt('2026-12-10T12:18:00Z')
        self.assertFalse(should_check(now, {'lastCheckAt': '2026-12-10T12:10:00Z'}))
        self.assertTrue(should_check(now, {'lastCheckAt': '2026-12-10T09:12:29Z'}))
        self.assertTrue(should_check(now, {}))

    def test_next_slot_and_source_error(self):
        status = {'lastCheckAt': '2026-12-10T12:09:00Z', 'processingStatus': 'source_error'}
        self.assertFalse(should_check(dt('2026-12-10T12:20:00Z'), status))
        self.assertTrue(should_check(dt('2026-12-10T12:37:00Z'), status))
