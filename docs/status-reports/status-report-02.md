# Status Report 02

**Grupo:** Fornecimento e Produtos
**Integrantes:** Daniel Carvalho Coutinho, Davi Coelho de Alvarenga, Gabriel Vicentte dos Santos Ferreira, Rafael de Castro Noleto
**Situação em:** 03/12/2026
**Repositório:** [`davicalvarenga/Sistema-MicServ-SD`](https://github.com/davicalvarenga/Sistema-MicServ-SD)

---

## 1. Resumo

| Item | Situação |
|---|---|
| Escopo do grupo | `produtos-service` (catálogo de produtos) e `fornecimentos-service` (ofertas e estoque) |
| Situação geral | Os dois serviços estão no ambiente de integração da AWS, com deploy automático que só publica depois dos testes e da varredura de vulnerabilidades. Desde 01/12, o banco da AWS usa só o modelo do grupo de Banco de Dados, e as tabelas dos nossos serviços não existem mais lá |
| Bloqueio principal | O grupo de Banco de Dados decidiu manter o modelo único do `public` e não incluir a nossa migração. Os serviços vão se adaptar ao modelo, mas dois pontos dependem de ajuste no banco (seção 5) |

---

## 2. Entregas

| Entrega | Versão | Onde está |
|---|---|---|
| Documento de Requisitos | 0.18 | [`docs/documento-de-requisitos.md`](../documento-de-requisitos.md) |
| Relatório Técnico (arquitetura e decisões) | 0.17 | [`docs/relatorio-tecnico.md`](../relatorio-tecnico.md) |
| Contrato de eventos, com JSON Schema e exemplo de cada evento | 2.7 | [`docs/contrato-eventos.md`](../contrato-eventos.md) e [`docs/contratos/`](../contratos/) |
| Especificação do `produtos-service` | 2.6 | [`docs/especificacoes/ESP-PRD-001_Produtos.md`](../especificacoes/ESP-PRD-001_Produtos.md) |
| Especificação do `fornecimentos-service` | 2.4 | [`docs/especificacoes/ESP-FRN-001_Fornecimentos.md`](../especificacoes/ESP-FRN-001_Fornecimentos.md) |
| Migração dos nossos schemas para o banco do grupo de Banco de Dados | 1.1 | [`docs/banco/`](../banco/README.md) |
| `produtos-service` e `fornecimentos-service` | 2.1 | [`servicos/`](../../servicos/) |
| Deploy na AWS (testes, varredura do Trivy e atualização de um servidor por vez) | | [`.github/workflows/`](../../.github/workflows/) e [`servicos/integracao-kit/`](../../servicos/integracao-kit/README.md) |

---

## 3. O que foi feito desde o Status Report 01 (29/11)

1. **Serviços no ambiente de integração da AWS.**
   - Os dois serviços sobem pelo GitHub Actions e respondem pelo balanceador da turma (`/api/v1/produtos` e `/api/v1/fornecimentos`).
   - O deploy só publica a imagem depois que a suíte completa de testes passa.
   - Observabilidade pedida pela Infraestrutura: logs em JSON, métricas no `/metrics` e rastreamento com OpenTelemetry, com o contexto propagado nos eventos do Kafka (ADR-024 e ADR-025 do Relatório Técnico).
2. **Mudança no banco do kit (01/12).** O kit trocou o banco local pelo modelo do grupo de Banco de Dados e deixou de criar os nossos schemas. Isso quebraria os nossos testes e o deploy no push seguinte. O CI e os deploys passaram a usar o kit fixado no último commit compatível (`0db9f36`), sem mudar os serviços (#50).
3. **Decisão do professor sobre o banco da AWS (30/11).** O banco da AWS usa só o SQL do repositório do grupo de Banco de Dados e só muda por migração publicada lá. Entregamos a migração dos schemas `produtos` e `fornecimentos` (#50) e a ajustamos ao pipeline de migrações criado pela Infraestrutura (#51). Testes em PostgreSQL 17.6, reproduzindo a validação do pipeline (sem as roles dos serviços) e a aplicação no banco da AWS: sem erro, e as duas suítes passaram sobre o banco resultante.
4. **Banco da AWS zerado e decisão do grupo de Banco de Dados (01/12 e 02/12).**
   - Em 01/12, a Infraestrutura recriou o banco da AWS só com o modelo do grupo de Banco de Dados. As tabelas dos nossos serviços foram apagadas.
   - Em 02/12, o grupo de Banco de Dados decidiu manter o modelo do `public` e pediu que os serviços se adaptem a ele. A nossa migração não será incluída.
   - Comparamos o modelo com o documento de requisitos do kit. Quase tudo dá para adaptar no código; dois pontos não (seção 5). Pedido aberto no repositório deles em 03/12 ([zzMaverick/BDSD#7](https://github.com/zzMaverick/BDSD/issues/7)), com a migração sugerida testada em PostgreSQL 17.6. Pendências e plano de adaptação registrados na #52.
   - A decisão de adaptar os serviços ao `public` foi do grupo de Banco de Dados e está registrada no Documento de Requisitos (P-38) e no Relatório Técnico (ADR-024).
5. **Segurança das imagens (03/12).**
   - O kit publicou um novo modelo de deploy com a varredura do Trivy (nenhuma vulnerabilidade crítica, RNF-26 do kit) e a atualização de um servidor por vez (RFI-15). Os nossos dois workflows passaram a segui-lo, mantendo os testes antes do deploy (#53).
   - A varredura achou uma vulnerabilidade crítica no PyJWT 2.10.1, a biblioteca que valida o token. Atualizamos para 2.14.0 e o `cryptography` para 50.0.2. As duas imagens ficaram sem vulnerabilidade crítica, e as suítes passaram com as versões novas: 68 testes no `produtos-service` e 120 no `fornecimentos-service`.
   - O modelo do kit referencia uma versão da action do Trivy que não existe (`@0.28.0`, sem o prefixo `v`), e o primeiro deploy falhou por isso. Corrigido fixando a action pelo commit da versão `v0.36.0` (#54).

---

## 4. Próximos passos

| # | Ação | Responsável |
|---|---|---|
| 1 | Adaptar os dois serviços ao modelo do `public`: quantidade inteira, origem pelo endereço da empresa, reserva direto na quantidade disponível, produto "movimentado" pelas referências nas outras tabelas e carga das categorias (#52) | Grupo |
| 2 | Avisar Mercado e Pedidos das mudanças de contrato que a adaptação traz (quantidade inteira e reserva) | Grupo |
| 3 | Testar o cadastro na AWS com tokens reais, quando o serviço de Autenticação estiver no ar lá | Grupo e grupo de Autenticação |
| 4 | Atualizar o FastAPI, para eliminar as três vulnerabilidades altas que restam no `starlette` | Grupo |
| 5 | Avisar a Infraestrutura do erro na versão da action do Trivy no modelo de deploy, que afeta todos os grupos | Grupo |

---

## 5. Dependências de outros grupos

| Grupo | O que falta | Efeito para nós | Issue |
|---|---|---|---|
| Banco de Dados | Permitir fornecimento sem negociação (`negociacao_id` aceitar nulo). No fluxo oficial, o fornecedor publica o fornecimento no passo 1 e a negociação só começa no passo 5 | Sem isso, nenhum fornecimento é cadastrado e o fluxo ponta a ponta para no início | [zzMaverick/BDSD#7](https://github.com/zzMaverick/BDSD/issues/7) |
| Banco de Dados | Criar a tabela `processed_events` (CT-E04, obrigatório). Uma única tabela, com uma coluna para o serviço, atende os 9 grupos | Sem ela, um evento reentregue pelo Kafka pode ser aplicado duas vezes | [zzMaverick/BDSD#7](https://github.com/zzMaverick/BDSD/issues/7) |
| Autenticação e Banco de Dados | O fornecimento tem chave estrangeira para `public.empresa`, mas o serviço de Autenticação grava as empresas na tabela própria dele (`tenant`) | Enquanto ninguém gravar em `public.empresa`, nenhum fornecimento é aceito | [zzMaverick/BDSD#7](https://github.com/zzMaverick/BDSD/issues/7) |
| Autenticação | Subir o serviço na AWS. A rota das chaves públicas (`/.well-known/jwks.json`) responde 502 em 03/12 | Na AWS, nenhuma requisição autenticada chega aos nossos serviços | |
| Infraestrutura | Corrigir a versão da action do Trivy no modelo de deploy (`@0.28.0` para `@v0.28.0` ou uma versão fixada) | Já contornado do nosso lado (#54); os outros grupos que copiarem o modelo terão a mesma falha | #12 |
| UX/UI | O protótipo usa valores fora do contrato (tipo de transporte, origem em texto, categoria "Grãos") | As telas não vão funcionar com a nossa API sem ajuste | #22 |
| Autenticação | Padrão único para o corpo de erro (`code` ou `codigo`) | Front-end e testes tratam dois formatos | #30 |
| Grupo de Teste | Atualizar os casos para a versão 2.0 | Casos antigos vão falhar (ex.: preço zero agora é aceito) | #25 |

---

## 6. Perguntas ao professor

O grupo de Banco de Dados disse que confere com o professor as mudanças que forem indispensáveis. Se o modelo for mantido sem ajuste, precisamos destas duas respostas:

| # | Pergunta | Referência |
|---|---|---|
| 1 | O fornecimento pode ser cadastrado antes de existir uma negociação? No fluxo do documento de requisitos do kit, o fornecedor publica o fornecimento no passo 1, e o modelo do banco exige a negociação | Seção 2 do `03-REQUISITOS-PORTAL-B2B-v1.0.md` do kit; `public.fornecimento.negociacao_id` |
| 2 | A tabela `processed_events` (CT-E04, obrigatório) pode ser criada no `public`, uma para todos os serviços? | CT-E04 do mesmo documento |

---

## 7. Riscos

| Risco | Efeito | Tratamento |
|---|---|---|
| Banco da AWS sem as tabelas dos nossos serviços desde 01/12 | Qualquer operação que use o banco falha na AWS até a adaptação | Adaptação ao `public` planejada (#52); pedidos ao grupo de Banco de Dados ([zzMaverick/BDSD#7](https://github.com/zzMaverick/BDSD/issues/7)) |
| Adaptação grande perto da entrega | Mudam a camada de banco dos dois serviços, os testes e dois contratos com outros grupos | Fazer a adaptação em etapas, com a suíte completa a cada etapa, e avisar Mercado e Pedidos antes de publicar |
| Modelo do banco sem `processed_events` | Evento reentregue aplicado duas vezes (ex.: reserva de estoque em dobro) | Pedido no [zzMaverick/BDSD#7](https://github.com/zzMaverick/BDSD/issues/7); pergunta ao professor na seção 6 |
| Token continua válido por até 15 minutos depois de logout ou bloqueio | Empresa bloqueada ainda opera nesse intervalo | Aceito e registrado no Relatório Técnico (issue #34) |
