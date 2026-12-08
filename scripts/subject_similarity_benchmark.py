"""Offline threshold experiment using the hash-pinned public semester catalog.

Historical lexical examples are not full historical PDF regression. Generated
corruptions are synthetic; no production aliases, secrets or publication.
"""
import argparse
from collections import defaultdict, Counter
from itertools import combinations
import json
from pathlib import Path

from scripts.matching import context_words, FUNCTION_WORDS, match_key
from scripts.prepare_reference import prepare
from scripts.resolve import Reference
from scripts.semester_identity import load_seed
from scripts.subject_similarity import assess, propose, ratio

ROOT=Path(__file__).resolve().parents[1]
PROFILES=[(threshold,margin) for threshold in (70,80,85,90,95) for margin in (5,10,12,15)]


def variants(name):
    words=list(context_words(name))
    meaningful=[i for i,w in enumerate(words) if w not in FUNCTION_WORDS and w.isalpha()]
    long=[i for i in meaningful if len(words[i])>=7]
    if long:
        result=words.copy()
        for i in long:
            result[i]=result[i][:4]
        yield 'prefix',' '.join(result)
    if len(long)>=2:
        result=words.copy()
        for i in long[-2:]:
            w=result[i]
            result[i]=w[:3]+w[4:]
        yield 'two_typos',' '.join(result)
        result=words.copy()
        i,j=long[:2]
        result[i]=result[i][:4]
        w=result[j]
        result[j]=w[:3]+w[4:]
        yield 'prefix_typo',' '.join(result)


def cases(reference):
    names={v:k for k,v in reference.catalog['subject'].items()}
    assignments=defaultdict(set)
    for (term,group,teacher),ids in reference.group_teacher_subjects.items():
        for identity in ids:
            assignments[identity].add((term,group,teacher))
    # Every distinct real group/teacher/subject assignment is represented.
    generated=defaultdict(set)
    for identity in sorted(assignments):
        for term,group,teacher in sorted(assignments[identity]):
            for family,printed in variants(names[identity]):
                generated[(family,term,group,teacher,printed)].add(identity)
    for (family,term,group,teacher,printed),truth in sorted(generated.items()):
        yield dict(family=family,term=term,group=group,teacher=teacher,
                   text=printed,expected=next(iter(truth)) if len(truth)==1 else None)
    # Reviewed lexical examples from existing archive-inspired regression and
    # Dec 9. Use one stable real context per unique canonical title. Exclude
    # absent/ambiguous titles instead of fabricating old semester assignments.
    rows=json.loads((ROOT/'tests/fixtures/subject_similarity_cases.json').read_bytes())
    for printed,canonical in rows:
        possible=[i for i,name in names.items()
                  if match_key(name)==match_key(canonical) and assignments[i]]
        if len(possible)!=1:
            yield dict(family='archive_unavailable',text=printed)
            continue
        identity=possible[0]
        term,group,teacher=min(assignments[identity])
        yield dict(family='archive_lexical',term=term,group=group,teacher=teacher,
                   text=printed,expected=identity)
    # Synthetic negatives based on real titles: replace one content word
    # with a deliberately foreign word absent from the whole catalog.
    # Long common prefixes can still score highly by raw character ratio.
    foreign='квантография'
    assert all(foreign not in context_words(name) for name in names.values())
    for identity,locations in sorted(assignments.items()):
        tokens=list(context_words(names[identity]))
        meaningful=[i for i,w in enumerate(tokens) if w not in FUNCTION_WORDS and len(w)>=5 and w.isalpha()]
        if len(meaningful)>=3:
            tokens[meaningful[-1]]=foreign
            term,group,teacher=min(locations)
            yield dict(family='foreign_word',term=term,group=group,teacher=teacher,
                       text=' '.join(tokens),expected=None)
    # Real close-name contexts: a shared leading phrase that omits the
    # distinguishing suffix is intentionally ambiguous, not a labeled lesson.
    contexts=defaultdict(set)
    group_contexts=defaultdict(set)
    for identity,locations in assignments.items():
        for term,group,teacher in locations:
            contexts[term,group,teacher].add(identity)
            group_contexts[term,group].add(identity)
    catalog_keys={match_key(name) for name in names.values()}
    for (term,group,teacher),ids in sorted(contexts.items()):
        prefixes=set()
        for a,b in combinations(sorted(ids),2):
            left,right=context_words(names[a]),context_words(names[b])
            shared=[]
            for x,y in zip(left,right):
                if x!=y:
                    break
                shared.append(x)
            if (len(shared)>=2 and len(shared)<min(len(left),len(right))
                    and sum(w not in FUNCTION_WORDS for w in shared)>=2):
                prefix=' '.join(shared)
                if match_key(prefix) not in catalog_keys:
                    prefixes.add(prefix)
        for prefix in sorted(prefixes):
            yield dict(family='ambiguous_prefix',term=term,group=group,teacher=teacher,
                       text=prefix,expected=None)
        # A known different subject taught by somebody else to this group
        # is deliberately paired with the wrong teacher. Only evaluate a
        # corrupted title that is similar to at least one supported subject.
        # This is an artificial context mismatch, not a claim about whether
        # a real dispatcher could assign a new teacher.
        for other in sorted(group_contexts[term,group]-ids):
            other_name=names[other]
            other_key=match_key(other_name)
            if any(match_key(names[i])==other_key for i in ids):
                continue
            if max((ratio(other_key,match_key(names[i])) for i in ids),default=0)<70:
                continue
            for family,printed in variants(other_name):
                if family=='two_typos' and match_key(printed) not in catalog_keys:
                    yield dict(family='teacher_mismatch',term=term,group=group,teacher=teacher,
                               text=printed,expected=None)


def verdict(selected,expected):
    return 'review' if selected is None else ('correct' if selected==expected else 'wrong')


def evaluate(reference):
    baseline=defaultdict(Counter)
    trials={p:defaultdict(Counter) for p in PROFILES}
    unavailable=0
    count=0
    for case in cases(reference):
        family=case['family']
        if family=='archive_unavailable':
            unavailable+=1
            continue
        count+=1
        report=assess(reference,case['text'],case['term'],case['group'],
                      [case['teacher']],printed_teachers=True)
        selected=report['baseline']
        expected=case['expected']
        baseline[family][verdict(selected,expected)]+=1
        for threshold,margin in PROFILES:
            candidate=selected
            if selected is None and report['trialEligible']:
                candidate=propose(report['ranked'],threshold,margin)
            trials[threshold,margin][family][verdict(candidate,expected)]+=1
    def output(grouped):
        total=Counter()
        for result in grouped.values():
            total.update(result)
        return {'total':dict(total),'families':{k:dict(v) for k,v in sorted(grouped.items())}}
    return dict(formatVersion=1,publicationReady=False,baseVersion=reference.version,
                aliasesIncluded=False,caseCount=count,archiveUnavailable=unavailable,
                baseline=output(baseline),profiles=[
                    dict(threshold=t,margin=m,**output(trials[t,m])) for t,m in PROFILES])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apk',required=True,type=Path)
    args=parser.parse_args()
    reference=Reference(prepare(load_seed(args.apk),{}))
    print(json.dumps(evaluate(reference),ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
