-- What one day of answers says, and what the archive already knew about the tenders it names.
-- Given: the variables answers_file and first_day; the tables index_before and open_before.

-- 'list' brings records of many tenders, 'own' is one record's address, 'linked' lists the records of one
-- tender, and a 'part' address belongs whole to the record named in it. The contracts of one price record are
-- left out: that list repeats 14 of the 44 fields, and the full contract already names its price record.
CREATE TABLE routes AS FROM (VALUES
    ('updates', 'purchase', 'list'), ('publications', 'purchase', 'list'), ('open_proposals', 'purchase', 'list'),
    ('contract_updates', 'contract', 'list'), ('contract_publications', 'contract', 'list'),
    ('price_record_updates', 'price_record', 'list'),
    ('procurement', 'purchase', 'own'), ('contract', 'contract', 'own'), ('price_record', 'price_record', 'own'),
    ('procurement_contracts', 'contract', 'linked'), ('price_records', 'price_record', 'linked'),
    ('items', 'item', 'part'), ('item_results', 'result', 'part'), ('contract_amendments', 'amendment', 'part'),
    ('procurement_documents', 'document', 'part'), ('price_record_documents', 'document', 'part'),
    ('contract_documents', 'document', 'part'), ('amendment_documents', 'document', 'part'),
    ('procurement_history', 'event', 'part'), ('price_record_history', 'event', 'part'),
    ('contract_history', 'event', 'part')) routes(route, kind, scope);

CREATE TABLE answers AS
WITH decoded AS (
    SELECT kind, scope, url, split_part(url, '?', 1) AS path, seen_at::TIMESTAMPTZ AS seen_at, status,
           body IS NOT NULL AS has_body,
           try_cast(CASE WHEN typeof(body) = 'BLOB' THEN try(decode(body::BLOB)) ELSE body::VARCHAR END AS JSON) AS body,
           regexp_extract(url, '/orgaos/([^/]+)/(compras|contratos/contratacao|contratos)/([0-9]{4})/([0-9]+)(?:/atas/([0-9]+))?',
                          ['cnpj', 'area', 'year', 'sequence', 'record']) AS address
    FROM read_parquet(getvariable('answers_file')) JOIN routes USING (route)
)
SELECT * EXCLUDE (address), CASE WHEN address.cnpj <> '' THEN
           address.cnpj || if(address.area = 'contratos', '-2-', '-1-') || lpad(address.sequence, 6, '0') || '/' || address.year
           || if(address.record <> '', '-' || lpad(address.record, 6, '0'), '') END AS owner,
       CASE WHEN status = 204 OR status = 404 AND scope = 'linked' AND starts_with(lower(body->>'message'), 'não há contrato') THEN 'empty'
            WHEN status = 200 AND (body IS NOT NULL OR NOT has_body) THEN 'read'
            WHEN status IN (404, 410) AND scope = 'own' THEN 'absent'
            ELSE 'failed' END AS outcome
FROM decoded;

CREATE TABLE objects AS
WITH listed AS (
    SELECT kind, scope, url, path, seen_at, owner,
           CASE WHEN json_type(body) = 'ARRAY' THEN body->'$[*]' WHEN json_type(body->'data') = 'ARRAY' THEN body->'$.data[*]'
                WHEN scope = 'own' THEN [body] ELSE [] END AS found
    FROM answers WHERE outcome = 'read'
), one AS (SELECT * EXCLUDE (found), unnest(found) AS object, generate_subscripts(found, 1) AS position FROM listed)
SELECT * EXCLUDE (object), json(object) AS data FROM one WHERE json_type(object) = 'OBJECT';

-- One row for each tender, contract or price record named today.
CREATE TABLE records AS
WITH named AS (
    SELECT *, coalesce(data->>'numeroControlePNCP', data->>'numeroControlePNCPAta',
                       owner || '-' || lpad(data->>'sequencialAta', 6, '0')) AS control
    FROM objects WHERE scope <> 'part'
)
SELECT kind, scope, control, url, seen_at, data::VARCHAR AS data,
       CASE WHEN kind <> 'purchase' THEN coalesce(data->>'numeroControlePNCPCompra', data->>'numeroControlePncpCompra', left(owner, 28)) END AS purchase,
       data->>'$.unidadeOrgao.ufSigla' AS uf,
       CASE WHEN scope = 'list' THEN md5_number_lower(data::VARCHAR) END AS digest,
       try_cast(data->>'dataPublicacaoPncp' AS TIMESTAMP) AS publication,
       try_cast(data->>'dataAberturaProposta' AS TIMESTAMP) AS opening,
       try_cast(data->>'dataEncerramentoProposta' AS TIMESTAMP) AS deadline,
       try_cast(data->>'modalidadeId' AS UTINYINT) AS mode, try_cast(data->>'situacaoCompraId' AS UTINYINT) AS status
FROM named QUALIFY row_number() OVER (PARTITION BY kind, control ORDER BY seen_at DESC, scope) = 1;

-- What the archive already knew. The newest month wins; a contract also needs its tender's row.
CREATE TABLE known AS
WITH wanted AS (SELECT control FROM records UNION SELECT purchase FROM records UNION SELECT owner FROM answers UNION SELECT left(owner, 28) FROM answers),
newest AS (SELECT i.* FROM index_before i SEMI JOIN wanted USING (control) QUALIFY row_number() OVER (PARTITION BY control ORDER BY month DESC) = 1)
SELECT * EXCLUDE (month) FROM newest;
INSERT INTO known SELECT * EXCLUDE (month) FROM index_before i
WHERE control IN (SELECT purchase FROM known) AND control NOT IN (SELECT control FROM known)
QUALIFY row_number() OVER (PARTITION BY control ORDER BY month DESC) = 1;

-- The collector reads a tender's own address only when the archive follows it.
CREATE TABLE tenders AS
SELECT control AS purchase, coalesce(k.uf, r.uf) AS uf, k.control IS NOT NULL AS known
FROM (FROM records WHERE kind = 'purchase') r FULL JOIN (FROM known WHERE purchase IS NULL) k USING (control)
WHERE k.control IS NOT NULL OR r.scope = 'own' OR r.deadline > greatest(getvariable('first_day')::TIMESTAMP, r.publication);

CREATE TABLE owners AS
SELECT DISTINCT owner, CASE WHEN owner[16] = '2' THEN coalesce(r.purchase, k.purchase) ELSE left(owner, 28) END AS purchase
FROM answers a LEFT JOIN records r ON r.control = owner LEFT JOIN known k ON k.control = owner WHERE owner IS NOT NULL;

CREATE TABLE today AS
SELECT kind, scope, coalesce(purchase, control) AS purchase, control AS entity, control AS owner, url, seen_at, data FROM records
UNION ALL
SELECT kind, scope, purchase, CASE kind
           WHEN 'item' THEN data->>'numeroItem'
           WHEN 'result' THEN (data->>'numeroItem') || '/' || (data->>'sequencialResultado')
           WHEN 'document' THEN regexp_extract(path, '/(orgaos/.*)$', 1) || '/' || (data->>'sequencialDocumento')
           WHEN 'amendment' THEN owner || '/' || (data->>'sequencialTermoContrato')
           ELSE position::VARCHAR END, owner, url, seen_at, data::VARCHAR
FROM objects JOIN owners USING (owner) WHERE scope = 'part'
UNION ALL  -- an address that answered with nothing still replaces what it brought before; a history always leaves this row
SELECT kind, scope, purchase, NULL, owner, url, seen_at, NULL FROM answers a JOIN owners USING (owner)
WHERE scope = 'part' AND outcome IN ('read', 'empty')
  AND (kind = 'event' OR NOT EXISTS (FROM objects o WHERE o.url = a.url AND o.seen_at = a.seen_at))
UNION ALL  -- a record whose own address no longer answers
SELECT kind, scope, purchase, owner, owner, url, seen_at, NULL FROM answers JOIN owners USING (owner) WHERE outcome = 'absent'
UNION ALL
SELECT 'gap', scope, purchase, url, owner, url, seen_at, json_object('status', status, 'tabela', kind)::VARCHAR
FROM answers JOIN owners USING (owner) WHERE outcome = 'failed';
DELETE FROM today WHERE purchase NOT IN (SELECT purchase FROM tenders);

-- The rows of those tenders that were open yesterday. A tender that opens again brings its rows from older days.
CREATE TABLE before AS SELECT * EXCLUDE (uf) FROM open_before SEMI JOIN today USING (purchase);
