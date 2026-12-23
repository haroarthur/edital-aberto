# Avisos de dependências

O Edital Aberto não distribui cópias das dependências. O arquivo `pyproject.toml` lista os pacotes Python instalados separadamente. Cada distribuição conserva suas próprias licenças e avisos:

| Pacote | Uso | Licença da distribuição |
| --- | --- | --- |
| [setuptools](https://pypi.org/project/setuptools/) | Construir a distribuição | MIT |
| [DuckDB](https://duckdb.org/) | Gravar e ler as respostas em Parquet | MIT |
| [SQLite](https://sqlite.org/) (via `sqlite3` do Python) | Armazenar capturas, observações e o modelo local | Domínio público |
| [Node.js](https://nodejs.org/) | Testes do leitor estático, sem pacotes adicionais | MIT e avisos da distribuição |
| [pytest](https://pypi.org/project/pytest/) | Executar testes | MIT |
| [OpenSSL](https://www.openssl.org/) | Gerar um certificado temporário para o teste TLS local | Apache-2.0 nas versões atuais |
| [iniconfig](https://pypi.org/project/iniconfig/) e [pluggy](https://pypi.org/project/pluggy/) | Dependências do pytest | MIT |
| [packaging](https://pypi.org/project/packaging/) | Dependência do pytest | Apache-2.0 ou BSD-2-Clause |
| [Pygments](https://pypi.org/project/Pygments/) | Dependência de versões recentes do pytest | BSD-2-Clause |

O cliente `edital_aberto.pncp.client` usa a biblioteca padrão do Python. A licença MIT deste projeto não substitui as licenças do Python ou de seus pacotes.
