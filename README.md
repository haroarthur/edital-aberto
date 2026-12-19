# Edital Aberto

Confira o que mudou em uma contratação do Portal Nacional de Contratações Públicas (PNCP), de onde veio cada valor e quais dados ainda faltam. O catálogo e a linha de comando usam o mesmo dossiê. Esta versão funciona localmente. Não opera uma coleta nacional nem publica arquivos.

## Primeira consulta sem rede

Na raiz da distribuição, use Python 3.13 ou posterior em macOS ou Linux. A instalação pode precisar de acesso ao repositório de pacotes. O exemplo usa apenas respostas salvas e um trecho de página já identificado. Não requer conta, chaves nem uma chamada ao PNCP.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
edital-aberto exemplo exemplos/sergipe saida
python -m http.server 8000 --bind 127.0.0.1 --directory saida/site
```

Com a distribuição instalada, `edital-aberto exemplo saida` também funciona fora da árvore de código. O comando mostra os hashes `de` e `ate` das duas edições do replay. A data de observação indica a ordem do ensaio, não a data de captura ou de publicação no PNCP.

1. Abra <http://127.0.0.1:8000>. Escolha `SE` e `09/2026`. Busque `Boquim` e abra o histórico de `11270608000152-1-000007/2026`.
2. Em **O que mudou**, confira os contratos 13 e 14. A compra não mudou. Use **Ver fonte** para conferir o registro e a revisão. Compare o total homologado de R$ 135,10 com R$ 110,00 nos três resultados disponíveis. **O que falta** explica por que não se pode atribuir o saldo ao item 8026034.
3. Baixe a comparação JSON. Limpe os filtros e procure `4/2026`. Há quatro avisos, incluindo a compra de Boquim com número 04. Filtre pelo município `Pinhão` para ver apenas um. Use o ID completo para identificar uma compra.
4. Limpe o município e busque `8/2026` para ler a página 1 do documento 26 de Aracaju. Procure `Cumbe` para conferir retificações sem valores. Para Pedrinhas, escolha `UF não informada`, `11/2026` e o ID `13098736000196-1-000136/2025`. A amostra só traz o ID e a data de publicação da compra. O contrato identifica o município. Os sete termos produzem um cálculo, não uma atualização do valor publicado.

Encerre o servidor com `Ctrl+C`. Um link para a fonte oficial leva ao PNCP e requer rede. Para repetir a comparação sem abrir a fonte, copie os dois hashes indicados pelo exemplo para `DE` e `ATE`:

```sh
aviso='11270608000152-1-000007/2026'
edital-aberto dossie saida/acervo "$aviso" "$ATE" > dossie.json
edital-aberto comparar saida/acervo "$aviso" "$DE" "$ATE" > comparacao.json
edital-aberto edicoes saida/acervo exportar copia --edicao "$ATE"
edital-aberto edicoes copia restaurar restaurada
edital-aberto verificar restaurada comparacao.json
edital-aberto verificar restaurada dossie.json
```

Use o arquivo baixado no lugar de `comparacao.json` para conferir a saída do navegador. O verificador refaz a comparação ou o dossiê completo a partir do Parquet e recusa alterações. O SHA-256 detecta mudanças nos bytes. Não autentica a fonte nem assegura que todas as mudanças foram observadas.

A cópia contém `datapackage.json` para ler as partes Parquet, `dataset.jsonld` para identificar a edição e dois esquemas JSON. O catálogo inclui a mesma descrição no HTML, sem baixar o histórico. Veja [como usar os metadados](docs/modelo-de-dados.md#descritores-de-uma-edição).

## Contribuir

Na raiz, com o ambiente ativo e Node.js 22 ou posterior:

```sh
python -m pip install -e '.[testes]'
python -m pytest
raiz=$(mktemp -d)
python tests/test_catalogo.py "$raiz/replay"
CATALOGO_REPLAY="$raiz/replay" node --test tests/catalogo.test.mjs
rm -rf "$raiz"
```

- [Visão](VISION.md) e [arquitetura e contrato do dossiê](docs/arquitetura.md)
- [Histórico e recuperação](docs/historico.md), [catálogo estático](docs/catalogo.md) e [compatibilidade mensal](docs/mensal.md)
- [Licença MIT do código](LICENSE), [dependências](DEPENDENCIAS.md) e [termos e origem dos dados](DADOS.md)
