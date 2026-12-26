-- What the day changed: its reconciled state, its diff rows and its updated index rows.
-- Given: the tables of answers.sql, with `before` loaded from lake entity tables, and the variables day and next_day.

CREATE VIEW both_days AS SELECT kind, purchase, entity, url, seen_at, data FROM before
UNION ALL SELECT kind, purchase, entity, url, seen_at, data FROM today WHERE kind <> 'event' OR data IS NULL;
CREATE TABLE state AS
WITH raw_state AS (FROM current_rows('both_days')),
tender_part AS (
    SELECT s.purchase,
           coalesce(r.deadline::DATE, k.deadline::DATE, min(timezone('UTC', s.seen_at)::DATE)) AS part_date
    FROM raw_state s
    LEFT JOIN known k ON k.control = s.purchase
    LEFT JOIN records r ON r.control = s.purchase
    GROUP BY s.purchase, r.deadline, k.deadline
)
SELECT s.kind, s.purchase, s.entity, s.url, s.seen_at, tp.part_date, s.data
FROM raw_state s JOIN tender_part tp USING (purchase);

-- A short final page (also an empty page after an exact multiple) proves which items were read together.
CREATE TEMP TABLE purchase_item_facts AS
WITH reads AS (
    SELECT owner, found, seen_at, outcome,
           coalesce(try_cast(regexp_extract(url, '[?&]pagina=([0-9]+)', 1) AS INTEGER), 1) AS page,
           coalesce(try_cast(regexp_extract(url, '[?&]tamanhoPagina=([0-9]+)', 1) AS INTEGER), 2147483647) AS size
    FROM answers WHERE kind = 'item'
    QUALIFY row_number() OVER (PARTITION BY owner, page ORDER BY seen_at DESC, answer DESC) = 1
), complete AS (
    SELECT r.owner AS purchase, sum(coalesce(r.found, 0)) AS items
    FROM reads r JOIN (FROM reads WHERE page = 1) start USING (owner)
    WHERE r.seen_at >= start.seen_at GROUP BY r.owner
    HAVING min(r.page) = 1 AND count(*) = max(r.page)
        AND bool_and(r.outcome IN ('read', 'empty')) AND count_if(coalesce(r.found, 0) < r.size) = 1
        AND max(r.page) FILTER (coalesce(r.found, 0) < r.size) = max(r.page)
), flags AS (
    -- A list read whole keeps its row even with no items: only a purchase without one keeps what was deduced before.
    SELECT c.purchase, coalesce(count(s.entity) = any_value(c.items) AND count(DISTINCT s.entity) = count(s.entity), false) AS all_items,
           bool_or(CASE WHEN json_type(s.data, '$.temResultado') = 'BOOLEAN' THEN (s.data->'temResultado')::BOOLEAN END) AS result,
           count_if(json_type(s.data, '$.temResultado') = 'BOOLEAN') AS known_results,
           bool_or(CASE WHEN json_type(s.data, '$.orcamentoSigiloso') = 'BOOLEAN' THEN (s.data->'orcamentoSigiloso')::BOOLEAN END) AS secret,
           bool_and(CASE WHEN json_type(s.data, '$.orcamentoSigiloso') = 'BOOLEAN' THEN (s.data->'orcamentoSigiloso')::BOOLEAN END) AS all_secret,
           count_if(json_type(s.data, '$.orcamentoSigiloso') = 'BOOLEAN') AS known_budgets,
           count(*) AS n
    FROM complete c LEFT JOIN state s ON s.purchase = c.purchase AND s.kind = 'item' GROUP BY c.purchase
), facts AS (
    SELECT purchase, if(all_items AND known_results = n, result, NULL) AS result,
           CASE WHEN all_items AND known_budgets = n THEN CASE WHEN NOT secret THEN 1 WHEN all_secret THEN 3 ELSE 2 END END AS budget
    FROM flags
)
SELECT purchase, result, budget, CASE budget WHEN 1 THEN 'Compra sem sigilo' WHEN 2 THEN 'Compra parcialmente sigilosa'
       WHEN 3 THEN 'Compra totalmente sigilosa' END AS budget_description FROM facts;

-- A key only the own address has is not a change: NULL <> value is NULL.
CREATE MACRO differ(old, new) AS len(list_filter(json_keys(new), lambda field: (old->field)::VARCHAR <> (new->field)::VARCHAR)) > 0;

-- A row changed when its content is not what the archive had. Two list rows are compared by digest. An event is news
-- once, when its history is read whole.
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
                    OR if(r.digest IS NULL, b.data IS NULL OR differ(previous, t.data), r.digest IS DISTINCT FROM k.digest)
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
part_checks AS (SELECT purchase AS control, max(seen_at) AS at FROM today WHERE kind NOT IN ('gap', 'event') GROUP BY purchase),
tender_facts AS (
    SELECT purchase AS control,
           list_sort(list_distinct(list(strftime(part_date, '%Y-%m')))) AS months,
           bool_or(kind = 'item') AS has_item,
           bool_or(kind = 'result') AS has_result,
           bool_or(kind = 'gap' AND data IS NOT NULL) AS has_gap
    FROM state GROUP BY purchase
),
event_months AS (
    SELECT purchase AS control,
           list_distinct(list(strftime(timezone('UTC', seen_at), '%Y-%m'))) AS months
    FROM today WHERE kind = 'event' GROUP BY purchase
),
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
            list_append(coalesce(k.days, []), getvariable('day')), k.days) END AS days,
       greatest(k.checked_at, k.seen_at, r.seen_at, absent_at, p.at) AS checked_at,
       CASE WHEN t.parent IS NULL THEN coalesce(tf.months, k.months) END AS months,
       CASE WHEN t.parent IS NULL THEN list_sort(list_distinct(list_concat(
            coalesce(k.event_months, []::VARCHAR[]), coalesce(em.months, []::VARCHAR[])))) END AS event_months,
       CASE WHEN t.parent IS NULL THEN coalesce(tf.has_item, k.has_item, false) END AS has_item,
       CASE WHEN t.parent IS NULL THEN coalesce(tf.has_result, k.has_result, false) END AS has_result,
       CASE WHEN t.parent IS NULL THEN coalesce(tf.has_gap, k.has_gap, false) END AS has_gap
FROM settled t JOIN tenders n ON n.purchase = coalesce(t.parent, t.control)
LEFT JOIN known k USING (control) LEFT JOIN records r USING (control) LEFT JOIN histories h ON h.owner = t.control
LEFT JOIN part_checks p ON p.control = t.control AND t.parent IS NULL
LEFT JOIN tender_facts tf ON tf.control = t.control AND t.parent IS NULL
LEFT JOIN event_months em ON em.control = t.control AND t.parent IS NULL;
