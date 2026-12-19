"""PNCP transport and data contracts exercised with Boquim captures."""
import json
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from types import SimpleNamespace
from urllib.parse import urlsplit

from edital_aberto.pncp import client, endpoints
from edital_aberto.pncp.identifiers import control_parts, hash_json, read_json
from edital_aberto.raw.store import Capture


ROOT = Path(__file__).resolve().parents[1]
BOQUIM = ROOT / "examples/sergipe/captures/boquim"
BOQUIM_DISCOVERY = ROOT / "tests/fixtures/pncp/entities/11270608000152-2026-7"
IDENTIFIERS = {"cnpj": "11270608000152", "year": 2026, "sequence": 7}


def capture(path):
    text = path.read_text()
    envelope = json.loads(text, parse_float=Decimal)
    body = text.partition('  "data": ')[2].rstrip().removesuffix("}").rstrip().encode()
    return envelope, body


def test_endpoint_declarations_distinguish_item_and_result_pagination():
    """The live origin can change without changing the routes or pagination recorded for Boquim."""
    for route, params, file in (
        (endpoints.PROCUREMENT, IDENTIFIERS, BOQUIM / "procurement.json"),
        (endpoints.ITEMS, IDENTIFIERS, BOQUIM / "items.json"),
        (endpoints.ITEM_RESULTS, IDENTIFIERS | {"item": 8026031}, BOQUIM / "item_8026031_results.json"),
        (endpoints.PROCUREMENT_CONTRACTS, IDENTIFIERS, BOQUIM_DISCOVERY / "procurement_contracts.json"),
    ):
        recorded, _ = capture(file)
        assert route.url(**params) == endpoints.PNCP_ORIGIN + urlsplit(recorded["_url"]).path
    assert endpoints.ITEMS.parameters(2) == {"pagina": 2, "tamanhoPagina": 10}
    assert endpoints.ITEM_RESULTS.pagination is None
    assert endpoints.PROCUREMENT_CONTRACTS.pagination == endpoints.Pagination("envelope", 50)


def test_frozen_and_http_responses_retain_pncp_values_and_digest():
    """The offline replay keeps the recorded source, decimals and established digest."""
    items, body = capture(BOQUIM / "items.json")
    capture_data = Capture("items", "2026-12-18T09:00:00-03:00", "saved", body, items["_status"],
                           url=client.request_url(items["_url"], items["_params"]), parameters=items["_params"])
    restored = Capture.from_fixture(capture_data.fixture())
    assert restored.body == body
    assert restored.url == (
        "https://pncp.gov.br/api/pncp/v1/orgaos/11270608000152/compras/2026/7/itens?pagina=1&tamanhoPagina=50"
    )
    data = read_json(restored.body)
    assert [item["numeroItem"] for item in data] == [8026031, 8026032, 8026033, 8026034]
    assert data[0]["valorUnitarioEstimado"].as_tuple() == Decimal("5.0").as_tuple()
    # Baseline digest of the unmodified captured item array.
    assert hash_json(data) == "29b330bb12d70abc2d25e8e487228dc560b47a1672e5f5a218459d67cf442007"


def test_client_paces_and_retries_a_consultation_before_returning_the_capture(monkeypatch):
    """Keep consultation pacing and backoff for 429 and 5xx without calling the PNCP."""
    procurement, body = capture(BOQUIM / "procurement.json")
    requests = []
    start = 1000.0
    now = [start]

    class Consultation(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append((self.path, now[0] - start))
            if len(requests) == 1:
                self.send_response(429)
                self.send_header("Retry-After", "0")
                self.end_headers()
            elif len(requests) == 2:
                self.send_response(503)
                self.end_headers()
            else:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(body)

    monkeypatch.setattr(client, "time", SimpleNamespace(monotonic=lambda: now[0],
                                                       sleep=lambda delay: now.__setitem__(0, now[0] + delay)))
    monkeypatch.setattr(client, "_last", {})
    with HTTPServer(("127.0.0.1", 0), Consultation) as server:
        host = f"http://127.0.0.1:{server.server_port}"
        path = "/api/consulta/v1/orgaos/11270608000152/compras/2026/7"
        monkeypatch.setattr(client, "INTERVALS", {client.CONSULTATION.replace(endpoints.PNCP_ORIGIN, host):
                                                  client.INTERVALS[client.CONSULTATION]})
        worker = Thread(target=server.serve_forever)
        worker.start()
        try:
            status, _, received = client.fetch(host + path)
        finally:
            server.shutdown()
            worker.join()
    assert requests == [(path, 0.0), (path, 4.5), (path, 14.5)]
    assert status == procurement["_status"]
    assert received == body
    notice = read_json(received)["numeroControlePNCP"]
    assert control_parts("compra", notice) == ("11270608000152", "000007", "2026")
