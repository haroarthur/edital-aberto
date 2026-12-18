# Edital Aberto

O coletor lê metadados do Portal Nacional de Contratações Públicas (PNCP) e os grava em Parquet. Esta edição de código inclui o coletor, seu cliente da API e os testes. Não inclui um catálogo, uma edição de dados de produção, um leitor de anexos ou automação de coleta e publicação.

## Conferir sem coletar

Use Python 3.13 ou posterior em macOS ou Linux. A instalação das dependências pode precisar de internet. Depois de instalar, os dois últimos comandos funcionam sem rede, sem conta e sem credenciais:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r coletor/requirements.txt
python coletor/coleta.py --help
python -m pytest
```

O primeiro comando de verificação mostra as opções do coletor. Os testes usam respostas reais guardadas em `samples/`, incluindo a contratação de Boquim e um contrato com aditivos. Eles gravam Parquet em diretórios temporários, sem chamar o PNCP.

- [Visão do projeto](VISION.md)
- [Como o coletor funciona](coletor/README.md)
- [Licença MIT do código original](LICENSE)
- [Avisos de dependências](DEPENDENCIAS.md)
- [Fonte e termos dos dados do PNCP](DADOS.md)
