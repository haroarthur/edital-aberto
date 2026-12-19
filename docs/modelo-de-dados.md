# Modelo de dados e metadados

1. **Identidade.** Cada registro usa a chave do próprio PNCP sob o seu dono: tipo, dono e chave de origem. A compra é a raiz, pelo número de controle completo. A ata acrescenta seu sequencial ao número da compra; o contrato tem número próprio com o marcador 2 e se liga pelo `numeroControlePncpCompra`. Item, resultado, termo e documento usam o sequencial no dono; o evento do histórico usa o hash do conteúdo. O CNPJ tem 14 caracteres, e os 12 primeiros podem ser letras. Número de exibição, rótulo e nome de arquivo nunca são chaves.

2. **Fato e tempo.** O registro do PNCP é guardado como veio, endereçado por SHA-256. Cada mudança é uma linha do histórico com dois relógios: o instante do PNCP e o instante da observação. Revisão é o conteúdo novo de um registro; edição é o retrato imutável do acervo inteiro, ligado à anterior pelo hash.

3. **Dedução é vista.** O que o PNCP não declara, como elegibilidade, totais, tema e comparação, deriva de uma edição fixada. Leva regra e entradas, pode ser refeito e nunca vira fato de origem nem fronteira de arquivo.

4. **Partição.** Um arquivo só se divide por valor que sai de um campo do PNCP, é único por aviso e não muda quando os dados crescem ou as regras mudam. Hoje são a UF de `unidadeOrgao.ufSigla` e o mês de `dataPublicacaoPncp`. A divisão por tamanho é paginação, não partição.

5. **Metadados.** Descreva quatro níveis: o acervo, a edição, os arquivos e tabelas, e a citação de cada registro. Cada formato tem versão própria.
