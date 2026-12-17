# Coletor de metadados do PNCP

Grava Parquet (zstd 9), um arquivo por mês de publicação e tabela, em `<saida>/<tabela>/AAAA-MM.parquet`.
Tabelas: `contratacao`, `contratacao_versao` (só quando o hash muda), `item`, `resultado`, `ata`, `contrato`
(`valor_atual_derivado` = valor inicial + termos), `termo`, `evento_historico`, `documento`
(`visto_em` é a primeira vez vista; documento que some vira `ativo=false` com `sumiu_em`, nunca é apagado).

    pip install -r coletor/requirements.txt
    python coletor/coleta.py --saida dados --estado coletor/estado.json --uf SE --de 20260916 --ate 20261215
    pytest tests

Sem `--de`, retoma da data de `estado.json`; sem `--ate`, vai até ontem (D+1). A listagem usa
`/contratacoes/atualizacao`; as contratações com propostas abertas (`/contratacoes/proposta`) têm
histórico e arquivos recoletados a cada rodada (`--sem-abertas` desliga). O workflow
`.github/workflows/coleta-diaria.yml` ainda não rodou em runner real: precisa do secret `HF_TOKEN` e da
variável `HF_DATASET`.
