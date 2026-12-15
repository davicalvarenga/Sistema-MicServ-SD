# Banco dos serviços de Produtos e Fornecimentos

## Situação atual (07/12/2026): `public` e migrações do grupo de BD

O grupo de Banco de Dados decidiu manter o modelo único do `public` ([zzMaverick/BDSD](https://github.com/zzMaverick/BDSD)) e pediu que os serviços se adaptem a ele (DR-BD-002, 02/12/2026). Desde 04/12/2026 os dois serviços usam essas tabelas (issue #52). Em 06/12/2026 o grupo respondeu à [BDSD#7](https://github.com/zzMaverick/BDSD/issues/7) com migrações próprias, sem mudar o baseline: a `008_fornecimentos.sql` (schema `fornecimentos`) e a `012_produto_detalhe.sql` (schema `produtos`). Os serviços usam essas tabelas desde 07/12/2026. As propostas mais abaixo ficam como histórico.

| Dado do serviço | Onde fica | Observação |
|---|---|---|
| Produto: nome, unidade, tipo de transporte | `public.produto` (`nome`, `unidade_medida`, `tipo_transporte_necessario`) | Nome com até 150 caracteres (`VARCHAR(150)`) |
| Categoria do produto | `public.categoria_produto`, pelo nome | O produtos-service cria as 8 categorias que faltarem ao subir |
| Peso unitário do produto | `produtos.produto_detalhe` (migração 012) | Produto sem peso não tem linha; o Pedidos e a Logística leem daqui |
| Autor e datas do produto | não existem | Voltam `null` na leitura; o evento de cadastro ainda leva o autor |
| Produto "com movimentação" | calculado | Produto referenciado em `public.fornecimento`, `demanda`, `pedido` ou `processo_negociacao`, e em `fornecimentos.oferta` quando o `svc_produtos` puder ler essa tabela |
| Fornecimento (oferta do fornecedor): preço, quantidade e data de criação | `fornecimentos.oferta` (migração 008) | O `fornecimentoId` da API e dos eventos é o `id` da oferta. Quantidade inteira (`INT`) |
| Fornecimento dentro de uma negociação | `public.fornecimento`, ligado à oferta por `fornecimentos.fornecimento_oferta` | Gravados pelo Mercado; o nosso serviço não escreve neles |
| Unidade do fornecimento | `public.produto.unidade_medida` | |
| Origem do fornecimento | `public.endereco` principal da empresa fornecedora (`cidade`, `estado`) | Sem endereço principal, o cadastro responde 422 `EMPRESA_SEM_ENDERECO` |
| Reserva de estoque | desconto direto em `fornecimentos.oferta.quantidade` | `quantidade_reservada` volta sempre 0 |
| Eventos já processados (CT-E04) e registro das reservas | `fornecimentos.processed_events` (migração 008) | As reservas usam a chave `res:<pedido>:<situação>:<quantidade>` |
| Outbox | não existe | Os eventos vão direto ao Kafka depois do commit |

Sem a migração 008 no banco, as rotas do fornecimentos-service que usam o banco respondem 503 `CADASTRO_INDISPONIVEL`. Sem a 012, o produtos-service grava o produto e devolve o peso `null`.

**Leitura das ofertas pelo `svc_produtos`:** a sugestão [`03-sugestao-leitura-ofertas.sql`](03-sugestao-leitura-ofertas.sql) foi aplicada pelo grupo de BD como `migrations/013_leitura_ofertas_produtos.sql` (BDSD `0c58e32`, issue #63). Com ela, alterar ou excluir produto com oferta responde 409 e `com_movimentacao` volta `true`. O produtos-service confere essa permissão ao iniciar, então precisa ser reiniciado depois de a 013 ser aplicada. O arquivo 03 fica só como registro.

**Dependência do serviço de Autenticação:** `fornecimentos.oferta.fornecedor_id` aponta para `public.empresa`, e quem grava nela é o Identity, por uma sincronização que copia `usuarios.tenant` e `usuarios.tenant_scope` pelo mesmo id (Matheus-Allvz/Identity-Service#40; permissões na migração 015 do BDSD). A empresa do token (`tenant_id`) precisa existir lá, com endereço principal em `public.endereco`. Se a empresa tiver mais de um endereço principal, vale o que tem cidade e UF. Se não tiver nenhum com cidade e UF, o cadastro da oferta aceita `origem` (cidade e UF) e o fornecimentos-service grava esse endereço principal em `public.endereco` (ESP-FRN 2.9). O Identity não guarda cidade e UF, então elas vêm do cadastro da oferta.

**Carga de teste:** [`04-carga-teste-empresas.sql`](04-carga-teste-empresas.sql) copia as empresas de `usuarios.tenant` para `public.empresa` com o mesmo id, junto com os perfis (`empresa_perfil`) e um endereço principal de teste. Testada em 07/12/2026 sobre o BDSD `6532bbb`: rodou duas vezes sem duplicar, e o fornecimentos-service cadastrou uma oferta com o token de um tenant copiado. O grupo de BD adotou essa carga sem a parte do endereço, como `migrations/016_carga_empresas_identity.sql` (BDSD `ecb46be`).

**Testes e evolução até 15/12/2026:** após a 016, o grupo de BD aplicou a `021_rls_public_por_servico.sql` (RLS por serviço e função `public.produto_tem_movimentacao(uuid)`, atendida no `produtos-service` pelo PR #73), `024_preservar_leitura_empresa.sql` e `026_sku_e_unicidade_produto.sql` (coluna opcional `sku` e índice único `uq_produto_nome_normalizado` por categoria, nome e unidade; no `produtos-service` validamos também categoria e nome em Python e traduzimos `UniqueViolation` para `409 PRODUTO_DUPLICADO`). Os workflows de CI/deploy rodam o `pytest` sobre `01_estrutura.sql`, `02_carga_perfis.sql` e as `migrations/` 001 a 026 do BDSD (commit `6a12674`) em PostgreSQL 17.6, além de um segundo banco apenas com o baseline.

---

## Histórico: proposta de DDL dos schemas `produtos` e `fornecimentos`

> **Banco da AWS (01/12/2026).** Pela decisão do professor, o RDS usa só o SQL do repositório do grupo de Banco de Dados ([`zzMaverick/BDSD`](https://github.com/zzMaverick/BDSD)) e só muda por migração publicada lá. Para esse banco, use a migração [`02-migracao-produtos-fornecimentos.sql`](02-migracao-produtos-fornecimentos.sql): ela cria os schemas `produtos` e `fornecimentos`, as 9 tabelas e as permissões de `svc_produtos` e `svc_fornecimentos`, sem depender do `01-init.sql` do kit nem da role `portal_ddl` e sem tocar no `public`.
>
> **Pipeline do BDSD (01/12/2026).** A Infraestrutura zerou o RDS (PostgreSQL 17) e o recriou só com o `01_estrutura.sql` e o `02_carga_perfis.sql` do BDSD, o que apagou os nossos schemas. Toda mudança nova entra como arquivo numerado em `migrations/` do BDSD: o GitHub Actions valida num PostgreSQL 17.6 limpo, sem as roles `svc_*`, e depois aplica no RDS com o usuário administrador (guia `docs/GUIA-DEPLOY-BANCO.md` do kit). Esta migração vai para lá com o número que o grupo de Banco escolher (ex.: `migrations/001_schemas_produtos_fornecimentos.sql`).
>
> **Roles:** desde a versão 1.1, as permissões só são concedidas às roles `svc_produtos` e `svc_fornecimentos` que existirem. No CI do BDSD a migração cria os schemas e as tabelas e só avisa (NOTICE) que pulou as permissões; no RDS, onde as roles existem, concede. Pode ser executada mais de uma vez.
>
> **Como foi testada (01/12/2026):** versão 1.0 em PostgreSQL 16, na ordem do BDSD seguida das permissões do kit, com `pg_dump` dos schemas idêntico ao do `01-init.sql` do kit (commit `0db9f36`) com a proposta abaixo. Versão 1.1 em PostgreSQL 17.6 reproduzindo os dois jobs do pipeline: CI sem roles (passa, com o NOTICE) e RDS com administrador sem superusuário, as 9 roles `svc_*`, baseline, migração, permissões do kit e a migração de novo (sem erro; cada serviço só faz DML no próprio schema e não cria tabelas). A suíte completa dos dois serviços passou sobre esse banco: 68 testes no Produtos e 120 no Fornecimentos.
>
> A proposta abaixo (`01-proposta-ddl-produtos-fornecimentos.sql`) continua valendo para o kit local até o commit `0db9f36`.

**De:** grupo de Fornecimento e Produtos
**Para:** grupo de Banco de Dados (com cópia ao grupo de Infraestrutura)
**Data:** 26/10/2026 (versão 1.4: 16/11/2026)
**Script:** [`01-proposta-ddl-produtos-fornecimentos.sql`](01-proposta-ddl-produtos-fornecimentos.sql)

O DDL é responsabilidade do grupo de Banco de Dados, conforme o guia do kit de infraestrutura (seção 5). Este arquivo é uma **proposta** para facilitar a revisão. A decisão final é de vocês.

## Por que precisamos destas mudanças

| Mudança | Motivo | Requisito |
|---|---|---|
| `quantidade_reservada` em `fornecimento` | O professor pediu que o estoque fique bloqueado enquanto o pedido está em andamento, separado da quantidade disponível | RF-13, RF-14 |
| `CHECK` de quantidades não negativas | O estoque nunca pode ficar negativo. A verificação no banco é a última barreira caso o código tenha um erro | RN-11 |
| Tabela `reserva` | Guarda quanto cada pedido reservou de cada fornecimento, para liberar (cancelamento) ou dar baixa (venda) no valor exato. A situação `CANCELADA_SEM_RESERVA`, com quantidade 0, registra um cancelamento que chegou antes do `pedido_criado` (estão em tópicos diferentes, sem ordem garantida entre si) e impede a reserva posterior | RF-19, RF-20, ESP-FRN-001 §6.2 |
| Tabela `produto_referencia` e chave estrangeira | Cópia local dos produtos, alimentada pelo evento `produto_cadastrado`, já que Fornecimentos não pode ler o schema `produtos`. A chave estrangeira impede fornecimento de produto inexistente | RF-16, RN-03 |
| `pedido_id` em `movimento_estoque` | Liga cada movimento de estoque ao pedido que o causou (auditoria) | RF-14 |
| Tabelas `outbox` | O evento é gravado na mesma transação da alteração e publicado depois. Evita perder evento quando o Redpanda está fora | ADR-010 |
| Colunas `cadastrado_por_empresa_id` e `cadastrado_por_usuario_id` em `produto`; `unidade` e `criado_por_usuario_id` em `fornecimento` | Atributos exigidos pelas ESPs que as tabelas do kit não têm (incluídos na versão 1.1, 10/11/2026) | ESP-PRD-001 e ESP-FRN-001, §6.1 |
| `origem_uf` em `fornecimento`, com `CHECK` das 27 UFs; a coluna `origem` do kit passa a guardar a cidade | A Logística precisa da origem em cidade e UF como ponto de coleta (P-05). Aproveitar a coluna `origem` evita duplicar a cidade em duas colunas (incluído na versão 1.2) | ESP-FRN-001, §6.1 e Q-16 |
| `peso_unitario_kg` em `produto` (`NUMERIC(12,3)`, opcional, `CHECK` > 0) | A Logística precisa do peso da carga quando a unidade é `UN`, `CX` ou `L` (incluído na versão 1.2) | ESP-PRD-001, RN-08 e Q-11 |
| `atualizado_em` e índices | Data da última alteração e índices para as listagens filtradas por produto, fornecedor e categoria | RF-02, RF-10 |
| Permissões refeitas | No `01-init.sql` do kit, os `GRANT` rodam antes do `CREATE TABLE`, e `svc_produtos` e `svc_fornecimentos` ficam sem acesso às próprias tabelas. A proposta concede só DML (`SELECT`, `INSERT`, `UPDATE`, `DELETE`), como pede a seção 5.2 do guia, e define permissões padrão para tabelas futuras | RNF-24, P-32 |

O script não remove nada que o kit criou. Ele só acrescenta colunas, restrições, tabelas e índices, e pode ser executado mais de uma vez (`IF NOT EXISTS` e verificações em `pg_constraint`).

## Como foi testado

Em 26/10/2026, num PostgreSQL 16 local (T12 depois do ajuste para a ESP-FRN-001, no mesmo dia), na seguinte ordem: o `database/01-init.sql` do kit (commit `630515c`), esta proposta duas vezes seguidas e os testes abaixo, executados com o usuário `svc_fornecimentos`.

| # | Teste | Resultado esperado | Resultado obtido |
|---|---|---|---|
| T0 | Executar a proposta duas vezes | Nenhum erro na segunda execução | Sem erros |
| T1 | Cadastrar produto de referência e fornecimento com 100 unidades | Gravado | Gravado |
| T2 | Reservar 30 numa transação com `processed_events`, `reserva` e `movimento_estoque` | 70 disponíveis, 30 reservadas | 70,00 e 30,00 |
| T3 | Registrar de novo o mesmo `eventId` com `ON CONFLICT DO NOTHING` | 0 linhas (evento repetido identificado) | 0 linhas |
| T4 | Reservar 80 com 70 disponíveis usando `UPDATE ... WHERE quantidade_disponivel >= 80` | 0 linhas alteradas | `UPDATE 0` |
| T5 | Forçar estoque negativo sem a condição | Erro de `CHECK` | `violates check constraint "ck_fornecimento_disponivel_nao_negativo"` |
| T6 | Criar fornecimento de produto desconhecido | Erro de chave estrangeira | `violates foreign key constraint "fk_fornecimento_produto_referencia"` |
| T7 | Cancelamento: liberar a reserva de 30 | 100 disponíveis, 0 reservadas | 100,00 e 0,00 |
| T8 | Reservar 40 e dar baixa (venda concluída) | 60 disponíveis, 0 reservadas | 60,00 e 0,00 |
| T9 | Gravar evento na `outbox` | Gravado | Gravado |
| T10 | `DROP TABLE` e leitura do schema `produtos` como `svc_fornecimentos` | Ambos recusados | `must be owner of table` e `permission denied for schema produtos` |
| T12 | Gravar reserva `CANCELADA_SEM_RESERVA` com quantidade 0; tentar quantidade -1 e situação `RECUSADA` | A primeira é aceita; as duas outras são recusadas pelos `CHECK` | Aceita; `reserva_quantidade_check` e `reserva_situacao_check` recusaram as outras duas |
| T13 | Gravar fornecimento com `origem_uf` `XX` e produto com `peso_unitario_kg` 0 | Ambos recusados pelos `CHECK` | `ck_fornecimento_origem_uf` e `ck_produto_peso_unitario_positivo` recusaram (10/11/2026) |
| T11 | **Concorrência:** duas sessões reservam 60 de um fornecimento com 100. A sessão A segura a transação por 3 segundos, e a sessão B tenta reservar nesse intervalo | Só uma reserva passa, e o estoque não fica negativo | A: `UPDATE 1`. B esperou A terminar e fez `UPDATE 0`. Final: 40 disponíveis, 60 reservadas |

O T11 confirma o comportamento descrito no ADR-006 do Relatório Técnico: no PostgreSQL, com o isolamento padrão (Read Committed), a segunda atualização espera a primeira e reavalia a condição sobre a linha já atualizada.

## Pontos que dependem de outras decisões

- **Exclusão de produto (P-09):** se for lógica, `produtos.produto` precisa de uma coluna `ativo`. Ficou fora até a decisão.
- **Descrição do produto (RD-02):** proposta do grupo, ainda não confirmada. Ficou fora.
- **Empresa com vários perfis (P-31):** afeta o schema `usuarios`, que não é nosso.

## Versão 1.1 (10/11/2026)

- Novas colunas exigidas pelas ESPs (tabela acima).
- A tabela `reserva` deixou de ter chave estrangeira para `fornecimento`: um cancelamento pode chegar para um fornecimento que não existe e precisa ser registrado como `CANCELADA_SEM_RESERVA`.
- A proposta passou a ser testada automaticamente pelos testes de integração dos serviços (`servicos/*/tests/test_postgres.py`), que aplicam o script do kit e este DDL num PostgreSQL 16 e usam o banco com os usuários `svc_produtos` e `svc_fornecimentos`. Em 10/11/2026: 7 testes aprovados, inclusive reservas concorrentes com 5 conexões.

## Versão 1.2 (10/11/2026)

- `origem_uf` em `fornecimento` e `peso_unitario_kg` em `produto` (tabela acima), pedidos pelo grupo de Logística/Transporte.
- O script continua podendo ser executado mais de uma vez: testado duas vezes seguidas sobre o `01-init.sql` do kit, sem erro.
- Testes de integração dos serviços aprovados com esta versão (PostgreSQL 16).

## Versão 1.3 (11/11/2026)

- A coluna `chave` das tabelas `outbox` passa a `TEXT`. Na DLT, a chave é o `aggregateId` da mensagem recebida de outro serviço, que não tem limite de tamanho garantido. Com `VARCHAR(64)`, uma chave maior faria a gravação falhar.
- As tabelas `outbox` passaram a ser usadas pelos serviços (`adaptadores/outbox.py`). Testado com PostgreSQL 16 e o usuário de cada serviço, inclusive com duas instâncias publicando ao mesmo tempo.

## Versão 1.4 (16/11/2026)

- `movimentado BOOLEAN NOT NULL DEFAULT FALSE` em `produtos.produto`. O `produtos-service` marca o produto quando consome o primeiro `fornecimento_criado`; a partir daí, alteração e exclusão são recusadas por `UPDATE` e `DELETE` condicionais (`WHERE NOT movimentado`). Regra do professor: produto com movimentação não pode ser alterado nem excluído.
- `CHECK (preco >= 0)` em `fornecimentos.fornecimento`. Preço e quantidade zero passaram a ser permitidos (o professor confirmou), mas negativos continuam proibidos.
- O produto sem movimentação pode ser apagado (`DELETE`): o professor permite excluir o produto cadastrado errado.
