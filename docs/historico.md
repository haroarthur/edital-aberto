# Histórico observado e edições Parquet

Na operação normal, o histórico começa com a primeira varredura de propostas autorizada. Uma compra admitida continua no acervo quando sai da lista. A presença na lista, a situação da compra e a janela de propostas são fatos distintos. A elegibilidade é uma leitura derivada da situação e das datas do PNCP, não uma confirmação de que o órgão ainda aceita propostas.

`edital_aberto.edicoes` recebe respostas já salvas ou normalizadas pelo coletor. Não chama a rede, abre anexos, extrai texto, cria índices nem envia arquivos. A coleta nacional deve integrar este contrato em vez de publicar os arquivos mensais ou o estado do coletor anterior.

## Experimentar sem rede

Da raiz do projeto, com `edital-aberto` instalado:

```sh
loja=$(mktemp -d)
python - "$loja/boquim.json" <<'PY'
import sys
from pathlib import Path
from edital_aberto.historico import json_canonico, ler_json

origem = Path("samples/entidades/11270608000152-2026-7/contratacao.json")
compra = ler_json(origem.read_bytes())["data"]
corte = "2026-12-18T12:00:00-03:00"
horizonte = "2029-12-20"
nome = "replay-boquim"
lote = dict(id=nome, etapa="listas", anterior=None, cursor_anterior=None, cursor=nome,
            observado_em=corte, operacoes=[
    dict(acao="iniciar", varredura=nome, corte=corte, data_final=horizonte, modalidades=[6]),
    dict(acao="pagina", varredura=nome, uf="BR", modalidade=6, data_final=horizonte,
         pagina=1, paginas=1, tamanho=50, total=1, status_http=200,
         fonte="https://pncp.gov.br/api/consulta/v1/contratacoes/proposta", dados=[compra]),
    dict(acao="concluir", varredura=nome),
])
Path(sys.argv[1]).write_text(json_canonico(lote), encoding="utf-8")
PY
python -m edital_aberto.edicoes "$loja/dados" aplicar "$loja/boquim.json"
python -m edital_aberto.edicoes "$loja/dados" inspecionar catalogo --grupo '11270608000152-1-000007/2026'
python -m edital_aberto.edicoes "$loja/dados" verificar
python -m edital_aberto.edicoes "$loja/dados" exportar "$loja/copia"
python -m edital_aberto.edicoes "$loja/copia" restaurar "$loja/runner-vazio"
python -m edital_aberto.edicoes "$loja/runner-vazio" recibo
rm -rf "$loja"
```

O exemplo põe uma compra real salva em uma página reduzida para o replay. Não mede cobertura nacional nem afirma que a compra constava da lista no corte do exemplo. O catálogo já contém o ID, o objeto e a pendência de detalhes, embora nenhum enriquecimento tenha ocorrido.

## Entradas e pontos de retomada

Cada lote tem um `id` estável e próprio. Envie `anterior` com o SHA-256 da edição corrente e `cursor_anterior` com o cursor da etapa, ambos `null` no início correspondente. `cursor` é JSON opaco para a retomada, não uma declaração de cobertura. Use `observado_em` com data, hora e fuso, e `lacunas` para as limitações desta etapa. O limite de entrada é 64 MiB. Reenvie a mesma entrada após perda do recibo; o mesmo ID com conteúdo diferente falha.

| Etapa | Operações | Corte confirmado |
| --- | --- | --- |
| `listas` | `iniciar`, `pagina`, `concluir`, `abandonar` | Varredura comparável completa, sem divergência sem explicação |
| `compras`, `atas`, `contratos` | `pagina` de atualização e `observar` para sinalizar detalhes | Último dia da janela completa por escopo e etapa |
| `detalhes` | `referencia`, `observar`, `conjunto`, `retirar`, `detalhado`; única etapa que cria revisões das entidades | Recibo de trabalho e pendências por ID |
| `texto` | `pagina` ligada às versões do documento e da compra | Recibo de texto, independente de metadados |
| `indices` | `marcar` com `nome`, `versao` e `ate_geracao` | Geração verificada já coberta por cada índice |

### Descoberta e reconciliação

1. Informe `varredura`, `corte`, `data_final` (ISO `AAAA-MM-DD`) e todas as `modalidades` do recorte. Para a primeira comparação nacional, informe também as 27 `ufs`, inclusive `DF`. Para uma varredura só nacional, omita `ufs`. Avance o horizonte com `edital_aberto.coleta.limites.horizonte_propostas`; o formato da função é o da API (`AAAAMMDD`). Na primeira varredura autorizada, confirme se a API aceita o horizonte e se ele cobre credenciamentos longos.
2. Cada `pagina` inclui a área `uf` (`BR` ou a UF), a `modalidade`, o mesmo `data_final`, a `fonte`, `status_http`, `pagina` de base 1, `tamanho`, `paginas`, `total` e a lista `dados` sem projeção. O `observado_em` da página pode ser anterior ao do lote, desde que não anteceda o corte. Converta só respostas de sucesso; não converta 404, falha ou corpo inesperado em vazio.
3. O gravador exige páginas em sequência, contagens e tamanho estáveis, ausência de duplicatas e igualdade no replay de uma página. Pode gravar páginas de uma mesma partição em lotes diferentes. Só a partição completa admite os IDs; a compra entra com detalhes pendentes antes de qualquer dependência de texto ou índice.
4. `concluir` exige todas as partições. Use `vazias_confirmadas: [["BR", 6]]` só depois de verificar um vazio inesperado. A comparação preserva a união. Diferenças, IDs ambíguos e UFs não comparadas aparecem como lacunas e impedem inferir ausências. Uma varredura só nacional não dá baixa a uma compra vista apenas nas UFs na última varredura em que apareceu. Use `abandonar` com `motivo` para um recorte instável e repita em outra varredura. Ausência não apaga a compra nem prova revogação.

Relacione `corte` a um mesmo recorte operacional de curto intervalo, não à promessa de um snapshot transacional do PNCP. Não execute varreduras concorrentes do mesmo recorte. A concordância das listas não prova que todas as compras foram publicadas, nem detecta alterações revertidas entre leituras. A integração é responsável por afinar o recorte, reexaminar prazos e registrar lacunas após interrupções.

### Alterações, filhos e evidência

- As três rotas de atualização não dependem umas das outras. A operação `pagina` de um feed usa os mesmos campos de paginação, mais `janela`, `escopo`, `inicio`, `fim` (datas ISO inclusivas), `parametros` fixos do recorte e `fonte` sem número da página. Uma janela parcial grava apenas o que já foi visto. O corte só avança na última página válida, sem pular dias desde o último corte do escopo. Use intervalos sobrepostos e amplie a sobreposição quando houver atraso.
- No replay, `referencia` admite uma compra ainda não cadastrada. Informe `dados` com o `numeroControlePNCP` completo e os campos disponíveis, `fonte` com a origem do registro e `recorte` com o nome da amostra. O acervo guarda a referência com detalhes pendentes. Ela não confirma presença na lista de propostas nem substitui uma revisão da compra.
- Uma operação `observar` leva `tipo`, `fonte` e `dados` do registro original. O número completo do PNCP identifica compras, atas e contratos. O gravador lê os nomes de campo da Consulta e da Integração sem renomear o conteúdo de origem. Os resultados usam o sequencial no item dono. Para termos, use `dono: "contrato:<controle PNCP completo>"`. Outros filhos recebem `aviso` e o `dono` fornecido pela rota.
- Os três feeds sinalizam detalhes para compras já admitidas. Cada `sinal_feed` novo em `mudancas` aponta pelo `prova_sha256` ao registro original ou ao hash do vínculo retomado, sem criar uma revisão. Repita a mesma rota de detalhes para comparar os registros de uma entidade. Alternar entre a Consulta e o detalhe não indica mudança.
- Para uma ata ou um contrato cuja compra ainda não foi admitida, `pendente` guarda vínculo, instantes, rota e hash, não o registro completo. Se uma lista de propostas admitir a compra enquanto o sinal está pendente, o gravador reaproveita o sinal e pede detalhes. Uma varredura completa sem lacunas expira os vínculos ainda pendentes cuja primeira observação antecede o corte da varredura. Uma página isolada, uma varredura com lacunas ou a repetição de um feed não vence esses vínculos. O recibo conta `pendencias_expiradas` e, separadamente, `sem_vinculo` para registros sem ID de compra. Uma admissão posterior ainda pede detalhes. A expiração nunca remove uma compra já admitida.
- `conjunto` é uma lista **inteira e verificada** de filhos de um `tipo`, `aviso` e `dono` na etapa `detalhes`. Forneça `total`, `dados` e `fonte`. Uma consulta avulsa usa `observar` e não permite concluir exclusões. A retirada explícita usa `retirar` com `id_entidade` e `prova`, por exemplo o evento de exclusão. Não marque `detalhado` até terminar o trabalho daquele `gatilho_detalhes`; uma chegada posterior pode mudar a pendência.
- Registros originais ficam em `conteudos`, não na projeção tipada. Ausente, nulo, vazio e zero continuam distintos, e o JSON de origem mantém campos desconhecidos e valores numéricos decimais. Não entregue o envelope HTTP, o erro ou os cabeçalhos como se fossem campos da entidade. O código não filtra nomes ou demais campos do PNCP.
- Cada mudança tem `geracao`, `ordem`, `aviso`, `chave`, `observado_em`, `instante_pncp`, `fonte`, `anterior` e hash quando aplicável. A sequência A→B→A tem três mudanças e dois conteúdos. Se o adaptador passar `sobreposicao: true` para uma leitura de detalhe, o gravador distingue uma ocorrência cujo instante de fonte é estritamente anterior à versão corrente. Uma leitura direta sem essa indicação pode confirmar um retorno ao valor anterior.
- Texto recebe `aviso`, `revisao_compra`, `revisao_documento` e `dados` com `estado`, `parte` (vazia no PDF sem contêiner) e `localizador`. Uma página disponível também exige `sha256_original` e `fonte_original` da revisão. Se os bytes mudarem, grave nova revisão de `documento`, passando o novo `sha256_original` à operação `observar`. Nenhum original entra na edição. Um erro posterior não substitui `ultima_leitura`; o leitor deve olhar o `estado` antes de apresentar o trecho. Uma retirada mantém a citação histórica na revisão exata, sem reatribuir o original. A etapa de preparação decide quando um arquivo de licitante fica apenas como registro; `edital_aberto.edicoes` não processa seus bytes.

## Publicação, consumo e recuperação

O [catálogo estático opcional](catalogo.md) deriva resumos, partições e páginas autorizadas da mesma edição fixada. O navegador não baixa as partes Parquet.

`atual.json` contém o recibo apontando para um manifesto imutável em `manifestos/<edicao>.json`. Leia-o uma vez por sincronização ou consulta. O manifesto informa o esquema, predecessor, geração, recibo, tamanhos, contagens, hashes, cortes, lacunas, origem e marcas dos índices. Os dados de origem do PNCP não herdam a licença do código. As partes são Parquet Zstandard nível 9 com grupos de até 1.024 linhas e nomes pelo SHA-256. Ausência de arquivo de uma tabela em um manifesto significa que aquele lote não gravou linhas nela.

| Tabela | Leitura |
| --- | --- |
| `mudancas` | Ordene por `(geracao, ordem)` e filtre por `aviso`, `tipo` e `chave`. `anterior` nunca é uma chave de conteúdo. |
| `conteudos` | Busque `sha256` uma vez para resolver o JSON da revisão, prova ou página. |
| `estado` | Materialize a última linha por `(tabela, chave)` ao longo da cadeia da edição fixada. `valor = NULL` é uma remoção da projeção, não um apagamento retroativo. `tabela = 'catalogo'` é o catálogo atual, com `grupo` igual ao ID da compra. |

Resolva o índice e a citação contra a geração consultada. Se a marca de um índice ficar atrás dos metadados, restrinja os resultados a versões permitidas e sinalize o atraso; jamais bloqueie o catálogo na falta de índice. As partes e tabelas são o contrato público, não o cache `.estado.sqlite3`. A projeção atual reinicia do Parquet em uma pasta sem estado local.

A gravação lê e confirma os arquivos antes de verificar o ponteiro e gravá-lo por último. Um erro anterior deixa o recibo velho válido. Uma resposta perdida depois do ponteiro é verificada pelo mesmo ID do lote. `recuar <esperada> <destino>` exige que a edição ativa seja a esperada e o destino, um ancestral inteiramente verificado. Não remove nenhum arquivo. O recuo é administrativo: um leitor que fixou a edição posterior não deve segui-lo no meio de uma consulta.

`exportar` grava em uma pasta **nova**, sem copiar o cache nem arquivos inacessíveis a partir da edição ativa. `restaurar` lê a cópia independente, verifica a cadeia e grava uma nova pasta. Não usa o diretório original. Verifique a idade da cópia e repita o exercício antes de assumir um prazo de recuperação. No adaptador remoto, o coletor só deve retomar depois de verificar as partes no destino por revisão fixada e avançar a referência com comparação do predecessor. Não use o cache de CI como arquivo durável.

## Contrato operacional

Use um `Orcamento` único por processo de coleta, com no máximo quatro chamadas simultâneas. Cada chamada supervisionada representa uma tentativa HTTP, inclusive repetição; não coloque um cliente com repetição interna fora do orçamento. As listagens são espaçadas em 4,5 segundos e os detalhes em um segundo por vaga. O coletor responsável pela rede deve parar globalmente após limitação, respeitar `Retry-After`, evitar a manutenção e reconciliar no próximo lote. Para a primeira comparação nacional, só após autorização própria, o adaptador deve persistir o consumo do limite de listagens entre retomadas.

Inicie o relógio antes da coleta. Pare de admitir pedidos ao chegar a quatro horas, reserve o restante para validar e confirmar o recibo, e imponha um timeout de cinco horas ao processo (`executar_lote` localmente ou o timeout do runner). Não inicie o lote seguinte sem ler o recibo confirmado. A integração deve testar paginação, lacunas, taxa de alteração, tamanho e compactação de partições com o volume nacional antes de habilitar a operação. Os replays locais não demonstram D+1 ou limites de armazenamento de um provedor.
