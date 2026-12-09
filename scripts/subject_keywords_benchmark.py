"""Frozen 12,600-case acceptance gate for actual opt-in keyword mode."""
import argparse
from collections import Counter
import json
from pathlib import Path
from scripts.resolve import Reference, Review, digest
from scripts.subject_similarity_v2_benchmark import FROZEN, REFERENCE, fresh_cases
from scripts.subject_similarity_v3_benchmark import FRESH, compare
from scripts.subject_stress import generate, stable, verdict

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--reference',type=Path,required=True)
    a=p.parse_args()
    data=a.reference.read_bytes()
    if digest(data)!=REFERENCE:raise SystemExit('historical reference mismatch')
    ref=Reference(json.loads(data))
    original=generate(ref)
    if len(original)!=10000 or stable([c.__dict__ for c in original])!=FROZEN:
        raise SystemExit('frozen stress corpus changed')
    first=compare(ref,original)
    fresh=fresh_cases(ref,original)
    if len(fresh)!=2600 or stable([c.__dict__ for c in fresh])!=FRESH:
        raise SystemExit('frozen challenge corpus changed')
    second=compare(ref,fresh)
    old=Counter(first['models']['guarded_v3']['total'])+Counter(second['models']['guarded_v3']['total'])
    new=Reference(json.loads(data),subject_mode='keyword')
    counts=Counter()
    for c in original+fresh:
        try:
            selected=new.replacement_subject(c.text,c.term,c.group,[c.teacher],printed_teachers=True)
        except Review:selected=None
        counts[verdict(selected,c.expected)]+=1
    print('KEYWORD_SUMMARY '+json.dumps(dict(cases=len(original)+len(fresh),before=dict(old),
        after=dict(counts),decisions=dict(new.subject_decisions),publication=False),sort_keys=True),flush=True)
    if counts['false_accept'] or counts['wrong_identity'] or counts['correct']<old['correct']:
        raise SystemExit('unsafe keyword result; no activation')

if __name__=='__main__':main()
