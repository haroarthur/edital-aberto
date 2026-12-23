-- What the day changed: its rows, the new index rows and the new open tenders.
-- Given: the tables of answers.sql, with before complete, and the variables day and next_day.

CREATE VIEW both_days AS SELECT kind, purchase, entity, url, seen_at, data FROM before
UNION ALL SELECT kind, purchase, entity, url, seen_at, data FROM today WHERE kind <> 'event' OR data IS NULL;
CREATE TABLE state AS FROM current_rows('both_days');

-- A row changed when its content is not what the archive had. A list record is compared by digest, because its
-- own address answers in another shape. Each history repeats the old events. A closed tender's earlier items
-- and documents are not at hand: its history says which of them changed.
CREATE TABLE day_rows AS
WITH followed AS (SELECT DISTINCT purchase FROM before),
compared AS (
    SELECT t.*, coalesce(b.data, CASE WHEN t.kind = 'purchase' AND k.control IS NOT NULL THEN json_object(
               'dataEncerramentoProposta', strftime(k.deadline, '%Y-%m-%dT%H:%M:%S'), 'situacaoCompraId', k.status)::VARCHAR END) AS previous,
           CASE WHEN t.kind = 'gap' OR t.kind = 'event' AND t.data IS NULL THEN false
                WHEN t.kind = 'event' THEN k.history_at IS NULL
                    OR try_cast(t.data->>'logManutencaoDataInclusao' AS TIMESTAMP) > k.history_at AT TIME ZONE 'America/Sao_Paulo'
                WHEN t.scope <> 'part' THEN k.gone IS NOT NULL OR t.data IS NULL OR coalesce(r.digest <> k.digest, true)
                WHEN NOT n.known OR f.purchase IS NOT NULL THEN t.data IS DISTINCT FROM b.data AND t.entity IS NOT NULL
                ELSE t.kind IN ('result', 'amendment', 'commitment') END AS changed
    FROM today t JOIN tenders n USING (purchase) LEFT JOIN known k ON k.control = t.owner LEFT JOIN followed f USING (purchase)
    LEFT JOIN records r ON r.control = t.owner
    LEFT JOIN before b ON b.kind = t.kind AND b.purchase = t.purchase AND b.entity = t.entity
)
SELECT kind, purchase, entity, url, seen_at, data, if(changed, previous, NULL) AS previous, changed
FROM compared WHERE changed OR scope = 'part' AND (kind <> 'event' OR data IS NULL)
UNION ALL  -- a part that left the address where it was
SELECT b.kind, b.purchase, b.entity, b.url, r.seen_at, NULL, b.data, true
FROM before b JOIN (SELECT split_part(url, '?', 1) AS path, max(seen_at) AS seen_at FROM today WHERE kind <> 'gap' GROUP BY path) r
    ON r.path = split_part(b.url, '?', 1)
WHERE b.kind NOT IN ('purchase', 'contract', 'price_record', 'gap')
  AND NOT EXISTS (FROM state s WHERE s.kind = b.kind AND s.purchase = b.purchase AND s.entity = b.entity);

-- The newest facts of each record the day touched; what the day did not say is carried forward.
CREATE TABLE index_rows AS
WITH histories AS (  -- read whole: from the first page to one that is not full, and only as new as the first
    SELECT owner, max(began) AS history_at FROM (
        SELECT owner, coalesce(len(found), 0) < coalesce(try_cast(regexp_extract(url, '[?&]tamanhoPagina=([0-9]+)', 1) AS INTEGER), 2147483647) AS ends,
               max(CASE WHEN coalesce(try_cast(regexp_extract(url, '[?&]pagina=([0-9]+)', 1) AS INTEGER), 1) = 1 THEN seen_at END)
                   OVER (PARTITION BY owner ORDER BY seen_at) AS began
        FROM answers WHERE kind = 'event' AND outcome IN ('read', 'empty')) WHERE ends GROUP BY owner
), deletions AS (  -- the record's own last event: category 1 is the tender, 2 the price record, 3 the contract; type 2 deletes
    SELECT owner, max_by((data->>'tipoLogManutencao') = '2', data->>'logManutencaoDataInclusao') AS deleted,
           max(data->>'logManutencaoDataInclusao')::TIMESTAMP AT TIME ZONE 'America/Sao_Paulo' AS at
    FROM objects WHERE kind = 'event' AND owner IN (SELECT owner FROM histories WHERE history_at IS NOT NULL)
      AND (data->>'categoriaLogManutencao') = CASE WHEN length(owner) > 28 THEN '2' WHEN owner[16] = '2' THEN '3' ELSE '1' END
    GROUP BY owner
), absences AS (SELECT owner, max(seen_at) AS at FROM answers WHERE outcome = 'absent' GROUP BY owner),
touched AS (
    SELECT purchase AS control, NULL AS parent FROM today UNION SELECT owner, purchase FROM today WHERE owner <> purchase
    UNION SELECT control, purchase FROM records WHERE purchase IN (SELECT purchase FROM tenders)
), settled AS (
    SELECT t.*, d.at AS deleted_at, a.at AS absent_at,
           CASE WHEN d.deleted THEN 'history'
                WHEN a.at > coalesce(r.seen_at, '-infinity') THEN if(k.gone_by = 'history', 'history', 'address')
                WHEN r.digest IS NOT NULL THEN NULL
                WHEN r.scope = 'own' AND k.digest IS NOT NULL THEN 'list'
                WHEN r.control IS NULL THEN k.gone_by END AS reason
    FROM touched t LEFT JOIN known k USING (control) LEFT JOIN records r USING (control)
    LEFT JOIN deletions d ON d.owner = t.control LEFT JOIN absences a ON a.owner = t.control
)
SELECT t.control, t.parent AS purchase, n.uf, greatest(k.seen_at, r.seen_at, absent_at) AS seen_at,
       coalesce(r.digest, k.digest) AS digest, coalesce(r.publication, k.publication) AS publication,
       coalesce(r.opening, k.opening) AS opening, coalesce(r.deadline, k.deadline) AS deadline,
       coalesce(r.mode, k.mode) AS mode, coalesce(r.status, k.status) AS status,
       if(reason = k.gone_by, k.gone, CASE reason WHEN 'history' THEN deleted_at WHEN 'address' THEN absent_at WHEN 'list' THEN r.seen_at END) AS gone,
       reason AS gone_by, greatest(k.history_at, h.history_at) AS history_at,
       CASE WHEN t.parent IS NULL THEN if(t.control IN (SELECT purchase FROM day_rows),
            list_append(coalesce(k.days, []), getvariable('day')), k.days) END AS days
FROM settled t JOIN tenders n ON n.purchase = coalesce(t.parent, t.control)
LEFT JOIN known k USING (control) LEFT JOIN records r USING (control) LEFT JOIN histories h ON h.owner = t.control;

-- Histories stay in the daily rows: no question about open tenders reads them, and they would weigh on each download.
CREATE TABLE open_rows AS
WITH rows AS (
    SELECT * FROM open_before ANTI JOIN today USING (purchase)
    UNION ALL SELECT s.*, uf FROM state s JOIN tenders USING (purchase)
    ANTI JOIN (FROM index_rows WHERE gone_by IN ('history', 'address')) g ON g.control = s.purchase
)
SELECT r.* FROM rows r SEMI JOIN (
    SELECT purchase FROM rows WHERE kind = 'purchase' AND (data->>'situacaoCompraId') = '1'
      AND try_cast(data->>'dataEncerramentoProposta' AS TIMESTAMP) > getvariable('next_day')) USING (purchase);
