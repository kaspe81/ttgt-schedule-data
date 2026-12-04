"""Resolve a replacement against the same entity IDs as the Android seed."""
from collections import defaultdict
from datetime import date
import hashlib
import json
import re
from urllib.parse import quote

from scripts.matching import ReferenceMatcher, match_key, select_original

INITIAL = r'[А-ЯЁA-Z]'
SURNAME = r'[А-ЯЁA-Z][а-яёa-z-]+'
TEACHER = re.compile(rf'({SURNAME})\s*({INITIAL}\s*\.\s*{INITIAL}\s*\.?|{INITIAL}\s*{INITIAL}\s*\.)(?![А-ЯЁA-Zа-яёa-z])')
UNPUNCTUATED = re.compile(rf'({SURNAME})\s+({INITIAL}\s*{INITIAL})(?![А-ЯЁA-Zа-яёa-z.])')
# Keep lowercase surname letters distinct from initials, even in tightly spaced text.
SUBGROUP = re.compile(r'(?<!\d)([1-9]\d*)\s*(?:п\s*/\s*гр\.?|подгрупп[ауы])', re.I)
ROOM_SEPARATOR = re.compile(r'\s*[,;\n]\s*')
CANCEL = re.compile(r'^снят(?:о|а|ы)?\.?$', re.I)
KINDS = {'group': 'groups', 'subject': 'subjects', 'teacher': 'teachers', 'room': 'rooms'}
REFERENCE_FIELDS = (*KINDS.values(), 'semesters', 'bellProfiles', 'baseSlots')


class Review(ValueError):
    pass


def data_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')) + '\n').encode()


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def base_version(value):
    return 'sha256:' + digest(data_bytes({field: value[field] for field in REFERENCE_FIELDS}))


def source_id(kind, key):
    return f'ttgt:{kind}:' + quote(key, safe="-_.!~*'()")


def teacher_name(match):
    initials = [char for char in match[2] if char.isalpha()]
    return f'{match[1]} {initials[0]}.{initials[1]}.'


def parts(text, reference):
    text = ' '.join(text.split())
    result = []
    end = 0
    hits = list(TEACHER.finditer(text))
    hits.extend(hit for hit in UNPUNCTUATED.finditer(text)
                if reference.candidates('teacher', teacher_name(hit))
                and not any(hit.start() < match.end() and match.start() < hit.end() for match in hits))
    for hit in sorted(hits, key=lambda match: match.start()):
        subject = text[end:hit.start()].strip(' ,;:+–—')
        tags = SUBGROUP.findall(subject)
        if len(tags) > 1:
            raise Review('ambiguous_subgroup')
        subject = SUBGROUP.sub('', subject).strip(' ,;:+–—')
        teacher = teacher_name(hit)
        if not subject and result:
            if tags:
                raise Review('ambiguous_subgroup')
            result[-1]['teachers'].append(teacher)
        else:
            result.append(dict(subject=subject, teachers=[teacher], subgroup=tags[0] if tags else None))
        end = hit.end()
    tail = text[end:].strip(' ,;:+–—')
    if not result and tail:
        tags = SUBGROUP.findall(tail)
        if len(tags) > 1:
            raise Review('ambiguous_subgroup')
        return [dict(subject=SUBGROUP.sub('', tail).strip(), teachers=[], subgroup=tags[0] if tags else None)]
    if tail:
        raise Review('unparsed_lesson_text')
    return result


class Reference:
    def __init__(self, value):
        self.version = value['baseVersion']
        if self.version != base_version(value):
            raise ValueError('Reference checksum mismatch')
        self.catalog = {kind: {r['name']: r['id'] for r in value[field]} for kind, field in KINDS.items()}
        for kind, field in KINDS.items():
            catalog = self.catalog[kind]
            if len(catalog) != len(value[field]) or len(set(catalog.values())) != len(catalog):
                raise ValueError(f'Duplicate reference entity: {kind}')
        self.matchers = {
            kind: ReferenceMatcher(
                catalog, value['aliases'].get(kind, {}), teacher=kind == 'teacher', subject=kind == 'subject',
            )
            for kind, catalog in self.catalog.items()
        }
        original_aliases = value['aliases'].get('originalSubject', {})
        self.original_aliases = {
            match_key(text): {self.catalog['subject'][target] for target in targets}
            for text, targets in original_aliases.items()
        }
        self.semesters = value['semesters']
        self.bells = {r['id']: r for r in value['bellProfiles']}
        self.slots = {
            (r['semesterId'], r['week'], r['weekday'], r['groupId'], r['slot']): r['lessons']
            for r in value['baseSlots']
        }

    def candidates(self, kind, text):
        return self.matchers[kind].resolve(text).candidates

    def unique(self, kind, text):
        candidates = self.candidates(kind, text)
        if len(candidates) != 1:
            raise Review(('ambiguous_' if candidates else 'unknown_') + kind)
        return candidates[0], self.catalog[kind][candidates[0]]

    def ids(self, kind, text):
        return {self.catalog[kind][name] for name in self.candidates(kind, text)}

    def base_on(self, document):
        active = [s for s in self.semesters if s['from'] <= str(document.date) <= s['through']]
        if len(active) != 1:
            raise Review('date_outside_semester')
        term = active[0]
        anchor = date.fromisoformat(term['firstWeekMonday'])
        week = ((document.date - anchor).days // 7) % 2 + 1
        if week != document.week:
            raise Review('wrong_academic_week')
        weekday = document.date.isoweekday()
        bells = self.bells[term['bellProfileId']]
        times = bells['byWeekday'].get(str(weekday), bells['usual'])
        prefix = (term['id'], week, weekday)
        base = {(key[3], key[4]): lessons for key, lessons in self.slots.items() if key[:3] == prefix}
        return base, times


def original_ids(reference, base, field):
    selected = {}
    for part in parts(field, reference):
        subjects = reference.ids('subject', part['subject']) | reference.original_aliases.get(match_key(part['subject']), set())
        teachers = [reference.ids('teacher', name) for name in part['teachers']]
        if not teachers:
            raise Review('original_teacher_missing')
        possible = [
            lesson for lesson in base
            if all(len(ids.intersection(lesson['teacherIds'])) == 1 for ids in teachers)
        ]
        target = select_original(possible, set.union(*teachers), subjects, part['subgroup'])
        if target is None or target['id'] in selected:
            raise Review('original_not_uniquely_identified')
        selected[target['id']] = target
    return selected


def make_lessons(reference, rows, base, parent_id, warnings):
    original_fields = {row['original'] for row in rows}
    if len(original_fields) != 1:
        raise Review('inconsistent_original_for_continuation')
    original = original_ids(reference, base, next(iter(original_fields)))
    if not original and base:
        raise Review('addition_collides_with_base')
    if any(CANCEL.fullmatch(row['change']) for row in rows):
        if len(rows) != 1 or not original or rows[0]['room']:
            raise Review('ambiguous_cancellation')
        return [lesson for lesson in base if lesson['id'] not in original]

    preserved = [lesson for lesson in base if lesson['id'] not in original]
    replacement = []
    known_label = defaultdict(list)
    for lesson in original.values():
        if lesson['subgroup']:
            tag = ''.join(c for c in lesson['subgroup'] if c.isdecimal())
            known_label[tag].append(lesson)
    for row in rows:
        parsed = parts(row['change'], reference) if row['change'] else [dict(subject='', teachers=[], subgroup=None)]
        for part in parsed:
            subgroup = part['subgroup']
            candidates = known_label[subgroup] if subgroup and known_label[subgroup] else list(original.values())
            prior = candidates[0] if len(candidates) == 1 else None
            if part['subject']:
                _, subject = reference.unique('subject', part['subject'])
            else:
                subject = prior['subjectId'] if prior else None
            if part['teachers']:
                teachers = [reference.unique('teacher', name)[1] for name in part['teachers']]
            else:
                teachers = prior['teacherIds'] if prior else []
            if not subject or not teachers or len(teachers) != len(set(teachers)):
                raise Review('missing_or_ambiguous_lesson_fields')
            rooms, raw = [], []
            if row['room']:
                for room in ROOM_SEPARATOR.split(row['room']):
                    candidates = reference.ids('room', room)
                    if len(candidates) == 1:
                        rooms.append(next(iter(candidates)))
                    else:
                        raw.append(room)
                        warnings.append(dict(code='unresolved_room', row=row['row']))
            elif prior and (not row['change'] or not part['subject'] or not part['teachers']
                            or subject == prior['subjectId'] and teachers == prior['teacherIds']):
                rooms = prior['roomIds']
            if not subgroup and len(original) > 1 and len(parsed) > 1:
                raise Review('ambiguous_replacement_subgroup')
            label = f'{subgroup} п/гр' if subgroup else (prior['subgroup'] if prior else None)
            if subgroup and any(
                ''.join(c for c in (lesson['subgroup'] or '') if c.isdecimal()) == subgroup
                for lesson in preserved
            ):
                raise Review('replacement_overlaps_preserved_subgroup')
            lesson = dict(subjectId=subject, teacherIds=teachers, roomIds=rooms, subgroup=label)
            if raw:
                lesson['unresolvedRoomLabels'] = raw
            if any({k: v for k, v in prev.items() if k != 'id'} == lesson for prev in replacement):
                raise Review('duplicate_change')
            signature = digest(data_bytes(lesson))[:20]
            replacement.append(dict(lesson, id=f'{parent_id}:lesson:{signature}:1'))
    return preserved + replacement


def added_conflicts(base, overrides, dateslots):
    updated = {**base, **{(row['groupId'], row['slot']): row['lessons'] for row in overrides}}

    def conflicts(cells):
        by_entity = defaultdict(set)
        for (group, slot), lessons in cells.items():
            time = dateslots.get(slot)
            if time is None:
                continue
            for lesson in lessons:
                for kind in ('teacherIds', 'roomIds'):
                    for value in lesson[kind]:
                        by_entity[(kind, value)].add((time[0], time[1], group, slot))
        result = set()
        for (kind, entity), positions in by_entity.items():
            ordered = sorted(positions)
            for i, first in enumerate(ordered):
                for second in ordered[i + 1:]:
                    if second[0] >= first[1]:
                        break
                    if first[2] != second[2]:
                        result.add((kind, entity, first, second))
        return result

    return [dict(code='potential_' + kind + '_conflict', id=entity, first=a, second=b)
            for kind, entity, a, b in sorted(conflicts(updated) - conflicts(base))]


def resolve(reference, document):
    base, dateslots = reference.base_on(document)
    changes = defaultdict(list)
    warnings, issues, overrides = [], [], []
    for row in document.rows:
        try:
            group, group_id = reference.unique('group', row['group'])
            number = int(row['pair'])
            slot = f'pair:{number}'
            key = (group_id, slot)
            if slot not in dateslots or key not in base:
                raise Review('missing_base_slot')
            previous = changes[key]
            if bool(previous) != row.get('continuation', False):
                raise Review('duplicate_or_detached_slot')
            previous.append(row)
        except Review as exc:
            issues.append(dict(code=str(exc), row=row['row']))
    for (group_id, slot), rows in changes.items():
        try:
            group = reference.unique('group', rows[0]['group'])[0]
            parent = source_id('override', f'{document.date}/{group}/{slot}')
            lessons = make_lessons(reference, rows, base[group_id, slot], parent, warnings)
            overrides.append(dict(id=parent, date=str(document.date), groupId=group_id, slot=slot, lessons=lessons))
        except Review as exc:
            issue = dict(code=str(exc), row=rows[0]['row'])
            if len(rows) > 1:
                issue['rows'] = [row['row'] for row in rows]
            issues.append(issue)
    warnings.extend(added_conflicts(base, overrides, dateslots))
    return overrides, issues, warnings
