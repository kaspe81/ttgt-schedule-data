"""Deduplicate native and watchdog automatic checks after the shared workflow lock."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
import json
import sys

# UTC; identical to update.yml. Latest due slot, not the queued event's age.
SLOTS = tuple(sorted([(h, 7) for h in (5, 7, 9, *range(11, 20))]
                     + [(h, 37) for h in range(11, 17)]))


def latest_slot(now):
    now = now.astimezone(timezone.utc)
    slots = [now.replace(hour=h, minute=m, second=0, microsecond=0)
             for h, m in SLOTS]
    return next((slot for slot in reversed(slots) if slot <= now),
                slots[-1] - timedelta(days=1))


def should_check(now, status):
    last = status.get('lastCheckAt')
    if not last:
        return True
    checked = datetime.fromisoformat(last.replace('Z', '+00:00'))
    if checked.tzinfo is None:
        raise ValueError('lastCheckAt must be timezone aware')
    return checked < latest_slot(now)


def main():
    path = Path(sys.argv[1])
    status = json.loads(path.read_text()) if path.exists() else {}
    print('check=' + str(should_check(datetime.now(timezone.utc), status)).lower())


if __name__ == '__main__':
    main()
