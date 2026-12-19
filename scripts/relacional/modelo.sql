PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS rota (
    nome TEXT PRIMARY KEY, api TEXT NOT NULL, metodo TEXT NOT NULL, endereco TEXT NOT NULL,
    parametros TEXT NOT NULL, paginacao TEXT NOT NULL, formato TEXT NOT NULL, vazio TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS compra (aviso TEXT PRIMARY KEY) STRICT;

CREATE TABLE IF NOT EXISTS resposta (
    id INTEGER PRIMARY KEY, rota TEXT NOT NULL REFERENCES rota, aviso TEXT REFERENCES compra,
    arquivo TEXT NOT NULL, ponteiro TEXT NOT NULL, origem TEXT NOT NULL,
    url TEXT NOT NULL, parametros TEXT, http INTEGER, observado_em TEXT,
    estado TEXT NOT NULL, corpo TEXT CHECK(json_valid(corpo)), sha256 TEXT,
    recebidos INTEGER NOT NULL, dono INTEGER, identidade TEXT NOT NULL UNIQUE,
    FOREIGN KEY(dono, aviso) REFERENCES entidade(id, aviso)
) STRICT;

CREATE TABLE IF NOT EXISTS entidade (
    id INTEGER PRIMARY KEY, aviso TEXT REFERENCES compra, tipo TEXT NOT NULL,
    dono INTEGER, chave TEXT NOT NULL, CHECK(aviso IS NOT NULL OR (tipo='dominio' AND dono IS NULL)),
    UNIQUE(id, aviso), FOREIGN KEY(dono, aviso) REFERENCES entidade(id, aviso)
) STRICT;
CREATE UNIQUE INDEX IF NOT EXISTS identidade ON entidade(ifnull(aviso,''), tipo, ifnull(dono,0), chave);

CREATE TABLE IF NOT EXISTS revisao (
    id INTEGER PRIMARY KEY, entidade INTEGER NOT NULL REFERENCES entidade,
    instante_pncp TEXT, sha256 TEXT NOT NULL, dados TEXT NOT NULL CHECK(json_valid(dados)),
    UNIQUE(entidade, sha256)
) STRICT;

CREATE TABLE IF NOT EXISTS observacao (
    resposta INTEGER NOT NULL REFERENCES resposta, posicao TEXT NOT NULL,
    revisao INTEGER NOT NULL REFERENCES revisao, PRIMARY KEY(resposta, posicao)
) STRICT;

CREATE TABLE IF NOT EXISTS valor (
    revisao INTEGER NOT NULL REFERENCES revisao, campo TEXT NOT NULL, centavos INTEGER NOT NULL,
    PRIMARY KEY(revisao, campo)
) STRICT;

CREATE TABLE IF NOT EXISTS arquivo (
    id INTEGER PRIMARY KEY, revisao INTEGER NOT NULL REFERENCES revisao,
    pai INTEGER, posicao INTEGER NOT NULL, caminho TEXT NOT NULL,
    bytes INTEGER, sha256 TEXT, declarado TEXT, detectado TEXT, pendencia TEXT,
    UNIQUE(id, revisao), FOREIGN KEY(pai, revisao) REFERENCES arquivo(id, revisao)
) STRICT;
CREATE UNIQUE INDEX IF NOT EXISTS membro ON arquivo(revisao, ifnull(pai,0), posicao);

CREATE TABLE IF NOT EXISTS tabela (nome TEXT PRIMARY KEY, grao TEXT NOT NULL) STRICT;
CREATE TABLE IF NOT EXISTS colunas (
    tabela TEXT NOT NULL REFERENCES tabela, coluna TEXT NOT NULL, tipo TEXT NOT NULL,
    ordem_chave INTEGER NOT NULL, aceita_nulo INTEGER NOT NULL, referencia TEXT,
    significado TEXT NOT NULL, PRIMARY KEY(tabela, coluna)
) STRICT;
CREATE TABLE IF NOT EXISTS campo (
    rota TEXT NOT NULL REFERENCES rota, caminho TEXT NOT NULL, tipo TEXT NOT NULL,
    tabela TEXT NOT NULL REFERENCES tabela, coluna TEXT NOT NULL, unidade TEXT, dominio TEXT,
    chave TEXT, cardinalidade TEXT NOT NULL, pendencia TEXT,
    PRIMARY KEY(rota, caminho, tipo), FOREIGN KEY(tabela, coluna) REFERENCES colunas(tabela, coluna)
) STRICT;

CREATE VIEW IF NOT EXISTS dicionario AS
SELECT rota, caminho, group_concat(tipo ORDER BY tipo) AS tipos, max(tipo='null') AS nulo_observado,
       tabela, coluna, unidade, dominio, chave, max(cardinalidade) AS cardinalidade, min(pendencia) AS pendencia
FROM campo GROUP BY rota, caminho, tabela, coluna, unidade, dominio, chave;

CREATE VIEW IF NOT EXISTS lacunas AS
SELECT id AS resposta, rota, aviso, origem, observado_em IS NULL AS sem_instante,
       http IS NULL AS sem_http, parametros IS NULL AS sem_parametros,
       CASE WHEN rota IN ('publicacao','atualizacao','proposta') THEN parametros ->> 'pagina' IS NULL END AS sem_pagina,
       origem <> 'captura' AS sem_envelope_original
FROM resposta;

CREATE VIEW IF NOT EXISTS conferencia AS
SELECT r.id, r.aviso, r.rota, r.estado, r.http, r.recebidos, count(o.revisao) AS gravados,
       r.recebidos-count(o.revisao) AS diferenca, r.arquivo, r.ponteiro
FROM resposta r LEFT JOIN observacao o ON o.resposta=r.id GROUP BY r.id;

CREATE VIEW IF NOT EXISTS atual AS
SELECT e.*, v.id AS revisao, v.instante_pncp, v.dados
FROM entidade e JOIN revisao v ON v.entidade=e.id
WHERE v.id=(SELECT o.revisao FROM observacao o JOIN revisao x ON x.id=o.revisao
            WHERE x.entidade=e.id ORDER BY o.resposta DESC, o.posicao DESC LIMIT 1);

CREATE VIEW IF NOT EXISTS proveniencia AS
SELECT e.aviso, e.tipo, e.dono, e.chave, o.revisao, v.instante_pncp, v.sha256 AS sha256_registro,
       o.resposta, r.rota, r.arquivo, r.ponteiro, o.posicao, r.url, r.parametros, r.http, r.observado_em,
       r.sha256 AS sha256_resposta
FROM observacao o JOIN revisao v ON v.id=o.revisao JOIN entidade e ON e.id=v.entidade
JOIN resposta r ON r.id=o.resposta;

CREATE VIEW IF NOT EXISTS listagem AS
SELECT r.aviso, r.rota, r.url, r.parametros, r.parametros ->> 'pagina' AS pagina,
       r.id AS resposta, o.posicao, o.revisao
FROM resposta r JOIN observacao o ON o.resposta=r.id
WHERE r.rota IN ('publicacao','atualizacao','proposta');

CREATE VIEW IF NOT EXISTS cobertura AS
SELECT c.aviso,
       EXISTS(SELECT 1 FROM resposta r WHERE r.aviso=c.aviso AND r.rota='detalhe' AND r.origem='captura' AND r.http=200) AS detalhe,
       EXISTS(SELECT 1 FROM listagem l WHERE l.aviso=c.aviso AND l.rota='proposta') AS consta_em_propostas
FROM compra c;

CREATE VIEW IF NOT EXISTS dominio AS
SELECT a.revisao, r.rota, a.dados ->> 'id' AS codigo, a.dados ->> 'nome' AS nome
FROM atual a JOIN observacao o ON o.revisao=a.revisao JOIN resposta r ON r.id=o.resposta
WHERE a.tipo='dominio' GROUP BY a.revisao,r.rota;

CREATE VIEW IF NOT EXISTS orgao AS
SELECT revisao, chave AS cnpj, dados ->> 'razaoSocial' AS nome FROM atual WHERE tipo='orgao';
CREATE VIEW IF NOT EXISTS unidade AS
SELECT a.revisao, e.chave AS cnpj, a.chave AS codigo, a.dados ->> 'nomeUnidade' AS nome
FROM atual a JOIN entidade e ON e.id=a.dono WHERE a.tipo='unidade';

CREATE VIEW IF NOT EXISTS detalhe AS
SELECT a.aviso, a.revisao, a.dados ->> '$.orgaoEntidade.cnpj' AS cnpj,
       a.dados ->> '$.unidadeOrgao.codigoUnidade' AS unidade, a.dados ->> 'modalidadeId' AS modalidade,
       v.centavos AS homologado
FROM atual a LEFT JOIN valor v ON v.revisao=a.revisao AND v.campo='valorTotalHomologado' WHERE a.tipo='compra';
CREATE VIEW IF NOT EXISTS item AS
SELECT id, aviso, revisao, dados ->> 'numeroItem' AS numero, dados ->> 'unidadeMedida' AS unidade
FROM atual WHERE tipo='item';
CREATE VIEW IF NOT EXISTS consulta_resultado AS
SELECT i.aviso, i.numero, r.id AS resposta, coalesce(r.estado,'não consultado') AS estado
FROM item i LEFT JOIN resposta r ON r.dono=i.id AND r.rota='resultados';
CREATE VIEW IF NOT EXISTS resultado AS
SELECT a.aviso, a.revisao, a.dono AS item, a.dados ->> 'sequencialResultado' AS sequencial, v.centavos AS homologado
FROM atual a LEFT JOIN valor v ON v.revisao=a.revisao AND v.campo='valorTotalHomologado' WHERE a.tipo='resultado';
CREATE VIEW IF NOT EXISTS ata AS
SELECT id, aviso, revisao, chave AS controle, dados ->> 'sequencialAta' AS sequencial FROM atual WHERE tipo='ata';
CREATE VIEW IF NOT EXISTS contrato AS
SELECT a.id, a.aviso, a.revisao, a.chave AS controle, a.dados ->> 'sequencialContrato' AS sequencial,
       a.dados ->> 'numeroControlePncpAta' AS ata, i.centavos AS inicial, g.centavos AS publicado
FROM atual a LEFT JOIN valor i ON i.revisao=a.revisao AND i.campo='valorInicial'
LEFT JOIN valor g ON g.revisao=a.revisao AND g.campo='valorGlobal' WHERE a.tipo='contrato';
CREATE VIEW IF NOT EXISTS termo AS
SELECT a.aviso, a.revisao, a.dono AS contrato, a.dados ->> 'sequencialTermoContrato' AS sequencial, v.centavos AS acrescido
FROM atual a LEFT JOIN valor v ON v.revisao=a.revisao AND v.campo='valorAcrescido' WHERE a.tipo='termo';
CREATE VIEW IF NOT EXISTS evento AS
SELECT aviso, dono, revisao, instante_pncp, dados ->> 'tipoLogManutencaoNome' AS operacao,
       dados ->> 'categoriaLogManutencaoNome' AS categoria, dados ->> 'itemNumero' AS item
FROM atual WHERE tipo='evento';
CREATE VIEW IF NOT EXISTS documento AS
SELECT id, aviso, dono, revisao, dados ->> 'sequencialDocumento' AS numero, dados ->> 'url' AS url,
       dados ->> 'titulo' AS titulo FROM atual WHERE tipo='documento';

CREATE VIEW IF NOT EXISTS homologacao AS
SELECT d.aviso, d.homologado AS publicado, count(DISTINCT i.id) AS itens, count(r.revisao) AS resultados,
       sum(r.homologado) AS soma_disponivel, group_concat(i.numero) FILTER (WHERE r.revisao IS NULL) AS sem_resultado,
       (SELECT count(*) FROM ata WHERE aviso=d.aviso) AS atas,
       (SELECT group_concat(sequencial, ',' ORDER BY sequencial) FROM contrato WHERE aviso=d.aviso) AS contratos
FROM detalhe d JOIN item i USING(aviso) LEFT JOIN resultado r ON r.item=i.id GROUP BY d.aviso;

CREATE VIEW IF NOT EXISTS aditivos AS
SELECT c.aviso, c.controle, b.detalhe, c.publicado, c.inicial, count(*) AS termos,
       sum(t.acrescido) AS variacao, c.inicial+sum(t.acrescido) AS calculado
FROM contrato c JOIN cobertura b USING(aviso) JOIN termo t ON t.contrato=c.id GROUP BY c.id;

CREATE VIEW IF NOT EXISTS retificacao AS
SELECT aviso, categoria, count(*) AS eventos FROM evento
WHERE operacao='Retificação' AND dono IS NULL GROUP BY aviso, categoria;

CREATE VIEW IF NOT EXISTS trecho AS
SELECT d.aviso, d.numero, d.url, a.sha256, t.dados ->> 'localizador' AS localizador,
       t.dados ->> 'texto' AS texto, t.revisao
FROM atual t JOIN arquivo a ON a.sha256=t.dados ->> 'sha256_original' AND a.pai IS NULL
JOIN atual b ON b.revisao=a.revisao AND b.id=t.dono JOIN documento d ON d.id=b.dono WHERE t.tipo='trecho';

CREATE VIEW IF NOT EXISTS anexo AS
WITH RECURSIVE arvore AS (
    SELECT a.*, a.caminho AS origem, 0 AS nivel FROM arquivo a WHERE pai IS NULL
    UNION ALL
    SELECT a.*, p.origem || ' / ' || a.caminho, p.nivel+1 FROM arquivo a JOIN arvore p ON a.pai=p.id
)
SELECT b.aviso, b.dados ->> 'url' AS url, CAST(b.chave AS INTEGER) AS documento, a.*
FROM arvore a JOIN atual b ON b.revisao=a.revisao WHERE b.tipo='download';
