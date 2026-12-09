"""Independent, same-sheet corroboration for otherwise unresolved cancellations.

Only a unique original slot plus a successfully resolved addition by the same
group and teacher can qualify. All meaningful printed words must align with
the corroborating text; no title guessing from a teacher or timetable alone.
"""
from functools import lru_cache

from scripts.matching import FUNCTION_WORDS, words
from scripts.subject_keywords import units
from scripts.resolve import CANCEL, Review, parts, match_key, source_id


def word_match(a,b,vocabulary):
    if a==b:
        return int(len(a)>=4 and a not in FUNCTION_WORDS),0
    if a in FUNCTION_WORDS or b in FUNCTION_WORDS:
        return None
    short,long=sorted((a,b),key=len)
    if (len(short)>=3 and short.isalpha() and long.isalpha()
            and (short==b or short not in vocabulary) and long.startswith(short)):
        return int(len(short)>=4),0
    return None


def evidence(left,right,vocabulary,*,minimum_strong=3):
    """Match two printed titles, not a percent similarity.

    Preserve ordered content; allow a single weak contraction-to-prefix
    comparison only alongside at least three substantial matching words.
    Account for joined prepositions (e.g. «дисциплиныпри»).
    """
    a,b=units(left),units(right)
    if not a or not b or max(len(a),len(b))>50:return False

    def compare(x,y):
        xs,ys=words(x),words(y)
        if len(xs)==len(ys):
            matches=[word_match(p,q,vocabulary) for p,q in zip(xs,ys)]
            if all(m is not None for m in matches):
                return sum(m[0] for m in matches),0
        # A visible contraction's suffix is not inferable from a truncated
        # witness. Treat it as weak, never as an independent keyword.
        for short,full in ((xs,ys),(ys,xs)):
            if (len(short)==2 and len(full)==1 and len(short[0])>=3
                    and 1<=len(short[1])<=3 and len(full[0])>=5
                    and full[0].startswith(short[0])
                    and short[0] not in vocabulary and short[1] not in vocabulary):
                return 0,1
        return None

    @lru_cache(maxsize=None)
    def walk(i,j):
        if i==len(a) and j==len(b):return ((0,0),)
        if i==len(a) or j==len(b):return ()
        out=[]
        def add(m,ni,nj):
            if m is None:return
            for strong,weak in walk(ni,nj):
                if weak+m[1]<=1:out.append((strong+m[0],weak+m[1]))
        add(compare(a[i],b[j]),i+1,j+1)
        # One token may contain an attached function word, but the
        # function word must be literally present, not silently deleted.
        for first,second,reverse in ((a,b,False),(b,a,True)):
            k,h=(j,i) if reverse else (i,j)
            if k+1>=len(first):continue
            f=first[k+1]
            if f not in FUNCTION_WORDS or not second[h].endswith(f):continue
            stem=second[h][:-len(f)]
            if len(stem)<4:continue
            m=compare(first[k],stem)
            if reverse:add(m,i+1,j+2)
            else:add(m,i+2,j+1)
        return tuple(set(out))
    return any(strong>=minimum_strong for strong,weak in walk(0,0))


def relaxed_evidence(left,right,protected_words):
    """Allow a catalog-wide prefix collision only in corroborated cancellations.

    The exact slot and the independently resolved witness must agree on ID
    before this fallback is called. Retain the ordered complete alignment,
    at most one weak contraction, and stronger lexical anchors. Do not waive
    words that distinguish other subjects in the group's teacher context.
    """
    exact={w for w in set(words(left)) & set(words(right))
           if len(w)>=5 and w not in FUNCTION_WORDS}
    return len(exact)>=2 and evidence(left,right,protected_words,minimum_strong=4)


def retry_cancellations(reference,document,changes,base,overrides,issues,semester):
    """Only independent, clean, 3.1.0-confirmed addition rows are witnesses."""
    if reference.subject_mode!='keyword':return overrides,issues
    resolved={(o['groupId'],o['slot']):o for o in overrides}
    # Reuse the full production 3.1.0 guard, not just its older legacy
    # subcomponent, to independently validate a successful first-pass witness.
    from scripts.subject_similarity_v3 import GuardedMatcher
    guard=GuardedMatcher(reference)
    failed={n for issue in issues for n in issue.get('rows',[issue.get('row')])}
    witnesses={}
    for key,rows in changes.items():
        if (len(rows)!=1 or key not in resolved or base[key]
                or rows[0]['original'].strip() or rows[0]['row'] in failed):continue
        row=rows[0]
        lessons=resolved[key]['lessons']
        if len(lessons)!=1 or lessons[0]['subgroup'] or len(lessons[0]['teacherIds'])!=1:continue
        try:
            parsed=parts(row['change'],reference)
            if len(parsed)!=1:continue
            p=parsed[0]
            if (p['subgroup'] or len(p['teachers'])!=1
                    or not reference.confirmed_teacher(p['teachers'][0])):continue
            teacher=reference.unique('teacher',p['teachers'][0])[1]
            subject=guard.choose(p['subject'],semester,key[0],[teacher],
                                 printed_teachers=True)['subjectId']
            if subject!=lessons[0]['subjectId'] or [teacher]!=lessons[0]['teacherIds']:continue
        except Review:
            continue
        witnesses.setdefault((key[0],teacher),[]).append((subject,p['subject']))

    by_row={rows[0]['row']:key for key,rows in changes.items() if len(rows)==1}
    remaining=[]
    matcher=reference.keyword_matcher()
    for issue in issues:
        if issue['code']!='original_not_uniquely_identified' or issue.get('row') not in by_row:
            remaining.append(issue);continue
        key=by_row[issue['row']]
        row=changes[key][0]
        if (key in resolved or not CANCEL.fullmatch(row['change']) or row['room']
                or len(base[key])!=1 or base[key][0]['subgroup']):
            reference.subject_decisions['cancellation_rejected_slot_shape']+=1
            remaining.append(issue);continue
        prior=base[key][0]
        try:
            parsed=parts(row['original'],reference)
            if len(parsed)!=1:raise Review('ambiguous')
            p=parsed[0]
            if (p['subgroup'] or len(p['teachers'])!=1
                    or not reference.confirmed_teacher(p['teachers'][0])):raise Review('ambiguous')
            teacher=reference.unique('teacher',p['teachers'][0])[1]
            if prior['teacherIds']!=[teacher]:raise Review('teacher_conflict')
            identity=prior['subjectId']
            allowed=reference.group_teacher_subjects[semester,key[0],teacher]
            if identity not in allowed:raise Review('unconfirmed_context')
            printed=p['subject']
            established=(reference.ids('subject',printed)
                         | reference.original_aliases.get(match_key(printed),set())
                         | reference.contextual_subject_ids(printed))
            if established and established!={identity}:raise Review('conflicting_existing_evidence')
            variants=witnesses.get((key[0],teacher),[])
            matched={s for s,t in variants if evidence(printed,t,matcher.vocabulary)}
            # Never select a competing known discipline, even if its title
            # is not present in the current sheet.
            competitors={s for s in allowed if s!=identity
                         and evidence(printed,matcher.names[s],matcher.vocabulary)}
            if not variants:raise Review('no_independent_witness')
            relaxed=False
            if not matched:
                # A word that appears complete in an unrelated catalog title
                # is not necessarily complete in this printed abbreviation.
                # Narrow that veto only after independent slot/witness proof.
                # Preserve all distinct competing words in this teacher's
                # assignments, and compare competing titles in the whole group.
                rivals=reference.group_subjects[semester,key[0]]-{identity}
                own=set(matcher.tokens[identity])
                for s,t in variants:
                    if s==identity:own.update(words(t))
                protected=frozenset(w for s in allowed-{identity}
                    for w in matcher.tokens[s] if len(w)>=5 and w not in own
                    and w not in FUNCTION_WORDS)
                relaxed_matches={s for s,t in variants
                    if relaxed_evidence(printed,t,protected)}
                relaxed_competitors={s for s in rivals if evidence(
                    printed,matcher.names[s],frozenset())}
                if relaxed_matches=={identity} and not relaxed_competitors:
                    matched=relaxed_matches
                    relaxed=True
            if matched!={identity}:raise Review('witness_title_mismatch')
            if competitors:raise Review('competing_subject')
            # Reject if a complete catalog word points outside the witness
            # title (prefix comparisons already reject complete other words).
            group=reference.unique('group',row['group'])[0]
            parent=source_id('override',f'{document.date}/{group}/{key[1]}')
        except Review as exc:
            reference.subject_decisions['cancellation_rejected_'+str(exc)]+=1
            remaining.append(issue);continue
        overrides.append(dict(id=parent,date=str(document.date),groupId=key[0],slot=key[1],lessons=[]))
        resolved[key]=overrides[-1]
        reference.subject_decisions['corroborated_cancellation']+=1
        if relaxed:reference.subject_decisions['cancellation_relaxed_prefix']+=1
    return overrides,remaining
