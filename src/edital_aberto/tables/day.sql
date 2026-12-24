-- What the day changed: its rows, the new index rows and the new open tenders.
-- Given: the tables of answers.sql, with before complete, and the variables day and next_day.

CREATE VIEW both_days AS SELECT kind, purchase, entity, url, seen_at, data FROM before
UNION ALL SELECT kind, purchase, entity, url, seen_at, data FROM today WHERE kind <> 'event' OR data IS NULL;
CREATE TABLE state AS FROM current_rows('both_days');

-- A field the earlier row does not have also differs: NULL <> value is NULL, and a closed contract's earlier row is empty.
CREATE MACRO differ(old, new) AS len(list_filter(json_keys(new), lambda field: (old->field)::VARCHAR IS DISTINCT FROM (new->field)::VARCHAR)) > 0;

-- A row changed when its content is not what the archive had. Two list rows are compared by digest. An event is news
-- once, when its history is read whole. Of a closed tender the archive has no more at hand than the index says: a
-- record's previous value holds only those fields, and its history says which parts changed.
CREATE TABLE day_rows AS
WITH followed AS (SELECT DISTINCT purchase FROM before),
compared AS (
    SELECT t.*, CASE WHEN t.kind IN ('purchase', 'contract', 'price_record') AND k.control IS NOT NULL THEN coalesce(b.data,
               if(t.kind = 'purchase', json_object('dataEncerramentoProposta', strftime(k.deadline, '%Y-%m-%dT%H:%M:%S'),
                                                   'situacaoCompraId', k.status), '{}')::VARCHAR) ELSE b.data END AS previous,
           coalesce(k.gone_by IN ('history', 'address'), false) AS absent,
           CASE WHEN t.kind = 'gap' OR t.kind = 'event' AND t.data IS NULL THEN false
                WHEN t.kind = 'event' THEN coalesce(try_cast(t.data->>'logManutencaoDataInclusao' AS TIMESTAMP)
                    <= h.history_at AT TIME ZONE 'America/Sao_Paulo', false)
                WHEN t.scope <> 'part' AND t.data IS NULL THEN NOT absent OR r.control IS NOT NULL
                WHEN t.scope <> 'part' THEN k.control IS NULL OR absent
                    OR if(r.digest IS NULL, differ(previous, t.data), r.digest IS DISTINCT FROM k.digest)
                ELSE (NOT n.known OR f.purchase IS NOT NULL) AND t.entity IS NOT NULL AND t.data IS DISTINCT FROM b.data END AS changed
    FROM today t JOIN tenders n USING (purchase) LEFT JOIN known k ON k.control = t.owner LEFT JOIN followed f USING (purchase)
    LEFT JOIN records r ON r.control = t.owner LEFT JOIN histories h ON h.owner = t.owner
    LEFT JOIN before b ON b.kind = t.kind AND b.purchase = t.purchase AND b.entity = t.entity
)
SELECT kind, purchase, entity, url, seen_at, data, if(changed, previous, NULL) AS previous, changed
FROM compared WHERE changed OR scope <> 'list'
UNION ALL  -- a part that left the address where it was
SELECT b.kind, b.purchase, b.entity, b.url, r.seen_at, NULL, b.data, true
FROM before b JOIN (SELECT split_part(url, '?', 1) AS path, max(seen_at) AS seen_at FROM today WHERE kind <> 'gap' GROUP BY path) r
    ON r.path = split_part(b.url, '?', 1)
WHERE b.kind NOT IN ('purchase', 'contract', 'price_record', 'gap')
  AND NOT EXISTS (FROM state s WHERE s.kind = b.kind AND s.purchase = b.purchase AND s.entity = b.entity);

-- The newest facts of each record the day touched; what the day did not say is carried forward.
CREATE TABLE index_rows AS
WITH absences AS (SELECT owner, max(seen_at) AS at FROM answers WHERE outcome = 'absent' GROUP BY owner),
touched AS (
    SELECT purchase AS control, NULL AS parent FROM today UNION SELECT owner, purchase FROM today WHERE owner <> purchase
    UNION SELECT control, purchase FROM records WHERE purchase IN (SELECT purchase FROM tenders)
), settled AS (
    SELECT t.*, d.at AS deleted_at, a.at AS absent_at,
           CASE WHEN d.owner IS NOT NULL THEN 'history'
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
