"""The scheduled run: collect and read, and once for each closed day add it to the record and publish its tables.

Each run starts on an empty machine. It brings back the state the last one saved, and saves it again at the end. A run
that dies leaves the last saved state whole, so the next one goes on from there.
"""
import argparse
import hashlib
import http.client
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import time
import urllib.error
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from .collect import collect
from .collection_record import decode, join_day, record_files, record_path, repair_tail, unjoined
from .collection_source import BRAZIL, dates, list_page, open_filters, request
from .pncp import client, endpoints as e
from .pncp.client import elapsed
from .pncp.identifiers import canonical_json
from .stores import open_stores
from .tables.__main__ import kept_differences
from .tables.archive import CATALOG, DATA_DIR, attach_lake, catalog_info, load_extensions, parse_source, referenced_files

# PNCP's maintenance starts at this hour of Brazil and lasts one hour (LAI request 18002.015781/2026-20).
MAINTENANCE_HOUR = 4
# Closer to it than this, a run has no time left for calls to PNCP.
MARGIN = timedelta(minutes=5)
# Long runs work in 45-minute turns so finished turns save, closed days publish early, and failed parts retry in-run.
TURN = 2700
# Collector.due retries failed parts on an hourly schedule; waiting an hour between non-budget turns matches it.
RETRY_WAIT = 3600
STORE_WAIT = 60
MANIFEST, BLOBS, REFUSED = "manifest.json", "blobs/", "refused.json"
# The last day this collection joined. A state that names an earlier day than the record's last is older than the archive.
JOINED = "joined"
COLLECTION = ("state.json", "differences.json", "second_reading.json", "staged", "responses", JOINED)
# What the next run cannot get anywhere else.
SAVED = (*COLLECTION, "documents/pages", "private/documents.json", "private/done")
WORK_PATHS = (*SAVED, MANIFEST, "documents", "private")
PAGE_COLUMNS = dict(url="VARCHAR", control="VARCHAR", title="VARCHAR", at="TIMESTAMPTZ", attempt="INTEGER",
                    sha256="VARCHAR", size="BIGINT", weak="BOOLEAN", retained="BOOLEAN", unread="INTEGER",
                    readers="STRUCT(reader VARCHAR, version VARCHAR)[]", member="VARCHAR", member_sha256="VARCHAR",
                    member_size="BIGINT", page="INTEGER", locator="VARCHAR", text="VARCHAR", method="VARCHAR",
                    reader="VARCHAR", version="VARCHAR", error="VARCHAR")
# The list whose first reading is checked against a second one: the largest that the daily update lists have.
SECOND_LIST = 6


def say(**facts):
    print(canonical_json(facts), flush=True)


def files_under(folder):
    return [folder] if folder.is_file() else sorted(path for path in folder.rglob("*") if path.is_file())


def restore(store, work):
    if MANIFEST not in store.list(MANIFEST):
        return False
    copy = work / "manifest.json"
    store.download([(MANIFEST, copy)])
    store.download([(BLOBS + digest, work / path) for path, digest in json.loads(copy.read_bytes()).items()])
    return True


def originals_kept(work):
    path = work / "private/documents.json"
    return {doc["file"] for doc in json.loads(path.read_bytes())["kept"].values()} if path.exists() else set()


def save(store, originals, work, held):
    """Every original on this machine leaves before the state that may count on it. Of those `held` when the run
    started, the ones that made room are deleted only after that state stopped counting on them. The manifest goes
    last and names every file by its content, so a save cut halfway leaves the one before it."""
    # An original is named by the 64 digits of the SHA-256 of its address.
    local = [path for path in (work / "private").glob("*") if path.is_file() and len(path.name) == 64]
    there = originals.list()
    originals.upload([(path, path.name) for path in local if path.name not in there])
    saved = {}
    for path in (path for name in SAVED for path in files_under(work / name)):
        with path.open("rb") as stream:
            saved[path] = BLOBS + hashlib.file_digest(stream, "sha256").hexdigest()
    before = store.list(BLOBS)
    store.upload([(path, key) for key, path in {key: path for path, key in saved.items()}.items() if key not in before])
    manifest = work / "manifest.json"
    manifest.write_text(json.dumps({path.relative_to(work).as_posix(): key.removeprefix(BLOBS) for path, key in saved.items()}))
    store.upload([(manifest, MANIFEST)])
    store.delete(before - set(saved.values()))
    originals.delete((held - originals_kept(work)) & originals.list())
    for path in local:
        path.unlink()


def read_catalog(public, address):
    if CATALOG not in public.list(CATALOG):
        return None
    remote, _ = parse_source(address)
    with duckdb.connect() as db:
        load_extensions(db, remote=remote)
        attach_lake(db, address, alias="lake", read_only=True)
        return catalog_info(db, "lake")


def publish(public, out):
    """New data files go first, then the DuckLake catalog last, and only then do unreferenced or legacy files leave.

    Says how much history the tables brought to this machine, how much left it and how long that took."""
    started = time.monotonic()
    existing = public.list(f"{DATA_DIR}/")
    data_files = [(path, path.relative_to(out).as_posix()) for path in files_under(out)
                  if path.relative_to(out).as_posix().startswith(f"{DATA_DIR}/")]
    new = [(path, key) for path, key in data_files if key not in existing]
    extras = [(out / name, name) for name in ("fields.csv",) if (out / name).exists()]
    moved = dict(downloaded_bytes=sum(path.stat().st_size for path, key in data_files if key in existing),
                 uploaded_bytes=sum(path.stat().st_size for path, _ in new + extras) + (out / CATALOG).stat().st_size)
    public.upload(new)
    if extras:
        public.upload(extras)
    public.upload([(out / CATALOG, CATALOG)])
    kept = referenced_files(out / CATALOG)
    stale = {key for key in public.list(f"{DATA_DIR}/") if key not in kept}
    # Remove any old-format files (tables/, open/, index/, catalog.json) left from before the DuckLake switch.
    for prefix in ("tables/", "open/", "index/", "catalog.json"):
        stale |= public.list(prefix)
    public.delete(stale)
    return moved | dict(publish_seconds=time.monotonic() - started)


def tables(*arguments):
    """Run the tables in their own process and say what it took."""
    started = time.monotonic()
    process = subprocess.Popen([sys.executable, "-m", "edital_aberto.tables", *map(str, arguments)])
    _, status, used = os.wait4(process.pid, 0)
    process.returncode = os.waitstatus_to_exitcode(status)
    if process.returncode:
        raise subprocess.CalledProcessError(process.returncode, process.args)
    return dict(seconds=time.monotonic() - started, cpu_seconds=used.ru_utime + used.ru_stime,
                peak_memory_bytes=used.ru_maxrss * (1 if sys.platform == "darwin" else 1024))


def join(work, day):
    """Turn what was read into the files of one day, with the lists that fell short since the last one."""
    join_day(work, day)
    (work / JOINED).write_text(day.isoformat())
    folder, differences = work / "staged" / day.isoformat(), work / "differences.json"
    found = json.loads(differences.read_bytes()) if differences.exists() else None
    (folder / "differences.json").write_text(json.dumps(dict(gaps=dict(differences=found or []))))
    differences.unlink(missing_ok=True)
    if pages := sorted((work / "documents/pages").glob("*.jsonl")):
        with duckdb.connect(config={"threads": 2}) as db:
            db.read_json([str(path) for path in pages], format="newline_delimited", columns=PAGE_COLUMNS,
                         maximum_object_size=1 << 28).write_parquet(str(folder / "pages.parquet"), compression="zstd",
                                                                    row_group_size=4096)
        for path in pages:
            path.unlink()


def finish_days(work, record, public, address):
    """Publish each joined day. Every step can be done again, so a run that died halfway is finished by the next."""
    if read_catalog(public, address) is None and public.list("catalog.json"):
        all_keys = sorted(record.list("responses/"))
        if all_keys:
            with TemporaryDirectory(dir=work, prefix=".switch-") as rev, TemporaryDirectory(dir=work, prefix=".publish-") as out:
                rev_path = Path(rev)
                record.download([(k, rev_path / k) for k in all_keys])
                usage = tables(out, "--rebuild", rev_path / "responses")
                usage |= publish(public, Path(out))
            say(migrated_days=len(all_keys), usage=usage)
    for folder in sorted((work / "staged").glob("????-??-??")):
        day = date.fromisoformat(folder.name)
        joined = record_path(work, day)
        key = joined.relative_to(work).as_posix()
        catalog = read_catalog(public, address)
        if not catalog or catalog["last_day"] < folder.name:
            if not joined.exists():
                continue
            files, pages = [(joined, key)], folder / "pages.parquet"
            if pages.exists():
                files.append((pages, "pages/" + key.removeprefix("responses/")))
            there = {name for _, name in files if name in record.list(name)}
            # A published file is never rewritten: the one already there is the day.
            record.upload([(path, name) for path, name in files if name not in there])
            if key in there:
                record.download([(key, joined)])
            with TemporaryDirectory(dir=work, prefix=".publish-") as out:
                if catalog is None:
                    # If earlier days exist in the record (e.g. published in the old format), rebuild the full DuckLake from the record.
                    all_keys = sorted(record.list("responses/"))
                    if len(all_keys) > 1 or (all_keys and all_keys != [key]):
                        with TemporaryDirectory(dir=work, prefix=".switch-") as rev:
                            rev_path = Path(rev)
                            record.download([(k, rev_path / k) for k in all_keys])
                            usage = tables(out, "--rebuild", rev_path / "responses", "--report", folder / "differences.json")
                    else:
                        usage = tables(out, "--day", joined, "--report", folder / "differences.json")
                else:
                    usage = tables(out, "--day", joined, "--report", folder / "differences.json", "--published", address)
                usage |= publish(public, Path(out))
            say(published=folder.name, usage=usage)
        shutil.rmtree(folder)
        joined.unlink(missing_ok=True)


def rebuild(where, work):
    record, public = open_stores(where)[:2]
    keys = sorted(record.list("responses/"))
    record.download([(key, work / "rebuild" / key) for key in keys])
    with TemporaryDirectory(dir=work, prefix=".publish-") as out:
        usage = tables(out, "--rebuild", work / "rebuild/responses")
        usage |= publish(public, Path(out))
    say(rebuilt_days=len(keys), usage=usage)


class Refused(Exception):
    pass


def ask(transport, route, control=None, page=1, argument=None):
    url, params = request(route, control, page, argument)
    interval = e.COLLECTION_INTERVALS.get(route, e.DETAIL_INTERVAL)
    status, _, body = transport(url, params, max_retries=2, throttle=lambda: time.sleep(interval),
                                before_attempt=lambda: None, on_attempt=lambda *_: None)
    say(route=route, status=status)
    if status in {401, 403, 429}:
        raise Refused(f"o PNCP recusou {route} com {status}")
    if status not in {200, 204, 404, 410, 422}:
        raise OSError(f"o PNCP não respondeu {route} ({status})")
    return status, body


def probe(transport, day):
    """A few calls of each route before the first collection, from the machine that will make them all."""
    closed = dates(day, day)
    answers = {route: ask(transport, route, argument=argument) for route, argument in (
        ("updates", closed | {"codigoModalidadeContratacao": SECOND_LIST}), ("open_proposals", open_filters(day)),
        ("publications", closed | {"codigoModalidadeContratacao": SECOND_LIST}), ("contract_updates", closed),
        ("contract_publications", closed), ("price_record_updates", closed))}

    def first(route):
        view = list_page(route, *answers[route], 1)
        return next(iter(view.rows), None) if view else None

    files = None
    if tender := first("open_proposals"):
        for route, argument in (("procurement", None), ("procurement_history", None), ("items", None), ("item_results", 1)):
            ask(transport, route, tender, argument=argument)
        status, body = ask(transport, "procurement_documents", tender)
        files = e.payload_rows(e.REGISTRY["procurement_documents"], status, e.decode_payload(body))[1]
    if contract := first("contract_updates"):
        ask(transport, "contract_history", contract)
        ask(transport, "contract_documents", contract)
    if ata := first("price_record_updates"):
        ask(transport, "price_record_history", ata)
    if files and (url := files[0][1].get("url")):
        status = transport(url, method="HEAD", max_retries=2, before_attempt=lambda: None, on_attempt=lambda *_: None)[0]
        say(route="arquivo", status=status)
        if status in {401, 403, 429}:
            raise Refused(f"o PNCP recusou um arquivo com {status}")


def second_reading(work, day, transport, now, closing):
    """Read one of the day's lists again, first page first, and say which records the first reading did not bring.
    True when the maintenance arrives before the last page."""
    filters = dates(day, day) | {"codigoModalidadeContratacao": SECOND_LIST}
    wanted = f"dataInicial={filters['dataInicial']}&dataFinal={filters['dataFinal']}&codigoModalidadeContratacao={SECOND_LIST}&"
    first = set()
    for log in unjoined(work, work / "staged"):
        with log.open("rb") as lines:
            for route, url, _, status, body in map(decode, lines):
                if route == "updates" and wanted in url and body:
                    page = int(url.split("pagina=")[1].split("&")[0])
                    if view := list_page(route, status, body, page):
                        first.update(view.rows)
    second, page, pages = set(), 1, 1
    while page <= pages:
        if now() >= closing:
            return True
        url, params = request("updates", None, page, filters)
        status, _, body = transport(url, params, max_retries=3, before_attempt=lambda: None, on_attempt=lambda *_: None,
                                    throttle=lambda: time.sleep(e.COLLECTION_INTERVALS["updates"]))
        view = list_page("updates", status, body, page)
        if view is None:
            return
        second.update(view.rows)
        page, pages = page + 1, view.pages
    found = dict(day=day.isoformat(), list=f"updates:{SECOND_LIST}", first=len(first), second=len(second),
                 only_first=sorted(first - second), only_second=sorted(second - first))
    (work / "second_reading.json").write_text(json.dumps(found))
    say(second_reading=found)


def read_documents(work, seconds, source):
    state = work / "private/documents.json"
    if source is None or not state.exists() or not json.loads(state.read_bytes())["pending"]:
        return None
    return subprocess.Popen([sys.executable, "-m", "edital_aberto.cli", "documents", str(work / "documents"),
                             str(work / "private"), *source, "--seconds", str(seconds)])


def stop(reader):
    """The reader stops itself at its budget. One that does not must not hold the machine."""
    try:
        return reader.wait(timeout=600)
    except subprocess.TimeoutExpired:
        reader.kill()
        return reader.wait()


def clear_paths(work, names):
    for name in names:
        shutil.rmtree(work / name, ignore_errors=True)
        if (work / name).is_file():
            (work / name).unlink()


def open_work(record, state, work):
    """Bring back the saved state and name the record's files. A state older than the archive would join answers older
    than days already recorded, so it is dropped as a lost one is."""
    restored = restore(state, work)
    keys = sorted(record.list("responses/"))
    joined = work / JOINED
    if restored and keys and day_of(keys[-1]) > (joined.read_text() if joined.exists() else ""):
        say(discarded="o estado gravado é mais antigo que o último dia do registro")
        clear_paths(work, COLLECTION)
    return keys


def day_of(key):
    return key.removeprefix("responses/").removesuffix(".parquet").replace("/", "-")


def find_documents(work):
    """Queue the files that the answers not yet joined name, without reading any."""
    from .documents.run import run as documents

    def answers():
        staged = work / "staged"
        for log in [*unjoined(work, staged), *sorted(staged.glob("*.partial"))]:
            repair_tail(log)
            with log.open("rb") as lines:
                for route, url, seen_at, status, body in map(decode, lines):
                    yield dict(route=route, url=url, seen_at=seen_at, status=status, body=body)

    report = documents(answers(), work / "documents", work / "private", transport=None, seconds=0)
    if "invalid_responses" in report:
        say(document_discovery=report)


_TRANSIENT_NAMES = {"TransportError", "ConnectError", "ReadError", "WriteError", "RemoteProtocolError",
                    "TimeoutException", "RequestException"}


def retry_delay(error):
    """Seconds to wait before retrying a transient store, DuckDB or tables failure, or None to stop."""
    chain = list(client.error_chain(error))
    if any(isinstance(item, (ssl.SSLCertVerificationError, Refused)) for item in chain):
        return None
    for item in chain:
        if isinstance(item, subprocess.CalledProcessError):
            return RETRY_WAIT
        if isinstance(item, urllib.error.HTTPError):
            return STORE_WAIT if item.code == 429 or item.code >= 500 else None
        if isinstance(item, duckdb.HTTPException):
            match = re.search(r"\bHTTP (\d{3})\b", str(item))
            if match:
                code = int(match.group(1))
                return STORE_WAIT if code == 429 or code >= 500 else None
            return STORE_WAIT
        if isinstance(item, (duckdb.IOException, ConnectionError, TimeoutError, socket.gaierror,
                             http.client.HTTPException, urllib.error.URLError)):
            return STORE_WAIT
        if type(item).__name__ in _TRANSIENT_NAMES:
            return STORE_WAIT
        status = getattr(getattr(item, "response", None), "status_code", None)
        if isinstance(status, int) and (status == 429 or status >= 500):
            return STORE_WAIT
    return None


def run_once(where, work, day, closing, maintenance, remaining, *, transport, now, documents):
    record, public, address, state, originals = open_stores(where)
    work.mkdir(parents=True, exist_ok=True)
    if REFUSED in state.list(REFUSED):
        say(stopped=f"o PNCP recusou as primeiras chamadas; apague {REFUSED} do estado para tentar de novo")
        return 1
    keys = open_work(record, state, work)
    held = originals_kept(work)
    catalog = read_catalog(public, address)
    if not (work / "state.json").exists() and not catalog and not keys and not maintenance:
        try:
            probe(transport, day)
        except Refused as error:
            (work / REFUSED).write_text(json.dumps(dict(at=now().isoformat(), reason=str(error))))
            state.upload([(work / REFUSED, REFUSED)])
            say(stopped=str(error))
            return 1
    ran = False
    failed = False
    try:
        finish_days(work, record, public, address)
        while True:
            left = int(remaining())
            if not ran and (maintenance or left <= 0):
                say(skipped="manutenção do PNCP" if maintenance else "sem tempo nesta execução")
                return 0
            if left <= 0:
                return int(failed)
            ran = True
            turn = min(left, TURN)
            # Without a state, the collection starts again from the record. The download is only for this run, never saved.
            recovery = [] if (work / "state.json").exists() else [work / key for key in keys]
            reader = None
            reader_failed = False
            try:
                if recovery:
                    record.download(list(zip(keys, recovery)))
                    (work / JOINED).write_text(day_of(keys[-1]))
                reader = read_documents(work, turn, documents)
                report = collect(work, day, turn, transport=transport, now=now, published=address)
            finally:
                if reader:
                    reader_failed = stop(reader) != 0
                for path in recovery:
                    path.unlink(missing_ok=True)
            say(collected=report)
            # Surface fatal collection problems on stdout while still saving and publishing what was read.
            problems = [f"a lista {name} continua parada na página {page}" for name, page in report["stuck"].items()]
            if report["silent"]:
                if report["silent_before"]:
                    problems.append("o PNCP não respondeu nenhuma chamada nesta execução nem na anterior")
                else:
                    print("::warning::o PNCP não respondeu nenhuma chamada", flush=True)
            for problem in problems:
                print(f"::error::{problem}", flush=True)
            if documents is not None:
                find_documents(work)
            differences = work / "differences.json"
            before = json.loads(differences.read_bytes()) if differences.exists() else None
            differences.write_text(json.dumps(kept_differences(before, report["gaps"]["differences"], None)))
            catalog = read_catalog(public, address)
            if report["ready_to_join"] and (not catalog or catalog["last_day"] < report["day"]):
                due = day.weekday() < 5 and not (work / "second_reading.json").exists()
                # A second reading that no longer fits before the maintenance takes the day with it to a later run.
                if not (due and (now() >= closing - MARGIN or second_reading(work, day, transport, now, closing))):
                    join(work, day)
                    # The joined file is saved before anything outside can see it, so a day is never joined twice.
                    save(state, originals, work, held)
                    finish_days(work, record, public, address)
            failed = reader_failed or bool(report["certificate"] or problems)
            save(state, originals, work, held)
            if report["certificate"] or report["stop"] == "keyboard_interrupt":
                return int(failed)
            if report["stop"] == "time_budget":
                continue
            done = report["ready_to_join"] and all(level["count"] == level["gaps"] for level in report["backlog"].values())
            if done or RETRY_WAIT >= remaining():
                return int(failed)
            time.sleep(RETRY_WAIT)
    finally:
        save(state, originals, work, held)


def run(where, work, *, seconds=2700, transport=None, now=None, documents=("--pncp",)):
    started = elapsed()
    now = now or (lambda: datetime.now(UTC))
    transport = transport or client.fetch
    local = now().astimezone(BRAZIL)
    day = local.date() - timedelta(days=1)
    closing = local.replace(hour=MAINTENANCE_HOUR, minute=0, second=0, microsecond=0)
    closing += timedelta(days=1) if local >= closing else timedelta()
    maintenance = local.hour == MAINTENANCE_HOUR or closing - local < MARGIN

    def remaining():
        return min(seconds - (elapsed() - started), (closing - now()).total_seconds())

    while True:
        try:
            return run_once(where, work, day, closing, maintenance, remaining,
                            transport=transport, now=now, documents=documents)
        except Exception as error:
            delay = retry_delay(error)
            if delay is None or delay >= remaining():
                raise
            say(store_error=f"{type(error).__name__}: {error}")
            time.sleep(delay)
            clear_paths(work, WORK_PATHS)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, help="pasta de trabalho, vazia a cada máquina nova")
    parser.add_argument("--store", required=True, help="hf:CONTA, ou uma pasta para rodar sem a conta")
    parser.add_argument("--seconds", type=int, default=2700, help="tempo desta execução, em segundos")
    docs = parser.add_mutually_exclusive_group()
    docs.add_argument("--offline-files", type=Path, help="ler os documentos de cópias locais")
    docs.add_argument("--no-documents", action="store_true", help="não baixar nem ler documentos nesta execução")
    parser.add_argument("--rebuild", action="store_true", help="refazer as tabelas do registro inteiro e publicá-las")
    args = parser.parse_args(argv)
    args.work = args.work.resolve()
    if args.rebuild:
        return rebuild(args.store, args.work)
    documents = None if args.no_documents else ("--offline-files", str(args.offline_files)) if args.offline_files else ("--pncp",)
    return run(args.store, args.work, seconds=args.seconds, documents=documents)


if __name__ == "__main__":
    raise SystemExit(main())
