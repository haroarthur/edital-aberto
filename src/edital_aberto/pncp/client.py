import http.client
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

from .endpoints import CONSULTATION, INTERVALS, PNCP

_last = {}
_CLOCK = getattr(time, "CLOCK_BOOTTIME", time.CLOCK_MONOTONIC)


def elapsed():
    """Monotonic clock that keeps counting while the machine sleeps."""
    return time.clock_gettime(_CLOCK)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_NO_REDIRECT = urllib.request.build_opener(NoRedirect())


def request_url(url, params):
    return url + ("?" + urllib.parse.urlencode(params) if params else "")


def error_chain(error):
    seen = set()
    while error is not None and error not in seen:
        seen.add(error)
        yield error
        reason = error.reason if isinstance(error, urllib.error.URLError) else None
        error = (error.__cause__ or (reason if isinstance(reason, BaseException) else None)
                 or (None if error.__suppress_context__ else error.__context__))


def fetch(url, params=None, method="GET", max_retries=8, *, before_attempt=None, on_attempt=None,
          throttle=None, pause=None, timeout=120):
    url = request_url(url, params)
    pause = pause or time.sleep
    wait = 5.0
    for attempt in range(max_retries):
        base = next((b for b in INTERVALS if url.startswith(b)), PNCP)
        delay = INTERVALS[base] - (time.monotonic() - _last.get(base, 0.0))
        if throttle is not None:
            throttle()
        elif delay > 0:
            pause(delay)
        if before_attempt:
            before_attempt()
        _last[base] = time.monotonic()
        req = urllib.request.Request(url, method=method, headers={"Accept": "*/*", "User-Agent": "edital-aberto/0.1"})
        transport_error = None
        certificate_error = None
        try:
            try:
                response = _NO_REDIRECT.open(req, timeout=timeout() if callable(timeout) else timeout)
            except urllib.error.HTTPError as error:
                response = error
            with response:
                status, headers, body = response.status, dict(response.headers or {}), response.read()
        except (OSError, http.client.HTTPException) as error:
            status, headers = -1, {}
            body = error.partial if isinstance(error, http.client.IncompleteRead) else b""
            transport_error = []
            for cause in error_chain(error):
                detail = {"type": type(cause).__name__, "message": str(cause)}
                if (number := getattr(cause, "errno", None)) is not None:
                    detail["errno"] = number
                transport_error.append(detail)
                if isinstance(cause, ssl.SSLCertVerificationError):
                    certificate_error = cause
        if on_attempt:
            on_attempt(url, status, headers, body, transport_error)
        if certificate_error is not None:
            raise certificate_error
        if attempt + 1 < max_retries and (status == 429 or status >= 500 or status == -1):
            retry_after = {k.lower(): v for k, v in headers.items()}.get("retry-after", "")
            pause(float(retry_after) if retry_after.isdigit() else wait)
            wait = min(wait * 2, 120)
            continue
        break
    return status, headers, body
