"""Resolve a replacement against the baseline directory without inventing entries."""
from collections import Counter, defaultdict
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


# All relaxed matches are candidates only. resolve.py independently confirms
# the printed teacher and the group's current semester (or the original slot).
# No arbitrary initialism generation, word omission, or global fuzzy ranking.
ACRONYM_EXPANSIONS = {
    'обзр': ('основы безопасности и защиты родины',),
    'ит': ('информационные технологии', 'информационных технологий'),
    'пд': ('профессиональной деятельности', 'профессиональная деятельность',
           'проф деятельности'),
    'нк': ('неразрушающего контроля', 'неразрушающий контроль'),
    'то': ('техническое обслуживание', 'технического обслуживания',
           'техническому обслуживанию'),
    'жд': ('железнодорожный', 'железнодорожная', 'железнодорожное',
           'железнодорожного', 'железнодорожной', 'железнодорожном',
           'железных дорог', 'железная дорога'),
    'эпс': ('электроподвижной состав', 'электроподвижного состава'),
    'пм': ('путевые машины', 'путевых машин'),
    'асужт': ('автоматизированные системы управления на железнодорожном транспорте',
              'автоматизированные системы управления железнодорожным транспортом'),
    'сцб': ('сигнализации централизации и блокировки',),
    'жат': ('железнодорожной автоматики и телемеханики',
            'железнодорожная автоматика и телемеханика'),
}
ACRONYM_WORDS = {key: tuple(tuple(value.split()) for value in values)
                 for key, values in ACRONYM_EXPANSIONS.items()}
# Archive-derived lexical proposals, not unconditional aliases. A target must
# exist in the actual catalog and pass the same independent context check.
CONTEXTUAL_SPELLINGS = {
    # 9 December 2026: confirmed against the ES-2-1 semester assignment.
    'то и ремонт оборуд эл подст и сетей': (
        'Техническое обслуживание и ремонт оборудования электрических подстанций и сетей',),
    'иностр язык': ('Иностранный язык',),
    'иностран язык': ('Иностранный язык',),
    'ин яз': ('Иностранный язык',),
    'технология нк рельсов': ('Технология неразрушающего контроля рельсов',),
    'ит в пд': ('Информационные технологии в профессиональной деятельности',
                'Информационные технологии в проф.деятельности'),
    'обзр': ('Основы безопасности и защиты Родины',),
    'механическая часть эпс': ('ЭПС. Механическая часть',),
    'уст-во и то электрич подстанций': (
        'Устройство и техническое обслуживание электрических подстанций',
        'Устройство и техническое обслуживание электротехнических подстанций'),
    'тех экспл ж.д пути и сооружений': (
        'Техническая эксплуатация железнодорожного пути и сооружений',),
    'слесарь по ремонту пм и механизм': (
        'Слесарь по ремонту путевых машин и механизмов',),
}
OPTIONAL_SUFFIXES = frozenset({
    ('по', 'видам', 'транспорта'),
    ('по', 'видам', 'подвижного', 'состава'),
    ('по', 'видам', 'пс'),
})


def context_words(text):
    # Explicitly recognized printed dotted form, not arbitrary token joining.
    return words(re.sub(r'(?<!\w)ж\s*\.\s*д\.?(?!\w)', 'жд', text, flags=re.I))


def prefix_word(short, full, minimum=3):
    return short == full or (
        len(short) >= minimum and short.isalpha() and full.isalpha()
        and short not in FUNCTION_WORDS and full not in FUNCTION_WORDS
        and full.startswith(short)
    )


def one_edit(left, right):
    """Exactly one insertion/deletion/substitution/adjacent transposition."""
    if left == right or abs(len(left) - len(right)) > 1:
        return False
    if len(left) == len(right):
        diff = [i for i, (a, b) in enumerate(zip(left, right, strict=True)) if a != b]
        return len(diff) == 1 or (
            len(diff) == 2 and diff[1] == diff[0] + 1
            and left[diff[0]] == right[diff[1]] and left[diff[1]] == right[diff[0]])
    if len(left) > len(right):
        left, right = right, left
    return any(right[:i] + right[i+1:] == left for i in range(len(right)))


def typo_word(short, full):
    if (min(len(short), len(full)) < 5 or not short.isalpha() or not full.isalpha()
            or short in FUNCTION_WORDS or full in FUNCTION_WORDS):
        return False
    if one_edit(short, full):
        return True
    # A single typo inside a substantial prefix, never a two-letter stem.
    return len(short) >= 6 and len(full) >= len(short) + 3 and any(
        one_edit(short, full[:size])
        for size in (len(short)-1, len(short), len(short)+1)
    )


def matches_contextual_typo(printed, target):
    if len(printed) != len(target) or not printed:
        return False
    if len(printed) == 1:
        return min(len(printed[0]), len(target[0])) >= 8 and one_edit(printed[0], target[0])
    errors = 0
    anchor = False
    for short, full in zip(printed, target, strict=True):
        if prefix_word(short, full):
            anchor |= short == full and len(short) >= 5 and short.isalpha()
        elif typo_word(short, full):
            errors += 1
        else:
            return False
    return errors == 1 and anchor


def matches_two_word_shortening(printed, target):
    return (len(printed) == len(target) == 2
            and all(len(word) >= 3 and word.isalpha()
                    and word not in FUNCTION_WORDS for word in printed)
            and sum(map(len, printed)) >= 8 and max(map(len, printed)) >= 5
            and all(prefix_word(short, full) for short, full in zip(printed, target, strict=True)))


def matches_acronyms(printed, target):
    if not printed or not target or len(printed) > 40 or len(target) > 80:
        return False
    @lru_cache(maxsize=None)
    def aligned(i, j, expanded):
        if i == len(printed):
            return j == len(target) and expanded
        if j == len(target):
            return False
        token = printed[i]
        # Expand only an explicitly listed abbreviation. No skipped words.
        for phrase in ACRONYM_WORDS.get(token, ()):
            if target[j:j+len(phrase)] == phrase and aligned(i+1, j+len(phrase), True):
                return True
        return prefix_word(token, target[j]) and aligned(i+1, j+1, expanded)
    return aligned(0, 0, False)


def matches_reordered(printed, target):
    # No fuzzy permutation, and no changing grammatical relationships.
    return (len(printed) == len(target) >= 3 and printed != target
            and not any(word in FUNCTION_WORDS for word in printed)
            and sum(len(word) >= 5 for word in printed) >= 2
            and Counter(printed) == Counter(target))


def matches_optional_suffix(printed, title):
    # Only an explicitly approved parenthetical qualifier at the end of an
    # existing title may be absent. Never drop arbitrary content words.
    match = re.fullmatch(r'(.*?)\s*\(([^()]*)\)\s*', title)
    if not match or context_words(match[2]) not in OPTIONAL_SUFFIXES:
        return False
    stem = context_words(match[1])
    if len(printed) != len(stem) or len(printed) < 2:
        return False
    return (printed == stem
            or matches_two_word_shortening(printed, stem)
            or matches_contextual_abbreviation(printed, stem)
            or matches_abbreviation(printed, stem))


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
        self._context_words = {}
        for name in sorted(self._names):
            key = match_key(name)
            self._keys[key].append(name)
            self._folded[key.translate(HOMOGLYPHS)].add(name)
            tokens = words(name) if subject else ()
            if len(tokens) > 1:
                self._subject_words[name] = tokens
            if subject and tokens:
                self._context_words[name] = context_words(name)
        for text, targets in aliases.items():
            key = match_key(text)
            if (not key or key in self._aliases or not targets or
                    len(set(targets)) != len(targets) or not set(targets) <= self._names):
                raise ValueError(f'Некорректное эталонное соответствие: {text!r}')
            self._aliases[key] = tuple(targets)
            self._folded_aliases[key.translate(HOMOGLYPHS)].update(targets)

    def contextual_candidates(self, text):
        printed = context_words(text)
        if not printed:
            return ()
        # Collect every plausible candidate before the independent timetable
        # check; a weaker method must never hide an ambiguity in another.
        proposals = {match_key(target) for variant, targets in CONTEXTUAL_SPELLINGS.items()
                     if match_key(variant) == match_key(text) for target in targets}
        return tuple(name for name, tokens in self._context_words.items()
                     if (match_key(name) in proposals
                         or matches_contextual_abbreviation(printed, tokens)
                         or matches_two_word_shortening(printed, tokens)
                         or matches_acronyms(printed, tokens)
                         or matches_contextual_typo(printed, tokens)
                         or matches_reordered(printed, tokens)
                         or matches_optional_suffix(printed, name)))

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
