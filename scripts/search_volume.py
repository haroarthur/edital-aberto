"""Index a first national day and an ordinary day, offline, and record time, memory, temp disk and bytes.

The days use the page counts in specs/architecture.md and the command's own memory and disk limits. The pages are
cut from real notice texts, such as the public set search-measure downloads, each with one line of its own, spread
across many files and tenders. This is not a recorded national extract, and it does not call the PNCP.

    python scripts/search_volume.py OUTPUT TEXTS

TEXTS is a folder of that set's .jsonl files, or one text file or PDF.
"""
import json
import os
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path

from edital_aberto.search.passages import json_lines, words

COUNTS = (('primeiro-dia', '2026-01-01', 57_000), ('dia-comum', '2026-01-02', 235_000))
TENDERS = 500
PAGE = 2_100  # characters, about a page of the Sergipe readings


def page_texts(path):
    path = Path(path)
    if path.is_dir():
        texts = [json.loads(line).get('document_text') or ''
                 for file in sorted(path.glob('*.jsonl')) for line in json_lines(file.read_text(encoding='utf-8'))]
    elif path.suffix.lower() == '.pdf':
        from edital_aberto.documents.readers import Tesseract, pdf_pages
        texts = [page.get('text') or '' for page in pdf_pages(path, path.parent, Tesseract())]
    else:
        texts = [path.read_text(encoding='utf-8')]
    pages = [text[start:start + PAGE] for text in texts for start in range(0, len(text), PAGE)]
    if not pages:
        raise ValueError(f'{path.name} não tem texto de página')
    return pages


def control(number):
    return f'{number:014d}-1-000001/2026'


def build_day(folder, texts, day, count, first, tenders=TENDERS):
    """Many files, one per tender, in one folder so that search finds every page by its name."""
    files, written = [], 0
    per_tender, extra = divmod(count, tenders)
    for number in range(min(tenders, count)):
        pages = per_tender + (number < extra)
        path = folder / f'{day}-{number:04d}.jsonl'
        receipt = dict(url=f'https://pncp.gov.br/pncp-api/v1/orgaos/{control(number)[:14]}/compras/2026/1/arquivos/{day}',
                       control=control(number), title=day, at=f'{day}T12:00:00-03:00', attempt=0, sha256=None, size=None)
        with path.open('w', encoding='utf-8') as handle:
            handle.write(json.dumps(receipt, ensure_ascii=False) + '\n')
            for page in range(1, pages + 1):
                body = texts[(first + written) % len(texts)]
                written += 1
                row = dict(receipt, page=page, text=f'{body}\nPágina {first + written} do dia {day}.', method='native')
                handle.write(json.dumps(row, ensure_ascii=False) + '\n')
        files.append(path)
    return files


def run_limited(args, work):
    """One day, or one question, in its own process, so its memory and temporary disk are its own."""
    started, peak = time.monotonic(), 0
    with subprocess.Popen([sys.executable, '-c', CHILD, json.dumps(args)], text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        while True:
            # The work folder is removed when the day ends, so its peak is sampled while the day runs.
            peak = max(peak, _tree(work))
            try:
                out, err = child.communicate(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                continue
    measured = dict(segundos=round(time.monotonic() - started, 1), disco_temporario_bytes=peak)
    if child.returncode:
        return measured | dict(erro=(err.strip() or out.strip() or f'código {child.returncode}')[-2000:])
    return measured | json.loads(out.strip().splitlines()[-1])


CHILD = r"""
import json, resource, sys
# 16 GB, the free machine's memory. Where the OS ignores the limit, DuckDB still stops at the command's own limit.
try:
    resource.setrlimit(resource.RLIMIT_AS, (16 * 1024 ** 3, 16 * 1024 ** 3))
except (ValueError, OSError):
    pass


def peak():
    used = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return used if sys.platform == 'darwin' else used * 1024


args = json.loads(sys.argv[1])
if args[0] == 'index':
    from edital_aberto.search.__main__ import main
    code = main(args[1:])
    print(json.dumps(dict(memoria_bytes=peak())))
    raise SystemExit(code)
from edital_aberto.search.query import Index, excerpts, search_documents
index = Index(args[1], args[2])
found = search_documents(index, args[3], args[4])
shown = excerpts(index, found['ordenados'][:20])
print(json.dumps(dict(baixado_bytes=sum(index.opened.values()), trechos=len(found['ordenados']),
                      com_texto=sum(bool(hit.get('trecho')) for hit in shown), memoria_bytes=peak())))
"""


def main_volume(folder, source, counts=None):
    if counts is None:
        sample = os.environ.get('SEARCH_VOLUME_COUNTS')
        counts = (('amostra', '2026-01-01', int(sample)),) if sample else COUNTS
    texts = page_texts(source)
    folder = Path(folder)
    derived, pages = folder / 'derived', folder / 'pages'
    pages.mkdir(parents=True, exist_ok=True)
    reports = []

    def keep(report):
        reports.append(report)
        (folder / 'volume.json').write_text(json.dumps(reports, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(report, ensure_ascii=False), flush=True)
        return 'erro' not in report

    def step(name, args, **more):
        work = folder / 'work' / name
        work.mkdir(parents=True, exist_ok=True)
        args = [*args, '--work', str(work)] if args[0] == 'index' else args
        return keep(dict(dia=name, **more, **run_limited(args, work)))

    first = 0
    for name, day, count in counts:
        files = build_day(pages, texts, day, count, first)
        first += count
        if not step(name, ['index', str(derived), '--day', day, *map(str, files)], paginas=count, arquivos=len(files)):
            return 1
        keep(dict(dia=f'{name}-publicado', bytes_publicados=_tree(derived / 'search' / day)))
    if not step('juncao', ['index', str(derived), '--join', counts[0][1][:7]]):
        return 1
    # Words of a real notice, in several phrasings, over every tender and over one state's share of them.
    asked = words(texts[0])
    phrasings = [' '.join(asked[start:start + 4]) for start in range(0, 20, 4)]
    answered = [step(f'pergunta-{name}', ['ask', str(derived), str(pages), phrasings, listed], contratacoes=len(listed))
                for name, listed in (('nacional', [control(number) for number in range(TENDERS)]),
                                     ('estado', [control(number) for number in range(0, TENDERS, 27)]))]
    return 0 if all(answered) else 1


def _tree(path):
    total = 0
    for item in Path(path).rglob('*'):
        with suppress(FileNotFoundError):  # the day drops its own files while this samples them
            total += item.stat().st_size if item.is_file() else 0
    return total


if __name__ == '__main__':
    raise SystemExit(main_volume(sys.argv[1], sys.argv[2]))
