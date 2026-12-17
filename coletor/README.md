# Coletor de metadados do PNCP

Grava Parquet (zstd 9), um arquivo por mês de publicação e tabela, em `<saida>/<tabela>/AAAA-MM.parquet`.
Tabelas: `contratacao`, `contratacao_versao` (só quando o hash muda), `item`, `resultado`, `ata`, `contrato`
(`valor_atual_derivado` = valor inicial + termos), `termo`, `evento_historico`, `documento`
(`visto_em` é a primeira vez vista; documento que some vira `ativo=false` com `sumiu_em`, nunca é apagado).

    pip install -r coletor/requirements.txt
    # carga inicial (por publicação: /atualizacao de dias antigos estoura o tempo do servidor)
    python coletor/coleta.py --saida dados --estado coletor/estado.json --uf SE --rota publicacao --de 20260916 --ate 20261215
    # rodada diária D+1 (por atualização), retomando de estado.json
    python coletor/coleta.py --saida dados --estado coletor/estado.json --uf SE
    pytest tests

Sem `--de`, retoma de `proxima_data` em `estado.json`; sem `--ate`, vai até ontem no horário de Brasília.
As contratações com propostas abertas (`/contratacoes/proposta`) têm histórico e arquivos recoletados uma
vez por dia (`--sem-abertas` desliga). Só essa listagem decide `aberta`: a que sai dela passa a `aberta=false`.

## Quando o PNCP cai

O PNCP às vezes responde 5xx por minutos sem aviso. `scripts/pncp.py` repete 429, 5xx e falhas de rede
por cerca de 6 minutos, respeitando `Retry-After`, e registra corpo e cabeçalhos das respostas de erro em
`data/requests.jsonl`. Se uma unidade (uma janela de 7 dias de uma modalidade) ainda falha, o coletor faz
uma chamada de teste em cada API:

- API fora do ar: a rodada para com tudo que já foi coletado gravado, e a próxima execução retoma de
  `proxima_data`. O workflow roda de hora em hora; quando não há trabalho, encerra sem chamar a API.
- API no ar: só aquela consulta falha, a unidade vai para `pendentes` e é refeita primeiro na rodada seguinte.

O workflow `.github/workflows/coleta-diaria.yml` ainda não rodou em runner real: precisa do secret
`HF_TOKEN` e da variável `HF_DATASET`.
