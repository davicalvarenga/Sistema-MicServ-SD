# Relatório Técnico

**Grupo:** Fornecimento e Produtos
**Sistema:** Portal B2B Distribuído (disciplina de Sistemas Distribuídos)
**Integrantes:** Daniel Carvalho Coutinho, Davi Coelho de Alvarenga, Gabriel Vicentte dos Santos Ferreira, Rafael de Castro Noleto
**Versão:** 0.25
**Data:** 16/12/2026

> **Mudança de 04/12/2026:** os dois serviços passaram a usar as tabelas do schema `public` do grupo de Banco de Dados (repositório `zzMaverick/BDSD`). Onde este relatório fala dos schemas `produtos` e `fornecimentos`, das tabelas `reserva`, `produto_referencia` e `outbox` ou de quantidades decimais, vale a ADR-026, que descreve o modelo atual e o que mudou.

---

## Como ler e manter este relatório

Este relatório documenta o que foi implementado nos serviços do grupo, cada decisão tomada e a justificativa de cada uma. O professor vai comparar o relatório com a implementação, então ele segue três regras:

1. **Toda decisão tem status.** Aceita (já vale e está ou será implementada), Proposta (sugerida pelo grupo, ainda não validada) ou Pendente (depende de resposta externa, com a issue ou a pendência correspondente).
2. **Toda decisão aceita aponta onde está no código.** O campo "Evidência na implementação" recebe o caminho do arquivo, o nome do tópico ou da tabela. Uma decisão sem evidência ainda não foi implementada.
3. **O que não foi feito é declarado.** A seção 13 lista as limitações conhecidas, e a seção 14 registra onde a implementação diverge do planejado e por quê.

Os requisitos citados (RF, RNF, RN, CA) e as pendências (P) estão no [Documento de Requisitos](documento-de-requisitos.md) versão 0.20. As especificações por serviço, no modelo do Grupo de Teste, estão em [`especificacoes/`](especificacoes/): elas definem as portas (`EventBus`, `Clock` e repositório) pelas quais o código acessa banco e Kafka. As decisões em aberto estão nas [issues do repositório](https://github.com/davicalvarenga/Sistema-MicServ-SD/issues).

---

## 1. Introdução

### 1.1 Objetivo

Descrever a arquitetura, a implementação e as decisões técnicas dos serviços de Produtos e de Fornecimentos do Portal B2B Distribuído.

### 1.2 Escopo

O grupo implementa dois microsserviços, correspondentes aos blocos 2 e 3 do diagrama de arquitetura do professor:

| Serviço | Porta local | Schema no banco | Responsabilidades |
|---|---|---|---|
| `produtos-service` | 8102 | `produtos` | Cadastro de produtos, categoria, unidade e tipo de transporte |
| `fornecimentos-service` | 8103 | `fornecimentos` | Relação de fornecimento entre fornecedor e produto, preço, quantidade, origem e controle de estoque (quantidade disponível e reservada) |

As portas e os schemas foram definidos pelo grupo de Infraestrutura no kit de integração da turma (repositório `Printf-PedroCardoso/portal-b2b-kit-infra`, commit `630515c`, chamado neste relatório de "kit").

O grupo se integra por eventos com os serviços dos grupos de Autenticação, Compra e Demanda, Mercado, Negociação/Leilão e Pedidos, e Logística/Transporte. Esses serviços, os front-ends (grupo de UX/UI), o banco (grupo de Banco de Dados) e a plataforma (grupo de Infraestrutura) estão fora do escopo deste relatório.

---

## 2. Contexto do sistema

### 2.1 O Portal B2B

O portal conecta empresas compradoras, fornecedoras e transportadoras. O fluxo principal do negócio, segundo o diagrama do professor, é:

1. O fornecedor publica um fornecimento. **(nosso serviço)**
2. O comprador registra uma demanda.
3. Os eventos são publicados no Kafka. **(nossos serviços publicam e consomem)**
4. O motor de matching de Mercado compara oferta e demanda.
5. O modo de negociação é definido (venda direta, leilão direto ou reverso).
6. A negociação ocorre e o vencedor é definido.
7. O pedido é criado. **(nosso serviço reserva o estoque)**
8. A logística é acionada para o frete. **(Logística usa o tipo de transporte do produto)**
9. As transportadoras enviam cotações.
10. O frete é selecionado e a entrega é realizada.

### 2.2 Papel do grupo no fluxo

- **Passo 1 (fornecedor publica fornecimento):** o `fornecimentos-service` recebe o cadastro da oferta (`POST /api/v1/fornecimentos`), valida o produto na cópia local e publica `fornecimento_criado` para o Mercado.
- **Passo 3 (eventos no Kafka):** o `produtos-service` publica `produto_cadastrado`; o `fornecimentos-service` consome esse evento e os de pedido, e publica `estoque_atualizado`, `reserva_estoque_recusada` e `fornecimentos.dlt`.
- **Passo 7 (pedido criado):** o `fornecimentos-service` reserva a quantidade ao consumir `pedido_criado`, libera em cancelamento e dá baixa na venda concluída (`pedido_atualizado`). Segundo o professor (12/11/2026), o pedido é criado na abertura do leilão ou da negociação, e não depois do fechamento: o leilão é o "portador do pedido" e só recebe o comprador quando fecha.
- **Passo 8 (logística):** a Logística recebe o tipo de transporte, o peso da carga e a origem pelo `pedido_criado`, que o grupo de Pedidos monta com os dados de `produto_cadastrado` (tipo de transporte e peso unitário) e de `fornecimento_criado` (origem em cidade e UF). Proposta da Logística, aceita pelo grupo de Pedidos em 19/11/2026: eles copiam `tipoTransporte`, `pesoUnitarioKg` e `origem` e calculam o `pesoKg` (issue #1, ADR-023).

---

## 3. Arquitetura dos serviços

### 3.1 Visão geral

```mermaid
flowchart LR
    FE[Front-end /app/produtos<br/>grupo de UX/UI] -->|HTTPS /api/v1| GW[Gateway Nginx :8080]
    GW --> PROD[produtos-service :8102<br/>instâncias app1 e app2]
    GW --> FORN[fornecimentos-service :8103<br/>instâncias app1 e app2]
    PROD --- DBP[(PostgreSQL portal_b2b<br/>schema produtos)]
    FORN --- DBF[(PostgreSQL portal_b2b<br/>schema fornecimentos)]
    PROD -->|produto_cadastrado| K{{Redpanda :19092}}
    FORN -->|fornecimento_criado<br/>estoque_atualizado| K
    K -->|produto_cadastrado<br/>empresa_cadastrada<br/>pedido_criado<br/>pedido_atualizado| FORN
    K -->|produto_cadastrado<br/>fornecimento_criado<br/>estoque_atualizado| MER[mercado-service]
    K -->|produto_cadastrado| DEM[demanda-service]
    PED[pedidos-service] -->|pedido_criado<br/>pedido_atualizado| K
    USR[usuarios-service] -->|empresa_cadastrada| K
```

O gateway distribui as requisições entre as duas instâncias de cada serviço. O Redpanda é compatível com a API do Apache Kafka, então os conceitos e as bibliotecas do Kafka valem para ele. Os tópicos de alteração e exclusão de produto ainda não existem no kit (P-26), e por isso não aparecem no diagrama.

### 3.2 Responsabilidades de cada serviço

As responsabilidades, endpoints, eventos e regras de cada serviço estão nas especificações [ESP-PRD-001](especificacoes/ESP-PRD-001_Produtos.md) e [ESP-FRN-001](especificacoes/ESP-FRN-001_Fornecimentos.md), que são a fonte única. Organização do código, igual nos dois serviços:

| Caminho | Conteúdo |
|---|---|
| `app/main.py` | `create_app(...)`: domínio, API e handlers de eventos. Só conhece as portas (§5.1 das ESPs) |
| `app/http_comum.py` | Autenticação RS256, erros RFC 7807, correlation id, métricas, paginação e envelope de eventos |
| `adaptadores/` | Implementações de produção das portas: PostgreSQL, Kafka, JWKS e relógio |
| `servidor.py` | Monta os adaptadores a partir de variáveis de ambiente e sobe o uvicorn |
| `tests/test_conformidade.py` | Um teste por critério de aceitação da ESP, com dublês das portas |
| `tests/test_postgres.py` | Integração com PostgreSQL usando o script do kit e a proposta de DDL |

### 3.3 Stack tecnológico

| Item | Escolha | Justificativa | Status |
|---|---|---|---|
| Linguagem e framework | Python 3.12 com FastAPI | É a base do kit: boilerplate, Dockerfile e biblioteca comum de autenticação, erros, eventos e logs. Usar a mesma base dos outros grupos reduz o risco de integração | Proposta (ADR-016) |
| Banco de dados | PostgreSQL 16, banco `portal_b2b`, schemas `produtos` e `fornecimentos` | Definido pelo kit | Aceita (ADR-003) |
| Mensageria | Redpanda com 3 brokers, compatível com a API do Kafka | Definido pelo kit | Aceita (ADR-002) |
| Cliente Kafka | `aiokafka` | É o cliente usado pela biblioteca comum do kit. Precisa ser incluído no `requirements.txt` dos serviços (seção 3.4) | Proposta |
| Acesso ao banco | `psycopg2`, com pool de até 5 conexões por instância | Biblioteca comum do kit, RNF-23 | Aceita |
| Contêineres | Docker | Exigência do professor (aula 2, 21:48) e base do kit | Aceita |
| Observabilidade | Logs JSON em `stdout` (CloudWatch), `/metrics` Prometheus (ADOT → CloudWatch EMF) e OpenTelemetry OTLP (ADOT → AWS X-Ray) | Definido pelo kit (`docs/GUIA-OBSERVABILIDADE-GRUPOS.md`, RNF-27/31/32) | Aceita (ADR-025) |

### 3.4 Análise do kit de infraestrutura

O grupo analisou o kit antes de usá-lo como base. A tabela registra o que foi encontrado, como cada ponto foi verificado e o que o grupo vai fazer. "Análise estática" significa que o ponto foi identificado lendo o código, sem executá-lo.

| # | Ponto encontrado | Como foi verificado | Impacto para o grupo | Encaminhamento |
|---|---|---|---|---|
| K1 | No script do banco (`database/01-init.sql`), as permissões dos usuários `svc_*` são concedidas antes da criação das tabelas. No PostgreSQL, `GRANT ... ON ALL TABLES IN SCHEMA` vale só para tabelas que já existem | **Teste executado** em PostgreSQL 16 local com o script do kit: `svc_fornecimentos` recebeu `permission denied for table fornecimento` | Os serviços não conseguem ler nem gravar nas próprias tabelas | Levar ao grupo de Infraestrutura e de Banco de Dados (P-32) com a correção testada: conceder `SELECT, INSERT, UPDATE, DELETE` depois do `CREATE TABLE` e usar `ALTER DEFAULT PRIVILEGES FOR ROLE portal_ddl` para tabelas futuras |
| K2 | Os contêineres dos serviços não recebem `DB_USER` nem `DB_PASSWORD` no `docker-compose.yml`, e `services/common/db.py` usa `portal_admin` (superusuário) por padrão | Análise estática | Contraria o guia do próprio kit (seção 5.2) e o RNF-24 | Configurar `DB_USER=svc_produtos` e `DB_USER=svc_fornecimentos` nos nossos serviços. Avisar a Infraestrutura (P-32) |
| K3 | Nenhum `requirements.txt` do kit instala cliente Kafka. `services/common/events.py` importa `aiokafka` dentro de um `try` que captura qualquer exceção e só registra um aviso | Análise estática | Os eventos não chegam ao Redpanda, e a falha aparece apenas como aviso no log | Incluir `aiokafka` nas dependências. Avisar a Infraestrutura |
| K4 | O `docker-compose.yml` monta cada serviço com o contexto de build na pasta do próprio serviço, mas o `main.py` importa o pacote `common`, que fica em `services/common`, fora desse contexto | Análise estática | Dentro do contêiner, a importação de `common` tende a falhar na inicialização | Ajustar o contexto de build ou copiar `common` para a imagem. Avisar a Infraestrutura |
| K5 | `services/common/consumer.py` e `services/common/idempotency.py` guardam os eventos processados e as chaves de idempotência em memória, apesar de a tabela `processed_events` existir | Análise estática | Perde a idempotência ao reiniciar e entre as instâncias `app1` e `app2` | Registrar o `eventId` na tabela `processed_events`, na mesma transação da alteração (ADR-007) |
| K6 | `services/common/events.py` cria e encerra um produtor Kafka a cada evento e, se a publicação falhar, guarda o evento numa lista em memória e segue | Análise estática | Latência maior em cada escrita (RNF-25) e perda silenciosa de eventos | Manter um produtor por processo e tratar a falha de publicação (ADR-010) |
| K7 | O boilerplate de `fornecimentos-service` só verifica o perfil se o cabeçalho de autorização vier na requisição, recebe o `fornecedor_id` no corpo e guarda os dados em dicionários na memória | Análise estática | Sem token, qualquer um cria fornecimento, em nome de qualquer fornecedor | Exigir autenticação em todas as rotas (RNF-01), tirar o fornecedor do token (RN-10) e persistir no banco (RNF-26) |
| K8 | Em `services/common/auth.py`, `require_roles` executa `"admin" not in user_role`. Se o token não tiver `perfil`, a operação falha com erro de tipo e o serviço responde 500 | Análise estática | Token sem perfil gera 500 em vez de 403 | Tratar perfil ausente como 403 no nosso código |
| K9 | `services/common/errors.py` não inclui `timestamp` no corpo do erro, e os erros de validação do FastAPI (422) usam o formato padrão do framework, não a RFC 7807 | Análise estática | Contraria o RNF-20 | Incluir `timestamp` e registrar um tratador para os erros de validação |
| K10 | Os boilerplates respondem `/health/ready` sem testar banco e Redpanda, e `/metrics` devolve um número fixo | Análise estática | Contraria o RNF-22 | Implementar as verificações e as métricas reais |
| K11 | O guia, o `CONTRACTS.md`, o script de tópicos e o código divergem em nomes de tópico, chaves, campo de versão do envelope e nome do claim da empresa | Comparação dos arquivos | Risco de cada grupo seguir um arquivo diferente | Seguir o que está implementado e pedir a unificação (P-33) |
| K12 | O `pg-primary` sobe com `synchronous_commit=on` e `synchronous_standby_names='pg_replica'`. Na inicialização, o PostgreSQL só escuta o socket local, a réplica não se conecta e o `CREATE DATABASE "portal_b2b"` espera por ela para sempre | Execução do kit com Docker (11/11/2026), `wait_event` `SyncRep` | O banco `portal_b2b` nunca é criado; nenhum serviço do kit consegue usar o banco | Contorno opcional para teste local em `servicos/integracao-kit/`; correção pedida à Infraestrutura |
| K13 | O gateway não tem a rota `/.well-known/jwks.json` | Execução do kit com Docker | Os serviços não conseguem validar os tokens RS256 da Autenticação | **Rota criada no commit `90085b3` do kit (23/11/2026)**, com as rotas `/api/v1/auth/`, `/api/v1/tenants` e `/api/v1/users/`. Ela aponta para o `usuarios-service` do kit, que ainda é o modelo da Infraestrutura e não publica as chaves; vale quando o serviço de Autenticação ocupar esse lugar. Até lá, nos testes, servidor JWKS de teste |
| K14 | Os tópicos `reserva_estoque_recusada`, `produto_atualizado`, `produto_excluido` e `fornecimento_atualizado` não estão no script de tópicos, e o Redpanda em modo `dev-container` cria tópicos sozinhos com 1 partição | Execução do kit com Docker (`auto_create_topics_enabled` = `true`, `default_topic_partitions` = `1`) | O tópico sairia fora do padrão de 3 partições e replicação 3 | Criar à mão até o script ser atualizado (issue #12) |
| K15 | O script de tópicos ignora as falhas de criação (`|| true`) e informa sucesso. Rodado antes de os três brokers estarem no ar, deixa de criar os primeiros tópicos da lista | Execução do kit com Docker em 16/11/2026 (`empresa_cadastrada` e `produto_cadastrado` não foram criados) | O tópico falta ou é criado sozinho com 1 partição, e um consumidor já inscrito demora até 5 minutos para enxergá-lo. Causa provável da falha da issue #24 | Esperar os três brokers antes de criar os tópicos, como no passo 3 do README da integração |

---

## 4. Modelo de domínio

### 4.1 Entidades

```mermaid
erDiagram
    PRODUTO ||--o{ FORNECIMENTO : "é ofertado em"
    FORNECIMENTO ||--o{ RESERVA : "tem"
    PRODUTO {
        varchar id
        varchar nome
        varchar categoria
        varchar unidade
        varchar tipo_transporte
        numeric peso_unitario_kg
    }
    FORNECIMENTO {
        varchar id
        varchar fornecedor_id
        varchar produto_id
        numeric preco
        varchar origem
        varchar origem_uf
        numeric quantidade_disponivel
        numeric quantidade_reservada
    }
    RESERVA {
        varchar pedido_id
        varchar fornecimento_id
        numeric quantidade
        varchar situacao
    }
    PROCESSED_EVENTS {
        varchar event_id
        timestamptz processed_at
    }
```

O kit já cria as tabelas `produtos.produto`, `fornecimentos.fornecimento`, `fornecimentos.movimento_estoque` e `processed_events` nos dois schemas. Os atributos de PRODUTO e de FORNECIMENTO acima seguem essas tabelas, com uma diferença: o kit não tem `quantidade_reservada` nem a tabela RESERVA, que são propostas do grupo para atender à reserva de estoque (RF-13, ADR-005). Registrar cada reserva por pedido permite liberar ou dar baixa na quantidade certa quando chega o cancelamento ou a conclusão da venda. O DDL é do grupo de Banco de Dados (P-28).

A categoria é um texto no produto, sem tabela própria, como no kit (P-10). Preço e quantidades são `NUMERIC(12,2)`, o que permite quantidades decimais em unidades como KG e L.

### 4.2 Estados do estoque

| Operação | Gatilho | Quantidade disponível | Quantidade reservada | Requisito |
|---|---|---|---|---|
| Reserva | Pedido criado | diminui | aumenta | RF-14 |
| Liberação | Pedido cancelado | aumenta | diminui | RF-19, RN-06 |
| Baixa | Venda concluída | não muda | diminui | RF-20, RN-07 |

Nenhuma operação pode deixar a quantidade disponível negativa (RN-11).

---

## 5. API REST

A tabela final de endpoints, com perfis, códigos e ordem de verificação dos erros, está no §7.2 de cada ESP. A documentação gerada pelo FastAPI fica em `/docs` de cada serviço.

Proposta do grupo, seguindo o padrão do kit (ADR-020):

| Método | Caminho | Perfil exigido | Requisito | Status |
|---|---|---|---|---|
| POST | `/api/v1/produtos` | Fornecedor, comprador ou administrador da empresa | RF-01, RN-08 | Proposto (perfil comprador: P-30) |
| GET | `/api/v1/produtos?page=&size=&categoria=` | Autenticado | RF-02, RNF-21 | Proposto |
| GET | `/api/v1/produtos/{id}` | Autenticado | RF-02 | Proposto |
| PUT | `/api/v1/produtos/{id}` | Qualquer empresa (fornecedor, comprador ou administrador), sem movimentação | RF-03, RN-12, RN-17 | Implementado (ESP-PRD-001 v2.5) |
| DELETE | `/api/v1/produtos/{id}` | Qualquer empresa (fornecedor, comprador ou administrador), sem movimentação | RF-04, RN-12, RN-13, RN-17 | Implementado (ESP-PRD-001 v2.5) |
| POST | `/api/v1/fornecimentos` | Fornecedor ou administrador da empresa | RF-09, RN-02, RN-10 | Proposto |
| GET | `/api/v1/fornecimentos?page=&size=&produto_id=` | Comprador ou fornecedor | RF-10, RNF-21 | Proposto |
| PATCH | `/api/v1/fornecimentos/{id}` | Fornecedor ou administrador da empresa dona da oferta | RF-11, RN-14, RN-15, RN-18 | Implementado (ESP-FRN-001 v2.4) |
| GET | `/api/v1/fornecimentos/{id}` | Comprador ou fornecedor | RF-10 | Proposto |
| GET | `/health`, `/health/live`, `/health/ready`, `/metrics`, `/docs`, `/openapi.json` | Sem autenticação | RNF-22 | Aceita (F8) |

Códigos de resposta de erro, sempre no formato RFC 7807 (RNF-20): 401 (token ausente, inválido ou expirado), 403 (perfil sem permissão), 404 (recurso inexistente), 422 (dados inválidos, `size` maior que 100, produto inexistente no cadastro de fornecimento ou quantidade maior que a disponível), 429 (limite de requisições do gateway) e 503 (dependência fora do ar em `/health/ready`).

Preços são em reais (BRL), com 2 casas decimais, trafegando como número JSON sem símbolo de moeda (P-15, confirmado: real brasileiro).

O boilerplate do kit expõe `POST /api/v1/fornecimentos/{id}/baixa-estoque`. A proposta do grupo é não manter esse endpoint, porque o estoque muda pelos eventos de pedido (ADR-022).

---

## 6. Integração via Kafka

### 6.1 Eventos publicados e consumidos

| Tópico | Serviço | Papel | Chave (`aggregateId`) | Status |
|---|---|---|---|---|
| `produto_cadastrado` | Produtos | Publica | `produtoId` | Aceita (F8) |
| `produto_atualizado`, `produto_excluido` | Produtos | Publica | `produtoId` | Implementado; o kit ainda não tem os tópicos (ADR-013, P-26) |
| `fornecimento_atualizado` | Fornecimentos | Publica | `fornecimentoId` | Implementado; o kit ainda não tem o tópico (P-37) |
| `fornecimento_criado` (consumo) | Produtos | Consome | `fornecimentoId` | Implementado: marca a movimentação do produto (ADR-014) |
| `produto_cadastrado` | Fornecimentos | Consome | `produtoId` | Aceita (ADR-011) |
| `fornecimento_criado` | Fornecimentos | Publica | `fornecimentoId` | Aceita (F8). Leva o grupo econômico do fornecedor (`grupoId`) desde 18/11/2026, para a trava de auto-negociação de Mercado e Negociação (issue #35) |
| `estoque_atualizado` | Fornecimentos | Publica | `fornecimentoId` | Aceita (F8) |
| `empresa_cadastrada` | Fornecimentos | Consome | `empresaId` | Aceita (conteúdo: P-12) |
| `pedido_criado`, `pedido_atualizado` | Fornecimentos | Consome | `pedidoId` | Aceita: contrato confirmado pelo grupo de Pedidos em 19/11/2026 (`fornecimentoId` nos dois eventos; status `CANCELADO` e `VENDA_CONCLUIDA`; issue #1). O kit ainda lista só a Logística como consumidora (issue #12) |
| `produtos.dlt`, `fornecimentos.dlt` | Produtos, Fornecimentos | Publica falhas | a do evento original | Aceita (ADR-019) |

Os tópicos de negócio têm 3 partições, fator de replicação 3 e retenção de 7 dias. Os tópicos de falha têm 1 partição e retenção de 14 dias (F8, `CONTRACTS.md` e `scripts/init_topics.sh`).

O conteúdo (`payload`) de cada evento, com JSON Schema e exemplo validado, está no [Contrato de Eventos](contrato-eventos.md).

Cada serviço consome com o grupo de consumidores igual ao nome do serviço (`produtos-service` e `fornecimentos-service`), definido em `servidor.py`.

### 6.2 Fluxo de reserva de estoque

```mermaid
sequenceDiagram
    participant PED as pedidos-service
    participant K as Redpanda
    participant F as fornecimentos-service
    participant DB as schema fornecimentos
    PED->>K: pedido_criado
    K->>F: pedido_criado
    F->>DB: eventId já está em processed_events?
    alt evento novo
        F->>DB: reserva atômica (disponível >= quantidade) e registro do eventId
        F->>K: estoque_atualizado
    else evento repetido
        F-->>F: ignora e registra no log
    end
    PED->>K: pedido_atualizado (cancelado ou venda)
    K->>F: pedido_atualizado
    alt cancelado
        F->>DB: devolve reservada para disponível
    else venda concluída
        F->>DB: baixa da reservada
    end
    F->>K: estoque_atualizado
```

### 6.3 Garantias de entrega

| Item | Configuração | Referência |
|---|---|---|
| Produtor | `acks=all`, `enable.idempotence=true` | ADR-009, RNF-08 |
| Chave das mensagens | `aggregateId` da entidade | ADR-008, RNF-07 |
| Consumo repetido | `eventId` registrado em `processed_events` na mesma transação | ADR-007, RNF-06 |
| Falha no processamento | 3 tentativas com espera de 1, 2 e 4 segundos, depois envio ao tópico de falha | ADR-019, RNF-10 |
| Envelope | `eventId`, `eventType`, `eventVersion`, `timestamp`, `source`, `correlationId`, `aggregateId`, `payload` | ADR-015, RNF-13 |

Produtor e consumidor ficam em `adaptadores/kafka.py`. O consumidor usa `enable.auto.commit=False` e confirma o offset (`commit` síncrono) depois que todos os handlers da mensagem terminam. Como os handlers nunca propagam exceção, uma mensagem com problema vai para a DLT e o consumo segue.

---

## 7. Segurança

Referências: ADR-012, ADR-018 e ADR-020. Requisitos: RNF-01, RNF-02, RNF-03, RNF-09, RNF-24.

| Situação | Resposta do serviço |
|---|---|
| Requisição sem token | 401, RFC 7807, título "Não Autenticado" |
| Token expirado | 401, RFC 7807, título "Token Expirado" |
| Token inválido, inclusive de outro emissor (`iss`) ou de outra audiência (`aud`) | 401, RFC 7807, título "Token Inválido" |
| Token válido sem empresa ou escopo selecionado (token do login) | 403, RFC 7807, código `CONTEXTO_NAO_SELECIONADO` |
| Serviço de chaves (JWKS) indisponível | 503, RFC 7807, código `DEPENDENCIA_INDISPONIVEL` |
| Token válido, perfil sem permissão | 403, RFC 7807 |

O token é um JWT assinado com RS256 pelo serviço de Autenticação e validado em cada serviço com a chave pública obtida do endpoint `/.well-known/jwks.json` (ADR-012). Ele substitui o HS256 com chave compartilhada do kit. O access token vale 15 minutos. O serviço lê do token o usuário (`sub`), a empresa e o `perfil`.

A verificação está em `app/http_comum.py` (`autenticar` e `exigir_escopo`). Perfis por rota: cadastro, alteração e exclusão de produto, `SUPPLIER`, `BUYER` e `TENANT_ADMIN`, de qualquer empresa; consulta e listagem de produtos, todos os escopos; cadastro e alteração de fornecimento, `SUPPLIER` e `TENANT_ADMIN`, só da própria empresa na alteração; consulta e listagem de fornecimentos, `BUYER`, `SUPPLIER` e `TENANT_ADMIN`. O `TENANT_ADMIN` pode tudo o que a própria empresa pode (resposta do professor em 26/11/2026).

---

## 8. Persistência e consistência

Referências: ADR-003, ADR-004, ADR-006, ADR-007, ADR-010, ADR-026.

> **Desde 04/12/2026 (ADR-026):** os serviços gravam nas tabelas `public.produto`, `public.categoria_produto` e `public.fornecimento` do grupo de Banco de Dados, com os mesmos usuários `svc_produtos` e `svc_fornecimentos` e no máximo 5 conexões. A reserva continua atômica, agora direto em `quantidade_disponivel`. Os parágrafos abaixo descrevem o modelo anterior e ficam como histórico.

- Cada serviço usa só o próprio schema, com o usuário `svc_produtos` ou `svc_fornecimentos` (RNF-24) e no máximo 5 conexões por instância (RNF-23).
- As tabelas são criadas pelo grupo de Banco de Dados com o usuário `portal_ddl`. O grupo de Fornecimento e Produtos não executa DDL.
- A reserva é feita com atualização condicional (ADR-006), na mesma transação do registro em `processed_events` (ADR-007).

A proposta de DDL enviada ao grupo de Banco de Dados está em [`banco/`](banco/README.md): `quantidade_reservada`, tabela `reserva`, tabela `produto_referencia`, tabelas `outbox`, verificações de estoque não negativo e permissões corrigidas. Ela foi testada em PostgreSQL 16, inclusive com duas reservas simultâneas (teste T11), o que confirma o comportamento do ADR-006.

Até a aprovação do grupo de Banco de Dados, os serviços usam a proposta de DDL v1.1 (`docs/banco/`). A reserva está em `processar_pedido_criado` (`fornecimentos-service/app/main.py`) e em `aplicar_movimento` (`adaptadores/postgres.py`). A consistência entre banco e Kafka segue a seção 13.

---

## 9. Tratamento de falhas

| Falha | Tratamento | Referência |
|---|---|---|
| Evento recebido duas vezes | Ignorado pela verificação em `processed_events` | ADR-007, RNF-06 |
| Evento com formato inválido ou erro persistente | Enviado ao tópico de falha após 3 tentativas | ADR-019, RNF-10 |
| Pedidos simultâneos para o mesmo fornecimento | Reserva atômica, sem ultrapassar a quantidade disponível | ADR-006, RNF-14 |
| Pedido maior que o disponível | Reserva recusada e evento `reserva_estoque_recusada` publicado; o grupo de Pedidos cancela o pedido ao recebê-lo (issue #1). O tópico ainda não existe no kit (issue #12) | RN-11, P-16 |
| Redpanda indisponível no momento da publicação | Desde 04/12/2026 não há tabela `outbox`: a gravação no banco fica feita e a API responde 500. Antes, o evento ficava no `outbox` até o Redpanda voltar | ADR-010, ADR-026 |
| Banco ou Redpanda fora do ar | `/health/ready` responde 503 | RNF-22 |

---

## 10. Implantação

Os serviços rodam dentro do kit, com duas instâncias de cada um, por um arquivo de override do Docker Compose que não altera nenhum arquivo do kit: [`servicos/integracao-kit/`](../servicos/integracao-kit/README.md). O README dessa pasta tem o passo a passo (variáveis no `.env`, banco com a proposta de DDL, tópicos, servidor JWKS de teste, subida das quatro instâncias e teste de fumaça) e foi seguido do início ao fim em 11/11/2026 e, com a versão 2.0, de novo em 16/11/2026.

Para reproduzir sem a AWS e sem o kit, a pasta [`simulacao/`](../simulacao/README.md) sobe PostgreSQL com os scripts do grupo de BD (commit `6a12674`, migrations 001 a 026), Redpanda, um servidor JWKS de teste no lugar do Identity e duas instâncias de cada serviço. Optamos por copiar os scripts do BD para dentro da pasta para que a reprodução não dependa de outros repositórios. Em 16/12/2026, a simulação subiu do zero e o teste de fumaça passou em todas as verificações, em três rodadas seguidas no mesmo banco.

Variáveis de ambiente lidas por `servidor.py`:

| Variável | Padrão | Uso |
|---|---|---|
| `DB_HOST`, `DB_PORT`, `DB_NAME` | `pg-primary`, `5432`, `portal_b2b` | Conexão com o PostgreSQL |
| `DB_USER` | `svc_produtos` ou `svc_fornecimentos` | Usuário só com DML no próprio schema (K2 da seção 3.4) |
| `DB_PASSWORD` | obrigatória | Senha do usuário do banco |
| `DB_POOL_MAX` | `5` | Máximo de conexões por instância |
| `KAFKA_BOOTSTRAP_SERVERS` | `rp-0:9092` | Brokers do Redpanda |
| `AUTH_JWKS_URL` | vazio | Lista de URLs do JWKS separadas por vírgula; quando definida, substitui a lista padrão |
| `JWT_JWKS_URL`, `JWKS_URL` | injetadas pelo compose do kit | Primeiras fontes do JWKS quando `AUTH_JWKS_URL` está vazia |
| (sem variável) | `http://gateway:8080/.well-known/jwks.json` e `https://identity.matheus-alves.dev/.well-known/jwks.json` | Fontes seguintes da lista padrão; uma fonte fora do ar fica 30 s sem ser consultada e a busca segue para a próxima |
| `JWT_ISSUER`, `JWT_AUDIENCE` | `identity-service`, `b2b-platform` | Emissor (`iss`) e audiência (`aud`) esperados no token |
| `PORT` | `8102` ou `8103` | Porta HTTP |
| `OTEL_SERVICE_NAME` | `produtos-service` ou `fornecimentos-service` | Nome do serviço enviado nos traces OTLP (injetado pelo Compose da AWS) |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | vazio (modo local) | Endpoint HTTP OTLP do sidecar ADOT Collector (`http://adot-collector:4318` na AWS); sem ele, degrada graciosamente |
| `ENVIRONMENT` | `local` | Ambiente de implantação (`integracao` na AWS) nos atributos de recurso do OpenTelemetry |

Cada serviço tem o próprio `Dockerfile` (contexto de build na pasta do serviço, o que evita o problema K4 do kit). Em 11/11/2026, as imagens foram construídas e rodaram no kit com Docker: as quatro instâncias ficaram saudáveis, o teste de fumaça passou nas 13 verificações e o teste de queda do Redpanda confirmou o outbox (seção 11). Em 16/11/2026, com a versão 2.0, o teste de fumaça passou nas 17 verificações atuais em duas rodadas seguidas, incluindo a marcação de movimentação pelo Kafka, a recusa da alteração do produto (409) e a reposição com novo preço. Em 19/11/2026, com a versão 2.1, passou nas 18 verificações em duas rodadas seguidas, incluindo o token de visão de grupo econômico e o `grupoId` no `fornecimento_criado`.

---

## 11. Testes e validação

Os critérios de aceitação CA-01 a CA-19 do Documento de Requisitos são a base dos testes do grupo. O Grupo de Teste roda, de forma independente, testes de contrato, carga (k6) e caos, com as metas do RNF-25. Dois testes previstos pelo Grupo de Teste cobrem diretamente o nosso serviço: comprador tentando criar fornecimento deve receber 403, e evento repetido deve ser ignorado.

**Situação em 07/12/2026, com o banco do grupo de BD (ADR-026):**

| Tipo | Onde | Resultado |
|---|---|---|
| Suítes completas sobre o BDSD `ecb46be` (baseline e migrations 001 a 016), PostgreSQL 17.6 | `servicos/*/tests/`, no CI a cada push | Produtos: 77 aprovados. Fornecimentos: 128 aprovados, inclusive 4 cadastros simultâneos criando um endereço só |
| Ponta a ponta: duas instâncias de cada serviço, PostgreSQL 17.6 com o BDSD, Redpanda v24.1.8 e token RS256 por JWKS | `servicos/integracao-kit/teste_fumaca.py` | 26 de 26 verificações, em duas rodadas seguidas |
| AWS, sem login (o Identity da AWS ainda não tinha usuários) | Manual, pelo balanceador | `/health` 200; rotas sem token 401 `TOKEN_AUSENTE`; token assinado por outra chave 401 `TOKEN_INVALIDO` |

As linhas abaixo são o registro de 11/11/2026, com os schemas próprios e o outbox, que deixaram de existir em 04/12/2026.

| Tipo | Onde | Resultado em 11/11/2026 |
|---|---|---|
| Conformidade (um teste por critério de aceitação, com dublês das portas) | `tests/test_conformidade.py` | Produtos: CA-01 a CA-28, 41 casos aprovados. Fornecimentos: CA-01 a CA-47, 72 casos aprovados |
| Mutação manual (falhas injetadas para confirmar que os testes as detectam) | Fora do repositório | 4 de 4 falhas detectadas: escopo não verificado, sinal da reserva invertido, cancelamento antes da reserva ignorado e `Decimal` criado a partir de `float` |
| Integração com PostgreSQL 16, script do kit e proposta de DDL | `tests/test_postgres.py` | Produtos: 2 aprovados. Fornecimentos: 13 aprovados, inclusive reservas concorrentes com 5 conexões e o outbox (ordem, Kafka fora, tópico recusado, evento repetido, duas instâncias) |
| Mutação manual do outbox | Fora do repositório | 4 de 4 falhas detectadas: sem a trava entre instâncias, ordem trocada, sem bloqueio por chave e sem parar com o broker fora |
| Integração no kit com Docker (duas instâncias de cada serviço, PostgreSQL e Redpanda do kit) | `servicos/integracao-kit/teste_fumaca.py`, manual Em 11/11/2026, 13 de 13 verificações; em 12/11/2026, 14 de 14 (inclui o 403 do token sem empresa) em três de quatro rodadas, com uma falha intermitente não reproduzida na chegada do `produto_cadastrado` ao Fornecimentos logo após a subida. Verificações: prontidão, token HS256 recusado, cadastro numa instância e consulta na outra, `produto_cadastrado` chegando ao Fornecimentos pelo Redpanda, reserva e liberação por `pedido_criado` e `pedido_atualizado` e eventos lidos no Redpanda |
| Queda do Redpanda | Manual, passo 7 do README de `integracao-kit` | Cadastro 201 e prontidão 503 com o Redpanda fora; evento pendente no outbox, publicado de 6 a 25 segundos depois da volta; consumidor reconectado sozinho |

A verificação automática no GitHub (`.github/workflows/testes.yml`, `deploy-produtos.yml` e `deploy-fornecimentos.yml`) roda as duas suítes, com PostgreSQL 17.6 de serviço e o SQL do BDSD fixado no commit `6a12674` (migrations 001 a 026), a cada mudança em `servicos/` ou `docs/banco/`. Para rodar localmente: `pip install -r requirements-dev.txt` e `python -m pytest` na pasta do serviço; os testes de integração exigem `PG_ADMIN_DSN` e `BDSD_DIR` (cópia do `zzMaverick/BDSD`).

**Situação em 16/12/2026 (`9cf678c`):** a matriz de rastreabilidade (`docs/matriz/`) foi gerada de novo com a spec de Produtos v2.9 e tem 126 linhas, todas aprovadas: 80 testes no Produtos e 130 no Fornecimentos, rodados em 16/12, e as execuções na AWS, também de 16/12 (`18/18` e `20/20` no E2E em `https://portal-b2b.printf-pedro.com.br` e `6/6` no Mercado F-27). A validação de unicidade por categoria e nome (`409 PRODUTO_DUPLICADO`) e o catálogo de erros amigáveis (`app/erros.py`) passaram no CI e foram implantados na AWS.

| Critério | Teste que o cobre | Resultado |
|---|---|---|
| ESP-PRD-001, CA-01 a CA-28 | `servicos/produtos-service/tests/test_conformidade.py::test_CA01` a `test_CA28` | Aprovados |
| ESP-FRN-001, CA-01 a CA-47 | `servicos/fornecimentos-service/tests/test_conformidade.py::test_CA01` a `test_CA47` | Aprovados |

---

## 12. Registro de decisões (ADRs)

Formato de cada decisão, baseado em Michael Nygard, *Documenting Architecture Decisions* (2011), com um campo extra de evidência:

- **Contexto:** o problema e os dados que motivam a decisão
- **Decisão:** o que foi escolhido
- **Alternativas consideradas**
- **Consequências:** o que melhora e o que piora
- **Evidência na implementação:** onde a decisão aparece no código
- **Status:** Aceita, Proposta ou Pendente

### Índice

| ADR | Decisão | Status |
|---|---|---|
| 001 | Dois microsserviços: Produtos e Fornecimentos | Aceita |
| 002 | Comunicação entre módulos por eventos no Redpanda (API Kafka) | Aceita |
| 003 | Um schema por serviço no PostgreSQL 16 | Aceita |
| 004 | Estoque controlado por fornecimento, com quantidade disponível e reservada | Aceita (confirmada pelo professor) |
| 005 | Reserva de estoque como Saga coreografada com compensação | Aceita |
| 006 | Reserva atômica por atualização condicional | Proposta |
| 007 | Idempotência por registro de eventos processados no banco | Aceita |
| 008 | `aggregateId` como chave das mensagens | Aceita |
| 009 | Produtor com `acks=all` e idempotência habilitada | Aceita |
| 010 | Consistência entre banco e Kafka | Aceita, com ressalva (seção 14) |
| 011 | Fornecimentos mantém cópia local dos produtos a partir dos eventos | Aceita |
| 012 | Validação local do JWT RS256 com chaves públicas (JWKS) | Aceita |
| 013 | Eventos de alteração e exclusão de produto | Aceita |
| 014 | Exclusão de produto lógica ou física | Aceita (física, só sem movimentação) |
| 015 | Eventos em JSON com envelope canônico | Aceita |
| 016 | Python com FastAPI | Aceita |
| 017 | Front-ends feitos pelo grupo de UX/UI | Aceita |
| 018 | Eventos não carregam token de acesso | Proposta |
| 019 | Tópicos de falha `produtos.dlt` e `fornecimentos.dlt` | Aceita |
| 020 | Padrão de API do kit de infraestrutura | Aceita |
| 021 | Uso do kit como base, com as correções da seção 3.4 | Substituída (seção 14) |
| 022 | Estoque alterado por eventos de pedido e, para repor ou encerrar, pelo fornecedor | Aceita |
| 023 | Dados de produto e fornecimento que a Logística precisa: origem em cidade e UF e peso unitário | Aceita |
| 024 | Convivência com o modelo físico DR-BD-002 do grupo de Banco de Dados (manutenção dos schemas `produtos` e `fornecimentos`) | Substituída pela ADR-026 |
| 025 | Observabilidade na AWS: logs JSON por requisição, métricas Prometheus por rota e tracing OpenTelemetry/X-Ray com `traceparent` no Kafka | Aceita |
| 026 | Adaptação dos dois serviços às tabelas do `public` do grupo de Banco de Dados | Aceita (dois pontos dependem do grupo de Banco de Dados) |

---

### ADR-001: Dois microsserviços, Produtos e Fornecimentos

- **Contexto:** o diagrama do professor separa Produtos (bloco 2) e Fornecimentos (bloco 3). O kit cria um serviço e um schema para cada um.
- **Decisão:** implementar dois serviços independentes, seguindo o diagrama e o kit.
- **Alternativas consideradas:** um único serviço com os dois domínios. Seria mais simples de implementar, mas diverge da arquitetura definida pelo professor.
- **Consequências:** cada serviço pode evoluir e ser implantado separadamente. A relação entre fornecimento e produto passa a cruzar serviços, o que exige o ADR-011.
- **Evidência na implementação:** `servicos/produtos-service/` e `servicos/fornecimentos-service/`, cada um com o próprio pacote `app`, adaptadores, `Dockerfile` e testes.
- **Status:** Aceita

### ADR-002: Comunicação entre módulos por eventos no Redpanda

- **Contexto:** a turma definiu o Kafka como meio de comunicação entre os microsserviços. O kit usa o Redpanda, compatível com a API do Kafka, em 3 brokers com fator de replicação 3. O guia do kit proíbe chamadas síncronas entre APIs nos fluxos de negócio.
- **Decisão:** toda comunicação de negócio com outros serviços acontece por eventos. REST fica restrito a front-end, gateway e serviço.
- **Consequências:** os serviços ficam desacoplados no tempo, porque um pode estar fora do ar sem bloquear o outro. Em troca, a consistência entre serviços passa a ser eventual, e o tratamento de duplicidade e de ordem fica a cargo de cada serviço (ADR-007 e ADR-008).
- **Evidência na implementação:** `adaptadores/kafka.py` (`BarramentoKafka`) nos dois serviços; o domínio só conhece a porta `EventBus` (`app/main.py`).
- **Status:** Aceita

### ADR-003: Um schema por serviço no PostgreSQL 16

- **Contexto:** a legenda do diagrama indica "banco de dados próprio de cada serviço". O kit implementa isso com um único servidor PostgreSQL 16, um banco `portal_b2b` e um schema por serviço, com um usuário por serviço que só acessa o próprio schema. O padrão *Database per service* (microservices.io) admite essa forma, chamada *schema per service*, ao lado de tabelas privadas por serviço e de um servidor por serviço.
- **Decisão:** usar os schemas `produtos` e `fornecimentos`, com os usuários `svc_produtos` e `svc_fornecimentos`, e no máximo 5 conexões por instância.
- **Alternativas consideradas:** um servidor de banco por serviço. Isola melhor as falhas, mas não é o que o kit oferece.
- **Consequências:** o isolamento entre serviços depende das permissões de cada usuário, que hoje estão incorretas no script do kit (seção 3.4, K1). Uma falha do servidor de banco afeta todos os serviços ao mesmo tempo.
- **Evidência na implementação:** `adaptadores/postgres.py` dos dois serviços (schemas `produtos` e `fornecimentos`, usuários `svc_*`, pool de até 5 conexões em `servidor.py`). Tabelas: `docs/banco/01-proposta-ddl-produtos-fornecimentos.sql`. Testado em `tests/test_postgres.py` contra o script real do kit.
- **Status:** Aceita

### ADR-004: Estoque controlado por fornecimento

- **Contexto:** vários fornecedores podem ofertar o mesmo produto, cada um com o seu preço (aula 1, 16:04). O professor descreve o estoque com uma parte disponível e uma parte bloqueada por pedidos (aula 1, 8:13 a 9:42). No kit, a quantidade disponível fica na tabela `fornecimento`.
- **Decisão:** cada fornecimento tem a sua quantidade disponível e a sua quantidade reservada.
- **Alternativas consideradas:** estoque único por produto. Não permite saber de qual fornecedor sai a quantidade de um pedido.
- **Consequências:** o pedido precisa identificar o fornecimento. O exemplo de `pedido_criado` do kit traz `fornecedorId` e `produtoId`, mas não o `fornecimentoId` (P-02). O grupo de Pedidos passou a enviar o `fornecimentoId` (19/11/2026, issue #1).
- **Evidência na implementação:** `servicos/fornecimentos-service/app/main.py` (`processar_pedido_criado`, `processar_pedido_atualizado`); colunas `quantidade_disponivel` e `quantidade_reservada` da tabela `fornecimento`.
- **Status:** Aceita: o professor confirmou em 12/11/2026 que o estoque é por fornecimento, isto é, por produto e por fornecedor ([issue #5](https://github.com/davicalvarenga/Sistema-MicServ-SD/issues/5))

### ADR-005: Reserva de estoque como Saga coreografada com compensação

- **Contexto:** criar um pedido e reservar o estoque são operações em serviços e schemas diferentes, então não cabem em uma única transação de banco. O professor chama a operação de transação e pede que o cancelamento devolva a quantidade (aula 1, 9:18 a 9:42).
- **Decisão:** usar o padrão Saga (microservices.io; Garcia-Molina e Salem, 1987) na forma coreografada. Cada serviço reage aos eventos do outro: `pedido_criado` provoca a reserva, o cancelamento provoca a liberação (ação de compensação) e a venda concluída provoca a baixa.
- **Alternativas consideradas:** Saga orquestrada, com um coordenador central que comanda cada passo. Facilita acompanhar o fluxo, mas exige um componente a mais e um dono para ele. Com só dois participantes (Pedidos e Fornecimentos), a coreografia é suficiente.
- **Consequências:** existe um intervalo em que o pedido já existe e a reserva ainda não foi feita. Se a reserva falhar, Pedidos precisa ser avisado (P-16). O momento em que o pedido é criado foi definido pelo professor em 12/11/2026: na abertura do leilão ou da negociação, o que mantém o estoque bloqueado durante o leilão. O kit, que cria o pedido depois de `negociacao_fechada`, precisa ser alterado pela Infraestrutura. Leilão sem vencedor termina com o pedido cancelado e a reserva liberada.
- **Evidência na implementação:** `servicos/fornecimentos-service/app/main.py`: reserva em `pedido_criado`, liberação e baixa em `pedido_atualizado`, `reserva_estoque_recusada` quando falta saldo. Critérios CA-17 a CA-30 da ESP-FRN-001.
- **Revisão de 19/11/2026:** o grupo de Pedidos confirmou a coreografia: `CANCELADO` libera a reserva, `VENDA_CONCLUIDA` dá baixa (publicado uma vez por pedido, no fechamento da negociação) e `reserva_estoque_recusada` cancela o pedido. Um `CANCELADO` que chega antes do `pedido_criado` fica registrado e impede a reserva posterior.
- **Status:** Aceita ([issue #1](https://github.com/davicalvarenga/Sistema-MicServ-SD/issues/1))

### ADR-006: Reserva atômica por atualização condicional

- **Contexto:** o professor cita o caso de 30 compradores querendo o mesmo produto na mesma hora (aula 1, 14:40). Se duas reservas lerem o mesmo saldo e gravarem em seguida, as duas podem ser aceitas e o estoque fica negativo. Os eventos de pedido usam o `pedidoId` como chave, então pedidos diferentes para o mesmo fornecimento podem ser processados ao mesmo tempo por instâncias diferentes do serviço.
- **Decisão:** fazer a reserva com uma única instrução de atualização que só tem efeito se houver saldo, por exemplo: `UPDATE fornecimentos.fornecimento SET quantidade_disponivel = quantidade_disponivel - %s, quantidade_reservada = quantidade_reservada + %s WHERE id = %s AND quantidade_disponivel >= %s`. Se nenhuma linha for alterada, a reserva é recusada.
- **Alternativas consideradas:**
  - Bloqueio pessimista (`SELECT ... FOR UPDATE` seguido de `UPDATE`): correto, mas mantém a linha bloqueada por mais tempo e exige duas instruções.
  - Controle otimista com coluna de versão: evita bloqueio, mas obriga a repetir a operação quando há conflito, o que é frequente justamente no cenário de alta disputa citado pelo professor.
- **Justificativa:** o banco confirmado pelo kit é o PostgreSQL 16. No nível de isolamento padrão (Read Committed), uma segunda atualização concorrente sobre a mesma linha espera a primeira terminar e reavalia a condição `WHERE` sobre a versão nova da linha (documentação do PostgreSQL, seção *Transaction Isolation*). Assim, a segunda reserva vê o saldo já reduzido. Os parâmetros (`%s`) evitam injeção de SQL.
- **Verificação:** em 26/10/2026, duas sessões tentaram reservar 60 unidades de um fornecimento com 100, ao mesmo tempo. A segunda esperou a primeira, reavaliou a condição e não reservou nada (`UPDATE 0`). O estoque terminou com 40 disponíveis e 60 reservadas (teste T11 em [`banco/README.md`](banco/README.md)).
- **Evidência na implementação:** `servicos/fornecimentos-service/adaptadores/postgres.py`, método `aplicar_movimento` (UPDATE condicional). Teste `test_reservas_concorrentes_nao_deixam_saldo_negativo` (5 conexões, 20 tentativas, 10 reservas) e CA-42.
- **Status:** Proposta ([issue #10](https://github.com/davicalvarenga/Sistema-MicServ-SD/issues/10))

### ADR-007: Idempotência por registro de eventos processados no banco

- **Contexto:** o Kafka entrega uma mensagem de novo se o consumidor falhar depois de processar e antes de registrar o offset (documentação do Apache Kafka, seção *Message Delivery Semantics*). O guia do kit exige a tabela `processed_events`, e o Grupo de Teste vai enviar o mesmo evento várias vezes para verificar.
- **Decisão:** gravar o `eventId` de cada evento consumido na tabela `processed_events` do próprio schema, na mesma transação da alteração de dados. Se o `eventId` já existir, o evento é ignorado e o fato é registrado no log.
- **Alternativas consideradas:** o controle em memória da biblioteca comum do kit (`services/common/consumer.py`). Foi descartado porque se perde quando o serviço reinicia e não é compartilhado entre as instâncias `app1` e `app2`.
- **Consequências:** a gravação no banco e o registro do evento são atômicos. Se o processo cair entre os dois, nenhum dos dois acontece.
- **Evidência na implementação:** `servicos/fornecimentos-service/app/main.py`, função `ao_receber`: verificação e registro do `eventId` na mesma transação. CA-18 e CA-26 (falha desfaz a transação e não registra o evento).
- **Status:** Aceita

### ADR-008: `aggregateId` como chave das mensagens

- **Contexto:** o Kafka só garante ordem dentro de uma partição, e mensagens com a mesma chave vão para a mesma partição (documentação do Apache Kafka). O catálogo do kit define a chave de cada tópico.
- **Decisão:** usar `produtoId` nos eventos de produto e `fornecimentoId` em `fornecimento_criado` e `estoque_atualizado`, como no `CONTRACTS.md` e no código do kit. O guia do kit cita `produto_id` para esses dois tópicos, divergência registrada na P-33.
- **Consequências:** os eventos de um mesmo fornecimento chegam na ordem em que foram publicados, dentro de cada tópico.
- **Evidência na implementação:** `app/http_comum.py` (`envelope`) e chamadas de `publish` em `app/main.py`: `produtoId`, `fornecimentoId` e `pedidoId` como chave. CA-12 (Produtos) e CA-46 (Fornecimentos).
- **Status:** Aceita

### ADR-009: Produtor com `acks=all` e idempotência habilitada

- **Contexto:** desde o Kafka 3.0 (KIP-679), esses são os valores padrão do produtor Java. Um defeito impediu que fossem aplicados nas versões 3.0.0 e 3.1.0, corrigido em 3.0.1, 3.1.1 e 3.2.0 (notas de atualização do Apache Kafka, KAFKA-13598). A biblioteca comum do kit já configura os dois valores.
- **Decisão:** manter `acks=all` e `enable_idempotence=True` de forma explícita.
- **Consequências:** evita mensagens perdidas por falha de um broker e duplicatas causadas por novas tentativas do produtor.
- **Evidência na implementação:** Construtor de `BarramentoKafka` em `adaptadores/kafka.py` (`acks=all`, `enable.idempotence=True`); `publish` só retorna após a confirmação do broker.
- **Status:** Aceita

### ADR-010: Consistência entre banco e Kafka

- **Contexto:** gravar no banco e publicar no Kafka são duas operações separadas. Se a gravação funcionar e a publicação falhar, os outros serviços ficam sem saber da mudança. A biblioteca comum do kit, nesse caso, guarda o evento numa lista em memória e segue em frente (seção 3.4, K6).
- **Alternativas:**
  - Padrão *Transactional Outbox* (microservices.io): o evento é gravado numa tabela do próprio schema, na mesma transação, e um processo separado o publica no Kafka. Resolve o problema, mas exige uma tabela a mais, que depende do grupo de Banco de Dados, e um publicador.
  - Publicação logo após a gravação, devolvendo erro ao cliente se a publicação falhar: mais simples, mas ainda há uma janela em que o dado foi gravado e o evento não saiu.
- **Decisão:** outbox no adaptador. A porta `EventBus` de produção (`BarramentoOutbox`) grava o envelope na tabela `outbox` do schema e retorna. Uma thread lê os pendentes na ordem de gravação, publica no Kafka e marca `publicado_em`. Só uma instância publica de cada vez (advisory lock do PostgreSQL), o que mantém a ordem por `aggregateId` mesmo com duas instâncias do serviço. Se um tópico recusar um evento, os eventos seguintes da mesma chave esperam, e os das outras chaves seguem.
- **Ressalva:** o envelope é gravado logo depois do commit da alteração, e não na mesma transação, porque as ESPs mandam publicar depois da transação (ESP-FRN-001, §5.1). A regra existe porque o barramento em memória usado nos testes pode chamar os handlers no mesmo fluxo da publicação (mesmo parágrafo da ESP). Fica uma janela pequena: se o processo cair entre o commit e a gravação no outbox, o evento se perde (seção 14).
- **Consequências:** o Redpanda fora do ar não perde eventos nem gera erro para o cliente da API. A entrega passa a ser "pelo menos uma vez": se o processo cair depois de publicar e antes de marcar, o evento sai de novo, e os consumidores o descartam pelo `eventId` (ADR-007).
- **Evidência na implementação:** `servicos/*/adaptadores/outbox.py` (idêntico nos dois serviços), ligado em `servidor.py`. Testes de integração com PostgreSQL 16 em `servicos/*/tests/test_postgres.py`: ordem, Kafka fora, tópico recusado, evento repetido, duas instâncias ao mesmo tempo, publicação pela thread e fluxo completo com o serviço. Quatro defeitos introduzidos de propósito no adaptador foram detectados pelos testes.
- **Status:** Aceita, com a ressalva acima

### ADR-011: Fornecimentos mantém cópia local dos produtos

- **Contexto:** o serviço de Fornecimentos precisa saber se um produto existe (RN-03), mas não pode acessar o schema de Produtos (ADR-003). O catálogo do kit lista o `fornecimentos-service` como consumidor de `produto_cadastrado`.
- **Decisão:** Fornecimentos consome `produto_cadastrado` e mantém uma tabela local com os produtos válidos. Alteração e exclusão dependem do ADR-013.
- **Alternativas consideradas:** consultar o serviço de Produtos por REST a cada novo fornecimento. Cria dependência síncrona, o que contraria o ADR-002.
- **Consequências:** a cópia local pode ficar alguns instantes atrasada em relação ao serviço de Produtos (consistência eventual). A tabela local também depende do DDL do grupo de Banco de Dados.
- **Evidência na implementação:** `servicos/fornecimentos-service/app/main.py` (`processar_produto`) e tabela `produto_referencia`. CA-14 a CA-16 da ESP-FRN-001.
- **Status:** Aceita

### ADR-012: Validação local do JWT RS256 com chaves públicas (JWKS)

- **Contexto:** todos os endpoints exigem autenticação, e o token expirado precisa ser recusado (exigência do professor). O kit definia JWT HS256 com a chave compartilhada `JWT_SECRET_KEY`, o que permitiria a qualquer serviço emitir tokens válidos (risco registrado na versão anterior deste ADR). Em 09/11/2026, o grupo de Autenticação definiu, nas issues #2 e #13, tokens RS256 com as chaves públicas publicadas em `/.well-known/jwks.json`, e os claims `sub`, `tenant_id` e `active_scope`.
- **Decisão:** validar o token em cada requisição com a chave pública do `kid` do token, aceitando só o algoritmo RS256. Em produção, as chaves vêm do JWKS do serviço de Autenticação, com cache de 1 hora (`jwt.PyJWKClient`); no código do serviço, elas chegam pela porta `ChavesPublicas` das ESPs, o que permite testar sem rede. Responder 401 ou 403 no formato RFC 7807 (atualizada pela RFC 9457, com o mesmo formato).
- **Alternativas consideradas:** HS256 com chave compartilhada (definição original do kit), descartada pelo risco de emissão de tokens por qualquer serviço; introspecção no serviço de Autenticação (RFC 7662), que permite revogação imediata, mas exige uma chamada por requisição.
- **Consequências:** só o serviço de Autenticação emite tokens. Não há chamada de rede por requisição, só a busca das chaves a cada hora. Um token continua válido até expirar (15 minutos). Fixar `algorithms=["RS256"]` impede o ataque de confusão de algoritmo, em que um token HS256 é assinado com a chave pública como segredo. O kit ainda descreve HS256 e precisa ser alinhado (P-34).
- **Evidência na implementação:** `app/http_comum.py` (`autenticar`: RS256 fixo, `kid` obrigatório, claims `sub`, `tenant_id`, `active_scope`, expiração pelo relógio injetado) e `adaptadores/chaves_jwks.py` (`PyJWKClient` com cache de 1 hora). CA-14 a CA-17 (Produtos) e CA-31 a CA-34 (Fornecimentos), incluindo token HS256 recusado.
- **Revisão em 12/11/2026 (F12 do Documento de Requisitos):** o token real do Identity-Service traz `iss` = `identity-service` e `aud` = `b2b-platform`. O serviço passou a conferir os dois; antes, aceitava um token emitido para outro sistema com a mesma chave. Os valores são parâmetros de `create_app`, lidos de `JWT_ISSUER` e `JWT_AUDIENCE` no `servidor.py`. Também passaram a valer, como no grupo de Logística: token sem empresa ou escopo (o do login) → 403 `CONTEXTO_NAO_SELECIONADO`, em vez de 401; serviço de chaves fora do ar → 503, em vez de 401. Nos dois casos, o 401 faria a tela encerrar a sessão do usuário sem ele ter errado nada. O adaptador `ChavesJwks` busca o JWKS de novo, para `kid` desconhecido, no máximo uma vez a cada 5 segundos, o que impede que tokens com `kid` inventado gerem uma chamada ao serviço de Autenticação por requisição. Evidência: CA-29 a CA-31 (Produtos), CA-48 a CA-50 (Fornecimentos), `tests/test_chaves_jwks.py` (servidor JWKS local) e cinco defeitos introduzidos de propósito, todos detectados.
- **Revisão em 18/11/2026 (análise do código do Identity-Service, commit `800f2d8`, e respostas do grupo de Autenticação nas issues #32 a #34):**
  - O `switch-context` também emite um token de visão de grupo econômico (`view_mode` `MACRO_GROUP`), com `tenant_id` nulo e a lista `allowed_tenants`. Antes, o serviço o tratava como o token do login (403 `CONTEXTO_NAO_SELECIONADO`). Agora as consultas o aceitam, e cadastro, alteração e exclusão o recusam com 403 `CONTEXTO_DE_GRUPO_NAO_PERMITIDO`, porque produto e oferta precisam de uma única empresa dona. Na vitrine, o fornecedor nessa visão vê as ofertas zeradas das empresas do grupo. Regra aprovada pelo grupo de Autenticação. Evidência: `autenticar(..., exige_empresa)` e `empresas_do_token` em `app/http_comum.py`; CA-39 e CA-40 (Produtos), CA-59 e CA-60 (Fornecimentos).
  - Revogação: logout, suspensão do usuário e bloqueio da empresa só valem na hora dentro do serviço de Autenticação, que mantém a lista de revogação no Redis. Nos nossos serviços o token continua aceito até o `exp`, no máximo 15 minutos. O risco foi aceito (seção 13). O grupo de Autenticação confirmou que é o comportamento esperado e indicou duas saídas para casos críticos: consumir `tenant_bloqueado` e `usuario_bloqueado`, ou chamar o `introspect` deles a cada requisição (a alternativa já descartada acima).
  - Expiração sem folga de relógio: o SDK do grupo de Autenticação aceita 60 s depois do `exp`; os nossos serviços não aceitam nenhuma folga. Mantido, com o aval do grupo de Autenticação (issue #32).
- **Status:** Aceita

### ADR-013: Eventos de alteração e exclusão de produto

- **Contexto:** as orientações de Kafka exigem eventos de alteração e exclusão de produto. O kit só cria o tópico `produto_cadastrado`, e cada evento tem um tópico próprio.
- **Alternativas:**
  - Pedir os tópicos `produto_atualizado` e `produto_excluido`. Segue o padrão do kit, mas a ordem entre cadastro e alteração de um mesmo produto não é garantida, porque estão em tópicos diferentes. O consumidor precisaria comparar `timestamp` ou versão.
  - Publicar os três tipos de evento em um único tópico de produto, distinguidos pelo `eventType`. Garante a ordem por `produtoId` (Kleppmann, 2018), mas foge do padrão de um tópico por evento.
- **Decisão:** tópicos separados `produto_atualizado` e `produto_excluido`, no padrão do kit. A ordem entre tópicos é tratada no consumidor: o `fornecimentos-service` só aplica o evento mais novo que o último aplicado ao produto (`versao_evento`), e uma exclusão que chegue antes do cadastro cria a cópia já inativa. Como o professor só permite alterar ou excluir produto sem movimentação, os casos de corrida ficam raros.
- **Evidência na implementação:** `alterar_produto` e `excluir_produto` em `servicos/produtos-service/app/main.py` (CA-33 e CA-34); `processar_produto_atualizado` e `processar_produto_excluido` em `servicos/fornecimentos-service/app/main.py` (CA-58). Os tópicos ainda não existem no kit (P-26): o Redpanda em modo `dev-container` os cria com 1 partição, e a criação com 3 partições foi pedida à Infraestrutura.
- **Status:** Aceita

### ADR-014: Exclusão de produto lógica ou física

- **Contexto:** a exclusão de um produto com fornecimentos ativos ou pedidos em andamento não estava definida. A tabela `produto` do kit não tem coluna de situação.
- **Alternativas:** exclusão lógica (o produto é marcado como inativo, o que exige ajuste no DDL) ou exclusão física (o registro é apagado).
- **Decisão:** definida pelo professor em aula (F16 do Documento de Requisitos). O produto só pode ser alterado ou excluído enquanto não tiver movimentação. O produto sem movimentação que foi cadastrado errado é apagado (exclusão física). Com movimentação, uma especificação diferente é um produto novo.
- **Como o serviço sabe da movimentação:** o `produtos-service` consome `fornecimento_criado` e marca o produto (coluna `movimentado`, DDL v1.4). Pedido só existe sobre fornecimento, então isso cobre também os pedidos. Alteração e exclusão usam `UPDATE` e `DELETE` condicionais (`WHERE NOT movimentado`): se o evento chegar entre a leitura e a gravação, a operação falha com 409, sem corrida.
- **Consequências:** o serviço de Produtos passa a consumir um tópico. Fica uma janela de cerca de 1 segundo em que uma oferta pode ser criada enquanto o produto é excluído (seção 13).
- **Evidência na implementação:** `marcar_movimentado`, `atualizar_se_sem_movimentacao` e `excluir_se_sem_movimentacao` no adaptador PostgreSQL do Produtos; CA-35, CA-37 e CA-38 da ESP-PRD-001 v2.0; teste de integração com PostgreSQL.
- **Status:** Aceita ([issue #6](https://github.com/davicalvarenga/Sistema-MicServ-SD/issues/6))

### ADR-015: Eventos em JSON com envelope canônico

- **Contexto:** todos os grupos precisam ler os eventos uns dos outros. O kit define o envelope e sobe o Schema Registry do Redpanda com compatibilidade `BACKWARD`.
- **Decisão:** publicar em JSON com os campos `eventId`, `eventType`, `eventVersion`, `timestamp`, `source`, `correlationId`, `aggregateId` e `payload`.
- **Pendência:** se o registro dos schemas no Schema Registry é obrigatório (P-08).
- **Evidência na implementação:** `app/http_comum.py` (`envelope`); conteúdo dos eventos conforme `docs/contrato-eventos.md`.
- **Status:** Aceita

### ADR-016: Python com FastAPI

- **Contexto:** a linguagem é livre (aula 2, 21:45). O kit entrega boilerplates em FastAPI com Dockerfile e uma biblioteca comum de autenticação, erros, eventos e logs, e diz que os grupos podem removê-los ou alterá-los.
- **Decisão proposta:** usar Python 3.12 com FastAPI, aproveitando o boilerplate e a biblioteca comum com as correções da seção 3.4.
- **Alternativas consideradas:** outra linguagem. Exigiria reimplementar o envelope, o padrão de erros, a validação do token e os endpoints técnicos, com mais risco de divergir dos outros grupos.
- **Evidência na implementação:** `servicos/produtos-service/app` e `servicos/fornecimentos-service/app` (FastAPI 0.140.13 com Starlette 1.10.0 desde 04/12/2026); imagem `python:3.12-slim` nos `Dockerfile`.
- **Status:** Aceita (implementada em 10/11/2026)

### ADR-017: Front-ends feitos pelo grupo de UX/UI

- **Contexto:** o professor exige modo escuro, acessibilidade e responsividade (aula 2). O guia do kit atribui os front-ends ao grupo de UX/UI, incluindo `/app/produtos` ("Catálogo e Gestão de Estoque do Fornecedor").
- **Decisão:** o grupo entrega a API e os erros no formato RFC 7807, e o grupo de UX/UI faz as telas.
- **Consequências:** o contrato da API (seção 5 e `/docs`) passa a ser a interface entre os dois grupos.
- **Evidência na implementação:** Não se aplica ao código do grupo: o repositório não tem telas.
- **Status:** Aceita

### ADR-018: Eventos não carregam token de acesso

- **Contexto:** o token é temporário, e o evento fica guardado no Redpanda por 7 dias.
- **Decisão:** os eventos levam apenas o identificador da empresa e do usuário que executou a ação, nunca o token.
- **Consequências:** o consumidor não pode usar o token do evento para chamar outros serviços em nome do usuário. Também não há credencial exposta no Redpanda.
- **Evidência na implementação:** Os payloads montados em `app/main.py` levam só `empresaId` e `usuarioId`. CA-27 e CA-47 verificam que o token não aparece nos eventos nem nos logs.
- **Status:** Proposta

### ADR-019: Tópicos de falha `produtos.dlt` e `fornecimentos.dlt`

- **Contexto:** uma mensagem com formato inválido, se não for tratada, faz o consumidor tentar processá-la para sempre e trava as mensagens seguintes da mesma partição. O Apache Kafka não oferece esse recurso para consumidores comuns (ele existe apenas no Kafka Connect), então o envio ao tópico de falha é feito pelo próprio serviço. O kit cria um tópico de falha por serviço.
- **Decisão:** depois de 3 tentativas com espera de 1, 2 e 4 segundos, a mensagem vai para `produtos.dlt` ou `fornecimentos.dlt`, com o evento original e o erro, e o consumo continua.
- **Evidência na implementação:** `servicos/fornecimentos-service/app/main.py` (`enviar_dlt`) publica em `fornecimentos.dlt` com `originalEvent`, `error`, `stackTrace` e `failedAtAttempt`. CA-16 e CA-23 a CA-26. As novas tentativas com espera não foram implementadas (seção 14).
- **Status:** Aceita

### ADR-020: Padrão de API do kit de infraestrutura

- **Contexto:** o guia do kit define um padrão comum para todas as APIs, e o Grupo de Teste vai verificar esse padrão.
- **Decisão:** rotas com prefixo `/api/v1`, erros no formato RFC 7807 com `correlationId` e `timestamp`, paginação com `page` e `size` (máximo 100), endpoints `/health`, `/health/live`, `/health/ready`, `/metrics` e `/docs`, cabeçalho `X-Correlation-Id` repassado aos logs e aos eventos, e logs em JSON na saída padrão.
- **Consequências:** os front-ends e os testes tratam todos os serviços da mesma forma. O padrão de erros do FastAPI para validação precisa ser substituído (seção 3.4, K9).
- **Evidência na implementação:** `app/http_comum.py`: `configurar_http` (correlation id, métricas, `/health`, `/health/live`, `/health/ready`, tratamento de 404 e 405), `resposta_erro` (RFC 7807 com `codigo`, `correlationId` e `timestamp`) e `paginacao`. CA-18 a CA-23 (Produtos) e CA-35 a CA-40 (Fornecimentos).
- **Status:** Aceita

### ADR-021: Uso do kit como base, com correções

- **Contexto:** o kit acelera o início do trabalho, mas tem os pontos da seção 3.4, alguns dos quais impedem o serviço de funcionar (K1, K3, K4) ou de atender aos requisitos (K5 a K10).
- **Decisão proposta:** partir do boilerplate e da biblioteca comum do kit, corrigir no nosso código o que é nosso (K5 a K10) e reportar ao grupo de Infraestrutura o que é da plataforma (K1 a K4, K11), com a evidência de cada ponto.
- **Alternativas consideradas:** escrever os serviços do zero, sem o kit. Daria mais controle, mas perderia a padronização com os outros grupos.
- **Evidência na implementação:** Divergência registrada na seção 14: o código foi escrito pelo grupo, sem reaproveitar a biblioteca comum do kit.
- **Status:** Substituída: o grupo seguiu as convenções do kit, mas não reaproveitou o código dele (seção 14)

### ADR-022: Estoque alterado só por eventos de pedido

- **Contexto:** o boilerplate do kit expõe `POST /api/v1/fornecimentos/{id}/baixa-estoque`, sem autenticação. O fluxo definido pelo professor altera o estoque a partir dos pedidos (RF-14, RF-19, RF-20).
- **Decisão:** não expor endpoint de baixa. Reserva, liberação e baixa acontecem só pelos eventos de pedido. Depois da resposta do professor sobre a P-11, o fornecedor dono pode repor quantidade, mudar o preço (que vale para todo o estoque da oferta) e encerrar a oferta, zerando o disponível, por `PATCH /api/v1/fornecimentos/{id}`. O estoque não é cancelado nem apagado, para manter o histórico, e a oferta zerada sai da vitrine dos compradores.
- **Consequências:** duas portas de entrada para o estoque (eventos de pedido e alteração do fornecedor), as duas pelo mesmo `aplicar_movimento` condicional ou por um `UPDATE` atômico, o que mantém a atomicidade. O encerramento preserva a quantidade reservada para pedidos em andamento.
- **Evidência na implementação:** `alterar_fornecimento` em `servicos/fornecimentos-service/app/main.py` e `zerar_disponivel` no adaptador PostgreSQL (um só comando, com `FOR UPDATE`); CA-51 a CA-57 da ESP-FRN-001 v2.0. Não há endpoint de baixa; `DELETE` responde 405 (CA-40).
- **Status:** Aceita

### ADR-023: Origem em cidade e UF e peso unitário do produto

- **Contexto:** a Logística cota o frete a partir do ponto de coleta e do peso da carga. Ela pediu (Documento de Requisitos, F11) que a origem do fornecimento seja cidade e UF e que o produto tenha um peso unitário opcional, porque com as unidades `UN`, `CX` e `L` não há como saber o peso. A origem era texto livre no kit (P-05).
- **Decisão:** `origem` passa a ser um objeto `{cidade, uf}`, com a UF validada contra as 27 siglas, no mesmo formato que a Logística propôs para o `pedido_criado`. O produto ganha `peso_unitario_kg`, opcional, com até 3 casas decimais (1 grama). O banco reaproveita a coluna `origem` do kit para a cidade e acrescenta `origem_uf` e `peso_unitario_kg`.
- **Alternativas consideradas:** manter a origem como texto no formato "Cidade-UF", que obrigaria cada consumidor a separar os dois valores e não permitiria validar a UF; peso obrigatório, que obrigaria o fornecedor a informar um dado inútil para `KG` e `TON`; a Logística consumir os eventos de produto e fornecimento diretamente (plano B dela), que fica possível com os mesmos campos.
- **Consequências:** a mudança na origem é incompatível com a versão 1.1 das ESPs e do contrato, mas ainda não havia consumidor do `fornecimento_criado`. O cálculo do peso da carga fica com o grupo de Pedidos, que aceitou a proposta da Logística em 19/11/2026 (issue #1).
- **Evidência na implementação:** `origem_valida` e `UFS` em `servicos/fornecimentos-service/app/main.py`; `_peso_unitario` em `servicos/produtos-service/app/main.py`; colunas e `CHECK` na proposta de DDL v1.2. CA-03, CA-05 e CA-12 (Fornecimentos) e CA-04 e CA-28 (Produtos).
- **Status:** Aceita

### ADR-024: Convivência com o modelo físico DR-BD-002 do grupo de Banco de Dados

- **Contexto:** em 30/11/2026, o grupo de Banco de Dados publicou o contrato DR-BD-002 v1.0 (repositório `zzMaverick/BDSD`, commit `c07e0e3`), criando um banco único `portal_b2b` com 13 tabelas no schema `public` e marcando o próprio critério de isolamento por domínio (CA-050 / RNF-002) como não atendido (issue #1 aberta pelo QA). O modelo do `public` diverge de regras confirmadas pelo professor e pelos outros grupos: `fornecimento` exige `negociacao_id NOT NULL` (mas a oferta nasce antes da negociação para ir à vitrine), `quantidade_disponivel` é `INT` (precisamos de 2 casas decimais para `KG` e `L`), `categoria_produto` é tabela por UUID (adotamos lista fixa de 8 valores, RN-09), e não existem `origem`/`origem_uf`, `quantidade_reservada`, `peso_unitario_kg`, `movimentado`, `produto_referencia`, `reserva` nem `outbox`.
- **Decisão:** manter os schemas isolados `produtos` e `fornecimentos` do kit (ADR-003), tendo `docs/banco/01-proposta-ddl-produtos-fornecimentos.sql` como DDL oficial dos dois serviços, alinhado com Logística e Negociação. As tabelas `public.produto`, `public.categoria_produto` e `public.fornecimento` do DR-BD-002 não são usadas pelos nossos serviços.
- **Verificação empírica (PostgreSQL 16.2, 30/11/2026):** testamos a aplicação do `01_estrutura.sql` do `zzMaverick/BDSD` junto com o `01-init.sql` do kit e o nosso DDL nas duas ordens (kit → BDSD → nosso DDL e kit → nosso DDL → BDSD). Em ambas, as 13 tabelas do `public` coexistem sem conflito com `produtos` (3 tabelas) e `fornecimentos` (6 tabelas), `svc_produtos` e `svc_fornecimentos` recebem `permission denied` ao tentar ler o `public`, e todos os 18 testes de integração com PostgreSQL passaram. Aplicado **no lugar** do `01-init.sql`, o `01_estrutura.sql` derruba os dois serviços porque não cria roles (`portal_ddl`, `svc_*`) nem schemas. Além disso, o `01_estrutura.sql` não é idempotente (falha na segunda execução com `relation "perfil" already exists`).
- **Alternativas consideradas:** reescrever os dois serviços para usar as tabelas do `public`. Descartada por violar regras do professor (oferta na vitrine, quantidades decimais, reserva de estoque e origem para frete), quebrar o padrão de isolamento adotado pelos demais grupos e pela Infraestrutura, e contrariar a própria issue #1 do QA sobre o CA-050. Caso o professor determine formalmente a adoção do banco único, a migração será reavaliada com toda a turma.
- **Consequências:** exige coordenação operacional no RDS (ordem: `01-init.sql` → `01_estrutura.sql` uma única vez → `01-proposta-ddl-produtos-fornecimentos.sql` como `portal_ddl`) e confirmação de quem aplicará o nosso DDL no RDS (a Infra registrou na issue #8 que essa execução fica com o grupo de Banco de Dados).
- **Revisão (01/12/2026), decisão do professor:** quem controla o RDS usa unicamente o SQL do repositório do grupo de Banco de Dados, e o banco só muda por migração publicada nesse repositório. A decisão de manter os schemas `produtos` e `fornecimentos` continua, mas o caminho muda: em vez de aplicar a proposta de DDL sobre o `01-init.sql` do kit, entregamos ao grupo de Banco de Dados a migração `docs/banco/02-migracao-produtos-fornecimentos.sql`, que cria os dois schemas, as 9 tabelas e as permissões de DML sem depender do `01-init.sql` nem da role `portal_ddl` e sem tocar no `public`. Verificação: aplicada depois do `00_criar_banco.sql`, do `01_estrutura.sql` e do `02_carga_perfis.sql` do `zzMaverick/BDSD` e das permissões do kit (commit `9d0f36c`), roda duas vezes sem erro, produz estrutura idêntica à do `01-init.sql` com a proposta de DDL (comparação do `pg_dump`) e a suíte completa passa (68 testes no Produtos e 120 no Fornecimentos).
- **Revisão (01/12/2026), pipeline do BDSD:** a Infraestrutura zerou o RDS (PostgreSQL 17) e o recriou só com o baseline do BDSD, o que apagou os nossos schemas. Mudanças novas entram em `migrations/` do BDSD, validadas num PostgreSQL 17.6 limpo, sem as roles `svc_*`, antes de irem ao RDS. A versão 1.1 da migração concede as permissões só às roles que existirem, para passar nessa validação. Verificação em PostgreSQL 17.6 reproduzindo os dois jobs do pipeline: CI sem roles e RDS com administrador sem superusuário; a suíte completa passa sobre o banco resultante.
- **Evidência na implementação:** `docs/banco/01-proposta-ddl-produtos-fornecimentos.sql`; `servicos/produtos-service/adaptadores/postgres.py` e `servicos/fornecimentos-service/adaptadores/postgres.py` (todas as queries qualificadas em `produtos.*` e `fornecimentos.*`).
- **Status:** Aceita; revisada em 01/12/2026 pela decisão do professor (migração entregue ao grupo de Banco de Dados)

### ADR-025: Observabilidade na AWS (logs JSON, Prometheus por rota e OpenTelemetry/X-Ray)

- **Contexto:** em 30/11/2026, a Infraestrutura publicou a stack de observabilidade na AWS (CloudWatch Logs com KMS, Dashboard consolidado e sidecar ADOT Collector coletando `/metrics` para CloudWatch EMF e OTLP para AWS X-Ray) e definiu três ajustes obrigatórios por microsserviço em `docs/GUIA-OBSERVABILIDADE-GRUPOS.md` (RNF-27, RNF-31 e RNF-32).
- **Decisão:**
  1. **Logs JSON (`RNF-27` / `RF-15`):** cada requisição HTTP (exceto `/metrics`) registra uma linha JSON em `stdout` com `timestamp`, `level`, `service`, `correlationId` e rota parametrizada, sem cabeçalhos nem corpo; o access log em texto plano do `uvicorn` é desabilitado (`access_log=False`).
  2. **Métricas Prometheus (`RNF-31`):** `GET /metrics` em `app/http_comum.py` expõe `http_requests_total` (labels `service`, `method`, `path`, `status_code`) e o histograma `http_request_duration_seconds` (`_bucket`, `_sum`, `_count`, labels `service`, `method`, `path`) usando o template da rota (`route.path`) para evitar explosão de cardinalidade, implementado com biblioteca padrão em `app/` para preservar o isolamento de dependências verificado em CA-26 e CA-45.
  3. **Tracing distribuído (`RNF-32`):** novo adaptador `adaptadores/telemetria.py` configura OpenTelemetry com `AwsXRayIdGenerator`, lê `OTEL_SERVICE_NAME`, `OTEL_EXPORTER_OTLP_ENDPOINT` e `ENVIRONMENT` (com degradação graciosa local quando o endpoint não está definido) e instrumenta FastAPI e `requests`. No Kafka (`adaptadores/kafka.py`), `traceparent` é propagado nos **headers da mensagem Kafka** (e aceito também do envelope JSON no consumo como fallback), mantendo o corpo JSON do evento 100% aderente aos schemas com `additionalProperties: false`. O `BarramentoOutbox` (`adaptadores/outbox.py`) preserva o contexto de trace internamente na coluna JSONB do outbox e o remove antes de publicar no Kafka, mantendo a continuidade do Trace ID mesmo com publicação assíncrona.
- **Consequências:** os dois serviços ficam integrados ao CloudWatch Logs Insights, às métricas EMF do ADOT (`PortalB2B/integracao`) e ao Service Map do AWS X-Ray sem acoplar `app/` a SDKs externos e sem quebrar o contrato de eventos dos outros grupos.
- **Evidência na implementação:** `app/http_comum.py` (`configurar_http`), `adaptadores/telemetria.py`, `adaptadores/kafka.py`, `adaptadores/outbox.py`, `servidor.py` e `tests/test_observabilidade.py` nos dois serviços; `test_outbox_propaga_traceparent_sem_sujar_envelope` em `servicos/fornecimentos-service/tests/test_postgres.py`.
- **Status:** Aceita

### ADR-026: Adaptação às tabelas do `public` do grupo de Banco de Dados

- **Contexto:** em 01/12/2026, a Infraestrutura recriou o banco da AWS só com o SQL do repositório `zzMaverick/BDSD`, e as tabelas dos nossos serviços deixaram de existir lá. Em 02/12/2026, o grupo de Banco de Dados decidiu manter o modelo único do `public` e pediu que os serviços se adaptassem a ele; a migração da ADR-024 não seria incluída. Os pedidos que restaram estão em [zzMaverick/BDSD#7](https://github.com/zzMaverick/BDSD/issues/7) e o plano de adaptação na issue #52.
- **Decisão:** mudar só os adaptadores de banco e as validações, sem mudar os campos da API.
  1. Produtos usa `public.produto` e `public.categoria_produto`. As 8 categorias da RN-09 são criadas na subida do serviço se faltarem, com trava (`pg_advisory_xact_lock`) para as duas instâncias não duplicarem.
  2. Peso unitário, autor e datas do produto não existem no modelo e voltam `null` na leitura.
  3. "Com movimentação" passa a ser calculado: o produto tem movimentação se aparece em `fornecimento`, `demanda`, `pedido` ou `processo_negociacao`. Alteração e exclusão são condicionais a isso no próprio comando SQL.
  4. Fornecimentos usa `public.fornecimento`. Quantidades passam a ser inteiras, até 2147483647 (`INT`). A origem vem do endereço principal da empresa em `public.endereco`; sem endereço, a API responde 422 `EMPRESA_SEM_ENDERECO`.
  5. A reserva desconta direto de `quantidade_disponivel`, com atualização condicional (ADR-006). `quantidade_reservada` vem sempre 0 na API e nos eventos.
  6. Idempotência e registro de reservas usam `public.processed_events`, se a tabela existir. Sem ela, o serviço funciona sem deduplicar e o cancelamento não devolve estoque, porque não sabe quanto foi reservado.
  7. Sem tabela de outbox, os eventos vão ao Kafka logo depois do commit (revisão da ADR-010).
- **Pontos que dependem do grupo de Banco de Dados ([zzMaverick/BDSD#7](https://github.com/zzMaverick/BDSD/issues/7)):** `fornecimento.negociacao_id` é `NOT NULL`, e a oferta nasce antes da negociação; até isso mudar, o cadastro de fornecimento responde 503 `CADASTRO_INDISPONIVEL`. A tabela `processed_events` (CT-E04) também não existe ainda.
- **Consequências:** mudam dois contratos com outros grupos (contrato de eventos v2.8): quantidade inteira e `quantidadeReservada` sempre 0. Um `pedido_criado` com quantidade fracionada vai para a `fornecimentos.dlt`. Se o Kafka falhar depois do commit, a API responde 500 com o dado já gravado. A empresa do token precisa existir em `public.empresa`.
- **Verificação:** suíte completa sobre o `01_estrutura.sql` e o `02_carga_perfis.sql` do BDSD (commit `a547975`) em PostgreSQL 17.6, com as permissões do kit: 71 testes no Produtos e 110 no Fornecimentos. Os testes cobrem o banco como está hoje (cadastro de fornecimento 503) e com os dois ajustes pedidos no BDSD#7 (fluxo completo de reserva, deduplicação, cancelamento, baixa e 5 reservas simultâneas sobre 3 unidades). O CI baixa o mesmo SQL do BDSD e roda a suíte antes de cada deploy.
- **Evidência na implementação:** `servicos/produtos-service/adaptadores/postgres.py` e `servicos/fornecimentos-service/adaptadores/postgres.py`; validações em `servicos/fornecimentos-service/app/main.py`; `tests/test_postgres.py` nos dois serviços; `.github/workflows/`. PR #57.
- **Status:** Aceita em 04/12/2026; substitui a ADR-024. Revisada em 07/12/2026 (abaixo).
- **Revisão de 07/12/2026:** o grupo de Banco de Dados respondeu ao BDSD#7 sem mudar o baseline, com as migrações `008_fornecimentos.sql` e `012_produto_detalhe.sql` (BDSD, commit `6532bbb`).
  - A oferta do fornecedor fica em `fornecimentos.oferta` (preço, quantidade, ativo e data de criação), e o `fornecimentoId` da API e dos eventos é o `id` dela. `public.fornecimento` passa a ser a oferta dentro de uma negociação, gravada pelo Mercado e ligada à oferta por `fornecimentos.fornecimento_oferta`. Isso substitui os itens 4 e 5 acima na parte do armazenamento; a reserva continua sendo um desconto condicional, agora em `fornecimentos.oferta.quantidade`.
  - O item 6 passa a usar `fornecimentos.processed_events` (só `event_id`), que sempre existe com a migração 008. Sem ela no banco, as rotas respondem 503 `CADASTRO_INDISPONIVEL`.
  - O item 2 muda para o peso: ele fica em `produtos.produto_detalhe` (o Pedidos e a Logística leem dali). Sem a 012 no banco, o peso volta `null`.
  - O item 3 inclui `fornecimentos.oferta` quando o `svc_produtos` pode lê-la. Hoje a 008 não dá essa leitura; a sugestão está em `docs/banco/03-sugestao-leitura-ofertas.sql`. Enquanto isso, a chave estrangeira da oferta impede a exclusão e a API responde 409.
  - Verificação: suíte completa sobre o baseline e as migrações 001 a 012 do BDSD em PostgreSQL 17.6 (77 testes no Produtos e 114 no Fornecimentos), mais um banco só com o baseline para as respostas sem as migrações. O CI usa o mesmo commit do BDSD.
  - Continua pendente fora do nosso grupo: ninguém grava em `public.empresa`, e a oferta tem chave estrangeira para ela. Resolvido do nosso lado em 08/12/2026: o `fornecimentos-service` consome `empresa_cadastrada` e grava a empresa (seção 13).
  - Atualização de 07/12/2026: o grupo de BD aplicou a sugestão do item 3 como `013_leitura_ofertas_produtos.sql` (BDSD `0c58e32`), e o CI passou a usar esse commit. Quando a empresa tem mais de um endereço principal, a origem da oferta vem do que tem cidade e UF. O Identity anunciou a gravação de `public.empresa` e `public.empresa_perfil` por sincronização (Matheus-Allvz/Identity-Service#40), com as migrações 015 e 016 do BDSD (`ecb46be`, usado no CI), mas cancelou essa decisão em 08/12/2026; a empresa passou a ser gravada pelo nosso consumo de `empresa_cadastrada`.
  - Cidade e UF: o tenant do Identity só guarda coordenadas. Quando a empresa não tem endereço principal com cidade e UF, o cadastro da oferta aceita `origem` e o fornecimentos-service grava esse endereço em `public.endereco`, na mesma transação da oferta (ESP-FRN 2.9).

---

## 13. Limitações conhecidas, riscos e itens não implementados

> Atualizado em 15/12/2026 (`6efcd5a`).

| Item | Motivo | Impacto |
|---|---|---|
| Limpeza da tabela `outbox` (histórico) | A tabela `outbox` existia apenas na proposta local (`01-proposta-ddl`); no RDS (`zzMaverick/BDSD`), os dois serviços publicam diretamente após o commit (ADR-026) | Não se aplica no RDS atual; registrado apenas no histórico da proposta anterior |
| Teste no kit fora do CI | Exige Docker com o kit completo; o CI do GitHub roda as suítes unitárias, de conformidade e de PostgreSQL 17.6 com as migrations do `BDSD` | O teste de fumaça e o de queda do Redpanda precisam ser repetidos à mão (`servicos/integracao-kit/`) quando houver mudança de topologia/infra |
| Kit ainda com defeitos locais (K12 a K15) | Correções dependem da Infraestrutura (issue #12) | Sem o contorno de teste local (`docker-compose.teste-local.yml`), o ambiente local do kit requer ajustes manuais; na AWS o RDS e os 3 brokers Redpanda funcionam normalmente |
| Revogação do token só na expiração (`D-05` no QA) | A validação é local via JWKS (ADR-012) e os serviços não consomem `tenant_bloqueado`, `usuario_bloqueado` nem `sessao_comprometida` | Depois de logout ou bloqueio da empresa, o token segue aceito por até 15 minutos até expirar. Risco aceito/documentado em 18/11/2026 (issue #34) |
| Oferta criada durante a exclusão do produto | Os dois serviços são separados; a exclusão e o fornecimento podem acontecer no mesmo segundo (`Q-14`) | Em uma janela de cerca de 1 segundo, a oferta pode ficar sem produto no catálogo. Caso raro, pois a exclusão só vale para produto sem movimentação |
| Oferta encerrada com reserva | O encerramento zera só o disponível; um pedido cancelado depois devolve a quantidade | A oferta volta a aparecer na vitrine com a quantidade devolvida; o fornecedor pode encerrar de novo (`Q-17` da ESP-FRN-001) |
| Empresa gravada pelo consumo de `empresa_cadastrada` (issue `#72`) | O Identity deixou de gravar em `public.empresa` (`Identity-Service#40`, `BDSD#27`), e o `fornecimentos-service` grava a empresa ao consumir `empresa_cadastrada` | Empresas criadas antes da retenção de 7 dias do tópico dependem da carga `016` do BDSD. O tópico `empresa_atualizada` (`EV-06`) ainda não é consumido: suspensão e troca de dados não atualizam `public.empresa` |
| Falha ao publicar depois do commit no banco | O consumidor grava e registra o evento numa transação e publica depois (sem tabela `outbox`, ADR-026) | Na API HTTP devolve `500` com o registro já persistido; no consumidor Kafka registra o erro no log e segue ativo sem derrubar o serviço |
| Unicidade estendida por categoria+nome em Python | O `produtos-service` impede duplicidade por `(categoria, nome)` normalizado em Python e trata `UniqueViolation` da migration `026` do BDSD (`uq_produto_nome_normalizado`, por categoria, nome e unidade) | Em dois `POST` no mesmo milissegundo com unidades diferentes na mesma categoria, o banco não trava se não houver índice único sem `unidade`; em unidades iguais o banco trava e a API devolve `409 PRODUTO_DUPLICADO` |

---

## 14. Divergências entre o planejado e o implementado

> Atualizado em 11/11/2026.

| Requisito ou ADR | Planejado | Implementado | Justificativa |
|---|---|---|---|
| ADR-021 | Partir do boilerplate e da biblioteca comum do kit, com correções | Código escrito pelo grupo, seguindo as convenções do kit (envelope, RFC 7807, endpoints técnicos, prefixo `/api/v1`) sem reaproveitar o código dele | Os pontos K3 a K10 da seção 3.4 afetavam quase todos os módulos comuns (publicação, consumo, idempotência, autenticação, erros). Corrigir cada um custaria mais que escrever com testes desde o início |
| RNF-10, ADR-019 | Três novas tentativas com espera de 1, 2 e 4 segundos antes da DLT | O handler envia à DLT na primeira falha (`failedAtAttempt` 1) | Decisão Q-12 da ESP-FRN-001: as novas tentativas ficam com o adaptador de consumo, ainda não implementadas |
| RD-02 | Campo de descrição do produto | Não implementado | Proposta do grupo não confirmada; fora da ESP-PRD-001 |
| ADR-010 | Evento gravado no outbox na mesma transação da alteração | Evento gravado no outbox logo depois do commit, pelo adaptador | As ESPs mandam publicar depois da transação (ESP-FRN-001, §5.1). Mudar isso exigiria nova versão das ESPs, combinada com o Grupo de Teste. Risco que sobra: o evento se perde se o processo cair entre o commit e a gravação no outbox |

---

## 15. Referências

- Documento de Requisitos do grupo: [documento-de-requisitos.md](documento-de-requisitos.md)
- Diagrama "Arquitetura do Portal B2B Distribuído", elaborado pelo professor
- Kit de integração do grupo de Infraestrutura: https://github.com/Printf-PedroCardoso/portal-b2b-kit-infra (acompanhado até commit `0faafb9`; guia de observabilidade `docs/GUIA-OBSERVABILIDADE-GRUPOS.md`)
- Repositório do grupo de Banco de Dados (DR-BD-002): https://github.com/zzMaverick/BDSD (acompanhado até commit `6a12674`, migrations 001 a 026)
- Repositório do grupo de Logística e Transporte (ESP-LOG-001 v1.16): https://github.com/ArrozbR/portal-b2b-logistica-transporte (commit `326d31e`)
- Repositório do grupo de UX/UI (Portal B2B): https://github.com/HugoParzival007/portal-b2b-UI-UX (commit `7b9b349`)
- Repositório do grupo de Autenticação (Identity-Service): https://github.com/Matheus-Allvz/Identity-Service (commit `26f2fe5`)
- Repositório do grupo de Mercado, Negociação/Leilão e Pedidos (ESP-PED-001 v2.1): https://github.com/brunnoalexcson/portal-b2b-mercado-negociacao-pedidos (commit `8091833`)
- NYGARD, Michael. Documenting Architecture Decisions, 2011: https://cognitect.com/blog/2011/11/15/documenting-architecture-decisions
- Apache Kafka, documentação oficial: https://kafka.apache.org/documentation/
- KIP-679, Producer will enable the strongest delivery guarantee by default: https://cwiki.apache.org/confluence/display/KAFKA/KIP-679%3A+Producer+will+enable+the+strongest+delivery+guarantee+by+default
- Apache Kafka, notas de atualização: https://kafka.apache.org/31/getting-started/upgrade/
- KLEPPMANN, Martin. Should you put several event types in the same Kafka topic?, 2018: https://martin.kleppmann.com/2018/01/18/event-types-in-kafka-topic.html
- RICHARDSON, Chris. Pattern: Database per service: https://microservices.io/patterns/data/database-per-service.html
- RICHARDSON, Chris. Pattern: Saga: https://microservices.io/patterns/data/saga.html
- RICHARDSON, Chris. Pattern: Transactional outbox: https://microservices.io/patterns/data/transactional-outbox.html
- GARCIA-MOLINA, Hector; SALEM, Kenneth. Sagas. ACM SIGMOD, 1987.
- PostgreSQL 16, Transaction Isolation: https://www.postgresql.org/docs/16/transaction-iso.html
- PostgreSQL 16, GRANT: https://www.postgresql.org/docs/16/sql-grant.html
- PostgreSQL 16, ALTER DEFAULT PRIVILEGES: https://www.postgresql.org/docs/16/sql-alterdefaultprivileges.html
- RFC 7807, Problem Details for HTTP APIs: https://datatracker.ietf.org/doc/html/rfc7807
- RFC 7519, JSON Web Token: https://datatracker.ietf.org/doc/html/rfc7519
- RFC 7662, OAuth 2.0 Token Introspection: https://datatracker.ietf.org/doc/html/rfc7662

---

## Histórico de revisões

| Versão | Data | Descrição |
|---|---|---|
| 0.1 | 09/10/2026 | Esboço inicial com estrutura, diagramas e registro de 19 decisões (aceitas, propostas e pendentes) |
| 0.5 | 10/11/2026 | Implementação dos dois serviços: evidências dos ADRs, seções 2.2, 3.2, 5, 6, 7, 8, 10, 11, 13 e 14 preenchidas. ADR-016 aceita; ADR-021 substituída |
| 0.6 | 10/11/2026 | Resposta do grupo de Logística/Transporte: novo ADR-023 (origem em cidade e UF, peso unitário). Passo 8 da seção 2 e modelo de domínio atualizados. Moeda do preço (BRL) registrada na seção 5 |
| 0.7 | 11/11/2026 | Outbox implementado no adaptador: ADR-010 aceito com ressalva. Serviços executados no kit com Docker (seções 10 e 11), novos pontos K12 a K14 na seção 3.4. Seções 9, 13 e 14 atualizadas |
| 0.8 | 12/11/2026 | ADR-012 revisado: `iss` e `aud` conferidos, 403 para token sem contexto, 503 para serviço de chaves indisponível, limite de busca do JWKS. Seção 7 atualizada |
| 0.9 | 12/11/2026 | Respostas do professor: ADR-004 aceito (estoque por fornecimento); momento da reserva definido no ADR-005 e no passo 7 |
| 0.10 | 16/11/2026 | Respostas do professor em aula: ADR-013, ADR-014 e ADR-022 aceitos (alteração e exclusão de produto só sem movimentação, alteração e encerramento de oferta). Seções 5, 6 e 13 atualizadas. Versão 2.0 executada no kit (seção 10) e novo ponto K15 na seção 3.4 |
| 0.11 | 18/11/2026 | ADR-012 revisado após a análise do serviço de Autenticação: token de visão de grupo econômico aceito só nas consultas, risco da revogação aceito, expiração sem folga mantida. Grupo econômico (`grupoId`) no `fornecimento_criado` (issue #35). Seção 13 atualizada |
| 0.12 | 19/11/2026 | Resposta do grupo de Pedidos (issue #1): ADR-005 aceito; contrato de `pedido_criado` e `pedido_atualizado` confirmado na seção 6; aviso de pedido acima do disponível definido na seção 9 |
| 0.13 | 24/11/2026 | Kit no commit `90085b3`: rota do JWKS no gateway (K13, seção 3.4) e tópicos `tenant_bloqueado` e `usuario_bloqueado` criados (seção 13) |
| 0.14 | 26/11/2026 | Respostas do professor (F19 do Documento de Requisitos): perfis por rota na seção 6 e na verificação do token; qualquer empresa altera ou exclui produto sem movimentação; o `TENANT_ADMIN` age pela própria empresa; oferta com preço zero fora da vitrine dos compradores |
| 0.15 | 30/11/2026 | Novos ADR-024 (convivência validada com o DR-BD-002 do grupo de Banco de Dados e risco operacional no RDS) e ADR-025 (observabilidade AWS: logs JSON por requisição, `/metrics` Prometheus com histograma por rota e OpenTelemetry/X-Ray com `traceparent` no Kafka e outbox). Seções 3.3, 10, 13 e 15 atualizadas |
| 0.16 | 01/12/2026 | ADR-024 revisada com a decisão do professor sobre o banco da AWS e a migração `02-migracao-produtos-fornecimentos.sql` |
| 0.17 | 01/12/2026 | ADR-024: revisão com o RDS zerado, o pipeline de migrações do BDSD e a versão 1.1 da migração |
| 0.18 | 04/12/2026 | Nova ADR-026 (adaptação às tabelas do `public` do grupo de Banco de Dados), que substitui a ADR-024. Notas nas seções 8 e 9 |
| 0.19 | 07/12/2026 | ADR-026 revisada: oferta em `fornecimentos.oferta`, eventos processados em `fornecimentos.processed_events` e peso em `produtos.produto_detalhe` (migrações 008 e 012 do BDSD) |
| 0.20 | 07/12/2026 | ADR-026: migração 013 do BDSD aplicada (leitura das ofertas pelo `svc_produtos`), CI no BDSD `0c58e32` e escolha do endereço principal com cidade e UF |
| 0.21 | 07/12/2026 | ADR-026: `origem` opcional no cadastro da oferta, gravada como endereço principal da empresa quando ela não tem cidade e UF |
| 0.22 | 08/12/2026 | Seção 11 com os resultados de 07/12/2026 sobre o banco do grupo de BD |
| 0.23 | 09/12/2026 | Seção 13: consumo de `empresa_cadastrada` grava a empresa em `public.empresa` (contorno e limitações) e o consumidor Kafka não para mais quando uma publicação falha |
| 0.24 | 15/12/2026 | Alinhamento final: compatibilidade com RLS (`021`, PR #73), matriz de rastreabilidade (`docs/matriz/`, PR #76), trava `(categoria, nome)` com `409 PRODUTO_DUPLICADO` alinhada à `026` do BDSD, tratamento amigável de erros em `app/erros.py`, workflows no BDSD `6a12674` e referências atualizadas dos repositórios parceiros |
| 0.25 | 16/12/2026 | Reprodução simulada com Docker Compose (`simulacao/`, seção 10) e matriz de rastreabilidade gerada de novo com a spec de Produtos v2.9 (126 linhas aprovadas) |
| 0.4 | 10/11/2026 | ADR-012 passa a RS256 com JWKS, conforme o grupo de Autenticação (issues #2 e #13). Seção 7 atualizada |
| 0.3 | 26/10/2026 | Ligação com o Contrato de Eventos e com a proposta de DDL testada. Verificação do ADR-006 por teste de concorrência |
| 0.2 | 26/10/2026 | Incorporação do kit de infraestrutura: stack, portas, schemas, tópicos, chaves, envelope, padrão de API e segurança. Nova seção 3.4 com a análise do kit (11 pontos, um verificado por teste). ADR-002, 003, 007, 008, 009, 011, 012, 015, 017 e 019 passam a Aceita. Novos ADR-020, 021 e 022 |
