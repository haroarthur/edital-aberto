# Avisos de dependências

O Edital Aberto não distribui cópias das dependências. O arquivo `pyproject.toml` lista os pacotes Python instalados separadamente. Cada distribuição conserva suas próprias licenças e avisos:

| Pacote | Uso | Licença da distribuição |
| --- | --- | --- |
| [setuptools](https://pypi.org/project/setuptools/) | Construir a distribuição | MIT |
| [Node.js](https://nodejs.org/) | Testes do leitor estático, sem pacotes adicionais | MIT e avisos da distribuição |
| [PyArrow](https://pypi.org/project/pyarrow/) | Ler e gravar Parquet | Apache-2.0; consulte `LICENSE.txt` e `NOTICE.txt` na distribuição, inclusive para componentes incorporados |
| [pytest](https://pypi.org/project/pytest/) | Executar testes | MIT |
| [jsonschema](https://pypi.org/project/jsonschema/) | Validar os formatos do dossiê e do catálogo nos testes | MIT |
| [attrs](https://pypi.org/project/attrs/), [jsonschema-specifications](https://pypi.org/project/jsonschema-specifications/), [referencing](https://pypi.org/project/referencing/) e [rpds-py](https://pypi.org/project/rpds-py/) | Dependências do jsonschema | MIT |
| [iniconfig](https://pypi.org/project/iniconfig/) e [pluggy](https://pypi.org/project/pluggy/) | Dependências do pytest | MIT |
| [packaging](https://pypi.org/project/packaging/) | Dependência do pytest | Apache-2.0 ou BSD-2-Clause |
| [Pygments](https://pypi.org/project/Pygments/) | Dependência de versões recentes do pytest | BSD-2-Clause |

O cliente `edital_aberto.coleta.pncp` usa a biblioteca padrão do Python. A licença MIT deste projeto não substitui as licenças do Python ou de seus pacotes.
