"""Rebuild a lost state from the permanent record and the index of the tables, without calling PNCP."""
from datetime import date
from urllib.parse import parse_qsl, urlsplit

from .collection_record import record_files
from .collection_source import EVENTS, HISTORIES, HISTORY_KIND, PAGED, UPDATE_LISTS, list_page, scope_of
from .pncp.endpoints import COLLECTION_PAGE_SIZE, NAMES_A_FILE_SQL, REGISTRY

ADDRESS = "'/orgaos/([^/]+)/(compras|contratos)/([0-9]+)/([0-9]+)(?:/atas/([0-9]+))?(?:/(?:itens|termos)/([0-9]+))?'"
# Which record and which part is only compared, so a number stands for each name: years of parts then fit in memory.
PARTS = f"""
    INSERT INTO parts
    WITH answers AS (
        SELECT route, timezone('America/Sao_Paulo', seen_at) AS read_at, status,
               -- In DuckDB 1.5.0, try(decode()) under a filter returns the text of other rows or ends the process,
               -- and a decode() that replaces bytes changes its argument, so it receives a copy.
               try_cast(CASE WHEN encode(decode(body || ''::BLOB, 'replace')) = body THEN decode(body) END AS JSON) AS body,
               regexp_extract(url, {ADDRESS}, ['cnpj', 'kind', 'year', 'sequence', 'ata', 'argument']) AS a
        FROM read_parquet($file) WHERE route IN (SELECT unnest($routes)) AND status IN (200, 204, 404, 410, 422)),
    addressed AS (
        SELECT * EXCLUDE (a), hash(a.cnpj || if(a.kind = 'compras', '-1-', '-2-') || lpad(a.sequence, 6, '0') || '/' || a.year
                   || if(a.ata = '', '', '-' || lpad(a.ata, 6, '0'))) AS key,
               hash(route || if(a.argument = '', '', ':' || a.argument)) AS part FROM answers),
    events AS (
        SELECT key, read_at, unnest(from_json(body, '["JSON"]')) AS event
        FROM addressed JOIN archived USING (key)
        WHERE route IN (SELECT unnest($histories)) AND status = 200
          AND (route = 'contract_history' OR read_at > archived.history_at - INTERVAL 1 DAY))
    SELECT key, part, NULL, max(read_at) FROM addressed
    -- A full page always has another after it, so only a shorter one ends the reading of a part. Commitments say what is left.
    -- An answer with a row the collector refuses was not read.
    WHERE status <> 200 OR (json_type(body) = 'ARRAY' AND (route NOT IN (SELECT unnest($paged)) OR json_array_length(body) < {COLLECTION_PAGE_SIZE})
           OR (body->>'paginasRestantes') = '0' AND json_type(body, '$.data') = 'ARRAY')
       AND len(list_filter(CASE WHEN json_type(body) = 'ARRAY' THEN json_extract(body, '$[*]') ELSE json_extract(body, '$.data[*]') END,
                           lambda row: json_type(row) <> 'OBJECT' OR list_contains($files, route) AND NOT names_a_file(row))) = 0
    GROUP BY ALL
    UNION ALL
    SELECT key, hash(c.route || CASE WHEN c.field IS NULL THEN '' ELSE ':' || json_extract_string(event, '$.' || c.field) END),
           -- Nothing shows that a part was read after an event that has no readable date.
           max(coalesce(try_cast(event->>'logManutencaoDataInclusao' AS TIMESTAMP), 'infinity')), NULL
    FROM events JOIN (SELECT unnest($categories, recursive := true)) c ON try_cast(event->>'categoriaLogManutencao' AS INT) = c.category
    JOIN archived USING (key)
    WHERE c.category = 15 OR archived.gone IS NULL AND events.read_at > archived.history_at - INTERVAL 1 DAY
    GROUP BY ALL"""
UNREAD = """
    WITH unread AS (
        SELECT key, happened AS after FROM (
            SELECT key, part, max(happened) AS happened, max(read_at) AS read_at FROM parts GROUP BY ALL)
        WHERE part <> hash('contract_invoices') AND happened IS NOT NULL AND (read_at IS NULL OR happened > read_at)
        UNION ALL
        SELECT key, coalesce(history_at, '-infinity') FROM archived WHERE gone IS NULL AND (history_at IS NULL OR history_at < seen_at))
    SELECT control, CASE WHEN bool_and(isfinite(after)) THEN min(after)::DATE::VARCHAR ELSE '' END,
           coalesce(strftime(any_value(deadline), '%Y-%m-%dT%H:%M:%S'), ''), NULL
    FROM unread JOIN archived USING (key) GROUP BY control
    UNION ALL
    SELECT control, '', '', 'contract_invoices'
    FROM parts JOIN archived USING (key) WHERE part = hash('contract_invoices') AND (gone IS NULL OR gone_by = 'list')
    GROUP BY control
    HAVING max(happened) IS NOT NULL AND (max(read_at) IS NULL OR max(happened) > max(read_at))"""


def closed_days(db, file):
    """The last day of each update list whose pages in a file bring as many records as the last total PNCP reported."""
    totals, rows = {}, {}
    answers = db.execute("SELECT route, url, status, body FROM read_parquet(?) WHERE route IN (SELECT unnest(?)) ORDER BY seen_at",
                         [file, list(UPDATE_LISTS)])
    for route, url, status, body in iter(answers.fetchone, None):
        query = dict(parse_qsl(urlsplit(url).query))
        if view := list_page(route, status, body, int(query["pagina"])):
            key = scope_of(route, query), query["dataInicial"]
            rows.setdefault(key, set()).update(view.rows)
            if view.total is not None:
                totals[key] = view.total
    return {scope: date.fromisoformat(day).isoformat() for (scope, day), total in sorted(totals.items()) if len(rows[scope, day]) >= total}


def recover(root, index, state, scopes, queue):
    """Fill a new state with the closed days, and queue the histories that were not read or cite a part that was not."""
    files = record_files(root)
    if ["-".join(file.with_suffix("").parts[-3:]) for file in files] != index.days:
        raise ValueError("o estado se perdeu, e o registro e as tabelas não têm os mesmos dias: "
                         "complete a pasta responses ou refaça as tabelas antes de coletar")
    state["since"], state["oldest"] = index.first_day, index.oldest()
    db, files = index.db, [str(file) for file in files]
    for file in reversed(files):
        state["closed"] = closed_days(db, file) | state["closed"]
        if state["closed"].keys() >= scopes:
            break
    routes = {route for _, route, _ in EVENTS.values() if route} | HISTORY_KIND.keys()
    named = dict(routes=sorted(routes), paged=sorted(PAGED), histories=sorted(HISTORIES.values()),
                 files=[route for route, endpoint in REGISTRY.items() if endpoint.table == "document"],
                 categories=[dict(category=n, route=route, field=field) for n, (_, route, field) in EVENTS.items() if route])
    db.execute("""CREATE TEMP TABLE archived AS
        SELECT control, hash(control) AS key, timezone('America/Sao_Paulo', seen_at) AS seen_at,
               timezone('America/Sao_Paulo', history_at) AS history_at, deadline, gone, gone_by
        FROM sightings""")
    db.execute("CREATE TEMP TABLE parts (key UBIGINT, part UBIGINT, happened TIMESTAMP, read_at TIMESTAMP)")
    db.execute(NAMES_A_FILE_SQL)
    for file in files:
        db.execute(PARTS, named | {"file": file})
    for control, after, deadline, part in db.execute(UNREAD).fetchall():
        queue(control, part, after, deadline)
    db.execute("DROP TABLE parts")
    db.execute("DROP TABLE archived")
