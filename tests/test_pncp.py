"""PNCP transport and data contracts exercised with Boquim captures."""
import json
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from socketserver import BaseRequestHandler, TCPServer
from ssl import PROTOCOL_TLS_SERVER, SSL_ERROR_SSL, SSLCertVerificationError, SSLContext
from subprocess import run
from threading import Thread
from types import SimpleNamespace
from urllib.parse import urlsplit
from urllib.request import build_opener

import pytest

from edital_aberto.pncp import client, endpoints
from edital_aberto.pncp.identifiers import control_parts, hash_json, read_json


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


def test_recorded_responses_retain_pncp_values_and_digest():
    """A recorded answer keeps its request address, decimals and established digest."""
    items, body = capture(BOQUIM / "items.json")
    assert client.request_url(items["_url"], items["_params"]) == (
        "https://pncp.gov.br/api/pncp/v1/orgaos/11270608000152/compras/2026/7/itens?pagina=1&tamanhoPagina=50"
    )
    data = read_json(body)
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


def test_empty_and_failed_answers_are_classified_by_the_declared_endpoint():
    """A saved answer with nothing in it is not a failure, and a missing tender is not an empty one."""
    fixtures = ROOT / "tests/fixtures/pncp"
    empty = read_json((BOQUIM_DISCOVERY / "contract_2026_13_commitments.json").read_bytes())
    failed = read_json((fixtures / "limits/missing_procurement.json").read_bytes())
    page_end = read_json((fixtures / "limits/page_past_end.json").read_bytes())
    assert endpoints.payload_rows(endpoints.CONTRACT_COMMITMENTS, empty["_status"], empty["data"]) == ("empty", (), False)
    assert endpoints.payload_rows(endpoints.PROCUREMENT, failed["status"], failed["resposta"]) == ("failed", (), False)
    assert endpoints.payload_rows(endpoints.PUBLICATIONS, page_end["status"], None) == ("empty", (), False)


def serve_once_per_request(server, url):
    """Fetch from a local server without waiting, and return what each attempt reported."""
    attempts = []
    worker = Thread(target=server.serve_forever)
    worker.start()
    try:
        client.fetch(url, max_retries=3, on_attempt=lambda *attempt: attempts.append(attempt))
    finally:
        server.shutdown()
        worker.join()
    return attempts


@pytest.fixture
def no_waiting(monkeypatch):
    monkeypatch.setattr(client, "time", SimpleNamespace(monotonic=lambda: 1000, sleep=lambda _: None))
    monkeypatch.setattr(client, "_last", {})


def test_tls_failure_reports_the_exception_and_cause_on_each_attempt(no_waiting):
    """A transport failure is retried, and each attempt says what failed underneath."""
    class PlaintextService(BaseRequestHandler):
        def handle(self):
            self.request.recv(4096)
            self.request.sendall(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")

    with TCPServer(("127.0.0.1", 0), PlaintextService) as server:
        attempts = serve_once_per_request(server, f"https://127.0.0.1:{server.server_address[1]}/")
    assert [(status, body) for _, status, _, body, _ in attempts] == [(-1, b"")] * 3
    for *_, (wrapper, cause) in attempts:
        assert (wrapper["type"], cause["type"], cause["errno"]) == ("URLError", "SSLError", SSL_ERROR_SSL)
        assert "WRONG_VERSION_NUMBER" in cause["message"]


def test_client_stops_at_the_first_certificate_verification_failure(tmp_path, monkeypatch, no_waiting):
    """An unverified server is never asked twice."""
    # Trust the disposable certificate so that only its hostname is rejected.
    certificate, key = tmp_path / "localhost.pem", tmp_path / "localhost-key.pem"
    run(["openssl", "req", "-new", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
         "-nodes", "-days", "1", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
         "-out", str(certificate), "-keyout", str(key)], check=True, capture_output=True)
    context = SSLContext(PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificate, key)
    monkeypatch.setenv("SSL_CERT_FILE", str(certificate))
    # OpenSSL built by Nix reads this variable before SSL_CERT_FILE.
    monkeypatch.delenv("NIX_SSL_CERT_FILE", raising=False)
    monkeypatch.setattr(client, "_NO_REDIRECT", build_opener(client.NoRedirect()))
    attempts = []
    with HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler) as server:
        server.socket = context.wrap_socket(server.socket, server_side=True)
        worker = Thread(target=server.serve_forever)
        worker.start()
        try:
            with pytest.raises(SSLCertVerificationError, match="IP address mismatch"):
                client.fetch(f"https://127.0.0.1:{server.server_port}/", max_retries=3,
                             on_attempt=lambda *attempt: attempts.append(attempt))
        finally:
            server.shutdown()
            worker.join()
    assert [status for _, status, *_ in attempts] == [-1]
