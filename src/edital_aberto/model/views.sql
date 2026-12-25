-- Over the typed tables item, result, contract and amendment. Kinds of price are never added or compared here.
CREATE OR REPLACE TEMP VIEW price AS
SELECT purchase, 'estimado' AS tipo, entity AS registro, numeroItem, unidadeMedida, quantidade,
       CASE WHEN valorUnitarioEstimado > 0 THEN valorUnitarioEstimado END AS valorUnitario,
       CASE WHEN valorUnitarioEstimado > 0 THEN valorTotal END AS valorTotal, NULL::DOUBLE AS valorInicial,
       CASE WHEN valorUnitarioEstimado > 0 THEN 'informado' WHEN orcamentoSigiloso THEN 'sigiloso' ELSE 'não informado' END AS situacaoValor,
       dataAtualizacao::DATE AS dataPreco, NULL::BOOLEAN AS governoRecebe, NULL::JSON AS termos, NULL::VARCHAR AS niFornecedor, url, seen_at
FROM item
UNION ALL
SELECT r.purchase, 'vencedor', r.entity, r.numeroItem, i.unidadeMedida, r.quantidadeHomologada,
       CASE WHEN r.valorUnitarioHomologado > 0 THEN r.valorUnitarioHomologado END,
       CASE WHEN r.valorUnitarioHomologado > 0 THEN r.valorTotalHomologado END, NULL,
       CASE WHEN r.valorUnitarioHomologado > 0 THEN 'informado' ELSE 'não informado' END,
       r.dataResultado, NULL, NULL, r.niFornecedor, r.url, r.seen_at
FROM result r LEFT JOIN item i ON i.purchase = r.purchase AND i.numeroItem = r.numeroItem
WHERE r.situacaoCompraItemResultadoId IS DISTINCT FROM 2  -- 2 is a cancelled result
UNION ALL
SELECT c.purchase, 'contratado', c.entity, NULL, NULL, NULL, NULL,
       CASE WHEN c.valorGlobal > 1 THEN c.valorGlobal END, CASE WHEN c.valorInicial > 1 THEN c.valorInicial END,
       CASE WHEN c.valorGlobal > 1 THEN 'informado' WHEN c.valorGlobal > 0 THEN 'simbólico' ELSE 'não informado' END,
       c.dataAssinatura, c.receita, a.termos, c.niFornecedor, c.url, c.seen_at
FROM contract c LEFT JOIN (
    SELECT purchase, regexp_replace(entity, '/[0-9]+$', '') AS contrato, to_json(list(struct_pack(
               sequencialTermoContrato := sequencialTermoContrato, tipoTermoContratoNome := tipoTermoContratoNome,
               dataAssinatura := dataAssinatura, valorAcrescido := valorAcrescido, valorGlobal := valorGlobal)
           ORDER BY sequencialTermoContrato)) AS termos
    FROM amendment GROUP BY ALL) a ON a.purchase = c.purchase AND a.contrato = c.entity;

-- PNCP names no item in a contract. This is the project's deduction, never PNCP's statement.
CREATE OR REPLACE TEMP VIEW contract_item_deduced AS
SELECT c.purchase, c.entity AS contrato, r.numeroItem AS numeroItemDeduzido, r.sequencialResultado, c.niFornecedor,
       'dedução: o fornecedor do contrato venceu este item na contratação que o contrato informa' AS regraDeducao
FROM contract c JOIN result r ON r.purchase = c.purchase AND r.niFornecedor = c.niFornecedor
WHERE r.situacaoCompraItemResultadoId IS DISTINCT FROM 2;
