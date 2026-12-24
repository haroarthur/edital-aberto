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

- `tables`: gera e atualiza as tabelas derivadas em Parquet a partir das respostas gravadas.
- `mcp`: inicia o servidor MCP local em stdio para consultar as tabelas publicadas.
- `edital-aberto documents`: extrai o texto das páginas de documentos publicados.

Para gerar as tabelas de exemplo a partir das capturas salvas em `tests/fixtures/pncp/live/sergipe-five.jsonl`:

```sh
python scripts/replay_tables.py saida
```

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
