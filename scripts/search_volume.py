"""Index a first national day and an ordinary day, offline, and print time, memory, temp disk and bytes written.

The pages are the measured counts from specs/architecture.md, built by repeating a real fixture page with one
unique line each. This is not a recorded national extract.
"""
import json
import resource
import sys
import threading
import time
from pathlib import Path

from edital_aberto.search.__main__ import main

COUNTS = (('primeiro-dia', '2026-01-01', 57_000), ('dia-comum', '2026-01-02', 235_000))


def main_volume(folder, fixture):
    text = Path(fixture).read_text(encoding='utf-8')
    record = Path(folder) / 'pages'
    record.mkdir(parents=True)
    for name, day, count in COUNTS:
        path = record / f'{name}.jsonl'
        receipt = dict(url='https://pncp.gov.br/pncp-api/v1/orgaos/00918900000112/compras/2026/1/arquivos/1',
                       control='00918900000112-1-000001/2026', title=name, at=f'{day}T12:00:00-03:00',
                       attempt=1, sha256=None, size=None)
        with path.open('w', encoding='utf-8') as handle:
            handle.write(json.dumps(receipt, ensure_ascii=False) + '\n')
            for number in range(1, count + 1):
                page = dict(receipt, page=number, text=f'{text}\nPágina {number} deste dia.', method='native')
                handle.write(json.dumps(page, ensure_ascii=False) + '\n')
        work = Path(folder) / 'work'
        work.mkdir(exist_ok=True)
        peak = {'bytes': 0}
        stop = threading.Event()

        def watch():
            while not stop.is_set():
                size = sum(item.stat().st_size for item in work.rglob('*') if item.is_file())
                peak['bytes'] = max(peak['bytes'], size)
                stop.wait(0.5)

        started = time.monotonic()
        watcher = threading.Thread(target=watch)
        watcher.start()
        code = main([str(Path(folder) / 'derived'), '--day', day, str(path), '--work', str(work)])
        stop.set()
        watcher.join()
        elapsed = time.monotonic() - started
        written = sum(item.stat().st_size for item in (Path(folder) / 'derived' / 'search' / day).rglob('*') if item.is_file())
        # macOS reports ru_maxrss in bytes.
        memory = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        print(json.dumps(dict(dia=name, paginas=count, segundos=round(elapsed, 1), memoria_bytes=memory,
                              disco_temporario_bytes=peak['bytes'], bytes_publicados=written, codigo=code)))
        if code:
            return code
    return 0


if __name__ == '__main__':
    raise SystemExit(main_volume(sys.argv[1], sys.argv[2]))
