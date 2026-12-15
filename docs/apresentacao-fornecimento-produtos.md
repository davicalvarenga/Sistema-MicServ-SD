# Produtos e Fornecimentos — Portal B2B Distribuído

**Disciplina:** Sistemas Distribuídos — Prof. Dr. André Luiz Barreto Esperidião  
**Grupo:** Daniel Carvalho Coutinho, Davi Coelho de Alvarenga, Gabriel Vicentte dos Santos Ferreira, Rafael de Castro Noleto  
**Data:** 15/12/2026 (base `6efcd5a`)

---

## 1. O que o grupo entrega no Portal B2B

Nosso grupo implementou dois microsserviços independentes em Python 3.12 com FastAPI, PostgreSQL 17.6 (RDS) e mensageria no Redpanda (compatível com Apache Kafka, 3 brokers):

| Serviço | Porta | Responsabilidade | Principais tabelas (BDSD) |
|---|---:|---|---|
| `produtos-service` | 8102 | Cadastro (único por categoria e nome), listagem, consulta, alteração e exclusão de produtos | `public.produto`, `public.categoria_produto`, `produtos.produto_detalhe` |
| `fornecimentos-service` | 8103 | Cadastro, listagem e atualização de ofertas (preço, quantidade inteira e origem) e reserva/baixa de estoque a partir dos pedidos | `fornecimentos.oferta`, `fornecimentos.processed_events`, `public.empresa`, `public.empresa_perfil`, `public.endereco` |

### Fluxo ponta a ponta com os outros módulos

1. **Catálogo (`POST /api/v1/produtos`):** comprador ou fornecedor cadastra o produto; o `produtos-service` publica `produto_cadastrado` para Fornecimentos, Demanda, Mercado e Pedidos.
2. **Oferta (`POST /api/v1/fornecimentos`):** o fornecedor publica uma oferta sobre um produto existente; o `fornecimentos-service` publica `fornecimento_criado` (consumido pelo Mercado e pelo `produtos-service`, que passa a bloquear edição e exclusão daquele produto).
3. **Estoque reativo por evento:** ao abrir um pedido (`pedido_criado`), o `fornecimentos-service` desconta o saldo da oferta e publica `estoque_atualizado` (ou `reserva_estoque_recusada`, se faltar saldo). Em `CANCELADO` devolve a quantidade; em `VENDA_CONCLUIDA` consolida a baixa.

---

## 2. Arquitetura e separação de camadas

```text
Portal UX/UI (/produtos, /fornecimentos)
   │  HTTPS
   ▼
Gateway Nginx (:8080)  [AWS: https://portal-b2b.printf-pedro.com.br]
   ├──► /api/v1/produtos      ──► produtos-service (:8102)      ──► RDS PostgreSQL 17.6 (portal_b2b)
   └──► /api/v1/fornecimentos ──► fornecimentos-service (:8103) ──► RDS PostgreSQL 17.6 (portal_b2b)

Redpanda / Kafka (3 brokers):
  • produtos-service publica:      produto_cadastrado, produto_atualizado, produto_excluido, produtos.dlt
  • produtos-service consome:      fornecimento_criado
  • fornecimentos-service publica: fornecimento_criado, fornecimento_atualizado, estoque_atualizado,
                                   reserva_estoque_recusada, fornecimentos.dlt
  • fornecimentos-service consome: produto_*, empresa_cadastrada, pedido_criado, pedido_atualizado
```

Nos dois serviços adotamos separação por portas e adaptadores: `app/main.py` concentra regras de negócio, rotas REST e handlers de eventos falando apenas com interfaces (`EventBus`, `Clock`, repositórios e provedor de chaves), `app/erros.py` centraliza o catálogo RFC 7807 com mensagens amigáveis, e `adaptadores/` isola PostgreSQL (`postgres.py`), Kafka (`kafka.py`), JWKS (`chaves_jwks.py`) e telemetria (`telemetria.py`), conectados pelo `servidor.py`.

Na prática, essa divisão permitiu testar todas as regras em memória e absorver todas as mudanças do banco compartilhado da turma mexendo basicamente em `adaptadores/postgres.py`, sem quebrar os contratos HTTP.

---

## 3. Decisões técnicas e justificativas

### 3.1 Convenções do kit sem reaproveitar o código comum (`ADR-021`)
Ao analisar o kit de infraestrutura da turma (itens K1 a K15 do Relatório Técnico), encontramos problemas estruturais no boilerplate comum: idempotência e fila de fallback em memória (perdia estado ao reiniciar e entre `app1` e `app2`), `GRANT` rodando antes de `CREATE TABLE`, falta de cliente Kafka no `requirements.txt`, `require_roles` retornando `500` e erros `422` fora do padrão RFC 7807.

Mantivemos todas as convenções do kit (prefixo `/api/v1`, RFC 7807, envelope de eventos, `/health/ready` e `/metrics`), mas implementamos uma base própria com `psycopg2` e `confluent-kafka`.

### 3.2 Comunicação assíncrona e regra de movimentação com RLS (`ADR-002`, `ADR-011`, `ADR-014`, PR #73)
Não existe chamada REST síncrona entre microsserviços nos fluxos de negócio:
- O `fornecimentos-service` consome `produto_cadastrado`, `produto_atualizado` e `produto_excluido` para validar produtos localmente sem depender do `produtos-service` no momento da oferta.
- O `produtos-service` impede alterar ou excluir produto já movimentado (`409 PRODUTO_COM_MOVIMENTACAO`). Quando o grupo de Banco ativou a RLS na `migration 021` (10/12), retirando leitura direta de `svc_produtos` em pedido, demanda e negociação, ajustamos o serviço no PR `#73` para consultar `public.produto_tem_movimentacao(uuid)` em conjunto com `fornecimentos.oferta`.

### 3.3 Unicidade por `(categoria, nome)` e tratamento de erros (`6efcd5a`, `BDSD 026`)
- No `POST` e no `PUT` de produtos, o `produtos-service` valida se já existe produto ativo com o mesmo nome normalizado (caixa baixa e espaços colapsados) na mesma categoria, respondendo `409 PRODUTO_DUPLICADO` (permitindo o mesmo nome em categorias diferentes).
- Em `adaptadores/postgres.py`, exceções do PostgreSQL (`UniqueViolation`, `StringDataRightTruncation`, `NumericValueOutOfRange`, `CheckViolation`, `UndefinedTable`/`InsufficientPrivilege` e `OperationalError`/`InterfaceError`) são traduzidas para códigos `409`, `422` ou `503` com mensagens amigáveis definidas em `app/erros.py`, evitando erros `500` genéricos.

### 3.4 Estoque por oferta, Saga coreografada e reserva atômica (`ADR-004`, `ADR-005`, `ADR-006`, `ADR-022`)
- **Estoque por oferta:** como vários fornecedores oferecem o mesmo produto com preços e origens diferentes, o saldo fica por oferta (`fornecimentoId`).
- **Saga coreografada:** sem saldo suficiente no `pedido_criado`, o serviço publica `reserva_estoque_recusada` para Pedidos cancelar o pedido. Se o cancelamento chegar antes do `pedido_criado`, a chave `res:<pedido>:C:<qtd>` em `fornecimentos.processed_events` impede que a reserva atrasada seja aplicada depois.
- **Concorrência sem lock prévio:** em vez de `SELECT ... FOR UPDATE` ou controle otimista com retentativa manual, a reserva executa um único `UPDATE ... WHERE id = %s AND quantidade >= %s`. No isolamento `Read Committed` do PostgreSQL, requisições simultâneas aguardam a confirmação da anterior e reavaliam o saldo já descontado, impedindo estoque negativo.
- **Baixa apenas por evento:** não há endpoint REST de baixa manual; o fornecedor repõe saldo, muda preço ou encerra a oferta via `PATCH /api/v1/fornecimentos/{id}`. Oferta encerrada ou com preço `0` some da vitrine para compradores, mas continua visível para o dono.

### 3.5 Garantias no Kafka e idempotência (`ADR-007`, `ADR-008`, `ADR-009`, `ADR-019`)
- **Produtor:** `acks=all`, `enable.idempotence=True` e chave igual ao `aggregateId` (`produtoId`, `fornecimentoId`, `pedidoId`), mantendo ordem por entidade dentro da partição.
- **Consumidor:** `enable.auto.commit=False` e gravação do `eventId` em `fornecimentos.processed_events` na mesma transação SQL da atualização de estoque, descartando entregas duplicadas.
- **Falhas:** mensagens inválidas ou com erro de regra vão para `produtos.dlt` ou `fornecimentos.dlt` sem travar a partição; falhas fora da transação são registradas em log sem derrubar o consumidor.

### 3.6 Segurança com JWT RS256 e JWKS (`ADR-012`, `ADR-018`)
Substituímos o `HS256` do kit por `RS256` validado localmente contra o JWKS (`/.well-known/jwks.json`) do Identity-Service, evitando que outro serviço possa assinar tokens válidos. Fixamos `algorithms=["RS256"]`, conferimos `iss`, `aud` e `exp` sem folga de relógio, recusamos token pré-contexto (`403 CONTEXTO_NAO_SELECIONADO`), restringimos `MACRO_GROUP` apenas à leitura e não incluímos tokens nos eventos do Kafka.

### 3.7 Adaptação ao banco único e eventos de empresa (`ADR-026`)
Passamos a operar sobre o banco consolidado do `zzMaverick/BDSD` (`008`, `012`, `013`, `021`, `024` e `026`). Como o Identity deixou de gravar diretamente em `public.empresa` (`Identity-Service#40`, `BDSD#27`), o `fornecimentos-service` consome `empresa_cadastrada` para gravar empresa e perfis em `public.empresa` e `public.empresa_perfil`, e aceita `origem` na primeira oferta caso a empresa ainda não possua endereço principal com cidade e UF.

### 3.8 Observabilidade (`ADR-025`)
Os serviços emitem logs JSON por requisição com `correlationId` (`X-Correlation-Id`), expõem `/metrics` no formato Prometheus usando o template da rota e propagam `traceparent` (OpenTelemetry) nos cabeçalhos do Kafka para o AWS X-Ray sem alterar o payload validado pelos JSON Schemas.

---

## 4. Limitações conhecidas e divergências registradas

- **Publicação direta pós-commit (sem `outbox`):** como o banco compartilhado não traz tabela `outbox` para os nossos serviços, o evento vai ao Kafka logo após o `commit`. Se o broker falhar nesse intervalo, a API devolve `500` com o registro gravado e o consumidor loga o erro sem travar.
- **Envio à DLT na primeira falha:** as 3 retentativas com espera (`1s`, `2s`, `4s`) antes da DLT ainda não foram implementadas no adaptador de consumo.
- **Revogação após logout (`D-05` no QA, `ADR-012`):** como a validação é local via JWKS (sem consulta por requisição ao Redis do Identity), um token continua aceito após logout até expirar (máximo de 15 minutos). A evolução prevista para bloqueios críticos é consumir `tenant_bloqueado`, `usuario_bloqueado` e `sessao_comprometida`.
- **Atualização de empresa (`issue #72`):** o consumo atual trata apenas a criação via `empresa_cadastrada` (`ON CONFLICT DO NOTHING`); o tópico `empresa_atualizada` ainda não é consumido.

---

## 5. Validação e evidências (14–15/12/2026)

Os logs de `14/12` e a matriz ligando os critérios de aceitação (`ESP-PRD-001` e `ESP-FRN-001`) aos testes estão versionados em `docs/matriz/`.

| Verificação | Escopo | Resultado |
|---|---|---|
| Suítes automatizadas com SQL do BDSD (PostgreSQL 17.6, CI `6efcd5a`, 14/12) | Regras de domínio, unicidade de produto, contratos REST, segurança JWT, observabilidade e concorrência no banco | **Aprovados** no GitHub Actions (`Testes dos serviços` + deploy `app1`/`app2` na AWS; logs detalhados de 78/78 e 130/130 gravados em `docs/matriz/evidencias/` no `398ecf3`) |
| Teste ponta a ponta local com Docker | 2 instâncias de cada serviço, PostgreSQL, Redpanda e JWKS | **26/26** verificações aprovadas |
| Teste ponta a ponta na AWS (`teste_e2e_aws.py`, `398ecf3`, 14/12) | Fluxo real em `https://portal-b2b.printf-pedro.com.br` com `SUPPLIER`, `BUYER` e `CARRIER` | **18/18** (vendedor/comprador) e **20/20** (com transportador) |
| Integração com Mercado (`F-27`, 14/12) | Produtos recadastrados na API e consultados em `GET /api/v1/mercado/produtos/{id}/balanco` | **6/6** retornando `200` |
| Bateria independente de QA na AWS (`f11dc5d`, `ESP-PRD v2.8` / `ESP-FRN v2.11`) | Personas vendedor, comprador, transportador e `TENANT_ADMIN`, concorrência, segurança e RFC 7807 | **27/28** geral (**13/13** Produtos, **9/9** Fornecimentos, **20/20** E2E, **18/20** segurança; ponto em aberto: `D-05`) |
| Integração ao vivo com UI/UX e Logística (`15/12`, `7b9b349` / `326d31e`) | Portal integrado com Produtos, Fornecimentos, Demandas abertas e troca de escopo sem erro no Mercado; Logística com `?produto_id=` em `/entregas` (`issue #9`) | Em produção na AWS (`UI-UX` e `Logística` integrados) |
