# Status Report 03

**Grupo:** Fornecimento e Produtos
**Integrantes:** Daniel Carvalho Coutinho, Davi Coelho de Alvarenga, Gabriel Vicentte dos Santos Ferreira, Rafael de Castro Noleto
**Responsável por este relatório:** Davi Coelho de Alvarenga
**Situação em:** 07/12/2026
**Repositório:** [`davicalvarenga/Sistema-MicServ-SD`](https://github.com/davicalvarenga/Sistema-MicServ-SD)

---

## 1. Resumo

| Item | Situação |
|---|---|
| Escopo do grupo | `produtos-service` (catálogo de produtos) e `fornecimentos-service` (ofertas e estoque) |
| Situação geral | Os dois serviços foram adaptados ao banco do grupo de Banco de Dados e estão na AWS, rodando sobre as migrations 001 a 016 do BDSD. O que dependia do banco foi resolvido: a oferta fica em `fornecimentos.oferta` (migration 008), os eventos processados em `fornecimentos.processed_events` e o `svc_produtos` lê as ofertas (migration 013) |
| Bloqueio principal | `public.empresa`. A oferta tem chave estrangeira para essa tabela, e ninguém grava nela de forma contínua. A migration 016 do BDSD fez uma cópia única das empresas do Identity, quando ele ainda não tinha nenhuma, e a sincronização que o BDSD descreve (Identity-Service#40) ainda não existe no código do Identity. Na AWS, toda oferta recebe 422 `EMPRESA_NAO_CADASTRADA` até isso mudar (seção 5) |

---

## 2. Entregas

| Entrega | Versão | Onde está |
|---|---|---|
| Documento de Requisitos | 0.19 | [`docs/documento-de-requisitos.md`](../documento-de-requisitos.md) |
| Relatório Técnico (arquitetura e decisões) | 0.21 | [`docs/relatorio-tecnico.md`](../relatorio-tecnico.md) |
| Contrato de eventos, com JSON Schema e exemplo de cada evento | 2.9 | [`docs/contrato-eventos.md`](../contrato-eventos.md) e [`docs/contratos/`](../contratos/) |
| Especificação do `produtos-service` | 2.7 | [`docs/especificacoes/ESP-PRD-001_Produtos.md`](../especificacoes/ESP-PRD-001_Produtos.md) |
| Especificação do `fornecimentos-service` | 2.10 | [`docs/especificacoes/ESP-FRN-001_Fornecimentos.md`](../especificacoes/ESP-FRN-001_Fornecimentos.md) |
| Scripts entregues ao grupo de Banco de Dados | | [`docs/banco/`](../banco/README.md) |
| `produtos-service` e `fornecimentos-service` | 2.1 | [`servicos/`](../../servicos/) |
| Teste de ponta a ponta (duas instâncias de cada serviço, PostgreSQL e Redpanda) | 07/12 | [`servicos/integracao-kit/`](../../servicos/integracao-kit/README.md) |

---

## 3. O que foi feito desde o Status Report 02 (03/12)

Todos os PRs do período (#56 a #66) foram abertos por Davi.

1. **Kafka com TLS e SASL (#56).** O Kafka da AWS passou a exigir TLS e SASL. Os serviços leem `KAFKA_SECURITY_PROTOCOL`, `KAFKA_SASL_*` e `KAFKA_SSL_CAFILE`, como o resto do kit.
2. **Adaptação ao banco do grupo de Banco de Dados (#57 e #58).**
   - Quantidades inteiras, reserva direto na quantidade disponível (`quantidade_reservada` sempre 0) e produto "com movimentação" calculado pelas referências nas outras tabelas.
   - Sem outbox, porque o banco não tem a tabela: os eventos vão ao Kafka depois do commit. Contrato de eventos 2.8.
   - FastAPI 0.140.13 com Starlette 1.10.0: o Trivy não acha mais vulnerabilidade alta ou crítica nas duas imagens. O deploy confere a prontidão (banco e Kafka) depois de atualizar a `app1`.
3. **Resposta do grupo de Banco de Dados ([zzMaverick/BDSD#7](https://github.com/zzMaverick/BDSD/issues/7), fechada em 07/12).**
   - Migration 008: a oferta do fornecedor fica em `fornecimentos.oferta` e os eventos processados em `fornecimentos.processed_events` (CT-E04). Os serviços passaram a usá-las (#61).
   - Migration 013: leitura das ofertas pelo `svc_produtos`, a partir da nossa sugestão em `docs/banco/03` (#64).
   - Migration 016: carga provisória das empresas do Identity em `public.empresa`, a partir da nossa sugestão em `docs/banco/04` (#62).
4. **Autenticação (#59).** O JWKS passou a ter várias fontes (o compose da AWS, o gateway e o servidor do Identity), com `/health/live` separado da prontidão.
5. **Origem da oferta (#64 e #65).**
   - O Identity decidiu (Identity-Service#40) copiar as empresas para `public.empresa` a cada 30 segundos, mas cidade e UF ficam fora do escopo dele.
   - Por isso a oferta voltou a aceitar `origem` no corpo: quando a empresa ainda não tem endereço com cidade e UF, ela vira o endereço principal da empresa, na mesma transação da oferta (ESP-FRN 2.9). Dois cadastros simultâneos criam um endereço só.
   - CI fixado no BDSD `ecb46be` (baseline e migrations 001 a 016).
6. **Correção e teste de ponta a ponta (#66, aberto).** Empresa fora de `public.empresa` passou a receber `EMPRESA_NAO_CADASTRADA` também sem `origem` (ESP-FRN 2.10). O teste de fumaça foi reescrito para o modelo atual.

---

## 4. Testes em 07/12

| Teste | Resultado |
|---|---|
| Suíte do `produtos-service` sobre o BDSD `ecb46be` | 77 de 77 |
| Suíte do `fornecimentos-service` sobre o BDSD `ecb46be` | 128 de 128 |
| Ponta a ponta: PostgreSQL 17.6 com o BDSD `ecb46be`, Redpanda v24.1.8, duas instâncias de cada serviço e token RS256 por JWKS | 26 de 26, em duas rodadas seguidas |
| AWS sem login: `/health` e JWKS | 200 |
| AWS: rotas dos dois serviços sem token | 401 `TOKEN_AUSENTE`, no nosso formato |
| AWS: token assinado por uma chave que não é a do Identity | 401 `TOKEN_INVALIDO` |

O teste de ponta a ponta cobre:
- os erros do cadastro de oferta;
- a origem gravada em `public.endereco`;
- a reserva e a liberação por `pedido_criado` e `pedido_atualizado`, sem reservar duas vezes o mesmo pedido;
- a recusa de pedido acima do saldo;
- a reposição;
- os eventos no Redpanda;
- o bloqueio de alteração e exclusão de produto com oferta.

O teste na AWS com usuário real ainda não foi possível (seções 5.2 e 7).

---

## 5. Problemas com o banco de dados

### 5.1 Linha do tempo e efeito para nós

| Data | O que aconteceu | Efeito |
|---|---|---|
| 01/12 | A Infraestrutura recriou o banco da AWS só com o modelo do grupo de BD | As tabelas dos nossos serviços foram apagadas |
| 02/12 | O grupo de BD manteve o modelo do `public` e não incluiu a nossa migração | Adaptamos os dois serviços ao `public` (#57) |
| 03/12 | Pedimos ao grupo de BD a oferta sem negociação e a `processed_events` ([BDSD#7](https://github.com/zzMaverick/BDSD/issues/7)) | O cadastro de oferta respondia 503 na AWS |
| 07/12 | Migrations 008, 013, 015 e 016 no RDS; BDSD#7 fechada | O cadastro voltou a funcionar, mas só para empresas que estejam em `public.empresa` |

De 01/12 a 07/12, nenhuma oferta pôde ser cadastrada na AWS.

### 5.2 Erros e lacunas na documentação do BDSD

Conferido no commit `ecb46be` do [zzMaverick/BDSD](https://github.com/zzMaverick/BDSD) e no `308ffa8` do Identity-Service, em 07/12:

| # | Onde | O que diz | O problema |
|---|---|---|---|
| 1 | Migrations 015 e 016 (cabeçalhos) | A sincronização do Identity copia as empresas para `public.empresa` e cobre as cadastradas depois da carga | Essa sincronização não existe no código do Identity: nenhum arquivo do `308ffa8` grava em `public.empresa`. A 016 é carga única e não copiou nada, porque o Identity da AWS não tinha empresas. Empresas criadas agora não chegam a `public.empresa` |
| 2 | `README.md`, seção "Schema usuarios" | "O `usuarios-service` não usa `public.empresa` nem `public.perfil`" | A migration 015 dá ao Identity escrita em `public.empresa` e `public.empresa_perfil` e leitura em `public.perfil`, justamente para ele usá-las. A frase ficou desatualizada |
| 3 | `README.md`, tabela "Arquivos" e seções | Descreve os arquivos 00 a 06 e as migrations 001 a 004 e 007 | Não lista a pasta `migrations/` nem explica as migrations 005, 006 e 008 a 016. As que nos afetam (008, 012, 013 e 016) só estão documentadas nos comentários dos próprios arquivos |
| 4 | `README.md`, primeiro parágrafo | 13 tabelas, 25 FKs e 19 índices | Os números valem só para o baseline (`01_estrutura.sql`). Com as migrations, o banco do RDS tem também os schemas `usuarios`, `demanda`, `fornecimentos`, `produtos` e outros |

O item 1 é o que nos impede de cadastrar ofertas na AWS. Os itens 2 a 4 confundem quem lê o README para saber o que existe no banco.

### 5.3 Correções do que nós informamos ao grupo de BD

Na [BDSD#7](https://github.com/zzMaverick/BDSD/issues/7), na [BDSD#2](https://github.com/zzMaverick/BDSD/issues/2) e nos scripts de `docs/banco/`, alguns pontos estavam errados ou deixaram de valer:

| # | O que informamos | O que estava errado | Como ficou |
|---|---|---|---|
| 1 | BDSD#7: pedimos que `public.fornecimento.negociacao_id` aceitasse nulo, porque o fornecedor publica a oferta antes da negociação | Lemos `public.fornecimento` como a oferta publicada pelo fornecedor. No modelo do grupo de BD, cada linha dessa tabela é uma oferta dentro de uma negociação. O pedido partiu de uma leitura errada do modelo | O grupo de BD manteve o `NOT NULL` e criou `fornecimentos.oferta` (migration 008) para a oferta publicada antes da negociação |
| 2 | BDSD#7: "uma única tabela `processed_events` no `public`, com uma coluna para o serviço, atende os 9 grupos". A pergunta 2 do Status Report 02 repetiu a ideia | O CT-E04 pede a tabela por serviço. Uma tabela única no `public` misturaria os registros dos grupos | A tabela ficou no schema `fornecimentos` (migration 008), só para o nosso serviço |
| 3 | BDSD#7: "produto movimentado" pelas referências em `fornecimento`, `pedido`, `demanda` e `processo_negociacao` | Ficou incompleto depois da 008: a oferta passou a ficar em `fornecimentos.oferta`, que o `svc_produtos` não podia ler | Pedimos a leitura (`docs/banco/03`), aplicada como migration 013 |
| 4 | BDSD#7: a origem da oferta viria do endereço principal da empresa | Ninguém grava cidade e UF em `public.endereco`. O Identity confirmou que isso está fora do escopo dele (Identity-Service#40) | A oferta aceita `origem` no corpo, que vira o endereço da empresa (ESP-FRN 2.9) |
| 5 | `docs/banco/04`: a cópia das empresas do Identity "destrava os testes na AWS" | O Identity da AWS não tinha nenhuma empresa. A cópia, aplicada como migration 016, não copiou nada | Falta o Identity cadastrar empresas na AWS e implementar a cópia contínua (seções 5.2 e 7) |
| 6 | BDSD#2: teste da nossa DDL em PostgreSQL 16.2 | O banco da AWS é PostgreSQL 17.6 | Os testes seguintes (BDSD#7 e os scripts de `docs/banco/`) foram feitos em 17.6. A BDSD#2 foi fechada em 03/12, quando a proposta de schemas próprios deixou de valer |

Continuam corretos:
- o aviso de que `fornecedor_id` tem chave estrangeira para `public.empresa`, enquanto o Identity grava as empresas na tabela dele (`tenant`);
- o pedido de `processed_events` (CT-E04).

---

## 6. Próximos passos

| # | Ação | Responsável |
|---|---|---|
| 1 | Comentar na BDSD#7 a correção da seção 5.3 e apontar os itens da seção 5.2 | Davi |
| 2 | Testar na AWS com usuário real (script `teste-e2e-aws.ps1`, já com o Rafael) assim que o Identity tiver empresas e usuários lá | Grupo e grupo de Autenticação |
| 3 | Pedir ao UX/UI que a tela de oferta aceite só quantidade inteira e cidade de até 100 caracteres (#22) | Grupo |
| 4 | Lembrar a Infraestrutura do K15: o `init_topics.sh` ainda imprime sucesso quando a criação de um tópico falha (#12) | Grupo |

---

## 7. Dependências de outros grupos

| Grupo | O que falta | Efeito para nós | Issue |
|---|---|---|---|
| Autenticação | Implementar a sincronização das empresas para `public.empresa`, descrita nas migrations 015 e 016, e cadastrar empresas e usuários no Identity da AWS. O `308ffa8` trouxe o primeiro administrador e a carga de usuários de teste pela API, mas não a sincronização | Sem empresa em `public.empresa`, a oferta recebe 422 `EMPRESA_NAO_CADASTRADA`, e sem usuário não há token real para testar | Identity-Service#40 |
| Banco de Dados | Corrigir o README do BDSD (seção 5.2, itens 2 a 4). Se a sincronização do Identity atrasar, rodar a carga da 016 de novo depois que as empresas forem criadas | O README descreve um banco diferente do que está no RDS | [BDSD#7](https://github.com/zzMaverick/BDSD/issues/7) |
| UX/UI | O protótipo aceita quantidade com 2 casas decimais e cidade com até 255 caracteres | A API recusa os dois (422) | #22 |
| Infraestrutura | K15 no `init_topics.sh` | Tópico pode faltar sem aviso numa subida nova do kit | #12 |
| Autenticação | Padrão único para o corpo de erro (`code` ou `codigo`) | O front-end trata dois formatos | #30 |
| Professor | P-20 (mesmo fornecedor com duas ofertas do mesmo produto) e P-13 (pedido de fornecimento entre fornecedor e grupo) | Regras em aberto na especificação | #5 e #7 |

---

## 8. Riscos

| Risco | Efeito | Tratamento |
|---|---|---|
| Sincronização das empresas e usuários na AWS não ficarem prontos até a entrega | Nenhuma oferta cadastrada na AWS e nenhum teste com token real lá | Teste de ponta a ponta local com o mesmo banco e o mesmo Redpanda (seção 4); script pronto para rodar na AWS assim que houver usuário |
| Endereço da empresa vindo da primeira oferta | A cidade informada pelo fornecedor vira o endereço da empresa, também usado pela Logística | Registrado na ESP-FRN 2.9 e no Relatório Técnico (ADR-026); o campo só é lido quando a empresa não tem endereço |
| Token continua válido por até 15 minutos depois de logout ou bloqueio | Empresa bloqueada ainda opera nesse intervalo | Aceito e registrado no Relatório Técnico (issue #34) |
