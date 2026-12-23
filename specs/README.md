# Especificações

As especificações dizem o que o Edital Aberto faz e como se confere, antes de o código existir.
São poucas, curtas e versionadas junto do código. Quem vai construir uma parte lê a visão, o produto e o arquivo do seu componente.

| Arquivo | Responde |
| --- | --- |
| [../VISION.md](../VISION.md) | Por que o projeto existe e o que promete. É o escopo fixo. |
| [product.md](product.md) | Para quem, quais perguntas, seis capacidades (C1 a C6) com comportamento, regras e aceite, e oito qualidades (Q1 a Q8). |
| [architecture.md](architecture.md) | Os componentes, o que cada um faz e troca com os outros, como o sistema falha e se recupera, e o rastreio da visão até as partes. |
| [decisions.md](decisions.md) | As decisões de arquitetura, numeradas, com o que cada uma custa. |
| [data.md](data.md) | O contrato do acervo: entidades, versões, proveniência, arquivos e manifesto. |
| [collection.md](collection.md) | A coleta: a fonte, as filas, o ritmo, a máquina, as falhas e a retomada. |
| [documents.md](documents.md) | Dos anexos ao texto por página, com citação. |
| [retrieval.md](retrieval.md) | Índices e busca: trechos, palavras, várias formas de escrever e conferência de citação. |
| [facts.md](facts.md) | Fatos citados por contratação: campos da fonte, regras e candidatos de modelo. |
| [mcp.md](mcp.md) | O contrato das ferramentas MCP. |
| [roadmap.md](roadmap.md) | Marcos, frentes de trabalho, partes, dependências e investigações. |

Os [casos de aceite](../tests/acceptance/README.md) incluem perguntas, respostas esperadas e as páginas que as sustentam. Os textos por página de Sergipe têm o número da contratação no PNCP e o resumo criptográfico do arquivo. Nos dez outros estados, o guia remete aos identificadores e endereços guardados. Nenhum conjunto inclui os arquivos originais dos editais.
Os arquivos reais de teste continuam em `tests/fixtures/`.

## Regras

1. **Uma verdade por assunto.** Cada fato mora em um arquivo só e os outros apontam para ele. O dicionário de campos é `fields.csv`; as rotas do PNCP são o registro em `pncp/endpoints.py`; as especificações não copiam nenhum dos dois.
2. **Mudou o comportamento, mudou a especificação**, no mesmo pull request. Uma escolha que contraria `decisions.md` entra antes do código, como decisão nova que substitui a antiga.
3. **Rastreio por capacidade.** Cada decisão e cada parte do roteiro diz a que capacidade ou qualidade serve. Não há lista que ligue frase a frase.
4. **Número só vira limite quando a lei, a fonte, uma medição ou uma necessidade comprovada o fixa.** O resto é estimativa e leva esse nome.
5. **Aceite é pergunta real com resposta conferível.** Uma parte está pronta quando os casos de aceite do seu arquivo passam.
6. **O que não se sabe fica escrito**, na seção "Em aberto" do arquivo do componente, com quem resolve. Pergunta que muda o que se constrói vira tarefa de investigação no [roadmap.md](roadmap.md), com a parte que ela segura.
7. **Custo recorrente zero.** A melhor escolha sem limite de custo aparece nas decisões como referência do que se perde, nunca como plano.

Cada arquivo de componente tem as mesmas seções: responsabilidade, interfaces e dependências, comportamento esperado, falhas e recuperação, aceite, em aberto.
