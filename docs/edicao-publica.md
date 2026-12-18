# Preparar a primeira edição de código

O exportador não importa o coletor ou o extrator. Ele recebe um commit Git local, uma lista de caminhos relativos com SHA-256 revisados e um destino novo. Ele lê os blobs do commit, não o diretório de trabalho. Não cria remotos, não altera a origem e não usa rede.

## Gerar a raiz local

1. Use Python 3 e Git 2.29 ou posterior. A partir do repositório de pesquisa, fixe o commit a revisar com `commit=$(git rev-parse main)`. Se os módulos aprovados ainda não estão integrados, a raiz serve só para conferência local.
2. Revise cada arquivo da lista `git show "$commit:edicao-publica.sha256"`. Cada linha contém o SHA-256 em minúsculas, dois espaços e o caminho exato. Ao revisar uma mudança, calcule o hash dos bytes do commit com `git cat-file blob "$commit:$caminho" | shasum -a 256` (`sha256sum` em Linux). Não atualize hashes em lote para contornar uma recusa. Revise o conteúdo, as dependências de importação e os arquivos lidos pelos testes. Não inclua anexos originais, caches, segredos ou automação de coleta e publicação. Essa revisão seleciona arquivos; não filtra campos do PNCP.
3. Exporte com a lista desse mesmo commit:

   ```sh
   (
     manifesto=$(mktemp) || exit
     trap 'rm -f "$manifesto"' EXIT
     git show "$commit:edicao-publica.sha256" > "$manifesto" &&
       python3 scripts/exportar_edicao_publica.py \
         --commit "$commit" --manifesto "$manifesto" \
         --destino ../edital-aberto-local
   )
   ```

O diretório pai deve existir e estar fora de um repositório Git. Use um diretório pai sob seu controle. O destino não pode existir. A ferramenta recusa caminho ausente ou proibido, link simbólico, submódulo, arquivo marcado como executável ou hash divergente. Só então cria `main`, com um único commit sem pais e identidade do projeto, não a identidade da conta local. Nada da configuração, das referências ou do banco de objetos da origem é copiado. Arquivos não listados não entram, mesmo que estejam no commit.

## Conferir antes do primeiro envio

A aprovação local do código não autoriza um envio. Após a integração, fixe novamente o commit, o inventário e o destino. Exija uma decisão específica para esses bytes e esse destino. Uma mudança em qualquer um deles exige nova conferência e nova decisão. O exportador permanece fora da distribuição. Ele permite apenas os caminhos revisados da interface e dos testes e compara a seleção com o inventário do commit.

1. Revise de novo a lista para o commit integrado. Exporte para um destino novo. No destino, compare `git ls-tree -r --name-only HEAD` com os caminhos da lista. Confira os hashes da árvore com o mesmo comando usado na revisão, agora com `HEAD` no destino. Nenhum original, cache, segredo ou workflow deve estar na árvore.
2. No destino, execute:

   ```sh
   git for-each-ref --format='%(refname)'
   git rev-list --parents --all
   git remote -v
   git fsck --full --strict --no-reflogs
   git cat-file --batch-all-objects --batch-check='%(objectname)' | sort
   git rev-list --objects --all | cut -d' ' -f1 | sort
   ```

   Confira que só existe `refs/heads/main`, a linha do commit não tem pai, não há remoto e o `fsck` termina sem erros nem objetos soltos. As duas listas de objetos devem ser idênticas e `.git/objects/info/alternates` deve estar ausente. Compare também os blobs do destino com os IDs de anexos de pesquisa da origem, incluindo os removidos da árvore atual. Para listar os IDs antigos e novos de `samples/documentos/`, use `git log --format= --raw --no-abbrev --no-renames "$commit" -- samples/documentos/` na origem. Nenhum blob de PDF, planilha ou arquivo compactado desse histórico deve aparecer no destino.
3. Faça `git clone --no-local ../edital-aberto-local ../edital-aberto-teste`. Remova o remoto local da cópia. Bloqueie o tráfego externo. Construa a distribuição com `python -m pip wheel --no-deps .`, instale o arquivo `.whl` em ambiente separado e execute o exemplo fora da árvore. Confira os testes Python e Node na cópia, a restauração, o download, a verificação de fontes e o navegador em duas larguras. Não use instalação editável.
4. Em uma cópia de teste da origem, comite uma alteração em um arquivo listado e repita a exportação com a lista anterior e o novo commit. O comando deve recusar a exportação e não criar o destino. Guarde o commit revisado, a lista usada e os resultados das verificações. Se uma condição falhar, não envie.

O repositório de pesquisa mantém seu histórico e seu bloqueio de push. Um futuro envio só pode partir da raiz independente verificada e com autorização própria. Depois do primeiro envio, mantenha a história pública existente em vez de criar outra raiz a cada edição.
