# Fonte e termos dos dados

Fonte: Portal Nacional de Contratações Públicas (PNCP), APIs de consulta e do portal. O Edital Aberto não é um serviço oficial do PNCP.

| Amostra | Origem |
| --- | --- |
| `samples/dominios/modalidades.json` | [Domínio de modalidades do PNCP](https://pncp.gov.br/api/pncp/v1/modalidades), necessário para iniciar o coletor. |
| `samples/entidades/11270608000152-2026-7/` | [Contratação 11270608000152-1-000007/2026, Boquim (SE)](https://pncp.gov.br/app/editais/11270608000152/2026/7). Cada captura indica seu endpoint em `_url`. Os JSONs de arquivos contêm referências e metadados, não os anexos. |
| `samples/eventos/contrato_com_termos.json` | [Contrato 13098736000196-2-000072/2025](https://pncp.gov.br/api/pncp/v1/orgaos/13098736000196/contratos/2025/72) e seus termos. |

A edição inclui apenas as capturas necessárias ao código e aos testes. Ela copia os JSONs selecionados como estão no commit. Por exemplo, `data` nas capturas de Boquim mantém os campos publicados pelo PNCP, inclusive o objeto e os nomes de fornecedores. Os exemplos têm a data e a cobertura da captura, não substituem a consulta oficial e não representam todo o PNCP.

A licença MIT deste repositório cobre o código original, não as capturas de dados ou os documentos referenciados. Ao reutilizar os exemplos, indique o PNCP como fonte, mantenha os identificadores e links de origem e consulte as condições aplicáveis na fonte. O Ministério da Gestão [descreve a disponibilização em formato aberto de informações divulgadas sem restrições de uso](https://www.gov.br/pncp/pt-br/central-de-conteudo/noticias/gestao-torna-dados-sobre-compras-publicas-mais-acessiveis-a-toda-sociedade). Consulte a [página de dados abertos do PNCP](https://www.gov.br/pncp/pt-br/acesso-a-informacao/copy_of_dados-abertos). A licença editorial no rodapé do site não é uma licença declarada para estes JSONs da API.
