import json
import os
import re
import shutil
import tempfile
import time
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from .archives import hash_arquivo
from .readers import Tesseract, read

LIMIT = 100_000_000_000
FILE_LISTS = {'procurement_documents', 'price_record_documents', 'contract_documents', 'amendment_documents'}
SOURCE = re.compile(r'/(?:api/pncp|pncp-api)/v1/orgaos/(\d{14})/(compras|contratos)/(\d{4})/(\d+)'
                    r'(?:/(?:atas|termos)/\d+)?/arquivos(?:/\d+)?')


def source(url):
    parsed = urlsplit(url)
    if parsed.scheme == 'https' and parsed.netloc in {'pncp.gov.br', 'www.pncp.gov.br'}:
        return SOURCE.fullmatch(parsed.path)
    return None


def instant(value):
    moment = datetime.fromisoformat(value)
    return moment if moment.tzinfo else moment.replace(tzinfo=ZoneInfo("America/Sao_Paulo"))


def discover(responses, pending):
    latest, deadlines, parents = {}, {}, {}
    for row in responses:
        if row['status'] not in (200, 204) or not row['body']:
            continue
        route, seen = row['route'], str(row['seen_at'])
        if route in FILE_LISTS:
            if row['url'] not in latest or latest[row['url']][0] <= seen:
                latest[row['url']] = (seen, json.loads(row['body']))
            continue
        if route not in {'open_proposals', 'publications', 'updates', 'procurement', 'contract',
                         'contract_updates', 'procurement_contracts'}:
            continue
        body = json.loads(row['body'])
        for item in body if isinstance(body, list) else body.get('data', [body]):
            control = item.get('numeroControlePNCP')
            if control and item.get('dataEncerramentoProposta') and (control not in deadlines or deadlines[control][0] <= seen):
                deadlines[control] = (seen, item['dataEncerramentoProposta'])
            if item.get('numeroControlePNCPCompra') and control:
                parents[control] = item['numeroControlePNCPCompra']
    for listing, (_, documents) in latest.items():
        active = set()
        for document in documents:
            url = document.get('url') or document.get('uri')
            match = source(url) if url else None
            if document.get('statusAtivo') is False or not match or not match.group().rsplit('/', 1)[-1].isdigit():
                continue
            cnpj, kind, year, sequence = match.groups()
            control = f'{cnpj}-{1 if kind == "compras" else 2}-{int(sequence):06d}/{year}'
            active.add(url)
            pending.setdefault(url, dict(listing=listing, title=document.get('titulo'),
                                         control=parents.get(control, control),
                                         deferred='/atas/' in match.group() or kind == 'contratos'))
        for url in [url for url, doc in pending.items() if doc['listing'] == listing and url not in active]:
            del pending[url]
    for doc in pending.values():
        doc['control'] = parents.get(doc['control'], doc['control'])
        if doc['control'] in deadlines:
            doc['deadline'] = deadlines[doc['control']][1]


def atomic(path, data):
    temporary = path.with_suffix('.tmp')
    with temporary.open('wb') as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
    temporary.replace(path)


def encode(value):
    return (json.dumps(value, ensure_ascii=False) + '\n').encode()


def evict(private, completed, size, transport, limit):
    retained = []
    for url, doc in completed.items():
        if name := doc.get('file'):
            path = private / name
            if path.is_file():
                retained.append((doc['at'], url, path, path.stat().st_size))
    used = sum(row[-1] for row in retained)
    if size > limit:
        return False
    for _, url, path, length in sorted(retained):
        if used + size <= limit:
            break
        if transport(url, method='HEAD')[0] == 200:
            path.unlink()
            used -= length
    return used + size <= limit


def run(responses, folder, private, *, transport, ocr=None, reread=False, limit=LIMIT, seconds=None):
    deadline = time.monotonic() + seconds if seconds is not None else float('inf')
    now = datetime.now(timezone.utc)
    if private.resolve().is_relative_to(folder.resolve()) or folder.resolve().is_relative_to(private.resolve()):
        raise ValueError('use pastas separadas para o registro e a área privada')
    pages = folder / 'pages'
    pages.mkdir(parents=True, exist_ok=True)
    private.mkdir(mode=0o700, parents=True, exist_ok=True)
    statefile = private / 'documents.json'
    state = json.loads(statefile.read_bytes()) if statefile.exists() else dict(pending={}, completed={})
    pending, completed = state['pending'], state['completed']
    discover(responses, pending)
    for url in pending.keys() & completed.keys():
        del pending[url]
    atomic(statefile, encode(state))
    ocr = ocr or Tesseract()

    def priority(url):
        doc = jobs[url]
        end = instant(doc['deadline']) if doc.get('deadline') else now
        return (2 if doc['deferred'] else 0 if end > now else 1, end, url)

    jobs = (dict((url, doc) for url, doc in completed.items() if doc['weak'] and doc['sha256'])
            if reread else pending)
    report = dict(read=0, pending=0, gaps=0)
    for url in sorted(jobs, key=priority):
        if time.monotonic() >= deadline:
            break
        doc = jobs[url]
        attempt = doc.get('attempt', 0) + 1 if reread else 0
        key = sha256(url.encode()).hexdigest()
        output = pages / f'{key}-{attempt}.jsonl'
        candidate = folder / (key + '.download')
        stored = private / key
        if output.exists():
            with output.open('rb') as file:
                receipt = json.loads(file.readline())
        else:
            original = stored if stored.is_file() else candidate
            status = 200
            if not original.exists():
                status, _, body = transport(url)
                if status == 200:
                    atomic(candidate, body)
                elif status not in {404, 410, 422} or reread:
                    report['gaps'] += 1
                    continue
            checksum = hash_arquivo(original) if status == 200 else None
            if reread and checksum != doc['sha256']:
                candidate.unlink(missing_ok=True)
                report['gaps'] += 1
                continue
            size = original.stat().st_size if checksum else None
            base = dict(url=url, control=doc['control'], title=doc['title'], at=now.isoformat(), attempt=attempt,
                        sha256=checksum, size=size)
            with tempfile.TemporaryDirectory(dir=folder) as work:
                rows = list(read(original, Path(work), ocr)) if checksum else [dict(method='unread', error=f'HTTP {status}')]
            weak = any(row['method'] != 'native' for row in rows)
            retained = stored.is_file()
            if weak and checksum and not retained and evict(private, completed, size, transport, limit):
                # Both areas may be on different filesystems.
                with original.open('rb') as src, stored.with_suffix('.tmp').open('wb') as dst:
                    shutil.copyfileobj(src, dst)
                    dst.flush()
                    os.fsync(dst.fileno())
                stored.with_suffix('.tmp').replace(stored)
                retained = True
            readers = sorted({(r['reader'], r['version']) for r in rows if r.get('version')})
            receipt = dict(base, weak=weak, retained=retained, unread=sum(r["method"] == "unread" for r in rows),
                           readers=[dict(reader=name, version=version) for name, version in readers])
            atomic(output, encode(receipt) + b''.join(encode(dict(base, **row)) for row in rows))
        candidate.unlink(missing_ok=True)
        completed[url] = {**doc, **receipt, 'file': key if stored.is_file() else None}
        pending.pop(url, None)
        report['read'] += 1
        report['gaps'] += bool(receipt['unread'] or receipt['weak'] and not receipt['retained'])
    atomic(statefile, encode(state))
    report['pending'] = len(pending)
    return report
