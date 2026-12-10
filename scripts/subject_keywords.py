"""Conservative contextual keyword evidence. Experimental 3.2.0 only.

Every meaningful printed token must be accounted for. A group and a teacher
can confirm a title, never manufacture one. No percentage threshold decides
this new fallback. Compare all catalog titles before accepting a candidate.
"""
from functools import lru_cache

from scripts.matching import (ACRONYM_WORDS, FUNCTION_WORDS, abbreviation_units,
                              context_words, match_key, words)

# Restricted expansions; these do not create or globally alias entities.
ACRONYMS = {**ACRONYM_WORDS, 'гп': (('грузовых', 'перевозок'),)}
# The Dec 10 issue exposed a catalog title truncated at the end. Consider
# this particular longer wording only if the existing catalog identity and
# independently confirmed group/teacher (or original slot) agree.
CATALOG_VARIANTS = {
    # Dec 11: confirmed against the original Friday slots and exact teachers.
    # Restrict the ambiguous initialism and truncated title to these catalog
    # identities. The matcher still compares every catalog competitor.
    match_key('Диагностика технического состояния машин'): (
        'Диагностика ТС машин',
    ),
    match_key('Основы технического обслуживания и ремонта оборудования оперативно- технологической связи на транспор'): (
        'Основы технического обслуживания и ремонта оборудования оперативно-технологической связи на транспорте',
    ),
    match_key('Управление деят-ю структурного подразделения при выпол. стр.- монтаж. работ, эксплуатации и реконстр'): (
        'Управление деятельностью структурного подразделения при выполнении строительно-монтажных работ, эксплуатации и реконструкции зданий и сооружений',
        'Управление деятельностью структурного подразделения при выполнении стр.-монтаж. работ, эксплуатации и реконструкции зданий и сооружений',
        'Управление деят-ю структурного подразделения при выпол. стр.-монтаж. работ, эксплуатации и реконструкции зданий и сооружений',
    ),
}


def units(text):
    # abbreviation_units preserves explicit contractions. Use the existing
    # dotted railway normalization for the one known form.
    import re
    return abbreviation_units(re.sub(r'(?<!\w)ж\s*\.\s*д\.?(?!\w)', 'жд', text, flags=re.I))


def direct(short, full, vocabulary):
    if short == full:
        return True
    # A complete different catalog keyword is not an abbreviation.
    return (len(short) >= 3 and short.isalpha() and full.isalpha()
            and short not in FUNCTION_WORDS and full not in FUNCTION_WORDS
            and short not in vocabulary and full.startswith(short))


def contraction(short, full):
    chunks = words(short)
    if len(chunks) != 2:
        return False
    a, b = chunks
    return (len(a) >= 2 and 1 <= len(b) <= 3 and a.isalpha()
            and b.isalpha() and full.isalpha() and full not in FUNCTION_WORDS
            and len(full) > len(a) + len(b) and full.startswith(a)
            and full.endswith(b))


def alignment(printed, target, vocabulary):
    if not printed or not target or len(printed)>50 or len(target)>100:
        return False
    @lru_cache(maxsize=None)
    def walk(i, j):
        if i == len(printed):
            return j == len(target)
        if j == len(target):
            return False
        unit = printed[i]
        chunks = words(unit)
        for span in ACRONYMS.get(unit, ()):
            if target[j:j+len(span)] == span and walk(i+1, j+len(span)):
                return True
        if contraction(unit, target[j]) and walk(i+1,j+1):
            return True
        if j+len(chunks)<=len(target) and all(
            direct(a,b,vocabulary) for a,b in zip(chunks,target[j:j+len(chunks)])
        ) and walk(i+1,j+len(chunks)):
            return True
        # A two-letter abbreviation is allowed ONLY as a declared acronym
        # or exact catalog token. No generated acronym guesses.
        return False
    informative = [w for w in printed if w not in FUNCTION_WORDS]
    # Require two content units and a substantial printed anchor.
    if len(informative)<2 or sum(map(len,informative))<10 or max(map(len,informative))<4:
        return False
    return walk(0,0)


class KeywordMatcher:
    def __init__(self, reference):
        self.reference=reference
        self.names={identity:name for name,identity in reference.catalog['subject'].items()}
        self.tokens={identity:context_words(name) for identity,name in self.names.items()}
        self.vocabulary=frozenset(w for ts in self.tokens.values() for w in ts
                                  if w.isalpha() and len(w)>=5 and w not in FUNCTION_WORDS)
        self.variants={identity:tuple(context_words(v) for v in CATALOG_VARIANTS.get(match_key(name),()))
                       for identity,name in self.names.items()}

    def candidates(self,text):
        printed=units(text)
        return {identity for identity,ts in self.tokens.items()
                if any(alignment(printed,target,self.vocabulary)
                       for target in (ts,*self.variants[identity]))}

    def choose(self,text,allowed):
        # Compare *all* catalog competitors. Context may confirm a unique
        # lexical match, but cannot silently select a conflicting discipline.
        candidates=self.candidates(text)
        if len(candidates)!=1:
            return None
        identity=next(iter(candidates))
        return identity if identity in allowed else None

    def replacement(self,text,semester,group,teachers,printed_teachers):
        if (not printed_teachers or not teachers or len(set(teachers))!=len(teachers)
                or not set(teachers)<=set(self.reference.catalog['teacher'].values())):
            return None
        allowed=self.reference.group_subjects[semester,group].intersection(
            *(self.reference.group_teacher_subjects[semester,group,t] for t in teachers))
        return self.choose(text,allowed)
