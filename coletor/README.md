# Coletor de metadados do PNCP

Para novos lotes de descoberta, histórico e recuperação, consulte o [contrato de edições verificadas](../docs/historico.md).
O comando abaixo é o coletor anterior; seu Parquet mensal e seu estado não são uma edição verificada.

Grava Parquet (zstd 9), um arquivo por mês de publicação e tabela, em `<saida>/<tabela>/AAAA-MM.parquet`.
Tabelas: `contratacao`, `contratacao_versao` (só quando o hash muda), `item`, `resultado`, `ata`, `contrato`
(`valor_atual_derivado` = valor inicial + termos), `termo`, `evento_historico`, `documento`
(`visto_em` é a primeira vez vista; documento que some vira `ativo=false` com `sumiu_em`, nunca é apagado).

Para conferir os comandos e testes sem rede, siga o [guia da edição de código](../README.md).

Os exemplos abaixo consultam o PNCP e escrevem arquivos locais. Execute-os apenas quando quiser coletar:

```sh
# Carga inicial pela data de publicação.
python coletor/coleta.py --saida dados --estado dados/estado.json --uf SE --rota publicacao --de 20260916 --ate 20261215
# Consulta por atualização, retomando de estado.json.
python coletor/coleta.py --saida dados --estado dados/estado.json --uf SE
```

Sem `--de`, retoma de `proxima_data` em `estado.json`; sem `--ate`, vai até ontem no horário de Brasília.
As contratações com propostas abertas (`/contratacoes/proposta`) têm histórico e arquivos recoletados uma
vez por dia (`--sem-abertas` desliga). Só essa listagem decide `aberta`: a que sai dela passa a `aberta=false`.

## Quando o PNCP cai

O PNCP às vezes responde 5xx por minutos sem aviso. `scripts/pncp.py` repete 429, 5xx e falhas de rede
por cerca de 6 minutos, respeitando `Retry-After`, e registra corpo e cabeçalhos das respostas de erro em
`data/requests.jsonl`. Se uma unidade (uma janela de 7 dias de uma modalidade) ainda falha, o coletor faz
uma chamada de teste em cada API:

- API fora do ar: a rodada para com tudo que já foi coletado gravado, e a próxima execução retoma de
  `proxima_data`.
- API no ar: só aquela consulta falha, a unidade vai para `pendentes` e é refeita primeiro na rodada seguinte.

A edição de código não inclui agendamento nem publicação.
