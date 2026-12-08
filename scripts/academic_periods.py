"""Static, offline-ready group activity timeline, derived from the annual plan."""
from datetime import date, timedelta
from pathlib import Path
import json

from scripts.academic_calendar import AcademicCalendar, CODES, require
from scripts.resolve import data_bytes, digest

PERIODS_FILE = 'academic-periods.json'
LABELS = {
    'T': 'Теоретическое обучение',
    'C': 'Текущий контроль знаний',
    'E': 'Промежуточная аттестация',
    'V': 'Каникулы',
    'U': 'Учебная практика',
    'P': 'Производственная практика',
    'D': 'Преддипломная практика',
    'A': 'Подготовка к ГИА',
    'G': 'ГИА',
    'N': 'Неделя отсутствует',
    'M': 'Учебные сборы по ОВС',
}
# The annual calendar gives activities, never individual lessons or exam times.
# Current control counts as theoretical study in the source.
REGULAR_CODES = {'T', 'C'}


def semester_for_week(week):
    if week <= 17:
        return 1
    if week <= 19:
        return None
    return 2


def build(annual):
    calendar = AcademicCalendar(annual)
    profiles = []
    groups = {}
    kinds = {
        CODES[code]: {
            'label': LABELS[code],
            'regularLessonsAllowed': code in REGULAR_CODES,
            'displayMode': 'schedule' if code in REGULAR_CODES else 'period',
        }
        for code in CODES
    }
    # Reuse profiles, and split at term boundaries even if the activity is identical.
    # Date intervals are inclusive and use the exact source column boundaries.
    for source in annual['profiles']:
        timeline = []
        for begin, end, code in source['periods']:
            boundaries = [begin] + [n for n in (18, 20) if begin < n <= end] + [end + 1]
            for a, next_start in zip(boundaries, boundaries[1:]):
                b = next_start - 1
                require(semester_for_week(a) == semester_for_week(b), 'period crosses semester boundary')
                start = calendar.start + timedelta(days=(a - 1) * 7)
                finish = calendar.end if b == 52 else calendar.start + timedelta(days=b * 7 - 1)
                timeline.append({
                    'activity': CODES[code], 'semester': semester_for_week(a),
                    'from': start.isoformat(), 'through': finish.isoformat(),
                    'sourceWeekFrom': a, 'sourceWeekThrough': b,
                    'weeks': b - a + 1, 'days': (finish - start).days + 1,
                })
        idx = len(profiles)
        profiles.append({'theoryWeeks': source['theoryWeeks'], 'periods': timeline})
        for group in source['groups']:
            groups[group] = idx
    value = {
        'formatVersion': 1,
        'academicYear': annual['academicYear'],
        'from': annual['from'], 'through': annual['through'],
        'timeZone': 'Europe/Moscow',
        'dateBounds': 'inclusive',
        'sourceWeekStartsOn': annual['sourceWeek']['startsOn'],
        'sourceSha256': annual['source']['sha256'],
        'calendarSha256': digest(data_bytes(annual)),
        'scheduleIncluded': False,
        'kinds': kinds,
        'groups': groups,
        'profiles': profiles,
    }
    return dict(value, revision='sha256:' + digest(data_bytes(value)))


def validate(value, annual):
    require(value == build(annual), 'academic period projection mismatch')
    return value


def activity_on(value, group, day, *, available_semesters=()):
    """Reference client semantics; caller supplies only verified, local bases.

    A semester is available only if group, semester, academic year and the
    selected date match a validated local lesson base. No fallback to old slots.
    """
    idx = value['groups'].get(group)
    if idx is None or not value['from'] <= day.isoformat() <= value['through']:
        return None
    timeline = value['profiles'][idx]['periods']
    for i, period in enumerate(timeline):
        if period['from'] <= day.isoformat() <= period['through']:
            kind = value['kinds'][period['activity']]
            mode = kind['displayMode']
            if mode == 'schedule' and period['semester'] not in available_semesters:
                mode = 'schedule_unavailable'
            return {
                **period, 'label': kind['label'], 'displayMode': mode,
                'nextPeriod': timeline[i + 1] if i + 1 < len(timeline) else None,
            }
    raise ValueError('incomplete academic timeline')
