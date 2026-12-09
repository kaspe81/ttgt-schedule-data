"""3.0.2.3 experimental guard on *every* proposed replacement subject.

An existing complete catalog word must not be silently corrected into another
word or treated as an abbreviation merely because the same teacher teaches
a similar title. Explicit verified mappings keep their authority.
Used only through the explicit guarded replacement-subject mode.
"""
from collections import Counter

from scripts.matching import (CONTEXTUAL_SPELLINGS, FUNCTION_WORDS, context_words,
                              match_key)
from scripts.subject_similarity import assess
from scripts.subject_similarity_v2 import CandidateMatcher

VERSION='3.0.2.3'
TRUSTED=frozenset(('exact','format','homoglyph','alias','verified_subject_alias'))


class GuardedMatcher:
    def __init__(self,reference):
        self.reference=reference
        self.candidate=CandidateMatcher(reference)
        self.names=self.candidate.names
        self.tokens=self.candidate.tokens
        self.vocabulary={w for ws in self.tokens.values() for w in ws
                         if w.isalpha() and len(w)>=5 and w not in FUNCTION_WORDS}
        self.explicit={match_key(text):{match_key(name) for name in targets}
                       for text,targets in CONTEXTUAL_SPELLINGS.items()}

    def protect(self,text,selected):
        if selected is None:return None
        name=self.names[selected]
        match=self.reference.matchers['subject'].resolve(text)
        if match.method in TRUSTED and name in match.candidates:
            return None
        # Contextual dictionary entries are already validated by the resolver;
        # this exception does not itself select an identity or bypass context.
        if match_key(name) in self.explicit.get(match_key(text),()):
            return None
        printed=context_words(text)
        # Compare multiplicities as well as membership, e.g. a meaningful
        # word duplicated in place of another. Reordering the same complete
        # words is not itself a semantic substitution.
        excess=Counter(printed)-Counter(self.tokens[selected])
        if any(word in self.vocabulary for word in excess):
            return 'complete_catalog_word_conflict'
        return None

    def choose(self,text,term,group,teachers,*,printed_teachers=False,previous=None):
        old=previous if previous is not None else assess(
            self.reference,text,term,group,teachers,printed_teachers=printed_teachers)
        result=self.candidate.choose(text,term,group,teachers,
                     printed_teachers=printed_teachers,previous=old)
        conflict=self.protect(text,result['subjectId'])
        if conflict:
            return dict(subjectId=None,method=conflict,
                        blockedMethod=result['method'])
        return result
