"""Rebuild a lost state from the permanent record and the index of the tables, without calling PNCP."""
from .collection_record import record_files
from .collection_source import EVENTS, HISTORIES, HISTORY_KIND, PAGED, UPDATE_LISTS
from .pncp.endpoints import COLLECTION_PAGE_SIZE

# A closed day is proved by its own pages: as many distinct records as the last total PNCP reported.
CLOSED = """
    WITH pages AS (
        SELECT route || ':' || regexp_extract(url, 'codigoModalidadeContratacao=([0-9]+)', 1) AS scope,
               strptime(regexp_extract(url, 'dataInicial=([0-9]+)', 1), '%Y%m%d')::DATE AS day, seen_at,
               CASE WHEN status = 204 THEN '{"totalRegistros": 0, "data": []}'::JSON ELSE try_cast(decode(body) AS JSON) END AS page
        FROM read_parquet(?) WHERE route IN (SELECT unnest(?)) AND (status = 204 OR status = 200 AND body IS NOT NULL)),
    totals AS (SELECT scope, day, arg_max((page->>'totalRegistros')::INT, seen_at) AS total FROM pages GROUP BY ALL),
    rows AS (SELECT scope, day, unnest(from_json(page->'data', '["JSON"]')) AS row FROM pages),
    found AS (SELECT scope, day, count(DISTINCT coalesce(row->>'numeroControlePNCPAta', row->>'numeroControlePNCP')) AS found FROM rows GROUP BY ALL)
    SELECT scope, max(day)::VARCHAR FROM totals LEFT JOIN found USING (scope, day) WHERE coalesce(found, 0) >= total GROUP BY scope"""
ADDRESS = "'/orgaos/([^/]+)/(compras|contratos)/([0-9]+)/([0-9]+)(?:/atas/([0-9]+))?(?:/(?:itens|termos)/([0-9]+))?'"
# Which record and which part is only compared, so a number stands for each name: years of parts then fit in memory.
PARTS = f"""
    INSERT INTO parts
    WITH answers AS (
        SELECT route, timezone('America/Sao_Paulo', seen_at) AS read_at, status, try_cast(decode(body) AS JSON) AS body,
               regexp_extract(url, {ADDRESS}, ['cnpj', 'kind', 'year', 'sequence', 'ata', 'argument']) AS a
        FROM (SELECT * REPLACE (CASE WHEN route IN (SELECT unnest($paged)) THEN body END AS body) FROM read_parquet($file))
        WHERE route IN (SELECT unnest($routes)) AND status IN (200, 204, 404, 410, 422)),
    addressed AS (
        SELECT * EXCLUDE (a), hash(a.cnpj || if(a.kind = 'compras', '-1-', '-2-') || lpad(a.sequence, 6, '0') || '/' || a.year
                   || if(a.ata = '', '', '-' || lpad(a.ata, 6, '0'))) AS key,
               hash(route || if(a.argument = '', '', ':' || a.argument)) AS part FROM answers),
    events AS (
        SELECT key, unnest(from_json(body, '["JSON"]')) AS event
        FROM addressed JOIN archived USING (key)
        WHERE route IN (SELECT unnest($histories)) AND status = 200 AND read_at > archived.history_at - INTERVAL 1 DAY)
    SELECT key, part, NULL, max(read_at) FROM addressed
    -- A full page always has another after it, so only a shorter one ends the reading of a part.
    WHERE route NOT IN (SELECT unnest($paged)) OR status <> 200 OR json_array_length(body) < {COLLECTION_PAGE_SIZE} GROUP BY ALL
    UNION ALL
    SELECT key, hash(c.route || CASE WHEN c.field IS NULL THEN '' ELSE ':' || json_extract_string(event, '$.' || c.field) END),
           max((event->>'logManutencaoDataInclusao')::TIMESTAMP), NULL
    FROM events JOIN (SELECT unnest($categories, recursive := true)) c ON (event->>'categoriaLogManutencao')::INT = c.category
    GROUP BY ALL"""
UNREAD = """
    WITH unread AS (
        SELECT key, min(happened) AS after FROM (
            SELECT key, part, max(happened) AS happened, max(read_at) AS read_at FROM parts GROUP BY ALL)
        WHERE happened > read_at OR happened IS NOT NULL AND read_at IS NULL GROUP BY key
        UNION ALL
        SELECT key, coalesce(history_at, '-infinity') FROM archived WHERE history_at IS NULL OR history_at < seen_at)
    SELECT control, CASE WHEN isfinite(min(after)) THEN min(after)::DATE::VARCHAR ELSE '' END,
           coalesce(strftime(any_value(deadline), '%Y-%m-%dT%H:%M:%S'), '')
    FROM unread JOIN archived USING (key) GROUP BY control"""


def recover(root, index, state, scopes, queue):
    """Fill a new state with the closed days, and queue the histories that were not read or cite a part that was not."""
    files = [str(path) for path in record_files(root)]
    if index.last_day != "-".join(files[-1].removesuffix(".parquet").split("/")[-3:]):
        raise ValueError("o estado se perdeu e as tabelas não chegam ao último dia do registro: refaça as tabelas antes de coletar")
    state["since"], state["oldest"] = index.first_day, index.oldest()
    db = index.db
    for file in reversed(files):
        for scope, day in db.execute(CLOSED, [file, list(UPDATE_LISTS)]).fetchall():
            state["closed"].setdefault(scope, day)
        if state["closed"].keys() >= scopes:
            break
    routes = {route for _, route, _ in EVENTS.values() if route} | HISTORY_KIND.keys()
    named = dict(routes=sorted(routes), paged=sorted(PAGED), histories=sorted(HISTORIES.values()),
                 categories=[dict(category=n, route=route, field=field) for n, (_, route, field) in EVENTS.items() if route])
    db.execute("""CREATE TEMP TABLE archived AS
        SELECT control, hash(control) AS key, timezone('America/Sao_Paulo', seen_at) AS seen_at, timezone('America/Sao_Paulo', history_at) AS history_at, deadline
        FROM (SELECT control, unnest(arg_max(struct_pack(seen_at, history_at, deadline, gone), filename)) FROM sightings GROUP BY control)
        WHERE gone IS NULL""")
    db.execute("CREATE TEMP TABLE parts (key UBIGINT, part UBIGINT, happened TIMESTAMP, read_at TIMESTAMP)")
    for file in files:
        db.execute(PARTS, named | {"file": file})
    for control, after, deadline in db.execute(UNREAD).fetchall():
        queue(control, after, deadline)
    db.execute("DROP TABLE parts")
    db.execute("DROP TABLE archived")
