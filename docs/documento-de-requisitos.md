# Documento de Requisitos

**Grupo:** Fornecimento e Produtos
**Sistema:** Portal B2B Distribuído (disciplina de Sistemas Distribuídos)
**Integrantes:** Daniel Carvalho Coutinho, Davi Coelho de Alvarenga, Gabriel Vicentte dos Santos Ferreira, Rafael de Castro Noleto
**Versão:** 0.20 (rascunho para revisão interna)
**Data:** 10/12/2026

> **Mudança de 04/12/2026 (F25, P-38):** os serviços passaram a usar as tabelas do `public` do grupo de Banco de Dados. Quantidades de fornecimento agora são inteiras (até 2147483647), `quantidade_reservada` vem sempre 0, a origem vem do endereço principal da empresa e peso unitário, autor e datas do produto voltam `null`. Detalhes na ADR-026 do [Relatório Técnico](relatorio-tecnico.md).

> Itens com status **Pendente** ou **Proposto** ainda podem mudar. O Grupo de Teste (QA) deve testar apenas itens com status **Confirmado** até a versão 1.0 deste documento.
>
> Para validação pelo QA e geração de código, este documento foi detalhado no modelo ERS-LLM do Grupo de Teste, um arquivo por serviço: [ESP-PRD-001](especificacoes/ESP-PRD-001_Produtos.md) e [ESP-FRN-001](especificacoes/ESP-FRN-001_Fornecimentos.md). As ESPs cobrem só os itens decididos; as pendências deste documento aparecem nelas como fora do escopo da versão 1.0.

---

## 1. Introdução

### 1.1 Propósito

Este documento descreve os requisitos dos serviços sob responsabilidade do grupo Fornecimento e Produtos. Ele é a referência do Grupo de Teste (QA) para planejar e executar testes. Cada requisito indica a fonte de onde veio e o seu status, para que fique claro o que foi exigido pelo professor, o que vem do diagrama de arquitetura e o que é decisão do grupo.

### 1.2 Escopo

Conforme o diagrama "Arquitetura do Portal B2B Distribuído" fornecido pelo professor (fonte F2), o grupo é responsável por dois microsserviços:

| Serviço | Bloco no diagrama | Responsabilidades | Banco |
|---|---|---|---|
| Produtos | 2 | Catálogo de produtos, categoria, unidade, tipo de transporte | db produtos |
| Fornecimentos | 3 | Relação entre fornecedor e produto, preço, quantidade, origem, estoque | db fornecimentos |

Os dois serviços se comunicam com os demais módulos por eventos no Kafka.

Na divisão das equipes, o professor atribuiu ao grupo produtos, fornecimentos, categoria de produtos e todo o controle de estoque: "A parte de estoque é toda de vocês e fornecimentos também" (F7, 19:01 a 19:59).

A lista de responsabilidades do grupo (F1) diz "conversar com o time de mercado e negociação, logística frete e transportadoras". O texto fala em conversar com outros times, e o diagrama (F2) mostra esses módulos como serviços próprios (blocos 5, 6, 8 e 9). O papel do grupo em relação a eles é de **integração** por eventos, e não de implementação.

### 1.3 Fora do escopo

Os itens abaixo pertencem a outros grupos. Este documento descreve apenas a interface que esperamos deles (seção 2.2).

- Cadastro de empresas, perfis de acesso, emissão de tokens (grupo de Autenticação, `usuarios-service`, F7 e F8)
- Front-ends e padrões visuais (grupo de UX/UI, F8). O front-end `/app/produtos` ("Catálogo e Gestão de Estoque do Fornecedor") é feito por esse grupo e consome a nossa API pelo gateway
- Demanda (grupo de Compra e Demanda, `demanda-service`)
- Mercado, Negociação/Leilão e Pedidos (grupo de Mercado, Negociação/Leilão e Pedidos, F9)
- Frete e transportadoras (grupo de Logística/Transporte, `logistica-service` e `transportadoras-service`)
- Modelagem e DDL do banco, roles e auditoria (grupo de Banco de Dados, F8)
- Gateway, cluster Redpanda (Kafka), Schema Registry, observabilidade e CI/CD (grupo de Infraestrutura, F8)
- Testes funcionais, de integração, de carga e de caos (Grupo de Teste, F8)

### 1.4 Fontes

| ID | Fonte |
|---|---|
| F1 | Lista de responsabilidades do grupo (arquivo "FORNECIMENTO E PRODUTOS - MEMBROS"): gestão de estoque, conversa com os times de mercado e negociação, logística, frete e transportadoras, fornecimento e produtos, estoque, tipo de transporte, cadastro de produtos, categoria de produto, quantidade e origem de produtos, preço, relação entre fornecedor e produto, criação de relação de fornecimento pelos fornecedores |
| F2 | Diagrama "Arquitetura do Portal B2B Distribuído", elaborado pelo professor |
| F3 | Requisitos gerais do professor: autenticação obrigatória e token temporário |
| F4 | Decisões do grupo, justificadas no Relatório Técnico |
| F5 | Orientações de integração via Kafka (tecnologia definida pela turma): o módulo produz e consome tópicos para atualizar o estoque, publica e consome eventos de criação, alteração e exclusão de produtos e eventos de pedido de fornecimento entre fornecedor e grupo |
| F6 | Transcrição automática do áudio da aula 1, em que o professor explica o fluxo do negócio (perfis, demanda, leilão, reserva de estoque, frete) |
| F7 | Transcrição automática do áudio da aula 2, em que o professor divide as equipes e define responsabilidades, ferramentas obrigatórias e padrões de interface |
| F8 | Kit de integração do grupo de Infraestrutura (repositório `Printf-PedroCardoso/portal-b2b-kit-infra`, commit `630515c`, 25/10/2026): guia `ORIENTACOES-ARQUITETURA-GRUPOS.md`, catálogo de eventos `CONTRACTS.md`, script de tópicos, script do banco e boilerplates dos serviços |
| F9 | Relação final de grupos e integrantes divulgada à turma |
| F10 | Respostas do grupo de Autenticação (Matheus Alves) nas issues #2 e #13 do repositório do grupo, em 09/11/2026: token RS256 com chaves públicas em `/.well-known/jwks.json`, claims `sub`, `tenant_id`, `group_id`, `active_scope`, `roles` e `permissions`, empresa com vários escopos e conteúdo do evento `empresa_cadastrada`. Segunda resposta na issue #2, em 10/11/2026: `TENANT_ADMIN` é escopo ativo válido e serve para administrar a empresa; JWKS pelo gateway (`http://gateway:8080/.well-known/jwks.json`); `empresa_cadastrada` em camelCase; proposta de padrão de erro com `code` e `correlationId`; pedido de atualização do kit aberto pela Autenticação no repositório do kit (não verificado por nós) |
| F11 | Resposta do grupo de Logística/Transporte (Grupo 5) sobre P-06 e P-27, em 10/11/2026, e o repositório `ArrozbR/portal-b2b-logistica-transporte` (commit `1df3168`): lista de tipos de transporte e de unidades confirmada, tipo de transporte recebido pelo `pedido_criado`, pedido de origem em cidade e UF e de peso unitário opcional no produto |
| F12 | Documentação do grupo de Logística/Transporte sobre o token do serviço de Autenticação (`docs/explicacoes/06` e `08` do repositório deles, commit `d72d1ff`, 10/11/2026), escrita a partir da leitura do código do Identity-Service (`TokenIssuer.cs`): o token traz `iss` = `identity-service`, `aud` = `b2b-platform`, `platform_role` (`NONE`, `SUPPORT_AGENT` ou `PLATFORM_ADMIN`) e `view_mode` (`NONE` logo após o login, `SINGLE` ou `MACRO_GROUP`). Em 12/11/2026, o repositório do Identity-Service não estava acessível para nós; o conteúdo vem do relato da Logística |
| F14 | Respostas do professor às dúvidas do grupo, enviadas pelo Teams em 12/11/2026: o pedido é criado na abertura do leilão ou da negociação, antes do fechamento (o leilão é o "portador do pedido", e o comprador só é definido quando o leilão fecha); fornecedor e comprador cadastram produto; estoque por fornecimento, ou seja, por produto e por fornecedor; "o mesmo fornecedor com mais de uma oferta do mesmo produto não é usual", com pedido de um caso para análise |
| F15 | Repositório do grupo de Compra e Demanda (`LuccaStuart/portal-b2b-compra-demanda`, commit `f7cdf10`, 12/11/2026): esqueleto do `demanda-service` e contratos de `demanda_criada`, `demanda_recorrente_gerada` e `demanda_cancelada` |
| F16 | Transcrição automática de uma aula em que o professor respondeu às perguntas 4, 5, 6, 7 e 9 da mensagem do grupo (enviada pelo grupo em 16/11/2026). Alguns trechos estão truncados pela transcrição; quando a regra depende deles, o texto deste documento indica que é interpretação |
| F13 | Protótipo navegável do grupo de UX/UI (repositório `HugoParzival007/portal-b2b-UI-UX`, commit `8a99d24`, 27/10/2026), com dados fictícios e sem chamadas às APIs |
| F17 | Resposta do grupo de Mercado, Negociação/Leilão e Pedidos na issue #1, em 19/11/2026, e o repositório `brunnoalexcson/portal-b2b-mercado-negociacao-pedidos` (commit `8091833`, ESP-PED-001 v2.1): `fornecimentoId` em `pedido_criado` e em todo `pedido_atualizado`; status `CANCELADO` (libera a reserva) e `VENDA_CONCLUIDA` (dá baixa), com `VENDA_CONCLUIDA` uma única vez por pedido, no fechamento da negociação; `compradorId` nulo na criação do pedido; aceite do evento `reserva_estoque_recusada` |
| F18 | Issue #44, aberta pelo grupo de Mercado (Brunno Alexcson) em 25/11/2026, e a ESP-MRC-001 do repositório `brunnoalexcson/portal-b2b-mercado-negociacao-pedidos` (commit `2b3fdcf`, §7.3 e decisão DG-47): o `mercado-service` consome `produto_cadastrado`, `produto_atualizado`, `fornecimento_criado`, `fornecimento_atualizado` e `estoque_atualizado`, e não consome `produto_excluido` |
| F19 | Respostas do professor às perguntas 1 a 4 da seção 6 do Status Report 01, repassadas pelo grupo em 26/11/2026: (1) a oferta com preço zero e quantidade maior que zero não aparece na vitrine; (2) não é só a empresa que cadastrou que pode alterar ou excluir o produto: qualquer empresa pode, com o cuidado de não prejudicar outra empresa; (3) a lista de categorias pode ser definida pelo grupo; (4) o administrador da empresa (`TENANT_ADMIN`) administra a própria empresa e tem controle sobre tudo dela |
| F20 | Resposta do grupo de Compra e Demanda ao contrato de eventos v2.6, recebida em 29/11/2026: contrato aprovado; o `demanda-service` consome `produto_cadastrado` e `produto_excluido` na v1 e, opcionalmente, `produto_atualizado`; não consome `fornecimento_criado`, `fornecimento_atualizado` nem `estoque_atualizado` |
| F21 | Contrato DR-BD-002 v1.0 do grupo de Banco de Dados (repositório `zzMaverick/BDSD`, commit `c07e0e3`, 30/11/2026) e issue #1 aberta pelo QA (`greenBalding`) sobre o CA-050 / RNF-002: propõe banco único `portal_b2b` com 13 tabelas no schema `public` e marca o critério de isolamento por domínio como não atendido. Diverge de requisitos confirmados do grupo (`fornecimento` com `negociacao_id NOT NULL`, quantidade `INT`, ausência de origem, reserva e outbox); convivência validada no PostgreSQL 16.2 mantendo os schemas `produtos` e `fornecimentos` (ADR-024) |
| F22 | Atualizações do grupo de Infraestrutura em 30/11/2026: fechamento da issue #8 (criação dos 4 tópicos `produto_atualizado`, `produto_excluido`, `fornecimento_atualizado` e `reserva_estoque_recusada` no Redpanda e no `CONTRACTS.md`, com a aplicação do DDL no RDS atribuída ao grupo de Banco de Dados) e publicação de `docs/GUIA-OBSERVABILIDADE-GRUPOS.md` (logs JSON em `stdout`, `/metrics` Prometheus por rota com histograma `http_request_duration_seconds`, e OpenTelemetry OTLP → AWS X-Ray com `traceparent` no Kafka) |
| F23 | Decisão do professor sobre o banco da AWS, repassada ao grupo em 30/11/2026: quem controla o RDS usa unicamente o SQL do repositório do grupo de Banco de Dados (`zzMaverick/BDSD`), e o banco só muda por migração publicada nesse repositório |
| F24 | Aviso da Infraestrutura (Pedro Cardoso) em 01/12/2026 e guia `docs/GUIA-DEPLOY-BANCO.md` do kit (commit `c5eb3b1`): o RDS foi zerado e recriado com o `01_estrutura.sql` e o `02_carga_perfis.sql` do BDSD; mudanças novas entram como arquivos numerados em `migrations/` do BDSD, validados num PostgreSQL 17.6 limpo e aplicados no RDS pelo GitHub Actions |
| F25 | Decisão do grupo de Banco de Dados em 02/12/2026: manter o modelo único do `public` (repositório `zzMaverick/BDSD`, commit `a547975`) e não incluir a migração dos schemas `produtos` e `fornecimentos`; os serviços se adaptam ao modelo. Pedidos do grupo para os pontos que não dão para adaptar no código: [zzMaverick/BDSD#7](https://github.com/zzMaverick/BDSD/issues/7), de 03/12/2026 |
| F26 | Respostas do professor em 10/12/2026 às perguntas da issue #5 e da issue #7: (1) o mesmo fornecedor pode ter duas ofertas do mesmo produto em depósitos de cidades diferentes; (2) oferta com preço zero e estoque não aparece na vitrine ("não faz nem sentido"); (3) o "pedido de fornecimento entre fornecedor e grupo" é decisão do grupo, e outro fluxo, se necessário, é pedido com justificativa, com análise de cenários junto à Infraestrutura |

Quando F8 divergir de uma orientação do professor (F2, F3, F6, F7), vale a do professor, e a divergência é registrada como pendência para alinhamento com o grupo de Infraestrutura. Quando os próprios arquivos de F8 divergirem entre si, vale o que está implementado (script de tópicos, script do banco e código), e a divergência também é registrada.

As transcrições F6 e F7 têm muitos erros de reconhecimento. Só trechos sem ambiguidade são usados como fonte de requisito confirmado, sempre com a marcação de tempo do áudio (ex.: F7, 19:35). Trechos duvidosos aparecem apenas nas pendências.

### 1.5 Convenções

**Identificadores:** RF (requisito funcional), RNF (requisito não funcional), RD (requisito de dados), RN (regra de negócio), UC (caso de uso), CA (critério de aceitação), P (pendência).

**Origem:** identificador da fonte (F1 a F10, seção 1.4). F4 indica decisão do grupo.

**Status:**

| Status | Significado |
|---|---|
| Confirmado | Definido por fonte do professor (F1, F2, F3, F5, F6 ou F7) ou pelo acordo de integração entre os grupos (F8). Pode ser testado |
| Proposto | Decisão do grupo. Pode mudar até a versão 1.0 |
| Pendente | Depende de resposta externa. A pendência correspondente é indicada |

### 1.6 Glossário

| Termo | Definição |
|---|---|
| Produto | Item do catálogo, com categoria, unidade e tipo de transporte (F2, bloco 2) |
| Categoria | Classificação do produto. Forma de cadastro em aberto (P-10) |
| Unidade | Unidade de medida em que o produto é negociado: `KG`, `TON`, `UN`, `CX` ou `L` (F8, confirmado por F11) |
| Peso unitário | Peso de uma unidade do produto, em kg. Opcional. Permite calcular o peso da carga quando a unidade não é de massa (`UN`, `CX`, `L`) (F11) |
| Tipo de transporte | Atributo do produto que indica como ele precisa ser transportado (F2, bloco 2). Exemplo citado pelo professor: câmara frigorífica (F7, 25:43). Logística/Frete usa esse atributo para escolher as transportadoras que podem levar o produto (F6, 10:33; F7, 24:56 a 25:21). Valores: `GRANEL`, `REFRIGERADO`, `CARGA_SECA` ou `PERIGOSO` (F8, confirmado por F11, que usa a mesma lista na cotação e no cadastro de veículos) |
| Perfil | Papel de uma empresa no portal: fornecedor, comprador ou transportadora. Uma empresa pode ter os três perfis ao mesmo tempo, e o que o usuário acessa depende do perfil (F6) |
| Fornecedor | Empresa (CNPJ) com perfil de fornecedor, cadastrada no módulo Usuários/Acesso (F2, bloco 1) |
| Fornecimento | Registro em que um fornecedor oferece um produto, com preço, quantidade e origem (F2, bloco 3). É o mesmo que "relação de fornecimento": o fornecedor coloca o produto "na prateleira" para os compradores visualizarem (F7, 29:16 a 29:34). Corresponde ao passo 1 do fluxo do diagrama: "Fornecedor publica fornecimento" |
| Demanda | Necessidade de compra registrada por um comprador, por exemplo "15 mil litros de leite por mês durante um ano". Não significa compra efetiva (F7, 2:03 a 2:28 e 26:51 a 27:11). Responsabilidade de outro grupo |
| Estoque | Quantidade de um produto ofertada por um fornecedor. Dividida em quantidade disponível e quantidade reservada (F6). O estoque é controlado por fornecimento, ou seja, por produto e por fornecedor: cada fornecedor tem o seu estoque e o seu preço para o mesmo produto (F14) |
| Quantidade disponível | Parte do estoque que pode ser negociada e que fica visível para quem quer comprar (F6) |
| Quantidade reservada | Parte do estoque bloqueada por um pedido em andamento. Volta a ficar disponível se o pedido for cancelado e sai do estoque se a venda for concluída (F6) |
| Origem | Local de coleta do produto ofertado, em cidade e UF (F11). Fica no fornecimento, como em F2 (bloco Fornecimentos). Em F6 (10:58), a origem do frete é o endereço do fornecedor |
| Evento | Mensagem publicada no Kafka que informa algo que já aconteceu |
| Token | Credencial temporária de acesso. O diagrama cita JWT/OAuth2 (F2, infraestrutura) |

---

## 2. Contexto

### 2.1 Atores

| Ator | Interação com os nossos serviços | Status |
|---|---|---|
| Fornecedor | Cadastra produtos (F7, 1:46) e publica fornecimentos com preço (F2, fluxo passo 1; F6; F7, 29:16) | Confirmado |
| Comprador | Cadastra produtos, porque precisa deles para registrar demandas (F7, 1:39 a 2:03). Consulta os fornecimentos e o estoque disponível (F6, 9:26; F7, 29:29) | Confirmado |
| Administrador | Aparece como cliente no diagrama. Permissões nos nossos serviços não definidas | Pendente (P-07) |
| Serviços de outros grupos | Publicam e consomem eventos via Kafka | Ver seção 9 |

Uma mesma empresa pode ter os perfis de fornecedor, comprador e transportadora ao mesmo tempo, e o acesso de cada usuário depende do perfil (F6, 1:34 a 1:50). Os nossos serviços autorizam cada operação pelo perfil, não só pela autenticação.

### 2.2 Interfaces esperadas de outros módulos

| Módulo | O que esperamos dele | Status |
|---|---|---|
| Autenticação (`identity-service`, chamado de `usuarios-service` no kit) | Cadastro de empresas e escopos (F7, 19:09). Token JWT RS256 com `sub`, `tenant_id` (empresa ativa), `group_id`, `active_scope` (`SUPPLIER`, `BUYER`, `CARRIER` ou `TENANT_ADMIN`), `roles`, `permissions` e `exp`; chaves públicas em `/.well-known/jwks.json` (F10). O token também traz `iss` (`identity-service`), `aud` (`b2b-platform`), `platform_role` e `view_mode`; o token do login, antes da escolha de empresa e escopo, não tem empresa (F12). Access token de 15 minutos (F8). Evento `empresa_cadastrada` com chave `tenant_id` (F10) | Confirmado (alinhamento com o kit: P-34) |
| Gateway (grupo de Infraestrutura) | Gateway Nginx na porta 8080: rotas `/api/v1/produtos` e `/api/v1/fornecimentos`, limite de 100 requisições por segundo por IP e repasse do cabeçalho `X-Correlation-Id` (F8). A validação do token é feita em cada serviço, não no gateway (F8, `services/common/auth.py`) | Confirmado |
| Mercado, Negociação/Leilão e Pedidos (`pedidos-service`) | Eventos `pedido_criado` e `pedido_atualizado` com identificação do fornecimento, quantidade e situação (criado, cancelado, venda concluída). O pedido é criado na abertura do leilão ou da negociação, antes do fechamento, e é ele que reserva o estoque; no leilão, o solicitante é o Mercado, e o comprador só é definido quando o leilão fecha (F14). Por isso o `compradorId` pode vir vazio no `pedido_criado` | Confirmado o momento (F14) e o contrato do evento (F17) |
| Mercado (`mercado-service`) | Consome `produto_cadastrado`, `produto_atualizado`, `fornecimento_criado`, `fornecimento_atualizado` e `estoque_atualizado` (F8, `CONTRACTS.md`; F18; contrato de eventos v2.5). Não consome `produto_excluido`: as demandas de produto excluído são canceladas pelo grupo de Compra e Demanda (F18, DG-47) | Confirmado |
| Compra e Demanda (`demanda-service`) | Consome `produto_cadastrado` e `produto_excluido` (desativa o produto na cópia local e cancela as demandas dele) e, opcionalmente, `produto_atualizado`. Não consome `estoque_atualizado` (F8, `CONTRACTS.md`; F20) | Confirmado |
| Logística/Transporte (`logistica-service`) | Precisa do tipo de transporte do produto para escolher as transportadoras (F6, 10:33; F7, 24:56). Recebe o tipo de transporte, o peso da carga (`pesoKg`) e a origem pelo `pedido_criado`, que o grupo de Pedidos preenche a partir do produto e do fornecimento; não consome `produto_cadastrado`. Plano B, se Pedidos não incluir os campos: consumir `produto_cadastrado` e `produto_atualizado` e guardar cópia local (F11) | Confirmado (depende do grupo de Pedidos aceitar os campos) |
| Banco de Dados | Banco único PostgreSQL 16 `portal_b2b` com um schema por serviço (`produtos` e `fornecimentos`). DDL feito pelo grupo de Banco de Dados com o usuário `portal_ddl`. Os serviços usam os usuários `svc_produtos` e `svc_fornecimentos`, só com DML no próprio schema (F8) | Confirmado (ajuste no DDL: P-28; permissões: P-32) |
| Infraestrutura | Cluster Redpanda (compatível com Kafka) na porta 19092, tópicos e DLTs criados pelo script do kit, Schema Registry embutido na porta 18081, Prometheus, Grafana, Loki e Jaeger (F8) | Confirmado |
| UX/UI | Front-end `/app/produtos` e padrões visuais, consumindo a API pelo gateway e exibindo `title`, `detail` e `correlationId` dos erros (F8) | Confirmado |
| Teste | Testes de contrato, integração, carga (k6) e caos sobre os nossos serviços, com as metas da seção 4 (F8) | Confirmado |

### 2.3 Premissas

1. A autenticação usa JWT assinado com RS256 pelo serviço de Autenticação. Cada serviço valida o token localmente com a chave pública do `kid` do token, obtida do endpoint `/.well-known/jwks.json` e guardada em cache por 1 hora (F10). Isso substitui o HS256 com chave compartilhada do kit (F8).
2. Cada serviço tem o seu próprio schema no banco `portal_b2b`, e nenhum outro serviço acessa esse schema (F2, legenda "Banco de dados próprio de cada serviço"; F8, seção 5.1 do guia).
3. Toda comunicação de negócio entre módulos acontece por eventos no cluster Redpanda, compatível com a API do Kafka. Chamadas REST ocorrem apenas entre front-end, gateway e serviços (F2, legenda; F8, seção 3 do guia).
4. Os serviços rodam em contêineres Docker, em duas instâncias cada (`app1-*` e `app2-*`), atrás do gateway (F7, 21:58; F8, `docker-compose.yml`).

---

## 3. Requisitos funcionais

### 3.1 Serviço de Produtos

| ID | Requisito | Origem | Status |
|---|---|---|---|
| RF-01 | O sistema deve permitir que empresas com perfil de fornecedor ou de comprador cadastrem produto com nome, categoria, unidade e tipo de transporte | F1, F2, F7, F8 | Confirmado (perfil comprador confirmado pelo professor, F14) |
| RF-02 | O sistema deve permitir consultar produtos, em lista paginada (com filtro por categoria) e por identificador | F4, F8 | Confirmado |
| RF-03 | O sistema deve permitir alterar um produto cadastrado, desde que ele não tenha movimentação (RN-12) | F5, F16 | Confirmado |
| RF-04 | O sistema deve permitir excluir um produto, desde que ele não tenha movimentação (RN-12, RN-13) | F5, F16 | Confirmado |
| RF-05 | O sistema deve aceitar só categorias de uma lista fixa | F1, F2, F16 | Confirmado (conteúdo da lista: P-10) |
| RF-06 | Ao cadastrar um produto, o serviço deve publicar o evento `produto_cadastrado`, com chave `produtoId` | F2, F5, F8 | Confirmado |
| RF-07 | Ao alterar um produto, o serviço deve publicar um evento de alteração de produto | F5 | Confirmado (evento `produto_atualizado`, P-26; tópico a criar no kit, K14) |
| RF-08 | Ao excluir um produto, o serviço deve publicar um evento de exclusão de produto | F5 | Confirmado (evento `produto_excluido`, P-26; tópico a criar no kit, K14) |

### 3.2 Serviço de Fornecimentos

| ID | Requisito | Origem | Status |
|---|---|---|---|
| RF-09 | O fornecedor deve poder criar um fornecimento (relação de fornecimento) informando produto, preço, quantidade e origem | F1, F2, F8 | Confirmado |
| RF-10 | O sistema deve permitir que compradores consultem os fornecimentos, em lista e por identificador, incluindo a quantidade disponível | F6, F7, F8 | Confirmado |
| RF-11 | O fornecedor deve poder alterar a sua oferta (repor quantidade e mudar o preço) e encerrá-la, zerando o estoque (RN-14, RN-15) | F4, F16 | Confirmado (tópico do evento: P-37) |
| RF-12 | Ao criar um fornecimento, o serviço deve publicar o evento `fornecimento_criado`, com chave `fornecimentoId` | F2, F8 | Confirmado |
| RF-13 | O serviço deve manter, para cada fornecimento, a quantidade disponível e a quantidade reservada | F1, F2, F6 | Confirmado (granularidade por fornecimento: F14; ajuste no DDL do kit: P-28) |
| RF-14 | Ao consumir o evento de criação de pedido, o serviço deve reservar a quantidade do pedido: subtrair da quantidade disponível e somar à quantidade reservada | F2, F5, F6 | Confirmado (momento: o pedido é criado na abertura do leilão ou da negociação, F14; contrato do evento: F17) |
| RF-15 | Sempre que o estoque mudar, o serviço deve publicar o evento `estoque_atualizado`, com chave `fornecimentoId` | F2, F5, F8 | Confirmado |
| RF-16 | O serviço de Fornecimentos deve consumir os eventos de produto para manter uma referência local dos produtos válidos | F5, F8, F4 | Confirmado para `produto_cadastrado` (F8). Alteração e exclusão: `produto_atualizado` e `produto_excluido` (P-26) |
| RF-17 | O serviço de Fornecimentos deve consumir o evento `empresa_cadastrada` para reconhecer as empresas com perfil de fornecedor | F2, F8 | Confirmado (conteúdo do evento: P-12) |
| RF-18 | O sistema deve publicar e consumir eventos de pedido de fornecimento entre fornecedor e grupo | F5, F26 | Atendido por `fornecimento_criado` (P-13) |
| RF-19 | Ao consumir o evento de cancelamento de pedido, o serviço deve devolver a quantidade reservada à quantidade disponível | F6, F17 | Confirmado (status `CANCELADO`, F17) |
| RF-20 | Ao consumir o evento de conclusão da venda, o serviço deve dar baixa definitiva na quantidade reservada | F6, F17 | Confirmado (status `VENDA_CONCLUIDA`, publicado uma vez por pedido no fechamento da negociação, F17) |
| RF-21 | Os eventos de produto devem conter o tipo de transporte e o peso unitário, para que o grupo de Pedidos os repasse à Logística/Transporte no `pedido_criado` (ou para que a Logística os consuma no plano B) | F6, F4, F11 | Confirmado |

**Justificativa do RF-13, RF-14, RF-19 e RF-20:** na aula 2, o professor diz ao grupo que, "a partir do momento de entrar no leilão ou fizer uma negociação, tem que fechar um pedido, tem que bloquear" o estoque (F7, 21:03). Na aula 1 (F6, 8:13 a 9:42), ele descreve que, ao criar um pedido, o produto sai do estoque e fica bloqueado no pedido, enquanto o restante continua visível para quem quer comprar. Se o pedido for cancelado, a quantidade volta ao estoque. Se a negociação terminar em venda, a operação é finalizada. Ele chama a operação de transação.

**Justificativa do RF-16:** as orientações de integração (F5) exigem que o módulo consuma eventos de produto. Com Produtos e Fornecimentos em schemas separados e sem acesso cruzado (F2, F8), o serviço de Fornecimentos precisa saber quais produtos existem sem consultar o schema de Produtos. Consumir os eventos de produto atende às duas exigências.

---

## 4. Requisitos não funcionais

| ID | Requisito | Categoria | Origem | Status |
|---|---|---|---|---|
| RNF-01 | Todos os endpoints de negócio dos dois serviços exigem autenticação. Requisição sem token é recusada com HTTP 401 | Segurança | F3, F8 | Confirmado |
| RNF-02 | Requisição com token expirado ou inválido é recusada com HTTP 401, e o cliente precisa se autenticar novamente. Token de outro emissor ou de outra audiência é inválido. Token válido sem empresa ou escopo selecionado é recusado com HTTP 403 (`CONTEXTO_NAO_SELECIONADO`), e a falha do serviço de chaves responde HTTP 503, para que a tela não encerre a sessão por um problema da plataforma | Segurança | F3, F8, F12 | Confirmado |
| RNF-03 | Requisição autenticada sem o perfil necessário é recusada com HTTP 403 | Segurança | F6, F8 | Confirmado (permissões por operação: P-07) |
| RNF-04 | A comunicação de negócio entre módulos é feita por eventos no cluster Redpanda, compatível com a API do Kafka | Interoperabilidade | F2, F5, F8 | Confirmado |
| RNF-05 | Cada serviço usa apenas o próprio schema do banco `portal_b2b` (`produtos` ou `fornecimentos`). Nenhum serviço consulta ou altera schemas de outro | Manutenibilidade | F2, F8 | Confirmado |
| RNF-06 | O processamento de eventos consumidos é idempotente: o `eventId` é registrado na tabela `processed_events` do próprio schema, na mesma transação da alteração de dados, e um evento repetido é ignorado | Confiabilidade | F8, F4 | Confirmado |
| RNF-07 | Todo evento publicado usa o `aggregateId` como chave da mensagem: `produtoId` nos eventos de produto e `fornecimentoId` nos eventos de fornecimento e de estoque | Confiabilidade | F8, F4 | Confirmado (divergência no guia do kit: P-33) |
| RNF-08 | Os produtores são configurados com `acks=all` e `enable.idempotence=true` | Confiabilidade | F8, F4 | Confirmado |
| RNF-09 | Nenhum evento publicado contém token de acesso | Segurança | F4 | Proposto |
| RNF-10 | Um evento que falha depois de 3 tentativas, com espera de 1, 2 e 4 segundos, é enviado ao tópico `produtos.dlt` ou `fornecimentos.dlt`, sem bloquear o consumo dos demais | Confiabilidade | F8, F4 | Confirmado |
| RNF-11 | Os serviços registram logs em JSON na saída padrão, com o `correlationId` em todas as linhas. O `correlationId` vem do cabeçalho `X-Correlation-Id` ou é gerado (UUID v4) e é repassado nos eventos publicados | Manutenibilidade | F8 | Confirmado |
| RNF-12 | Os serviços são executáveis em contêiner Docker | Portabilidade | F2, F7, F8 | Confirmado ("vocês precisam trabalhar com docker", F7, 21:48 a 21:58) |
| RNF-13 | Os eventos são publicados em JSON com o envelope canônico: `eventId`, `eventType`, `eventVersion`, `timestamp`, `source`, `correlationId`, `aggregateId` e `payload` | Interoperabilidade | F8 | Confirmado (uso do Schema Registry: P-08) |
| RNF-14 | A reserva de estoque é atômica: reservas simultâneas para o mesmo fornecimento não podem, somadas, ultrapassar a quantidade disponível | Confiabilidade | F6, F8, F4 | Confirmado (comportamento quando falta estoque: evento `reserva_estoque_recusada`, F17) |
| RNF-15 | As telas seguem o padrão visual definido pela equipe de UX: visual limpo, verde e branco, linhas finas nas bordas dos campos | Usabilidade | F7, F8 | Confirmado. Responsabilidade do grupo de UX/UI (F8) |
| RNF-16 | As telas têm modo escuro, em cinza escuro e preto, com destaques em verde mais escuro | Usabilidade | F7, F8 | Confirmado. Responsabilidade do grupo de UX/UI (F8) |
| RNF-17 | As telas atendem a requisitos de acessibilidade | Usabilidade | F7, F8 | Confirmado. Responsabilidade do grupo de UX/UI (F8) |
| RNF-18 | As telas são responsivas | Usabilidade | F7, F8 | Confirmado. Responsabilidade do grupo de UX/UI (F8) |
| RNF-19 | As rotas de negócio usam os prefixos `/api/v1/produtos` e `/api/v1/fornecimentos`. Fora de `/api/v1` só existem as rotas técnicas do RNF-22 | Interoperabilidade | F8 | Confirmado |
| RNF-20 | Toda resposta de erro (4xx e 5xx) segue a RFC 7807, com `Content-Type: application/problem+json` e os campos `type`, `title`, `status`, `detail`, `instance`, `correlationId` e `timestamp` | Interoperabilidade | F8 | Confirmado |
| RNF-21 | Toda listagem é paginada com `page` e `size`. Pedido com `size` maior que 100 é recusado com HTTP 422 | Desempenho | F8 | Confirmado |
| RNF-22 | Cada serviço expõe `GET /health` (processo vivo), `GET /health/ready` (200 se PostgreSQL e Redpanda respondem, 503 se não), `GET /metrics` (formato Prometheus, com requisições por código de status e tempo de resposta) e `GET /docs` com `GET /openapi.json` | Manutenibilidade | F8 | Confirmado |
| RNF-23 | Cada instância do serviço usa no máximo 5 conexões com o banco | Desempenho | F8 | Confirmado |
| RNF-24 | Cada serviço se conecta ao banco com o próprio usuário (`svc_produtos` ou `svc_fornecimentos`), que só tem permissão de leitura e escrita de dados no próprio schema. O usuário administrativo `portal_admin` nunca é usado pelos serviços | Segurança | F8 | Confirmado (falha no script do kit: P-32) |
| RNF-25 | Metas de desempenho: leitura com p95 de até 500 ms com 200 requisições simultâneas, escrita com p95 de até 1000 ms e menos de 1% de respostas 5xx sob estresse | Desempenho | F8 (metas do Grupo de Teste) | Confirmado |
| RNF-26 | Os serviços não guardam estado de negócio em memória. Todo estado fica no banco, para que as duas instâncias de cada serviço respondam igual | Confiabilidade | F8, F4 | Confirmado |

**Justificativas técnicas:**

- **RNF-06:** em caso de falha do consumidor entre o processamento da mensagem e o registro do offset, o Kafka entrega a mensagem novamente (semântica "at least once", documentação do Apache Kafka, seção *Message Delivery Semantics*). Sem idempotência, uma mesma reserva de estoque poderia ser aplicada duas vezes. O registro precisa estar no banco, e não na memória do processo, porque a memória se perde quando o serviço reinicia, e as duas instâncias do serviço não compartilham memória (RNF-26).
- **RNF-07:** o Kafka garante ordem apenas dentro de uma partição, e mensagens com a mesma chave vão para a mesma partição (documentação do Apache Kafka, seção *Topics and Partitions*). Usar o identificador da entidade como chave preserva a ordem dos eventos de um mesmo produto ou fornecimento dentro de cada tópico.
- **RNF-08:** são os padrões do produtor desde o Kafka 3.0 (KIP-679). Um defeito impediu que fossem aplicados nas versões 3.0.0 e 3.1.0, corrigido em 3.0.1, 3.1.1 e 3.2.0 (notas de atualização do Apache Kafka). A biblioteca comum do kit já configura os dois valores (F8, `services/common/events.py`).
- **RNF-09:** o token expira, e o evento permanece armazenado no Kafka durante o período de retenção (7 dias nos tópicos do kit, F8). Gravar o token no evento expõe uma credencial. O evento leva apenas o identificador de quem executou a ação.
- **RNF-14:** o professor trata a reserva como transação (F6, 9:18) e levanta o caso de 30 compradores querendo o mesmo produto na mesma hora (F6, 14:40). Se duas reservas lerem o mesmo saldo e gravarem em seguida, as duas podem ser aceitas e o estoque fica negativo. A verificação do saldo e a reserva precisam acontecer na mesma operação atômica. O boilerplate do kit também proíbe estoque negativo (F8, `fornecimentos-service/main.py`).
- **RNF-24:** é o princípio do menor privilégio. Se o serviço for comprometido, o atacante fica limitado ao schema do serviço e não consegue criar, apagar ou alterar tabelas.
- **RNF-26:** o gateway distribui as requisições entre `app1` e `app2` de cada serviço (F8, `docker-compose.yml` e `gateway/nginx.conf`). Um produto guardado na memória de `app1` não existiria para `app2`. Os boilerplates do kit guardam os dados em dicionários na memória e precisam ser substituídos por acesso ao banco.
- **RNF-25:** as metas são do Grupo de Teste, que vai reprovar o serviço que não as atingir (F8, seção 10.2 do guia).

---

## 5. Requisitos de dados

| ID | Entidade | Atributos | Origem | Status |
|---|---|---|---|---|
| RD-01 | Produto | Identificador, nome, categoria, unidade e tipo de transporte, todos obrigatórios | F1, F2, F8 | Confirmado |
| RD-02 | Produto | Descrição | F4 | Proposto (P-06) |
| RD-03 | Fornecimento | Identificador, fornecedor (empresa), produto, preço, quantidade, origem (cidade e UF) | F1, F2, F8, F11 | Confirmado |
| RD-04 | Fornecimento | Preço e quantidades com até 2 casas decimais (`NUMERIC(12,2)` no banco do kit). Quantidades decimais permitem unidades como KG e L. O preço é em reais (BRL). Desde 04/12/2026 (F25), as quantidades são inteiras até 2147483647, porque `public.fornecimento.quantidade_disponivel` é `INT`; o preço continua com 2 casas | F8, F4 | Confirmado (moeda: real brasileiro, P-15) |
| RD-05 | Categoria | Lista fixa | F1, F16 | Confirmado (conteúdo da lista: P-10) |
| RD-06 | Estoque do fornecimento | Quantidade disponível e quantidade reservada | F6 | Confirmado (a tabela do kit só tem a disponível: P-28) |
| RD-07 | Controle de eventos | Tabela `processed_events` (`event_id`, `processed_at`) em cada schema | F8 | Confirmado |
| RD-08 | Produto | Peso unitário em kg, opcional, com até 3 casas decimais | F11 | Confirmado |

---

## 6. Regras de negócio

### 6.1 Regras definidas

| ID | Regra | Origem | Status |
|---|---|---|---|
| RN-01 | Um fornecimento relaciona um fornecedor e um produto | F1, F2 | Confirmado |
| RN-02 | Apenas empresas com perfil de fornecedor podem criar fornecimentos | F1, F2, F6, F8 | Confirmado |
| RN-03 | Um fornecimento só pode referenciar um produto existente no catálogo | F4 | Proposto |
| RN-04 | Uma empresa pode ter os perfis de fornecedor, comprador e transportadora ao mesmo tempo. O usuário escolhe o escopo em que está atuando, e o token informa esse escopo em `active_scope` | F6, F10 | Confirmado |
| RN-05 | Um mesmo produto pode ser ofertado por vários fornecedores | F6 | Confirmado |
| RN-06 | A quantidade reservada por um pedido volta a ficar disponível se o pedido for cancelado | F6 | Confirmado |
| RN-07 | A quantidade reservada por um pedido sai do estoque quando a venda é concluída | F6 | Confirmado |
| RN-08 | Empresas com perfil de fornecedor ou de comprador podem cadastrar produtos | F7 (1:17 a 1:49), F14 | Confirmado pelo professor (o guia do kit, que restringe o comprador, precisa ser corrigido) |
| RN-09 | Todo produto tem um tipo de transporte definido | F7 (25:21), F8 (`tipo_transporte NOT NULL`), F11 | Confirmado |
| RN-10 | O fornecedor de um fornecimento é a empresa do token (`empresaId`). O serviço ignora qualquer identificador de fornecedor enviado no corpo da requisição | F4 | Proposto |
| RN-11 | O estoque nunca fica negativo. Uma operação que pede mais do que a quantidade disponível é recusada, com HTTP 422 quando a operação vem por REST | F8, F6 | Confirmado (falta de estoque em evento de pedido: evento `reserva_estoque_recusada`, F17) |
| RN-12 | Um produto só pode ser alterado ou excluído enquanto não tiver movimentação: nenhum fornecimento (estoque) e nenhum pedido. Com movimentação, não pode ser alterado nem excluído. Mudança de especificação (por exemplo, outro modelo ou outra cor) é outro produto, com novo cadastro | F16 (01:00 a 02:00) | Confirmado (quem pode alterar e excluir: P-07) |
| RN-13 | O produto sem movimentação que foi cadastrado errado pode ser apagado (exclusão física) | F16 (01:00) | Confirmado |
| RN-14 | O estoque de uma oferta não é cancelado nem apagado, porque o histórico de vendas precisa ser mantido para análise. O fornecedor que não quer mais trabalhar com um produto encerra a oferta zerando o estoque dela | F16 (02:00 a 03:00) | Confirmado |
| RN-15 | O fornecedor pode alterar a oferta: repor quantidade e mudar o preço. O novo preço vale para todo o estoque da oferta, inclusive para as unidades que já estavam nela. O cálculo do preço (custo, margem) é do fornecedor; o sistema só registra o preço informado | F16 (03:32 a 06:39) | Confirmado |
| RN-16 | Preço e quantidade podem ser zero. A oferta com quantidade zero ou com preço zero não aparece para os compradores, mas continua guardada para o histórico | F16 (06:39 a 07:10), F19 | Confirmado (o caso de preço zero com quantidade maior que zero foi confirmado no F19) |
| RN-17 | Qualquer empresa pode alterar ou excluir um produto do catálogo, enquanto ele não tiver movimentação. A regra da movimentação (RN-12) é o cuidado para não prejudicar outra empresa que já tem fornecimento do produto | F19 | Confirmado |
| RN-18 | O administrador da empresa (`TENANT_ADMIN`) pode tudo o que a própria empresa pode nos nossos serviços: cadastrar, alterar e excluir produtos e cadastrar, alterar e encerrar as ofertas da empresa | F19 | Confirmado |

### 6.2 Regras em aberto

As perguntas abaixo não têm resposta nas fontes. Não devem ser testadas até a definição.

| Pendência | Pergunta |
|---|---|
| P-16 | Como o serviço avisa o grupo de Pedidos quando chega um pedido com quantidade maior que a disponível? |
| P-20 | O mesmo fornecedor pode ter mais de um fornecimento do mesmo produto? O professor considera "não usual" e pediu um caso para analisar (F14) |

---

## 7. Casos de uso

### UC-01 Cadastrar produto

- **Ator:** empresa com perfil de fornecedor ou de comprador (RN-08)
- **Pré-condição:** ator autenticado com token válido
- **Fluxo principal:**
  1. O ator envia os dados do produto.
  2. O serviço valida os dados obrigatórios.
  3. O serviço grava o produto.
  4. O serviço publica `produto_cadastrado`.
  5. O serviço retorna HTTP 201 com o identificador do produto.
- **Fluxos alternativos:**
  - A1. Token ausente, expirado ou inválido: o serviço retorna HTTP 401. Nada é gravado nem publicado.
  - A2. Dados obrigatórios ausentes ou inválidos: o serviço retorna HTTP 422 indicando os campos com erro. Nada é gravado nem publicado.
  - A3. Perfil ativo sem permissão de cadastro (por exemplo, apenas transportadora): o serviço retorna HTTP 403. Nada é gravado nem publicado.
- **Requisitos relacionados:** RF-01, RF-06, RN-08, RNF-01, RNF-02, RNF-03

### UC-02 Publicar fornecimento

- **Ator:** Fornecedor
- **Pré-condição:** fornecedor autenticado com token válido
- **Fluxo principal** (F2, fluxo passo 1):
  1. O fornecedor informa produto, preço, quantidade e origem. O fornecedor é a empresa do token (RN-10).
  2. O serviço valida os dados e verifica se o produto existe na referência local de produtos (RN-03, RF-16).
  3. O serviço grava o fornecimento.
  4. O serviço publica `fornecimento_criado`.
  5. O serviço retorna HTTP 201 com o identificador do fornecimento.
- **Fluxos alternativos:**
  - A1. Token ausente, expirado ou inválido: HTTP 401. Nada é gravado nem publicado.
  - A2. Perfil ativo diferente de fornecedor: HTTP 403 (RN-02).
  - A3. Produto inexistente: HTTP 422. Nada é gravado nem publicado.
  - A4. Dados inválidos: HTTP 422 indicando os campos com erro (padrão de validação do FastAPI, base do kit). Nada é gravado nem publicado.
  - Todas as respostas de erro seguem a RFC 7807 (RNF-20).
- **Requisitos relacionados:** RF-09, RF-12, RN-01, RN-02, RN-03, RN-10, RNF-20

### UC-03 Reservar, liberar e baixar estoque a partir de eventos de pedido

- **Ator:** serviço de Pedidos (P-02)
- **Pré-condição:** fornecimento existente
- **Fluxo principal (reserva):**
  1. O serviço de Fornecimentos consome o evento de criação de pedido.
  2. O serviço verifica se o identificador do evento já foi processado.
  3. Em uma única operação atômica, o serviço confere se há quantidade disponível suficiente, subtrai a quantidade do pedido da quantidade disponível e a soma à quantidade reservada (RNF-14).
  4. O serviço publica `estoque_atualizado`.
- **Fluxos alternativos:**
  - A1. Evento já processado: o serviço ignora o evento e não publica novo `estoque_atualizado` (RNF-06).
  - A2. Evento com formato inválido ou que falha após as tentativas: o evento vai para o tópico de erro (RNF-10).
  - A3. Quantidade do pedido maior que a disponível: o serviço não reserva e publica `reserva_estoque_recusada`, e o serviço de Pedidos cancela o pedido (P-16, F17).
  - A4. Pedido cancelado: o serviço devolve a quantidade reservada à quantidade disponível e publica `estoque_atualizado` (RF-19, RN-06).
  - A5. Venda concluída: o serviço retira a quantidade reservada do estoque e publica `estoque_atualizado` (RF-20, RN-07).
- **Requisitos relacionados:** RF-13, RF-14, RF-15, RF-19, RF-20, RNF-06, RNF-10, RNF-14

---

## 8. Critérios de aceitação

```gherkin
CA-01 (RNF-01)
Dado uma requisição sem token de acesso
Quando o cliente chama qualquer endpoint do serviço de Produtos ou de Fornecimentos
Então a resposta tem status 401
E nenhum dado é retornado

CA-02 (RNF-02)
Dado um token cuja data de expiração já passou
Quando o cliente chama qualquer endpoint do serviço de Produtos ou de Fornecimentos
Então a resposta tem status 401
E nenhum dado é retornado

CA-03 (RF-01, RF-06, RN-08)
Dado um usuário autenticado com perfil de fornecedor ou de comprador
Quando ele cadastra um produto com dados válidos
Então a resposta tem status 201 e contém o identificador do produto
E o evento produto_cadastrado é publicado com o identificador do produto como chave

CA-04 (RF-03, RF-07)
Dado um produto cadastrado
Quando um usuário autorizado altera o produto
Então o evento produto_atualizado é publicado com o identificador do produto como chave

CA-05 (RF-04, RF-08)
Dado um produto cadastrado
Quando um usuário autorizado exclui o produto
Então o evento produto_excluido é publicado com o identificador do produto como chave

CA-06 (RF-09, RF-12)
Dado um fornecedor autenticado
E um produto existente no catálogo
Quando o fornecedor cria um fornecimento com preço, quantidade e origem válidos
Então a resposta tem status 201
E o evento fornecimento_criado é publicado com o identificador do fornecimento como chave

CA-07 (RNF-06, UC-03)
Dado um evento de pedido já processado
Quando o mesmo evento é recebido novamente
Então as quantidades disponível e reservada do fornecimento não mudam
E nenhum novo evento estoque_atualizado é publicado

CA-08 (RNF-09)
Dado qualquer evento publicado pelos serviços de Produtos ou de Fornecimentos
Quando o conteúdo e os headers do evento são inspecionados
Então nenhum token de acesso está presente

CA-09 (UC-01 A1, UC-02 A1)
Dado uma requisição de cadastro com token expirado
Quando o serviço recusa a requisição
Então nenhum registro é gravado
E nenhum evento é publicado

CA-10 (RF-14, UC-03)
Dado um fornecimento com 100 unidades disponíveis e 0 reservadas
Quando o serviço consome a criação de um pedido de 30 unidades desse fornecimento
Então o fornecimento passa a ter 70 unidades disponíveis e 30 reservadas
E o evento estoque_atualizado é publicado

CA-11 (RF-19, RN-06, UC-03 A4)
Dado um fornecimento com 70 unidades disponíveis e 30 reservadas por um pedido
Quando o serviço consome o cancelamento desse pedido
Então o fornecimento passa a ter 100 unidades disponíveis e 0 reservadas
E o evento estoque_atualizado é publicado

CA-12 (RF-20, RN-07, UC-03 A5)
Dado um fornecimento com 70 unidades disponíveis e 30 reservadas por um pedido
Quando o serviço consome a conclusão da venda desse pedido
Então o fornecimento passa a ter 70 unidades disponíveis e 0 reservadas
E o evento estoque_atualizado é publicado

CA-13 (RNF-03, RN-02)
Dado um usuário autenticado cujo perfil ativo é apenas transportadora
Quando ele tenta criar um fornecimento
Então a resposta tem status 403
E nenhum registro é gravado
E nenhum evento é publicado

CA-14 (RF-10)
Dado um usuário autenticado com perfil de comprador
E fornecimentos cadastrados
Quando ele consulta os fornecimentos
Então a resposta tem status 200
E cada fornecimento retornado informa a quantidade disponível

CA-15 (RNF-21)
Dado um usuário autenticado
Quando ele lista produtos ou fornecimentos com size=101
Então a resposta tem status 422
E o corpo segue a RFC 7807

CA-16 (RNF-20, RNF-11)
Dado uma requisição com o cabeçalho X-Correlation-Id "abc-123"
Quando o serviço responde com erro 4xx ou 5xx
Então o Content-Type é application/problem+json
E o corpo contém type, title, status, detail, instance, timestamp e correlationId igual a "abc-123"

CA-17 (RNF-22)
Dado que o PostgreSQL ou o Redpanda está fora do ar
Quando o cliente chama GET /health/ready
Então a resposta tem status 503
E GET /health continua respondendo 200

CA-18 (RNF-13, RNF-07, RF-12)
Dado um fornecimento criado com sucesso
Quando o evento fornecimento_criado é lido no tópico
Então a mensagem tem como chave o fornecimentoId
E o valor contém eventId, eventType, eventVersion, timestamp, source, correlationId, aggregateId e payload

CA-19 (RN-10)
Dado um fornecedor autenticado da empresa A
Quando ele cria um fornecimento enviando no corpo o identificador da empresa B como fornecedor
Então o fornecimento é gravado com a empresa A como fornecedora
```

Os valores numéricos dos CA-10 a CA-12 são exemplos para o teste, não regras de negócio. Os eventos de pedido citados seguem o contrato confirmado pelo grupo de Mercado, Negociação/Leilão e Pedidos (F17).

Nos CA-01 e CA-02, a resposta 401 segue a RFC 7807 (RNF-20), como faz a biblioteca comum do kit (F8, `services/common/auth.py`).

O Grupo de Teste já prevê dois testes que cobrem estes critérios (F8, seção 10.2 do guia): token de comprador tentando criar fornecimento deve receber 403 (CA-13) e evento repetido deve ser ignorado com registro em log (CA-07).

---

## 9. Eventos

Os tópicos, as chaves e os consumidores abaixo seguem o catálogo do kit de infraestrutura (F8, `CONTRACTS.md` e `scripts/init_topics.sh`). Cada evento tem o seu próprio tópico, com o mesmo nome do evento, 3 partições, fator de replicação 3 e retenção de 7 dias.

| Tópico | Serviço | Papel | Chave (`aggregateId`) | Outros consumidores (F8, F17, F18) | Status |
|---|---|---|---|---|---|
| `produto_cadastrado` | Produtos | Publica | `produtoId` | Fornecimentos, Demanda, Mercado, Pedidos | Confirmado |
| `produto_atualizado` | Produtos | Publica | `produtoId` | Fornecimentos, Mercado, Pedidos, Demanda (opcional) | Confirmado no contrato v2.5; tópico a criar no kit (K14) |
| `produto_excluido` | Produtos | Publica | `produtoId` | Fornecimentos, Demanda (F20); o Mercado não consome (F18, DG-47) | Confirmado no contrato v2.5; tópico a criar no kit (K14) |
| `fornecimento_criado` | Produtos | Consome (marca o produto como movimentado) | `fornecimentoId` | | Confirmado |
| `produto_cadastrado` | Fornecimentos | Consome | `produtoId` | | Confirmado |
| `produto_atualizado` e `produto_excluido` | Fornecimentos | Consome (cópia local dos produtos) | `produtoId` | | Confirmado |
| `fornecimento_criado` | Fornecimentos | Publica | `fornecimentoId` | Mercado, Pedidos | Confirmado |
| `fornecimento_atualizado` | Fornecimentos | Publica | `fornecimentoId` | Mercado | Confirmado no contrato v2.5; tópico a criar no kit (K14) |
| `estoque_atualizado` | Fornecimentos | Publica | `fornecimentoId` | Mercado, Pedidos | Confirmado |
| `reserva_estoque_recusada` | Fornecimentos | Publica | `pedidoId` | Pedidos | Confirmado (F17); tópico a criar no kit (K14) |
| `empresa_cadastrada` | Fornecimentos | Consome | `empresaId` | | Confirmado (conteúdo: P-12) |
| `pedido_criado` | Fornecimentos | Consome (reserva) | `pedidoId` | | Confirmado (F14, F17) |
| `pedido_atualizado` | Fornecimentos | Consome (cancelamento devolve, venda dá baixa) | `pedidoId` | | Confirmado (F17) |
| `produtos.dlt` | Produtos | Publica (falhas) | a do evento original | | Confirmado (1 partição, retenção de 14 dias) |
| `fornecimentos.dlt` | Fornecimentos | Publica (falhas) | a do evento original | | Confirmado (1 partição, retenção de 14 dias) |
| Pedido de fornecimento | Fornecimentos (`fornecimento_criado`) | Publica | `fornecimentoId` | | Decidido pelo grupo (P-13, F26) |

**Envelope e conteúdo.** Todos os eventos usam o envelope canônico do RNF-13. O conteúdo do `payload` de cada evento, com JSON Schema e exemplo, está no [Contrato de Eventos](contrato-eventos.md).

**Ordem entre tópicos.** Como cada evento tem o próprio tópico, o Kafka não garante a ordem entre eventos de tópicos diferentes, mesmo com a mesma chave (RNF-07). Isso afeta a proposta da P-26: se a alteração de produto ficar em um tópico separado, um consumidor pode receber a alteração antes do cadastro. O consumidor precisa tolerar essa situação, por exemplo comparando o `timestamp` ou uma versão do produto.

**Consumidores fora do catálogo.** No Kafka, cada serviço lê os tópicos com o próprio grupo de consumidores, de forma independente dos outros. O serviço de Fornecimentos consegue ler `pedido_criado` e `pedido_atualizado` mesmo sem constar como consumidor no `CONTRACTS.md`, mas o catálogo precisa ser atualizado para que o grupo de Pedidos saiba que existe essa dependência (P-02).

---

## 10. Matriz de rastreabilidade

| Requisito | Origem | Caso de uso | Critério de aceitação |
|---|---|---|---|
| RF-01 | F1, F2, F7 | UC-01 | CA-03 |
| RF-03 | F5 | | CA-04 |
| RF-04 | F5 | | CA-05 |
| RF-06 | F2, F5 | UC-01 | CA-03 |
| RF-07 | F5 | | CA-04 |
| RF-08 | F5 | | CA-05 |
| RF-09 | F1, F2 | UC-02 | CA-06 |
| RF-10 | F6, F7 | | CA-14 |
| RF-12 | F2 | UC-02 | CA-06 |
| RF-13, RF-14, RF-15 | F1, F2, F5, F6 | UC-03 | CA-07, CA-10 |
| RF-19 | F6 | UC-03 | CA-11 |
| RF-20 | F6 | UC-03 | CA-12 |
| RNF-01 | F3 | UC-01, UC-02 | CA-01 |
| RNF-02 | F3 | UC-01, UC-02 | CA-02, CA-09 |
| RNF-03 | F6 | UC-01, UC-02 | CA-13 |
| RNF-06 | F4 | UC-03 | CA-07 |
| RNF-09 | F4 | | CA-08 |
| RNF-07, RNF-13 | F8 | | CA-18 |
| RNF-11, RNF-20 | F8 | UC-01, UC-02 | CA-16 |
| RNF-21 | F8 | | CA-15 |
| RNF-22 | F8 | | CA-17 |
| RN-10 | F4 | UC-02 | CA-19 |

RNF-04, RNF-05, RNF-12, RNF-19, RNF-23, RNF-24 e RNF-26 são verificados por inspeção da configuração e do código. RNF-25 é verificado pelos testes de carga do Grupo de Teste. RNF-15 a RNF-18 são do grupo de UX/UI. Os demais requisitos sem critério estão com status Proposto ou Pendente.

---

## 11. Pendências

Pendências resolvidas continuam na tabela, marcadas, para manter o histórico. As pendências P-26 a P-33 surgiram da análise do kit de infraestrutura (F8).

| ID | Pergunta | A quem perguntar |
|---|---|---|
| P-01 | **Resolvida na versão 0.2.** O escopo do grupo é implementar os blocos 2 e 3 do diagrama e integrar com os demais | |
| P-02 | **Resolvida pelo F17, salvo o item (c).** Itens (a) e (b): o grupo de Pedidos inclui o `fornecimentoId` em `pedido_criado` e em todo `pedido_atualizado` e usa `CANCELADO` e `VENDA_CONCLUIDA`. O item (c) continua com a Infraestrutura (issue #12). Texto original: o exemplo de `pedido_criado` no guia do kit traz `pedidoId`, `negociacaoId`, `compradorId`, `fornecedorId`, `produtoId`, `quantidade`, `valorTotal` e `status`. Faltam: (a) o `fornecimentoId`, sem o qual não sabemos de qual oferta reservar se o fornecedor tiver mais de uma do mesmo produto (P-20); (b) os valores de `status` em `pedido_atualizado` que indicam cancelamento e venda concluída; (c) incluir o `fornecimentos-service` como consumidor de `pedido_criado` e `pedido_atualizado` no `CONTRACTS.md`, que hoje lista só a Logística | Grupo de Mercado, Negociação/Leilão e Pedidos; Infraestrutura |
| P-03 | **Resolvida pelo F14.** O estoque é controlado por fornecimento, ou seja, por produto e por fornecedor. Cada fornecedor pode ofertar o mesmo produto com preço e estoque próprios. É o que o grupo já implementou | |
| P-04 | **Resolvida pelo F10.** O token é JWT RS256, validado em cada serviço com a chave pública do serviço de Autenticação (JWKS). Claims `sub`, `tenant_id` e `active_scope`. Substitui a definição do kit (HS256, `empresaId`, `perfil`) | |
| P-05 | **Resolvida pelo F11.** A origem é o ponto de coleta do produto, em cidade e UF, como pediu a Logística (que a usa na cotação do frete). Coerente com F6 (10:58), em que a origem do frete é o endereço do fornecedor. Implementada na ESP-FRN-001 v1.2 | |
| P-06 | **Resolvida pelo F11.** A Logística confirmou as unidades `KG`, `TON`, `UN`, `CX`, `L` e os tipos de transporte `GRANEL`, `REFRIGERADO`, `CARGA_SECA`, `PERIGOSO`, sugeridos pelo boilerplate do kit. A descrição do produto (RD-02) continua sem confirmação | |
| P-07 | **Resolvida pelo F19.** Qualquer empresa altera ou exclui o produto sem movimentação (RN-17), e o administrador da empresa (`TENANT_ADMIN`) pode tudo o que a empresa pode (RN-18; ESP-PRD-001 v2.5 e ESP-FRN-001 v2.4). O administrador da plataforma (`platform_role` `PLATFORM_ADMIN`, F12) continua sem funções nos nossos serviços; o token desse perfil sem empresa selecionada recebe 403 `CONTEXTO_NAO_SELECIONADO`. Histórico: até 26/11/2026, o grupo tinha decidido que só a empresa que cadastrou alterava ou excluía e que o `TENANT_ADMIN` só consultava | |
| P-08 | **Parcialmente resolvida pelo F8.** Serialização em JSON com envelope canônico. O kit sobe o Schema Registry do Redpanda com compatibilidade `BACKWARD`, mas a biblioteca comum publica JSON sem registrar schema. Falta saber se o registro é obrigatório | Infraestrutura |
| P-09 | **Resolvida pelo F16.** O produto sem movimentação que foi cadastrado errado pode ser apagado (exclusão física, RN-13). O produto com movimentação não pode ser excluído (RN-12), então não existe fornecimento ativo de produto excluído. A tabela `produto` do kit não precisa de coluna de situação | |
| P-10 | **Resolvida pelo F16 e pelo F19.** A categoria é uma lista fixa definida pelo grupo: `GRAOS`, `INSUMOS`, `SUBPRODUTOS`, `LATICINIOS`, `CARNES`, `HORTIFRUTI`, `BEBIDAS` e `OUTROS` (ESP-PRD-001, RN-09), a partir dos produtos do protótipo do UX e da turma. Ampliar a lista é nova versão da ESP | |
| P-11 | **Resolvida pelo F16.** A oferta pode ser alterada (repor quantidade, mudar o preço, que passa a valer para todo o estoque da oferta) e encerrada, zerando o estoque. O estoque não é cancelado nem apagado, para manter o histórico (RN-14, RN-15). O tópico do evento continua pendente (P-37) | |
| P-12 | **Resolvida pelo F10.** O `payload` de `empresa_cadastrada` tem `tenant_id`, `group_id`, `cnpj`, `legal_name`, `branch_type`, `geo_lat`, `geo_lng`, `status` e `scopes` | |
| P-13 | **Resolvida pelo F26.** O professor deixou a decisão com o grupo. Decisão: o pedido de fornecimento é o `fornecimento_criado`, que o fornecedor publica ao ofertar e que o Mercado consome. Nenhum fluxo novo foi pedido; se for preciso, o pedido vai à Infraestrutura com justificativa | |
| P-14 | **Resolvida pelo F8.** O kit inclui Prometheus, Grafana, Loki, Jaeger e Alertmanager, e exige `/health`, `/health/ready`, `/metrics` e logs JSON (RNF-11, RNF-22) | |
| P-15 | **Resolvida.** O preço é em reais (BRL), com 2 casas decimais (RD-04). O JSON leva só o número, sem símbolo nem código de moeda. Resposta à pergunta 8, informada pelo grupo em 16/11/2026 | |
| P-16 | **Resolvida pelo F17, salvo a criação do tópico.** O grupo de Pedidos aceitou o evento `reserva_estoque_recusada` (motivos `ESTOQUE_INSUFICIENTE` e `FORNECIMENTO_INEXISTENTE`) e cancela o pedido ao recebê-lo. O tópico ainda não existe no kit (issue #12). Pergunta original: como o serviço avisa o grupo de Pedidos quando chega um pedido com quantidade maior que a disponível? O kit não tem tópico para falha de reserva | Grupo de Mercado, Negociação/Leilão e Pedidos; Infraestrutura |
| P-17 | **Resolvida pelo F8.** Os nomes do diagrama são tópicos: um tópico por tipo de evento | |
| P-18 | **Resolvida pelo F8.** Metas de desempenho do Grupo de Teste no RNF-25 | |
| P-19 | **Resolvida pelo F8.** Consumidores na seção 9. Resta a Logística (P-27) | |
| P-20 | **Resolvida pelo F26.** O mesmo fornecedor pode ter mais de uma oferta do mesmo produto, por exemplo em depósitos de cidades diferentes (a origem entra no frete). O serviço já permite; nada muda | |
| P-21 | **Resolvida pelo F16, pelo F19 e confirmada pelo F26.** Preço e quantidade podem ser zero; a oferta com quantidade zero ou com preço zero não aparece para os compradores (RN-16; ESP-FRN-001 v2.4, RN-18) | |
| P-22 | **Resolvida pelo F8.** Os front-ends são do grupo de UX/UI. O nosso grupo entrega a API e os erros no padrão RFC 7807, que o front-end exibe | |
| P-23 | **Resolvida pelo F9.** Pedidos é do grupo de Mercado, Negociação/Leilão e Pedidos | |
| P-24 | **Resolvida pelo F8.** O grupo de Banco de Dados faz a modelagem, o DDL, as roles, a auditoria e as migrações | |
| P-25 | A transcrição F7 termina no meio de uma frase sobre empresas que têm dois perfis (29:45). Existe continuação? | Grupo (verificar gravação) |
| P-26 | **Resolvida (F22).** Os tópicos `produto_atualizado` e `produto_excluido` foram criados no Redpanda e registrados no `CONTRACTS.md` pela Infraestrutura na issue #8 (30/11/2026) | |
| P-27 | **Resolvida pelo F11 e pelo F17.** A Logística propôs ao grupo de Pedidos que o `pedido_criado` leve `tipoTransporte` (copiado do produto), `pesoKg`, `origem` e `destino`, proposta aceita pelo grupo de Pedidos em 19/11/2026 | |
| P-28 | **Substituída pela P-38 em 04/12/2026.** A tabela `fornecimentos.fornecimento` do kit só tem `quantidade_disponivel`. A reserva exige `quantidade_reservada` e um registro de reservas por pedido (para liberar ou dar baixa na quantidade certa). Proposta testada em [`banco/`](banco/README.md). Na issue #8 (F22), a Infraestrutura indicou que a execução de `docs/banco/01-proposta-ddl-produtos-fornecimentos.sql` no RDS fica com o grupo de Banco de Dados (ver P-38) | Grupo de Banco de Dados, Infraestrutura |
| P-29 | **Resolvida pelo F14.** O pedido é criado na abertura do leilão ou da negociação, e é ele que reserva o estoque. No leilão, o solicitante é o Mercado (ou o sistema), e o comprador só é definido quando o leilão fecha, com o último lance válido. A compra e venda acontece depois do fechamento. O professor pediu que a Infraestrutura mude o kit, que hoje cria o pedido a partir de `negociacao_fechada`. Para o nosso serviço, nada muda: a reserva já acontece no `pedido_criado` | Infraestrutura; Mercado, Negociação/Leilão e Pedidos (aplicar no kit e no `pedidos-service`) |
| P-30 | **Resolvida pelo F14.** Fornecedor e comprador cadastram produto. O guia do kit (seção 7.2), que restringe o comprador, precisa ser corrigido, e o Grupo de Teste não deve esperar 403 nesse caso | Infraestrutura, Teste (informar) |
| P-31 | **Resolvida pelo F10.** Uma empresa tem de 1 a N escopos (`tenant_scope`); o usuário troca o escopo ativo em `POST /api/v1/auth/switch-context`, sem novo login, e o token leva o escopo em `active_scope` | |
| P-32 | No script do banco do kit, as permissões dos usuários `svc_*` são concedidas antes da criação das tabelas. Teste com PostgreSQL 16 confirmou que `svc_fornecimentos` recebe `permission denied` ao ler a própria tabela. Os contêineres dos serviços também não recebem `DB_USER`, e a biblioteca comum usa `portal_admin`, que é superusuário, por padrão | Infraestrutura, Banco de Dados |
| P-33 | Divergências entre os arquivos do kit: o guia usa `produto_criado`, chave `produto_id` nos eventos de fornecimento e estoque, campo `version` no envelope e claim `empresa_id`. O `CONTRACTS.md`, o script de tópicos e o código usam `produto_cadastrado`, chave `fornecimentoId`, campo `eventVersion` e claim `empresaId`. Este documento segue o que está implementado | Infraestrutura |
| P-34 | O grupo de Autenticação definiu RS256, `tenant_id`, `active_scope` e o nome `identity-service` (F10), mas o kit de infraestrutura ainda usa HS256, `empresaId`, `perfil` e `usuarios-service` (F8). A Infraestrutura vai atualizar o kit? Também falta um padrão único para os campos de erro: Autenticação usa `code` e `correlation_id` (RFC 9457), o kit usa `correlationId`, e as nossas ESPs usam `codigo` e `correlationId`. A Logística usa o mesmo formato de erro que nós (`codigo` e `correlationId`) e apoia fechar esse padrão para a turma; ela ainda segue o HS256 do kit (F11). **Atualização (F10, 10/11/2026):** a Autenticação diz ter pedido à Infraestrutura a atualização do kit (RS256, rotas do gateway, tópicos e permissões do banco); o kit continua no commit `630515c`. Sobre o erro, a Autenticação propôs `code` (valores como `ERR-AUTH-001`) e `correlationId`, sem `instance` e `timestamp`. Todos concordam com `correlationId`. O grupo mantém `codigo` até haver consenso na turma, incluindo Logística, Infraestrutura e Teste, e propôs `code` mantendo `instance`, `timestamp` e os valores atuais. Em 12/11/2026, o kit continuava no commit `630515c` | Autenticação, Infraestrutura, Logística, Teste |
| P-35 | O protótipo do grupo de UX/UI (F13) diverge do contrato dos nossos serviços: tipo de transporte "Rodoviário" (fora da lista `GRANEL`, `REFRIGERADO`, `CARGA_SECA`, `PERIGOSO`); origem do fornecimento como texto livre ("Sorriso - MT") em vez de cidade e UF; produto digitado em vez de escolhido do catálogo; categoria no formulário de fornecimento (é atributo do produto); status "Ativo" e "Pausado" no fornecimento, que não existe (depende da P-11); quantidade com até 3 casas decimais (a API aceita 2). O protótipo não chama as APIs, então nada quebra hoje | Grupo de UX/UI |
| P-36 | **Resolvida pelo grupo.** O `produtos-service` consome `fornecimento_criado` e marca o produto como movimentado (coluna `movimentado`, DDL v1.4). A alteração e a exclusão usam gravações condicionais e recusam com 409 o produto movimentado (ESP-PRD-001 v2.0) | |
| P-37 | **Resolvida (F18 e F22).** O `fornecimento_atualizado` e o `reserva_estoque_recusada` foram criados no Redpanda e no `CONTRACTS.md` pela Infraestrutura na issue #8 (30/11/2026), e o Mercado confirmou o consumo de `fornecimento_atualizado` (F18) | |
| P-38 | **Parcialmente resolvida (F21 a F25).** O grupo de Banco de Dados manteve o modelo do `public` (F25), e os dois serviços foram adaptados a ele em 04/12/2026 (ADR-026 do Relatório Técnico, PR #57). Ficam dois pontos com o grupo de Banco de Dados ([zzMaverick/BDSD#7](https://github.com/zzMaverick/BDSD/issues/7)): `fornecimento.negociacao_id` aceitar nulo, porque a oferta nasce antes da negociação (até lá o cadastro de fornecimento responde 503), e a tabela `processed_events` (CT-E04), sem a qual não há deduplicação de eventos e o cancelamento não devolve estoque. A migração `docs/banco/02-migracao-produtos-fornecimentos.sql` fica como histórico | Banco de Dados |

---

## 12. Referências

- ISO/IEC/IEEE 29148:2018, Systems and software engineering, Life cycle processes, Requirements engineering. Base da estrutura deste documento.
- ISO/IEC 25010, modelo de qualidade de produto. Base das categorias dos requisitos não funcionais.
- Apache Kafka, documentação oficial: https://kafka.apache.org/documentation/
- KIP-679, Producer will enable the strongest delivery guarantee by default: https://cwiki.apache.org/confluence/display/KAFKA/KIP-679%3A+Producer+will+enable+the+strongest+delivery+guarantee+by+default
- Apache Kafka, notas de atualização (correção do KAFKA-13598): https://kafka.apache.org/31/getting-started/upgrade/
- RFC 6750, The OAuth 2.0 Authorization Framework: Bearer Token Usage: https://datatracker.ietf.org/doc/html/rfc6750
- RFC 9110, HTTP Semantics (códigos 400, 401, 403 e 422): https://datatracker.ietf.org/doc/html/rfc9110
- Gherkin Reference: https://cucumber.io/docs/gherkin/reference/
- RFC 7807, Problem Details for HTTP APIs: https://datatracker.ietf.org/doc/html/rfc7807
- RFC 7519, JSON Web Token: https://datatracker.ietf.org/doc/html/rfc7519
- PostgreSQL 16, comando GRANT (privilégios valem só para objetos existentes) e ALTER DEFAULT PRIVILEGES: https://www.postgresql.org/docs/16/sql-grant.html e https://www.postgresql.org/docs/16/sql-alterdefaultprivileges.html
- Kit de integração do grupo de Infraestrutura: https://github.com/Printf-PedroCardoso/portal-b2b-kit-infra (commit `630515c`)
- Repositório do grupo de Logística/Transporte: https://github.com/ArrozbR/portal-b2b-logistica-transporte (commits `1df3168` e `d72d1ff`)
- Protótipo do grupo de UX/UI: https://github.com/HugoParzival007/portal-b2b-UI-UX (commit `8a99d24`)
- Repositório do grupo de Compra e Demanda: https://github.com/LuccaStuart/portal-b2b-compra-demanda (commit `f7cdf10`)
- Repositório do grupo de Banco de Dados (DR-BD-002 v1.0): https://github.com/zzMaverick/BDSD (commit `c07e0e3`, issue #1 do QA)
- Guia de observabilidade do kit de infraestrutura: `docs/GUIA-OBSERVABILIDADE-GRUPOS.md` (`Printf-PedroCardoso/portal-b2b-kit-infra`, 30/11/2026)
- Siglas das 27 unidades da federação: tabela de códigos de UF do IBGE (Divisão Territorial Brasileira)

---

## Histórico de revisões

| Versão | Data | Descrição |
|---|---|---|
| 0.1 | 09/10/2026 | Rascunho inicial com base no enunciado, nos requisitos do professor e no diagrama de arquitetura |
| 0.2 | 09/10/2026 | Inclusão da lista de responsabilidades do grupo como fonte F1 e das orientações de Kafka como fonte F5. Origem de cada requisito passa a indicar a fonte exata. P-01 resolvida. P-05 e P-11 detalhadas |
| 0.3 | 09/10/2026 | Inclusão das transcrições das aulas 1 e 2 como fontes F6 e F7. Estoque passa a ter quantidade disponível e reservada, com reserva, liberação e baixa a partir de eventos de pedido (RF-13, RF-14, RF-19, RF-20, RN-06, RN-07, RNF-14, UC-03). Comprador e fornecedor podem cadastrar produtos (RN-08). Comprador consulta fornecimentos (RF-10). Perfis e autorização por perfil confirmados (RN-02, RN-04, RNF-03). Docker obrigatório (RNF-12). Requisitos de interface incluídos (RNF-15 a RNF-18). Novos critérios CA-10 a CA-14. P-02, P-07, P-14 e P-20 parcialmente resolvidas. Novas pendências P-22 a P-25 |
| 0.4 | 26/10/2026 | Inclusão do kit de infraestrutura (F8) e da relação final de grupos (F9). Atualização de interfaces, premissas, eventos, tópicos e chaves. Novos requisitos não funcionais RNF-19 a RNF-26 (padrão de API, RFC 7807, paginação, endpoints técnicos, pool de conexões, usuário do banco, metas de desempenho e serviços sem estado em memória). Novas regras RN-10 e RN-11. Novos critérios CA-15 a CA-19. Pendências P-04, P-14, P-17, P-18, P-19, P-22, P-23 e P-24 resolvidas. Novas pendências P-26 a P-33. Correção da tabela de requisitos funcionais, que tinha linhas fora da tabela na versão 0.3 |
| 0.5 | 10/11/2026 | Inclusão das respostas do grupo de Autenticação (F10): token RS256 com JWKS, claims `tenant_id` e `active_scope`, empresa com vários escopos e conteúdo de `empresa_cadastrada`. P-04, P-12 e P-31 resolvidas. Nova pendência P-34 |
| 0.6 | 10/11/2026 | Inclusão da resposta do grupo de Logística/Transporte (F11). P-05 e P-06 resolvidas; P-27 resolvida do nosso lado. Origem do fornecimento em cidade e UF (RD-03) e peso unitário opcional no produto (RD-08). RF-21 confirmado. Notas em P-07 (administrador da plataforma) e P-34 (formato de erro). P-15: preço em reais (BRL), decisão do grupo a confirmar com o professor |
| 0.7 | 10/11/2026 | Segunda resposta do grupo de Autenticação (F10): notas em P-07 (`TENANT_ADMIN` não é administrador da plataforma) e P-34 (pedido de atualização do kit e proposta de padrão de erro, à espera de consenso) |
| 0.8 | 12/11/2026 | Fontes F12 (token do Identity-Service, relatado pela Logística) e F13 (protótipo do UX/UI). RNF-02 ampliado (emissor, audiência, 403 sem contexto, 503 do serviço de chaves). Notas em P-07 e P-34. Nova pendência P-35 (divergências do protótipo do UX/UI) |
| 0.9 | 12/11/2026 | Respostas do professor (F14): P-03, P-29 e P-30 resolvidas; P-20 aguarda o caso pedido pelo professor. Repositório de Compra e Demanda como fonte F15 |
| 0.10 | 16/11/2026 | Respostas do professor em aula (F16): P-09 e P-11 resolvidas; P-21 resolvida com ressalva; P-10 e P-07 parcialmente resolvidas. Novas regras RN-12 a RN-16. RF-03, RF-04, RF-05, RF-11 e RD-05 atualizados. Novas pendências P-36 e P-37. P-15 resolvida: moeda real brasileiro (resposta à pergunta 8) |
| 0.11 | 16/11/2026 | Implementação das respostas do professor (ESPs v2.0): P-36 resolvida; P-37 implementada do nosso lado; lista de categorias definida pelo grupo (P-10); regra de quem altera produto adotada pelo grupo (P-07) |
| 0.12 | 19/11/2026 | Resposta do grupo de Mercado, Negociação/Leilão e Pedidos (F17): P-02 resolvida, salvo o item (c); P-16 resolvida, salvo a criação do tópico; RF-14, RF-19, RF-20, RNF-14, RN-11 e UC-03 atualizados |
| 0.13 | 25/11/2026 | Pedido do grupo de Mercado (F18, issue #44): consumidores do Mercado atualizados no módulo e na tabela de tópicos, que passa a ter `produto_atualizado`, `produto_excluido`, `fornecimento_atualizado` e `reserva_estoque_recusada` e o consumo de eventos entre os nossos dois serviços. P-26 resolvida, salvo a criação dos tópicos; RF-07, RF-08 e RF-16 atualizados |
| 0.14 | 26/11/2026 | Respostas do professor às perguntas do Status Report 01 (F19): RN-16 atualizada; RN-17 e RN-18 novas; P-07, P-10 e P-21 resolvidas |
| 0.15 | 29/11/2026 | Resposta do grupo de Compra e Demanda (F20): consumidores da Demanda no módulo e na tabela de tópicos |
| 0.16 | 30/11/2026 | Inclusão das fontes F21 (DR-BD-002 v1.0 do grupo de Banco de Dados e issue #1 do QA) e F22 (fechamento da issue #8 e guia de observabilidade AWS da Infraestrutura). P-26, P-27 e P-37 resolvidas; P-28 atualizada; nova pendência P-38 |
| 0.17 | 01/12/2026 | Decisão do professor sobre o banco da AWS (F23); P-38 encaminhada com a migração `02-migracao-produtos-fornecimentos.sql` |
| 0.18 | 01/12/2026 | Fonte F24 (RDS zerado e pipeline de migrações do BDSD); P-38 atualizada com a versão 1.1 da migração |
| 0.19 | 04/12/2026 | Fonte F25 (decisão do grupo de Banco de Dados e BDSD#7). Adaptação dos serviços ao `public`: RD-04 com quantidade inteira, P-28 substituída e P-38 parcialmente resolvida |
| 0.20 | 10/12/2026 | Respostas do professor (F26): P-13 e P-20 resolvidas, RF-18 atendido por `fornecimento_criado`, P-21 confirmada (preço zero fora da vitrine) |
