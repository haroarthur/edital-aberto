-- Boquim: soma dos resultados presentes, não estimativa para itens sem resultado.
SELECT p.numeroControlePNCP, p.valorTotalHomologado AS publicado_centavos,
       COUNT(r.revision_id) AS resultados, SUM(r.valorTotalHomologado) AS observado_centavos
FROM current_procurement p
LEFT JOIN current_item_result r ON r.procurement_control=p.procurement_control
WHERE p.procurement_control='11270608000152-1-000007/2026'
GROUP BY p.revision_id;

-- Pedrinhas: valor publicado e termos são fontes diferentes.
SELECT c.numeroControlePNCP, c.valorInicial, c.valorGlobal,
       COUNT(t.revision_id) AS termos, SUM(t.valorAcrescido) AS acrescimo_centavos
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

-- Os cinco inventários: o estado da consulta continua visível quando não há linhas.
SELECT s.procurement_control, s.state, r.status, r.id AS resposta,
       d.sequencialDocumento, d.tipoDocumentoNome, d.titulo, d.url, d.json_path
FROM response_state s JOIN raw_response r ON r.id=s.raw_response_id
LEFT JOIN current_document d ON d.procurement_control=s.procurement_control AND d.raw_response_id=r.id
WHERE s.endpoint='procurement_documents' AND s.procurement_control IN (
    '11270608000152-1-000007/2026','13098736000196-1-000136/2025','13112289000182-1-000010/2026',
    '13118245000160-1-000029/2026','13128814000158-1-000144/2026')
ORDER BY s.procurement_control, r.id, d.sequencialDocumento;
