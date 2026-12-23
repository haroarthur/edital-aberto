"""Local staging and the five columns of the response record."""
import base64
import json
import os
from datetime import UTC
from pathlib import Path
from tempfile import NamedTemporaryFile

import duckdb


COLUMNS = "route, url, seen_at, status, body"


def encode(response):
    return json.dumps(dict(zip(COLUMNS.split(", "), response[:-1])) | {
        "body": None if response[-1] is None else base64.b64encode(response[-1]).decode("ascii")
    }, default=lambda date: date.isoformat(), separators=(",", ":")).encode() + b"\n"


def save_state(path, state):
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(json.dumps(state, separators=(",", ":"), ensure_ascii=False).encode())
            stream.flush()
            os.fsync(stream.fileno())
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def record_path(root, day):
    return root / "responses" / (day.strftime("%Y/%m/%d") + ".parquet")


def staged(root, day):
    return root / "staged" / day.isoformat()


def repair_tail(path):
    with path.open("rb+") as stream:
        end = stream.seek(0, os.SEEK_END)
        if not end:
            return
        # A killed writer can leave only its final observation incomplete.
        while end:
            start = max(0, end - 65536)
            stream.seek(start)
            chunk = stream.read(end - start)
            if (line := chunk.rfind(b"\n")) >= 0:
                stream.truncate(start + line + 1)
                return
            end = start
        stream.truncate(0)


def join_day(root, day):
    target = record_path(root, day)
    if target.exists():
        return target
    logs = sorted(staged(root, day).glob("*.jsonl"))
    for log in logs:
        repair_tail(log)
    logs = [str(log) for log in logs if log.stat().st_size]
    if not logs:
        raise ValueError("não há respostas para o dia")
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        with duckdb.connect(config={"threads": 2}) as db:
            # DuckDB versions bind COPY's destination and its source query in different orders.
            rows = db.read_json(logs, format="newline_delimited", columns={
                "route": "VARCHAR", "url": "VARCHAR", "seen_at": "TIMESTAMPTZ", "status": "INTEGER", "body": "VARCHAR",
            })
            rows.project("route, url, seen_at, status, from_base64(body) AS body").write_parquet(
                str(temporary), compression="zstd")
        with temporary.open("rb") as stream:
            os.fsync(stream.fileno())
        try:
            os.link(temporary, target)
        except FileExistsError:
            pass
    finally:
        temporary.unlink(missing_ok=True)
    return target


def archived_responses(root, routes):
    with duckdb.connect(config={"threads": 2}) as db:
        for path in sorted((root / "responses").glob("*/*/*.parquet")):
            # Convert in SQL so versions that use pytz for Python TIMESTAMPTZ values can replay without it.
            cursor = db.execute("""SELECT route, url, timezone('UTC', seen_at), status, body
                FROM read_parquet(?) WHERE route IN (SELECT unnest(?)) ORDER BY seen_at""", [str(path), routes])
            while batch := cursor.fetchmany(256):
                for route, url, seen_at, status, body in batch:
                    yield route, url, seen_at.replace(tzinfo=UTC), status, body
