"""Cliente mínimo da API do PNCP usado pelos scripts de exploração.

Toda resposta é guardada em data/cache (fora do git) e toda chamada é
registrada em data/requests.jsonl, para medir latência, erros e 429.
"""
import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CACHE = DATA / "cache"
LOG = DATA / "requests.jsonl"

CONSULTA = "https://pncp.gov.br/api/consulta"
PNCP = "https://pncp.gov.br/api/pncp"

# Medido em 16/12/2026: a API de consulta devolve 429 acima de ~15 req/min;
# a API /api/pncp aguentou 1 req/s sem 429.
INTERVALS = {CONSULTA: 4.5, PNCP: 1.0}
_last = {}


def _log(entry):
    DATA.mkdir(exist_ok=True)
    with LOG.open("a") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def fetch(url, params=None, method="GET", cache=True, max_retries=8):
    """Devolve (status, headers, bytes). 429 e 5xx são repetidos com espera."""
    if params:
        url = url + "?" + urllib.parse.urlencode(params)
    key = hashlib.sha256(f"{method} {url}".encode()).hexdigest()
    cpath = CACHE / key[:2] / key
    if cache and cpath.exists():
        meta = json.loads(cpath.with_suffix(".meta").read_text())
        return meta["status"], meta["headers"], cpath.read_bytes()
    wait = 5.0
    for attempt in range(max_retries):
        base = next((b for b in INTERVALS if url.startswith(b)), PNCP)
        delay = INTERVALS[base] - (time.monotonic() - _last.get(base, 0.0))
        if delay > 0:
            time.sleep(delay)
        _last[base] = time.monotonic()
        t0 = time.monotonic()
        req = urllib.request.Request(url, method=method, headers={"Accept": "*/*", "User-Agent": "pncp-exploracao/0.1"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                status, headers, body = r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            status, headers, body = e.code, dict(e.headers or {}), e.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            status, headers, body = -1, {}, str(e).encode()
        entry = {"t": time.time(), "method": method, "url": url, "status": status,
                 "bytes": len(body), "secs": round(time.monotonic() - t0, 3), "attempt": attempt}
        if status >= 300 or status == -1:
            low = {k.lower(): v for k, v in headers.items()}
            entry["erro"] = {"corpo": body[:300].decode("utf-8", "replace"),
                             **{k: low[k] for k in ("retry-after", "server", "content-type", "via") if k in low}}
        _log(entry)
        if status == 429 or status >= 500 or status == -1:
            retry_after = {k.lower(): v for k, v in headers.items()}.get("retry-after", "")
            time.sleep(float(retry_after) if retry_after.isdigit() else wait)
            wait = min(wait * 2, 120)
            continue
        break
    if cache and status in (200, 204, 404):
        cpath.parent.mkdir(parents=True, exist_ok=True)
        cpath.write_bytes(body)
        cpath.with_suffix(".meta").write_text(json.dumps({"url": url, "status": status, "headers": headers}))
    return status, headers, body


def get_json(url, params=None, **kw):
    status, headers, body = fetch(url, params, **kw)
    if status == 204 or not body:
        return status, None
    try:
        return status, json.loads(body)
    except ValueError:
        return status, {"_nao_json": body[:500].decode("utf-8", "replace")}


def save(path, obj):
    path = ROOT / path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")
