"""One bounded official-source request per eligible run."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPException
import re
import ssl
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

SOURCE_URL = 'https://www.ttgt.org/images/pdf/zamena.pdf'
MAX_SIZE = 10 * 1024 * 1024
TIMEOUT = 15
MAX_DURATION = 40


class SourceError(Exception):
    def __init__(self, code, retry_after=None):
        super().__init__(code)
        self.retry_after = retry_after


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


@dataclass(frozen=True)
class Response:
    content: bytes | None
    etag: str | None
    last_modified: str | None


def retry_at(header, now):
    if not header:
        return None
    if header.isdecimal():
        if len(header) > 8:
            return datetime.max.replace(tzinfo=timezone.utc)
        try:
            return now + timedelta(seconds=int(header))
        except OverflowError:
            return datetime.max.replace(tzinfo=timezone.utc)
    try:
        until = parsedate_to_datetime(header)
        return until.astimezone(timezone.utc) if until.tzinfo else None
    except (ValueError, TypeError, OverflowError):
        return None


def check_pdf(content):
    if len(content) > MAX_SIZE:
        raise SourceError('pdf_too_large')
    if not re.match(rb'%PDF-(?:1\.[0-9]|2\.0)[\r\n]', content):
        raise SourceError('invalid_pdf_signature')
    if not content.rstrip(b'\x00\t\n\f\r ').endswith(b'%%EOF'):
        raise SourceError('incomplete_pdf')


def validators(headers):
    return headers.get('ETag'), headers.get('Last-Modified')


def fetch(*, etag=None, last_modified=None, now=None, opener=None):
    now = now or datetime.now(timezone.utc)
    opener = opener or build_opener(NoRedirect(), HTTPSHandler(context=ssl.create_default_context()))
    headers = {
        'Cache-Control': 'no-cache',
        'Pragma': 'no-cache',
        'Accept': 'application/pdf',
        'Accept-Encoding': 'identity',
        'User-Agent': 'TTGT-Timetable-Updates/1.0 (+https://github.com/kaspe81/ttgt-schedule-data)',
    }
    if etag:
        headers['If-None-Match'] = etag
    if last_modified:
        headers['If-Modified-Since'] = last_modified
    request = Request(SOURCE_URL, headers=headers)
    start = time.monotonic()
    try:
        with opener.open(request, timeout=TIMEOUT) as response:
            if response.status != 200:
                raise SourceError(f'http_{response.status}')
            media = response.headers.get_content_type()
            if media not in ('application/pdf', 'application/octet-stream'):
                raise SourceError('unexpected_content_type')
            length = response.headers.get('Content-Length')
            if length is not None and not (length.isascii() and length.isdecimal()):
                raise SourceError('invalid_content_length')
            if length is not None and (len(length) > 8 or int(length) > MAX_SIZE):
                raise SourceError('pdf_too_large')
            body = bytearray()
            while True:
                if time.monotonic() - start > MAX_DURATION:
                    raise SourceError('download_deadline')
                chunk = response.read1(min(65536, MAX_SIZE + 1 - len(body)))
                if not chunk:
                    break
                body.extend(chunk)
                if len(body) > MAX_SIZE:
                    raise SourceError('pdf_too_large')
            if length is not None and int(length) != len(body):
                raise SourceError('incomplete_download')
            check_pdf(body)
            return Response(bytes(body), *validators(response.headers))
    except HTTPError as exc:
        with exc:
            if exc.code == 304 and (etag or last_modified):
                return Response(None, *validators(exc.headers))
            raise SourceError(f'http_{exc.code}', retry_at(exc.headers.get('Retry-After'), now)) from exc
    except (URLError, OSError, HTTPException) as exc:
        raise SourceError('network_error') from exc
