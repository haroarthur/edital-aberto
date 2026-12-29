# Edital Aberto

Histórico verificável de contratações do Portal Nacional de Contratações Públicas (PNCP), publicado em um banco DuckLake e consultado localmente por MCP.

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
- `tables`: gera e atualiza o banco DuckLake (`edital.ducklake` e `data/`) a partir das respostas gravadas.
- `mcp`: inicia o servidor MCP local em stdio para consultar as tabelas publicadas.
- `edital-aberto documents`: extrai o texto das páginas de documentos publicados.

Para gerar as tabelas de exemplo a partir das capturas salvas em `tests/fixtures/pncp/live/sergipe-five.jsonl`:

```sh
python scripts/replay_tables.py saida
```

## Coletar alterações e fechar um dia

`collect` faz consultas reais ao PNCP. Use a mesma pasta em todas as execuções. Por padrão, lê até ontem no horário de Brasília; na primeira, o acervo começa nesse dia, ou no de `--day`. `--seconds` reserva o tempo da execução, incluindo as esperas da API.

```sh
edital-aberto collect acervo --seconds 3000 > relatorio.json
edital-aberto join-day acervo AAAA-MM-DD
tables acervo/public --day acervo/responses/AAAA/MM/DD.parquet --report relatorio.json
```

Em `lists` e `comparisons`, `traversed` diz se todas as páginas foram lidas e `verified`, se os registros cobrem o total do PNCP; o que faltou fica em `gaps`. `backlog` mostra o trabalho pendente e a idade dele em segundos, e `usage`, o que a execução gastou. `linked_lists_waiting_for` mostra as listas de contratações ainda incompletas; a coleta de contratos e atas só começa quando esse campo fica vazio. O coletor escreve as respostas novas em `staged` e o progresso privado em `state.json`, e lê de `public` o que o acervo já tem. Um original de documento não é baixado pelo coletor.

`join-day` junta as respostas locais da data informada em `responses/AAAA/MM/DD.parquet`, sem mudar um arquivo já fechado. Junte o dia quando `ready_to_join` for verdadeiro: as listas dele estão lidas e as contratações abertas, em dia. A coleta posterior grava em uma data ainda não fechada. Os dois comandos não rodam ao mesmo tempo na mesma pasta. Guarde a saída da execução de `collect` em que `ready_to_join` ficou verdadeiro e passe-a em `--report` para que as listas incompletas declaradas entrem no banco (`edital.ducklake`) e apareçam nas respostas do MCP. `tables` publica o dia em `acervo/public`, e a coleta seguinte já o lê de lá.

## Coleta agendada

O fluxo `.github/workflows/coleta.yml` roda a coleta de hora em hora. O job de coleta só inicia quando a variável `HF_OWNER` do repositório tem valor e usa o segredo `HF_TOKEN` para acessar o Hugging Face.

O mesmo comando roda em macOS ou Linux com `python -m pip install '.[daily]'`, libarchive e Tesseract com português e OSD. Com `HF_TOKEN` fornecido pelo gerenciador de segredos, use uma pasta de trabalho vazia e a conta que guarda o acervo:

```sh
python -m edital_aberto.daily trabalho --store hf:CONTA
```

O comando restaura o último estado gravado e faz chamadas reais ao PNCP. Só uma execução pode escrever no mesmo acervo por vez, mesmo que as execuções estejam em máquinas diferentes. Para testar sem gravar no Hugging Face, use `--store acervo`; o comando ainda consulta o PNCP. Veja [o que a coleta faz](specs/collection.md#escolhas-atuais).

Para agendar a coleta uma vez por dia no macOS com `launchd`, guarde o token do Hugging Face em um arquivo legível só pelo seu usuário (`chmod 600`), copie `examples/com.edital-aberto.collect.plist` para `~/Library/LaunchAgents/`, preencha `/caminho` e `CONTA` e carregue o agente:

```sh
mkdir -p "/caminho/logs"
launchctl bootstrap "gui/$(id -u)" ~/Library/LaunchAgents/com.edital-aberto.collect.plist
```

O `launchd` executa o agente uma vez por dia às 6h17 sob `caffeinate -i` com `--seconds 86400 --no-documents` (trabalha em turnos de até 45 minutos, salvando o estado a cada turno e publicando o dia assim que fecha, até terminar ou chegar a manutenção das 4h de Brasília, cerca de 15 horas em um dia útil; fechar a tampa do Mac ainda pausa a execução). A leitura e o OCR nacional de documentos ficam pausados, e os editais abertos e os registros atualizam uma vez por dia. Os arquivos citados em dias coletados com `--no-documents` não entram na fila de leitura e a coleta agendada não volta a buscá-los sozinha; o registro guarda as listas de arquivos, e `edital-aberto documents` pode lê-los do registro para uma pasta local. Não rode o comando manual contra a mesma conta enquanto o agente estiver carregado, e use `launchctl kickstart "gui/$(id -u)/com.edital-aberto.collect"` se precisar disparar uma execução extra. Após atualizar o código, repita `python -m pip install '.[daily]'` com o Python do agente. Para conferir o estado, use `launchctl print "gui/$(id -u)/com.edital-aberto.collect"`; para remover, use `launchctl bootout "gui/$(id -u)" ~/Library/LaunchAgents/com.edital-aberto.collect.plist`.

## Contribuir

Com o ambiente ativo, o comando `openssl`, a libarchive e o Tesseract com português e OSD disponíveis (no macOS, `brew install tesseract tesseract-lang`; no Ubuntu, os pacotes `libarchive13t64`, `tesseract-ocr-por` e `tesseract-ocr-osd`):

```sh
python -m pip install -e '.[test]'
python -m pytest -n auto
```

Para verificar também o pacote MCPB, a extensão do Claude Desktop, instale [Node.js](https://nodejs.org/) 22 ou posterior e [uv](https://docs.astral.sh/uv/). A verificação monta o pacote e um acervo de exemplo em `build/`, e usa a internet:

```sh
npm install --no-package-lock --ignore-scripts
python scripts/build_mcpb.py build/edital-aberto.mcpb
python scripts/replay_tables.py build/fixture
node tests/test_mcpb.mjs build/edital-aberto.mcpb build/fixture/derived/public
```

- [Visão](VISION.md)
- [Especificações](specs/README.md)
- [Licença MIT do código](LICENSE), [dependências](DEPENDENCIES.md) e [termos e origem dos dados](DATA.md)
