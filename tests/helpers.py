from datetime import date
from pathlib import Path

from scripts.pdf_table import Document
from scripts.prepare_reference import prepare
from scripts.resolve import data_bytes

PDF = Path(__file__).parent.joinpath('fixtures', 'example.pdf').read_bytes()

TEACHERS = {'Петров А.А.': 't1', 'Смирнова Н.В.': 't2', 'Смирнова Н.С.': 't3', 'Смирнова М.В.': 't4'}
SUBJECTS = {'История': 's1', 'Физика': 's2', 'Математика': 's3'}
ROOMS = {'101': 'r1', '200': 'r2', '100а/1': 'r3', '100а/2': 'r4'}
GROUPS = {'А-1-1': 'g1', 'К-1-1': 'g2'}


def lesson(id='l1', subject='s1', teacher='t1', room='r1', subgroup=None):
    return dict(id=id, subjectId=subject, teacherIds=[teacher], roomIds=[room], subgroup=subgroup)


def entries(mapping):
    return [dict(id=id, name=name) for name, id in mapping.items()]


def example_seed():
    times = {'pair:1': [480, 570], 'pair:2': [580, 670]}
    slots = []
    for group in ('g1', 'g2'):
        for weekday in (1, 2, 3):
            for slot in times:
                slots.append(dict(groupId=group, slot=slot, weekday=weekday,
                                  week=2, semesterId='2026', lessons=[]))
    for row in slots:
        if row['groupId'] == 'g1' and row['slot'] == 'pair:1':
            row['lessons'] = [lesson(subgroup='1 п/гр'),
                              lesson('l2', teacher='t2', room='r2', subgroup='2 п/гр')]
    return dict(
        formatVersion=1, groups=entries(GROUPS), teachers=entries(TEACHERS),
        subjects=entries(SUBJECTS), rooms=entries(ROOMS),
        semesters=[{'id': '2026', 'from': '2026-11-23', 'through': '2026-12-28',
                    'firstWeekMonday': '2026-11-23', 'bellProfileId': 'b'}],
        bellProfiles=[{'id': 'b', 'usual': times, 'byWeekday': {}}],
        baseSlots=slots,
    )


def example_reference():
    seed = example_seed()
    return prepare(seed, {'room': {'100/а': ['100а/1', '100а/2']},
                          'subject': {'Физ.': ['Физика']},
                          'teacher': {'Смирнова С.В.': ['Смирнова Н.В.', 'Смирнова М.В.']}})


REFERENCE = data_bytes(example_reference())


def row(group='А-1-1', pair='1', original='История 1 п/гр Петров А.А.', change='снят', room='', **more):
    return dict(page=1, row=1, group=group, pair=pair, original=original,
                change=change, room=room, continuation=False) | more


def document(*rows, day='2026-12-01', week=2):
    return Document(date.fromisoformat(day), week, list(rows or (row(),)))
