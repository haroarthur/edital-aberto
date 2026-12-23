"""Collect closed PNCP lists into local staging, with an independent Parquet join."""
import calendar
import json
import os
import resource
import shutil
import ssl
import sys
import time
from datetime import UTC, date, datetime, timedelta
from heapq import heapify, heappop, heappush
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qs, urlsplit

from . import collection_record as record
from .collection_source import (BRAZIL, DEFERRED, HISTORIES, HISTORY_KIND, LIST_KINDS, PAGED,
                                anniversary, dates, history_events, list_page, open_filters, payload, request)
from .pncp import client, endpoints as e
from .pncp.identifiers import hash_json


DAY = timedelta(days=1)
INEXIGIBILIDADE = 9
MODALITIES = tuple(mode for mode in range(1, 21) if mode != INEXIGIBILIDADE)
PRICE_GAP = "O PNCP não oferece lista de atas por publicação. A lista por vigência não foi validada para detectar ausências."


class TimeBudget(Exception):
    pass


def new_state(since):
    return dict(since=since.isoformat(), catalog={}, pending={}, closed={}, scans={}, lists={},
                missing={}, deleted={}, comparisons={}, history_gaps={})


def eligible(row, start):
    return (row["publication"] and row["deadline"]
            and row["deadline"] > max(row["publication"], start))


def queue(state, route, control, seen, argument=None, mark=None, triggers=()):
    key = f"{route}:{control}:{argument or ''}"
    pending = state["pending"]
    current = pending.get(key)
    if current is None or (mark is not None and mark != current.get("mark")):
        pending[key] = dict(route=route, control=control, argument=argument, mark=mark, triggers=list(triggers), page=1,
                            since=current["since"] if current else seen, latest={}, previous=None)
    return key


def integrate(state, route, rows, seen):
    kind = LIST_KINDS[route]
    catalog = state["catalog"]
    for control, row in rows.items():
        previous = catalog.get(control)
        if kind == "compra":
            if not previous and not eligible(row, state["since"] + "T00:00:00"):
                continue
        elif row["parent"] not in catalog:
            continue
        catalog[control] = row | {"kind": kind, "history": previous["history"] if previous else None}
        state["missing"].pop(control, None)
        if not previous or row["hash"] != previous["hash"]:
            queue(state, HISTORIES[kind], control, seen, mark=row["hash"])


def complete_history(state, job, seen):
    control, route = job["control"], job["route"]
    archive = state["catalog"][control]
    latest, prior = job["latest"], archive["history"]
    boundary, signatures = prior or ("", [])
    signatures = set(signatures)
    kind = HISTORY_KIND[route]
    event = latest.get({"compra": "1", "ata": "2", "contrato": "3"}[kind])
    if event and event[1] == 2:
        state["deleted"][control] = {"date": event[0], "reason": event[-1]}
        for key, work in list(state["pending"].items()):
            if work["control"] == control and work["route"] != route:
                del state["pending"][key]
    elif event:
        state["deleted"].pop(control, None)
    groups = {}
    for key, value in latest.items():
        if key.startswith("unmapped:"):
            state["history_gaps"].setdefault(control, [])
            if key not in state["history_gaps"][control]:
                state["history_gaps"][control].append(key)
        if (part := value[3]) is not None:
            groups.setdefault((part, value[4]), {})[key] = value
    if control not in state["deleted"]:
        for (part, arg), events in groups.items():
            # A removal must cancel a queued read without hiding another changed result for the same item.
            added = {key: value[2] for key, value in events.items() if value[1] in (0, 1) and
                     (value[0] > boundary or (value[0] == boundary and value[2] not in signatures))}
            key = f"{part}:{control}:{arg or ''}"
            pending = state["pending"].get(key)
            triggers = set(pending["triggers"]) if pending else set()
            surviving = {trigger for trigger in triggers if trigger not in events or events[trigger][1] != 2}
            if added:
                queue(state, part, control, seen, arg, hash_json(added), sorted(surviving | added.keys()))
            elif triggers and not surviving and part not in {"items", "contract_amendments"}:
                del state["pending"][key]
        if kind == "compra" and not prior:
            queue(state, "items", control, seen)
    newest = max((value[0] for value in latest.values()), default="")
    if newest and newest >= boundary:
        archive["history"] = [newest, sorted({value[2] for value in latest.values() if value[0] == newest}
                                             | (signatures if newest == boundary else set()))]


def scan_key(route, filters):
    return f"{route}:{json.dumps(filters, sort_keys=True, separators=(',', ':'))}"


def partition(route, filters):
    return f"{route}:{filters.get('codigoModalidadeContratacao', '')}"


def scan_result(total, rows, error=None):
    return dict(total=total, distinct=len(rows), difference=None if total is None else len(rows) - total, error=error)


class Collector:
    def __init__(self, root, day, since, seconds, transport, now):
        self.root, self.day, self.transport, self.now = root, day, transport, now
        self.started, self.cpu = time.monotonic(), time.process_time()
        self.limit = self.started + seconds
        self.calls, self.next_call = {}, {}
        self.refusal_until = 0
        self.start_day = since
        self.state_file = root / "state.json"
        if self.state_file.exists():
            self.state = json.loads(self.state_file.read_bytes())
            if self.state["since"] != since.isoformat():
                raise ValueError("use a data inicial já gravada no estado")
        else:
            self.state = new_state(since)
            self.recover()
        if until := self.state.get("refusal_until"):
            self.refusal_until = time.monotonic() + (datetime.fromisoformat(until) - now()).total_seconds()
        if self.refusal_until <= time.monotonic():
            self.state["intervals"] = {}
        self.intervals = self.state.setdefault("intervals", {})

    def remaining(self):
        seconds = self.limit - time.monotonic()
        if seconds <= 0:
            raise TimeBudget
        return seconds

    def pause(self, seconds):
        if seconds >= self.remaining():
            raise TimeBudget
        time.sleep(seconds)

    def read(self, route, control, page, filters, retain):
        url, params = request(route, control, page, filters)
        # Detail routes share the measured throughput, not one allowance per endpoint.
        band = route if route in e.COLLECTION_INTERVALS else "detail"
        interval = e.COLLECTION_INTERVALS.get(route, e.DETAIL_INTERVAL)
        stats = self.calls.setdefault(route, dict(calls=0, refusals=0, bytes=0, seconds=0.0))

        def throttle():
            wait = max(self.refusal_until, self.next_call.get(band, 0)) - time.monotonic()
            if wait > 0:
                self.pause(wait)
            self.next_call[band] = time.monotonic() + self.intervals.get(band, interval)

        def observed(address, status, headers, body, error):
            stats["calls"] += 1
            stats["bytes"] += len(body)
            if status == 429:
                stats["refusals"] += 1
                self.intervals[band] = min(60, self.intervals.get(band, interval) * 2)
                self.refusal_until = time.monotonic() + 60
                self.state["refusal_until"] = (self.now().astimezone(UTC) + timedelta(seconds=60)).isoformat()
            observed_at = self.now().astimezone(UTC)
            row = record.encode((route, address, observed_at, status if status >= 0 else None,
                                 body if retain(status, body) else None))
            self.log.write(row)

        start = time.monotonic()
        try:
            status, _, body = self.transport(url, params, max_retries=3, throttle=throttle, pause=self.pause,
                                              timeout=lambda: min(120, self.remaining()),
                                              before_attempt=self.remaining, on_attempt=observed)
            return status, body
        finally:
            stats["seconds"] += time.monotonic() - start

    def scan(self, route, filters, *, compare=False):
        state = self.state
        key = scan_key(route, filters)
        scanner = state["scans"].setdefault(key, dict(page=None, rows={}, total=None))
        rows = scanner["rows"]

        def retain(status, body):
            if not compare:
                return True
            view = list_page(route, status, body, scanner["page"] or 1)
            return view is None or any(
                state["catalog"].get(control, {}).get("hash") != row["hash"]
                and (control in state["catalog"] or (LIST_KINDS[route] == "compra" and
                     eligible(row, state["since"] + "T00:00:00"))
                     or (LIST_KINDS[route] != "compra" and row["parent"] in state["catalog"]))
                for control, row in view[2].items())

        def read(page):
            status, body = self.read(route, None, page, filters, retain)
            return list_page(route, status, body, page)

        def remember(received):
            rows.update(received)
            if not compare:
                integrate(state, route, received, self.now().astimezone(UTC).isoformat())

        if scanner["page"] is None:
            first = read(1)
            if first is None:
                return None, scan_result(None, rows, "página inicial incompleta")
            pages, scanner["total"], initial = first
            if pages <= 1:
                remember(initial)
                scanner["page"] = 0
            else:
                scanner["page"] = pages
        while scanner["page"]:
            page = scanner["page"]
            data = read(page)
            if data is None:
                return None, scan_result(scanner["total"], rows, f"página {page} incompleta")
            _, total, received = data
            scanner["total"] = total
            remember(received)
            scanner["page"] = page - 1
        total = scanner["total"]
        # The live open list keeps changing even after the count probe. Finish the traversal and confirm absences by history.
        valid = route == "open_proposals" or len(rows) >= total
        del state["scans"][key]
        return (rows if valid else None), scan_result(total, rows, None if valid else "lista mudou ou ficou incompleta")

    def update_lists(self, *, tenders):
        state = self.state
        specs = ([("updates", {"codigoModalidadeContratacao": mode}) for mode in MODALITIES] if tenders
                 else [("contract_updates", {}), ("price_record_updates", {})])
        for route, extra in specs:
            scope = partition(route, extra)
            day = date.fromisoformat(state["closed"][scope]) + DAY if scope in state["closed"] else self.start_day
            while day <= self.day:
                rows, result = self.scan(route, dates(day, day) | extra)
                state["lists"][scope] = result | {"day": day.isoformat()}
                if rows is None:
                    break
                state["closed"][scope] = day.isoformat()
                day += DAY

    def compare(self, name, route, filters, expected):
        rows, result = self.scan(route, filters, compare=True)
        finished = self.now().astimezone(BRAZIL)
        seen = finished.astimezone(UTC).isoformat()
        self.state["comparisons"][name] = result | {"filters": filters, "checked_at": seen}
        if rows is None:
            return False
        integrate(self.state, route, rows, seen)
        for control in expected - rows.keys():
            if route == "open_proposals" and self.state["catalog"][control]["deadline"] <= finished.isoformat():
                continue
            self.state["missing"].setdefault(control, finished.date().isoformat())
            queue(self.state, HISTORIES[LIST_KINDS[route]], control, seen)
        return True

    def weekly(self):
        state = self.state
        now = self.now().astimezone(BRAZIL)
        today = now.date()
        last = state.get("open_checked")
        survey = state.get("open_survey")
        if not survey and last and today < date.fromisoformat(last) + 7 * DAY:
            return
        # A tender that opens after its page was read cannot be considered missing from the survey.
        if not survey:
            survey = state["open_survey"] = now.isoformat()
        filters = open_filters(datetime.fromisoformat(survey).date())
        cutoff = (date.fromisoformat(filters["dataFinal"]) + DAY).isoformat()
        expected = {control for control, row in state["catalog"].items() if row["kind"] == "compra"
                    and row["status"] == 1 and row["opening"]
                    and row["opening"] <= survey < row["deadline"] < cutoff}
        if last:
            complete = self.compare("open", "open_proposals", filters, expected)
        else:
            rows, result = self.scan("open_proposals", filters)
            state["comparisons"]["open"] = result
            complete = rows is not None
        if complete:
            state["open_checked"] = self.now().astimezone(BRAZIL).date().isoformat()
            state.pop("open_survey")

    def monthly(self):
        state = self.state
        if not state["catalog"]:
            return
        today = self.now().astimezone(BRAZIL).date()
        month = today.replace(day=1)
        if not (cycle := state.get("month")) or cycle["month"] != month.isoformat() and cycle["done"]:
            start = (anniversary(today, -1) if cycle else date.fromisoformat(min(
                row["publication"][:10] for row in state["catalog"].values()
                if row["kind"] == "compra" and row["publication"])))
            state["month"] = cycle = dict(month=month.isoformat(), start=start.isoformat(), end=today.isoformat(), slice=0, cursor=0, done=False)
        if cycle["done"] or cycle.get("worked") == today.isoformat():
            return
        month, first = date.fromisoformat(cycle["month"]), date.fromisoformat(cycle["start"])
        width = calendar.monthrange(month.year, month.month)[1]
        distance = max(0, (date.fromisoformat(cycle["end"]) - first).days)
        start = first + cycle["slice"] * distance // width * DAY
        stop = first + (cycle["slice"] + 1) * distance // width * DAY
        specs = [("publications", {"codigoModalidadeContratacao": mode}) for mode in MODALITIES]
        specs.append(("contract_publications", {}))
        if start < stop:
            while cycle["cursor"] < len(specs):
                route, extra = specs[cycle["cursor"]]
                expected = {control for control, row in state["catalog"].items() if row["kind"] == LIST_KINDS[route]
                            and start.isoformat() <= row["publication"] < stop.isoformat()
                            and (not extra or row["mode"] == extra["codigoModalidadeContratacao"])}
                if not self.compare(partition(route, extra), route, dates(start, stop - DAY) | extra, expected):
                    return
                cycle["cursor"] += 1
        cycle.update(slice=cycle["slice"] + 1, cursor=0, worked=today.isoformat())
        cycle["done"] = cycle["slice"] == width

    def priority(self, job):
        row = self.state["catalog"][job["control"]]
        now = self.now().astimezone(BRAZIL).isoformat()
        level = 2 if job["route"] in DEFERRED else (0 if row["deadline"] > now else 1)
        return level, row["deadline"] if level == 0 else job["since"], job["route"] != "procurement_history"

    def consume(self, key, status, body, seen):
        state = self.state
        job = state["pending"][key]
        route = job["route"]
        disposition, rows, _ = e.payload_rows(e.REGISTRY[route], status, payload(body))
        if disposition not in {"ok", "empty"}:
            if status not in {404, 410, 422}:
                return False
            del state["pending"][key]
            return True
        answer = [row for _, row in rows]
        signature = hash_json(answer) if route in PAGED else None
        if signature and signature == job["previous"]:
            return False
        if route in HISTORY_KIND and not history_events(route, job["control"], answer, job["latest"]):
            return False
        if route in PAGED and len(answer) >= e.COLLECTION_PAGE_SIZE:
            job["page"] += 1
            job["previous"] = signature
        else:
            if route in HISTORY_KIND:
                complete_history(state, job, seen)
            del state["pending"][key]
        return True

    def work(self, attempted, *, open_only=False):
        pending = self.state["pending"]
        # A history can add higher-priority parts. Reinsert those before choosing the next tender.
        heap = [(self.priority(job), key) for key, job in pending.items()
                if key not in attempted and (not open_only or self.priority(job)[0] == 0)]
        heapify(heap)
        while heap:
            _, key = heappop(heap)
            if key not in pending or key in attempted:
                continue
            job = pending[key]
            seen = self.now().astimezone(UTC).isoformat()
            route, control = job["route"], job["control"]
            status, body = self.read(route, control, job["page"], job["argument"], lambda *_: True)
            if not self.consume(key, status, body, seen):
                attempted.add(key)
            elif key in pending:
                heappush(heap, (self.priority(pending[key]), key))
            elif route in HISTORY_KIND:
                for part, arg in {(value[3], value[4]) for value in job["latest"].values() if value[3]} | {("items", None)}:
                    part_key = f"{part}:{control}:{arg or ''}"
                    if part_key in pending and (not open_only or self.priority(pending[part_key])[0] == 0):
                        heappush(heap, (self.priority(pending[part_key]), part_key))

    def recover(self):
        state = self.state
        scans = {}
        completed = {}
        start = self.start_day
        for route, url, seen, status, body in record.archived_responses(self.root, list(LIST_KINDS) +
                                                                sorted(set(HISTORY_KIND) | DEFERRED | PAGED | {"procurement_documents"})):
            parts = urlsplit(url)
            filters = {key: value[0] for key, value in parse_qs(parts.query).items()}
            page = int(filters.pop("pagina", 1))
            filters.pop("tamanhoPagina", None)
            if route not in LIST_KINDS:
                path = parts.path.split("/")
                if len(path) < 9:
                    continue
                _, _, _, _, _, cnpj, kind, year, sequence, *tail = path
                prefix = "2" if kind == "contratos" else "1"
                if not (sequence.isdecimal() and year.isdecimal()):
                    continue
                control = f"{cnpj}-{prefix}-{int(sequence):06}/{year}"
                if route.startswith("price_record_") and len(tail) >= 2 and tail[1].isdecimal():
                    control += f"-{int(tail[1]):06}"
                arg = tail[1] if route in {"item_results", "amendment_documents"} and len(tail) >= 2 else ""
                key = f"{route}:{control}:{arg}"
                if route in HISTORY_KIND and page == 1 and control in state["catalog"]:
                    queue(state, route, control, seen.astimezone(UTC).isoformat())
                if key in state["pending"] and page == state["pending"][key]["page"]:
                    self.consume(key, status, body, seen.astimezone(UTC).isoformat())
                continue
            parsed = list_page(route, status, body, page)
            if parsed is None:
                continue
            pages, total, rows = parsed
            if not route.endswith("updates"):
                integrate(state, route, rows, seen.astimezone(UTC).isoformat())
                continue
            key = scan_key(route, filters)
            scanner = scans.get(key)
            if scanner is None or page == 1 and scanner["next"] != 1:
                scanner = scans[key] = dict(next=pages if pages > 1 else 1, rows={})
                if pages > 1:
                    continue
            if page != scanner["next"]:
                continue
            scanner["rows"].update(rows)
            integrate(state, route, rows, seen.astimezone(UTC).isoformat())
            scanner["next"] = page - 1
            if page != 1:
                continue
            del scans[key]
            if len(scanner["rows"]) >= total and filters.get("dataInicial") == filters.get("dataFinal") and filters.get("dataFinal"):
                completed.setdefault(partition(route, filters), set()).add(date.fromisoformat(filters["dataFinal"]))
        for scope, days in completed.items():
            day = start
            while day in days:
                state["closed"][scope] = day.isoformat()
                day += DAY

    def linked_lists_waiting_for(self):
        waiting = [] if self.state.get("open_checked") else ["open_proposals"]
        day = self.day.isoformat()
        return waiting + [f"updates:{mode}" for mode in MODALITIES
                          if self.state["closed"].get(f"updates:{mode}", "") < day]

    def run(self):
        root, day = self.root, self.day
        while record.record_path(root, day).exists():
            day += DAY
        folder = record.staged(root, day)
        folder.mkdir(parents=True, exist_ok=True)
        stopped, certificate = None, None
        with NamedTemporaryFile(dir=folder, suffix=".jsonl", buffering=0, delete=False) as self.log:
            attempted = set()
            try:
                self.update_lists(tenders=True)
                bootstrap = not self.state.get("open_checked")
                if bootstrap:
                    self.weekly()
                if not self.linked_lists_waiting_for():
                    self.update_lists(tenders=False)
                self.work(attempted, open_only=True)
                if not bootstrap:
                    self.weekly()
                    self.work(attempted, open_only=True)
                self.monthly()
                self.work(attempted)
            except TimeBudget:
                stopped = "time_budget"
            except KeyboardInterrupt:
                stopped = "keyboard_interrupt"
            except ssl.SSLCertVerificationError as error:
                certificate = str(error)
            finally:
                self.log.flush()
                os.fsync(self.log.fileno())
            log = Path(self.log.name)
        size = log.stat().st_size
        if not size:
            log.unlink()
        record.save_state(self.state_file, self.state)
        now = self.now()
        backlog = {}
        for job in self.state["pending"].values():
            level = str(self.priority(job)[0])
            age = max(0, int((now - datetime.fromisoformat(job["since"])).total_seconds()))
            bucket = backlog.setdefault(level, dict(count=0, oldest_seconds=0))
            bucket["count"] += 1
            bucket["oldest_seconds"] = max(bucket["oldest_seconds"], age)
        usage = resource.getrusage(resource.RUSAGE_SELF)
        for stats in self.calls.values():
            stats["calls_per_second"] = stats["calls"] / stats["seconds"] if stats["seconds"] else 0
        output = dict(day=self.day.isoformat(), staged_day=day.isoformat(), interrupted=stopped is not None, stop=stopped, certificate=certificate,
                      lists=self.state["lists"], linked_lists_waiting_for=self.linked_lists_waiting_for(),
                      comparisons=self.state["comparisons"], backlog=backlog,
                      open_checked=self.state.get("open_checked"), month=self.state.get("month"),
                      scans={key: {"next_page": scan["page"], "distinct": len(scan["rows"]), "total": scan["total"]}
                             for key, scan in self.state["scans"].items()}, missing=self.state["missing"], deleted=self.state["deleted"],
                      gaps={"price_record_publications": PRICE_GAP, "history": self.state["history_gaps"]},
                      usage=dict(routes=self.calls, refusals=sum(s["refusals"] for s in self.calls.values()),
                                 downloaded_gb=sum(s["bytes"] for s in self.calls.values()) / 1e9,
                                 seconds=time.monotonic() - self.started, cpu_seconds=time.process_time() - self.cpu,
                                 peak_memory_bytes=usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024),
                                 disk_bytes_written=size + self.state_file.stat().st_size,
                                 disk_bytes_free=shutil.disk_usage(root).free))
        record.save_state(log.with_suffix(".usage.json"), output["usage"])
        return output


def collect(root, day, since, seconds, *, transport=None, now=None):
    now = now or (lambda: datetime.now(UTC))
    if since > day or day >= now().astimezone(BRAZIL).date() or seconds <= 0:
        raise ValueError("use um dia fechado, uma data inicial não posterior e um tempo positivo")
    return Collector(root, day, since, seconds, transport or client.fetch, now).run()
