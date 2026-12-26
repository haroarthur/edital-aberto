-- What one day of answers says, and what the archive already knew about the tenders it names.
-- Given: the variables answers_file and first_day; the macro names_a_file; the attached DuckLake database `lake` (with
-- `lake.records` and entity tables).

-- 'list' brings records of many tenders, 'own' is one record's address, 'linked' lists the records of one
-- tender, and a 'part' address belongs whole to the record named in it. The contracts of one price record are
-- left out: that list repeats 14 of the 44 fields, and the full contract already names its price record.
-- A 'paged' answer brings its records in data; any other part is a plain list.
CREATE TABLE routes AS SELECT *, scope IN ('list', 'linked') OR kind IN ('commitment', 'price_record_party') AS paged FROM (VALUES
    ('updates', 'purchase', 'list'), ('publications', 'purchase', 'list'), ('open_proposals', 'purchase', 'list'),
    ('contract_updates', 'contract', 'list'), ('contract_publications', 'contract', 'list'),
    ('price_record_updates', 'price_record', 'list'),
    ('procurement', 'purchase', 'own'), ('contract', 'contract', 'own'), ('price_record', 'price_record', 'own'),
    ('procurement_contracts', 'contract', 'linked'), ('price_records', 'price_record', 'linked'),
    ('items', 'item', 'part'), ('item_results', 'result', 'part'), ('contract_amendments', 'amendment', 'part'),
    ('contract_commitments', 'commitment', 'part'), ('contract_invoices', 'invoice', 'part'),
    ('price_record_parties', 'price_record_party', 'part'),
    ('procurement_documents', 'document', 'part'), ('price_record_documents', 'document', 'part'),
    ('contract_documents', 'document', 'part'), ('amendment_documents', 'document', 'part'),
    ('procurement_history', 'event', 'part'), ('price_record_history', 'event', 'part'),
    ('contract_history', 'event', 'part')) routes(route, kind, scope);

-- Whole bodies stay in this table alone. A day's largest answers bring up to 500 records each, and a step that
-- both reads a body and lists its records holds several copies of thousands of them in memory at once.
CREATE TABLE bodies AS
SELECT kind, scope, paged, url, seen_at::TIMESTAMPTZ AS seen_at, status, body IS NULL AS bare,
       CASE WHEN encode(decode(body || ''::BLOB, 'replace')) = body THEN decode(body) END AS body
FROM read_parquet(getvariable('answers_file')) JOIN routes USING (route);

-- An answer in another shape than its address gives is a failure, never proof that the rows are gone. A list page
-- without a body only had no news. PNCP's 404, 410 and 422 are final: the collector does not ask again.
CREATE TABLE answers AS
WITH shaped AS (
    SELECT rowid AS answer, *, split_part(url, '?', 1) AS path,
           CASE WHEN json_valid(body) THEN CASE WHEN paged THEN json_type(body, '$.data[*]') WHEN scope = 'part' THEN json_type(body, '$[*]')
                                                ELSE [json_type(body)] END END AS types,
           regexp_extract(url, '/orgaos/([^/]+)/(compras|contratos/contratacao|contratos)/([0-9]+)/([0-9]+)(?:/atas/([0-9]+))?',
                          ['cnpj', 'area', 'year', 'sequence', 'record']) AS address
    FROM bodies
)
SELECT answer, kind, scope, url, path, seen_at, status, len(types) AS found,
       CASE WHEN kind = 'commitment' AND types IS NOT NULL THEN try_cast(body->>'$.paginasRestantes' AS INTEGER) END AS remaining,
       CASE WHEN address.cnpj <> '' THEN
           address.cnpj || if(address.area = 'contratos', '-2-', '-1-') || lpad(address.sequence, 6, '0') || '/' || address.year
           || if(address.record <> '', '-' || lpad(address.record, 6, '0'), '') END AS owner,
       CASE WHEN status = 200 AND CASE WHEN types IS NULL THEN bare AND scope = 'list'
                                       WHEN types = [] THEN coalesce(json_type(body, if(paged, '$.data', '$')) = 'ARRAY', false)
                                       WHEN kind = 'document' THEN len(list_filter(json_extract(body, '$[*]'),
                                                                                   lambda file: NOT names_a_file(file))) = 0
                                       ELSE len(list_filter(types, lambda type: type <> 'OBJECT')) = 0 END THEN 'read'
            WHEN status = 204 AND scope <> 'own' OR status IN (404, 410, 422) AND scope = 'part' AND kind <> 'event'
                OR scope = 'linked' AND starts_with(lower(
                    CASE WHEN status = 404 AND types IS NOT NULL THEN body->>'$.message' END), 'não há contrato') THEN 'empty'
            WHEN status IN (404, 410, 422) AND scope = 'own' THEN 'absent'
            ELSE 'failed' END AS outcome
FROM shaped;
-- The commitments of a contract count once their last page is read: until then, the earlier ones stay.
UPDATE answers SET outcome = 'failed' WHERE kind = 'commitment' AND outcome = 'read' AND seen_at > coalesce(
    (SELECT max(l.seen_at) FROM answers l WHERE l.path = answers.path AND l.outcome = 'read' AND l.remaining = 0), '-infinity');

-- Publish the parties as one snapshot only when all their pages agree on a complete reading.
UPDATE answers a SET outcome = CASE WHEN p.finished IS NULL THEN 'failed' ELSE a.outcome END,
                     seen_at = coalesce(p.finished, a.seen_at)
FROM (
    WITH pages AS (
        SELECT a.answer, a.path, a.seen_at, a.outcome, a.found, a.status,
               try_cast(regexp_extract(a.url, '[?&]pagina=([0-9]+)', 1) AS INTEGER) AS page,
               try_cast(regexp_extract(a.url, '[?&]tamanhoPagina=([0-9]+)', 1) AS INTEGER) AS size,
               CASE WHEN a.outcome = 'read' THEN try_cast(b.body->>'numeroPagina' AS INTEGER) END AS reported,
               CASE WHEN a.outcome = 'read' THEN try_cast(b.body->>'totalRegistros' AS INTEGER) END AS total,
               CASE WHEN a.outcome = 'read' THEN try_cast(b.body->>'totalPaginas' AS INTEGER) END AS pages,
               CASE WHEN a.outcome = 'read' THEN try_cast(b.body->>'paginasRestantes' AS INTEGER) END AS remaining
        FROM answers a JOIN bodies b ON b.rowid = a.answer WHERE a.kind = 'price_record_party'
    ), batches AS (
        SELECT *, count(*) FILTER (page = 1) OVER (PARTITION BY path ORDER BY seen_at, answer) AS batch
        FROM pages
    ), complete AS (
        SELECT path, batch, max(seen_at) AS finished
        FROM batches WHERE outcome <> 'failed' GROUP BY path, batch
        HAVING batch > 0 AND (
            count(*) = 1 AND min(page) = 1 AND bool_and(outcome = 'empty')
            OR count(*) = count(total) AND min(total) = max(total) AND count(*) = greatest(1, max(pages))
               AND min(page) = 1 AND count(DISTINCT page) = count(*)
               AND count(*) FILTER (WHERE size > 0 AND total >= 0 AND reported = page
                   AND pages = ceil(total / size) AND remaining = greatest(0, pages - page)
                   AND found = greatest(0, least(size, total - (page - 1) * size))) = count(*)
        )
    )
    SELECT b.answer, c.finished FROM batches b LEFT JOIN complete c USING (path, batch) WHERE b.outcome <> 'failed'
) p WHERE a.answer = p.answer;

CREATE TABLE objects AS
WITH listed AS (
    SELECT a.kind, a.scope, a.url, path, a.seen_at, owner,
           CASE WHEN paged THEN body->'$.data[*]' WHEN a.scope = 'part' THEN body->'$[*]' ELSE [json(body)] END AS found
    FROM bodies b JOIN answers a ON a.answer = b.rowid WHERE outcome = 'read'
)
SELECT * EXCLUDE (found), unnest(found) AS data, generate_subscripts(found, 1) AS position FROM listed;
DROP TABLE bodies;

-- The control number of a price record is its tender's followed by its own sequence.
CREATE MACRO tender_of(control) AS regexp_extract(control, '^[^/]+/[0-9]+');

-- One row for each tender, contract or price record named today. A list row without a readable control number names
-- none: the collector declares it.
CREATE TABLE records AS
WITH named AS (
    SELECT *, coalesce(data->>'numeroControlePNCP', data->>'numeroControlePNCPAta',
                       owner || '-' || lpad(data->>'sequencialAta', 6, '0')) AS control
    FROM objects WHERE scope <> 'part'
)
SELECT kind, scope, control, url, seen_at, data::VARCHAR AS data,
       CASE WHEN kind <> 'purchase' THEN coalesce(data->>'numeroControlePNCPCompra', data->>'numeroControlePncpCompra', tender_of(owner)) END AS purchase,
       data->>'$.unidadeOrgao.ufSigla' AS uf,
       arg_max(CASE WHEN scope = 'list' THEN md5_number_lower(data::VARCHAR) END, seen_at) OVER (PARTITION BY kind, control) AS digest,
       try_cast(data->>'dataPublicacaoPncp' AS TIMESTAMP) AS publication,
       try_cast(data->>'dataAberturaProposta' AS TIMESTAMP) AS opening,
       try_cast(data->>'dataEncerramentoProposta' AS TIMESTAMP) AS deadline,
       try_cast(data->>'modalidadeId' AS UTINYINT) AS mode, try_cast(data->>'situacaoCompraId' AS UTINYINT) AS status
FROM named WHERE regexp_full_match(control, '[A-Z0-9]{12}[0-9]{2}-[12]-[0-9]{6}/[0-9]+(-[0-9]{6})?')
QUALIFY row_number() OVER (PARTITION BY kind, control ORDER BY seen_at DESC, scope) = 1;

-- What the archive already knew from lake.records; a contract also needs its tender's row.
CREATE TABLE known AS
WITH wanted AS (SELECT control FROM records UNION SELECT purchase FROM records UNION SELECT owner FROM answers UNION SELECT tender_of(owner) FROM answers)
SELECT i.* FROM lake.records i SEMI JOIN wanted USING (control);
INSERT INTO known
SELECT i.* FROM lake.records i
WHERE i.control IN (SELECT purchase FROM known) AND i.control NOT IN (SELECT control FROM known);

-- The collector reads a tender's own address only when the archive follows it.
CREATE TABLE tenders AS
SELECT control AS purchase, coalesce(k.uf, r.uf) AS uf, k.control IS NOT NULL AS known
FROM (FROM records WHERE kind = 'purchase') r FULL JOIN (FROM known WHERE purchase IS NULL) k USING (control)
WHERE k.control IS NOT NULL OR r.scope = 'own' OR r.deadline > greatest(getvariable('first_day')::TIMESTAMP, r.publication);

-- Histories read whole: from the first page to one that is not full, and only as new as the first.
CREATE TABLE histories AS
SELECT owner, max(began) AS history_at FROM (
    SELECT owner, coalesce(found, 0) < coalesce(try_cast(regexp_extract(url, '[?&]tamanhoPagina=([0-9]+)', 1) AS INTEGER), 2147483647) AS ends,
           max(CASE WHEN coalesce(try_cast(regexp_extract(url, '[?&]pagina=([0-9]+)', 1) AS INTEGER), 1) = 1 THEN seen_at END)
               OVER (PARTITION BY owner ORDER BY seen_at) AS began
    FROM answers WHERE kind = 'event' AND outcome IN ('read', 'empty')) WHERE ends AND began IS NOT NULL GROUP BY owner;

-- The records whose own last event is their deletion: category 1 is the tender, 2 the price record, 3 the contract; type 2 deletes.
CREATE TABLE deletions AS
WITH own AS (
    SELECT owner, url, seen_at, {'at': data->>'logManutencaoDataInclusao', 'type': data->>'tipoLogManutencao'} AS event
    FROM objects SEMI JOIN histories USING (owner) WHERE kind = 'event'
      AND (data->>'categoriaLogManutencao') = CASE WHEN tender_of(owner) <> owner THEN '2' WHEN owner[16] = '2' THEN '3' ELSE '1' END
)
SELECT owner, max(event).at::TIMESTAMP AT TIME ZONE 'America/Sao_Paulo' AS at, max(seen_at) AS seen_at, arg_max(url, seen_at) AS url
FROM own GROUP BY owner HAVING max(event).type = '2';

CREATE TABLE owners AS
SELECT DISTINCT owner, CASE WHEN owner[16] = '2' THEN coalesce(r.purchase, k.purchase) ELSE tender_of(owner) END AS purchase
FROM answers a LEFT JOIN records r ON r.control = owner LEFT JOIN known k ON k.control = owner WHERE owner IS NOT NULL;

CREATE TABLE today AS
SELECT kind, scope, coalesce(purchase, control) AS purchase, control AS entity, control AS owner, url, seen_at, data FROM records
UNION ALL
SELECT kind, scope, purchase, CASE kind
           WHEN 'item' THEN data->>'numeroItem'
           WHEN 'result' THEN (data->>'numeroItem') || '/' || (data->>'sequencialResultado')
           WHEN 'document' THEN regexp_extract(path, '/(orgaos/.*)$', 1) || '/' || (data->>'sequencialDocumento')
           WHEN 'amendment' THEN owner || '/' || (data->>'sequencialTermoContrato')
           WHEN 'commitment' THEN owner || '/' || (data->>'sequencialEmpenho')
           WHEN 'invoice' THEN owner || '/' || (data->>'sequencialInstrumentoCobranca')
           WHEN 'price_record_party' THEN owner || '/' || ((regexp_extract(url, '[?&]pagina=([0-9]+)', 1)::INTEGER - 1)
                                             * regexp_extract(url, '[?&]tamanhoPagina=([0-9]+)', 1)::INTEGER + position)
           ELSE position::VARCHAR END, owner, url, seen_at, data::VARCHAR
FROM objects JOIN owners USING (owner) WHERE scope = 'part'
UNION ALL  -- an address that answered with nothing still replaces what it brought before; a history always leaves this row
SELECT kind, scope, purchase, NULL, owner, url, seen_at, NULL FROM answers a JOIN owners USING (owner)
WHERE scope = 'part' AND outcome IN ('read', 'empty')
  AND (kind = 'event' OR NOT EXISTS (FROM objects o WHERE o.url = a.url AND o.seen_at = a.seen_at))
UNION ALL  -- a record that left PNCP: its history ends in its deletion, or its address stopped answering after any list showed it
SELECT CASE WHEN tender_of(owner) <> owner THEN 'price_record' WHEN owner[16] = '2' THEN 'contract' ELSE 'purchase' END, 'own', o.purchase,
       owner, owner, d.url, greatest(d.seen_at, r.seen_at), NULL
FROM deletions d JOIN owners o USING (owner) LEFT JOIN records r ON r.control = owner
UNION ALL
SELECT a.kind, a.scope, o.purchase, owner, owner, a.url, a.seen_at, NULL
FROM answers a JOIN owners o USING (owner) ANTI JOIN deletions USING (owner) LEFT JOIN records r ON r.control = owner
WHERE outcome = 'absent' AND a.seen_at > coalesce(r.seen_at, '-infinity')
UNION ALL  -- a failed address is a gap until it answers. The rows above say when a part did, and a row without data says it of the others.
SELECT 'gap', scope, purchase, url, owner, url, seen_at,
       CASE WHEN outcome = 'failed' THEN json_object('status', status, 'tabela', kind)::VARCHAR END
FROM answers JOIN owners USING (owner) WHERE outcome = 'failed' OR scope IN ('own', 'linked');
DELETE FROM today WHERE purchase NOT IN (SELECT purchase FROM tenders);
-- Every reading of a history repeats its old events, so an event stays once, and only until the archive has counted it.
DELETE FROM today WHERE rowid IN (
    SELECT t.rowid FROM today t LEFT JOIN known k ON k.control = t.owner WHERE t.kind = 'event' AND t.data IS NOT NULL
    QUALIFY row_number() OVER (PARTITION BY t.owner, t.data ORDER BY t.seen_at, t.entity) > 1
         OR try_cast(t.data->>'logManutencaoDataInclusao' AS TIMESTAMP) <= k.history_at AT TIME ZONE 'America/Sao_Paulo');
