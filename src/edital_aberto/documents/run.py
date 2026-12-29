import json
import os
import re
import resource
import shutil
import signal
import sys
import tempfile
import time
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from ..pncp.endpoints import REGISTRY, decode_payload, payload_rows
from .archives import hash_arquivo
from .readers import Tesseract, read

# The free private allowance is 100 GB, and the collection's saved state lives there too.
LIMIT = 90_000_000_000
FILE_LISTS = {'procurement_documents', 'price_record_documents', 'contract_documents', 'amendment_documents'}
DISCOVERY_ROUTES = FILE_LISTS | {'open_proposals', 'publications', 'updates', 'procurement', 'contract',
                                 'contract_updates', 'procurement_contracts'}
SOURCE = re.compile(r'/(?:api/pncp|pncp-api)/v1/orgaos/(\d{14})/(compras|contratos)/(\d+)/(\d+)'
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
    invalid = Counter()
    for row in responses:
        route, seen = row['route'], str(row['seen_at'])
        # A comparison may omit a body it already knows. That is not a bad response.
        if row['status'] != 200 or row['body'] is None or route not in DISCOVERY_ROUTES:
            continue
        disposition, rows, _ = payload_rows(REGISTRY[route], 200, decode_payload(row['body']), paged=False)
        if disposition not in {'ok', 'empty'}:
            invalid[route] += 1
            continue
        if route in FILE_LISTS:
            if row['url'] not in latest or latest[row['url']][0] <= seen:
                latest[row['url']] = (seen, [item for _, item in rows])
            continue
        for _, item in rows:
            control = item.get('numeroControlePNCP')
            if not isinstance(control, str) or not control:
                continue
            deadline, parent = item.get('dataEncerramentoProposta'), item.get('numeroControlePNCPCompra')
            if isinstance(parent, str) and parent:
                parents[control] = parent
            if deadline and (control not in deadlines or deadlines[control][0] <= seen):
                try:
                    instant(deadline)
                except (TypeError, ValueError):
                    continue
                deadlines[control] = (seen, deadline)
    for listing, (_, documents) in latest.items():
        active = set()
        for document in documents:
            url = document.get('url') or document.get('uri')
            match = source(url)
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
    return dict(invalid)


def atomic(path, data):
    temporary = path.with_suffix('.tmp')
    with temporary.open('wb') as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
    temporary.replace(path)


def encode(value):
    return (json.dumps(value, ensure_ascii=False) + '\n').encode()


def evict(private, kept, size, transport, limit):
    """Make room by dropping the oldest originals that PNCP still serves. The sizes come from the state, because a
    scheduled run does not bring the originals to its disk."""
    used = sum(doc['size'] for doc in kept.values())
    if size > limit:
        return False
    for _, url in sorted((doc['at'], url) for url, doc in kept.items()):
        if used + size <= limit:
            break
        if transport(url, method='HEAD')[0] == 200:
            (private / kept[url]['file']).unlink(missing_ok=True)
            used -= kept.pop(url)['size']
    return used + size <= limit


def url_hash(url):
    return sha256(url.encode()).digest()[:8]


def already_read(folder, urls):
    """Which of these files have a reading. Eight bytes each in a file for each month, so what a run transfers does
    not grow with the text of the addresses, and past months never change."""
    wanted = {url_hash(url): url for url in urls}
    found = set()
    for month in sorted(folder.glob('*.bin')):
        data = month.read_bytes()
        found.update(wanted[data[i:i + 8]] for i in range(0, len(data), 8) if data[i:i + 8] in wanted)
    return found


def read_again(receipts):
    """The weak readings that rows of the record's pages name."""
    jobs = {}
    for row in receipts:
        if row.get('weak') and row.get('sha256'):
            jobs[row['url']] = dict(control=row['control'], title=row['title'], sha256=row['sha256'],
                                    attempt=max(row['attempt'], jobs.get(row['url'], {}).get('attempt', 0)),
                                    deferred='/atas/' in row['url'] or '/contratos/' in row['url'])
    return jobs


class OutOfTime(BaseException):
    """Not an Exception, so that no reader takes it for a file it cannot read."""


@contextmanager
def until(deadline):
    """Interrupt what runs inside, wherever it is, when the deadline arrives."""
    if deadline == float('inf'):
        yield
        return

    def expire(*_):
        raise OutOfTime

    previous = signal.signal(signal.SIGALRM, expire)
    signal.setitimer(signal.ITIMER_REAL, max(deadline - elapsed(), .001))
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


_CLOCK = getattr(time, 'CLOCK_BOOTTIME', time.CLOCK_MONOTONIC)


def elapsed():
    """Monotonic clock that keeps counting while the machine sleeps."""
    return time.clock_gettime(_CLOCK)


def spent(cpu):
    """What this process and the programs it ran, such as the OCR, have taken."""
    own, children = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
    return dict(cpu_seconds=own.ru_utime + own.ru_stime + children.ru_utime + children.ru_stime - cpu,
                peak_memory_bytes=max(own.ru_maxrss, children.ru_maxrss) * (1 if sys.platform == "darwin" else 1024))


def run(responses, folder, private, *, transport, ocr=None, reread=False, limit=LIMIT, seconds=None, receipts=()):
    started, cpu = elapsed(), spent(0)['cpu_seconds']
    deadline = started + seconds if seconds is not None else float('inf')
    now = datetime.now(timezone.utc)
    if private.resolve().is_relative_to(folder.resolve()) or folder.resolve().is_relative_to(private.resolve()):
        raise ValueError('use pastas separadas para o registro e a área privada')
    pages = folder / 'pages'
    pages.mkdir(parents=True, exist_ok=True)
    private.mkdir(mode=0o700, parents=True, exist_ok=True)
    statefile = private / 'documents.json'
    state = json.loads(statefile.read_bytes()) if statefile.exists() else dict(pending={}, kept={})
    # `kept` holds only the files whose original stays, so it is bounded by the private area.
    pending, kept = state['pending'], state['kept']
    done = private / 'done'
    done.mkdir(exist_ok=True)
    # A killed run leaves the file it was writing.
    for partial in pages.glob('*.tmp'):
        partial.unlink()
    invalid = discover(responses, pending)
    for url in already_read(done, pending):
        del pending[url]
    atomic(statefile, encode(state))
    ocr = ocr or Tesseract()

    def priority(url):
        doc = jobs[url]
        end = instant(doc['deadline']) if doc.get('deadline') else now
        # A file that ran out of time goes ahead of the others, or behind them when a whole run could not download it.
        return (doc.get('turn', 0), 2 if doc['deferred'] else 0 if end > now else 1, end, url)

    jobs = read_again(receipts) | kept if reread else pending
    report = dict(read=0, pending=0, gaps=0)
    if invalid:
        report['invalid_responses'] = invalid
    # The budget is replaced from these, so they are what each file took on this machine.
    usage = dict(downloaded_bytes=0, download_seconds=0.0, read_seconds=0.0, peak_temporary_bytes=0,
                 pages=dict(native=0, image=0, unread=0))
    finished, errors, readable = [], Counter(), False
    for url in sorted(jobs, key=priority):
        if elapsed() >= deadline:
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
            status, checksum, rows, cut, error_name = 200, None, [], False, None
            try:
                if not original.exists():
                    asked = elapsed()
                    with until(deadline):
                        status, _, body = transport(url)
                    usage['download_seconds'] += elapsed() - asked
                    if status == 200:
                        usage['downloaded_bytes'] += len(body)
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
                if not checksum:
                    rows.append(dict(method='unread', error=f'HTTP {status}'))
                else:
                    with tempfile.TemporaryDirectory(dir=folder) as work:
                        asked = elapsed()
                        try:
                            with until(deadline):
                                for row in read(original, Path(work), ocr):
                                    rows.append(row)
                        except Exception as error:
                            # No file may stop the queue, whatever it makes a reader raise. KeyboardInterrupt,
                            # SystemExit and OutOfTime are not Exceptions.
                            error_name = f'{type(error).__module__}.{type(error).__qualname__}'.removeprefix('builtins.')
                            errors[error_name] += 1
                            rows.append(dict(method='unread', error=error_name))
                            print(f'::warning::a leitura de um arquivo falhou com {error_name}: {url}', flush=True)
                        finally:
                            usage['read_seconds'] += elapsed() - asked
                            # A package's files stay expanded until the whole of it is read.
                            expanded = sum(path.stat().st_size for path in Path(work).rglob('*') if path.is_file())
                            usage['peak_temporary_bytes'] = max(usage['peak_temporary_bytes'], size + expanded)
            except OutOfTime:
                cut = True
            # A file started late gets a whole run next. One that had it keeps what was read, if it arrived at all.
            if cut and (report['read'] or not checksum):
                doc['turn'] = -1 if report['read'] or report['gaps'] else 1
                candidate.unlink(missing_ok=True)
                break
            if cut:
                rows.append(dict(method='unread', error='TimeLimit'))
            if checksum:
                readable = readable or not error_name or any(row['method'] != 'unread' for row in rows)
            for row in rows if checksum else ():
                usage['pages'][row['method']] += 1
            weak = any(row['method'] != 'native' for row in rows)
            retained = stored.is_file() or url in kept
            if weak and checksum and not retained and evict(private, kept, size, transport, limit):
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
        if receipt['retained']:
            kept[url] = {**doc, **receipt, 'file': key}
        if url in pending:
            del pending[url]
            finished.append(url_hash(url))
        report['read'] += 1
        report['gaps'] += bool(receipt['unread'] or receipt['weak'] and not receipt['retained'])
    atomic(statefile, encode(state))
    # Only after the state: a run killed before this finds the file still pending and takes its reading from the pages.
    with (done / f'{now:%Y-%m}.bin').open('ab') as file:
        file.write(b''.join(finished))
    report['pending'] = len(pending)
    if errors:
        report['read_errors'] = dict(errors)
        # One bad file among others is a gap. When none could be read, suspect the reader.
        if not readable:
            report['reader_failed'] = True
            print('::error::nenhum arquivo tentado nesta execução pôde ser lido', flush=True)
    report['usage'] = usage | spent(cpu) | dict(seconds=elapsed() - started)
    return report
