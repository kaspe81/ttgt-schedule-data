"""Temporary common week parity, independent of semester dates and lesson data."""
from datetime import date
import json
from pathlib import Path

CONFIG = Path(__file__).resolve().parents[1] / 'reference' / 'week-calendar.json'
CALENDAR_FILE = 'week-calendar.json'
FIELDS = {'formatVersion', 'scope', 'academicYear', 'from', 'through',
          'firstWeekMonday', 'status', 'scheduleIncluded'}


def validate_calendar(value):
    if (not isinstance(value, dict) or set(value) != FIELDS
            or type(value['formatVersion']) is not int or value['formatVersion'] != 1
            or value['scope'] != 'allGroups' or value['status'] != 'provisional'
            or value['scheduleIncluded'] is not False):
        raise ValueError('invalid provisional week calendar')
    dates = []
    for field in ('from', 'through', 'firstWeekMonday'):
        raw = value[field]
        if not isinstance(raw, str):
            raise ValueError('invalid week calendar date')
        parsed = date.fromisoformat(raw)
        if parsed.isoformat() != raw:
            raise ValueError('noncanonical week calendar date')
        dates.append(parsed)
    start, end, anchor = dates
    if not start <= end or anchor.isoweekday() != 1 or anchor > start:
        raise ValueError('invalid week calendar bounds or Monday anchor')
    years = value['academicYear']
    if (not isinstance(years, str) or years != f'{start.year}-{start.year + 1}'
            or end.year not in (start.year, start.year + 1)):
        raise ValueError('invalid calendar academic year')
    return value


def load_calendar(path=CONFIG):
    return validate_calendar(json.loads(path.read_bytes()))


def week_on(day, value):
    validate_calendar(value)
    if not isinstance(day, date):
        raise TypeError('calendar date required')
    if not date.fromisoformat(value['from']) <= day <= date.fromisoformat(value['through']):
        return None
    return ((day - date.fromisoformat(value['firstWeekMonday'])).days // 7) % 2 + 1
