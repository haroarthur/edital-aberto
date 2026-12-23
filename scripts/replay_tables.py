"""Turn saved PNCP capture JSONL into the published five-column response format."""
import argparse
import base64
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import duckdb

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
                              base64.b64decode(body).decode('utf-8') if body is not None else None))
    with duckdb.connect() as db:
        db.execute('CREATE TABLE responses (route VARCHAR, url VARCHAR, seen_at TIMESTAMPTZ, status INTEGER, body VARCHAR)')
        for day, rows in sorted(days.items()):
            path = output / 'responses' / day.strftime('%Y/%m/%d.parquet')
            path.parent.mkdir(parents=True, exist_ok=True)
            db.executemany('INSERT INTO responses VALUES (?, ?, ?, ?, ?)', rows)
            db.execute('COPY responses TO ?', [str(path)])
            db.execute('DELETE FROM responses')
            yield path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--captures', type=Path, default=Path('tests/fixtures/pncp/live/sergipe-five.jsonl'))
    args = parser.parse_args()
    build(args.output / 'derived' / 'public', list(prepare(args.captures, args.output)))


if __name__ == '__main__':
    main()
