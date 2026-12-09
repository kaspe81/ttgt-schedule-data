"""Observe unresolved replacement titles without influencing publication.

Only the already downloaded, parsed document and the existing reference are
used. No network access, no aliases, no automatic corrections.
"""
from dataclasses import asdict

from scripts.resolve import Review, parts
from scripts.subject_similarity import assess, propose, TRIAL_THRESHOLD, TRIAL_MARGIN

FORMAT = 1
MAX_HISTORY = 32
MAX_DETAILS = 100
SUBJECT_ISSUES = frozenset(('unknown_subject', 'ambiguous_subject', 'unconfirmed_subject'))


def observe(reference, document, issues):
    counts = dict(subjectIssues=0, otherIssues=0, evaluated=0, proposed=0,
                  abstained=0, noContext=0, unreadableRows=0)
    details = []
    by_row = {row['row']: row for row in document.rows}
    numbers = set()
    for issue in issues:
        if issue['code'] not in SUBJECT_ISSUES:
            counts['otherIssues'] += 1
            continue
        counts['subjectIssues'] += 1
        numbers.update(issue.get('rows', [issue.get('row')]))
    if numbers:
        term = reference.semester_on(document.date)['id']
        for number in sorted(numbers - {None}):
            row = by_row.get(number)
            if row is None:
                counts['unreadableRows'] += 1
                continue
            try:
                group = reference.unique('group', row['group'])[1]
                parsed = parts(row['change'], reference)
            except Review:
                counts['unreadableRows'] += 1
                continue
            for part in parsed:
                text = part['subject']
                if not text:
                    continue
                confirmed = bool(part['teachers']) and all(
                    reference.confirmed_teacher(name) for name in part['teachers'])
                teachers = [reference.unique('teacher', name)[1]
                            for name in part['teachers']] if confirmed else []
                report = assess(reference, text, term, group, teachers,
                                printed_teachers=confirmed)
                if report['baseline'] is not None:
                    continue
                counts['evaluated'] += 1
                ranked = report['ranked']
                candidate = propose(ranked) if report['trialEligible'] else None
                if candidate is not None:
                    counts['proposed'] += 1
                elif not ranked:
                    counts['noContext'] += 1
                else:
                    counts['abstained'] += 1
                if len(details) < MAX_DETAILS:
                    details.append(dict(row=number, group=row['group'], pair=row['pair'],
                                        printed=text[:250], baselineError=report['error'],
                                        trialEligible=report['trialEligible'],
                                        proposedSubjectId=candidate,
                                        ranked=[asdict(item) for item in ranked[:5]]))
    return dict(formatVersion=FORMAT, mode='shadow', publicationReady=False,
                threshold=TRIAL_THRESHOLD, margin=TRIAL_MARGIN, status='observed',
                counts=counts, details=details)


def remember(state, report, *, sha, base_version, parser_key, day):
    """Bounded aggregate history; never persist candidate titles/IDs or rows."""
    previous = state.get('subjectShadow', {})
    history = previous.get('history', []) if isinstance(previous, dict) else []
    if not isinstance(history, list):
        history = []
    record = dict(documentSha256=sha, baseVersion=base_version, parserKey=parser_key,
                  date=day, status=report['status'], threshold=TRIAL_THRESHOLD,
                  margin=TRIAL_MARGIN, counts=report.get('counts', {}))
    key = ('documentSha256', 'baseVersion', 'parserKey')
    history = [item for item in history if isinstance(item, dict)
               and any(item.get(k) != record[k] for k in key)]
    history.append(record)
    state['subjectShadow'] = dict(formatVersion=FORMAT, history=history[-MAX_HISTORY:])
