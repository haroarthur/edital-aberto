import time
import urllib.error
import urllib.parse
import urllib.request

CONSULTATION = "https://pncp.gov.br/api/consulta"
PNCP = "https://pncp.gov.br/api/pncp"

# The consultation API returned 429 above roughly 15 requests per minute;
# /api/pncp sustained one request per second in the same measurements.
INTERVALS = {CONSULTATION: 4.5, PNCP: 1.0}
_last = {}


def request_url(url, params):
    return url + ("?" + urllib.parse.urlencode(params) if params else "")


def fetch(url, params=None, method="GET", max_retries=8):
    url = request_url(url, params)
    wait = 5.0
    for attempt in range(max_retries):
        base = next((b for b in INTERVALS if url.startswith(b)), PNCP)
        delay = INTERVALS[base] - (time.monotonic() - _last.get(base, 0.0))
        if delay > 0:
            time.sleep(delay)
        _last[base] = time.monotonic()
        req = urllib.request.Request(url, method=method, headers={"Accept": "*/*", "User-Agent": "edital-aberto/0.1"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                status, headers, body = r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            status, headers, body = e.code, dict(e.headers or {}), e.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            status, headers, body = -1, {}, str(e).encode()
        if status == 429 or status >= 500 or status == -1:
            retry_after = {k.lower(): v for k, v in headers.items()}.get("retry-after", "")
            time.sleep(float(retry_after) if retry_after.isdigit() else wait)
            wait = min(wait * 2, 120)
            continue
        break
    return status, headers, body
