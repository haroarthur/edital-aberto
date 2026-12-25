"""Turn saved PNCP capture JSONL into the published five-column response format."""
import argparse
import base64
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import duckdb

from edital_aberto.search.index import index_day
from edital_aberto.tables.__main__ import build


def prepare(captures, output):
    days = defaultdict(list)
    with captures.open(encoding='utf-8') as stream:
        for line in stream:
            capture = json.loads(line).get('capture')
            if capture is None:
                continue
            at = datetime.fromisoformat(capture['observed_at'])
            day = at.astimezone(ZoneInfo('America/Sao_Paulo')).date()
            body = capture['body']
            days[day].append((capture['endpoint'], capture['url'], at, capture['status'],
                              base64.b64decode(body) if body is not None else None))
    with duckdb.connect() as db:
        db.execute('CREATE TABLE responses (route VARCHAR, url VARCHAR, seen_at TIMESTAMPTZ, status INTEGER, body BLOB)')
        for day, rows in sorted(days.items()):
            path = output / 'responses' / day.strftime('%Y/%m/%d.parquet')
            path.parent.mkdir(parents=True, exist_ok=True)
            db.executemany('INSERT INTO responses VALUES (?, ?, ?, ?, ?)', rows)
            db.execute('COPY responses TO ?', [str(path)])
            db.execute('DELETE FROM responses')
            yield path


def document(published):
    """One page of a tender the captures hold, indexed, so that search and fetch have a document to open."""
    receipt = dict(url='https://pncp.gov.br/pncp-api/v1/orgaos/11270608000152/compras/2026/7/arquivos/1',
                   control='11270608000152-1-000007/2026', title='Edital', at='2026-07-01T12:00:00-03:00', attempt=1,
                   sha256=None, size=None)
    page = published / 'pages' / 'edital.jsonl'
    page.parent.mkdir(parents=True, exist_ok=True)
    row = dict(receipt, page=1, text='Cláusula 1. Fornecimento de medicamentos para o município.', method='native')
    page.write_text(json.dumps(receipt) + '\n' + json.dumps(row) + '\n', encoding='utf-8')
    index_day(published, '2026-07-01', [page])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--captures', type=Path, default=Path('tests/fixtures/pncp/live/sergipe-five.jsonl'))
    args = parser.parse_args()
    published = args.output / 'derived' / 'public'
    build(published, list(prepare(args.captures, args.output)))
    document(published)


if __name__ == '__main__':
    main()
