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

O fluxo `.github/workflows/coleta.yml` roda uma vez por dia, às 6h23 de Brasília, depois da manutenção do PNCP, e só começa quando o repositório tem a variável `HF_OWNER` e o segredo `HF_TOKEN`, de uma conta do Hugging Face. Ele lê o dia que fechou, por até 30 minutos, e o publica; a comparação mensal das listas fica para a coleta no seu computador. O GitHub pode atrasar ou pular uma execução, e a seguinte lê todos os dias desde o último fechado. Sem atividade no repositório por 60 dias, o GitHub desliga o agendamento, que volta pela aba Actions. Sem a conta, o mesmo comando roda com uma pasta: `python -m edital_aberto.daily trabalho --store acervo`, depois de `python -m pip install '.[daily]'`. Ele faz chamadas reais ao PNCP. O que ele faz está em [coleta](specs/collection.md#escolhas-atuais).

## Coleta no seu computador

A comparação mensal das listas e qualquer atraso maior rodam fora do GitHub, com o mesmo comando e o mesmo acervo do Hugging Face. A comparação avança uma fatia por dia em que roda e precisa de tantas fatias quanto o mês tem dias, então só acompanha o mês se a coleta no computador rodar quase todo dia. Só uma coleta pode rodar por vez em todo o projeto.

Com o ambiente de [Uso local](#uso-local) ativo dentro desta pasta, os leitores de documentos de [Contribuir](#contribuir) instalados, o [GitHub CLI](https://cli.github.com/) com login feito e o mesmo token de escrita do segredo `HF_TOKEN`:

```sh
python -m pip install '.[daily]'
export HF_TOKEN=seu_token
trap 'rm -rf "$trabalho"; exit 130' INT
while true; do
  hora=$(TZ=America/Sao_Paulo date +%H)
  if [ "$hora" -ge 4 ] && [ "$hora" -lt 9 ]; then sleep 600; continue; fi
  if [ "$(gh run list -w coleta.yml -s in_progress --json databaseId --jq length)$(gh run list -w coleta.yml -s queued --json databaseId --jq length)" != 00 ]; then sleep 600; continue; fi
  trabalho=$(mktemp -d)
  python -m edital_aberto.daily "$trabalho" --store "hf:CONTA" --seconds 3000
  rm -rf "$trabalho"
  sleep 60
done
```

Troque `CONTA` pelo valor de `HF_OWNER`. Cada volta trabalha até 50 minutos e começa de uma pasta vazia, como no GitHub. O laço espera entre 4h e 9h de Brasília, a manutenção do PNCP e a hora da execução do GitHub, e enquanto houver uma execução da Coleta em andamento ou na fila. `Ctrl+C` para o laço; a coleta em andamento guarda o que já leu.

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
