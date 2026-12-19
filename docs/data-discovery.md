# Descoberta de dados do PNCP

Exploração feita com chamadas reais à API do PNCP em 16/12/2026. Este documento
descreve os dados e não propõe arquitetura.

**Recorte:** UF = Sergipe (SE); publicação no PNCP de 16/09/2026 a 15/12/2026;
tipo de objeto = obras e serviços de engenharia.

**Convenção:** cada afirmação traz uma marca.

- **[V] verificado:** observado numa resposta real, com o arquivo de evidência indicado.
- **[I] inferido:** conclusão minha a partir do que foi observado, sem teste direto.
- **[M] manual:** dito no manual ou no swagger, sem teste meu.

Os caminhos citados são relativos à raiz do repositório.

## Conferir as capturas

As respostas congeladas em `examples/sergipe/captures/` e `tests/fixtures/pncp/`
registram a exploração, junto com os anexos em `tests/fixtures/documents/`. Os scripts de pesquisa foram removidos e permanecem no
histórico do Git. Para repetir a consulta local a partir das respostas salvas, siga o
[exemplo sem rede](../README.md#primeira-consulta-sem-rede).

A exploração espaçou as chamadas em 4,5 s na API de consulta e 1 s na API
`/api/pncp`. O [cliente PNCP](../src/edital_aberto/pncp/client.py) mantém esses
intervalos e repete respostas 429 e 5xx com espera.

### Como o tipo de objeto foi filtrado

A API não tem filtro por tipo de objeto **[V]**. O único campo parecido é
`materialOuServico`, e ele fica no item, não na contratação. Por isso
a exploração aplicou uma expressão regular sobre `objetoCompra`, depois de
remover ruído ("mão de obra", "reforma tributária", "Secretaria de Obras") e de
excluir cursos, inscrições, licenças e transporte. Os padrões exatos estão em
`tests/fixtures/pncp/scopes/se-engineering/listing_summary.json`.

Li 40 objetos sorteados entre os filtrados (semente 11), e 8 não eram obra nem
serviço de engenharia: fornecimento de água, reforma de poltronas, compra de
portas, entre outros. A precisão fica perto de 80% **[V, leitura manual]**. Não
medi quantas obras o filtro deixou de fora.

---

## 1. Entidades e como se relacionam

As capturas de Boquim estão em `examples/sergipe/captures/boquim/` e
`tests/fixtures/pncp/entities/11270608000152-2026-7/`. A contratação tem vínculos
com itens, resultados, ata e contratos. O objeto dela é medicamentos, não obras.
Para obras, veja `examples/sergipe/captures/contract_with_amendments.json` e
`tests/fixtures/pncp/events/price_record.json`.

```
Órgão (CNPJ 11270608000152, FUNDO MUNICIPAL DE SAUDE, esfera M, poder E)
 └─ Unidade (codigoUnidade 616, Boquim/SE, IBGE 2800670)
     └─ Contratação 11270608000152-1-000007/2026   (= compra; "1" marca contratação)
         ├─ Itens (numeroItem 8026031..8026034)
         │    └─ Resultados do item (fornecedor 09360455000192, FARMACIA CARVALHO LTDA)
         ├─ Documentos da contratação (sequencialDocumento 1..8)
         ├─ Histórico da contratação (18 eventos)
         ├─ Fontes orçamentárias
         ├─ Atas de registro de preços  11270608000152-1-000007/2026-000001 e -000002
         │    ├─ Documentos da ata
         │    ├─ Histórico da ata
         │    └─ Contratos da ata → 11270608000152-2-000013/2026
         └─ Contratos da contratação  11270608000152-2-000013/2026 e -000014/2026  ("2" marca contrato)
              ├─ Documentos do contrato
              ├─ Histórico do contrato
              ├─ Termos do contrato (aditivo, apostilamento...)
              │    └─ Documentos do termo
              └─ Empenhos, instrumentos de cobrança
```

O que foi verificado:

- **IDs [V].** A contratação é identificada por `numeroControlePNCP` no formato
  `CNPJ-1-SEQUENCIAL/ANO`. A URL de detalhe usa o trio `cnpj`, `anoCompra` e
  `sequencialCompra`. O contrato usa `CNPJ-2-SEQ/ANO`, e a ata usa o número da
  contratação mais `-SEQ` (ex.: `...-000007/2026-000001`). O manual descreve o
  mesmo formato **[M]**.
- **Ligação de volta [V].** O contrato aponta para a contratação
  (`numeroControlePncpCompra`) e, quando nasce de ata, também para a ata
  (`numeroControlePncpAta`). O resultado do item aponta para a contratação
  (`numeroControlePNCPCompra`). Veja `contract_2026_13.json` e `item_*_results.json`
  em [`examples/sergipe/captures/boquim/`](../examples/sergipe/captures/boquim/).
- **Numeração dos itens [V].** O `numeroItem` nem sempre é 1..n. No exemplo ele
  vai de 8026031 a 8026034, porque o número vem do sistema de origem.
- **Ano diferente da publicação [V].** O `anoCompra` pode ser diferente do ano
  da publicação. No recorte, 8 de 237 contratações publicadas no período têm ano
  2024, 2025 ou 2027 (ex.: `13098736000196-1-000136/2025`, publicada em
  03/11/2026). Algumas trazem contratos de 2024 e 2025 com aditivos antigos.
- **Plataforma de origem [V].** Toda contratação diz qual sistema a publicou
  (`usuarioNome`). No recorte filtrado: Licitanet 75, 3Tecnos 53, ASJB 52,
  Compras.gov.br 36 e outras.
- **Tabelas de domínio [V].** Estão em `tests/fixtures/pncp/domains/`: 20 modalidades, 41
  tipos de documento, 192 amparos legais, 12 tipos de contrato e outras. O
  manual de consulta lista só 13 modalidades **[M]**, e a API devolve 20 **[V]**.

---

## 2. Campos estruturados e o que só aparece nos documentos

Preenchimento medido em `tests/fixtures/pncp/scopes/se-engineering/fields.json`:

| Entidade | Registros medidos | Campos |
|---|---|---|
| Contratação | 2.859 (toda a UF no período) | 35 |
| Item | 42 (30 contratações filtradas) | 36 |
| Resultado de item | 22 | 37 |
| Documento (metadados) | 1.777 | 12 |
| Ata | 16 | 22 |
| Contrato | 52 | 44 |
| Evento de histórico | 4.385 | 16 |

### Estruturado e confiável [V]

- **Contratação** (100% preenchido): `numeroControlePNCP`, `objetoCompra`
  (texto livre, de 80 a 1.380 caracteres, mediana 251), `modalidadeNome`,
  `modoDisputaNome`, `amparoLegal`, `situacaoCompraNome`, `srp`,
  `tipoInstrumentoConvocatorioNome`, `orgaoEntidade` (cnpj, razão social, esfera,
  poder), `unidadeOrgao` (`ufSigla`, `municipioNome`, `codigoIbge`), as datas de
  inclusão, publicação e atualização, `processo`, `numeroCompra` e `usuarioNome`.
- **Contratação, preenchimento parcial:**

  | Campo | Preenchido |
  |---|---|
  | `dataAberturaProposta` | 57% na UF; 206 de 237 no recorte |
  | `valorTotalHomologado` | 62% |
  | `linkSistemaOrigem` | 65% |
  | `informacaoComplementar` | 38% |
  | `fontesOrcamentarias` | 17% |
  | `orgaoSubRogado` | 0% |

- **Só no detalhe.** O detalhe da contratação traz 3 campos que a listagem não
  traz: `existeResultado`, `orcamentoSigilosoCodigo` e `orcamentoSigilosoDescricao`.
- **Item:** `descricao`, `materialOuServico`, `quantidade`, `unidadeMedida`,
  `valorUnitarioEstimado`, `valorTotal`, `criterioJulgamentoNome`,
  `tipoBeneficioNome` e `situacaoCompraItemNome`. O `catalogo` e o
  `catalogoCodigoItem` (CATMAT/CATSER) aparecem em só 36% dos itens. O
  `ncmNbsCodigo` aparece em 0%.
- **Resultado:** fornecedor (`niFornecedor`, razão social, porte),
  `valorUnitarioHomologado`, `valorTotalHomologado`, `percentualDesconto` e
  `dataResultado`.
- **Contrato:** fornecedor, `valorInicial`, `valorGlobal`, `valorAcumulado`,
  vigência, `dataAssinatura`, `objetoContrato` e `tipoContrato`.
- **Termo de contrato:** `tipoTermoContratoNome`, `objetoTermoContrato`,
  `valorAcrescido`, `prazoAditadoDias` e as qualificações (acréscimo, reajuste,
  vigência).

### Estruturado, mas enganoso [V]

- **Valor estimado de placeholder.** O `valorTotalEstimado` vem ≤ R$ 1 em 22 de
  237 contratações do recorte. Pelo detalhe, 12 delas são "Compra totalmente
  sigilosa" e 10 são "Compra sem sigilo", ou seja, valor de placeholder.
  Evidência: `tests/fixtures/pncp/scopes/se-engineering/low_estimated_value.json`.
- **Obra vem como um item só.** Numa amostra de 30 contratações filtradas, 25
  têm 1 item, com descrição igual ao objeto, quantidade 1 e o valor total da
  obra. As outras: 3 com 2 itens, 1 com 3 e 1 com 8.
- **Tipo de documento pouco útil.** Ver a seção 3.

### Só dentro dos documentos [V na amostra de 20; I para o recorte]

Na amostra, as informações abaixo estavam nos PDFs e não têm campo na API:

- planilha orçamentária com serviços, quantidades e preços unitários, inclusive
  em SINAPI;
- composições de custo (um PDF de 551 páginas);
- BDI e encargos sociais (horista e mensalista);
- cronograma físico-financeiro, curva ABC e memorial descritivo;
- projeto arquitetônico e estrutural;
- prazo de execução, condições de pagamento e reajuste;
- exigências de habilitação e qualificação técnica;
- obrigações das partes, penalidades e pareceres jurídicos.

O endereço exato da obra também só aparece no texto: a API só traz município e
IBGE da unidade. Exemplos estão em `tests/fixtures/documents/`. Que isso valha para
todo o recorte é uma inferência **[I]**, apoiada no fato de que 25 de 30 obras
têm um item só.

O histórico diz que algo foi retificado, mas não diz o quê. Não há valor
anterior nem posterior. Ver a seção 6.

---

## 3. Tipos de documento e proporção

Documentos ativos das 237 contratações, contando os da contratação, das atas e
dos contratos. Evidência: `tests/fixtures/pncp/scopes/se-engineering/statistics.json`.

| Tipo informado pela API | Docs | % | MB |
|---|---:|---:|---:|
| Outros Documentos | 1.175 | 63,5 | 3.139 |
| Edital | 411 | 22,2 | 1.286 |
| Projeto Executivo | 55 | 3,0 | 137 |
| Contrato | 43 | 2,3 | 90 |
| Estudo Técnico Preliminar | 30 | 1,6 | 41 |
| Termo de Referência | 30 | 1,6 | 49 |
| Aviso de Contratação Direta | 28 | 1,5 | 34 |
| Ato que autoriza a Contratação Direta | 19 | 1,0 | 59 |
| Ata de Registro de Preços | 16 | 0,9 | 23 |
| Mapa de Riscos | 12 | 0,6 | 9 |
| Anteprojeto | 9 | 0,5 | 2 |
| DFD | 7 | 0,4 | 3 |
| Minuta do Contrato | 6 | 0,3 | 8 |
| Projeto Básico | 5 | 0,3 | 42 |
| Nota de Empenho | 3 | 0,2 | 0,1 |
| Minuta de Ata de Registro de Preços | 2 | 0,1 | 0,5 |

O que foi verificado:

- **Formato do arquivo [V].** Pela extensão no `content-disposition` do HEAD:
  1.333 PDF, 509 ZIP (27,5%), 4 RAR, 4 DOCX e 1 XLSX. O `content-type` é sempre
  `application/octet-stream`, então o formato só se descobre pelo nome ou pelos
  primeiros bytes.
- **"Outros Documentos" esconde de tudo [V].** Os títulos mais comuns são aviso
  de licitação, termo de adjudicação e homologação, parecer técnico e jurídico,
  projetos, curva ABC, ETP, cronograma, BDI, TR, DFD, publicações no DOU e no
  DOM, e memorial descritivo.
- **"Edital" muitas vezes não é o edital [V].** Dos 411 docs "Edital", 340 são
  ZIP, e 332 deles vêm da Licitanet. Essa plataforma manda cada anexo como um ZIP
  "Edital" (`*_editais_*.zip`). Os dois ZIPs "Edital" da amostra tinham um único
  PDF cada: um desenho de guarda-corpo e uma planilha de BDI. Além disso, 93
  contratações não têm nenhum doc "Edital"; a maioria é dispensa ou
  inexigibilidade, que usam Aviso ou Ato.
- **Rótulo errado [V].** Na amostra de 20, três documentos têm rótulo que não
  bate com o conteúdo:
  - "Projeto Executivo" é na verdade o aviso e edital da Concorrência 003/2024;
  - "Anteprojeto" é um projeto básico;
  - "Contrato" tem nome de arquivo `edital76_2025.pdf`, mas é escaneado e não
    deu para ler.
- **Tipos duplicados no domínio [V].** A tabela de tipos de documento tem
  entradas repetidas: ETP (ids 7 e 30), TR (4 e 31), DFD (10 e 29), Mapa de
  Riscos (9 e 33) e Pesquisa de Preços (34 e 40).

---

## 4. Amostra de 20 documentos

A exploração usou a semente 7. A amostra dá 1 vaga a cada tipo presente e
reparte o resto pelo volume de cada tipo. Os arquivos reais e a análise estão
em `tests/fixtures/documents/` (`analysis.json` e `sections.json`). ZIPs foram abertos e
os PDFs de dentro analisados. Os 20 documentos somam 38 PDFs: 16 baixados direto
e 22 de dentro de ZIPs.

**Critério por página** (heurística da exploração):

| Classe | Texto extraível | Imagens na página |
|---|---|---|
| Nativa | ≥ 100 caracteres | < 50% da área |
| Escaneada com OCR | ≥ 100 caracteres | ≥ 50% da área |
| Escaneada sem OCR | < 100 caracteres | ≥ 50% da área |

Conferi seis PDFs classificados como escaneados renderizando páginas. Todos eram
de fato digitalizações: carimbo, rubrica à mão, página inclinada. O texto de OCR
desses PDFs tem erros visíveis, como "ÉSTADO DE SERGIPE", "PR KEITUR" e
"MUNICIPAT" **[V]**.

**Resultados [V]:**

| Medida | Valor |
|---|---|
| Formato dos 20 baixados | 16 PDF, 4 ZIP |
| Conteúdo dos ZIPs | 22 PDF e 2 planilhas Excel (xlsx/xlsm) |
| PDFs por classe dominante | 31 nativos, 5 escaneados com OCR, 2 escaneados sem OCR |
| Páginas por classe | 843 nativas, 59 com OCR, 37 sem OCR, 1 vazia (total 940) |
| Páginas por PDF | mediana 5; 12 PDFs com 1 página; máximo 551 (composições de custo) |
| PDFs com tabela detectada | 26 de 38; 250 tabelas no total |

Os escaneados sem OCR foram um termo de referência e um contrato. Os escaneados
com OCR foram um projeto básico, um DFD, um parecer jurídico, uma ata e um
desenho técnico assinado, que veio dentro de um ZIP.

A detecção de tabela usa `Page.find_tables()` do PyMuPDF. Ela encontra tabelas
com linhas desenhadas e só olha as 60 primeiras páginas de cada PDF. Tabelas
dentro de páginas escaneadas não são detectadas. As tabelas aparecem sobretudo
em planilhas orçamentárias, curvas ABC, cronogramas, minutas de ata e contrato,
e notas de empenho.

**Seções típicas de edital [V].** A exploração mediu as seções nos 36 PDFs com
texto:

| Seção | PDFs |
|---|---:|
| "Objeto" | 13 |
| "Prazo" | 10 |
| "Pagamento" | 6 |
| "Qualificação técnica" | 4 |
| "Habilitação jurídica" | 2 |

Só 6 PDFs têm 3 ou mais dessas seções: edital, TR, minuta e aviso. Os demais são
planilhas, projetos, pareceres e publicações.

---

## 5. Volume do recorte [V]

| Medida | Valor |
|---|---|
| Contratações publicadas em SE no período (todas as modalidades) | 2.859 |
| Após o filtro de obras e engenharia | 237 |
| Modalidades nas 237 | Concorrência eletrônica 144, Pregão eletrônico 38, Dispensa 32, Inexigibilidade 20, Concorrência presencial 2, Credenciamento 1 |
| Contratações com registro de preços (SRP) | 29 |
| Soma de `valorTotalEstimado` | R$ 860 milhões (inclui placeholders, ver seção 2) |
| Documentos (contratação + ata + contrato) | 1.851 (1.777 + 16 + 58) |
| Documentos por contratação | média 7,5; máximo 73; nenhuma sem documento; 51 com 1 só |
| Tamanho total (soma do `content-length` do HEAD) | 4,92 GB |
| Tamanho por documento | mediana 404 KB; p90 9,6 MB; máximo 30,7 MB |
| Contratações com ata / atas | 10 / 16 |
| Contratações com contrato / contratos | 50 / 52 (46 contratos, 6 empenhos) |
| Termos de contrato | 13 |

Na UF inteira, por modalidade: Dispensa 1.026, Inexigibilidade 858, Pregão
eletrônico 789, Concorrência eletrônica 164, Credenciamento 17, Concorrência
presencial 4 e Leilão eletrônico 1.

Contei páginas só na amostra. Extrapolar o total de páginas do recorte seria
inferência, e não fiz.

---

## 6. Retificações, cancelamentos e contratos ou atas posteriores

Exemplos reais em `tests/fixtures/pncp/events/` e no
`examples/sergipe/captures/contract_with_amendments.json`.

### Situação da contratação [V]

A situação fica em `situacaoCompraNome` e muda no próprio registro. Na UF: 2.776
divulgadas, 40 revogadas, 20 anuladas e 23 suspensas. No recorte: 233
divulgadas, 1 revogada e 3 suspensas.

A contratação revogada `13101308000175-1-000008/2026` não tem documento de
revogação nem justificativa. O histórico só mostra "Contratação / Retificação"
em 11/11/2026 ([`revoked_procurement.json`](../tests/fixtures/pncp/events/revoked_procurement.json)).
A data e o motivo da revogação não aparecem em campo próprio.

### Histórico [V]

O histórico tem 16 campos: categoria, tipo (Inclusão, Retificação ou Exclusão),
data, usuário, justificativa e referência ao documento ou item. Eventos no
recorte:

| Evento | Quantidade |
|---|---:|
| Documento / Inclusão | 1.836 |
| Item / Retificação | 1.268 |
| Resultado / Inclusão | 393 |
| Contratação / Inclusão | 237 |
| Item / Inclusão | 235 |
| Resultado / Retificação | 225 |
| Contratação / Retificação | 132 |
| Documento / Exclusão | 59 |

Ao todo, 168 de 237 contratações tiveram alguma retificação. Das 132
retificações da contratação, 78 vêm sem justificativa, 26 dizem só "Modificação"
e as outras têm frases como "Mudança de data" ou "Inclusão da data de abertura
da sessão no documento Edital". **Nenhum evento traz o valor antes e depois.**

Na UF, 2.678 de 2.859 contratações têm `dataAtualizacaoGlobal` posterior à
publicação.

### Documento excluído [V]

Exemplo: `13104740000110-1-000145/2026`, doc 1, "Arquivo incorreto enviado
anteriormente". O documento excluído some da lista `/arquivos`, onde só ficam
os docs 4 a 11. O endpoint `/arquivos/excluidos/1` responde **401** sem login.
Todos os 1.851 documentos listados vieram com `statusAtivo: true`.

### Contratos posteriores [V]

O contrato é uma entidade própria (`CNPJ-2-SEQ/ANO`), ligada pela
`numeroControlePncpCompra`. A busca `contratos/contratacao/{ano}/{seq}` devolveu
404 em 187 contratações ("Não há contrato publicado") e 200 em 50.

O exemplo `13098736000196-2-000072/2025` tem 7 termos: 2 apostilamentos e 5
aditivos de prazo. Mesmo depois de um apostilamento com `valorAcrescido` de
R$ 172.658,02, o contrato continua com `valorInicial` = `valorGlobal` =
`valorAcumulado` = R$ 2.323.648,64
([`contract_with_amendments.json`](../examples/sergipe/captures/contract_with_amendments.json)).
Para saber o valor atual, os termos precisam ser lidos.

### Atas [V]

A ata é ligada à contratação pelo número. Exemplo:
`13097050000180-1-000164/2026-000001`, com vigência de 11/11/2026 a 11/11/2027.
O campo `cancelado` fica false em todas as 16 atas do recorte. Os contratos da
ata podem vir vazios mesmo com a ata vigente
([`price_record.json`](../tests/fixtures/pncp/events/price_record.json)).

---

## 7. Limitações vistas na prática

Respostas brutas em `tests/fixtures/pncp/limits/`.

1. **Limite de requisições [V].** A API de consulta (`/api/consulta`) devolve
   429 com uma página HTML ("Limite de requisições excedido") acima de cerca de
   15 req/min. Depois disso, bloqueia por cerca de 45 s. A 4 s entre chamadas,
   17 de 18 chamadas passaram; a primeira ainda pegou o bloqueio do teste
   anterior. A 2 s, 11 passaram e as seguintes deram 429. A API `/api/pncp`
   aguentou 1 req/s sem nenhum 429 em 3.242 chamadas; ritmo maior não foi
   testado. A exploração inteira fez 3.501 chamadas, com 25 respostas 429, todas
   na API de consulta.
2. **Modalidade obrigatória [V].** A busca de contratações exige uma modalidade
   por chamada, e são 20 modalidades. Sem ela, a resposta é **403 com corpo
   vazio**, e não 400.
3. **Tamanho de página [V].** Em contratações, a página aceita de 10 a 50
   registros; 51 e 500 dão 400 e 5 dá 400. O manual diz "até 500" **[M]**. Em
   `/v1/contratos`, 500 funcionou **[V]**.
4. **Janela de datas [V].** Períodos acima de 365 dias dão 422, e 366 dias já
   falha. Datas precisam estar no formato `yyyyMMdd`; ISO dá 422.
5. **Filtro por UF [V].** `/v1/contratos` e `/v1/atas` não têm filtro por UF
   (swagger e testes). Um único dia de contratos tem 9.238 registros no país. A
   busca de atas é por vigência, não por publicação: 491.613 atas vigentes num
   dia.
6. **Endpoint movido [V].** O detalhe da contratação em `/api/pncp/...` responde
   301, e o endereço indicado traz uma porta interna (`pncp.gov.br:24005`). O
   endereço que funciona é `/api/consulta/v1/orgaos/{cnpj}/compras/{ano}/{seq}`.
7. **Paginação obrigatória e mal sinalizada [V].** Sem `pagina`, o endpoint de
   contratos da contratação responde 403 vazio. Ausência de dados aparece de
   jeitos diferentes:
   - 204 sem corpo (atas, termos, página além do fim);
   - 404 com JSON (contratos, empenhos);
   - `data: []` com `paginasRestantes: -1` (contratos da ata).
8. **Documentos sem metadados de arquivo [V].** A lista `/arquivos` não traz
   tamanho, nome do arquivo nem formato. Esses dados exigem um HEAD por
   documento, e o `content-type` é sempre `octet-stream`. O HEAD responde rápido
   (mediana 0,14 s), mas um levou 42 s.
9. **Documentos excluídos [V].** O conteúdo dá 401 sem login, e o doc some da
   listagem.
10. **Sem filtro de objeto [V].** Não há busca por texto nem por tipo de objeto
    na API de consulta. O filtro precisa ser feito por conta própria, e o meu
    tem cerca de 80% de precisão (ver "Como o tipo de objeto foi filtrado").
11. **Paginação estável [V].** Ler a mesma consulta duas vezes (156 registros)
    deu o mesmo conjunto na mesma ordem, sem repetição (`pagination.json`).
12. **Site do manual [V].** `pncp.gov.br/manual` derruba a conexão de clientes
    sem User-Agent de navegador. Com User-Agent de navegador, abre.

---

## Confronto com o pipeline proposto pelo Google

O pipeline foi colado pela captain e não é uma proposta deste estudo. Abaixo,
cada suposição dele frente aos dados verificados. Não avalio embeddings, bancos
vetoriais nem busca híbrida, porque isso é arquitetura e fica fora desta etapa.

| Suposição do pipeline | Situação | Evidência |
|---|---|---|
| A API de consulta permite buscar contratações e itens e baixar editais e TRs via REST | **Confirma, com ressalvas** | Funciona sem login. A busca exige uma modalidade por chamada (20 modalidades), página de até 50 e janela de até 365 dias. Itens e arquivos ficam na API `/api/pncp` (seção 7) |
| Coleta periódica por data de publicação ou atualização | **Confirma, com custo** | `/contratacoes/publicacao` e `/contratacoes/atualizacao` existem. A API de consulta limita a ~15 req/min (429). Em SE, 2.678 de 2.859 contratações foram atualizadas depois de publicadas, então só a publicação não basta |
| Metadados: órgão e CNPJ, número do edital, valor estimado, data de abertura, UF, modalidade | **Confirma em parte** | Órgão, CNPJ, UF e modalidade vêm em 100%. Não existe campo "número do edital": há `numeroCompra`, `processo` e `numeroControlePNCP`. O valor estimado é ≤ R$ 1 em 22 de 237 (12 sigilosas, 10 placeholders). A data de abertura vem em 206 de 237 |
| Baixar "os PDFs (Edital, TR, ETP)" pelo endpoint de arquivos | **Contradiz em parte** | 27,5% dos documentos são ZIP, e há também RAR, DOCX e XLSX. Edital, TR e ETP somam só 25% dos documentos, e 63,5% são "Outros Documentos". O rótulo de tipo é pouco confiável: "Edital" da Licitanet são anexos em ZIP, e 3 de 20 da amostra estão rotulados errado |
| Editais têm muitas tabelas, e o parser precisa preservar colunas | **Confirma** | 26 de 38 PDFs da amostra têm tabelas (250 no total). Em obras, a planilha orçamentária só existe nos documentos: 25 de 30 obras têm 1 item na API. Parte das planilhas vem em XLSX dentro de ZIP. Docling, LlamaParse e Unstructured **não foram testados** |
| PDFs são texto (o pipeline não menciona OCR) | **Contradiz** | 7 de 38 PDFs e 96 de 940 páginas são escaneados. Dois não têm texto nenhum, e o OCR embutido nos outros tem erros |
| Dividir por seções lógicas (Objeto, Habilitação Jurídica, Qualificação Técnica, Pagamento) | **Em aberto, com indício contra para a maioria dos docs** | Títulos numerados existem em editais, TRs, minutas e avisos. Só 6 de 36 PDFs com texto têm 3 ou mais dessas seções. A maioria dos documentos é planilha, projeto, parecer ou publicação, sem essas seções |
| Anexar metadados da API a cada trecho para filtrar | **Confirma que os metadados existem** | Os IDs (`numeroControlePNCP`) ligam documento, contratação, ata e contrato (seção 1) |
| CATMAT/CATSER como códigos úteis para busca por palavra-chave | **Confirma em parte** | O `catalogoCodigoItem` aparece em só 36% dos itens da amostra de obras |
| Retificações e cancelamentos (o pipeline não trata) | **Lacuna no pipeline** | A situação muda no próprio registro (40 revogadas, 20 anuladas e 23 suspensas na UF). O histórico não diz o que mudou. Documentos excluídos somem da lista. Aditivos não atualizam o valor do contrato (seção 6) |

**Fontes citadas e não testadas nesta exploração:**

- API de Dados Abertos do Compras.gov.br. O nome "Compras.gov.br" aparece aqui
  só como plataforma que publica no PNCP (36 das 237 contratações); a API dele
  não foi chamada.
- API do Portal de Compras Públicas, que exige chave.
- Agregadores pagos (Alerta Licitação, ResolvaSite).
