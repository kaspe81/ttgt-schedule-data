"""Track teacher identities supported by a validated official replacement sheet."""
import hashlib
import re

from scripts.matching import HOMOGLYPHS, match_key

PREFIX = 'ttgt:teacher-extra:'
NAME = re.compile(r'[А-ЯЁ][а-яё]{2,}(?:-[А-ЯЁ][а-яё]{1,})* [А-ЯЁ]\.[А-ЯЁ]\.')
DIRECTORY_FORMAT = 1


class TeacherReview(ValueError):
    pass


def extra_id(name):
    return PREFIX + hashlib.sha256(match_key(name).encode()).hexdigest()


def near_spelling(left, right):
    """Flag plausible mistakes rather than registering a second person."""
    a, b = left[:-2], right[:-2]
    initials_a, initials_b = left[-2:], right[-2:]
    if a == b:
        return sum(x != y for x, y in zip(initials_a, initials_b)) <= 1
    if initials_a != initials_b:
        return False
    if len(a) == len(b):
        differences = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
        return len(differences) == 1 or (
            len(differences) == 2 and differences[1] == differences[0] + 1
            and a[differences[0]] == b[differences[1]] and a[differences[1]] == b[differences[0]]
        )
    shorter, longer = sorted((a, b), key=len)
    return len(longer) == len(shorter) + 1 and any(
        longer[:i] + longer[i + 1:] == shorter for i in range(len(longer))
    )


class TeacherDirectory:
    def __init__(self, value=None):
        value = value if value is not None else {'formatVersion': DIRECTORY_FORMAT, 'teachers': []}
        if value['formatVersion'] != DIRECTORY_FORMAT:
            raise ValueError('unsupported_teacher_directory')
        self.entries = {}
        for record in value['teachers']:
            identity = record['id']
            if (not NAME.fullmatch(record['name']) or identity != extra_id(record['name'])
                    or identity in self.entries or not record['sources']):
                raise ValueError('invalid_additional_teacher')
            self.entries[identity] = dict(record, sources=list(record['sources']))

    def as_state(self):
        return {'formatVersion': DIRECTORY_FORMAT,
                'teachers': [self.entries[identity] for identity in sorted(self.entries)]}

    def public_records(self, identities=None):
        return [
            {key: record[key] for key in ('id', 'name', 'mergedInto') if key in record}
            for identity, record in sorted(self.entries.items())
            if identities is None or identity in identities
        ]

    def validate_targets(self, reference):
        base_ids = set(reference.catalog['teacher'].values())
        if set(self.entries) & base_ids:
            raise ValueError('teacher_id_collides_with_reference')
        for record in self.entries.values():
            if 'mergedInto' in record and record['mergedInto'] not in base_ids:
                raise ValueError('unknown_teacher_merge_target')

    def confirm_merge(self, identity, target, reference):
        if target not in reference.catalog['teacher'].values():
            raise ValueError('unknown_teacher_merge_target')
        record = self.entries[identity]
        if record.get('mergedInto', target) != target:
            raise ValueError('teacher_already_merged')
        record['mergedInto'] = target

    def replacement_id(self, reference, name, printed_name, source):
        matcher = reference.matchers['teacher']
        base = reference.catalog['teacher']
        match = matcher.resolve(name)
        key = match_key(name).translate(HOMOGLYPHS)
        exact_extra = [
            record for record in self.entries.values()
            if key == match_key(record['name']).translate(HOMOGLYPHS)
        ]
        if match.candidates and match.method != 'surname_typo':
            candidates = {base[candidate] for candidate in match.candidates}
            candidates.update(record.get('mergedInto', record['id']) for record in exact_extra)
            if len(candidates) != 1:
                raise TeacherReview('ambiguous_teacher')
            return next(iter(candidates))
        if exact_extra:
            if len(exact_extra) != 1:
                raise TeacherReview('ambiguous_teacher')
            record = exact_extra[0]
            self.add_source(record, printed_name, source)
            return record.get('mergedInto', record['id'])

        probable = {identity for candidate, identity in base.items()
                    if near_spelling(key, match_key(candidate).translate(HOMOGLYPHS))}
        probable.update(record.get('mergedInto', record['id']) for record in self.entries.values()
                        if near_spelling(key, match_key(record['name']).translate(HOMOGLYPHS)))
        if len(probable) > 1 or len(match.candidates) > 1:
            raise TeacherReview('ambiguous_teacher')
        if match.value and (not probable or probable == {base[match.value]}):
            return base[match.value]
        if probable:
            raise TeacherReview('possible_teacher_typo')
        if not NAME.fullmatch(name):
            raise TeacherReview('unconfirmed_teacher_spelling')

        identity = extra_id(name)
        if identity in base.values():
            raise TeacherReview('teacher_id_collides_with_reference')
        record = {'id': identity, 'name': name, 'sources': []}
        self.add_source(record, printed_name, source)
        self.entries[identity] = record
        return identity

    @staticmethod
    def add_source(record, printed_name, source):
        evidence = {**source, 'printedName': printed_name}
        if evidence not in record['sources']:
            record['sources'].append(evidence)
