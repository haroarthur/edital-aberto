"""specs/collection.md: recovery when a contracts page fails, using recorded PNCP rows and a disposable archive."""
import json
from datetime import UTC, date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from urllib.parse import parse_qs, urlsplit

from edital_aberto import daily
from edital_aberto.collect import MODALITIES, TimeBudget, collect, new_state
from edital_aberto.collection_index import Index
from edital_aberto.pncp import client
from edital_aberto.stores import open_stores

from test_collect import CONTRACTS, DAY, EVE, NOW, OPEN, PUBLICATIONS, Pncp, address, captures, listed, recorded, row_of, rows_of, tables, told  # noqa: F401
from test_daily import Machines, no_waiting  # noqa: F401


REPORTED_TOTAL = 262_966  # PNCP's last reported total in the page-474 incident.


def scan_key(start, end):
    return f'contract_publications:{{"dataFinal":"{end}","dataInicial":"{start}"}}'


def checkpoint(day, end, width, page, total, seen, *, stopped=False):
    """The comparison saved by the old collector, on the last list of the month's first slice."""
    state = new_state(day)
    oldest = end - timedelta(days=31 * width)
    start = end - timedelta(days=width)
    state["open"] = {"checked": day.isoformat()}
    state["month"] = dict(month="2026-12-01", year="2025-12-22", oldest=oldest.isoformat(), end=end.isoformat(),
                          slice=0, cursor=len(MODALITIES), done=False)
    cursor = dict(page=page, total=total, at=f"{day}T09:00:00", seen=seen, before=None)
    if stopped:
        cursor["stopped"] = page
    key = scan_key(start.strftime("%Y%m%d"), (end - timedelta(days=1)).strftime("%Y%m%d"))
    state["scans"][key] = cursor
    return state, key


def serve(pncp, contracts):
    def transport(url, params, **hooks):
        if url.endswith("/contratos"):
            return contracts(url, params, **hooks)
        return pncp(url, params, **hooks)
    return transport


def test_page_474_recovers_across_restarts_with_metadata_only_diagnostics(tmp_path, captures, no_waiting, capsys):
    """specs/collection.md: a repeated empty contracts page splits into adjacent windows, and a restart reads only the unfinished one."""
    at = datetime(2026, 12, 28, 15, tzinfo=UTC)
    day = date(2026, 12, 27)
    first, second = [row | {"numeroControlePncpCompra": OPEN, "dataPublicacaoPncp": publication} for row, publication
                     in zip(rows_of(captures, 144)[:2], ("2026-12-02T10:00:00", "2026-12-03T10:00:00"), strict=True)]
    number = first["numeroControlePNCP"]
    state, key = checkpoint(day, date(2026, 12, 26), 45, 474, REPORTED_TOTAL, {number: ["", ""]})
    state["recent"][OPEN] = at.isoformat()
    path = tmp_path / "state.json"
    path.write_text(json.dumps(state))
    original = ("20261111", "20261225", 474)
    left = ("20261111", "20261202", 1)
    right = ("20261203", "20261225", 1)
    migrated = first | {"dataPublicacaoPncp": "2026-12-03T10:00:00"}
    short = listed([second], 2, 1, 500)[1]
    replies = [({original: (200, b"")}, [original]),
               ({original: None, left: (200, b""), right: (200, b"")}, [original] * 3 + [left, right]),
               ({original: (200, b""), left: listed([first], 1, 1, 500), right: (200, short)}, [original, left, right]),
               ({right: listed([second, migrated], 2, 1, 500)}, [right])]
    requested = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            query = parse_qs(urlsplit(self.path).query)
            request = (query["dataInicial"][0], query["dataFinal"][0], int(query["pagina"][0]))
            requested.append(request)
            if (answer := responses.get(request)) is not None:
                status, body = answer
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        def log_message(self, *_):
            pass

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever)
        worker.start()
        try:
            def contracts(url, params, *, on_attempt, **hooks):
                def observed(_, *answer):
                    on_attempt(client.request_url(url, params), *answer)

                return client.fetch(f"http://127.0.0.1:{server.server_port}/contratos", params,
                                    **(hooks | {"pause": lambda _: None, "on_attempt": observed}))

            for attempt, (responses, expected_requests) in enumerate(replies):
                pncp = Pncp(captures)
                requested.clear()
                result = collect(tmp_path, day, 30, transport=serve(pncp, contracts), now=lambda: at)
                saved = json.loads(path.read_bytes())
                diagnostic_lines = capsys.readouterr().err.splitlines()
                diagnostics = [json.loads(line)["contract_page"] for line in diagnostic_lines]
                with capsys.disabled():
                    for line in diagnostic_lines:
                        print(line)
                    print(json.dumps(dict(requested=requested, comparison=result["comparisons"]["contract_publications:"],
                                          scans=result["scans"], stuck=result["stuck"])))
                assert requested == expected_requests
                assert len(diagnostics) == len(requested)
                if attempt == 0:
                    assert result["scans"][key]["next_page"] == 474
                    assert (diagnostics[0]["page"], diagnostics[0]["status"], diagnostics[0]["bytes"]) == (474, 200, 0)
                elif attempt == 1:
                    assert saved["scans"][key]["seen"] == {number: ["", ""]}
                    assert not result["comparisons"]["contract_publications:"]["verified"]
                    assert "missing" not in result["comparisons"]["contract_publications:"]
                    assert all(line["transport"] == ["RemoteDisconnected"] and line["status"] is None and line["bytes"] == 0
                               for line in diagnostics[:3])
                    assert result["stuck"][key] == 474
                elif attempt == 2:
                    assert saved["scans"][key]["seen"] == {number: ["", ""]}
                    assert not result["comparisons"]["contract_publications:"]["verified"]
                    assert "missing" not in result["comparisons"]["contract_publications:"]
                    short_page = diagnostics[-1]
                    assert (short_page["page"], short_page["status"], short_page["bytes"], short_page["reported_page"],
                            short_page["pages"], short_page["total"], short_page["rows"]) == (1, 200, len(short), 1, 1, 2, 1)
                else:
                    assert key not in saved["scans"]
                    compared = result["comparisons"]["contract_publications:"]
                    assert compared["verified"] and compared["distinct"] == 2 and compared["missing"] == 0
                assert number not in "\n".join(diagnostic_lines) and second["numeroControlePNCP"] not in "\n".join(diagnostic_lines)
        finally:
            server.shutdown()
            worker.join()
    retained = {row["numeroControlePNCP"] for url, _, body in recorded(tmp_path) if url.startswith("contratos?") and body
                for row in json.loads(body)["data"]}
    assert retained == {number, second["numeroControlePNCP"]}


def test_an_unresolved_single_day_keeps_the_parent_pending_without_blocking_publication(tmp_path, captures, no_waiting, capsys):
    """specs/collection.md: a day that still fails stays visible, does not authorize an absence, and does not block the daily archive."""
    contract = rows_of(captures, 144)[0] | {"numeroControlePncpCompra": OPEN, "dataPublicacaoPncp": f"{EVE}T10:00:00"}
    number = contract["numeroControlePNCP"]
    pncp = Pncp(captures)
    pncp.history(number, (3, 0, f"{EVE}T10:00:00"))
    asked = []

    def contracts(url, params, *, on_attempt, **_):
        window = params["dataInicial"], params["dataFinal"]
        asked.append(window)
        status = 204 if window in {("20261218", "20261219"), ("20261220", "20261220")} else 200
        on_attempt(client.request_url(url, params), status, {}, b"", None)
        return status, {}, b""

    transport = serve(pncp, contracts)
    transport.now = datetime(2026, 12, 23, 15, tzinfo=UTC)
    machines = Machines(tmp_path, transport)
    tables(machines.store, *told([row_of(captures, OPEN), contract]), day=EVE)
    index = Index(machines.store / "public", tmp_path / "spill")
    assert number in index.published("contrato", None, EVE, DAY)
    index.db.close()
    state, parent = checkpoint(DAY, DAY, 4, 1, 1, {}, stopped=True)
    seed = tmp_path / "seed"
    seed.mkdir()
    (seed / "state.json").write_text(json.dumps(state))
    _, _, _, store, originals = open_stores(str(machines.store))
    daily.save(store, originals, seed, set())
    child = scan_key("20261221", "20261221")

    requests = [
        [("20261218", "20261221"), ("20261218", "20261219"), ("20261220", "20261221")],
        [("20261220", "20261221"), ("20261220", "20261220"), ("20261221", "20261221")],
        [("20261221", "20261221")],
    ]
    for attempt, expected in enumerate(requests):
        asked.clear()
        transport.now = datetime(2026, 12, 23 + attempt, 15, tzinfo=UTC)
        actual = machines.run()
        lines = capsys.readouterr().out.splitlines()
        report = next(json.loads(line)["collected"] for line in lines if line.startswith('{"collected":'))
        state = machines.state("state.json")
        public = list(machines.files("record"))
        with capsys.disabled():
            print(json.dumps(dict(requested=asked, exit=actual, published=public,
                                  comparison=report["comparisons"]["contract_publications:"],
                                  scans=report["scans"], stuck=report["stuck"])))
            for line in lines:
                if line.startswith("::error::"):
                    print(line)
        assert asked == expected
        assert parent in state["scans"]
        assert report["month"]["cursor"] == len(MODALITIES)
        assert "missing" not in state["comparisons"]["contract_publications:"]
        assert number not in state["pending"] and not any(path.startswith(address(number).split("/v1/")[1]) for path, _ in pncp.calls)
        assert public == [f"responses/2026/12/{day}.parquet" for day in range(22, 23 + attempt)]
        assert machines.catalog()["last_day"] == f"2026-12-{22 + attempt}"
        if attempt:
            assert report["scans"][child]["failed_page"] == 1
        if attempt == 2:
            assert actual == 1 and report["stuck"][child] == 1


def test_an_unsplit_contract_window_that_falls_short_declares_its_gap_and_advances(tmp_path, captures, no_waiting):
    """specs/collection.md: a traversal that gets no closer to the reported total declares the gap and moves on."""
    repeated, missing = [row | {"numeroControlePncpCompra": OPEN, "dataPublicacaoPncp": f"{EVE}T10:00:00"}
                         for row in rows_of(captures, 144)[:2]]
    state, parent = checkpoint(DAY, DAY, 2, None, None, {})
    path = tmp_path / "state.json"
    path.write_text(json.dumps(state))
    tables(tmp_path, *told([row_of(captures, OPEN), repeated, missing]), day=EVE)
    pncp = Pncp(captures)
    pncp.show(CONTRACTS, [repeated, repeated])

    result = collect(tmp_path, DAY, 30, transport=pncp, now=lambda: NOW)

    assert result["month"]["slice"] == 1 and parent not in json.loads(path.read_bytes())["scans"]
    [gap] = result["gaps"]["differences"]
    assert (gap["list"], gap["total"], gap["distinct"], gap["difference"], gap["verified"]) == ("contract_publications:", 2, 1, -1, False)
    assert "missing" not in result["comparisons"]["contract_publications:"]
    missing_address = address(missing["numeroControlePNCP"]).split("/v1/")[1]
    assert not any(path.startswith(missing_address) for path, _ in pncp.calls)


def test_a_collection_without_the_monthly_comparison_leaves_it_where_it_was(tmp_path, captures, no_waiting):
    """README, Coleta agendada: the run on GitHub reads the day and leaves the monthly comparison to another machine."""
    repeated = row_of(captures, 144) | {"numeroControlePncpCompra": OPEN, "dataPublicacaoPncp": f"{EVE}T10:00:00"}
    state, parent = checkpoint(DAY, DAY, 2, None, None, {})
    path = tmp_path / "state.json"
    path.write_text(json.dumps(state))
    tables(tmp_path, *told([row_of(captures, OPEN), repeated]), day=EVE)
    pncp = Pncp(captures)
    pncp.show(CONTRACTS, [repeated])

    result = collect(tmp_path, DAY, 30, transport=pncp, now=lambda: NOW, monthly=False)

    assert result["month"] == state["month"] and parent in json.loads(path.read_bytes())["scans"]
    assert not {CONTRACTS, PUBLICATIONS} & set(pncp.paths())


def test_time_budget_inside_the_first_working_child_clears_the_wide_page_alert(tmp_path, captures, no_waiting, capsys):
    """specs/collection.md: a narrower response clears the wide page alert even when the run stops before that window is finished."""
    row = rows_of(captures, 144)[0] | {"dataPublicacaoPncp": "2026-12-20T10:00:00"}
    state, parent = checkpoint(DAY, DAY, 2, 1, 2, {}, stopped=True)
    path = tmp_path / "state.json"
    path.write_text(json.dumps(state))
    wide, left, right = ("20261220", "20261221"), ("20261220", "20261220"), ("20261221", "20261221")
    asked = []
    pncp = Pncp(captures)

    def contracts(url, params, *, on_attempt, **_):
        window = params["dataInicial"], params["dataFinal"]
        asked.append(window)
        if window == left and asked.count(left) == 2:
            raise TimeBudget
        status, body = {wide: (200, b""), left: success, right: (204, b"")}[window]
        on_attempt(client.request_url(url, params), status, {}, body, None)
        return status, {}, body

    success = listed([row, row], 2, 1, 500)
    result = collect(tmp_path, DAY, 30, transport=serve(pncp, contracts), now=lambda: NOW)
    with capsys.disabled():
        print(json.dumps(dict(requested=asked, stop=result["stop"], scans=result["scans"], stuck=result["stuck"])))
    assert result["stop"] == "time_budget" and asked == [wide, left, left]
    assert parent in result["scans"] and parent not in result["stuck"]
    assert result["scans"][scan_key(*left)]["distinct"] == 1

    asked.clear()
    success = listed([row], 1, 1, 500)
    result = collect(tmp_path, DAY, 30, transport=serve(pncp, contracts), now=lambda: NOW)
    assert asked == [left, right] and parent not in result["scans"]
    assert result["comparisons"]["contract_publications:"]["verified"]


def test_a_short_child_is_kept_until_its_sibling_finishes_and_the_gap_is_declared(tmp_path, captures, no_waiting):
    """specs/collection.md: a finished short half is not reread, and the month advances once both halves have been read to the end."""
    readable, sibling, absent = [row | {"numeroControlePncpCompra": OPEN, "dataPublicacaoPncp": day + "T10:00:00"}
                                 for row, day in zip(rows_of(captures, 144)[:3], ("2026-12-20", "2026-12-21", "2026-12-20"), strict=True)]
    unreadable = readable | {"numeroControlePNCP": "incompleto"}
    state, parent = checkpoint(DAY, DAY, 2, 1, 4, {readable["numeroControlePNCP"]: ["", ""]}, stopped=True)
    path = tmp_path / "state.json"
    path.write_text(json.dumps(state))
    tables(tmp_path, *told([row_of(captures, OPEN), readable, sibling, absent]), day=EVE)
    wide, left, right = ("20261220", "20261221"), ("20261220", "20261220"), ("20261221", "20261221")
    answers = {wide: (200, b""), left: listed([readable, readable, unreadable], 3, 1, 500), right: (200, b"")}
    pncp = Pncp(captures)
    asked = []

    def contracts(url, params, *, on_attempt, **_):
        window = params["dataInicial"], params["dataFinal"]
        asked.append(window)
        status, body = answers[window]
        on_attempt(client.request_url(url, params), status, {}, body, None)
        return status, {}, body

    transport = serve(pncp, contracts)
    first = collect(tmp_path, DAY, 30, transport=transport, now=lambda: NOW)
    assert asked == [wide, left, left, right] and first["month"]["slice"] == 0
    assert not first["comparisons"]["contract_publications:"]["traversed"]
    assert parent in json.loads(path.read_bytes())["scans"]

    asked.clear()
    answers[right] = listed([sibling], 1, 1, 500)
    second = collect(tmp_path, DAY, 30, transport=transport, now=lambda: NOW)
    saved = json.loads(path.read_bytes())
    assert asked == [right] and saved["month"]["slice"] == 1 and parent not in saved["scans"]
    [gap] = second["gaps"]["differences"]
    assert (gap["total"], gap["distinct"], gap["difference"], gap["traversed"], gap["verified"], gap["unreadable"]) == (
        4, 2, -1, True, False, ["incompleto"])
    assert "missing" not in second["comparisons"]["contract_publications:"]
    absent_address = address(absent["numeroControlePNCP"]).split("/v1/")[1]
    assert not any(request.startswith(absent_address) for request, _ in pncp.calls)
