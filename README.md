# Edital Aberto

Histórico verificável de contratações do Portal Nacional de Contratações Públicas (PNCP), estruturado em arquivos Parquet e consultado localmente por MCP.

## Uso local

Use Python 3.13 ou 3.14 em macOS ou Linux:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
```

Para extrair documentos, instale também os leitores com `python -m pip install '.[documents]'`. O OCR usa o Tesseract.

Os comandos principais do pacote são:

- `edital-aberto collect` e `edital-aberto join-day`: coletam respostas do PNCP e fecham cada dia em Parquet.
- `tables`: gera e atualiza as tabelas derivadas em Parquet a partir das respostas gravadas.
- `mcp`: inicia o servidor MCP local em stdio para consultar as tabelas publicadas.
- `edital-aberto documents`: extrai o texto das páginas de documentos publicados.

Para gerar as tabelas de exemplo a partir das capturas salvas em `tests/fixtures/pncp/live/sergipe-five.jsonl`:

```sh
python scripts/replay_tables.py saida
```

## Coletar alterações e fechar um dia

`collect` faz consultas reais ao PNCP. Use a mesma pasta e a mesma data inicial nas execuções seguintes. Por padrão, lê até ontem no horário de Brasília. `--seconds` reserva o tempo da execução, incluindo as esperas da API.

```sh
edital-aberto collect acervo --since AAAA-MM-DD --seconds 3000
edital-aberto join-day acervo AAAA-MM-DD
```

Confira a diferença entre o total do PNCP e a contagem distinta em `lists`, e a idade em segundos do trabalho pendente em `backlog`. `linked_lists_waiting_for` mostra as listas de contratações ainda incompletas; a coleta de contratos e atas só começa quando esse campo fica vazio. O coletor escreve as respostas novas em `staged`, o progresso privado em `state.json` e o uso de recursos ao lado das respostas. Um original de documento não é baixado pelo coletor.

`join-day` junta as respostas locais da data informada em `responses/AAAA/MM/DD.parquet`, sem mudar um arquivo já fechado. Só junte o dia quando tiver conferido as listas e o trabalho aberto. A coleta posterior grava em uma data ainda não fechada. Não execute `collect` e `join-day` simultaneamente na mesma pasta.
## Contribuir

Com o ambiente ativo, o comando `openssl` disponível e Node.js 22 ou posterior:

```sh
python -m pip install -e '.[test]'
python -m pytest
node --test tests/test_mcpb.mjs
```

- [Visão](VISION.md)
- Especificações: [produto](specs/product.md), [arquitetura](specs/architecture.md), [coleta e registro](specs/collection.md), [documentos](specs/documents.md) e [consulta local por MCP](specs/mcp.md)
- [Licença MIT do código](LICENSE), [dependências](DEPENDENCIES.md) e [termos e origem dos dados](DATA.md)
