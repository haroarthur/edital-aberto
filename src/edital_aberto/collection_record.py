"""Local staging and the five columns of the response record."""
import base64
import fcntl
import json
import os
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile

import duckdb


COLUMNS = {"route": "VARCHAR", "url": "VARCHAR", "seen_at": "TIMESTAMPTZ", "status": "INTEGER", "body": "VARCHAR"}


def encode(response):
    return json.dumps(dict(zip(COLUMNS, response[:-1])) | {
        "body": None if response[-1] is None else base64.b64encode(response[-1]).decode("ascii")
    }, default=lambda date: date.isoformat(), separators=(",", ":")).encode() + b"\n"


def decode(line):
    response = json.loads(line)
    return *(response[name] for name in list(COLUMNS)[:-1]), None if response["body"] is None else base64.b64decode(response["body"])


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


def record_files(root):
    return sorted((root / "responses").glob("*/*/*.parquet"))


@contextmanager
def staging(root):
    """The folder of responses not yet in the record, held by one process at a time."""
    folder = root / "staged"
    folder.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        # A join that ran beside a collection would leave the answers still being written out of every day.
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield folder
    except BlockingIOError as error:
        raise ValueError("outra execução está usando esta pasta") from error
    finally:
        os.close(descriptor)


def repair_tail(path):
    with path.open("rb+") as stream:
        end = stream.seek(0, os.SEEK_END)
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


def unjoined(root, staged):
    """The finished logs whose answers are in no day of the record."""
    return [log for log in sorted(staged.glob("**/*.jsonl"))
            if log.parent == staged or not record_path(root, date.fromisoformat(log.parent.name)).exists()]


def join_day(root, day):
    target = record_path(root, day)
    if target.exists():
        return target
    if (files := record_files(root)) and files[-1] > target:
        raise ValueError("o registro já tem um dia posterior")
    with staging(root) as staged:
        folder = staged / day.isoformat()
        folder.mkdir(exist_ok=True)
        # Moving the logs before writing keeps each answer in one file, even when a join is killed halfway.
        for log in unjoined(root, staged):
            log.rename(folder / log.name)
        logs = [str(log) for log in sorted(folder.glob("*.jsonl")) if log.stat().st_size]
        if not logs:
            raise ValueError("não há respostas para o dia")
        target.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=target.parent, delete=False) as stream:
            temporary = Path(stream.name)
        try:
            with duckdb.connect(config={"threads": 2}) as db:
                # DuckDB versions bind COPY's destination and its source query in different orders.
                rows = db.read_json(logs, format="newline_delimited", columns=COLUMNS, maximum_object_size=1 << 28)
                # The writer holds each group whole in memory, and DuckDB's default puts a full day, about
                # 1.6 GB of bodies, in one. The file is no larger with small groups.
                rows.project("route, url, seen_at, status, from_base64(body) AS body").write_parquet(
                    str(temporary), compression="zstd", row_group_size=4096)
            with temporary.open("rb") as written:
                os.fsync(written.fileno())
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
    return target
