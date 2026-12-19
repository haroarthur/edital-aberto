# Catálogo estático do PNCP

O catálogo consulta **uma edição verificada** do histórico. A primeira visita baixa o resumo nacional de contagens, não a lista nacional de avisos. Escolha a UF, o mês de publicação e, se necessário, um dos arquivos daquele mês. A busca por texto, ID PNCP ou prazo só filtra o arquivo em memória. O número `4/2026` não é uma chave: confira sempre o ID completo.

O catálogo mostra o recorte, a data da edição e as lacunas reportadas. Uma UF, um mês ou um resultado ausente não significa que não houve avisos no PNCP. A saída da lista de propostas não apaga um aviso retido. Para consultar o texto em vários avisos, fixe o mesmo manifesto no leitor local e sincronize seus pacotes de texto e índices preconstruídos, quando disponíveis. O catálogo não instala nem executa o leitor.

## Conferir localmente

Com a distribuição instalada conforme o [guia de primeira consulta](../README.md), use o mesmo exemplo de Sergipe e o trecho de homologação de referência. O replay é local, não é uma extração nova e não autoriza a publicação da amostra.

```sh
raiz=$(mktemp -d)
python tests/test_catalogo.py "$raiz/replay"
python -m http.server --bind 127.0.0.1 --directory "$raiz/replay/site-disponivel" 8000
```

Abra `http://127.0.0.1:8000`, selecione `SE` e `09/2026`, busque `4/2026` e confira os quatro avisos, incluindo o de Boquim. Filtre `Pinhão` para ver um só aviso. Para conferir a página, limpe o município, busque `8/2026`, abra seu histórico e escolha `Ler página`. Encerre o servidor. Com Node.js 22 ou posterior, execute `CATALOGO_REPLAY="$raiz/replay" node --test tests/catalogo.test.mjs` para conferir o consumo dos arquivos e as falhas de rede. Remova o diretório temporário após o teste.

Para preparar uma edição própria sem rede:

```sh
edital-aberto catalogo LOJA SHA_DO_MANIFESTO DIRETORIO --de SHA_DO_ANCESTRAL
```

Use um diretório novo para reconstruir tudo. Informe o diretório de uma projeção anterior da mesma cadeia para atualizá-la. Não execute dois gravadores no mesmo diretório. Se a edição de origem da comparação mudar, o gerador refaz as comparações. Sem `--de`, o site oferece o dossiê completo, não uma comparação de intervalo.

Sem `--aprovacao`, o catálogo omite todo texto de páginas. O JSON de aprovação tem `edicao` (SHA-256) e `paginas` (lista). Cada entrada contém `aviso`, `revisao_compra`, `revisao_documento`, `leitura` (SHA-256 do registro de página), `origem: "orgao"` e `dados` (registro de página aprovado na íntegra). A ferramenta compara o hash do registro com o histórico verificado e só usa seu campo `texto`. A aprovação é uma classificação anterior, não uma detecção automática pelo catálogo. Não inclua arquivos de licitantes nem seus caminhos internos. Não passe uma seleção não revisada. O coletor e a edição original não sofrem alteração.

## Contrato dos arquivos

O leitor aceita as versões estáticas 1 e 2. Para migrar da versão 1, gere a versão 2 em uma pasta nova. O formato do Parquet não muda. Só a UF e o mês de publicação definem a partição. Se o conteúdo exceder o limite de tamanho ou de avisos, escolha uma parte numerada. O tema não separa os avisos em arquivos.

1. Na versão 2, `atual-catalogo.json` aponta para dois objetos: o manifesto original, com seu SHA-256, e um resumo derivado que contém esse mesmo SHA-256. Este ponteiro mutável é a raiz de confiança do site. Um SHA-256 detecta corrupção; não autentica quem alterou o ponteiro. Sirva-o por HTTPS com revalidação comprovada.
2. Os nomes de `dados/` e `textos/` são hashes do conteúdo. A raiz liga ao manifesto o contexto da comparação, a árvore de diretórios e as liberações de páginas. Os arquivos de metadados incluem o escopo, não o hash da edição corrente. Uma atualização consulta a última geração que tocou cada aviso e conserva os objetos sem mudanças. Uma permissão só vale para a edição explicitamente indicada. Sem nova aprovação, o gerador remove o texto da pasta servida. Cada referência contém o tamanho exato, até 512 KiB de JSON descomprimido. O catálogo baixa, após seleção, apenas o diretório de meses da UF, um arquivo de até 500 avisos e, sob demanda, os detalhes e a página selecionados. O tamanho e o hash são verificados antes de ler o JSON. O leitor só busca a comparação quando solicitada. Objetos de histórico grandes se dividem em trechos de JSON ordenados, cada um com tamanho e hash próprios. Um registro que excede o limite de uma linha de listagem, uma página ou uma raiz excessiva interrompe a preparação antes de trocar o ponteiro. O manifesto original é o mesmo do leitor; o navegador não segue as referências Parquet nem baixa índices nacionais.
3. `--base` permite colocar `dados/` e `textos/` em outra origem sem mudar o site. Use uma revisão imutável do provedor, com barra final, CORS anônimo em todos os arquivos e redirecionamentos, e `Access-Control-Expose-Headers: Retry-After` para respostas de limitação. Sem o cabeçalho legível, o catálogo usa 60 segundos. A página não envia termos de busca, credenciais ou analytics. O provedor ainda pode registrar os arquivos solicitados, inclusive o recorte consultado.
4. O catálogo separa pendência de extração, página ausente, ilegível, substituída, retirada e não liberada. Em erro de leitura, não serve a última cópia como se estivesse disponível. Em uma página liberada, a citação apresenta as duas revisões, o local exato, o hash do original e a fonte registrada. A ligação para o aviso abre o PNCP. Quando existe uma ligação para o arquivo atual, o rótulo avisa que seus bytes podem ter mudado. Nenhum arquivo original é copiado.
5. O navegador confere o ponteiro antes e depois de buscar texto, e a cada 30 segundos enquanto há texto aberto. A perda de rede, a suspensão ou uma mudança de edição ocultam o texto; a última partição verificada pode ficar em memória, marcada como desatualizada. Não existe cache persistente do catálogo nem abertura a frio garantida sem rede. Um erro de arquivo não é resultado vazio. Um ponteiro contendo apenas `{"schema":1,"suspenso":true}` suspende o texto.

Este cliente não pode revogar downloads, cópias externas nem URLs públicas antigas. Em uma retirada, suspenda o ponteiro se necessário, remova a página dos objetos servidos, invalide caches e espelhos, regenere os pacotes do leitor e verifique a URL antiga. Publique o novo ponteiro somente depois de verificar os dados fixados. Nunca recoloque um ponteiro anterior que libera uma página retirada.

## Antes de publicar

A integração de publicação deve verificar o catálogo com a extração real liberada, incluindo páginas PDF, caminhos internos, documentos substituídos, retiradas e falhas de extração. Compare resultados, revisões e lacunas com o leitor na mesma edição. Meça bytes a frio, memória móvel, latência e partições sob o volume observado, incluindo uma UF grande e meses incompletos. Teste CORS, limitação e retirada com os provedores escolhidos. Um replay com poucos avisos não confirma capacidade nacional.

Use uma conta sem faturamento ou acréscimo automático. Confira as [regras e limites atuais do GitHub Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits) antes de habilitar um site. Envie ao Pages somente a interface, o ponteiro, os [descritores do catálogo](modelo-de-dados.md#descritores-de-uma-edição) e `DADOS.md`, não o acervo. Confirme acesso anônimo aos objetos da revisão exata e a propagação da suspensão pelo cache real. Se o provedor limitar o acesso ou não permitir uma retirada, suspenda o catálogo em vez de pagar por capacidade ou deixar texto disponível. Este comando não cria conta, publicação, workflow, consulta à API ou serviço hospedado.
