"""Resolve a replacement against the same entity IDs as the Android seed."""
from collections import Counter, defaultdict
from datetime import date
import hashlib
import json
import re
from urllib.parse import quote

from scripts.additional_teachers import TeacherReview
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
            result[-1]['printedTeachers'].append(hit[0].strip())
        else:
            result.append(dict(subject=subject, teachers=[teacher], printedTeachers=[hit[0].strip()],
                               subgroup=tags[0] if tags else None))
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
    def __init__(self, value, *, subject_mode='legacy'):
        if subject_mode not in ('legacy', 'guarded', 'keyword'):
            raise ValueError('invalid_subject_mode')
        self.subject_mode = subject_mode
        self.subject_decisions = Counter()
        self._subject_guard = None
        self._keyword_matcher = None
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
        self.courses = {group['id']: group.get('course') for group in value['groups']}
        self.group_subjects = defaultdict(set)
        self.group_teacher_subjects = defaultdict(set)
        self.course_teacher_subjects = defaultdict(set)
        for (semester, _, _, group, _), lessons in self.slots.items():
            course = self.courses[group]
            for lesson in lessons:
                subject = lesson['subjectId']
                if subject:
                    self.group_subjects[semester, group].add(subject)
                    for teacher in lesson['teacherIds']:
                        self.group_teacher_subjects[semester, group, teacher].add(subject)
                        if course is not None:
                            self.course_teacher_subjects[semester, course, teacher].add(subject)

    def candidates(self, kind, text):
        return self.matchers[kind].resolve(text).candidates

    def unique(self, kind, text):
        candidates = self.candidates(kind, text)
        if len(candidates) != 1:
            raise Review(('ambiguous_' if candidates else 'unknown_') + kind)
        return candidates[0], self.catalog[kind][candidates[0]]

    def ids(self, kind, text):
        return {self.catalog[kind][name] for name in self.candidates(kind, text)}

    def confirmed_teacher(self, text):
        match = self.matchers['teacher'].resolve(text)
        return len(match.candidates) == 1 and match.method in (
            'exact', 'format', 'homoglyph', 'alias')

    def contextual_subject_ids(self, text):
        return {self.catalog['subject'][name]
                for name in self.matchers['subject'].contextual_candidates(text)}

    def keyword_matcher(self):
        if self._keyword_matcher is None:
            from scripts.subject_keywords import KeywordMatcher
            self._keyword_matcher = KeywordMatcher(self)
        return self._keyword_matcher

    def replacement_subject(self, text, semester, group, teachers, *, printed_teachers=False):
        if self.subject_mode == 'legacy':
            return self.legacy_replacement_subject(text, semester, group, teachers,
                                                   printed_teachers=printed_teachers)
        # Import lazily to avoid a resolve -> similarity -> resolve cycle.
        # Errors are not silently downgraded to the legacy matcher.
        from scripts.subject_similarity import assess
        from scripts.subject_similarity_v3 import GuardedMatcher
        if self._subject_guard is None:
            self._subject_guard = GuardedMatcher(self)
        old = assess(self, text, semester, group, teachers, printed_teachers=printed_teachers)
        result = self._subject_guard.choose(text, semester, group, teachers,
                                           printed_teachers=printed_teachers, previous=old)
        if (self.subject_mode == 'keyword' and result['subjectId'] is None
                and old['error'] in ('unknown_subject', 'unconfirmed_subject')
                and result['method'] != 'complete_catalog_word_conflict'):
            identity = self.keyword_matcher().replacement(
                text, semester, group, teachers, printed_teachers)
            if identity is not None:
                self.subject_decisions['keyword_replacement'] += 1
                return identity
        self.subject_decisions[result['method']] += 1
        if result['subjectId'] is not None:
            return result['subjectId']
        if result['method'] == 'complete_catalog_word_conflict':
            raise Review('subject_content_conflict')
        raise Review(old['error'] or 'unknown_subject')

    def legacy_replacement_subject(self, text, semester, group, teachers, *, printed_teachers=False):
        candidates = self.ids('subject', text)
        if not candidates and printed_teachers and teachers:
            # A shortened title without a long exact word is only eligible
            # when the actual group studies it with every printed teacher.
            # Do not infer a subject from the teacher alone or from similarity.
            weak = self.contextual_subject_ids(text)
            supported = weak.intersection(
                *(self.group_teacher_subjects[semester, group, t] for t in teachers))
            if len(supported) == 1:
                return next(iter(supported))
            if weak:
                raise Review('ambiguous_subject' if len(supported) > 1 else 'unconfirmed_subject')
        if len(candidates) > 1 and teachers:
            studied = candidates & self.group_subjects[semester, group]
            in_group = studied.intersection(*(self.group_teacher_subjects[semester, group, t] for t in teachers))
            if len(in_group) == 1:
                return next(iter(in_group))
            course = self.courses[group]
            in_course = studied.intersection(*(self.course_teacher_subjects[semester, course, t] for t in teachers))
            if len(in_course) == 1:
                return next(iter(in_course))
        if len(candidates) != 1:
            raise Review('ambiguous_subject' if candidates else 'unknown_subject')
        return next(iter(candidates))

    def semester_on(self, day):
        active = [s for s in self.semesters if s['from'] <= str(day) <= s['through']]
        if len(active) != 1:
            raise Review('date_outside_semester')
        return active[0]

    def base_on(self, document):
        term = self.semester_on(document.date)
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
            # A printed subject alone confirms the target only when the cell
            # has one lesson and its exact subject can be independently verified.
            match = reference.matchers['subject'].resolve(part['subject'])
            if (len(base) != 1 or part['subgroup'] or match.value is None
                    or match.method not in ('exact', 'format', 'homoglyph')
                    or base[0]['subjectId'] != reference.catalog['subject'][match.value]):
                raise Review('original_teacher_missing')
            target = base[0]
        else:
            possible = [
                lesson for lesson in base
                if all(len(ids.intersection(lesson['teacherIds'])) == 1 for ids in teachers)
            ]
            if not subjects and all(reference.confirmed_teacher(name) for name in part['teachers']):
                subjects = reference.contextual_subject_ids(part['subject'])
            target = select_original(possible, set.union(*teachers), subjects, part['subgroup'])
            if (target is None and not subjects and reference.subject_mode == 'keyword'
                    and all(reference.confirmed_teacher(name) for name in part['teachers'])):
                # The exact date/week/group/pair and printed teacher are
                # independently confirmed. Do not repair wrong pair numbers.
                allowed = {lesson['subjectId'] for lesson in possible}
                identity = reference.keyword_matcher().choose(part['subject'], allowed)
                if identity is not None:
                    target = select_original(possible, set.union(*teachers), {identity}, part['subgroup'])
                    if target is not None:
                        reference.subject_decisions['keyword_original'] += 1
        if target is None or target['id'] in selected:
            raise Review('original_not_uniquely_identified')
        selected[target['id']] = target
    return selected


def make_lessons(reference, rows, base, parent_id, warnings, semester, group, teacher_from_sheet):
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
            if part['teachers']:
                teachers = [
                    teacher_from_sheet(name, printed, row)
                    for name, printed in zip(part['teachers'], part['printedTeachers'], strict=True)
                ]
            else:
                teachers = prior['teacherIds'] if prior else []
            if part['subject']:
                # Weak matching requires unambiguous teachers explicitly
                # present in the sheet, not merely inherited from the old pair.
                printed_teachers = bool(part['teachers']) and all(
                    reference.confirmed_teacher(name)
                    for name in part['teachers'])
                subject = reference.replacement_subject(
                    part['subject'], semester, group, teachers,
                    printed_teachers=printed_teachers)
            else:
                subject = prior['subjectId'] if prior else None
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


def original_pair_candidates(reference, base, dateslots, group, slot, rows):
    """Suggest, never apply, a different pair for a failed original match."""
    fields = {row['original'] for row in rows}
    if len(fields) != 1 or not next(iter(fields)).strip():
        return []
    field = next(iter(fields))
    try:
        parsed = parts(field, reference)
    except Review:
        return []
    # Only independently confirmed printed subject and teacher identities.
    # Do not suggest a different pair on the basis of fuzzy similarity.
    if not parsed or any(
        not part['teachers'] or not all(reference.confirmed_teacher(name) for name in part['teachers'])
        or reference.matchers['subject'].resolve(part['subject']).method not in
        ('exact', 'format', 'homoglyph', 'alias')
        for part in parsed
    ):
        return []
    result = []
    for (group_id, other), lessons in base.items():
        if (group_id != group or other == slot or other not in dateslots
                or not re.fullmatch(r'pair:[1-9]\d*', other) or not lessons):
            continue
        try:
            if original_ids(reference, lessons, field):
                result.append(int(other.split(':')[1]))
        except Review:
            continue
    return sorted(set(result))


def review_details(reference, rows, issues):
    """Bounded snippets of the public sheet, never private timetable cells."""
    by_number = {row['row']: row for row in rows}
    details = []
    for issue in issues[:100]:
        numbers = issue.get('rows', [issue.get('row')])
        for number in numbers[:10]:
            row = by_number.get(number)
            if row is None:
                continue
            item = dict(row=number, group=row['group'], pair=row['pair'],
                        code=issue['code'], subjects=[])
            if issue['code'] == 'original_pair_mismatch':
                item['candidatePairs'] = issue['candidatePairs']
                item['rowSha256'] = digest(data_bytes(row))
            if issue['code'] in ('unknown_subject', 'ambiguous_subject',
                                 'unconfirmed_subject', 'subject_content_conflict', 'original_not_uniquely_identified', 'original_pair_mismatch'):
                for field in ('original', 'change'):
                    if CANCEL.fullmatch(row[field]):
                        continue
                    try:
                        parsed = parts(row[field], reference)
                    except Review:
                        continue
                    for part in parsed[:10]:
                        printed = part['subject']
                        if not printed:
                            continue
                        matcher = reference.matchers['subject']
                        match = matcher.resolve(printed)
                        names = match.candidates or matcher.contextual_candidates(printed)
                        item['subjects'].append(dict(field=field, printed=printed[:250],
                                                     candidates=list(names[:10])))
            details.append(item)
    return details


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


def resolve(reference, document, teacher_from_sheet=None):
    if teacher_from_sheet is None:
        def teacher_from_sheet(name, _printed, _row):
            return reference.unique('teacher', name)[1]
    base, dateslots = reference.base_on(document)
    semester = reference.semester_on(document.date)['id']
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
            lessons = make_lessons(reference, rows, base[group_id, slot], parent, warnings,
                                   semester, group_id, teacher_from_sheet)
            overrides.append(dict(id=parent, date=str(document.date), groupId=group_id, slot=slot, lessons=lessons))
        except (Review, TeacherReview) as exc:
            issue = dict(code=str(exc), row=rows[0]['row'])
            if str(exc) == 'original_not_uniquely_identified':
                pairs = original_pair_candidates(reference, base, dateslots, group_id, slot, rows)
                if pairs:
                    issue.update(code='original_pair_mismatch', candidatePairs=pairs)
            if len(rows) > 1:
                issue['rows'] = [row['row'] for row in rows]
            issues.append(issue)
    if reference.subject_mode == 'keyword':
        from scripts.cancellation_context import retry_cancellations
        overrides, issues = retry_cancellations(reference, document, changes, base,
                                                   overrides, issues, semester)
    warnings.extend(added_conflicts(base, overrides, dateslots))
    return overrides, issues, warnings
