"""Experimental subject similarity; deliberately not used by the live resolver.

Scores are lexical evidence, not probabilities. Only independently confirmed
group/teacher assignments can be candidates; never infer a missing teacher.
"""
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache

from scripts.matching import ACRONYM_WORDS, FUNCTION_WORDS, context_words, typo_word
from scripts.resolve import Review

SUGGEST_THRESHOLD = 70
TRIAL_THRESHOLD = 90
TRIAL_MARGIN = 12


@dataclass(frozen=True)
class RankedSubject:
    subjectId: str
    name: str
    score: int
    rawScore: int
    aligned: bool
    eligible: bool


def ratio(a, b):
    return round(100 * SequenceMatcher(None, a, b, autojunk=False).ratio())


@lru_cache(maxsize=16384)
def evidence(printed, target):
    """Align the entire title in order. Never silently omit content words."""
    if not printed or not target or len(printed)>40 or len(target)>80:
        return None

    @lru_cache(maxsize=None)
    def walk(i,j):
        if i==len(printed):
            return () if j==len(target) else None
        if j==len(target):
            return None
        short, full = printed[i], target[j]
        choices=[]
        def add(n, score, kind):
            tail=walk(i+1,j+n)
            if tail is not None:
                choices.append(((score,kind,short),)+tail)
        if short==full:
            add(1,100,'function' if full in FUNCTION_WORDS else 'exact')
        elif short not in FUNCTION_WORDS and full not in FUNCTION_WORDS:
            if short.isalpha() and full.isalpha() and full.startswith(short):
                if len(short)>=3:
                    add(1,94 if len(short)>=4 else 88,'prefix')
                elif len(short)==2 and len(full)>=5:
                    add(1,76,'short')
            elif typo_word(short,full):
                add(1,88,'typo')
        for expansion in ACRONYM_WORDS.get(short,()):
            if target[j:j+len(expansion)]==expansion:
                add(len(expansion),95,'acronym')
        if not choices:
            return None
        def quality(path):
            scores=[s for s,k,_ in path if k!='function']
            return sum(scores)/max(1,len(scores))
        return max(choices,key=quality)

    return walk(0,0)


@lru_cache(maxsize=32768)
def lexical_scores(printed, target):
    raw=ratio(' '.join(printed),' '.join(target))
    path=evidence(printed,target)
    if path is None:
        return raw,raw,False,False
    meaningful=[(s,k,w) for s,k,w in path if k!='function']
    if not meaningful:
        return raw,raw,False,False
    score=round(sum(s for s,_,_ in meaningful)/len(meaningful))
    # Strong evidence requires sufficient text and an anchor independent of
    # fuzzy letters. Short two-letter prefixes may be displayed, not selected.
    anchor=any(k in ('exact','prefix') and len(w)>=5 for _,k,w in meaningful)
    enough=(len(meaningful)>=2 and sum(len(w) for _,_,w in meaningful)>=10 and anchor)
    eligible=(enough and sum(k=='typo' for _,k,_ in meaningful)<=2
              and not any(k=='short' for _,k,_ in meaningful))
    return score,raw,True,eligible


def rank_subjects(text, subjects):
    printed=context_words(text)
    ranked=[]
    for identity,name in subjects.items():
        score,raw,aligned,eligible=lexical_scores(printed,context_words(name))
        ranked.append(RankedSubject(identity,name,score,raw,aligned,eligible))
    return sorted(ranked,key=lambda r:(-r.score,r.subjectId))


def propose(ranked, threshold=TRIAL_THRESHOLD, margin=TRIAL_MARGIN):
    """A trial-only decision. Ties and weak structural evidence abstain."""
    if not ranked:
        return None
    best=ranked[0]
    runner=ranked[1].score if len(ranked)>1 else 0
    if not best.eligible or best.score<threshold or best.score-runner<margin:
        return None
    return best.subjectId


def assess(reference,text,semester,group,teachers,*,printed_teachers=False):
    """Keep 2.1.3 authoritative, then rank contextually supported candidates.

    Existing ambiguity/unconfirmed lexical evidence is never overridden.
    The proposed candidate is a shadow result only, never a published lesson.
    """
    try:
        baseline=reference.legacy_replacement_subject(text,semester,group,teachers,
                                               printed_teachers=printed_teachers)
    except Review as exc:
        error=str(exc)
    else:
        return dict(baseline=baseline,error=None,ranked=[],trialEligible=False)
    confirmed=bool(printed_teachers and teachers and len(set(teachers))==len(teachers)
                   and set(teachers)<=set(reference.catalog['teacher'].values()))
    if not confirmed:
        return dict(baseline=None,error=error,ranked=[],trialEligible=False)
    ids=reference.group_subjects[semester,group].intersection(
        *(reference.group_teacher_subjects[semester,group,t] for t in teachers))
    names={identity:name for name,identity in reference.catalog['subject'].items() if identity in ids}
    return dict(baseline=None,error=error,ranked=rank_subjects(text,names),
                trialEligible=error=='unknown_subject')
