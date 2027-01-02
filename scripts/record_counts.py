"""The counts behind the budget in specs/architecture.md that the record itself holds, for each of its days.

    python scripts/record_counts.py RECORD > counts.csv

RECORD is the folder of a record, or the public one as hf://datasets/CONTA/edital-aberto. What a run took in time,
processor, memory and disk is not in the record: each run says it in its log.
"""
import csv
import sys

import duckdb

from edital_aberto.documents.run import FILE_LISTS, LIMIT

DAY = "strptime(regexp_extract(filename, '([0-9]{4}/[0-9]{2}/[0-9]{2})[.]parquet$', 1), '%Y/%m/%d')::DATE"
QUERY = f"""
WITH answers AS (
    SELECT {DAY} AS day, route, url, seen_at, status, body,
           nullif(regexp_extract(url, 'orgaos/[0-9]{{14}}/compras/[0-9]+/[0-9]+'), '') AS tender
    FROM read_parquet($record || '/responses/*/*/*.parquet', filename=true)),
hours AS (
    SELECT day, route, count(*) AS calls FROM answers GROUP BY day, route, date_trunc('hour', seen_at)),
pages AS (
    SELECT {DAY} AS day, url, control, sha256, size, weak, method, locator
    FROM read_parquet($record || '/pages/*/*/*.parquet', filename=true)),
files AS (
    SELECT day, url, control, any_value(size) AS size, bool_or(weak) AS weak
    FROM pages WHERE sha256 IS NOT NULL GROUP BY day, url, control, sha256),
-- An answer that cannot be read as a list says nothing about the files it had.
listed AS (
    SELECT day, url AS listing, seen_at, CASE WHEN status = 200 THEN
               TRY(from_json(decode(body), '[{{"url": "VARCHAR", "uri": "VARCHAR", "statusAtivo": "BOOLEAN"}}]'))
           ELSE [] END AS named
    FROM answers WHERE route IN (SELECT unnest($file_lists)) AND status IN (200, 204, 404, 410, 422)),
last_named AS (
    SELECT listing, coalesce(file.url, file.uri) AS url, max(seen_at) AS seen_at
    FROM (SELECT listing, seen_at, unnest(named) AS file FROM listed) WHERE file.statusAtivo IS NOT FALSE
    GROUP BY ALL),
-- A file is removed when a later list of the same address no longer names it, on the day of the first such list.
removed AS (
    SELECT min(listed.day) AS day FROM last_named
    JOIN listed ON listed.listing = last_named.listing AND listed.seen_at > last_named.seen_at AND listed.named IS NOT NULL
    GROUP BY last_named.listing, last_named.url),
sizes AS (
    SELECT {DAY} AS day, sum(size) AS bytes
    FROM read_blob([$record || '/responses/*/*/*.parquet', $record || '/pages/*/*/*.parquet']) GROUP BY ALL),
per_day AS (
    SELECT day, count(DISTINCT url) AS files, count(DISTINCT control) AS tenders, sum(size) AS bytes,
           count(DISTINCT url) FILTER (weak) AS weak_files, coalesce(sum(size) FILTER (weak), 0) AS weak_bytes
    FROM files GROUP BY day)
SELECT day, 'calls' AS measure, route, count(*)::DOUBLE AS value FROM answers GROUP BY day, route
UNION ALL SELECT day, 'busiest_hour_calls', route, max(calls) FROM hours GROUP BY day, route
UNION ALL SELECT day, 'answer_bytes', NULL, sum(octet_length(body)) FROM answers GROUP BY day
UNION ALL SELECT day, 'calls_per_tender', NULL, count(*) / count(DISTINCT tender) FROM answers
          WHERE tender IS NOT NULL GROUP BY day
UNION ALL SELECT day, 'files', NULL, files FROM per_day
UNION ALL SELECT day, 'file_bytes', NULL, bytes FROM per_day
UNION ALL SELECT day, 'files_per_tender', NULL, files / tenders FROM per_day
UNION ALL SELECT day, 'bytes_per_tender', NULL, bytes / tenders FROM per_day
-- Only a PDF has pages. A locator cites a spreadsheet row or a piece of a text document.
UNION ALL SELECT day, if(locator IS NULL, 'pages_', 'excerpts_') || method, NULL, count(*) FROM pages
          WHERE method IS NOT NULL GROUP BY ALL
UNION ALL SELECT day, 'weak_file_share', NULL, weak_files / files FROM per_day
UNION ALL SELECT day, 'weak_file_bytes', NULL, weak_bytes FROM per_day
UNION ALL SELECT day, 'private_area_days', NULL, $private_area / weak_bytes FROM per_day WHERE weak_bytes > 0
UNION ALL SELECT day, 'removed_files', NULL, count(*) FROM removed GROUP BY day
UNION ALL SELECT day, 'record_bytes', NULL, bytes FROM sizes
ORDER BY day, measure, route
"""


def main():
    with duckdb.connect() as db:
        rows = db.execute(QUERY, dict(record=sys.argv[1], file_lists=sorted(FILE_LISTS), private_area=LIMIT)).fetchall()
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("day", "measure", "route", "value"))
    writer.writerows(rows)


if __name__ == "__main__":
    main()
