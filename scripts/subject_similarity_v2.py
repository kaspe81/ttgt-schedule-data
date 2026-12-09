"""3.0.2.2 candidate only; the live resolver and shadow observer are unchanged.

Use complete ordered token alignment and independent course evidence for
substitute teachers. Compare lexical alternatives across the entire catalog
before proposing a contextual match. Neither context nor edit distance alone
can establish a subject identity.
"""
from dataclasses import dataclass
from functools import lru_cache

from scripts.matching import ACRONYM_WORDS, FUNCTION_WORDS, context_words
from scripts.subject_similarity import assess, propose

VERSION = '3.0.2.2'
DIRECT_MARGIN = 6
COURSE_MARGIN = 10
DIRECT_SCORE = 82
COURSE_SCORE = 86


@lru_cache(maxsize=131072)
def edit_distance(left, right):
    """Bounded optimal string alignment: insert/delete/substitute/transpose.

    Return 3 for all distances above 2. Token lengths are bounded by callers.
    """
    if abs(len(left)-len(right))>2:
        return 3
    previous=list(range(len(right)+1))
    older=None
    for i,a in enumerate(left,1):
        current=[i]
        for j,b in enumerate(right,1):
            value=min(previous[j]+1,current[j-1]+1,previous[j-1]+(a!=b))
            if i>=2 and j>=2 and a==right[j-2] and left[i-2]==b:
                value=min(value,older[j-2]+1)
            current.append(value)
        older,previous=previous,current
    return min(previous[-1],3)


@dataclass(frozen=True)
class Token:
    kind: str
    printed: str
    target: str
    score: int
    edits: int = 0


@lru_cache(maxsize=65536)
def token_match(short,full):
    if short==full:
        return Token('function' if full in FUNCTION_WORDS else 'exact',short,full,100)
    if (short in FUNCTION_WORDS or full in FUNCTION_WORDS or not short.isalpha()
            or not full.isalpha() or max(len(short),len(full))>80):
        return None
    if len(short)>=3 and full.startswith(short):
        return Token('prefix',short,full,92 if len(short)>=5 else 87 if len(short)==4 else 81)
    if min(len(short),len(full))<5:
        return None
    distance=edit_distance(short,full)
    if distance==1:
        return Token('edit',short,full,round(100-100/max(len(short),len(full))),1)
    if (distance==2 and len(full)>=8 and len(short)>=6
            and (short[0]==full[0] or short[-1]==full[-1])):
        return Token('edit',short,full,round(100-200/max(len(short),len(full))),2)
    return None


@lru_cache(maxsize=65536)
def alignment(printed,target):
    if not printed or not target or len(printed)>40 or len(target)>80:
        return None

    @lru_cache(maxsize=None)
    def walk(i,j):
        if i==len(printed):
            return () if j==len(target) else None
        if j==len(target):
            return None
        options=[]
        token=token_match(printed[i],target[j])
        if token:
            tail=walk(i+1,j+1)
            if tail is not None:options.append((token,)+tail)
        for expansion in ACRONYM_WORDS.get(printed[i],()):
            if target[j:j+len(expansion)]!=expansion:continue
            tail=walk(i+1,j+len(expansion))
            if tail is not None:
                options.append((Token('acronym',printed[i],' '.join(expansion),95),)+tail)
        if not options:return None
        return max(options,key=lambda path:(quality(path),-sum(t.edits for t in path)))

    return walk(0,0)


def quality(path):
    informative=[t for t in path if t.kind!='function']
    return round(sum(t.score for t in informative)/max(1,len(informative)))


def eligible(path,vocabulary,tier):
    meaningful=[t for t in path if t.kind!='function']
    if not meaningful:return False
    edits=sum(t.edits for t in meaningful)
    if edits>2:return False
    # A legitimate complete content word is not a typo just because another
    # catalog word is close. Prefixes that are real words also need review.
    if any(t.kind in ('prefix','edit') and t.printed in vocabulary for t in meaningful):
        return False
    if len(meaningful)==1:
        t=meaningful[0]
        if t.kind!='edit':return False
        minlen=(8 if tier=='course' else 6) if t.edits==1 else (11 if tier=='course' else 10)
        return (len(t.target)>=minlen
                and (t.edits==1 or (t.printed[0]==t.target[0] and t.printed[-1]==t.target[-1])))
    informative_chars=sum(len(t.printed) for t in meaningful)
    near_full=any(t.kind in ('exact','edit') and len(t.printed)>=5 for t in meaningful)
    anchor=any(t.kind in ('exact','prefix','acronym') and len(t.printed)>=4 for t in meaningful)
    if informative_chars<10 or not (near_full or anchor):
        return False
    if tier=='course':
        # The weaker timetable evidence requires a stronger lexical title,
        # not a teacher-only inference or a short all-prefix phrase.
        if informative_chars<12 or not near_full:return False
        if any(t.kind=='prefix' and len(t.printed)<4 for t in meaningful):return False
    return True


class CandidateMatcher:
    def __init__(self,reference):
        self.reference=reference
        self.names={identity:name for name,identity in reference.catalog['subject'].items()}
        self.tokens={identity:context_words(name) for identity,name in self.names.items()}
        self.vocabulary={w for words in self.tokens.values() for w in words if w not in FUNCTION_WORDS}

    def choose(self,text,term,group,teachers,*,printed_teachers=False,previous=None):
        ref=self.reference
        old=previous if previous is not None else assess(ref,text,term,group,teachers,printed_teachers=printed_teachers)
        if old['baseline'] is not None:
            return dict(subjectId=old['baseline'],method='baseline')
        old_id=propose(old['ranked']) if old['trialEligible'] else None
        if old_id is not None:
            return dict(subjectId=old_id,method='previous_hybrid')
        if old['error'] not in ('unknown_subject','unconfirmed_subject'):
            return dict(subjectId=None,method='existing_ambiguity')
        if (not printed_teachers or not teachers or len(set(teachers))!=len(teachers)
                or not set(teachers)<=set(ref.catalog['teacher'].values())
                or group not in ref.courses or ref.courses[group] is None):
            return dict(subjectId=None,method='unconfirmed_context')
        studied=ref.group_subjects[term,group]
        direct=studied.intersection(*(ref.group_teacher_subjects[term,group,t] for t in teachers))
        course=studied.intersection(*(ref.course_teacher_subjects[term,ref.courses[group],t] for t in teachers))
        if not direct and not course:
            return dict(subjectId=None,method='unconfirmed_context')
        printed=context_words(text)
        ranked=[]
        for identity,tokens in self.tokens.items():
            # Every word must be represented. An acronym can consume multiple
            # target words but no arbitrary word skipping is permitted.
            path=alignment(printed,tokens)
            if path is not None:
                ranked.append((quality(path),identity,path))
        if not ranked:
            return dict(subjectId=None,method='no_full_alignment')
        ranked.sort(key=lambda item:(-item[0],item[1]))
        score,identity,path=ranked[0]
        if identity in direct and old['error']=='unknown_subject':
            tier='direct'
        elif identity in course:
            tier='course'
        else:
            return dict(subjectId=None,method='lexical_winner_outside_context')
        if old['error']=='unconfirmed_subject':
            # Existing weak lexical evidence must agree with the new result.
            # Do not reinterpret a different discipline merely from course.
            weak=ref.contextual_subject_ids(text)
            if identity not in weak:
                return dict(subjectId=None,method='existing_evidence_conflict')
        minimum=DIRECT_SCORE if tier=='direct' else COURSE_SCORE
        margin=DIRECT_MARGIN if tier=='direct' else COURSE_MARGIN
        if (score<minimum or not eligible(path,self.vocabulary,tier)):
            return dict(subjectId=None,method='insufficient_evidence')
        # Compare *all* structurally aligned competitors, including ones
        # outside group/teacher context or ineligible for automatic selection.
        if len(ranked)>1 and score-ranked[1][0]<margin:
            return dict(subjectId=None,method='global_ambiguity')
        return dict(subjectId=identity,method=tier,score=score,
                    margin=score-ranked[1][0] if len(ranked)>1 else None)
