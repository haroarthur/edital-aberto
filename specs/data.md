# Dados

O contrato do acervo: o que ele guarda, como guarda versões e proveniência, e como os arquivos se organizam.
Quem tem uma cópia destes arquivos usa o acervo sem o projeto (C6). O módulo `store` é o único código que conhece este formato.

## Três tipos de fato

O PNCP nunca publica o valor antigo de um campo. Por isso o acervo guarda três coisas e deduz o resto delas:

1. **`response`**: cada resposta do PNCP como veio. Cada corpo distinto fica uma vez, com a rota, os parâmetros, o status HTTP, a hora em que foi vista e o estado da tentativa. É a prova de tudo e a origem das lacunas.
2. **Uma tabela versionada por entidade**: uma linha nova só quando o conteúdo de um registro muda ou o registro some.
3. **`event`**: o histórico que o próprio PNCP publica. Diz o que mudou, quando, quem e por quê, mas nunca os valores.

Ao lado: **`field`**, o dicionário de campos (`fields.csv`), de onde saem as colunas tipadas. O [mapa de campos da pesquisa](../tests/acceptance/pncp-field-map.csv) e a [amostra de Sergipe](../tests/acceptance/sergipe-sample/) servem para conferir o contrato, não o substituem.

**Deduções** ficam em duas tabelas próprias, nunca misturadas ao que a fonte disse:
- **`link`**: cada vínculo entre registros ou entre arquivos (pertence a, substitui, retifica, responde), declarado pela fonte ou deduzido, com o nome da regra.
- **`fact`**: um fato tirado de um documento, como "exige visita técnica". Leva a contratação, o campo, o valor, a citação exata, o documento e a página, o método (campo do PNCP, regra ou modelo), a versão do método e se a citação foi conferida na página. O que um modelo propõe é candidato, e leva esse nome. As colunas de candidato existem desde o início e ficam vazias enquanto nenhum modelo roda: classe da resposta, versão da pergunta, resumo criptográfico do arquivo do modelo e da entrada, que métodos concordaram, resultado da conferência e quem confirmou. O comportamento está em [facts.md](facts.md).

As duas tabelas existem desde o início. O que as preenche muda com o caminho descrito em [architecture.md](architecture.md); o formato não.

Dois derivados sustentam o que o agente de quem lê julga, e se refazem do registro:
- **`passage`** (trecho): o texto de cada arquivo de cada contratação, cortado em trechos de até 1.000 caracteres, uma cláusula ou um pedaço de uma. Cada trecho tem contratação, documento, página, posição no texto, título da cláusula, a versão do corte e a marca de redação padrão, quando muitos órgãos repetem as mesmas palavras. É a unidade da busca e da conferência de condições.
- **`scope`** (alcance da leitura): por contratação, quantos arquivos e páginas existem, quantos foram lidos, por qual leitor, e o que ficou sem ler e por quê. Toda lista por condição o cita, para que "não achado" nunca passe por "não lido".

## Entidades

| Entidade | Chave | Como se descobre mudança | Entra |
| --- | --- | --- | --- |
| `procurement` (contratação) | CNPJ-1-sequencial/ano | lista de atualização de contratações | agora |
| `item` | contratação + `numeroItem` | pelo histórico da contratação | agora |
| `item_result` (resultado) | item + `sequencialResultado` | pelo histórico da contratação | agora |
| `document` | dono + `sequencialDocumento` | pelo histórico do dono | agora |
| `price_record` (ata) | contratação + sequencial | lista de atualização de atas | agora |
| `contract` | CNPJ-2-sequencial/ano | lista de atualização de contratos | agora |
| `contract_amendment` (termo) | contrato + `sequencialTermoContrato` | pelo contrato | agora |
| `page` | documento + página ou posição | leitura do documento, ver [documents.md](documents.md); cada página guarda o leitor e se a leitura é do próprio arquivo, da camada do scanner, rápida ou exata | agora |
| plano de contratações, intenção de registro de preços, parte de ata, empenho, instrumento de cobrança | ver PNCP | a confirmar | depois; o modelo os aceita com uma linha de registro e linhas no dicionário |

Órgão e unidade vêm embutidos em cada contratação e ficam como colunas dela.

## Colunas comuns a toda tabela de entidade

`procurement_control`, `record_key`, `seen_at` (nosso relógio), `source_updated_at` (relógio do PNCP), `state` (`present` ou `absent`), `response_id`, `pointer` (ponteiro JSON dentro da resposta), as colunas do PNCP com o nome que a fonte dá, e `unmapped` (JSON com os campos que o dicionário ainda não conhece).

## Regras

- **Uma rota canônica por entidade produz versões.** As outras rotas só descobrem chaves.
- **Ausência só se conclui de uma lista completa.** Leitura que falhou ou veio parcial nunca cria `absent`.
- **Evento sem versão observada aparece como evento**, nunca como versão. Antes da primeira leitura do acervo só existem eventos: diz-se "mudou", não o quê.
- **O que a fonte disse e o que o projeto deduziu não se misturam.** Toda dedução mora em `link`, em `fact` ou em coluna com prefixo `derived_`, com o nome do método.
- **Nada some por idade** e nenhum campo é filtrado por privacidade.
- **Valores**: decimais como a fonte dá, sem arredondar. **Datas**: como a fonte dá; datas absurdas (ano 7203 existe nos dados) ficam guardadas e marcadas, não corrigidas.
- **Campo novo do PNCP** cai em `unmapped` e na resposta guardada. Nada se perde enquanto o dicionário não o classifica. O manual do PNCP teve seis versões em 2026.
- **Totais e vínculos deduzidos** dizem a regra: contrato ligado a item pelo fornecedor (claro em 219 de 237 contratos de Sergipe, ambíguo em 7, sem fornecedor em 11). Nunca se deduz o órgão do contrato pelo da compra.

## Arquivos

Três níveis, conforme D2.

```
record/                         só cresce; versionado; é o que a segunda cópia guarda
  response/AAAA/MM/DD.parquet       respostas vistas no dia
  <entidade>/AAAA/MM/DD.parquet     versões vistas no dia
  event/AAAA/MM/DD.parquet
  page/AAAA/MM/DD.parquet           texto por página dos documentos lidos no dia
deduced/                        só cresce; o que o projeto deduziu, com método e versão
  link/AAAA/MM/DD.parquet
  fact/AAAA/MM/DD.parquet
derived/                        refaz-se do registro; sem versões
  current/<entidade>/…              última versão de cada registro, ordenada por controle
  passage/…                         o texto de cada arquivo em trechos, ver retrieval.md
  index/…                           índice de palavras sobre os trechos, ver retrieval.md
  scope/…                           alcance da leitura de cada contratação
  queue.parquet                     as duas filas da coleta: fila e máquina de cada item, ver collection.md
  lock.json                         a trava da coleta
manifest.json                   a edição: data, revisão do registro, arquivos derivados, todos os endereços onde
                                cada arquivo está, o último dia que cada etapa concluiu, cobertura e lacunas
fields.csv                      o dicionário
```

- Um arquivo de `record/` ou de `deduced/` não é reescrito depois que seu dia fecha. Um método novo acrescenta linhas com a sua versão; as antigas ficam.
- O texto de um documento fica uma vez, no dia em que foi lido; a linha do documento em `current/document` aponta para ele.
- **Trechos.** `derived/passage` é a unidade da busca e da conferência de condições: cada trecho tem contratação, documento, página, posição no texto, título da cláusula e a marca de redação padrão. É calculado do texto guardado em `record/page`. Se um teste futuro justificar vetores, eles entram como mais uma tabela derivada, ligada aos mesmos trechos: nenhum documento é lido de novo e o registro não muda ([decisions.md](decisions.md), D12).
- Todo leitor começa pelo `manifest.json`. Ele dá uma visão coerente, a data da última coleta completa e as lacunas que toda resposta precisa declarar (C5). Ele também diz todos os endereços onde cada arquivo está: o programa lê do primeiro que responde, e trocar de hospedagem não muda o programa (D4).
- O Hugging Face recomenda menos de 100 mil arquivos por repositório e de 10 mil por pasta (lido). Este desenho gera cerca de 5 mil arquivos por ano.
- O repositório recebe uma vez por dia um resumo do manifesto, para que o estado da coleta fique à vista nele, como a visão pede.

O desenho exato de partições e de ordenação é da parte `archive-store`, que o confirma medindo leituras por faixa de bytes em arquivos remotos.

## Tamanho (estimado, a partir de Sergipe)

| O quê | Por ano |
| --- | --- |
| Versões tipadas, eventos e respostas | até 10 GB (6,5 KB por compra, medido) |
| Texto por página das contratações vistas abertas | 18 a 20 GB (51 a 56 milhões de páginas) |
| Índice de palavras por arquivo | cerca de 6 GB |
| Total | 30 a 36 GB por ano; 300 a 360 GB em dez anos |

Texto dos documentos de licitantes: volume nunca medido em páginas; em Sergipe somam 7% do tamanho baixado.

## Falhas e recuperação

- **Trabalho morre no meio da gravação.** Cada publicação é um commit inteiro; o manifesto é escrito por último. Leitor nenhum vê edição pela metade.
- **Derivado corrompido ou atrasado.** Refaz-se do registro. O manifesto diz de qual revisão do registro cada derivado saiu.
- **Registro perdido no Hugging Face.** Restaura-se da segunda cópia, que fica em outro provedor (D4), mais os dias desde o último período copiado, que se perdem se não houver outra cópia. A parte `second-copy` decide a frequência com esse risco à vista e ensaia a restauração.
- **Mesma resposta gravada duas vezes.** Não duplica: a identidade é o conteúdo.

## Aceite

- Uma segunda leitura idêntica não acrescenta linha nem corpo. Uma mudança e uma volta ao valor anterior acrescentam uma linha cada.
- Um documento que sai de uma lista completa vira `absent` com a data; uma leitura que falhou não muda nada.
- Toda linha de entidade leva aos bytes da resposta que a originou.
- Apagados os derivados, o comando de reconstrução os refaz iguais a partir do registro.
- Com as cinco contratações reais de Sergipe guardadas nos testes, as contagens por entidade batem com as do modelo atual.

## Em aberto

- Como aparece uma contratação excluída por inteiro (parte `source-probe`).
- Se mudar um documento de ata ou de contrato move a data de atualização do próprio registro (`source-probe`).
- Como são diferenças reais entre duas versões: nenhuma compra guardada tem duas versões ainda. Vem com dias de coleta.
- Nomes de coluna de ata diferem entre as duas APIs do PNCP: valem os da rota canônica.
