# Avisos de dependências

O Edital Aberto não distribui cópias das dependências. O arquivo `coletor/requirements.txt` lista os pacotes Python instalados separadamente. Cada distribuição conserva suas próprias licenças e avisos:

| Pacote | Uso | Licença da distribuição |
| --- | --- | --- |
| [PyArrow](https://pypi.org/project/pyarrow/) | Ler e gravar Parquet | Apache-2.0; consulte `LICENSE.txt` e `NOTICE.txt` na distribuição, inclusive para componentes incorporados |
| [pytest](https://pypi.org/project/pytest/) | Executar testes | MIT |
| [iniconfig](https://pypi.org/project/iniconfig/) e [pluggy](https://pypi.org/project/pluggy/) | Dependências do pytest | MIT |
| [packaging](https://pypi.org/project/packaging/) | Dependência do pytest | Apache-2.0 ou BSD-2-Clause |
| [Pygments](https://pypi.org/project/Pygments/) | Dependência de versões recentes do pytest | BSD-2-Clause |

O cliente `scripts/pncp.py` usa a biblioteca padrão do Python. A licença MIT deste projeto não substitui as licenças do Python ou de seus pacotes.
