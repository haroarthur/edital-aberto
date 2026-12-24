"""Index a first national day and an ordinary day, offline, and record time, memory, temp disk and bytes.

The days use the page counts in specs/architecture.md. Each page is a full page from a real fixture, spread
across many files and tenders. This is not a recorded national extract, and it does not call the PNCP.
"""
import json
import os
import resource
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path

from edital_aberto.search.passages import words

COUNTS = (('primeiro-dia', '2026-01-01', 57_000), ('dia-comum', '2026-01-02', 235_000))
TENDERS = 500
# The free machine's table budget, so a day that would not fit stops inside DuckDB instead of filling the disk.
MEMORY, TEMP = '8.5GB', '6.5GB'


def fixture_text(path):
    path = Path(path)
    if path.suffix.lower() == '.pdf':
        from edital_aberto.documents.readers import Tesseract, pdf_pages
        pages = [page.get('text') or '' for page in pdf_pages(path, path.parent, Tesseract()) if page.get('text')]
        if not pages:
            raise ValueError(f'{path.name} não tem texto de página')
        return pages
    return [path.read_text(encoding='utf-8')]


def build_day(folder, texts, day, count, tenders=TENDERS):
    """Many files, one per tender, each a full fixture page plus one unique line."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    files, written = [], 0
    per_tender = max(1, count // tenders)
    extra = count - per_tender * tenders
    for number in range(tenders if count >= tenders else count):
        pages = per_tender + (1 if number < extra else 0)
        if pages <= 0:
            continue
        control = f'{number:014d}-1-000001/2026'
        path = folder / f'{day}-{number:04d}.jsonl'
        receipt = dict(url=f'https://pncp.gov.br/pncp-api/v1/orgaos/{control[:14]}/compras/2026/1/arquivos/1',
                       control=control, title=day, at=f'{day}T12:00:00-03:00', attempt=1, sha256=None, size=None)
        with path.open('w', encoding='utf-8') as handle:
            handle.write(json.dumps(receipt, ensure_ascii=False) + '\n')
            for page in range(1, pages + 1):
                body = texts[(written + page) % len(texts)]
                row = dict(receipt, page=page, text=f'{body}\nPágina {written + page} do dia {day}.', method='native')
                handle.write(json.dumps(row, ensure_ascii=False) + '\n')
            written += pages
        files.append(path)
    return files


def run_limited(args, work):
    """One day, or one question, in its own process, with the free machine's memory and temp limits."""
    env = os.environ | dict(SEARCH_MEMORY_LIMIT=MEMORY, SEARCH_TEMP_LIMIT=TEMP, SEARCH_VOLUME_CHILD='1')
    started, peak = time.monotonic(), 0
    with subprocess.Popen([sys.executable, '-c', CHILD, json.dumps(args), str(work)], env=env, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        while True:
            # The work folder is removed when the day ends, so its peak is sampled while the day runs.
            peak = max(peak, _tree(work))
            try:
                out, err = child.communicate(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                continue
    if child.returncode:
        raise RuntimeError(err.strip() or out.strip() or f'código {child.returncode}')
    report = json.loads(out.strip().splitlines()[-1])
    report.update(segundos=round(time.monotonic() - started, 1), disco_temporario_bytes=peak)
    return report


CHILD = r"""
import json, resource, sys
from pathlib import Path
# 16 GB, the free machine's memory. Where the OS ignores the limit, DuckDB still stops at SEARCH_MEMORY_LIMIT.
try:
    resource.setrlimit(resource.RLIMIT_AS, (16 * 1024 ** 3, 16 * 1024 ** 3))
except (ValueError, OSError):
    pass
args, work = json.loads(sys.argv[1]), Path(sys.argv[2])
if args[0] == 'index':
    from edital_aberto.search.__main__ import main
    code = main(args[1:])
    memory = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(json.dumps(dict(codigo=code, memoria_bytes=memory)))
    raise SystemExit(code)
from edital_aberto.search.query import Index, search_documents
index = Index(args[1], args[2])
found = search_documents(index, [args[3]], args[4])
print(json.dumps(dict(baixado_bytes=found['baixado_bytes'], trechos=len(found['ordenados']),
                      memoria_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)))
"""


def main_volume(folder, fixture, counts=None):
    if counts is None:
        sample = os.environ.get('SEARCH_VOLUME_COUNTS')
        counts = (('amostra', '2026-01-01', int(sample)),) if sample else COUNTS
    texts = fixture_text(fixture)
    folder = Path(folder)
    derived = folder / 'derived'
    reports = []
    for name, day, count in counts:
        files = build_day(folder / 'pages' / day, texts, day, count)
        work = folder / 'work' / day
        work.mkdir(parents=True, exist_ok=True)
        report = run_limited(['index', str(derived), '--day', day, *map(str, files), '--work', str(work)], work)
        report.update(dia=name, paginas=count, arquivos=len(files),
                      bytes_publicados=_tree(derived / 'search' / day))
        reports.append(report)
        if report.get('codigo'):
            break
    if reports and not reports[-1].get('codigo'):
        (folder / 'work' / 'join').mkdir(parents=True, exist_ok=True)
        join = run_limited(['index', str(derived), '--join', counts[0][1][:7], '--work', str(folder / 'work' / 'join')],
                           folder / 'work' / 'join')
        reports.append(dict(dia='juncao', **join))
        # The fixture's own first words are in every page, which is the heaviest list a question can open.
        word = ' '.join(words(texts[0])[:5])
        national = run_limited(['ask', str(derived), str(folder / 'pages'), word, None], folder / 'work' / 'ask')
        state_tenders = [f'{number:014d}-1-000001/2026' for number in range(0, TENDERS, 27)]
        state = run_limited(['ask', str(derived), str(folder / 'pages'), word, state_tenders],
                            folder / 'work' / 'state')
        reports.append(dict(dia='pergunta-nacional', **national))
        reports.append(dict(dia='pergunta-estado', **state))
    (folder / 'volume.json').write_text(json.dumps(reports, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(reports, ensure_ascii=False))
    return 0 if reports and not any(item.get('codigo') for item in reports) else 1


def _tree(path):
    path = Path(path)
    if not path.exists():
        return 0
    total = 0
    for item in path.rglob('*'):
        with suppress(FileNotFoundError):  # the day drops its own files while this samples them
            total += item.stat().st_size if item.is_file() else 0
    return total


if __name__ == '__main__':
    raise SystemExit(main_volume(sys.argv[1], sys.argv[2]))
