import http.client
import time
import urllib.error
import urllib.parse
import urllib.request

from .endpoints import CONSULTATION, INTERVALS, PNCP

_last = {}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_NO_REDIRECT = urllib.request.build_opener(NoRedirect())


def request_url(url, params):
    return url + ("?" + urllib.parse.urlencode(params) if params else "")


def fetch(url, params=None, method="GET", max_retries=8, *, before_attempt=None, on_attempt=None):
    url = request_url(url, params)
    wait = 5.0
    for attempt in range(max_retries):
        base = next((b for b in INTERVALS if url.startswith(b)), PNCP)
        delay = INTERVALS[base] - (time.monotonic() - _last.get(base, 0.0))
        if delay > 0:
            time.sleep(delay)
        if before_attempt:
            before_attempt()
        _last[base] = time.monotonic()
        req = urllib.request.Request(url, method=method, headers={"Accept": "*/*", "User-Agent": "edital-aberto/0.1"})
        try:
            try:
                response = _NO_REDIRECT.open(req, timeout=120)
            except urllib.error.HTTPError as error:
                response = error
            with response:
                status, headers, body = response.status, dict(response.headers or {}), response.read()
        except http.client.IncompleteRead as error:
            status, headers, body = -1, {}, error.partial
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            status, headers, body = -1, {}, b""
        if on_attempt:
            on_attempt(url, status, headers, body)
        if attempt + 1 < max_retries and (status == 429 or status >= 500 or status == -1):
            retry_after = {k.lower(): v for k, v in headers.items()}.get("retry-after", "")
            time.sleep(float(retry_after) if retry_after.isdigit() else wait)
            wait = min(wait * 2, 120)
            continue
        break
    return status, headers, body
