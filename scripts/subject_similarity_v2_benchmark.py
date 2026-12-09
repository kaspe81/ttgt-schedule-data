"""Compare old/new subject matching on the frozen 10k and fresh challenge cases.

Only aggregate results leave the isolated workflow. This is a measurement,
not automatic activation or a claim of real-world accuracy.
"""
import argparse
from collections import Counter,defaultdict
import json
from pathlib import Path
import random

from scripts.matching import context_words,FUNCTION_WORDS
from scripts.resolve import Reference,digest
from scripts.subject_similarity import assess,propose
from scripts.subject_similarity_v2 import CandidateMatcher,edit_distance,VERSION
from scripts.subject_stress import Case,folded,generate,stable,verdict,variants

FROZEN='c6be97b3c3eb26cdce16ae3d93de2d67d0511e1e996cd0fd3f83743081458b36'
REFERENCE='a9eb8d03c4774a9237c69ebea0c30f9d6e5e02a5d82ab80b87914193f7dbaa8f'
CHALLENGE_SEED=202612092


def fresh_cases(ref,prior):
    """New mutation operators and difficult semantic counterexamples.

    Positive labels follow the original canonical source. Negative labels
    require abstention on deliberate context mismatches or changed complete
    content words, not on arbitrary real dispatcher assignments.
    """
    names={v:k for k,v in ref.catalog['subject'].items()}
    locations=defaultdict(set)
    courses=defaultdict(set)
    for (term,group,teacher),ids in ref.group_teacher_subjects.items():
        for identity in ids:
            locations[identity].add((term,group,teacher))
            courses[term,ref.courses[group],identity].add(teacher)
    tokens={i:context_words(n) for i,n in names.items()}
    vocabulary=sorted({w for ws in tokens.values() for w in ws
                       if w.isalpha() and len(w)>=5 and w not in FUNCTION_WORDS})
    existing={folded(n) for n in names.values()}
    existing.update(k for k in ref.matchers['subject']._aliases)
    previous_spellings={folded(c.text) for c in prior}
    used_inputs={c.input_key() for c in prior}
    mutations=defaultdict(set)
    all_positive=defaultdict(set)
    for identity,ws in sorted(tokens.items()):
        for i,w in enumerate(ws):
            if not w.isalpha() or w in FUNCTION_WORDS or len(w)<6:continue
            # Distinct operators from the original suite: extra repeated
            # letters, insertion plus adjacent transposition, and two
            # insertions at separated locations.
            for j in range(1,len(w)-1):
                a=list(ws);a[i]=w[:j]+w[j]+w[j:]
                mutations[identity].add(('insertion',' '.join(a)))
                if len(w)>=8:
                    k=len(w)-2
                    if j<k and w[k]!=w[k+1]:
                        b=w[:k]+w[k+1]+w[k]+w[k+2:]
                        a=list(ws);a[i]=b[:j]+b[j]+b[j:]
                        mutations[identity].add(('insertion_transposition',' '.join(a)))
                    a=list(ws);a[i]=w[:j]+w[j]+w[j:-1]+w[-1]*2
                    mutations[identity].add(('two_insertions',' '.join(a)))
        for family,text in sorted(mutations[identity]):
            all_positive[folded(text)].add(identity)
    # Include all original mutation spellings in collision screening, not
    # just those selected in the 10k sample.
    for identity,title in names.items():
        for family,text in variants(title):
            if family not in ('foreign_word','missing_content_word'):
                all_positive[folded(text)].add(identity)
    pools=defaultdict(list)
    def safe(text,identity=None):
        norm=folded(text)
        if norm in existing or norm in previous_spellings:return False
        return not all_positive[norm] if identity is None else all_positive[norm]=={identity}
    for identity,items in sorted(mutations.items()):
        for family,text in sorted(items):
            if not safe(text,identity):continue
            for term,group,teacher in sorted(locations[identity]):
                pools[family].append(Case(family,'fresh',term,group,teacher,text,identity,identity))
                for other in sorted(courses[term,ref.courses[group],identity]):
                    if other!=teacher and (term,group,other) not in locations[identity]:
                        pools['fresh_substitute'].append(Case('fresh_substitute','fresh',term,group,other,text,identity,identity))
                # Teacher from the same real group, but without any evidence
                # of teaching this subject even on the same course.
                for (other_term,other_group,other_teacher),ids in ref.group_teacher_subjects.items():
                    if (other_term==term and other_group==group
                        and other_teacher not in courses[term,ref.courses[group],identity]):
                        pools['unsupported_teacher'].append(Case('unsupported_teacher','fresh',term,group,other_teacher,text,identity,None))
    # A close but different real catalog word in a full title is a negative
    # if it does not coincide with a canonical/alias/known mutation. This
    # challenges the model more than invented long nonsense words alone.
    close={}
    for word in vocabulary:
        close[word]=[v for v in vocabulary if v!=word and abs(len(v)-len(word))<=2
                     and edit_distance(word,v)<=2]
    for identity,ws in sorted(tokens.items()):
        for i,w in enumerate(ws):
            if w not in close or len(ws)<2:continue
            for other in close[w]:
                a=list(ws);a[i]=other;text=' '.join(a)
                if not safe(text):continue
                for term,group,teacher in sorted(locations[identity]):
                    pools['changed_real_word'].append(Case('changed_real_word','fresh',term,group,teacher,text,identity,None))
    quotas={'insertion':400,'insertion_transposition':400,'two_insertions':400,
            'fresh_substitute':400,'unsupported_teacher':500,'changed_real_word':500}
    selected=[]
    for family,n in quotas.items():
        pool=sorted(pools[family],key=lambda c:(c.term,c.group,c.teacher,c.text,c.source))
        rng=random.Random(stable([CHALLENGE_SEED,family]));rng.shuffle(pool)
        count=0
        for c in pool:
            if count>=n:break
            if c.input_key() in used_inputs:continue
            used_inputs.add(c.input_key());selected.append(c);count+=1
        if count==0:raise ValueError('empty challenge family: '+family)
    return selected


def compare(ref,cases):
    matcher=CandidateMatcher(ref)
    counts=defaultdict(lambda:defaultdict(Counter))
    additions=defaultdict(Counter)
    rejected=Counter()
    for c in cases:
        key=c.split,c.family
        old=assess(ref,c.text,c.term,c.group,[c.teacher],printed_teachers=True)
        b=old['baseline']
        h=b if b is not None else propose(old['ranked']) if old['trialEligible'] else None
        r=matcher.choose(c.text,c.term,c.group,[c.teacher],printed_teachers=True,previous=old)
        n=r['subjectId']
        for variant,selected in (('baseline',b),('previous',h),('candidate',n)):
            counts[variant][key][verdict(selected,c.expected)]+=1
        if h is None and n is not None:
            additions[r['method']][verdict(n,c.expected)]+=1
        if c.expected is not None and n is None:
            rejected[r['method']]+=1
    def output(grouped):
        result={}
        for split in sorted({s for s,_ in grouped}):
            families={f:dict(count) for (s,f),count in sorted(grouped.items()) if s==split}
            result[split]=dict(total=dict(sum((Counter(v) for v in families.values()),Counter())),families=families)
        result['total']=dict(sum((Counter(v) for v in grouped.values()),Counter()))
        return result
    return dict(cases=len(cases),positive=sum(c.expected is not None for c in cases),
                negative=sum(c.expected is None for c in cases),
                uniqueInputs=len({c.input_key() for c in cases}),
                corpusSha256=stable([c.__dict__ for c in cases]),
                models={k:output(v) for k,v in counts.items()},
                additionalProposals={k:dict(v) for k,v in additions.items()},
                unresolved=dict(rejected))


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
    print('FROZEN_CORPUS verified 10000 cases',flush=True)
    first=compare(ref,original)
    print('V2_FROZEN '+json.dumps(first,sort_keys=True),flush=True)
    fresh=fresh_cases(ref,original)
    if set(c.input_key() for c in fresh)&set(c.input_key() for c in original):
        raise SystemExit('challenge leaked original input')
    second=compare(ref,fresh)
    print('V2_FRESH '+json.dumps(second,sort_keys=True),flush=True)
    errors=lambda r:sum(r['models']['candidate']['total'].get(k,0) for k in ('wrong_identity','false_accept'))
    regressions=lambda r:sum(r['models']['candidate']['total'].get(k,0)-r['models']['previous']['total'].get(k,0)
                             for k in ('wrong_identity','false_accept'))
    result=dict(version=VERSION,publicationReady=False,frozen=first,fresh=second,
                candidateErrors=errors(first)+errors(second),
                newErrors=regressions(first)+regressions(second))
    a.report.write_text(json.dumps(result,sort_keys=True,indent=2)+'\n')
    print('V2_SUMMARY '+json.dumps({k:v for k,v in result.items() if k not in ('frozen','fresh')},sort_keys=True),flush=True)
    # Findings must remain visible, not be hidden by calling a failed match
    # a successful regression. This workflow never deploys the candidate.
    if result['newErrors']>0:raise SystemExit('New incorrect matches detected; activation forbidden')

if __name__=='__main__':main()
