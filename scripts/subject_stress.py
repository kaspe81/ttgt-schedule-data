"""Deterministic, labeled subject-only benchmark; never used by publication.

Mutation provenance determines the label, not a result of the matcher.
The historical reference (including its aliases) is read-only.
"""
import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import random
import re
import unicodedata

from scripts.matching import FUNCTION_WORDS, HOMOGLYPHS, OPTIONAL_SUFFIXES, context_words, match_key
from scripts.resolve import Reference, data_bytes, digest
from scripts.subject_similarity import assess, propose, TRIAL_THRESHOLD, TRIAL_MARGIN

SEED = 20261209
QUOTAS = {
    'single_deletion':1000, 'transposition':1000, 'double_deletion':1000,
    'prefix':1000, 'prefix_typo':1000, 'homoglyph':1000,
    'substitute_teacher':1000, 'foreign_word':2000, 'missing_content_word':1000,
}
NEGATIVE = frozenset(('foreign_word','missing_content_word'))
PROFILES = [(t,m) for t in (70,80,85,90,95) for m in (5,10,12,15)]
# These invented words do not occur in the catalog; replace rather than append.
FOREIGN = ('квантография','биокристаллография','нейрофракталистика',
           'астроминералогия','палеокибернетика','хроматодинамика')
LATIN = dict(zip('авсенкмортху','abcehkmoptxy'))


@dataclass(frozen=True)
class Case:
    family: str
    split: str
    term: str
    group: str
    teacher: str
    text: str
    source: str
    expected: str | None

    def input_key(self):
        return self.term,self.group,self.teacher,unicodedata.normalize('NFKC',self.text).casefold()


def folded(text):
    return match_key(text).translate(HOMOGLYPHS)


def stable(value):
    return digest(data_bytes(value))


def partition(title):
    # All aliases in spelling-equivalent canonical titles go to the same fold.
    return 'holdout' if int(stable([SEED,folded(title)])[:8],16)%10<3 else 'calibration'


def variants(title):
    """Finite, transparent operations, with source identity retained."""
    words=list(context_words(title))
    meaningful=[i for i,w in enumerate(words) if w.isalpha() and w not in FUNCTION_WORDS and len(w)>=4]
    def emit(family, values):
        return family,' '.join(values)
    for i in meaningful:
        w=words[i]
        for j in range(1,len(w)-1):
            a=words.copy();a[i]=w[:j]+w[j+1:]
            yield emit('single_deletion',a)
            if w[j]!=w[j+1]:
                a=words.copy();a[i]=w[:j]+w[j+1]+w[j]+w[j+2:]
                yield emit('transposition',a)
        if len(w)>=7:
            for j in range(1,len(w)-3):
                a=words.copy();a[i]=w[:j]+w[j+1:-2]+w[-1]
                yield emit('double_deletion',a)
        if len(meaningful)>=2 and len(w)>=6:
            for size in (3,4,5):
                if size>=len(w):continue
                a=words.copy();a[i]=w[:size]
                yield emit('prefix',a)
                for k in meaningful:
                    if k==i or len(words[k])<5:continue
                    a2=a.copy();a2[k]=a2[k][:2]+a2[k][3:]
                    yield emit('prefix_typo',a2)
        for word in FOREIGN:
            a=words.copy();a[i]=word
            yield emit('foreign_word',a)
        # Delete an actual informative word, not a grammatical particle
        # or a known optional trailing parenthetical qualifier.
        if len(meaningful)>=3:
            a=words.copy();del a[i]
            if not (tuple(words[-3:]) in OPTIONAL_SUFFIXES and i>=len(words)-3):
                yield emit('missing_content_word',a)
            # Omissions may also remove two distinct substantive words.
            # Require at least two surviving substantive words and do not
            # remove the recognized optional parenthetical qualifiers.
            if len(meaningful)>=4:
                for j in meaningful:
                    if j<=i:continue
                    if tuple(words[-3:]) in OPTIONAL_SUFFIXES and j>=len(words)-3:continue
                    yield emit('missing_content_word',[v for k,v in enumerate(words) if k not in (i,j)])
    for i,j in enumerate(meaningful):
        for k in meaningful[i+1:]:
            a=words.copy()
            a[j]=a[j][:2]+a[j][3:]
            a[k]=a[k][:2]+a[k][3:]
            yield emit('double_deletion',a)
    # Keep punctuation/case in the original, replace one Cyrillic glyph
    # by its visually identical Latin glyph (possibly inside one-word titles).
    for i,c in enumerate(title):
        if c in LATIN:
            yield 'homoglyph',title[:i]+LATIN[c]+title[i+1:]
    # A few combinations of two homoglyphs, including long titles.
    indices=[i for i,c in enumerate(title) if c in LATIN]
    for i,j in zip(indices[::2],indices[1::2]):
        a=list(title);a[i]=LATIN[a[i]];a[j]=LATIN[a[j]]
        yield 'homoglyph',''.join(a)


def generate(reference, quotas=QUOTAS):
    names={v:k for k,v in reference.catalog['subject'].items()}
    assignments=defaultdict(set)
    course_teachers=defaultdict(set)
    for (term,group,teacher),ids in sorted(reference.group_teacher_subjects.items()):
        for subject in sorted(ids):
            assignments[subject].add((term,group,teacher))
            course_teachers[term,reference.courses[group],subject].add(teacher)
    exact=defaultdict(set)
    for identity,name in names.items():
        exact[folded(name)].add(identity)
    # Construct collision labels independently of any matcher. A corrupted
    # spelling shared by different canonical identities is excluded rather
    # than assuming the generator's chosen source is uniquely recoverable.
    positive=defaultdict(set)
    generated={}
    for identity,title in sorted(names.items()):
        items=sorted(set(variants(title)))
        generated[identity]=items
        for family,text in items:
            if family not in NEGATIVE:
                positive[folded(text)].add(identity)
    alias_keys=set()
    # Existing explicit aliases are trusted alternate spellings; an invented
    # negative must not coincide with one. Their contents are never logged.
    matcher=reference.matchers['subject']
    alias_keys.update(k.translate(HOMOGLYPHS) for k in matcher._aliases)
    for foreign in FOREIGN:
        if any(foreign in context_words(name) for name in names.values()):
            raise ValueError('negative marker unexpectedly exists in catalog')
    pools=defaultdict(list)
    for identity in sorted(assignments):
        title=names[identity];split=partition(title)
        real=sorted(assignments[identity])
        alternate=set()
        for term,group,_ in real:
            for teacher in course_teachers[term,reference.courses[group],identity]:
                if (term,group,teacher) not in assignments[identity]:
                    alternate.add((term,group,teacher))
        alternate=sorted(alternate)
        for family,text in generated[identity]:
            norm=folded(text)
            if family in NEGATIVE:
                if norm in exact or norm in positive or norm in alias_keys:continue
                expected=None
            else:
                if exact.get(norm,set())-{identity} or positive[norm]!={identity}:continue
                if family!='homoglyph' and norm==folded(title):continue
                expected=identity
            for term,group,teacher in real:
                pools[family,split].append(Case(family,split,term,group,teacher,text,identity,expected))
            if family in ('single_deletion','double_deletion','prefix','prefix_typo'):
                for term,group,teacher in alternate:
                    pools['substitute_teacher',split].append(
                        Case('substitute_teacher',split,term,group,teacher,text,identity,identity))
    # Stable pseudorandom order; disjoint input keys across every family/split.
    # We allocate the hardest-to-fill strata first.
    quotas_by_split={(family,split):(n*3//10 if split=='holdout' else n-n*3//10)
                     for family,n in quotas.items() for split in ('calibration','holdout')}
    used=set();result=[]
    for key,n in sorted(quotas_by_split.items(),key=lambda item:(len(pools[item[0]])/max(item[1],1),item[0])):
        rng=random.Random(stable([SEED,*key]))
        pool=pools[key].copy();rng.shuffle(pool)
        chosen=0
        for c in pool:
            if chosen>=n:break
            if c.input_key() in used:continue
            used.add(c.input_key());result.append(c);chosen+=1
        if chosen!=n:raise ValueError(f'insufficient unique inputs: {key}: {chosen}/{n}')
    return sorted(result,key=lambda c:(c.split,c.family,c.term,c.group,c.teacher,c.text,c.source))


def verdict(selected,expected):
    if selected is None:return 'correct_rejection' if expected is None else 'review'
    return 'correct' if selected==expected else ('false_accept' if expected is None else 'wrong_identity')


def evaluate(reference,cases):
    baseline=defaultdict(Counter)
    trials={p:defaultdict(Counter) for p in PROFILES}
    reasons=defaultdict(Counter)
    coverage=defaultdict(set)
    for case in cases:
        key=case.split,case.family
        coverage[case.split].add(case.source)
        r=assess(reference,case.text,case.term,case.group,[case.teacher],printed_teachers=True)
        b=r['baseline']
        baseline[key][verdict(b,case.expected)]+=1
        for t,m in PROFILES:
            candidate=b if b is not None or not r['trialEligible'] else propose(r['ranked'],t,m)
            trials[t,m][key][verdict(candidate,case.expected)]+=1
        if b is None and case.expected is not None and (
                not r['trialEligible'] or propose(r['ranked'],TRIAL_THRESHOLD,TRIAL_MARGIN) is None):
            ranked=r['ranked']
            if not r['trialEligible']:why='baseline_'+str(r['error'])
            elif not ranked:why='no_group_teacher_context'
            elif case.expected not in {x.subjectId for x in ranked}:why='true_subject_outside_context'
            elif ranked[0].subjectId!=case.expected:why='different_top_candidate'
            elif not ranked[0].eligible:why='insufficient_lexical_evidence'
            elif ranked[0].score<TRIAL_THRESHOLD:why='below_threshold'
            else:why='insufficient_margin'
            reasons[key][why]+=1
    def output(grouped):
        result={}
        for split in ('calibration','holdout'):
            families={f:dict(count) for (s,f),count in sorted(grouped.items()) if s==split}
            result[split]=dict(total=dict(sum((Counter(v) for v in families.values()),Counter())),families=families)
        result['total']=dict(sum((Counter(v) for v in grouped.values()),Counter()))
        return result
    assert not coverage['calibration']&coverage['holdout']
    return dict(formatVersion=1,publicationReady=False,seed=SEED,caseCount=len(cases),
                corpusSha256=stable([c.__dict__ for c in cases]),
                uniqueInputs=len({c.input_key() for c in cases}),
                baseVersion=reference.version,aliasesIncluded=True,
                subjectsPerSplit={s:len(ids) for s,ids in coverage.items()},
                quotas=QUOTAS,baseline=output(baseline),
                currentHybrid=output(trials[TRIAL_THRESHOLD,TRIAL_MARGIN]),
                profiles=[dict(threshold=t,margin=m,**output(trials[t,m])) for t,m in PROFILES],
                unresolvedReasons=output(reasons))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--reference',type=Path,required=True)
    p.add_argument('--report',type=Path,required=True)
    a=p.parse_args()
    ref=Reference(json.loads(a.reference.read_bytes()))
    cases=generate(ref)
    if len(cases)!=10000 or len({c.input_key() for c in cases})!=10000:raise SystemExit('invalid corpus size')
    result=evaluate(ref,cases)
    a.report.write_text(json.dumps(result,ensure_ascii=True,sort_keys=True,indent=2)+'\n')
    # Aggregate statistics only: no private case text, catalog IDs, or aliases.
    compact={k:v for k,v in result.items() if k!='profiles'}
    compact['profiles']=[{k:v for k,v in p.items() if k not in ('calibration','holdout')}|
                         {'calibration':p['calibration']['total'],'holdout':p['holdout']['total']}
                         for p in result['profiles']]
    print('STRESS '+json.dumps(compact,sort_keys=True),flush=True)

if __name__=='__main__':main()
