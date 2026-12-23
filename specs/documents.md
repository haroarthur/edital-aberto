# Documentos

O módulo `documents` transforma cada arquivo publicado em texto por página, com a origem de cada página, e diz o que não conseguiu ler.
É uma função pura: recebe bytes e a origem, devolve páginas. Não chama o PNCP, não grava no acervo e não guarda o arquivo.

## Responsabilidade

- Ler todo documento do órgão e todo documento de licitante, inclusive compactado e escaneado (C2, C5).
- Dar a cada trecho a contratação, o documento e a página de onde saiu.
- Nomear o que não se leu, com o motivo. Arquivo sem texto nunca passa por arquivo vazio.

## O que foi medido

| Fato | Origem |
| --- | --- |
| Palavras do PDF agrupadas em linhas pelo pdfium: 4,3 ms por página; 517 de 519 linhas de orçamento inteiras; cabeçalho "BDI 23,54%" em 29 de 29 páginas. | medido em Sergipe |
| O leitor Markdown do ramo antigo perdeu esse cabeçalho em 29 de 29 páginas, levou 82 vezes mais tempo e é AGPL. | medido |
| Para um modelo, Markdown, linhas e texto simples valem o mesmo: 42, 41 e 42 acertos em 42 perguntas de tabela. | medido |
| OCR: Tesseract acerta de 72% a 77% dos números de tabela, em 0,5 a 0,7 s por página; PP-OCRv6 pequeno acerta 93%, em 3,9 a 7,7 s; um modelo de visão pago acerta 99%. O PP-OCRv6 tiny nunca foi medido nas nossas páginas. | medido em 8 páginas de tabela nativas, impressas com qualidade de digitalização |
| Em Sergipe, 19,4% das páginas não têm texto próprio; 6,6% não têm camada nenhuma. | medido |
| A camada de texto que o scanner embute não é confiável: concordância de números de 50 a 92 em 11 páginas. | medido |
| Uma contratação tem 46 páginas na mediana e 175 no percentil 90. O país publica de 51 a 56 milhões de páginas por ano, 18 a 20 GB de texto. | medido em Sergipe, estimado para o país |
| O texto guardado pela extração antiga tem ao menos 976 páginas partidas ao meio e 672 só com cabeçalho ou rodapé. | medido |
| Desenhos de engenharia: em Sergipe, 3 de 940 páginas tinham imagem com conteúdo. Fora de Sergipe, 16 de 64 contratações com vários arquivos tinham desenhos, cerca de 5% das páginas; as 30 páginas conferidas eram desenhos de verdade. | medido, amostras pequenas |

## Comportamento esperado

1. **Desempacotar.** Zip, rar e 7z são abertos em todos os níveis, com limite de profundidade, de tamanho e de número de arquivos. Cada arquivo interno guarda o caminho dentro do pacote.
2. **Reconhecer.** O tipo vem do conteúdo, não da extensão.
3. **Ler PDF.** O pdfium entrega as palavras com posição; o módulo as agrupa em linhas, página por página.
4. **Ler digitalizações.** O original é apagado depois da leitura, então a página sem nenhuma camada de texto é lida na mesma passagem, por um leitor rápido: o Tesseract ou o PP-OCRv6 tiny, o que a medição abaixo escolher. A página que traz a camada de texto do scanner guarda esse texto, com a marca, e é relida pelo leitor rápido se a medição mostrar que a camada é pior. Cada página diz qual leitor a leu e se a leitura é do próprio arquivo, da camada do scanner, rápida ou exata. A leitura rápida serve para achar a página; para o número exato, o agente de quem lê abre o original pelo endereço.
5. **Ler planilhas e textos de escritório.** Planilha é citada por aba e linha; texto, por título e parágrafo.
6. **Não repetir.** Arquivo de conteúdo igual é lido uma vez e apontado pelos demais.
7. **Entregar.** Uma linha por página: contratação, documento, caminho no pacote, página, texto, método de leitura, versão do leitor, resumo criptográfico e tamanho do original.
8. **Descartar.** O original é apagado depois da leitura. Ficam o texto e o endereço no PNCP.

Documentos de licitantes seguem o mesmo caminho desde o início e levam a marca de quem os enviou.

## Falhas e recuperação

| O que acontece | O que o módulo faz |
| --- | --- |
| Pacote corrompido, com senha ou grande demais | Nomeia o arquivo como não lido, com o motivo. A contratação segue. |
| Pacote que se expande sem fim | Para no limite e registra. |
| Tipo sem leitor (imagem solta, DWG) | Fica como registro, com nome, tamanho e tipo. |
| Página que é desenho (planta, corte, detalhe) | O texto que o desenho traz é lido como em qualquer página. A página leva a marca de desenho, e o agente de quem lê abre o original pelo endereço no PNCP. |
| Leitura de digitalização que não termina no tempo de uma página | A página fica marcada como não lida, com o motivo; as outras seguem, e a contratação continua achável pelos campos do PNCP e pelos outros arquivos. |
| Leitor novo ou corrigido | A versão do leitor está em cada página. Reler pede baixar o arquivo de novo, e só é possível enquanto o PNCP ainda o servir. |

## Aceite

- O orçamento de teste traz "BDI 23,54%" nas 29 páginas e 517 de 519 linhas inteiras.
- Cada citação do conjunto de aceite está na página citada.
- Um pacote dentro de outro, uma página escaneada e um documento de licitante têm caso próprio, com arquivos reais.
- Nas digitalizações reais guardadas nos testes, as palavras de busca de cada página estão no texto que o leitor rápido escolhido devolve; a medição dos leitores fica escrita nesta especificação.
- Todo arquivo de uma contratação aparece como lido ou como não lido com motivo; a soma bate com a lista do PNCP.

## Em aberto

| Pergunta | Quem resolve |
| --- | --- |
| Qual leitor rápido roda na primeira passagem (Tesseract ou PP-OCRv6 tiny), e se as páginas com camada do scanner são relidas: precisão e tempo por página nas digitalizações reais guardadas nos testes, e tempo em executor gratuito | parte `documents`, antes da primeira carga |
| Quantas páginas sem texto o país tem, e quantas contratações têm o edital principal sem texto nenhum | `first-load` |
| Um leitor de visão aberto (PaddleOCR-VL) é a referência sem limite de custo e nunca rodou nas nossas páginas | fora do roteiro: pede placa gráfica |
| Volume de páginas dos documentos de licitantes (7% do tamanho baixado em Sergipe; páginas nunca contadas) | `first-load` |
| Desenhos: quanto do país eles são (cerca de 5% das páginas em uma amostra de 64 contratações de outros estados) | `first-load` conta; a leitura da imagem fica com o agente de quem lê |
| Texto de imagens soltas | item futuro |
