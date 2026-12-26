# Avisos de dependências

O pacote Python instala suas dependências separadamente. A extensão MCP declara suas dependências em `pyproject.toml` para o runtime `uv` do assistente instalar o Python e as bibliotecas na máquina de quem usa. Cada distribuição conserva suas próprias licenças e avisos:

| Pacote | Uso | Licença da distribuição |
| --- | --- | --- |
| [setuptools](https://pypi.org/project/setuptools/) | Construir a distribuição | MIT |
| [Node.js](https://nodejs.org/) | Testes da extensão MCP | MIT e avisos da distribuição |
| [MCPB](https://www.npmjs.com/package/@anthropic-ai/mcpb) e [SDK do MCP](https://www.npmjs.com/package/@modelcontextprotocol/sdk) | Abrir o pacote MCPB e consultá-lo no teste | MIT |
| [uv](https://docs.astral.sh/uv/) | Rodar o pacote MCPB | Apache-2.0 ou MIT |
| [DuckDB](https://duckdb.org/) | Derivar e ler o banco DuckLake (baixa na primeira execução as extensões oficiais `ducklake` e `httpfs`, sob licença MIT) | MIT |
| [tzdata](https://pypi.org/project/tzdata/) | Fuso horário da coleta e do acervo | Apache-2.0 |
| [Python](https://www.python.org/) | Runtime do pacote e da extensão | PSF |
| [pytest](https://pypi.org/project/pytest/) | Executar testes | MIT |
| [pytest-xdist](https://pypi.org/project/pytest-xdist/) e [execnet](https://pypi.org/project/execnet/) | Executar os testes em paralelo | MIT |
| [OpenSSL](https://www.openssl.org/) | Gerar um certificado temporário para o teste TLS local | Apache-2.0 nas versões atuais |
| [iniconfig](https://pypi.org/project/iniconfig/) e [pluggy](https://pypi.org/project/pluggy/) | Dependências do pytest | MIT |
| [packaging](https://pypi.org/project/packaging/) | Dependência do pytest | Apache-2.0 ou BSD-2-Clause |
| [Pygments](https://pypi.org/project/Pygments/) | Dependência de versões recentes do pytest | BSD-2-Clause |

O cliente `edital_aberto.pncp.client` usa a biblioteca padrão do Python. A licença MIT deste projeto não substitui as licenças do Python ou de seus pacotes.

O extra `documents` acrescenta leitores instalados separadamente:

| Pacote | Uso | Licença da distribuição |
| --- | --- | --- |
| [pypdfium2](https://pypi.org/project/pypdfium2/) | Texto e imagem das páginas PDF | Apache-2.0 ou BSD-3-Clause; PDFium e componentes com avisos próprios |
| [Pillow](https://pypi.org/project/pillow/) | Imagem enviada ao OCR | HPND |
| [Apache Arrow](https://pypi.org/project/pyarrow/) | Ler respostas em Parquet | Apache-2.0 |
| [libarchive-c](https://pypi.org/project/libarchive-c/) e [libarchive](https://www.libarchive.org/) | Abrir compactados | CC0-1.0 e BSD-2-Clause |
| [defusedxml](https://pypi.org/project/defusedxml/) | Ler XML dos documentos de escritório | PSF-2.0 |
| [openpyxl](https://pypi.org/project/openpyxl/) e [xlrd](https://pypi.org/project/xlrd/) | Ler XLSX e XLS | MIT e BSD-3-Clause |
| [Tesseract](https://github.com/tesseract-ocr/tesseract) e [dados de idioma](https://github.com/tesseract-ocr/tessdata_fast) | OCR de páginas sem texto | Apache-2.0 |

O extra `daily`, da execução de hora em hora, acrescenta:

| Pacote | Uso | Licença da distribuição |
| --- | --- | --- |
| [huggingface_hub](https://pypi.org/project/huggingface_hub/) | Guardar o registro, as tabelas e o estado no Hugging Face | Apache-2.0 |
