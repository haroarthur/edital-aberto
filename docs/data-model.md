# Modelo de dados e metadados

1. **Identidade.** Cada registro usa a chave do próprio PNCP sob o seu dono: tipo, dono e chave de origem. A compra é a raiz, pelo número de controle completo. A ata acrescenta seu sequencial ao número da compra; o contrato tem número próprio com o marcador 2 e se liga pelo `numeroControlePncpCompra`. Item, resultado, termo e documento usam o sequencial no dono; o evento do histórico usa o hash do conteúdo. O CNPJ tem 14 caracteres, e os 12 primeiros podem ser letras. Número de exibição, rótulo e nome de arquivo nunca são chaves.

2. **Fato e tempo.** O registro do PNCP é guardado como veio, endereçado por SHA-256. Cada mudança é uma linha do histórico com dois relógios: o instante do PNCP e o instante da observação. Revisão é o conteúdo novo de um registro; edição é o retrato imutável do acervo inteiro, ligado à anterior pelo hash.

3. **Dedução é vista.** O que o PNCP não declara, como elegibilidade, totais, tema e comparação, deriva de uma edição fixada. Leva regra e entradas, pode ser refeito e nunca vira fato de origem nem fronteira de arquivo.

4. **Partição.** Um arquivo só se divide por valor que sai de um campo do PNCP, é único por aviso e não muda quando os dados crescem ou as regras mudam. Hoje são a UF de `unidadeOrgao.ufSigla` e o mês de `dataPublicacaoPncp`. A divisão por tamanho é paginação, não partição.

5. **Metadados.** Descreva quatro níveis: o acervo, a edição, os arquivos e tabelas, e a citação de cada registro. Cada formato tem versão própria.

## Descritores de uma edição

Depois do [exemplo de Sergipe](../README.md), use `edital-aberto edicoes saida/acervo exportar copia --edicao "$ATE"` com uma pasta nova. Para consultar a edição anterior, troque `ATE` por `DE` e escolha outra pasta. Sem `--edicao`, o exportador lê o ponteiro atual uma vez. A cópia inclui apenas a cadeia até a edição escolhida. O exportador confere a cópia antes de entregar os arquivos.

- `datapackage.json` segue o [Data Package 2](https://datapackage.org/standard/data-package/). `id` é o SHA-256 do manifesto escolhido. `version` identifica o formato do descritor do Edital Aberto. Cada recurso representa uma parte Parquet e informa a tabela, a geração, a edição de origem, `versaoParquet`, o caminho relativo, o tamanho em bytes e `hash` com prefixo `sha256:`. O [Table Schema](https://datapackage.org/standard/table-schema/) descreve as colunas e a chave **da parte**. Leia `estado` em ordem crescente de geração: cada linha substitui ou remove o valor anterior da mesma chave. O campo `conteudos.json` é texto, não uma seleção de campos do PNCP.
- `dataset.jsonld` descreve a edição como [Dataset](https://schema.org/Dataset) de uma série [DCAT 3](https://www.w3.org/TR/vocab-dcat-3/). `dct:conformsTo` identifica o descritor 1. O hash da edição identifica a versão do acervo. Cada `dcat:previousVersion` aponta para o identificador da edição anterior. A primeira não tem esse campo. A exportação inclui os nós ancestrais em `@included`. A distribuição mantém os termos em `DATA.md`; a exportação conserva o nome `DADOS.md` do descritor 1. Só o nó do código indica a licença MIT.
- `dossie-1.schema.json` descreve o [dossiê e a comparação](architecture.md#contrato-json-1). `catalogo-2.schema.json` descreve o [ponteiro e os objetos estáticos](catalog.md#contrato-dos-arquivos), inclusive a evidência do dossiê. Cada `$id` identifica o formato e sua versão. Os dois seguem JSON Schema 2020-12 e resolvem as referências internamente. Validar a estrutura não confirma hashes, vínculos ou cálculos. Para isso use `edital-aberto verificar`.

O catálogo grava os mesmos esquemas, os termos e a descrição da edição em sua raiz. O HTML incorpora o JSON-LD com o vínculo imediato, sem carregar todos os ancestrais nem as partes Parquet. A cobertura usa as UFs conhecidas e as datas mínima e máxima de publicação das compras, não as datas dos contratos ou do replay. Sem UF ou data válida, o descritor omite a respectiva cobertura. Uma UF desconhecida não elimina o aviso. O intervalo não garante uma coleta completa.

Os descritores são vistas da edição, não entradas para a próxima coleta. `restaurar` confere o histórico e cria uma pasta de trabalho sem essas vistas. Para atualizar os descritores depois de um novo lote, exporte a nova edição e gere novamente o catálogo.
