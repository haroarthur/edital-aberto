CREATE TEMP TABLE incoming AS
WITH decoded AS (
    SELECT route, url, seen_at::TIMESTAMPTZ AS seen_at, status,
           try_cast(CASE WHEN typeof(body) = 'BLOB' THEN try(decode(body::BLOB)) ELSE body::VARCHAR END AS JSON) AS body,
           body IS NOT NULL AS has_body, split_part(url, '?', 1) AS path
    FROM read_parquet(?)
), classified AS (
    SELECT *, CASE
        WHEN route IN ('procurement', 'publications', 'updates', 'open_proposals')
            OR regexp_matches(path, '/contratacoes/(publicacao|atualizacao|proposta)$') THEN 'purchase'
        WHEN ends_with(path, '/historico') THEN 'event'
        WHEN ends_with(path, '/arquivos') THEN 'document'
        WHEN ends_with(path, '/resultados') THEN 'result'
        WHEN ends_with(path, '/itens') THEN 'item'
        WHEN ends_with(path, '/termos') THEN 'amendment'
        WHEN route IN ('contract', 'procurement_contracts', 'price_record_contracts')
            OR regexp_matches(path, '/contratos(/atualizacao|(/contratacao)?/[0-9]+/[0-9]+)?$') THEN 'contract'
        WHEN route IN ('price_record', 'price_records')
            OR regexp_matches(path, '/atas(/atualizacao|/vigencia|/[0-9]+)?$') THEN 'price_record'
    END AS kind,
    nullif(regexp_extract(path, '/orgaos/([^/]+)/(?:compras|contratos/contratacao)/([0-9]{4})/([0-9]+)(/|$)', 1), '')
       || '-1-' || lpad(regexp_extract(path, '/(?:compras|contratos/contratacao)/[0-9]{4}/([0-9]+)', 1), 6, '0')
       || '/' || regexp_extract(path, '/(?:compras|contratos/contratacao)/([0-9]{4})/', 1) AS path_purchase,
    nullif(regexp_extract(path, '/orgaos/([^/]+)/contratos/([0-9]{4})/([0-9]+)(/|$)', 1), '')
       || '-2-' || lpad(regexp_extract(path, '/contratos/[0-9]{4}/([0-9]+)', 1), 6, '0')
       || '/' || regexp_extract(path, '/contratos/([0-9]{4})/', 1) AS path_contract
    FROM decoded
), expanded AS (
    SELECT c.*, j.value AS payload
    FROM classified c, LATERAL json_each(CASE
        WHEN json_type(body) = 'ARRAY' THEN body
        WHEN json_type(body->'data') = 'ARRAY' THEN body->'data'
        WHEN json_type(body) = 'OBJECT' AND kind IN ('purchase','contract','price_record')
             AND NOT json_exists(body, '$.data') THEN json_array(body)
        ELSE '[]'::JSON END) j
    WHERE status = 200 AND kind IS NOT NULL AND json_type(j.value) = 'OBJECT'
), keyed AS (
    SELECT *, coalesce(payload->>'numeroControlePNCP', payload->>'numeroControlePncp', payload->>'numeroControlePNCPAta') AS control,
           coalesce(payload->>'numeroControlePNCPCompra', payload->>'numeroControlePncpCompra', path_purchase) AS linked,
           json(payload)::VARCHAR AS data
    FROM expanded
), links AS (
    SELECT entity AS control, purchase FROM current_rows WHERE kind = 'contract'
    UNION ALL SELECT control, linked FROM keyed WHERE kind = 'contract' AND linked IS NOT NULL
), link_map AS (
    SELECT control, min(purchase) AS purchase FROM links GROUP BY control HAVING count(DISTINCT purchase) = 1
), admitted AS (
    SELECT purchase FROM current_rows WHERE kind = 'purchase'
    UNION SELECT control FROM keyed WHERE kind = 'purchase' AND (
        route = 'procurement' OR try_cast(payload->>'dataEncerramentoProposta' AS TIMESTAMP) >
            greatest(?::DATE, try_cast(payload->>'dataPublicacaoPncp' AS TIMESTAMP))
            AND try_cast(payload->>'dataPublicacaoPncp' AS TIMESTAMP) IS NOT NULL)
), projected AS (

SELECT kind, CASE WHEN kind = 'purchase' THEN k.control ELSE coalesce(linked, l.purchase) END AS purchase,
       CASE kind
           WHEN 'purchase' THEN k.control
           WHEN 'contract' THEN k.control
           WHEN 'price_record' THEN coalesce(k.control, linked || '-' || lpad(payload->>'sequencialAta', 6, '0'))
           WHEN 'item' THEN payload->>'numeroItem'
           WHEN 'result' THEN (payload->>'numeroItem') || '/' || (payload->>'sequencialResultado')
           WHEN 'document' THEN regexp_extract(path, '/(orgaos/.*)$', 1) || '/' || (payload->>'sequencialDocumento')
           WHEN 'amendment' THEN path_contract || '/' || (payload->>'sequencialTermoContrato')
           WHEN 'event' THEN data
       END AS entity,
       url, seen_at, data
FROM keyed k LEFT JOIN link_map l ON l.control = k.path_contract
)
SELECT * FROM projected WHERE purchase IN (SELECT purchase FROM admitted)
UNION ALL
SELECT 'gap', coalesce(path_purchase, l.purchase), url, url, seen_at,
       CASE WHEN status = 404 AND contains(path, '/contratos/contratacao/')
            AND starts_with(lower(body->>'message'), 'não há contrato') THEN NULL
       WHEN status = 200 AND has_body AND body IS NULL THEN json_object('status', status, 'motivo', 'JSON inválido')::VARCHAR
       WHEN status IS NULL OR status NOT IN (200, 204) THEN json_object('status', status)::VARCHAR END
FROM classified c LEFT JOIN link_map l ON l.control = c.path_contract
WHERE kind IS NOT NULL
