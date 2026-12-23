# Edital Aberto

Confira o que mudou em uma contratação do Portal Nacional de Contratações Públicas (PNCP), de onde veio cada valor e quais dados ainda faltam. O catálogo consulta o modelo local SQLite. O coletor nacional roda sob demanda e não publica arquivos.

## Primeira consulta sem rede

Use Python 3.13 ou posterior em macOS ou Linux. A instalação pode precisar de rede. O exemplo usa somente respostas salvas e um trecho de página já identificado. Não requer conta, chave nem consulta ao PNCP.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
edital-aberto exemplo examples/sergipe saida
python -m http.server 8000 --bind 127.0.0.1 --directory saida/site
```

Com o pacote instalado, `edital-aberto exemplo saida` também funciona fora do repositório. Use um destino novo ao repetir o exemplo. O comando grava `saida/acervo.sqlite3` e informa `de` e `ate`, os hashes que identificam os cortes de observação do catálogo. As datas de observação indicam a ordem do ensaio, não a data de publicação no PNCP.

1. Abra <http://127.0.0.1:8000>. Escolha `SE` e `09/2026`. Busque `Boquim` e abra o histórico de `11270608000152-1-000007/2026`.
2. Em **O que mudou**, confira os contratos 13 e 14. **Ver fonte** mostra o registro, a revisão, a captura e o caminho JSON. Compare R$ 135,10 informados com R$ 110,00 nos três resultados disponíveis. **O que falta** explica por que não se pode atribuir a diferença ao item 8026034.
3. Baixe a comparação JSON. Busque `4/2026` para ver quatro avisos. Use `Pinhão` no filtro de município para ver só um. Use o controle completo para identificar uma compra.
4. Limpe o filtro de município. Busque `8/2026` para abrir a página 1 do documento 26 de Aracaju. Procure `Cumbe` para conferir retificações sem valores. Para Pedrinhas, escolha `UF não informada`, `11/2026` e `13098736000196-1-000136/2025`. A amostra só traz a referência da compra, o contrato e sete termos. O cálculo não altera o valor publicado.

Encerre o servidor com `Ctrl+C`. Os links oficiais levam ao PNCP e exigem rede. Copie os hashes do exemplo para `DE` e `ATE` para repetir a comparação local:

```sh
edital-aberto comparar saida/acervo.sqlite3 '11270608000152-1-000007/2026' "$DE" "$ATE"
edital-aberto reconstruir saida/acervo.sqlite3 outra.sqlite3
```

A reconstrução lê os lotes, as capturas e seus hashes. Ela não lê as tabelas derivadas nem chama o PNCP. Esse comando trabalha apenas com o banco ou as capturas do catálogo.

## Consultar uma contratação na API pública

`ingerir` faz consultas reais. Informe um ou mais controles completos. O limite padrão é 499 tentativas por comando. Use `--limite` para alterar o teto. O cliente espera entre chamadas e não baixa o conteúdo dos documentos. Uma resposta indisponível não apaga registros anteriores. O comando informa o número de tentativas e as classes de resposta. Um erro, uma resposta inválida ou uma consulta não feita volta com código diferente de zero, sem apagar as capturas salvas.

O cliente usa `https://www.pncp.gov.br` enquanto o certificado da origem sem `www` não cobre `pncp.gov.br`. Se a verificação do certificado falhar, o comando registra a tentativa e encerra sem fazer novas chamadas. A verificação TLS permanece ativa.

```sh
edital-aberto ingerir consulta.sqlite3 '11270608000152-1-000007/2026' --limite 120
edital-aberto congelar consulta.sqlite3 > capturas.jsonl
edital-aberto reconstruir capturas.jsonl restaurada.sqlite3 --capturas
sqlite3 -header consulta.sqlite3 < docs/stage-one.sql
edital-aberto catalogo consulta.sqlite3 site-consulta
```

Veja o [esquema e o dicionário](docs/data-model.md) para interpretar valores e lacunas antes de comparar as consultas.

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
raiz=$(mktemp -d)
python tests/test_catalog.py "$raiz/replay"
CATALOG_REPLAY="$raiz/replay" node --test tests/catalog.test.mjs
rm -rf "$raiz"
```

- [Visão](VISION.md) e [arquitetura do pacote](docs/architecture.md)
- Especificações do produto e da implementação: [produto](specs/product.md), [arquitetura](specs/architecture.md) e [coleta e registro](specs/collection.md)
- [Histórico observado](docs/history.md) e [catálogo estático](docs/catalog.md)
- [Licença MIT do código](LICENSE), [dependências](DEPENDENCIES.md) e [termos e origem dos dados](DATA.md)
