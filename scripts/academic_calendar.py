"""Official annual activity calendar transcription; separate from lesson parity."""
from datetime import date, timedelta
from pathlib import Path
import json
import re

CALENDAR_FILE = 'academic-calendar.json'
CONFIG = Path(__file__).resolve().parents[1] / 'reference' / CALENDAR_FILE
CODES = {
    'T': 'theory', 'C': 'current_control', 'E': 'intermediate_assessment',
    'V': 'vacation', 'U': 'educational_practice', 'P': 'industrial_practice',
    'D': 'pre_diploma_practice', 'A': 'final_assessment_preparation',
    'G': 'final_assessment', 'N': 'absent_week', 'M': 'military_training',
}
GROUP = re.compile(r'[А-ЯЁ]{1,4}-[1-4]-\d+')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def validate(value):
    require(isinstance(value, dict) and value.get('formatVersion') == 1
            and type(value['formatVersion']) is int
            and value.get('scheduleIncluded') is False
            and value.get('activityCodes') == CODES, 'invalid annual calendar format')
    year = value['academicYear']
    require(isinstance(year, str) and re.fullmatch(r'\d{4}-\d{4}', year), 'invalid academic year')
    start_year, end_year = map(int, year.split('-'))
    require(end_year == start_year + 1 and value['from'] == f'{start_year}-09-01'
            and value['through'] == f'{end_year}-08-31', 'invalid calendar dates')
    first = date.fromisoformat(value['from'])
    last = date.fromisoformat(value['through'])
    last_days = (last - first).days + 1 - 51 * 7
    expected_week = {'firstDate': value['from'], 'count': 52,
                     'startsOn': first.strftime('%A').lower(), 'lastWeekDays': last_days}
    require(value['sourceWeek'] == expected_week, 'invalid source week definitions')
    source = value['source']
    require(isinstance(source['file'], str) and re.fullmatch(r'[0-9a-f]{64}', source['sha256'])
            and source['method'] == 'scan_transcription' and source['examSubjectsIncluded'] is False,
            'invalid source metadata')
    require(isinstance(value['profiles'], list) and value['profiles'], 'missing calendar profiles')
    all_groups = set()
    for profile in value['profiles']:
        names, periods, totals = profile['groups'], profile['periods'], profile['theoryWeeks']
        require(isinstance(names, list) and names and len(names) == len(set(names))
                and all(isinstance(n, str) and GROUP.fullmatch(n) for n in names)
                and not (set(names) & all_groups), 'invalid or duplicate calendar groups')
        all_groups.update(names)
        weeks = []
        for begin, end, code in periods:
            require(type(begin) is int and type(end) is int
                    and begin == len(weeks) + 1 and begin <= end <= 52 and code in CODES,
                    'missing, overlapping or invalid source weeks')
            weeks.extend([code] * (end - begin + 1))
        require(len(weeks) == 52, 'incomplete academic year')
        require(weeks[17:19] == ['V', 'V'], 'winter break differs from source')
        require(isinstance(totals, list) and len(totals) == 2 and all(type(n) is int for n in totals)
                and totals == [sum(c in ('T', 'C') for c in weeks[:17]),
                               sum(c in ('T', 'C') for c in weeks[19:])],
                'theoretical week count mismatch')
    return value


def load(path=CONFIG):
    return validate(json.loads(path.read_bytes()))


class AcademicCalendar:
    def __init__(self, value):
        self.value = validate(value)
        self.start = date.fromisoformat(value['from'])
        self.end = date.fromisoformat(value['through'])
        self.groups = {group: profile for profile in value['profiles'] for group in profile['groups']}

    def activity_on(self, group, day):
        if group not in self.groups or not self.start <= day <= self.end:
            return None
        week = min(52, (day - self.start).days // 7 + 1)
        for begin, end, code in self.groups[group]['periods']:
            if begin <= week <= end:
                return {'sourceWeek': week, 'activity': CODES[code],
                        'from': (self.start + timedelta(days=(begin - 1) * 7)).isoformat(),
                        'through': (self.end if end == 52 else
                                    self.start + timedelta(days=end * 7 - 1)).isoformat()}
        raise ValueError('incomplete calendar profile')

    def compare_groups(self, reference_names):
        current = set(reference_names)
        source = set(self.groups)
        return {'matchedGroups': len(current & source),
                'onlyInAnnualCalendar': sorted(source - current),
                'missingFromAnnualCalendar': sorted(current - source)}
