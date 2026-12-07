"""Resolve a replacement against the baseline directory without inventing entries."""
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
import re
import unicodedata

HOMOGLYPHS = str.maketrans('abcehkmoptxy', 'авсенкмортху')


def match_key(text):
    return ''.join(
        char for char in unicodedata.normalize('NFKC', text).casefold()
        if char.isalnum()
    )


def words(text):
    normalized = unicodedata.normalize('NFKC', text).casefold().translate(HOMOGLYPHS)
    return tuple(re.findall(r'[^\W_]+', normalized))


def abbreviation_units(text):
    normalized = unicodedata.normalize('NFKC', text).casefold().translate(HOMOGLYPHS)
    return tuple(re.findall(r'[^\W_]+(?:[-‐‑–][^\W_]+)?', normalized))


def matches_abbreviation(units, target):
    if len(target) < len(units) or len(target) > 2 * len(units):
        return False
    min_prefix = 2 if len(target) >= 3 else 3

    def word_matches(short, full):
        return short == full or (short.isalpha() and len(short) >= min_prefix and full.startswith(short))

    @lru_cache(maxsize=None)
    def aligned(unit_index, target_index, exact_anchor):
        if unit_index == len(units):
            return target_index == len(target) and exact_anchor
        if target_index == len(target):
            return False
        tokens = words(units[unit_index])
        first = target[target_index]
        if target_index + len(tokens) <= len(target):
            span = target[target_index:target_index + len(tokens)]
            if all(word_matches(short, full) for short, full in zip(tokens, span, strict=True)):
                anchor = any(short == full and len(short) >= 5 and short.isalpha()
                             for short, full in zip(tokens, span, strict=True))
                if aligned(unit_index + 1, target_index + len(tokens), exact_anchor or anchor):
                    return True
        # A printed contraction such as «пр-ва» spells both ends of a
        # single word. A short hyphenated compound can still match two words.
        if len(tokens) == 2:
            left, right = tokens
            if (2 <= len(left) <= 3 and 2 <= len(right) <= 3
                    and left.isalpha() and right.isalpha()
                    and len(first) > len(left) + len(right)
                    and first.startswith(left) and first.endswith(right)):
                return aligned(unit_index + 1, target_index + 1, exact_anchor)
        return False

    return len(units) >= 2 and aligned(0, 0, False)

# The weaker matcher is deliberately separate from resolve(): callers must
# independently confirm the result against the timetable and printed teacher.
FUNCTION_WORDS = frozenset('в во на и по с со к ко от до для из за о об у над под при без'.split())


def matches_contextual_abbreviation(printed, target):
    if len(printed) != len(target):
        return False
    informative = [short for short, full in zip(printed, target, strict=True)
                   if full not in FUNCTION_WORDS]
    # At least three informative words, ten printed characters and one
    # substantial anchor (a prefix is enough here). No dropped/reordered words.
    if len(informative) < 3 or sum(map(len, informative)) < 10 or max(map(len, informative)) < 4:
        return False
    return all(short == full or (
        full not in FUNCTION_WORDS and short not in FUNCTION_WORDS
        and len(short) >= 2 and short.isalpha() and full.isalpha()
        and full.startswith(short)
    ) for short, full in zip(printed, target, strict=True))


@dataclass(frozen=True)
class Match:
    candidates: tuple[str, ...]
    method: str

    @property
    def value(self):
        return self.candidates[0] if len(self.candidates) == 1 else None


class ReferenceMatcher:
    def __init__(self, names, aliases, *, teacher=False, subject=False):
        self._names = frozenset(names)
        self._keys = defaultdict(list)
        self._aliases = {}
        self._folded = defaultdict(set)
        self._folded_aliases = defaultdict(set)
        self._teacher = teacher
        self._subject_words = {}
        for name in sorted(self._names):
            key = match_key(name)
            self._keys[key].append(name)
            self._folded[key.translate(HOMOGLYPHS)].add(name)
            tokens = words(name) if subject else ()
            if len(tokens) > 1:
                self._subject_words[name] = tokens
        for text, targets in aliases.items():
            key = match_key(text)
            if (not key or key in self._aliases or not targets or
                    len(set(targets)) != len(targets) or not set(targets) <= self._names):
                raise ValueError(f'Некорректное эталонное соответствие: {text!r}')
            self._aliases[key] = tuple(targets)
            self._folded_aliases[key.translate(HOMOGLYPHS)].update(targets)

    def contextual_candidates(self, text):
        printed = words(text)
        return tuple(name for name, tokens in self._subject_words.items()
                     if matches_contextual_abbreviation(printed, tokens))

    def resolve(self, text):
        if text in self._names:
            return Match((text,), 'exact')
        key = match_key(text)
        formatted = tuple(self._keys.get(key, ()))
        if len(formatted) == 1:
            return Match(formatted, 'format')
        if key in self._aliases:
            return Match(self._aliases[key], 'alias')
        if formatted:
            return Match(formatted, 'format')
        folded = key.translate(HOMOGLYPHS)
        for directory in (self._folded, self._folded_aliases):
            if directory.get(folded):
                return Match(tuple(sorted(directory[folded])), 'homoglyph')
        if self._subject_words:
            # Verified wording in the 2026-12-08 replacement sheet (В-2-1, pair 3).
            # Only resolve to an existing canonical subject; never relax the
            # general abbreviation matcher or override the reference aliases.
            if key == match_key('Ин яз в проф деятельн'):
                targets = tuple(self._keys.get(match_key('Иностранный язык в проф.деятельности'), ()))
                if targets:
                    return Match(targets, 'verified_subject_alias')
            units = abbreviation_units(text)
            names = tuple(name for name, tokens in self._subject_words.items()
                          if matches_abbreviation(units, tokens))
            if names:
                return Match(names, 'subject_abbreviation')
        if self._teacher and len(key) >= 7:
            # One substituted letter in a surname and identical initials.
            names = tuple(
                name for candidate, names in self._keys.items()
                if len(candidate) == len(key) and candidate[-2:] == key[-2:]
                and sum(a != b for a, b in zip(candidate[:-2], key[:-2])) == 1
                for name in names
            )
            if names:
                return Match(names, 'surname_typo')
        return Match((), 'unknown')


def select_original(lessons, teacher_ids, subject_ids, subgroup):
    candidates = [
        lesson for lesson in lessons
        if subject_ids.intersection([lesson['subjectId']])
        and teacher_ids.intersection(lesson['teacherIds'])
    ]
    if subgroup is not None:
        explicit = [
            lesson for lesson in candidates
            if (label := lesson['subgroup']) is not None
            and ''.join(char for char in label if char.isdecimal()) == subgroup
        ]
        candidates = explicit or [lesson for lesson in candidates if lesson['subgroup'] is None]
    return candidates[0] if len(candidates) == 1 else None
