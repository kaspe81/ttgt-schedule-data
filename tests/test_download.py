from datetime import datetime, timedelta, timezone
from email.message import Message
from io import BytesIO
import unittest
from urllib.error import HTTPError, URLError

from helpers import PDF
from scripts.download import MAX_SIZE, SOURCE_URL, SourceError, fetch

NOW = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)


class ResponseStream(BytesIO):
    status = 200

    def __init__(self, content, media='application/pdf', declared=None):
        super().__init__(content)
        self.headers = Message()
        self.headers['Content-Type'] = media
        self.headers['ETag'] = '"now"'
        if declared is not None:
            self.headers['Content-Length'] = str(declared)


class Opener:
    def __init__(self, reply):
        self.reply = reply
        self.requests = []

    def open(self, request, timeout):
        self.requests.append((request, timeout))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def http_error(code, **headers):
    msg = Message()
    for name, value in headers.items():
        msg[name.replace('_', '-')] = value
    return HTTPError(SOURCE_URL, code, '', msg, BytesIO())


class DownloadTests(unittest.TestCase):
    def test_one_https_request_without_cookies_and_with_validators(self):
        opener = Opener(ResponseStream(PDF, declared=len(PDF)))
        data = fetch(etag='"prev"', last_modified='Tue, 01 Dec 2026 07:04:00 GMT', now=NOW, opener=opener)
        self.assertEqual(len(opener.requests), 1)
        request, timeout = opener.requests[0]
        self.assertEqual(request.full_url, SOURCE_URL)
        self.assertGreater(timeout, 0)
        self.assertEqual(request.get_header('Cache-control'), 'no-cache')
        self.assertEqual(request.get_header('If-none-match'), '"prev"')
        self.assertEqual(request.get_header('If-modified-since'), 'Tue, 01 Dec 2026 07:04:00 GMT')
        self.assertIsNone(request.get_header('Cookie'))
        self.assertEqual(data.content, PDF)
        self.assertEqual(data.etag, '"now"')

    def test_not_modified_only_with_validator(self):
        response = fetch(etag='"old"', now=NOW, opener=Opener(http_error(304)))
        self.assertIsNone(response.content)
        with self.assertRaisesRegex(SourceError, 'http_304'):
            fetch(now=NOW, opener=Opener(http_error(304)))

    def test_html_instead_of_pdf(self):
        with self.assertRaisesRegex(SourceError, 'unexpected_content_type'):
            fetch(opener=Opener(ResponseStream(b'<html>Not a PDF</html>', media='text/html')))

    def test_bad_signature_and_truncated_pdf(self):
        for content, pattern in [(b'<html/>', 'invalid_pdf_signature'), (PDF[:-80], 'incomplete_pdf')]:
            with self.subTest(pattern=pattern), self.assertRaisesRegex(SourceError, pattern):
                fetch(opener=Opener(ResponseStream(content)))

    def test_size_limit_for_headers_and_chunked_response(self):
        for response in [ResponseStream(PDF, declared=MAX_SIZE + 1), ResponseStream(b'x' * (MAX_SIZE + 1))]:
            with self.assertRaisesRegex(SourceError, 'pdf_too_large'):
                fetch(opener=Opener(response))

    def test_invalid_length(self):
        for declared, pattern in [(len(PDF) + 1, 'incomplete_download'), ('broken', 'invalid_content_length')]:
            with self.subTest(pattern=pattern), self.assertRaisesRegex(SourceError, pattern):
                fetch(opener=Opener(ResponseStream(PDF, declared=declared)))

    def test_network_failure_has_no_internal_retry(self):
        opener = Opener(URLError('network unavailable'))
        with self.assertRaisesRegex(SourceError, 'network_error'):
            fetch(opener=opener)
        self.assertEqual(len(opener.requests), 1)

    def test_retry_after_seconds_and_http_date(self):
        for code, retry, offset in [(429, '2700', 45), (503, 'Tue, 01 Dec 2026 09:00:00 GMT', 60)]:
            opener = Opener(http_error(code, Retry_After=retry))
            with self.assertRaisesRegex(SourceError, f'http_{code}') as ctx:
                fetch(now=NOW, opener=opener)
            self.assertEqual(ctx.exception.retry_after, NOW + timedelta(minutes=offset))
            self.assertEqual(len(opener.requests), 1)

    def test_redirect_is_an_error(self):
        opener = Opener(http_error(302, Location='http://elsewhere.test/'))
        with self.assertRaisesRegex(SourceError, 'http_302'):
            fetch(opener=opener)
        self.assertEqual(len(opener.requests), 1)
