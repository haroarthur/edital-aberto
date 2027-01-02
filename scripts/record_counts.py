"""Query the national response record to track sustained pace across routes and queue age."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import duckdb


def query_record(root: Path | str) -> dict:
    """Compute per-route call counts, sustained pace, and window/queue age from responses parquet files."""
    if isinstance(root, Path):
        pattern = str(root / "responses" / "*" / "*" / "*.parquet")
    else:
        pattern = f"{root.rstrip('/')}/responses/*/*/*.parquet"

    con = duckdb.connect()
    routes_sql = """
        SELECT
            route,
            COUNT(*) AS calls,
            COUNT(*) FILTER (WHERE status = 200) AS ok_calls,
            COUNT(*) FILTER (WHERE status = 429) AS refusals,
            COUNT(*) FILTER (WHERE status IS NULL OR status >= 500) AS errors,
            CAST(MIN(seen_at) AS VARCHAR) AS first_seen,
            CAST(MAX(seen_at) AS VARCHAR) AS last_seen,
            EXTRACT(EPOCH FROM (MAX(seen_at) - MIN(seen_at))) AS span_seconds
        FROM read_parquet(?, union_by_name=true)
        GROUP BY route
        ORDER BY calls DESC, route ASC
    """
    rows = con.execute(routes_sql, [pattern]).fetchall()
    routes = []
    for route, calls, ok_calls, refusals, errors, first_seen, last_seen, span_seconds in rows:
        span = float(span_seconds or 0.0)
        pace = round(calls / span, 6) if span > 0 else None
        routes.append({
            "route": route,
            "calls": int(calls),
            "ok_calls": int(ok_calls),
            "refusals": int(refusals),
            "errors": int(errors),
            "first_seen": first_seen,
            "last_seen": last_seen,
            "span_seconds": span,
            "calls_per_second": pace,
        })

    age_sql = """
        SELECT
            CAST(MIN(seen_at) AS VARCHAR) AS oldest_seen,
            CAST(MAX(seen_at) AS VARCHAR) AS newest_seen,
            COUNT(DISTINCT CAST(seen_at AS DATE)) AS active_days,
            EXTRACT(EPOCH FROM (MAX(seen_at) - MIN(seen_at))) / 86400.0 AS span_days
        FROM read_parquet(?, union_by_name=true)
    """
    oldest_seen, newest_seen, active_days, span_days = con.execute(age_sql, [pattern]).fetchone()
    return {
        "oldest_seen": oldest_seen,
        "newest_seen": newest_seen,
        "active_days": int(active_days or 0),
        "span_days": round(float(span_days or 0.0), 3),
        "routes": routes,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "record",
        nargs="?",
        default="hf://datasets/haroarthur/edital-aberto",
        help="Local record directory or Hugging Face dataset URI",
    )
    args = parser.parse_args(argv)
    target = Path(args.record) if not str(args.record).startswith("hf://") else args.record
    result = query_record(target)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
