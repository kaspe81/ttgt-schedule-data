"""Compare 2.1.3, both earlier hybrid candidates and the semantic guard.

The 12,600 previously measured cases are frozen. Only aggregate diagnostic
counts are emitted, never the private reference or individual rows.
"""
import argparse
from collections import Counter,defaultdict
import json
from pathlib import Path

from scripts.matching import (context_words,matches_contextual_typo,
    matches_contextual_abbreviation,matches_two_word_shortening,
    matches_acronyms,matches_reordered,matches_optional_suffix)
from scripts.resolve import Reference,digest
from scripts.subject_similarity import assess,propose
from scripts.subject_similarity_v2_benchmark import FROZEN,REFERENCE,fresh_cases
from scripts.subject_similarity_v3 import GuardedMatcher,VERSION
from scripts.subject_stress import generate,stable,verdict

FRESH='0fc5327a5fc85054c71315d4c24647cebbc789565518b03230cb883e75024aa8'


def diagnose(ref,case,identity):
    matcher=ref.matchers['subject']
    match=matcher.resolve(case.text)
    if match.method!='unknown':return match.method
    names={v:k for k,v in ref.catalog['subject'].items()}
    name=names[identity]
    a,b=context_words(case.text),context_words(name)
    methods=[]
    for label,check in (
        ('contextual_typo',matches_contextual_typo),
        ('contextual_abbreviation',matches_contextual_abbreviation),
        ('two_word_shortening',matches_two_word_shortening),
        ('acronym',matches_acronyms),('reordered',matches_reordered)):
        if check(a,b):methods.append(label)
    if matches_optional_suffix(a,name):methods.append('optional_suffix')
    return '+'.join(methods) or 'contextual_dictionary'


def compare(ref,cases):
    guard=GuardedMatcher(ref)
    counts=defaultdict(lambda:defaultdict(Counter))
    blocked=Counter();causes=Counter();retained=Counter()
    for c in cases:
        key=c.split,c.family
        old=assess(ref,c.text,c.term,c.group,[c.teacher],printed_teachers=True)
        before=guard.candidate.choose(c.text,c.term,c.group,[c.teacher],printed_teachers=True,previous=old)
        after=guard.choose(c.text,c.term,c.group,[c.teacher],printed_teachers=True,previous=old)
        b=old['baseline']
        h=b if b is not None else propose(old['ranked']) if old['trialEligible'] else None
        for model,selected in (('baseline',b),('hybrid_v1',h),
                               ('hybrid_v2',before['subjectId']),('guarded_v3',after['subjectId'])):
            counts[model][key][verdict(selected,c.expected)]+=1
        if b is not None and c.expected is None:
            causes[diagnose(ref,c,b)]+=1
        if before['subjectId'] is not None and after['subjectId'] is None:
            blocked[verdict(before['subjectId'],c.expected)]+=1
        if before['subjectId'] is not None and after['subjectId'] is not None:
            if after['subjectId']!=before['subjectId']:
                raise AssertionError('guard changed identity')
            if c.expected is None:
                retained[diagnose(ref,c,b) if b is not None else before['method']]+=1
    def output(grouped):
        families=defaultdict(Counter)
        for (_,family),values in grouped.items():families[family].update(values)
        return dict(total=dict(sum((Counter(v) for v in grouped.values()),Counter())),
                    families={k:dict(v) for k,v in sorted(families.items())})
    return dict(cases=len(cases),positive=sum(c.expected is not None for c in cases),
                negative=sum(c.expected is None for c in cases),
                models={k:output(v) for k,v in counts.items()},blocked=dict(blocked),
                baselineFalseAcceptMethods=dict(causes),remainingFalseAcceptMethods=dict(retained))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--reference',type=Path,required=True)
    p.add_argument('--report',type=Path,required=True)
    a=p.parse_args()
    data=a.reference.read_bytes()
    if digest(data)!=REFERENCE:raise SystemExit('historical reference mismatch')
    ref=Reference(json.loads(data))
    original=generate(ref)
    if len(original)!=10000 or stable([c.__dict__ for c in original])!=FROZEN:
        raise SystemExit('frozen stress corpus changed')
    # Reproduce historical evaluation order: contextual defaultdict lookups
    # during v2 evaluation affect the challenge generator's input keys.
    # The guard only vetoes results, so comparison performs the same lookups.
    first=compare(ref,original)
    print('V3_FROZEN '+json.dumps(first,sort_keys=True),flush=True)
    fresh=fresh_cases(ref,original)
    if len(fresh)!=2600 or stable([c.__dict__ for c in fresh])!=FRESH:
        raise SystemExit(f'frozen challenge corpus changed: {len(fresh)} cases, {stable([c.__dict__ for c in fresh])}')
    second=compare(ref,fresh)
    print('V3_FRESH '+json.dumps(second,sort_keys=True),flush=True)
    total=Counter(first['models']['guarded_v3']['total'])+Counter(second['models']['guarded_v3']['total'])
    before=Counter(first['models']['hybrid_v2']['total'])+Counter(second['models']['hybrid_v2']['total'])
    summary=dict(version=VERSION,cases=len(original)+len(fresh),publicationReady=False,
                 before=dict(before),after=dict(total),blocked=dict(Counter(first['blocked'])+Counter(second['blocked'])))
    a.report.write_text(json.dumps(dict(summary=summary,frozen=first,fresh=second),sort_keys=True,indent=2)+'\n')
    print('V3_SUMMARY '+json.dumps(summary,sort_keys=True),flush=True)
    if total.get('wrong_identity',0) or total.get('false_accept',0):
        raise SystemExit('Guard still has labeled incorrect matches; no activation')

if __name__=='__main__':main()
