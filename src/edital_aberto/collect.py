"""Collect what PNCP published or changed into local staging."""
import calendar
import json
import os
import resource
import shutil
import ssl
import sys
import time
from datetime import UTC, date, datetime, timedelta
from functools import cached_property
from heapq import heapify, heappop, heappush
from itertools import count
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qs, urlsplit

from . import collection_record as record
from .collection_index import Index
from .collection_recovery import recover
from .collection_source import (ADDRESSES, BRAZIL, DELETION, HISTORIES, HISTORY_KIND, LIST_KINDS, PAGED, UPDATE_LISTS,
                                anniversary, changes, dates, kind_of, list_page, open_filters, request,
                                scope_of)
from .pncp import client, endpoints as e
from .pncp.registries import registry_rows


DAY = timedelta(days=1)
INEXIGIBILIDADE = 9
MODALITIES = tuple(mode for mode in range(1, 21) if mode != INEXIGIBILIDADE)
PRICE_GAP = "O PNCP não oferece lista de atas por publicação. A lista por vigência não foi validada para detectar ausências."
NOT_SERVED = {404, 410, 422}
ANSWERED = {200, 204} | NOT_SERVED
LINKED_SCOPES = "contract_updates:", "price_record_updates:"
OPEN, CLOSED, LINKED = range(3)
# The fourth failure comes nine hours after the first, which tells a part that does not answer from a short outage. A day
# that waited for it any longer would keep every other tender out of the tables.
GAP_FAILURES = 4
NEVER_FAILED = 0, None


class TimeBudget(Exception):
    pass


def new_state(since):
    return dict(since=since.isoformat(), closed={}, scans={}, lists={}, comparisons={}, recent={}, pending={},
                oldest=None, open={}, month=None)


def day_of(moment):
    """The Brazilian day of a moment, or nothing when there is none: the whole history is then news."""
    return datetime.fromisoformat(moment).astimezone(BRAZIL).date().isoformat() if moment else ""


class Collector:
    def __init__(self, root, day, seconds, transport, now, published):
        self.root, self.day, self.transport, self.now = root, day, transport, now
        self.published = published
        self.started, self.cpu = time.monotonic(), time.process_time()
        self.limit = self.started + seconds
        self.calls, self.next_call = {}, {}
        self.failed, self.unread, self.closing = set(), set(), {}
        self.answered, self.unanswered, self.stuck = False, False, {}
        self.state_file = root / "state.json"
        self.lost = not self.state_file.exists()
        self.state = new_state(day) if self.lost else json.loads(self.state_file.read_bytes())
        self.refusal_until = 0
        if until := self.state.get("refusal_until"):
            self.refusal_until = time.monotonic() + (datetime.fromisoformat(until) - now()).total_seconds()
        if self.refusal_until <= time.monotonic():
            self.state["intervals"] = {}
        self.intervals = self.state.setdefault("intervals", {})
        self.stopped_before = {key: scan.get("stopped") for key, scan in self.state["scans"].items()}

    @cached_property
    def index(self):
        """Opened by a run that reads a list, recovers a lost state or makes the day's search for new agencies and units.

        What the tables already show then leaves the state."""
        index = Index(self.published, self.root / ".spill")
        newest = index.newest()
        self.state["recent"] = {control: seen for control, seen in self.state["recent"].items() if seen > newest}
        return index

    def clock(self):
        return self.now().astimezone(BRAZIL).replace(tzinfo=None).isoformat()

    def remaining(self):
        seconds = self.limit - time.monotonic()
        if seconds <= 0:
            raise TimeBudget
        return seconds

    def pause(self, seconds):
        if seconds >= self.remaining():
            raise TimeBudget
        time.sleep(seconds)

    def read(self, route, control, page, argument, *, retries=3, gap=False, keep=lambda status, body, seen: True):
        url, params = request(route, control, page, argument)
        # Routes measured at one pace share it. It is not an allowance per route.
        interval = e.COLLECTION_INTERVALS.get(route, e.DETAIL_INTERVAL)
        band = str(interval)
        stats = self.calls.setdefault(route, dict(calls=0, refusals=0, bytes=0, seconds=0.0))

        def throttle():
            wait = max(self.refusal_until, self.next_call.get(band, 0)) - time.monotonic()
            if wait > 0:
                self.pause(wait)
            self.next_call[band] = time.monotonic() + self.intervals.get(band, interval)

        def observed(address, status, headers, body, error):
            stats["calls"] += 1
            stats["bytes"] += len(body)
            if status in ANSWERED:
                self.answered = True
            elif not gap:
                self.unanswered = True
            if status == 429:
                stats["refusals"] += 1
                self.intervals[band] = min(60, self.intervals.get(band, interval) * 2)
                self.refusal_until = time.monotonic() + 60
                self.state["refusal_until"] = (self.now().astimezone(UTC) + timedelta(seconds=60)).isoformat()
            seen = self.now().astimezone(UTC).isoformat(timespec="microseconds")
            kept = keep(status, body, seen)
            self.log.write(record.encode((route, address, seen, status if status >= 0 else None, body if kept else None)))

        start = time.monotonic()
        try:
            status, _, body = self.transport(url, params, max_retries=retries, throttle=throttle, pause=self.pause,
                                              timeout=lambda: min(120, self.remaining()),
                                              before_attempt=self.remaining, on_attempt=observed)
            return status, body
        finally:
            stats["seconds"] += time.monotonic() - start

    # Lists

    def sighted(self, route, rows, seen, body):
        """The rows of a page, each with when it was read and, in a list that is only compared, what tells it from the archive's."""
        # The ata's update list is compared too: an ata's own page is read only when its row changed.
        digests = {} if route in UPDATE_LISTS and route != 'price_record_updates' else self.index.digests(body)
        return {control: row | {"seen": seen, "digest": digests.get(control)} for control, row in rows.items()}

    def scan(self, route, filters, expected=None):
        """Read a list from its last page to its first until its rows cover the last total PNCP reported.

        Rows that enter or leave move the others between pages. A pass that falls short is followed by another, which stops
        as soon as the total is covered; one that comes no closer to it shows that PNCP serves no more than was read.
        Returns the rows seen, or None while a page is missing, and what the reading proved. A list read only to be compared
        leaves the body out of the record on a page without news.

        Only the list of open proposals also gains rows while it is read, all day long, so the total to cover is the one at
        the start of each pass, by the rows that were open then. A row that enters pushes another one onto a page already
        read, and a row that left hides it from the count, so an expected row is absent only after a second pass. The first
        such list has no archive to tell what it hid, so it always takes the second pass, and whole.

        A row that could not be read counts as read, since another pass would not read it either. It is named in the
        result, which is then not verified.
        """
        key = f"{route}:{json.dumps(filters, sort_keys=True, separators=(',', ':'))}"
        cursor = self.state["scans"].setdefault(key, dict(page=None, total=None, at=None, seen={}, before=None))
        seen, unvisited, moving = cursor["seen"], {}, route == "open_proposals"
        unreadable = cursor.setdefault("unreadable", [])

        def read(page, *, probe=False):
            view = None

            def visit(status, body, when):
                nonlocal view
                view = list_page(route, status, body, page)
                if view is None or not (view.rows or view.unreadable):
                    return True
                if probe and view.pages > 1:
                    return False
                unreadable.extend(number for number in view.unreadable if number not in unreadable)
                seen.update((control, (row["opening"], row["deadline"])) for control, row in view.rows.items())
                rows = self.sighted(route, view.rows, when, body)
                if expected is None:
                    unvisited.update(rows)
                    return True
                return self.visit(route, rows, expected)

            self.read(route, None, page, filters, keep=visit)
            if view and view.total is not None and (probe or not moving):
                cursor.update(total=view.total, at=self.clock())
            return view

        def hidden():
            now, recent = self.clock(), self.state["recent"]
            return moving and ("checked" not in self.state["open"] or any(
                entry.deadline > now for control, entry in expected.items() if control not in seen and control not in recent))

        def covered():
            rows = sum(opening <= cursor["at"] < deadline for opening, deadline in seen.values()) if moving else len(seen)
            return rows + len(unreadable) - cursor["total"]

        def stop(page):
            """One page that no run gets past is told apart from one that failed once."""
            cursor["stopped"] = page
            if self.stopped_before.get(key) == page:
                self.stuck[key] = page
            return None, result(error=f"página {page} incompleta")

        def passed():
            cursor.pop("stopped", None)
            self.stuck.pop(key, None)

        def result(**extra):
            total = cursor["total"]
            return dict(total=total, distinct=len(seen), difference=None if total is None else covered(),
                        traversed=False, verified=False, error=None) | ({"unreadable": unreadable} if unreadable else {}) | extra

        try:
            while True:
                if cursor["page"] is None:
                    view = read(1, probe=True)
                    if view is None:
                        return stop(1)
                    passed()
                    cursor["page"] = view.pages if view.pages > 1 else 0
                while page := cursor["page"]:
                    if read(page) is None:
                        return stop(page)
                    passed()
                    cursor["page"] = 0 if cursor["before"] is not None and covered() >= 0 and not hidden() else page - 1
                before, gap = cursor["before"], covered()
                if gap >= 0 and (before is not None or not hidden()) or before is not None and gap <= before:
                    del self.state["scans"][key]
                    return seen, result(traversed=True, verified=gap >= 0 and not unreadable)
                cursor.update(page=None, before=gap)
        finally:
            # Which pages of an update list to keep does not depend on the archive, so one look at it serves all of them.
            self.visit(route, unvisited, {})

    def visit(self, route, rows, expected):
        """Queue the history of each archived row that is new or changed, and say whether there was any."""
        if not rows:
            return False
        state, index = self.state, self.index
        recent, kind, compared = state["recent"], LIST_KINDS[route], route not in UPDATE_LISTS

        def admitted(row):
            return row["publication"] and row["deadline"] > max(row["publication"], state["since"] + "T00:00:00")

        def settled(entry, row):
            # The tables show a contract listed minutes before its tender entered, and nobody has read its history.
            return entry.history_at and entry.digest == row["digest"]

        if compared:
            # A row that changed after the closed day comes with the update list of its own day.
            rows = {control: row for control, row in rows.items()
                    if control not in recent and row["updated"][:10] <= self.day.isoformat()
                    and (not settled(expected[control], row) if control in expected else kind != "compra" or admitted(row))}
        if kind != "compra":
            held = index.tenders({row["parent"] for row in rows.values()})
            rows = {control: row for control, row in rows.items() if row["parent"] in recent or row["parent"] in held}
        known = expected | index.known(rows.keys() - expected.keys())
        news = False
        for control, row in rows.items():
            if control in known:
                if compared and settled(known[control], row):
                    continue
            elif control not in recent and kind == "compra":
                if not admitted(row):
                    continue
                state["oldest"] = min(state["oldest"] or "9999", row["publication"][:10])
            # The tables may show a record whose history nobody has read, so having seen it is not enough.
            after = recent.get(control) or (known[control].history_at if control in known else "")
            self.queue(control, HISTORIES[kind], row["seen"], row["deadline"], day_of(after))
            if kind == 'ata' and not (control in known and settled(known[control], row)):
                self.queue(control, 'price_record', row['seen'], row['deadline'], day_of(after))
            recent[control] = row["seen"]
            news = True
        return news

    def queue(self, control, part, seen, deadline, after):
        """Ask for a part. The history then brings what changed since `after`, the day it was last asked for."""
        group = self.state["pending"].setdefault(control, dict(since=seen, after=after, parts={}))
        group.update(deadline=deadline, after=min(after, group["after"]) if group["after"] is not None else after)
        group["parts"].setdefault(part, NEVER_FAILED)

    def update_lists(self, *, tenders):
        state = self.state
        specs = ([("updates", {"codigoModalidadeContratacao": mode}) for mode in MODALITIES] if tenders
                 else [("contract_updates", {}), ("price_record_updates", {})])
        for route, extra in specs:
            scope = scope_of(route, extra)
            day = date.fromisoformat(state["closed"][scope]) + DAY if scope in state["closed"] else date.fromisoformat(state["since"])
            while day <= self.day:
                rows, result = self.scan(route, dates(day, day) | extra)
                state["lists"][scope] = self.closing[scope, day.isoformat()] = result | {"day": day.isoformat()}
                if rows is None:
                    break
                state["closed"][scope] = day.isoformat()
                day += DAY

    def compare(self, name, route, filters, expected):
        """Compare a list with the archive and look into every archived record the list no longer shows."""
        rows, result = self.scan(route, filters, expected)
        seen = self.now().astimezone(UTC).isoformat(timespec="microseconds")
        self.state["comparisons"][name] = result | {"filters": filters, "checked_at": seen}
        if rows is None:
            return False
        now, history, missing = self.clock(), HISTORIES[LIST_KINDS[route]], 0
        for control, entry in expected.items():
            if control in rows or control in self.state["recent"] or route == "open_proposals" and entry.deadline <= now:
                continue
            missing += 1
            self.queue(control, history, seen, entry.deadline, day_of(entry.history_at))
            self.state["pending"][control]["absent"] = True
        self.state["comparisons"][name]["missing"] = missing
        return True

    def weekly(self):
        survey = self.state["open"]
        today = self.now().astimezone(BRAZIL).date()
        if "started" not in survey:
            if "checked" in survey and today < date.fromisoformat(survey["checked"]) + 7 * DAY:
                return
            # A tender that opens after its page was read cannot be considered missing from the survey.
            survey["started"] = self.clock()
        started = survey["started"]
        filters = open_filters(date.fromisoformat(started[:10]))
        end = (date.fromisoformat(filters["dataFinal"]) + DAY).isoformat()
        if self.compare("open", "open_proposals", filters, self.index.open_at(started, end)):
            self.state["open"] = dict(checked=self.now().astimezone(BRAZIL).date().isoformat())

    def monthly(self):
        state = self.state
        if "checked" not in state["open"]:
            return
        today = self.now().astimezone(BRAZIL).date()
        month = today.replace(day=1).isoformat()
        if not (cycle := state["month"]) or cycle["month"] != month and cycle["done"]:
            year = anniversary(today, -1).isoformat()
            # A tender published before the archive began may already have contracts that no update list will bring.
            cycle = state["month"] = dict(month=month, year=year, oldest=min(year, state["oldest"] or year),
                                          end=today.isoformat(), slice=0, cursor=0, done=False)
            state["oldest"] = None
        if cycle["done"] or cycle.get("worked") == today.isoformat():
            return
        width = calendar.monthrange(*map(int, cycle["month"].split("-")[:2]))[1]
        specs = [("publications", {"codigoModalidadeContratacao": mode}, cycle["year"]) for mode in MODALITIES]
        specs.append(("contract_publications", {}, cycle["oldest"]))
        while cycle["cursor"] < len(specs):
            route, extra, first = specs[cycle["cursor"]]
            first = date.fromisoformat(first)
            distance = (date.fromisoformat(cycle["end"]) - first).days
            # Newest first: what was published during a round is then compared within days of the next one.
            stop, start = (first + (width - cycle["slice"] - step) * distance // width * DAY for step in (0, 1))
            if start < stop and not self.compare(
                    scope_of(route, extra), route, dates(start, stop - DAY) | extra,
                    self.index.published(LIST_KINDS[route], extra.get("codigoModalidadeContratacao"), start, stop)):
                return
            cycle["cursor"] += 1
        cycle.update(slice=cycle["slice"] + 1, cursor=0, worked=today.isoformat())
        cycle["done"] = cycle["slice"] == width

    # Unread parts

    def rank(self, control, part):
        """Open tenders by deadline, then closed ones, then results, contracts and atas. What failed waits for the rest."""
        group = self.state["pending"][control]
        level = (LINKED if kind_of(control) != "compra" or part.startswith("item_results")
                 else OPEN if group["deadline"] > self.clock() else CLOSED)
        return level, group["parts"][part][0], group["deadline"] if level == OPEN else group["since"], part not in HISTORY_KIND

    def due(self, failures, first):
        """What keeps failing is asked for again 1, 4, 9, 16 hours after the first failure, and so on, ever less often."""
        return not failures or self.now() - datetime.fromisoformat(first) >= timedelta(hours=failures ** 2)

    def read_part(self, control, part, failures):
        """Every row of a part, none when PNCP no longer serves it, or None when it could not be read whole."""
        route, _, argument = part.partition(":")
        rows, previous = [], None
        for page in count(1):
            status, body = self.read(route, control, page, argument, retries=1 if failures else 3,
                                     gap=failures >= GAP_FAILURES)
            disposition, received, more = e.payload_rows(e.REGISTRY[route], status, e.decode_payload(body))
            if disposition not in {"ok", "empty"}:
                return [] if status in NOT_SERVED else None
            received = [row for _, row in received]
            if route == 'price_record' and received and received[0].get('numeroControlePNCP') != control:
                return None
            if received and received == previous:
                return None
            rows += received
            # A page of history or items does not say whether another follows, so only a short one is the last.
            if not (len(received) >= e.COLLECTION_PAGE_SIZE if route in PAGED else more):
                return rows
            previous = received

    def settle(self, control, part):
        """Read one part, take it off the queue and queue what a history says has changed."""
        group = self.state["pending"][control]
        failures, first = group["parts"][part]
        rows = self.read_part(control, part, failures)
        news = changes(control, rows, group["after"]) if rows is not None and part in HISTORY_KIND else None
        if rows is None or part in HISTORY_KIND and news is None:
            group["parts"][part] = failures + 1, first or self.now().astimezone(UTC).isoformat(timespec="seconds")
            self.failed.add((control, part))
            return ()
        del group["parts"][part]
        added = set()
        if news:
            added, (changed, action), unread = news
            kind = kind_of(control)
            self.unread |= {(kind, category) for category in unread}
            if kind == "compra" and not group["after"]:
                added.add("items")
            # An absence that the history does not explain is dated by PNCP's answer at the record's own address. After a
            # change made today, the update list of today tells the rest.
            if group.pop("absent", False) and changed[:10] <= self.day.isoformat():
                added.add(ADDRESSES[kind])
            if action == DELETION:
                added = set()
                group["parts"].clear()
            group["parts"] = dict.fromkeys(added, NEVER_FAILED) | group["parts"]
            group["after"] = None
        if not group["parts"]:
            del self.state["pending"][control]
        return added

    def work(self, *, open_only=False):
        pending = self.state["pending"]
        heap = [(self.rank(control, part), control, part) for control, group in pending.items() for part in group["parts"]
                if (control, part) not in self.failed and self.due(*group['parts'][part])]
        heapify(heap)
        while heap:
            (level, *_), control, part = heappop(heap)
            if open_only and level != OPEN:
                return
            if control in pending and part in pending[control]["parts"]:
                for added in self.settle(control, part):
                    if (control, added) not in self.failed:
                        heappush(heap, (self.rank(control, added), control, added))

    def linked_lists_waiting_for(self):
        waiting = [] if "checked" in self.state["open"] else ["open_proposals"]
        day = self.day.isoformat()
        return waiting + [scope for mode in MODALITIES
                          if self.state["closed"].get(scope := f"updates:{mode}", "") < day]

    def backlog(self):
        now, levels = self.now(), {}
        for control, group in self.state["pending"].items():
            age = max(0, int((now - datetime.fromisoformat(group["since"])).total_seconds()))
            for part, (failures, _) in group["parts"].items():
                level = levels.setdefault(str(self.rank(control, part)[0]), dict(count=0, failing=0, gaps=0, oldest_seconds=0))
                level["count"] += 1
                level["failing"] += failures > 0
                level["gaps"] += failures >= GAP_FAILURES
                level["oldest_seconds"] = max(level["oldest_seconds"], age)
        return levels

    def recover(self):
        seen = self.now().astimezone(UTC).isoformat(timespec="microseconds")
        recover(self.root, self.index, self.state, {f"updates:{mode}" for mode in MODALITIES} | set(LINKED_SCOPES),
                lambda control, after, deadline: self.queue(control, HISTORIES[kind_of(control)], seen, deadline, after))

    def adopt(self, log):
        """Queue what a log saw when its run ended before the state was saved: the tables will show those rows as seen."""
        record.repair_tail(log)
        with log.open("rb") as lines:
            for route, url, seen, status, body in map(record.decode, lines):
                if route not in LIST_KINDS:
                    continue
                query = parse_qs(urlsplit(url).query)
                if route in UPDATE_LISTS:
                    # A state lost before the first day was joined leaves only these logs to tell where the archive starts.
                    self.state["since"] = min(self.state["since"], date.fromisoformat(query["dataInicial"][0]).isoformat())
                if body and (view := list_page(route, status, body, int(query["pagina"][0]))):
                    self.visit(route, self.sighted(route, view.rows, seen, body), {})

    def work_domain_lists(self):
        """Also looks for new agencies and units, once a day: both wait for the archive to have a day."""
        raw = self.state.setdefault('registries', {})
        day = self.day.isoformat()
        profiles = raw.setdefault('profiles', {})
        if raw.get('scanned_day') != day:
            through, keys, published = self.index.registry_references(raw.get('through'))
            for key in published:
                profiles.pop(key, None)
            for key in keys - published:
                profiles.setdefault(key, NEVER_FAILED)
            raw.update(scanned_day=day, through=through)
        if raw.get('through') is None:
            return
        domains = raw.setdefault('domains', {})
        for endpoint in e.DOMAIN_LISTS:
            attempt, last, good = domains.get(endpoint.name, (0, None, None))
            if good and self.day < date.fromisoformat(good) + 7 * DAY:
                continue
            if self.due(attempt, last):
                ok = self.read_registry(endpoint.name, None, None, attempt)
                domains[endpoint.name] = (0, None, day) if ok else (attempt + 1, last or self.clock_utc(), good)

    def work_profiles(self):
        profiles = self.state['registries']['profiles']
        for key, (attempt, first) in list(profiles.items()):
            if attempt is None or not self.due(attempt, first):
                continue
            cnpj, _, unit = key.partition('/')
            route = 'unit' if unit else 'organization'
            if self.read_registry(route, cnpj, unit, attempt):
                profiles[key] = None, None
            else:
                profiles[key] = attempt + 1, first or self.clock_utc()

    def clock_utc(self):
        return self.now().astimezone(UTC).isoformat(timespec='seconds')

    def read_registry(self, route, cnpj, unit, failures):
        status, body = self.read(route, cnpj, 1, unit, retries=1 if failures else 3, gap=True)
        address, _ = request(route, cnpj, 1, unit)
        return registry_rows(route, address, status, e.decode_payload(body)) is not None

    def run(self, staged):
        stopped, certificate = None, None
        if self.lost and (self.index.days or record.record_files(self.root)):
            self.recover()
        for log in [*sorted(staged.glob("*.partial")), *(record.unjoined(self.root, staged) if self.lost else ())]:
            self.adopt(log)
        name = self.now().astimezone(UTC).strftime("%Y%m%dT%H%M%S.%f-")
        with NamedTemporaryFile(dir=staged, prefix=name, suffix=".partial", buffering=0, delete=False) as self.log:
            try:
                self.update_lists(tenders=True)
                if "checked" not in self.state["open"]:
                    self.weekly()
                if not self.linked_lists_waiting_for():
                    self.update_lists(tenders=False)
                self.work(open_only=True)
                self.weekly()
                self.work(open_only=True)
                self.monthly()
                # The lists are few and every contract's type text needs them: a long queue does not keep them waiting.
                self.work_domain_lists()
                self.work()
                self.work_profiles()
            except TimeBudget:
                stopped = "time_budget"
            except KeyboardInterrupt:
                stopped = "keyboard_interrupt"
            except ssl.SSLCertVerificationError as error:
                certificate = str(error)
            finally:
                self.log.flush()
                os.fsync(self.log.fileno())
        size = Path(self.log.name).stat().st_size
        record.save_state(self.state_file, self.state)
        # Only now can a log enter the record, because the state has what it saw. The oldest goes first: a kill between
        # two of them then leaves only answers newer than any the next day of the record can already have.
        for log in sorted(staged.glob("*.partial")):
            log.rename(log.with_suffix(".jsonl")) if log.stat().st_size else log.unlink()
        return self.report(stopped, certificate, size)

    def report(self, stopped, certificate, written):
        state, backlog = self.state, self.backlog()
        registries = state.get('registries', {})
        for stats in self.calls.values():
            stats["calls_per_second"] = stats["calls"] / stats["seconds"] if stats["seconds"] else 0
        waiting, urgent = self.linked_lists_waiting_for(), backlog.get(str(OPEN), dict(count=0, gaps=0))
        day = self.day.isoformat()
        # The state keeps the last reading of each list, and a run that catches up reads a list once for each day.
        readings = self.closing | {(name, result.get("day")): result
                                   for name, result in (state["lists"] | state["comparisons"]).items()}
        short = [dict(list=name) | result for (name, _), result in readings.items()
                 if result["traversed"] and not result["verified"]]
        ready = (not waiting and urgent["count"] == urgent["gaps"]
                 and all(state["closed"].get(scope, "") >= day for scope in LINKED_SCOPES))
        return dict(
            day=day, ready_to_join=ready, stop=stopped, certificate=certificate, lists=state["lists"],
            silent=self.unanswered and not self.answered, stuck=self.stuck,
            linked_lists_waiting_for=waiting, comparisons=state["comparisons"], open=state["open"], month=state["month"],
            scans={key: dict(next_page=scan["page"], distinct=len(scan["seen"]), total=scan["total"])
                   for key, scan in state["scans"].items()},
            backlog=backlog, awaiting_tables=len(state["recent"]),
            registry_backlog=sum(attempt is not None for attempt, _ in registries.get('profiles', {}).values()),
            gaps=dict(price_record_publications=PRICE_GAP, differences=short, unread_events=sorted(map(list, self.unread), key=str)),
            usage=dict(routes=self.calls, refusals=sum(stats["refusals"] for stats in self.calls.values()),
                       downloaded_gb=sum(stats["bytes"] for stats in self.calls.values()) / 1e9,
                       seconds=time.monotonic() - self.started, cpu_seconds=time.process_time() - self.cpu,
                       peak_memory_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024),
                       disk_bytes_written=written + self.state_file.stat().st_size,
                       disk_bytes_free=shutil.disk_usage(self.root).free))


def collect(root, day, seconds, *, transport=None, now=None, published=None):
    now = now or (lambda: datetime.now(UTC))
    if day >= now().astimezone(BRAZIL).date() or seconds <= 0:
        raise ValueError("use um dia fechado e um tempo positivo")
    with record.staging(root) as staged:
        return Collector(root, day, seconds, transport or client.fetch, now, published or root / "public").run(staged)
