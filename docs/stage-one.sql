-- Boquim: valor publicado exato e soma aproximada só dos resultados presentes.
SELECT p.numeroControlePNCP, p.valorTotalHomologado AS publicado_brl,
       COUNT(r.revision_id) AS resultados, SUM(r.valorTotalHomologado) AS observado_brl_aproximado
FROM current_procurement p
LEFT JOIN current_item_result r ON r.procurement_control=p.procurement_control
WHERE p.procurement_control='11270608000152-1-000007/2026'
GROUP BY p.revision_id;
SELECT numeroItem, sequencialResultado, valorTotalHomologado, raw_response_id, json_path
FROM current_item_result
WHERE procurement_control='11270608000152-1-000007/2026'
ORDER BY numeroItem, sequencialResultado;

-- Pedrinhas: valores publicados exatos e soma aproximada dos acréscimos.
SELECT c.numeroControlePNCP, c.valorInicial, c.valorGlobal,
       COUNT(t.revision_id) AS termos, SUM(t.valorAcrescido) AS acrescimo_brl_aproximado
FROM current_contract c LEFT JOIN current_contract_amendment t ON t.parent_id=c.entity_id
WHERE c.procurement_control='13098736000196-1-000136/2025'
GROUP BY c.revision_id;
SELECT c.numeroControlePNCP, t.sequencialTermoContrato, t.numeroTermoContrato,
       t.tipoTermoContratoNome, t.valorAcrescido, t.raw_response_id, t.json_path
FROM current_contract_amendment t JOIN current_contract c ON c.entity_id=t.parent_id
WHERE c.procurement_control='13098736000196-1-000136/2025'
ORDER BY c.numeroControlePNCP,t.sequencialTermoContrato;

-- Cumbe: a retificação informa alvo e motivo, não o valor anterior ou posterior.
SELECT tipoLogManutencaoNome, categoriaLogManutencaoNome, logManutencaoDataInclusao,
       justificativa, raw_response_id, json_path
FROM current_event
WHERE procurement_control='13112289000182-1-000010/2026' AND tipoLogManutencaoNome='Retificação'
ORDER BY logManutencaoDataInclusao,raw_response_id,json_path;

-- Os cinco inventários: mantenha o histórico e mostre controles sem observação no último lote.
WITH controls(procurement_control) AS (VALUES
    ('11270608000152-1-000007/2026'), ('13098736000196-1-000136/2025'), ('13112289000182-1-000010/2026'),
    ('13118245000160-1-000029/2026'), ('13128814000158-1-000144/2026')),
observed AS (
    SELECT s.procurement_control, s.state, r.status, r.id AS resposta, r.batch_id AS lote
    FROM controls c JOIN response_state s ON s.procurement_control=c.procurement_control
    JOIN raw_response r ON r.id=s.raw_response_id
    WHERE s.endpoint='procurement_documents'
), latest AS (
    SELECT MAX(id) AS lote FROM observation_batch
), coverage AS (
    SELECT * FROM observed
    UNION ALL
    SELECT c.procurement_control, 'unrecorded', NULL, NULL, l.lote
    FROM controls c CROSS JOIN latest l
    WHERE NOT EXISTS (SELECT 1 FROM observed o WHERE o.procurement_control=c.procurement_control AND o.lote=l.lote)
)
SELECT c.procurement_control, c.state, c.status, c.resposta, c.lote, b.completed AS lote_concluido,
       d.sequencialDocumento, d.tipoDocumentoNome, d.titulo, d.url, d.json_path
FROM coverage c LEFT JOIN observation_batch b ON b.id=c.lote
LEFT JOIN current_document d ON d.procurement_control=c.procurement_control AND d.raw_response_id=c.resposta
ORDER BY c.procurement_control, c.lote, c.resposta, d.sequencialDocumento;
