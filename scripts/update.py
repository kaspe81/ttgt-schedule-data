"""Maintain history and build a narrowly scoped GitHub Pages snapshot."""
import argparse
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile

from scripts.app_update import validate as validate_app_update
from scripts.additional_teachers import DIRECTORY_FORMAT, PREFIX, TeacherDirectory
from scripts.download import SOURCE_URL, SourceError, check_pdf, fetch
from scripts.pdf_table import InvalidDocument, parse_pdf
from scripts.replacement_approvals import apply as apply_approvals, load as load_approvals
from scripts.resolve import Reference, Review, data_bytes, digest, resolve, review_details
from scripts.semester_calendar import CALENDAR_FILE, load_calendar
from scripts.academic_calendar import CALENDAR_FILE as ACADEMIC_FILE, load as load_academic
from scripts.academic_periods import PERIODS_FILE, build as build_periods, validate as validate_periods
from scripts.semester_registry import DIRECTORY as SEMESTER_DIRECTORY, validate_registry
from scripts.subject_shadow import observe as observe_subjects, remember as remember_subject_shadow

FORMAT = 1
PARSER = '2.1.3'
PARSER_VERSIONS = {'legacy': PARSER, 'guarded': '3.0.3', 'keyword': '3.2.0-strict'}
TEACHER_FILE = 'additional-teachers.json'
MOSCOW = timezone(timedelta(hours=3))
EMPTY_COUNTS = dict(recognizedRows=0, recognizedCells=0, resolvedCells=0,
                    reviewRows=0, reviewCount=0, warningCount=0)


def selected_parser_version(subject_mode, layout_mode):
    if subject_mode not in PARSER_VERSIONS:
        raise ValueError('invalid_subject_mode')
    if layout_mode not in ('strict', 'adaptive'):
        raise ValueError('invalid_layout_mode')
    if layout_mode == 'adaptive':
        return {'guarded': '3.1.0', 'legacy': '3.1.0-layout-legacy', 'keyword': '3.2.0'}[subject_mode]
    return PARSER_VERSIONS[subject_mode]


def parser_key(reference_payload, merges, approvals=None, *, subject_mode='legacy', layout_mode='strict'):
    parser_version = selected_parser_version(subject_mode, layout_mode)
    hasher = bytearray(reference_payload)
    hasher.extend(data_bytes(merges))
    hasher.extend(data_bytes(approvals if approvals is not None else load_approvals()))
    for name in ('download.py', 'pdf_table.py', 'pdf_visibility.py', 'matching.py', 'additional_teachers.py',
                 'resolve.py', 'update.py', 'replacement_approvals.py', 'subject_shadow.py', 'subject_similarity.py',
                 'subject_similarity_v2.py', 'subject_similarity_v3.py'):
        hasher.extend(Path(__file__).with_name(name).read_bytes())
    if subject_mode == 'keyword':
        hasher.extend(Path(__file__).with_name('subject_keywords.py').read_bytes())
        hasher.extend(Path(__file__).with_name('cancellation_context.py').read_bytes())
    hasher.extend(Path(__file__).parent.parent.joinpath('requirements.txt').read_bytes())
    hasher.extend(data_bytes({'subjectMode': subject_mode, 'layoutMode': layout_mode}))
    return f'{parser_version}:{digest(hasher)}'


def iso(now):
    return now.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def read_json(path, default=None):
    return json.loads(path.read_bytes()) if path.exists() else default


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(data_bytes(value))
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    temp.replace(path)


def index(public):
    manifest = read_json(public / 'manifest.json', {})
    entries = manifest.get('dates', [])
    if manifest and manifest.get('formatVersion') != FORMAT:
        raise RuntimeError('unsupported_history_format')
    directory = manifest.get('teacherDirectory')
    directory_path = public / TEACHER_FILE
    records = {}
    if directory:
        if (directory['path'] != TEACHER_FILE or directory_path.is_symlink()
                or digest(directory_path.read_bytes()) != directory['sha256']):
            raise RuntimeError('teacher_directory_checksum_mismatch')
        teachers = read_json(directory_path)
        if teachers['formatVersion'] != DIRECTORY_FORMAT:
            raise RuntimeError('unsupported_public_teacher_directory')
        records = {record['id']: record for record in teachers['teachers']}
        if len(records) != len(teachers['teachers']):
            raise RuntimeError('duplicate_public_teacher')
    elif directory_path.exists():
        raise RuntimeError('unindexed_teacher_directory')
    actual = sorted((public / 'replacements').glob('*'))
    expected = []
    for row in entries:
        day = date.fromisoformat(row['date']).isoformat()
        file = f'replacements/{day}.json'
        if row['path'] != file:
            raise RuntimeError('invalid_history_path')
        path = public / file
        if path.is_symlink() or digest(path.read_bytes()) != row['sha256']:
            raise RuntimeError('history_checksum_mismatch')
        payload = read_json(path)
        if any(payload.get(k) != row[k] for k in ('date', 'baseVersion', 'revision')):
            raise RuntimeError('history_metadata_mismatch')
        extra_ids = additional_ids(payload['overrides'])
        embedded = payload.get('additionalTeachers', [])
        if (extra_ids != {entry['id'] for entry in embedded} or len(extra_ids) != len(embedded)
                or any(records.get(entry['id'], {}).get('name') != entry['name'] for entry in embedded)):
            raise RuntimeError('history_additional_teacher_mismatch')
        expected.append(path)
    if actual != sorted(set(expected)) or len(expected) != len(set(expected)):
        raise RuntimeError('unexpected_history_files')
    return manifest, {row['date']: row for row in entries}


def additional_ids(overrides):
    return {identity for override in overrides for lesson in override['lessons']
            for identity in lesson['teacherIds'] if identity.startswith(PREFIX)}


class Publication:
    def __init__(self, directory):
        self.public = directory / 'public'
        self.state_file = directory / 'source-state.json'
        self.teacher_file = directory / TEACHER_FILE
        self.teacher_directory = TeacherDirectory(read_json(self.teacher_file))
        self.status = {
            'formatVersion': FORMAT, 'lastCheckAt': None, 'lastSuccessfulDownloadAt': None,
            'lastDocumentDate': None, 'documentSha256': None, 'parserVersion': PARSER,
            'processingStatus': 'awaiting_data', 'newerUnverifiedDates': [],
            **EMPTY_COUNTS, **read_json(self.public / 'status.json', {}),
        }
        self.state = read_json(self.state_file, {'failureCount': 0, 'pending': {}})
        self.manifest, self.entries = index(self.public)

    def commit_date(self, body, now):
        day = body['date']
        revision = digest(data_bytes(body))
        payload = dict(body, revision=revision)
        path = f'replacements/{day}.json'
        current = self.entries.get(day)
        if current and current['revision'] == revision:
            return
        write_json(self.public / path, payload)
        self.entries[day] = dict(date=day, revision=revision, path=path,
                                 sha256=digest(data_bytes(payload)), baseVersion=body['baseVersion'])
        self.manifest['dataUpdatedAt'] = iso(now)

    def save(self, base_version=None):
        review = self.status.get('reviewCount', 0)
        has_unverified = self.status['processingStatus'] in ('incomplete', 'invalid') and review > 0
        self.status['newerUnverifiedDates'] = sorted(self.state['pending'])
        self.status['hasNewerUnverifiedRevision'] = bool(self.state['pending']) or has_unverified
        write_json(self.state_file, self.state)
        write_json(self.teacher_file, self.teacher_directory.as_state())
        write_json(self.public / 'status.json', self.status)
        manifest = {
            'formatVersion': FORMAT, 'baseVersion': base_version or self.manifest.get('baseVersion'),
            'dataUpdatedAt': self.manifest.get('dataUpdatedAt'),
            'dates': [self.entries[day] for day in sorted(self.entries)],
        }
        records = self.teacher_directory.public_records()
        if records:
            teacher_data = {'formatVersion': DIRECTORY_FORMAT, 'teachers': records}
            write_json(self.public / TEACHER_FILE, teacher_data)
            manifest['teacherDirectory'] = {'path': TEACHER_FILE, 'sha256': digest(data_bytes(teacher_data))}
        write_json(self.public / 'manifest.json', manifest)
        latest = read_json(self.public / self.entries[max(self.entries)]['path']) if self.entries else None
        write_json(self.public / 'latest.json', latest)
        # Independent parity metadata: no extension of semester or old base slots.
        write_json(self.public / CALENDAR_FILE, load_calendar())
        annual = load_academic()
        write_json(self.public / ACADEMIC_FILE, annual)
        write_json(self.public / PERIODS_FILE, build_periods(annual))
        validate_public(self.public)


def validate_public(public):
    allowed = {'manifest.json', 'status.json', 'latest.json', 'replacements', TEACHER_FILE, 'app-update.json', CALENDAR_FILE, ACADEMIC_FILE, PERIODS_FILE, SEMESTER_DIRECTORY}
    if any(p.is_symlink() or p.name not in allowed for p in public.iterdir()):
        raise RuntimeError('unexpected_public_payload')
    for name in ('manifest.json', 'status.json', 'latest.json'):
        if not (public / name).is_file():
            raise RuntimeError('missing_public_output')
    if (public / 'replacements').exists() and not (public / 'replacements').is_dir():
        raise RuntimeError('invalid_replacements_directory')
    update_manifest = public / 'app-update.json'
    if update_manifest.exists():
        if not update_manifest.is_file():
            raise RuntimeError('invalid_app_update_output')
        validate_app_update(update_manifest)
    calendar_path = public / CALENDAR_FILE
    if calendar_path.exists():
        if not calendar_path.is_file():
            raise RuntimeError('invalid_week_calendar_output')
        load_calendar(calendar_path)
    academic_path = public / ACADEMIC_FILE
    if academic_path.exists():
        if not academic_path.is_file():
            raise RuntimeError('invalid_academic_calendar_output')
        load_academic(academic_path)
    periods_path = public / PERIODS_FILE
    if periods_path.exists():
        if not periods_path.is_file() or not academic_path.is_file():
            raise RuntimeError('invalid_academic_periods_output')
        validate_periods(read_json(periods_path), load_academic(academic_path))
    manifest, entries = index(public)
    validate_registry(public / SEMESTER_DIRECTORY, manifest.get('baseVersion'))
    latest = read_json(public / 'latest.json')
    expected = read_json(public / entries[max(entries)]['path']) if entries else None
    if latest != expected:
        raise RuntimeError('latest_mismatch')


def on_source_error(publication, error, now):
    state, status = publication.state, publication.status
    state['failureCount'] += 1
    delay = min(360, 30 * 2 ** (min(state['failureCount'], 5) - 1))
    retry = max(now + timedelta(minutes=delay), error.retry_after or now)
    state['nextRequestAt'] = iso(retry)
    status.update(processingStatus=str(error), nextRequestAt=iso(retry), **EMPTY_COUNTS)


def run(publication, reference_payload, now, fetcher=fetch, parser=None, *, approvals=None,
        subject_mode='legacy', layout_mode='strict'):
    parser_version = selected_parser_version(subject_mode, layout_mode)
    if parser is None:
        parser = lambda content: parse_pdf(content, adaptive_layout=layout_mode == 'adaptive')
    approvals = load_approvals() if approvals is None else approvals
    state, status = publication.state, publication.status
    reference = Reference(json.loads(reference_payload), subject_mode=subject_mode)
    teacher_directory = TeacherDirectory(publication.teacher_directory.as_state())
    teacher_directory.validate_targets(reference)
    merges = {record['id']: record['mergedInto'] for record in teacher_directory.public_records()
              if 'mergedInto' in record}
    version = parser_key(reference_payload, merges, approvals, subject_mode=subject_mode, layout_mode=layout_mode)
    if state.get('nextRequestAt') and now < datetime.fromisoformat(state['nextRequestAt']):
        publication.save()
        return {'processingStatus': 'backoff', 'nextRequestAt': state['nextRequestAt']}

    status.update(lastCheckAt=iso(now), parserVersion=parser_version, nextRequestAt=None)
    previous = state.get('lastDocument', {})
    compatible = (previous.get('parserKey') == version
                  and previous.get('outcome') in ('verified', 'verified_stale'))
    try:
        response = fetcher(etag=previous.get('etag') if compatible else None,
                           last_modified=previous.get('lastModified') if compatible else None,
                           now=now)
    except SourceError as exc:
        on_source_error(publication, exc, now)
        publication.save(reference.version)
        return status.copy()

    if response.content is not None:
        status['lastSuccessfulDownloadAt'] = iso(now)
    state.update(failureCount=0, nextRequestAt=None)
    sha = digest(response.content) if response.content is not None else previous.get('sha256')
    current = {'sha256': sha, 'receivedAt': iso(now) if response.content is not None else previous.get('receivedAt'),
               'etag': response.etag or (previous.get('etag') if response.content is None else None),
               'lastModified': response.last_modified or (previous.get('lastModified') if response.content is None else None),
               'parserKey': version, 'parserVersion': parser_version, 'subjectMode': subject_mode,
               'layoutMode': layout_mode,
               'date': None, 'outcome': 'invalid'}
    state['lastDocument'] = current
    status.update(lastDocumentDate=None, documentSha256=sha, **EMPTY_COUNTS)
    if compatible and sha == previous.get('sha256'):
        current.update({k: previous[k] for k in ('outcome', 'date', 'counts')})
        for field in ('appliedApprovals', 'subjectDecisions'):
            if field in previous:
                current[field] = previous[field]
        previous_date = date.fromisoformat(current['date'])
        outcome = 'stale_document' if previous_date < now.astimezone(MOSCOW).date() else 'unchanged'
        status.update(lastDocumentDate=current['date'], processingStatus=outcome, **current['counts'])
        publication.save(reference.version)
        return status.copy()
    if response.content is None:
        raise RuntimeError('unsolicited_not_modified')

    document = None
    applied_approvals = []
    issues, warnings, overrides = [], [], []
    try:
        document = parser(response.content)
        current['date'] = status['lastDocumentDate'] = str(document.date)

        def teacher_from_sheet(name, printed, row):
            source = dict(date=str(document.date), url=SOURCE_URL, sha256=sha, page=row['page'], row=row['row'])
            return teacher_directory.replacement_id(reference, name, printed, source)

        document, applied_approvals = apply_approvals(reference, document, sha, approvals)
        overrides, issues, warnings = resolve(reference, document, teacher_from_sheet)
        current['outcome'] = 'incomplete' if issues else 'verified'
    except (InvalidDocument, Review) as exc:
        if isinstance(exc, InvalidDocument) and exc.date is not None:
            current['date'] = status['lastDocumentDate'] = str(exc.date)
        issues.append({'code': str(exc)})

    # The experiment is deliberately isolated from the authoritative outcome.
    # A bug in shadow scoring must not prevent a verified sheet from publishing.
    shadow = None
    if document is not None:
        try:
            shadow = observe_subjects(reference, document, issues)
        except Exception:
            shadow = dict(formatVersion=1, mode='shadow', publicationReady=False,
                          status='error', counts={}, details=[])
        try:
            remember_subject_shadow(state, shadow, sha=sha, base_version=reference.version,
                                    parser_key=version, day=current['date'])
        except Exception:
            shadow = dict(formatVersion=1, mode='shadow', publicationReady=False,
                          status='error', counts={}, details=[])

    day = current['date']
    if issues and day in publication.entries:
        old = read_json(publication.public / publication.entries[day]['path'])
        # A newly detected unsafe match also invalidates the confidence in
        # an already published identical PDF. Retain the last payload, flag it
        # pending, and never silently mark the old payload as newly verified.
        if sha != old['sourceSha256'] or subject_mode in ('guarded', 'keyword') or layout_mode == 'adaptive':
            state['pending'][day] = sha
    stale = day and date.fromisoformat(day) < now.astimezone(MOSCOW).date()
    if current['outcome'] == 'verified' and (not stale or day in publication.entries):
        body = dict(formatVersion=FORMAT, baseVersion=reference.version, date=day, week=document.week,
                    sourceSha256=sha, sourceUrl=SOURCE_URL,
                    overrides=sorted(overrides, key=lambda row: (row['groupId'], row['slot'])))
        extra_ids = additional_ids(overrides)
        if extra_ids:
            body['additionalTeachers'] = teacher_directory.public_records(extra_ids)
        publication.teacher_directory = teacher_directory
        publication.commit_date(body, now)
        state['pending'].pop(day, None)
    if stale and current['outcome'] == 'verified':
        current['outcome'] = 'verified_stale'
    rows = document.rows if document else []
    review_rows = {number for issue in issues if 'row' in issue
                   for number in issue.get('rows', [issue['row']])}
    counts = dict(recognizedRows=len(rows),
                  recognizedCells=sum(not row.get('continuation', False) for row in rows),
                  resolvedCells=len(overrides), reviewRows=len(review_rows),
                  reviewCount=len(issues), warningCount=len(warnings))
    current.update(counts=counts, review=issues)
    if subject_mode in ('guarded', 'keyword'):
        current['subjectDecisions'] = dict(reference.subject_decisions)
    if applied_approvals:
        current['appliedApprovals'] = applied_approvals
    status.update(processingStatus='stale_document' if stale else current['outcome'], **counts)
    publication.save(reference.version)
    return dict(status, issues=issues, warnings=warnings, rows=rows,
                reviewDetails=review_details(reference, rows, issues),
                appliedApprovals=applied_approvals, approvalBaseVersion=reference.version,
                subjectShadow=shadow, subjectMode=subject_mode, layoutMode=layout_mode,
                subjectDecisions=dict(reference.subject_decisions),
                additionalTeachers=teacher_directory.public_records(additional_ids(overrides)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, default=Path('.state'))
    parser.add_argument('--reference', type=Path)
    parser.add_argument('--pdf', type=Path)
    parser.add_argument('--report', type=Path)
    parser.add_argument('--at', type=datetime.fromisoformat)
    parser.add_argument('--subject-mode', choices=tuple(PARSER_VERSIONS), default='legacy')
    parser.add_argument('--layout-mode', choices=('strict', 'adaptive'), default='strict')
    commands = parser.add_mutually_exclusive_group(required=True)
    commands.add_argument('--bootstrap', action='store_true')
    commands.add_argument('--live', action='store_true')
    commands.add_argument('--check-file', action='store_true')
    commands.add_argument('--merge-teacher', nargs=2, metavar=('EXTRA_ID', 'BASE_ID'))
    args = parser.parse_args()
    if args.at is not None and (args.at.tzinfo is None or not args.check_file):
        parser.error('--at requires --check-file and a timezone')
    if args.check_file and (not args.pdf or not args.reference):
        parser.error('--check-file requires --pdf and --reference')
    if (args.live or args.merge_teacher) and not args.reference:
        parser.error('--live and --merge-teacher require --reference')
    now = args.at or datetime.now(timezone.utc)
    if args.bootstrap:
        Publication(args.state).save()
        report = {'processingStatus': 'bootstrap'}
    elif args.live:
        report = run(Publication(args.state), args.reference.read_bytes(), now,
                     subject_mode=args.subject_mode, layout_mode=args.layout_mode)
    elif args.merge_teacher:
        publication = Publication(args.state)
        reference = Reference(read_json(args.reference))
        publication.teacher_directory.validate_targets(reference)
        publication.teacher_directory.confirm_merge(*args.merge_teacher, reference)
        publication.manifest['dataUpdatedAt'] = iso(now)
        publication.save()
        report = {'processingStatus': 'teacher_merged'}
    else:
        content = args.pdf.read_bytes()
        check_pdf(content)

        def local_fetch(**_):
            from scripts.download import Response
            return Response(content, None, None)

        with tempfile.TemporaryDirectory() as isolated:
            report = run(Publication(Path(isolated)), args.reference.read_bytes(), now, fetcher=local_fetch,
                         subject_mode=args.subject_mode, layout_mode=args.layout_mode)
    if args.report:
        write_json(args.report, report)
    if shadow := report.get('subjectShadow'):
        print(json.dumps({'subjectShadow': shadow['status'], **shadow['counts']}, ensure_ascii=False))
    if report.get('subjectMode') == 'guarded':
        print(json.dumps({'subjectMode': 'guarded', 'subjectDecisions': report['subjectDecisions']}, sort_keys=True))
    print(json.dumps({key: report[key] for key in ('processingStatus', 'lastDocumentDate', 'parserVersion',
                                                  *EMPTY_COUNTS, 'nextRequestAt')
                      if key in report}, ensure_ascii=False))


if __name__ == '__main__':
    main()
