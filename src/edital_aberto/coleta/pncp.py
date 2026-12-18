import json
import time
import urllib.error
import urllib.parse
import urllib.request

CONSULTA = "https://pncp.gov.br/api/consulta"
PNCP = "https://pncp.gov.br/api/pncp"

# Medido em 16/12/2026: a API de consulta devolve 429 acima de ~15 req/min;
# a API /api/pncp aguentou 1 req/s sem 429.
INTERVALS = {CONSULTA: 4.5, PNCP: 1.0}
_last = {}


def fetch(url, params=None, method="GET", max_retries=8):
    """Devolve (status, headers, bytes). 429 e 5xx são repetidos com espera."""
    if params:
        url = url + "?" + urllib.parse.urlencode(params)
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


def get_json(url, params=None, **kw):
    status, headers, body = fetch(url, params, **kw)
    if status == 204 or not body:
        return status, None
    try:
        return status, json.loads(body)
    except ValueError:
        return status, {"_nao_json": body[:500].decode("utf-8", "replace")}
