"""Tests for the monthly national registry query."""
from __future__ import annotations

from datetime import datetime, timezone

import duckdb

from scripts.record_counts import query_record


def test_query_record_tracks_routes_pace_and_span(tmp_path):
    """Monthly registry query reports per-route calls, sustained pace, and active span."""
    parquet_dir = tmp_path / "responses" / "2026" / "12"
    parquet_dir.mkdir(parents=True)
    parquet_file = parquet_dir / "26.parquet"

    con = duckdb.connect()
    con.execute(
        """
        CREATE TABLE r (route VARCHAR, url VARCHAR, seen_at TIMESTAMPTZ, status INTEGER, body VARCHAR);
        INSERT INTO r VALUES
            ('updates', 'https://pncp.gov.br/u/1', '2026-12-26T10:00:00+00:00', 200, 'e30='),
            ('updates', 'https://pncp.gov.br/u/2', '2026-12-26T10:00:10+00:00', 429, 'e30='),
            ('contract_publications', 'https://pncp.gov.br/c/1', '2026-12-26T10:00:00+00:00', 500, NULL);
        """
    )
    con.execute(f"COPY r TO '{parquet_file}' (FORMAT PARQUET)")

    result = query_record(tmp_path)
    assert result["active_days"] == 1
    assert len(result["routes"]) == 2
    updates = next(r for r in result["routes"] if r["route"] == "updates")
    assert updates["calls"] == 2
    assert updates["ok_calls"] == 1
    assert updates["refusals"] == 1
    assert updates["span_seconds"] == 10.0
    assert updates["calls_per_second"] == 0.2
    contracts = next(r for r in result["routes"] if r["route"] == "contract_publications")
    assert contracts["errors"] == 1
    assert contracts["calls_per_second"] is None
