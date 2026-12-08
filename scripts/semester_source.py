"""Read-only official semester source discovery and candidate audit."""
import argparse
from dataclasses import dataclass
from html.parser import HTMLParser
import hashlib
import json
from pathlib import Path
import re
import ssl
import tempfile
import time
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.request import HTTPSHandler, Request, build_opener
from urllib.error import URLError
from http.client import HTTPException

from scripts.download import NoRedirect, check_pdf, MAX_SIZE, TIMEOUT, MAX_DURATION, SourceError
from scripts.semester_pdf import extract_bundle, require, SemesterPDFError
from scripts.resolve import data_bytes, digest
from scripts.verify_semester_fixture import CASES, semantic_row

HOME = 'https://ttgt.org/'
HOSTS = {'ttgt.org', 'www.ttgt.org'}
ARTICLE = re.compile(r'/novosti/raspisanie-na-([12])-semestr-(\d{4})-(\d{4})-uchebnogo-goda/?')
PDF = re.compile(r'/images/raspisanie/[A-Za-z0-9_.-]+\.pdf', re.I)
MAX_HTML = 2 * 1024 * 1024


def official_url(base, href, pattern, *, allow_edit=False):
    """No credentials, ports, external hosts, traversal or arbitrary queries."""
    if not isinstance(href, str) or not href or any(c.isspace() for c in href) or '\\' in href:
        return None
    try:
        u = urlsplit(urljoin(base, href))
    except ValueError:
        return None
    if u.scheme != 'https' or u.netloc.lower() not in HOSTS or not pattern.fullmatch(u.path):
        return None
    if u.query and not (allow_edit and u.query == 'layout=edit'):
        return None
    if u.fragment:
        return None
    return urlunsplit(('https', u.netloc.lower(), u.path.rstrip('/'), '', ''))


class Links(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.href = None
        self.parts = []
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            self.href = dict(attrs).get('href')
            self.parts = []

    def handle_data(self, data):
        if self.href is not None:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag == 'a' and self.href is not None:
            self.links.append((self.href, ' '.join(''.join(self.parts).split())))
            self.href = None


def article_period(url):
    m = ARTICLE.fullmatch(urlsplit(url).path)
    require(m is not None, 'unsupported semester article URL')
    semester, start, end = map(int, m.groups())
    require(end == start + 1, 'invalid article academic year')
    return f'{start}-{end}', semester


def discover_article(html, base=HOME):
    candidates = {}
    for href, label in Links(html).links:
        if label.casefold() != 'расписание':
            continue
        url = official_url(base, href, ARTICLE, allow_edit=True)
        if url:
            article_period(url)
            candidates[urlsplit(url).path] = url
    require(len(candidates) == 1, 'missing or ambiguous official timetable menu')
    return next(iter(candidates.values()))


def discover_pdfs(html, article):
    by_course = {}
    for href, label in Links(html).links:
        m = re.fullmatch(r'([1-4])\s+курс', label, re.I)
        if not m:
            continue
        url = official_url(article, href, PDF)
        require(url is not None, 'invalid official course PDF link')
        by_course.setdefault(int(m[1]), set()).add(url)
    require(set(by_course) == {1, 2, 3, 4}, 'missing official course PDF links')
    require(all(len(urls) == 1 for urls in by_course.values()), 'ambiguous course PDF links')
    result = {course: next(iter(urls)) for course, urls in by_course.items()}
    require(len({urlsplit(url).path for url in result.values()}) == 4, 'course PDF reused')
    return result


def fetch(url, *, pdf=False, opener=None):
    """Bounded GET only. No redirects, retries, cookies or authentication."""
    opener = opener or build_opener(NoRedirect(), HTTPSHandler(context=ssl.create_default_context()))
    limit = MAX_SIZE if pdf else MAX_HTML
    media = ('application/pdf', 'application/octet-stream') if pdf else ('text/html', 'application/xhtml+xml')
    request = Request(url, headers={
        'User-Agent': 'TTGT-Semester-Candidate/0.2 (+https://github.com/kaspe81/ttgt-schedule-data)',
        'Accept': ', '.join(media), 'Accept-Encoding': 'identity', 'Cache-Control': 'no-cache',
    })
    start = time.monotonic()
    try:
        with opener.open(request, timeout=TIMEOUT) as response:
            require(response.status == 200 and response.headers.get_content_type() in media,
                    'unexpected source response')
            length = response.headers.get('Content-Length')
            require(length is None or (length.isascii() and length.isdecimal() and len(length) <= 8
                    and int(length) <= limit), 'invalid or oversized source length')
            body = bytearray()
            while True:
                require(time.monotonic() - start <= MAX_DURATION, 'source deadline exceeded')
                chunk = response.read1(min(65536, limit + 1 - len(body)))
                if not chunk:
                    break
                body.extend(chunk)
                require(len(body) <= limit, 'source too large')
            require(length is None or int(length) == len(body), 'incomplete source')
            if pdf:
                check_pdf(body)
                return bytes(body)
            return bytes(body).decode(response.headers.get_content_charset() or 'utf-8')
    except (URLError, OSError, HTTPException, UnicodeError, LookupError) as exc:
        raise SemesterPDFError('official source request failed') from exc


def index(candidate):
    """Validate all 50 cells per group; keep unresolved distinct from empty."""
    groups = candidate['groups']
    require(len(groups) == len(set(groups)) and bool(groups), 'invalid group inventory')
    require([d['course'] for d in candidate['courses']] == [1, 2, 3, 4], 'invalid course inventory')
    entries = {}
    seen_groups = set()
    for doc in candidate['courses']:
        require((doc['academicYear'], doc['semester']) == (candidate['academicYear'], candidate['semester']),
                'mixed candidate period')
        require(bool(doc['groups']) and not seen_groups.intersection(doc['groups']), 'invalid course groups')
        seen_groups.update(doc['groups'])
        for cell in doc['cells']:
            key = (cell['group'], cell['week'], cell['weekday'], cell['pair'])
            require(key[0] in doc['groups'] and key[1] in (1, 2) and key[2] in range(1, 6)
                    and key[3] in range(1, 6) and key not in entries, 'invalid or duplicate candidate cell')
            lessons = cell['lessons']
            require(lessons is None or isinstance(lessons, list), 'invalid lesson list')
            entries[key] = lessons
    require(seen_groups == set(groups) and len(entries) == 50 * len(groups), 'incomplete candidate grid')
    return entries


def compare(previous, current):
    old, new = index(previous), index(current)
    same_period = (previous['academicYear'], previous['semester']) == (current['academicYear'], current['semester'])
    return {
        'samePeriod': same_period,
        'addedGroups': sorted(set(current['groups']) - set(previous['groups'])),
        'removedGroups': sorted(set(previous['groups']) - set(current['groups'])),
        'addedCells': len(new.keys() - old.keys()),
        'removedCells': len(old.keys() - new.keys()),
        'changedCells': sum(old[k] != new[k] for k in old.keys() & new.keys()) if same_period else None,
    }


def audit(candidate):
    entries = index(candidate)
    unknown = sum(v is None for v in entries.values())
    result = {
        'academicYear': candidate['academicYear'], 'semester': candidate['semester'],
        'groups': len(candidate['groups']), 'cells': len(entries),
        'occupied': sum(bool(v) for v in entries.values()),
        'lessons': sum(len(v) for v in entries.values() if v is not None),
        'unresolvedCells': unknown, 'publicationReady': False,
        'fixtureComparison': None,
    }
    if (candidate['academicYear'], candidate['semester']) == ('2026-2027', 1) and not unknown:
        result['fixtureComparison'] = [
            {'course': doc['course'],
             'pdfIdentical': doc['sourceSha256'] == case['sourceSha256'],
             'semanticIdentical': digest(data_bytes(sorted(map(semantic_row, doc['cells'])))) == case['semanticSha256']}
            for doc, case in zip(candidate['courses'], CASES, strict=True)
        ]
    return result


def collect(*, article=None, getter=fetch):
    if article is None:
        article = discover_article(getter(HOME))
    else:
        article = official_url(HOME, article, ARTICLE, allow_edit=True)
        require(article is not None, 'invalid explicit article URL')
    year, semester = article_period(article)
    links = discover_pdfs(getter(article), article)
    with tempfile.TemporaryDirectory(prefix='ttgt-semester-') as tmp:
        paths = []
        hashes = {}
        for course in range(1, 5):
            data = getter(links[course], pdf=True)
            check_pdf(data)
            hashes[course] = hashlib.sha256(data).hexdigest()
            path = Path(tmp) / f'{course}.pdf'
            path.write_bytes(data)
            paths.append(path)
        # Bind each downloaded course link to the independently parsed PDF header.
        candidate = extract_bundle(paths)
    require((candidate['academicYear'], candidate['semester']) == (year, semester), 'article/PDF period mismatch')
    require(all(doc['sourceSha256'] == hashes[doc['course']] for doc in candidate['courses']),
            'course link and PDF header disagree')
    report = audit(candidate)
    candidate['source'] = {'article': article, 'pdfs': [{'course': i, 'url': links[i], 'sha256': hashes[i]}
                                                      for i in range(1, 5)]}
    candidate['publicationReady'] = False
    return candidate, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--article', help='Explicit official semester article, if menu discovery is unavailable')
    parser.add_argument('--output', type=Path, help='Private candidate JSON; omit for summary-only audit')
    parser.add_argument('--previous', type=Path, help='Previous candidate for change summary')
    args = parser.parse_args()
    try:
        candidate, report = collect(article=args.article)
        if args.previous:
            report['comparison'] = compare(json.loads(args.previous.read_bytes()), candidate)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if args.output:
            # Never overwrite an existing candidate or put data into production by default.
            with args.output.open('xb') as out:
                out.write(data_bytes(candidate))
        if report['unresolvedCells']:
            raise SystemExit(2)
    except (SemesterPDFError, SourceError) as exc:
        raise SystemExit(str(exc)) from None


if __name__ == '__main__':
    main()
