# ESP-FRN-001 — Especificação de Requisitos: Serviço de Fornecimentos

> **Versão 2.6 (04/12/2026): adaptação ao banco do grupo de BD.** Esta seção vale sobre o restante do texto onde houver conflito. Detalhes em [`docs/banco/README.md`](../banco/README.md).
> - Quantidades (`quantidade_disponivel`, `repor`, `quantidade` do `pedido_criado`) são inteiras, de 0 (ou 1) até 2147483647; 5.0 vale como 5, 5.5 é inválido (422 na API, DLT no consumo).
> - `origem` deixa de vir no corpo da API-04 (é ignorada): vem do endereço principal da empresa. Sem endereço, 422 `EMPRESA_SEM_ENDERECO`. Mudou na versão 2.9, abaixo.
> - Reservar desconta direto da quantidade disponível; `quantidade_reservada` é sempre 0; a baixa não muda o saldo.
> - `criado_por_usuario_id` e `atualizado_em` voltam `null` na consulta e na listagem; `criado_em` volta preenchido desde a versão 2.7. A listagem ordena por `fornecimento_id`.
> - Empresa que não está em `public.empresa`: 422 `EMPRESA_NAO_CADASTRADA`.
> - **Versão 2.7 (07/12/2026):** a oferta fica em `fornecimentos.oferta` e os eventos processados em `fornecimentos.processed_events` (migração 008 do BDSD, resposta à BDSD#7). Sem essa migração no banco, as rotas que usam o banco respondem 503 `CADASTRO_INDISPONIVEL`.
> - **Versão 2.8 (07/12/2026):** se a empresa tiver mais de um endereço principal, a origem vem do que tem cidade e UF.
> - **Versão 2.9 (07/12/2026):** `origem` volta a ser opcional no corpo da API-04, no formato do glossário com `cidade` de até 100 caracteres (`public.endereco.cidade` é VARCHAR(100)). Só é lida quando a empresa não tem endereço principal com cidade e UF: nesse caso vira o endereço principal dela em `public.endereco` (completa o principal que só tem coordenadas, ou cria um com tipo `ORIGEM`), na mesma transação da oferta, e as ofertas seguintes não precisam informá-la. Origem inválida nesse caso: 422 `DADOS_INVALIDOS`. Sem endereço e sem `origem`: 422 `EMPRESA_SEM_ENDERECO`. Com endereço, o campo continua ignorado, em qualquer formato.
> - **Versão 2.11 (09/12/2026):** o serviço consome `empresa_cadastrada` do Identity e grava a empresa em `public.empresa` e os perfis em `public.empresa_perfil` (seção 3.2 e contrato de eventos 3.4). Motivo: o Identity deixou de gravar nessas tabelas (Identity-Service#40, BDSD#27), e sem a empresa a oferta recebe 422 `EMPRESA_NAO_CADASTRADA`.
> - **Versão 2.10 (07/12/2026):** correção. A empresa que não está em `public.empresa` recebe 422 `EMPRESA_NAO_CADASTRADA` também quando não manda `origem`; antes recebia `EMPRESA_SEM_ENDERECO`, que pedia a origem.

## 0. Metadados

| Campo | Valor |
|---|---|
| Identificador | ESP-FRN-001 |
| Versão | 2.11 |
| Status | Rascunho |
| Serviço / Bounded context | Microsserviço 3, Fornecimentos (`fornecimentos-service`, Portal B2B Distribuído) |
| Autores (PO / Dev / QA) | Grupo de Fornecimento e Produtos: Daniel Carvalho Coutinho, Davi Coelho de Alvarenga, Gabriel Vicentte dos Santos Ferreira, Rafael de Castro Noleto. QA: Grupo de Teste |
| Data | 2026-10-26 |
| Documentos relacionados | Diagrama "Arquitetura do Portal B2B Distribuído" (professor); Kit de integração da Infraestrutura (`Printf-PedroCardoso/portal-b2b-kit-infra`, commit `630515c`); Documento de Requisitos do grupo v0.4; Contrato de Eventos v1.0; Proposta de DDL (`docs/banco/`); ESP-PRD-001 (Produtos); resposta do grupo de Autenticação nas issues #2 e #13 (2026-11-09); resposta do grupo de Logística/Transporte sobre P-05 (2026-11-10) |

## 1. Diretivas para a LLM geradora

1. Implemente **exatamente** o que está especificado. Não adicione endpoints, campos, tópicos, perfis ou regras que não estejam neste documento.
2. **Ordem de precedência** quando houver conflito aparente: Catálogo de erros (§10) e Contratos (§7) > Critérios de aceitação (§8) > Regras de negócio (§9) > Requisitos funcionais (§8) > texto descritivo.
3. Nomes de campos, tópicos, códigos de erro, rotas e valores de enumeração são **literais**: use-os byte a byte, com a mesma grafia e caixa.
4. Quando algo não estiver definido, escolha o comportamento mais simples que **não viole** nenhum item deste documento e registre a decisão em um comentário `# DECISÃO:` no código.
5. Entregue código completo e executável. Proibido: `TODO`, `pass` como implementação, pseudocódigo, trechos omitidos ("...").
6. Formato da resposta: os arquivos da estrutura do §5, cada um com caminho relativo e conteúdo completo. Na resposta final, liste os caminhos relativos.

## 2. Contexto

### 2.1 Objetivo do serviço
Manter as ofertas (fornecimentos) que os fornecedores colocam no portal e controlar o estoque de cada oferta: reservar quando um pedido é criado, devolver quando o pedido é cancelado e dar baixa quando a venda é concluída. O fornecedor pode repor quantidade, mudar o preço e encerrar a oferta; a oferta com disponível zero não aparece para os compradores.

### 2.2 Posição na arquitetura
O fornecedor cria a oferta pela API REST (via gateway), e o serviço publica `fornecimento_criado`, que alimenta o motor de matching de Mercado (passo 1 do fluxo principal). O serviço mantém uma cópia local dos produtos a partir de `produto_cadastrado`, `produto_atualizado` e `produto_excluido`. A alteração e o encerramento de oferta geram `fornecimento_atualizado`. Quando Pedidos cria um pedido (passo 7), o serviço reserva o estoque; quando o pedido é cancelado ou a venda é concluída, libera ou dá baixa. Cada mudança de estoque gera `estoque_atualizado`.

```text
produtos-service ──[produto_cadastrado | produto_atualizado | produto_excluido]──┐
pedidos-service ───[pedido_criado]───────┼──► fornecimentos-service ──[fornecimento_criado]─────► mercado-service
pedidos-service ───[pedido_atualizado]───┘          │      ▲         ──[estoque_atualizado]──────► mercado-service
                                                     │      │         ──[fornecimento_atualizado]─► mercado-service, produtos-service (fornecimento_criado)
Front-end ─► Gateway ─REST───────────────────────────┘      │         ──[reserva_estoque_recusada]► pedidos-service
                                                            │         ──[fornecimentos.dlt]───────► (operação)
```

## 3. Escopo

### 3.1 Dentro do escopo
- Cadastro de fornecimento (oferta) por empresas com perfil `SUPPLIER`.
- Consulta e listagem paginada de fornecimentos, com filtro opcional por produto. Na listagem, a oferta com disponível zero só aparece para o próprio fornecedor.
- Alteração da oferta pelo fornecedor dono: reposição de quantidade, mudança de preço e encerramento.
- Cópia local dos produtos a partir de `produto_cadastrado`, `produto_atualizado` e `produto_excluido`.
- Reserva de estoque a partir de `pedido_criado`; liberação e baixa a partir de `pedido_atualizado`.
- Publicação de `fornecimento_criado`, `fornecimento_atualizado`, `estoque_atualizado`, `reserva_estoque_recusada` e `fornecimentos.dlt`.
- Autenticação por JWT, autorização por perfil e propagação do `X-Correlation-Id`.
- Endpoints técnicos `/health`, `/health/ready` e `/metrics`.

### 3.2 Fora do escopo (não implementar)
- Endpoint REST de reserva, liberação ou baixa. Essas operações acontecem só pelos eventos de pedido (ADR-022 do Relatório Técnico); o fornecedor só repõe ou encerra (API-07).
- Cancelar ou apagar a oferta: o histórico precisa ser mantido (o professor, F16 do Documento de Requisitos). O fornecedor encerra a oferta zerando o disponível.
- Atualização de empresa já gravada: `empresa_cadastrada` é consumido desde a versão 2.11 só para criar a empresa em `public.empresa` (se ela já existe, nada muda). Suspensão e mudança de cadastro continuam no token e no Identity.
- Comparação entre `fornecedorId`/`produtoId` do pedido e os dados do fornecimento.
- Emissão de tokens e cadastro de empresas (serviço `usuarios-service`).
- Novas tentativas (*retry*) com espera em falhas transitórias: responsabilidade do adaptador de consumo.
- Implementação concreta das portas: banco PostgreSQL, cliente Kafka, publicador de outbox.

## 4. Glossário

| Termo | Definição precisa |
|---|---|
| Fornecimento | Oferta de um produto por um fornecedor, identificada por `fornecimento_id`, com preço, quantidades e origem. |
| Oferta zerada | Fornecimento com `quantidade_disponivel` igual a 0, por encerramento, por reservas ou desde o cadastro, ou com `preco` igual a 0 (professor, 26/11/2026). Não aparece na listagem para compradores (RN-18), mas continua guardada e pode ser consultada pelo identificador. |
| Fornecedor dono | A empresa do fornecimento (`fornecedor_id`). Só ela altera a oferta. |
| Quantidade disponível | Parte do estoque que pode ser reservada. Nunca negativa. |
| Quantidade reservada | Parte do estoque bloqueada por pedidos em andamento. Nunca negativa. |
| Reserva | Registro de quanto um pedido (`pedido_id`) bloqueou de um fornecimento, com uma situação (§6.2). |
| Produto de referência | Cópia local de um produto, criada a partir de `produto_cadastrado`. Um fornecimento só pode referenciar um produto de referência existente. |
| Origem | Local de coleta do produto: objeto JSON `{"cidade": ..., "uf": ...}`. `cidade` é texto com 1 a 255 caracteres depois de `strip()`; `uf` é, depois de `strip()`, uma das 27 siglas de unidade da federação do IBGE, em maiúsculas: `AC`, `AL`, `AP`, `AM`, `BA`, `CE`, `DF`, `ES`, `GO`, `MA`, `MT`, `MS`, `MG`, `PA`, `PB`, `PR`, `PE`, `PI`, `RJ`, `RN`, `RS`, `RO`, `RR`, `SC`, `SP`, `SE`, `TO`. Campos extras dentro do objeto são ignorados e não são gravados. |
| Valor decimal | Número com no máximo 2 casas decimais, entre 0 e 9999999999.99. Em JSON é **número** (não string). Internamente, toda aritmética e comparação usa `decimal.Decimal`, obtido com `Decimal(str(valor))`; proibido calcular com `float`. Na saída, o `Decimal` é convertido com `float()` e serializado como número JSON. |
| Instante | Data/hora em UTC no formato ISO-8601 com sufixo `Z` e sem frações de segundo (ex.: `"2026-10-26T14:00:00Z"`). |
| Instante de evento | Instante com milissegundos (ex.: `"2026-10-26T14:00:00.123Z"`). Vale para o `timestamp` do envelope e para os campos de instante do `payload` dos eventos publicados (`...Em`). Sem a fração, duas mudanças no mesmo segundo empatam, e os consumidores que comparam instantes (Mercado, RN-01 da ESP-MRC-001; RN-20 deste serviço) descartam a segunda. A API continua sem frações. |
| Agora | Valor retornado por `clock.now()` (porta Clock). O serviço nunca usa o relógio do sistema. |
| Texto preenchido | String que, depois de `strip()`, tem pelo menos 1 caractere. |
| Escopo ativo | Valor do claim `active_scope` do token: o perfil em que o usuário está atuando. Um de: `SUPPLIER` (fornecedor), `BUYER` (comprador), `CARRIER` (transportadora), `TENANT_ADMIN` (administrador da empresa). Comparação exata, em maiúsculas. Uma empresa pode ter vários escopos; o usuário escolhe o ativo no serviço de Autenticação. |
| Token | JWT assinado com RS256 pelo serviço de Autenticação, enviado no cabeçalho `Authorization: Bearer <token>`. A chave pública de cada `kid` vem da porta `ChavesPublicas` (§5.1). |
| Correlation id | Na API: valor do cabeçalho `X-Correlation-Id`, ou UUID4 novo se ausente ou não for texto preenchido. No consumo de eventos: o `correlationId` da mensagem recebida, ou UUID4 novo se ausente ou não for texto preenchido. |
| Status de cancelamento | Valor literal `"CANCELADO"` no `payload.status` de `pedido_atualizado`. |
| Status de venda concluída | Valor literal `"VENDA_CONCLUIDA"` no `payload.status` de `pedido_atualizado`. |

## 5. Restrições técnicas

| Item | Valor obrigatório |
|---|---|
| Linguagem / versão | Python 3.12 |
| Framework | FastAPI (com Pydantic v2, se usado) |
| Dependências permitidas | Biblioteca padrão do Python, `fastapi`, `pydantic`, `starlette`, `PyJWT` (importado como `jwt`) e `cryptography` (exigida pelo PyJWT para RS256). Nenhuma outra. |
| Persistência | Somente pela porta `RepositorioFornecimentos` (§5.1). Proibido guardar fornecimentos, reservas, produtos ou eventos processados em variáveis do módulo ou da aplicação. |
| Estrutura de arquivos | `app/__init__.py` e `app/main.py` obrigatórios; outros módulos dentro de `app/` são permitidos. |
| Ponto de entrada | `app.main.create_app(event_bus: EventBus, clock: Clock, repositorio: RepositorioFornecimentos, chaves_publicas: ChavesPublicas, emissor: str = "identity-service", audiencia: str = "b2b-platform") -> fastapi.FastAPI`. `emissor` e `audiencia` são opcionais e definem o `iss` e o `aud` esperados no token (§7.1) |
| Formato de data/hora | Instante (ver glossário). |
| Formato monetário | Valor decimal (ver glossário), em reais (BRL). O JSON leva só o número, sem símbolo nem código de moeda. |

### 5.1 Portas (interfaces de infraestrutura)

```python
from contextlib import AbstractContextManager
from datetime import datetime
from decimal import Decimal
from typing import Callable, Protocol


class EventBus(Protocol):
    def publish(self, topic: str, key: str, message: dict) -> None: ...
    def subscribe(self, topic: str, handler: Callable[[dict], None]) -> None: ...
    def disponivel(self) -> bool: ...


class Clock(Protocol):
    def now(self) -> datetime: ...  # datetime com timezone UTC


class ChavesPublicas(Protocol):
    def obter(self, kid: str) -> object | None: ...  # chave pública RSA do kid, ou None se desconhecido


class RepositorioFornecimentos(Protocol):
    def transacao(self) -> AbstractContextManager[None]: ...
    def evento_processado(self, event_id: str) -> bool: ...
    def registrar_evento_processado(self, event_id: str) -> None: ...
    def salvar_produto_referencia(self, produto: dict) -> None: ...
    def obter_produto_referencia(self, produto_id: str) -> dict | None: ...
    def inserir_fornecimento(self, fornecimento: dict) -> None: ...
    def obter_fornecimento(self, fornecimento_id: str) -> dict | None: ...
    def listar_fornecimentos(self, produto_id: str | None, offset: int, limite: int,
                             incluir_zeradas_de: str | None) -> tuple[list[dict], int]: ...
    def alterar_preco(self, fornecimento_id: str, preco: Decimal, atualizado_em: datetime) -> dict | None: ...
    def zerar_disponivel(self, fornecimento_id: str, atualizado_em: datetime) -> tuple[dict, Decimal] | None: ...
    def aplicar_movimento(self, fornecimento_id: str, delta_disponivel: Decimal,
                          delta_reservada: Decimal, atualizado_em: datetime) -> dict | None: ...
    def obter_reserva(self, pedido_id: str, fornecimento_id: str) -> dict | None: ...
    def salvar_reserva(self, reserva: dict) -> None: ...
    def disponivel(self) -> bool: ...
```

Comportamento das portas:
- `create_app` deve chamar, durante a criação da aplicação, `event_bus.subscribe` para os tópicos `produto_cadastrado`, `pedido_criado` e `pedido_atualizado`, um handler para cada.
- Cada handler recebe a mensagem completa (envelope, §7.3) como `dict` e **nunca** propaga exceção.
- `transacao()`: tudo o que é feito no repositório dentro de `with repositorio.transacao():` é gravado de forma atômica; se uma exceção sair do bloco, nada é gravado. Toda alteração feita por um handler acontece dentro de uma única transação.
- `aplicar_movimento` soma `delta_disponivel` à quantidade disponível e `delta_reservada` à quantidade reservada do fornecimento, e grava `atualizado_em`, **de forma atômica e somente se os dois saldos resultantes forem ≥ 0**. Retorna o fornecimento atualizado, ou `None` sem alterar nada se o fornecimento não existir ou se algum saldo ficaria negativo. **Toda mudança de quantidade deve usar esse método**; é proibido ler o fornecimento, calcular o saldo e gravar o resultado. Em produção, o método equivale a `UPDATE ... WHERE quantidade_disponivel + delta >= 0 AND quantidade_reservada + delta >= 0` (ADR-006 do Relatório Técnico), o que garante a regra mesmo com duas instâncias do serviço.
- `salvar_produto_referencia` e `salvar_reserva` inserem ou substituem pelo identificador (`produto_id`; par `pedido_id` + `fornecimento_id`).
- `listar_fornecimentos` devolve `(itens, total)`: no máximo `limite` itens a partir de `offset`, na ordem de `criado_em` crescente e, em empate, `fornecimento_id` crescente; `total` é o número de fornecimentos que atendem ao filtro. `produto_id=None` significa sem filtro. Só entram fornecimentos com `quantidade_disponivel > 0` ou cujo `fornecedor_id` seja igual a `incluir_zeradas_de` (`None` = nenhuma oferta zerada).
- `alterar_preco` grava o novo preço e `atualizado_em` e devolve o fornecimento atualizado (`None` se não existir). `zerar_disponivel` põe `quantidade_disponivel = 0` numa operação atômica e devolve `(fornecimento atualizado, quantidade que havia)`, ou `None` se não existir; a quantidade reservada não muda.
- Valores de preço e quantidade circulam entre o serviço e o repositório como `Decimal`.
- `publish` é síncrono e pode, no mesmo fluxo, chamar handlers inscritos; o serviço não pode entrar em deadlock nesse caso. Ordem dentro de uma escrita: validar → gravar (dentro da transação) → publicar **depois** que a transação terminar. Falhas lançadas por `publish` estão fora do escopo (o adaptador real grava o evento numa tabela de outbox e o publica depois, ADR-010).
- `clock.now()` sempre retorna `datetime` com fuso; se vier sem fuso, tratar como UTC.
- `chaves_publicas.obter(kid)` devolve a chave pública RSA (objeto aceito por `jwt.decode`) do `kid` informado no cabeçalho do token, ou `None` se o `kid` for desconhecido. Em produção, o adaptador usa `jwt.PyJWKClient` com o endpoint `/.well-known/jwks.json` do serviço de Autenticação e cache de 1 hora; nos testes, uma chave gerada pelo próprio teste. O serviço nunca faz requisição HTTP para obter chaves.

## 6. Modelo de domínio

### 6.1 Entidades

#### Fornecimento
| Atributo | Tipo | Obrigatório | Restrições / origem |
|---|---|---|---|
| fornecimento_id | string | Sim | UUID4 gerado pelo serviço no cadastro. |
| fornecedor_id | string | Sim | Claim `tenant_id` do token. |
| produto_id | string | Sim | Corpo da requisição; precisa existir como produto de referência. |
| unidade | string | Sim | Copiada do produto de referência no cadastro. |
| preco | valor decimal | Sim | Corpo da requisição; ≥ 0. Muda por `alterar_preco` (API-07); o novo preço vale para todo o estoque da oferta. |
| quantidade_disponivel | valor decimal | Sim | Corpo da requisição no cadastro (≥ 0); depois, só muda por `aplicar_movimento` (eventos de pedido e reposição) e `zerar_disponivel` (encerramento); ≥ 0. |
| quantidade_reservada | valor decimal | Sim | `0` no cadastro; só muda por `aplicar_movimento`; ≥ 0. |
| origem | objeto (`cidade`, `uf`) | Sim | Corpo da requisição; formato do glossário (Origem). Grava só `cidade` e `uf`, depois de `strip()`. |
| criado_por_usuario_id | string | Sim | Claim `sub` do token. |
| criado_em | instante | Sim | `clock.now()` no cadastro. |
| atualizado_em | instante | Sim | `clock.now()` no cadastro, a cada movimento e a cada alteração da oferta. |

#### ProdutoReferencia
| Atributo | Tipo | Obrigatório | Restrições / origem |
|---|---|---|---|
| produto_id | string | Sim | `payload.produtoId` de `produto_cadastrado`. |
| nome | string | Sim | `payload.nome`. |
| unidade | string | Sim | `payload.unidade`. |
| tipo_transporte | string | Sim | `payload.tipoTransporte`. |
| ativo | booleano | Sim | `True` na criação; `False` quando chega `produto_excluido` (RN-20). Produto inativo é tratado como inexistente no cadastro de fornecimento. |
| versao_evento | instante de evento | Sim | `timestamp` do envelope do evento aplicado, com milissegundos. |

#### Reserva
| Atributo | Tipo | Obrigatório | Restrições / origem |
|---|---|---|---|
| pedido_id | string | Sim | `payload.pedidoId` do evento. |
| fornecimento_id | string | Sim | `payload.fornecimentoId` do evento. |
| quantidade | valor decimal | Sim | `payload.quantidade` de `pedido_criado`; `0` na situação `CANCELADA_SEM_RESERVA`. |
| situacao | enum | Sim | `RESERVADA`, `LIBERADA`, `BAIXADA` ou `CANCELADA_SEM_RESERVA`. |
| criado_em | instante | Sim | `clock.now()` na criação. |
| atualizado_em | instante | Sim | `clock.now()` a cada mudança de situação. |

### 6.2 Estados e transições

Estados da reserva de um par (`pedido_id`, `fornecimento_id`):

| Estado atual | Evento / comando | Condição | Próximo estado | Efeito no fornecimento e publicação |
|---|---|---|---|---|
| (inexistente) | `pedido_criado` válido | fornecimento existe e `quantidade_disponivel ≥ quantidade` | RESERVADA | disponível −q, reservada +q; publica `estoque_atualizado` com `RESERVA` |
| (inexistente) | `pedido_criado` válido | fornecimento existe e `quantidade_disponivel < quantidade` | (inexistente) | nenhum; publica `reserva_estoque_recusada` com `ESTOQUE_INSUFICIENTE` |
| (inexistente) | `pedido_criado` válido | fornecimento não existe | (inexistente) | nenhum; publica `reserva_estoque_recusada` com `FORNECIMENTO_INEXISTENTE` |
| (inexistente) | `pedido_atualizado` com `CANCELADO` | — | CANCELADA_SEM_RESERVA | nenhum; não publica |
| (inexistente) | `pedido_atualizado` com `VENDA_CONCLUIDA` | — | (inexistente) | nenhum; não publica |
| RESERVADA | `pedido_atualizado` com `CANCELADO` | — | LIBERADA | disponível +q, reservada −q; publica `estoque_atualizado` com `LIBERACAO` |
| RESERVADA | `pedido_atualizado` com `VENDA_CONCLUIDA` | — | BAIXADA | reservada −q; publica `estoque_atualizado` com `BAIXA` |
| qualquer existente | `pedido_criado` válido | — | (sem mudança) | nenhum; não publica |
| LIBERADA, BAIXADA, CANCELADA_SEM_RESERVA | `pedido_atualizado` | — | (sem mudança) | nenhum; não publica |
| qualquer | `pedido_atualizado` com outro `status` | — | (sem mudança) | nenhum; não publica |

LIBERADA, BAIXADA e CANCELADA_SEM_RESERVA são estados finais. O estado CANCELADA_SEM_RESERVA existe porque `pedido_criado` e `pedido_atualizado` são tópicos diferentes e o Kafka não garante a ordem entre eles: se o cancelamento chegar antes da criação, a reserva posterior não acontece.

## 7. Contratos de interface

### 7.1 Autenticação e contexto da requisição

Rotas públicas (sem token): `/health`, `/health/ready`, `/metrics`, `/docs`, `/openapi.json`. Todas as rotas `/api/v1/...` exigem `Authorization: Bearer <token>`.

Validação do token, nesta ordem:
1. Cabeçalho `Authorization` ausente, vazio, ou que não começa com `Bearer ` seguido de texto preenchido → `401 TOKEN_AUSENTE`.
2. Token malformado; cabeçalho do token sem `kid` ou com `alg` diferente de `"RS256"`; `chaves_publicas.obter(kid)` devolvendo `None`; assinatura inválida para essa chave; `iss` ausente ou diferente de `emissor`; `aud` ausente ou que não contém `audiencia` (`aud` pode ser texto ou lista); ou claims inválidos: `sub` precisa ser texto preenchido, `active_scope`, quando presente e não nulo, precisa ser um dos quatro escopos do glossário, `tenant_id`, quando presente e não nulo, precisa ser string, e `exp` precisa ser inteiro → `401 TOKEN_INVALIDO`. Se `chaves_publicas.obter(kid)` lançar exceção (serviço de chaves indisponível) → `503 DEPENDENCIA_INDISPONIVEL`, e não 401, para que a tela não encerre a sessão do usuário por uma falha da plataforma. Decodificar sempre com `algorithms=["RS256"]`, nunca aceitando o algoritmo declarado pelo próprio token. Claims extras (`roles`, `permissions`) são ignorados; `group_id` só é usado no `grupoId` do `fornecimento_criado` (§7.3).
3. `exp` menor ou igual a `int(agora.timestamp())` → `401 TOKEN_EXPIRADO`. A expiração é verificada com `clock.now()` (decodificar com `options={"verify_exp": False}` e comparar manualmente).
4. `view_mode` igual a `"MACRO_GROUP"`, `tenant_id` ausente ou nulo e `active_scope` preenchido: é o token de visão de grupo econômico, emitido pelo `switch-context` quando o usuário escolhe o grupo, e não uma empresa. `allowed_tenants` precisa ser lista não vazia de textos preenchidos, senão `401 TOKEN_INVALIDO`. Nas consultas (API-05 e API-06) o token é aceito. No cadastro e na alteração (API-04 e API-07) → `403 CONTEXTO_DE_GRUPO_NAO_PERMITIDO`, porque a operação precisa de uma única empresa dona; o `detail` orienta a usar o `switch-context` com `view_mode` `SINGLE` (issue #33, regra aprovada pelo grupo de Autenticação em 2026-11-18).
5. `tenant_id` ausente, nulo ou que não é texto preenchido, ou `active_scope` ausente ou nulo → `403 CONTEXTO_NAO_SELECIONADO`. É o token devolvido pelo login antes da escolha de empresa e escopo (`switch-context` do serviço de Autenticação): ele é válido, mas ainda não diz em nome de qual empresa e perfil o usuário age.

Toda resposta inclui o cabeçalho `X-Correlation-Id` com o correlation id da requisição.

### 7.2 API REST

| ID | Método | Rota | Perfis | Sucesso | Erros possíveis (na ordem de verificação) |
|---|---|---|---|---|---|
| API-01 | GET | `/health` | público | 200 | — |
| API-02 | GET | `/health/ready` | público | 200 | 503 `DEPENDENCIA_INDISPONIVEL` |
| API-03 | GET | `/metrics` | público | 200 | — |
| API-04 | POST | `/api/v1/fornecimentos` | `SUPPLIER`, `TENANT_ADMIN` | 201 | 401 `TOKEN_AUSENTE` → 401 `TOKEN_INVALIDO` ou 503 `DEPENDENCIA_INDISPONIVEL` → 401 `TOKEN_EXPIRADO` → 403 `CONTEXTO_NAO_SELECIONADO` ou `CONTEXTO_DE_GRUPO_NAO_PERMITIDO` → 403 `PERFIL_NAO_PERMITIDO` → 422 `DADOS_INVALIDOS` → 422 `PRODUTO_INEXISTENTE` → 500 `ERRO_INTERNO` |
| API-05 | GET | `/api/v1/fornecimentos/{fornecimento_id}` | `BUYER`, `SUPPLIER`, `TENANT_ADMIN` | 200 | 401, 503 e 403 `CONTEXTO_NAO_SELECIONADO` (como API-04) → 403 `PERFIL_NAO_PERMITIDO` → 404 `FORNECIMENTO_NAO_ENCONTRADO` |
| API-06 | GET | `/api/v1/fornecimentos` | `BUYER`, `SUPPLIER`, `TENANT_ADMIN` | 200 | 401, 503 e 403 `CONTEXTO_NAO_SELECIONADO` (como API-04) → 403 `PERFIL_NAO_PERMITIDO` → 422 `PAGINACAO_INVALIDA` |
| API-07 | PATCH | `/api/v1/fornecimentos/{fornecimento_id}` | `SUPPLIER`, `TENANT_ADMIN` | 200 | 401, 503 e 403 `CONTEXTO_NAO_SELECIONADO` ou `CONTEXTO_DE_GRUPO_NAO_PERMITIDO` (como API-04) → 403 `PERFIL_NAO_PERMITIDO` → 422 `DADOS_INVALIDOS` → 404 `FORNECIMENTO_NAO_ENCONTRADO` → 403 `FORNECIMENTO_DE_OUTRA_EMPRESA` → 422 `DADOS_INVALIDOS` (reposição acima do máximo) → 500 `ERRO_INTERNO` |

#### API-01 — Saúde
Resposta 200: `{"status": "UP", "service": "fornecimentos-service", "timestamp": "2026-10-26T14:00:00Z"}`

#### API-02 — Prontidão
Resposta 200 quando `repositorio.disponivel()` e `event_bus.disponivel()` retornam `True`: `{"status": "READY", "service": "fornecimentos-service", "timestamp": "2026-10-26T14:00:00Z"}`. Se qualquer um retornar `False` ou lançar exceção: `503 DEPENDENCIA_INDISPONIVEL`.

#### API-03 — Métricas
Igual à API-03 da ESP-PRD-001, com `service="fornecimentos-service"`:
```text
# HELP http_requests_total Total de requisicoes HTTP respondidas
# TYPE http_requests_total counter
http_requests_total{service="fornecimentos-service",status="201"} 1
```
A contagem inclui todas as respostas HTTP da aplicação, exceto as do próprio `/metrics`, ordenadas pelo código de status. O contador pertence à instância criada por `create_app`.

#### API-04 — Cadastrar fornecimento
Requisição:
```json
{"produto_id": "PROD-1", "preco": 5.5, "quantidade_disponivel": 15000, "origem": {"cidade": "Goiânia", "uf": "GO"}}
```
Resposta 201:
```json
{
  "fornecimento_id": "0e9d8c7b-6a5f-4e3d-9c2b-1a0f9e8d7c6b",
  "fornecedor_id": "EMP-34",
  "produto_id": "PROD-1",
  "unidade": "L",
  "preco": 5.5,
  "quantidade_disponivel": 15000.0,
  "quantidade_reservada": 0.0,
  "origem": {"cidade": "Goiânia", "uf": "GO"},
  "criado_por_usuario_id": "USR-7",
  "criado_em": "2026-10-26T14:00:00Z",
  "atualizado_em": "2026-10-26T14:00:00Z"
}
```

#### API-05 — Consultar fornecimento
Resposta 200: o fornecimento completo, no formato da resposta 201 da API-04.

#### API-06 — Listar fornecimentos
Parâmetros: `page` (inteiro ≥ 1, padrão 1), `size` (inteiro de 1 a 100, padrão 10), `produto_id` (opcional; se ausente ou não for texto preenchido, sem filtro).

Resposta 200: `{"itens": [<fornecimento>, ...], "page": 1, "size": 10, "total": 1}`, com cada item no formato da resposta 201 da API-04. A oferta zerada só aparece quando o token tem escopo `SUPPLIER` ou `TENANT_ADMIN` e o `fornecedor_id` dela é a empresa do token (`tenant_id`) ou, no token de visão de grupo econômico, uma das empresas de `allowed_tenants` (RN-18).

#### API-07 — Alterar ou encerrar fornecimento
Corpo: objeto com pelo menos um destes campos: `preco` (valor decimal ≥ 0, novo preço de todo o estoque da oferta), `repor` (valor decimal > 0, somado ao disponível) ou `encerrar` (só `true`, zera o disponível). `encerrar` não pode vir com `preco` nem com `repor`. Resposta 200: o fornecimento completo depois da alteração. Exemplo: `{"preco": 12, "repor": 5}`.

### 7.3 Eventos consumidos

| Tópico | Produtor | Chave | Ação | Em caso de mensagem inválida |
|---|---|---|---|---|
| `produto_cadastrado` | `produtos-service` | `produtoId` | RF-05 | Publicar em `fornecimentos.dlt` (RN-09) |
| `pedido_criado` | `pedidos-service` | `pedidoId` | RF-06 | Publicar em `fornecimentos.dlt` (RN-09) |
| `pedido_atualizado` | `pedidos-service` | `pedidoId` | RF-07 | Publicar em `fornecimentos.dlt` (RN-09) |
| `produto_atualizado` | `produtos-service` | `produtoId` | RF-05 (RN-20) | Publicar em `fornecimentos.dlt` (RN-09) |
| `produto_excluido` | `produtos-service` | `produtoId` | RF-05 (RN-20) | Publicar em `fornecimentos.dlt` (RN-09) |

Envelope esperado em todas as mensagens (padrão do kit): `eventId`, `eventType`, `eventVersion`, `timestamp`, `source`, `correlationId`, `aggregateId`, `payload`. Campos extras no envelope ou no payload são ignorados.

Exemplo de `pedido_criado` recebido pelo handler:
```json
{
  "eventId": "a8098c1a-f86e-41da-bd1a-00112444be1f",
  "eventType": "pedido_criado",
  "eventVersion": "1.0",
  "timestamp": "2026-10-26T14:09:59Z",
  "source": "pedidos-service",
  "correlationId": "b7c6d5e4-f3a2-4b1c-9d0e-8f7a6b5c4d3e",
  "aggregateId": "PED-1",
  "payload": {
    "pedidoId": "PED-1",
    "negociacaoId": "NEG-7",
    "compradorId": "EMP-12",
    "fornecedorId": "EMP-34",
    "fornecimentoId": "FORN-1",
    "produtoId": "PROD-1",
    "quantidade": 30,
    "valorTotal": 165.0,
    "status": "CRIADO"
  }
}
```

Exemplo de `pedido_atualizado`:
```json
{
  "eventId": "f0e1d2c3-b4a5-4968-8776-655443322110",
  "eventType": "pedido_atualizado",
  "eventVersion": "1.0",
  "timestamp": "2026-10-26T18:00:00Z",
  "source": "pedidos-service",
  "correlationId": "b7c6d5e4-f3a2-4b1c-9d0e-8f7a6b5c4d3e",
  "aggregateId": "PED-1",
  "payload": {"pedidoId": "PED-1", "fornecimentoId": "FORN-1", "status": "CANCELADO"}
}
```

Exemplo de `produto_cadastrado`: o do §7.4 da ESP-PRD-001.

### 7.4 Eventos publicados

Envelope comum:

| Campo | Valor |
|---|---|
| eventId | UUID4 novo, único por mensagem publicada |
| eventType | igual ao nome do tópico |
| eventVersion | `"1.0"` (string) |
| timestamp | instante de evento = `clock.now()` |
| source | `"fornecimentos-service"` |
| correlationId | correlation id (glossário) da requisição ou da mensagem consumida que originou a publicação |
| aggregateId | igual à chave de partição |
| payload | objeto específico do tópico |

| Tópico | Quando | Chave de partição | Payload |
|---|---|---|---|
| `fornecimento_criado` | Fornecimento cadastrado (RF-01) | `fornecimento_id` | `fornecimentoId`, `fornecedorId`, `produtoId`, `unidade`, `preco`, `quantidadeDisponivel`, `origem`, `criadoPor` (`empresaId`, `usuarioId`), `criadoEm`, `grupoId` |
| `fornecimento_atualizado` | Oferta alterada ou encerrada (RF-10), quando houve mudança de preço ou de quantidade | `fornecimento_id` | `fornecimentoId`, `fornecedorId`, `produtoId`, `unidade`, `preco`, `quantidadeDisponivel`, `origem`, `atualizadoPor` (`empresaId`, `usuarioId`), `atualizadoEm`. O tópico ainda não existe no kit (P-37 do Documento de Requisitos) |
| `estoque_atualizado` | Reserva, liberação, baixa, reposição ou encerramento (RF-06, RF-07, RF-10) | `fornecimento_id` | `fornecimentoId`, `produtoId`, `fornecedorId`, `operacao` (`RESERVA`, `LIBERACAO`, `BAIXA`, `REPOSICAO` ou `ENCERRAMENTO`; nos dois últimos, `pedidoId` é `null`), `quantidadeMovimentada`, `quantidadeDisponivel` e `quantidadeReservada` (saldos depois da operação), `pedidoId`, `atualizadoEm` |
| `reserva_estoque_recusada` | Reserva não feita (RF-06) | `pedido_id` | `pedidoId`, `fornecimentoId`, `quantidadeSolicitada`, `quantidadeDisponivel` (`null` se o fornecimento não existe), `motivo` (`ESTOQUE_INSUFICIENTE` ou `FORNECIMENTO_INEXISTENTE`), `recusadoEm` |
| `fornecimentos.dlt` | Mensagem consumida inválida ou com falha (RN-09) | `aggregateId` da mensagem original se for texto preenchido; senão `eventId` original se for texto preenchido; senão `"desconhecido"` | `originalEvent` (a mensagem recebida, intacta), `error` (texto não vazio com o motivo), `stackTrace` (`""` para mensagem inválida; o *traceback* para exceção), `failedAtAttempt` (`1`) |

Mapeamento do fornecimento (§6.1) para `fornecimento_criado`: `fornecimento_id` → `fornecimentoId`; `fornecedor_id` → `fornecedorId` e `criadoPor.empresaId`; `produto_id` → `produtoId`; `quantidade_disponivel` → `quantidadeDisponivel`; `criado_por_usuario_id` → `criadoPor.usuarioId`; `criado_em` → `criadoEm`; `unidade`, `preco` e `origem` (objeto com `cidade` e `uf`) com o mesmo nome. `quantidade_reservada` e `atualizado_em` não vão no evento. `grupoId` não é atributo do fornecimento: vem do claim `group_id` do token quando é texto preenchido, senão é `null` (issue #35).

Exemplo de `estoque_atualizado` (`event_bus.publish("estoque_atualizado", "FORN-1", mensagem)`):
```json
{
  "eventId": "c2b1a098-7f6e-4d5c-8b4a-39281706f5e4",
  "eventType": "estoque_atualizado",
  "eventVersion": "1.0",
  "timestamp": "2026-10-26T14:10:00.000Z",
  "source": "fornecimentos-service",
  "correlationId": "b7c6d5e4-f3a2-4b1c-9d0e-8f7a6b5c4d3e",
  "aggregateId": "FORN-1",
  "payload": {
    "fornecimentoId": "FORN-1",
    "produtoId": "PROD-1",
    "fornecedorId": "EMP-34",
    "operacao": "RESERVA",
    "quantidadeMovimentada": 30.0,
    "quantidadeDisponivel": 70.0,
    "quantidadeReservada": 30.0,
    "pedidoId": "PED-1",
    "atualizadoEm": "2026-10-26T14:10:00.000Z"
  }
}
```

Exemplo de `reserva_estoque_recusada` (chave `"PED-2"`):
```json
{
  "eventId": "e1f2a3b4-c5d6-4e7f-8a9b-0c1d2e3f4a5b",
  "eventType": "reserva_estoque_recusada",
  "eventVersion": "1.0",
  "timestamp": "2026-10-26T14:12:00.000Z",
  "source": "fornecimentos-service",
  "correlationId": "4d3c2b1a-0f9e-4d8c-b7a6-5f4e3d2c1b0a",
  "aggregateId": "PED-2",
  "payload": {
    "pedidoId": "PED-2",
    "fornecimentoId": "FORN-1",
    "quantidadeSolicitada": 80.0,
    "quantidadeDisponivel": 70.0,
    "motivo": "ESTOQUE_INSUFICIENTE",
    "recusadoEm": "2026-10-26T14:12:00.000Z"
  }
}
```

## 8. Requisitos funcionais

Nos critérios abaixo, "token de X" significa um token válido (§7.1) com `active_scope` = X, `iss` = `"identity-service"`, `aud` = `"b2b-platform"`, `tenant_id` = `"EMP-34"`, `sub` = `"USR-7"` e `exp` uma hora depois de agora, salvo indicação em contrário. O relógio está em `2026-10-26T14:00:00Z`. "Produto PROD-1 conhecido" significa que o handler de `produto_cadastrado` já recebeu uma mensagem válida com `produtoId` "PROD-1", `nome` "Leite integral", `unidade` "L" e `tipoTransporte` "REFRIGERADO". "Fornecimento FORN-1 com D/R" significa um fornecimento de `fornecimento_id` "FORN-1", `fornecedor_id` "EMP-34", `produto_id` "PROD-1", com quantidade disponível D e reservada R, já gravado no repositório. "Pedido válido" segue o exemplo do §7.3, variando só os campos indicados.

### RF-01 — Cadastrar fornecimento
- **Prioridade:** Must
- **Enunciado (EARS):** Quando uma empresa com perfil `SUPPLIER` enviar um fornecimento válido de um produto conhecido para a API-04, o serviço deve gravá-lo com quantidade reservada 0 e publicar `fornecimento_criado`.
- **Regras aplicáveis:** RN-01, RN-02, RN-03, RN-04, RN-10
- **Interface:** API-04, tópico `fornecimento_criado`

**Critérios de aceitação**
```gherkin
# CA-01
Cenário: Fornecedor cadastra oferta
  Dado o produto PROD-1 conhecido e um token de "SUPPLIER"
  Quando envia POST /api/v1/fornecimentos com produto_id "PROD-1", preco 5.5, quantidade_disponivel 15000 e origem {"cidade": "Goiânia", "uf": "GO"}
  Então a resposta é 201 com fornecimento_id UUID4, fornecedor_id "EMP-34", produto_id "PROD-1", unidade "L", preco 5.5, quantidade_disponivel 15000, quantidade_reservada 0, origem {"cidade": "Goiânia", "uf": "GO"}, criado_por_usuario_id "USR-7", criado_em e atualizado_em "2026-10-26T14:00:00Z"
  E GET /api/v1/fornecimentos/{fornecimento_id} com um token de "BUYER" retorna 200 com o mesmo corpo

# CA-02
Cenário: Perfis sem permissão de cadastro
  Dado o produto PROD-1 conhecido
  Quando tokens de "BUYER" e "CARRIER" enviam POST /api/v1/fornecimentos com um corpo válido
  Então as duas respostas são 403 com codigo "PERFIL_NAO_PERMITIDO"
  E nenhum fornecimento é gravado e nenhuma mensagem é publicada

# CA-03
Cenário: Dados inválidos (partição de equivalência e valor-limite)
  Dado o produto PROD-1 conhecido e um token de "SUPPLIER"
  Quando envia POST /api/v1/fornecimentos com corpos que diferem do corpo do CA-01 só em:
    | caso                              | alteração                                 |
    | preço negativo pequeno            | "preco": -0.01                            |
    | preço negativo                    | "preco": -1                               |
    | preço como string                 | "preco": "5.50"                           |
    | preço com 3 casas                 | "preco": 5.555                            |
    | preço acima do máximo             | "preco": 10000000000                      |
    | preço booleano                    | "preco": true                             |
    | quantidade negativa               | "quantidade_disponivel": -1               |
    | quantidade com 3 casas            | "quantidade_disponivel": 1.234            |
    | origem como texto (formato antigo)| "origem": "Goiânia-GO"                    |
    | cidade só com espaços             | "origem": {"cidade": "   ", "uf": "GO"}   |
    | cidade com 256 caracteres         | "origem": {"cidade": 256 vezes "a", "uf": "GO"} |
    | uf ausente                        | "origem": {"cidade": "Goiânia"}           |
    | uf em minúsculas                  | "origem": {"cidade": "Goiânia", "uf": "go"} |
    | uf fora da lista                  | "origem": {"cidade": "Goiânia", "uf": "XX"} |
    | produto_id ausente                | sem a chave "produto_id"                  |
    | produto_id numérico               | "produto_id": 1                           |
  E também com o corpo ["x"] e com o texto {"produto_id": (JSON malformado)
  Então cada resposta é 422 com codigo "DADOS_INVALIDOS"
  E nenhum fornecimento é gravado e nenhuma mensagem é publicada

# CA-04
Cenário: Produto desconhecido
  Dado um token de "SUPPLIER" e nenhum produto conhecido com id "PROD-X"
  Quando envia POST /api/v1/fornecimentos com produto_id "PROD-X" e os demais campos do CA-01
  Então a resposta é 422 com codigo "PRODUTO_INEXISTENTE"
  E nenhuma mensagem é publicada

# CA-05
Cenário: Fornecedor vem do token e valores no limite são aceitos
  Dado o produto PROD-1 conhecido e um token de "SUPPLIER" com tenant_id "EMP-34"
  Quando envia POST /api/v1/fornecimentos com produto_id "PROD-1", preco 9999999999.99, quantidade_disponivel 0.01, origem {"cidade": "  Anápolis  ", "uf": " GO "} e fornecedor_id "EMP-99"
  Então a resposta é 201 com fornecedor_id "EMP-34", preco 9999999999.99, quantidade_disponivel 0.01 e origem {"cidade": "Anápolis", "uf": "GO"}

# CA-06
Cenário: Falha do repositório
  Dado o produto PROD-1 conhecido, um token de "SUPPLIER" e um repositório cujo inserir_fornecimento lança exceção
  Quando envia o corpo do CA-01
  Então a resposta é 500 com codigo "ERRO_INTERNO"
  E nenhuma mensagem é publicada

# CA-51
Cenário: Preço e quantidade zero no cadastro (valor-limite)
  Dado o produto PROD-1 conhecido e um token de "SUPPLIER"
  Quando envia POST /api/v1/fornecimentos com o corpo do CA-01, preco 0 e quantidade_disponivel 0
  Então a resposta é 201 com preco 0 e quantidade_disponivel 0
  E exatamente 1 mensagem é publicada em "fornecimento_criado"
```

### RF-02 — Consultar fornecimento
- **Prioridade:** Must
- **Enunciado (EARS):** Quando uma empresa com perfil `BUYER`, `SUPPLIER` ou `TENANT_ADMIN` consultar a API-05 com um `fornecimento_id` existente, o serviço deve retornar o fornecimento com os saldos atuais.
- **Regras aplicáveis:** RN-05, RN-06
- **Interface:** API-05

**Critérios de aceitação**
```gherkin
# CA-07
Cenário: Consulta mostra os saldos atuais
  Dado o fornecimento FORN-1 com 70/30
  Quando um token de "TENANT_ADMIN" consulta GET /api/v1/fornecimentos/FORN-1
  Então a resposta é 200 com quantidade_disponivel 70 e quantidade_reservada 30

# CA-08
Cenário: Fornecimento inexistente
  Quando um token de "BUYER" consulta GET /api/v1/fornecimentos/FORN-X
  Então a resposta é 404 com codigo "FORNECIMENTO_NAO_ENCONTRADO"

# CA-09
Cenário: Transportadora não consulta ofertas
  Dado o fornecimento FORN-1 com 100/0
  Quando um token de "CARRIER" consulta GET /api/v1/fornecimentos/FORN-1 e GET /api/v1/fornecimentos
  Então as duas respostas são 403 com codigo "PERFIL_NAO_PERMITIDO"
```

### RF-03 — Listar fornecimentos
- **Prioridade:** Must
- **Enunciado (EARS):** Quando uma empresa com perfil `BUYER`, `SUPPLIER` ou `TENANT_ADMIN` consultar a API-06, o serviço deve retornar a página pedida, na ordem de cadastro, com o total de fornecimentos que atendem ao filtro.
- **Regras aplicáveis:** RN-05, RN-06
- **Interface:** API-06

**Critérios de aceitação**
```gherkin
# CA-10
Cenário: Paginação e filtro por produto
  Dado os produtos PROD-1 e PROD-2 conhecidos e 3 fornecimentos cadastrados nesta ordem: cidade de origem "A" (PROD-1) às 14:00:00Z, "B" (PROD-2) às 14:00:01Z e "C" (PROD-1) às 14:00:02Z, todas com uf "GO"
  Quando um token de "BUYER" consulta GET /api/v1/fornecimentos?page=1&size=2
  Então a resposta é 200 com os itens de cidade de origem "A" e "B", page 1, size 2 e total 3
  Quando consulta GET /api/v1/fornecimentos?produto_id=PROD-1
  Então a resposta é 200 com os itens de cidade de origem "A" e "C" e total 2
  Quando consulta GET /api/v1/fornecimentos?page=9&size=2
  Então a resposta é 200 com itens [] e total 3

# CA-11
Cenário: Parâmetros de paginação inválidos
  Quando um token de "BUYER" consulta GET /api/v1/fornecimentos com cada um dos parâmetros: size=101, size=0, page=0, page=abc
  Então cada resposta é 422 com codigo "PAGINACAO_INVALIDA"
  Quando consulta GET /api/v1/fornecimentos?size=100
  Então a resposta é 200

# CA-52
Cenário: Oferta zerada só aparece para o próprio fornecedor
  Dado o fornecimento FORN-ZERO (EMP-34, disponível 0, criado às 13:00:00Z) e o fornecimento FORN-COM (EMP-34, disponível 10, criado às 13:00:01Z)
  Quando um token de "BUYER" consulta GET /api/v1/fornecimentos
  Então a resposta tem só o item FORN-COM e total 1
  Quando um token de "SUPPLIER" da empresa "EMP-34" consulta a mesma rota
  Então a resposta tem os itens FORN-ZERO e FORN-COM e total 2
  Quando um token de "SUPPLIER" da empresa "EMP-99" consulta a mesma rota
  Então a resposta tem só o item FORN-COM
  E GET /api/v1/fornecimentos/FORN-ZERO com token de "BUYER" responde 200
```

### RF-04 — Publicar fornecimento criado
- **Prioridade:** Must
- **Enunciado (EARS):** Quando um fornecimento for gravado com sucesso, o serviço deve publicar uma mensagem em `fornecimento_criado` com chave igual ao `fornecimento_id`.
- **Regras aplicáveis:** RN-04, RN-12
- **Interface:** tópico `fornecimento_criado`

**Critérios de aceitação**
```gherkin
# CA-12
Cenário: Evento publicado com envelope, chave e payload
  Dado o cabeçalho X-Correlation-Id "corr-001"
  Quando o CA-01 é executado
  Então exatamente 1 mensagem é publicada, no tópico "fornecimento_criado", com key igual ao fornecimento_id da resposta
  E a mensagem tem eventId UUID4, eventType "fornecimento_criado", eventVersion "1.0", timestamp "2026-10-26T14:00:00.000Z", source "fornecimentos-service", correlationId "corr-001" e aggregateId igual ao fornecimento_id
  E o payload é fornecimentoId igual ao fornecimento_id, fornecedorId "EMP-34", produtoId "PROD-1", unidade "L", preco 5.5, quantidadeDisponivel 15000, origem {"cidade": "Goiânia", "uf": "GO"}, criadoPor {"empresaId": "EMP-34", "usuarioId": "USR-7"}, criadoEm "2026-10-26T14:00:00.000Z" e grupoId null (o token não traz group_id)

# CA-13
Cenário: Requisição recusada não publica
  Quando os cenários CA-02, CA-03, CA-04 e CA-31 a CA-34 são executados
  Então nenhuma mensagem é publicada

# CA-61
Cenário: Grupo econômico do fornecedor no evento
  Quando a requisição do CA-01 é enviada com token que traz group_id "GRP-3"
  Então o payload do fornecimento_criado tem grupoId "GRP-3"
  Quando é enviada com group_id "" ou 5
  Então o payload tem grupoId null

# CA-62
Cenário: Eventos de produto no mesmo segundo e instante com milissegundos
  Dado produto_atualizado de PROD-1 com unidade "KG" e timestamp 2026-10-26T13:59:30.100Z
  E produto_atualizado de PROD-1 com unidade "L" e timestamp 2026-10-26T13:59:30.400Z
  E produto_atualizado de PROD-1 com unidade "CX" e timestamp 2026-10-26T13:59:30.200Z (mais antigo)
  Então a referência local de PROD-1 tem unidade "L"
  Quando o relógio marca 2026-10-26T14:00:00.123Z e a requisição do CA-01 é enviada
  Então a resposta tem criado_em "2026-10-26T14:00:00Z"
  E o fornecimento_criado tem timestamp e criadoEm "2026-10-26T14:00:00.123Z"

# CA-63
Cenário: Administrador da empresa e oferta com preço zero
  Dado o produto PROD-1 conhecido
  Quando um token de "TENANT_ADMIN" da empresa "EMP-34" envia POST /api/v1/fornecimentos com o corpo do CA-01
  Então a resposta é 201 com fornecedor_id "EMP-34"
  Quando o mesmo token envia PATCH com preco 0
  Então a resposta é 200 com preco 0 e quantidade_disponivel 15000
  Quando um token de "TENANT_ADMIN" da empresa "EMP-99" envia PATCH com repor 1
  Então a resposta é 403 com codigo "FORNECIMENTO_DE_OUTRA_EMPRESA"
  Quando tokens de "BUYER" (EMP-50) e de "SUPPLIER" (EMP-99) consultam GET /api/v1/fornecimentos
  Então a oferta não aparece
  Quando tokens de "SUPPLIER" e de "TENANT_ADMIN" da empresa "EMP-34" consultam a mesma rota
  Então a oferta aparece
```

### RF-05 — Manter a referência local de produtos
- **Prioridade:** Must
- **Enunciado (EARS):** Quando uma mensagem válida de `produto_cadastrado` for recebida e o `produtoId` ainda não for conhecido, o serviço deve gravar o produto de referência.
- **Regras aplicáveis:** RN-07, RN-08, RN-09
- **Interface:** tópico `produto_cadastrado`

**Critérios de aceitação**
```gherkin
# CA-14
Cenário: Produto passa a ser aceito em ofertas
  Dado que PROD-9 não é conhecido
  Quando o handler recebe produto_cadastrado válido com produtoId "PROD-9", nome "Soja", unidade "TON" e tipoTransporte "GRANEL"
  Então POST /api/v1/fornecimentos com produto_id "PROD-9" e um token de "SUPPLIER" retorna 201 com unidade "TON"
  E o handler não publica nenhuma mensagem

# CA-15
Cenário: Produto repetido não sobrescreve
  Dado PROD-1 conhecido com unidade "L"
  Quando o handler recebe outra mensagem produto_cadastrado, com outro eventId, para "PROD-1" com unidade "KG"
  Então um novo fornecimento de PROD-1 é criado com unidade "L"

# CA-16
Cenário: Produto inválido vai para a DLT
  Quando o handler recebe produto_cadastrado com eventId "E-P1", aggregateId "PROD-8" e payload sem o campo unidade
  Então o handler não lança exceção
  E é publicada em "fornecimentos.dlt" uma mensagem com key "PROD-8", payload.originalEvent igual à mensagem recebida, payload.error não vazio, payload.stackTrace "" e payload.failedAtAttempt 1
  E POST /api/v1/fornecimentos com produto_id "PROD-8" retorna 422 com codigo "PRODUTO_INEXISTENTE"

# CA-58
Cenário: Alteração e exclusão de produto na cópia local
  Dado um produto_atualizado de PROD-1 com unidade "KG" e timestamp 2026-10-26T13:59:30Z
  Quando o fornecedor cadastra um fornecimento de PROD-1
  Então a resposta tem unidade "KG"
  Dado um produto_atualizado de PROD-1 com unidade "L" e timestamp 2026-10-26T13:59:10Z (mais antigo)
  Então a cópia local continua com unidade "KG"
  Dado um produto_excluido de PROD-1 com timestamp 2026-10-26T13:59:40Z
  Quando o fornecedor cadastra outro fornecimento de PROD-1
  Então a resposta é 422 com codigo "PRODUTO_INEXISTENTE"
  Dado um produto_excluido de PROD-9 e, depois, o produto_cadastrado de PROD-9 (fora de ordem)
  Quando o fornecedor cadastra um fornecimento de PROD-9
  Então a resposta é 422 com codigo "PRODUTO_INEXISTENTE"
  Quando chega um produto_excluido sem payload.produtoId
  Então ele é publicado em "fornecimentos.dlt"
```

### RF-06 — Reservar estoque a partir de pedido criado
- **Prioridade:** Must
- **Enunciado (EARS):** Quando uma mensagem válida de `pedido_criado` for recebida pela primeira vez para um par pedido e fornecimento, o serviço deve reservar a quantidade se houver saldo, ou publicar `reserva_estoque_recusada` se não houver.
- **Regras aplicáveis:** RN-08, RN-09, RN-11, RN-13, RN-14
- **Interface:** tópicos `pedido_criado`, `estoque_atualizado`, `reserva_estoque_recusada`

**Critérios de aceitação**
```gherkin
# CA-17
Cenário: Reserva com saldo suficiente
  Dado o fornecimento FORN-1 com 100/0 e o relógio em 2026-10-26T14:10:00Z
  Quando o handler recebe pedido_criado válido com pedidoId "PED-1", fornecimentoId "FORN-1", quantidade 30 e correlationId "corr-ped"
  Então GET /api/v1/fornecimentos/FORN-1 retorna quantidade_disponivel 70, quantidade_reservada 30 e atualizado_em "2026-10-26T14:10:00Z"
  E é publicada exatamente 1 mensagem, em "estoque_atualizado", com key "FORN-1", correlationId "corr-ped" e payload fornecimentoId "FORN-1", produtoId "PROD-1", fornecedorId "EMP-34", operacao "RESERVA", quantidadeMovimentada 30, quantidadeDisponivel 70, quantidadeReservada 30, pedidoId "PED-1" e atualizadoEm "2026-10-26T14:10:00.000Z"

# CA-18
Cenário: Mesmo evento entregue de novo (idempotência por eventId)
  Dado o estado final do CA-17
  Quando o handler recebe de novo a mesma mensagem do CA-17 (mesmo eventId)
  Então o fornecimento continua com 70/30
  E nenhuma mensagem é publicada

# CA-19
Cenário: Mesmo pedido com outro eventId (idempotência por reserva)
  Dado o estado final do CA-17
  Quando o handler recebe pedido_criado com outro eventId, pedidoId "PED-1", fornecimentoId "FORN-1" e quantidade 30
  Então o fornecimento continua com 70/30
  E nenhuma mensagem é publicada

# CA-20
Cenário: Estoque insuficiente
  Dado o fornecimento FORN-1 com 70/30
  Quando o handler recebe pedido_criado válido com pedidoId "PED-2", fornecimentoId "FORN-1" e quantidade 80
  Então o fornecimento continua com 70/30
  E é publicada exatamente 1 mensagem, em "reserva_estoque_recusada", com key "PED-2" e payload pedidoId "PED-2", fornecimentoId "FORN-1", quantidadeSolicitada 80, quantidadeDisponivel 70, motivo "ESTOQUE_INSUFICIENTE" e recusadoEm igual ao relógio

# CA-21
Cenário: Reserva de todo o saldo (valor-limite)
  Dado o fornecimento FORN-1 com 70/30
  Quando o handler recebe pedido_criado válido com pedidoId "PED-3", fornecimentoId "FORN-1" e quantidade 70
  Então o fornecimento fica com 0/100
  E é publicada 1 mensagem em "estoque_atualizado" com operacao "RESERVA" e quantidadeDisponivel 0

# CA-22
Cenário: Fornecimento inexistente
  Quando o handler recebe pedido_criado válido com pedidoId "PED-4" e fornecimentoId "FORN-X"
  Então é publicada exatamente 1 mensagem, em "reserva_estoque_recusada", com key "PED-4", motivo "FORNECIMENTO_INEXISTENTE" e quantidadeDisponivel null

# CA-23
Cenário: Pedido sem fornecimentoId vai para a DLT (exemplo do guia do kit)
  Dado o fornecimento FORN-1 com 100/0
  Quando o handler recebe pedido_criado com eventId "E-K1", aggregateId "PED-5" e payload sem o campo fornecimentoId
  Então o handler não lança exceção
  E o fornecimento continua com 100/0
  E é publicada exatamente 1 mensagem, em "fornecimentos.dlt", com key "PED-5" e payload.originalEvent igual à mensagem recebida

# CA-24
Cenário: Mensagens inválidas (partição de equivalência)
  Dado o fornecimento FORN-1 com 100/0
  Quando o handler recebe pedido_criado válido exceto por cada um dos defeitos: quantidade 0; quantidade -5; quantidade "30"; quantidade 1.234; quantidade true; pedidoId "  "; sem payload; payload que não é objeto; eventId ausente
  Então para cada mensagem o handler não lança exceção, o fornecimento continua com 100/0 e é publicada 1 mensagem em "fornecimentos.dlt"
  E quando o eventId e o aggregateId estão ausentes, a key da mensagem na DLT é "desconhecido"

# CA-25
Cenário: Mensagem repetida e inválida vai para a DLT nas duas vezes
  Quando o handler recebe duas vezes a mesma mensagem pedido_criado (mesmo eventId "E-DUP") com quantidade 0
  Então são publicadas 2 mensagens em "fornecimentos.dlt"

# CA-26
Cenário: Falha do repositório no handler
  Dado o fornecimento FORN-1 com 100/0 e um repositório cujo aplicar_movimento lança exceção
  Quando o handler recebe pedido_criado válido com pedidoId "PED-6", fornecimentoId "FORN-1" e quantidade 10
  Então o handler não lança exceção
  E nenhuma reserva é gravada, o eventId não é registrado como processado e não é publicada mensagem em "estoque_atualizado"
  E é publicada 1 mensagem em "fornecimentos.dlt" com payload.stackTrace não vazio
```

### RF-07 — Liberar ou dar baixa a partir de pedido atualizado
- **Prioridade:** Must
- **Enunciado (EARS):** Quando uma mensagem válida de `pedido_atualizado` for recebida pela primeira vez, o serviço deve liberar a reserva se o status for `CANCELADO`, dar baixa se for `VENDA_CONCLUIDA`, e ignorar qualquer outro status, conforme o §6.2.
- **Regras aplicáveis:** RN-08, RN-09, RN-11, RN-15, RN-16
- **Interface:** tópicos `pedido_atualizado`, `estoque_atualizado`

**Critérios de aceitação**
```gherkin
# CA-27
Cenário: Cancelamento libera a reserva
  Dado o estado final do CA-17 (FORN-1 com 70/30, reserva de PED-1 RESERVADA)
  Quando o handler recebe pedido_atualizado válido com pedidoId "PED-1", fornecimentoId "FORN-1" e status "CANCELADO"
  Então o fornecimento fica com 100/0
  E é publicada 1 mensagem em "estoque_atualizado" com key "FORN-1", operacao "LIBERACAO", quantidadeMovimentada 30, quantidadeDisponivel 100, quantidadeReservada 0 e pedidoId "PED-1"
  Quando o handler recebe outro pedido_atualizado (outro eventId) para PED-1 com status "VENDA_CONCLUIDA"
  Então o fornecimento continua com 100/0 e nenhuma mensagem é publicada

# CA-28
Cenário: Venda concluída dá baixa
  Dado o estado final do CA-17
  Quando o handler recebe pedido_atualizado válido com pedidoId "PED-1", fornecimentoId "FORN-1" e status "VENDA_CONCLUIDA"
  Então o fornecimento fica com 70/0
  E é publicada 1 mensagem em "estoque_atualizado" com operacao "BAIXA", quantidadeMovimentada 30, quantidadeDisponivel 70 e quantidadeReservada 0

# CA-29
Cenário: Cancelamento chega antes da criação do pedido
  Dado o fornecimento FORN-1 com 100/0
  Quando o handler recebe pedido_atualizado válido com pedidoId "PED-7", fornecimentoId "FORN-1" e status "CANCELADO"
  E depois recebe pedido_criado válido com pedidoId "PED-7", fornecimentoId "FORN-1" e quantidade 40
  Então o fornecimento continua com 100/0
  E nenhuma mensagem é publicada

# CA-30
Cenário: Status desconhecido e mensagem inválida
  Dado o estado final do CA-17
  Quando o handler recebe pedido_atualizado válido para PED-1 com status "FRETE_SELECIONADO"
  Então o fornecimento continua com 70/30 e nenhuma mensagem é publicada
  Quando o handler recebe pedido_atualizado com aggregateId "PED-1" e payload sem o campo status
  Então o handler não lança exceção e é publicada 1 mensagem em "fornecimentos.dlt" com key "PED-1"
```

### RF-08 — Autenticar e autorizar requisições
- **Prioridade:** Must
- **Enunciado (EARS):** Se uma requisição a uma rota `/api/v1/...` não tiver token válido e não expirado, então o serviço deve recusá-la com 401 e o código correspondente (§7.1), sem executar a operação.
- **Regras aplicáveis:** RN-01, RN-04, RN-05
- **Interface:** API-04, API-05, API-06

**Critérios de aceitação**
```gherkin
# CA-31
Cenário: Token ausente
  Quando POST /api/v1/fornecimentos é enviado sem Authorization, com "Authorization: Basic abc" e com "Authorization: Bearer "
  Então as três respostas são 401 com codigo "TOKEN_AUSENTE"

# CA-32
Cenário: Token com assinatura de outra chave
  Dado um token de "SUPPLIER" assinado com uma chave RSA diferente da que chaves_publicas devolve para o kid do token
  Quando envia POST /api/v1/fornecimentos com o corpo do CA-01
  Então a resposta é 401 com codigo "TOKEN_INVALIDO"

# CA-33
Cenário: Claims inválidos
  Dado tokens, cada um com um problema: active_scope "GERENTE"; active_scope "supplier" (minúsculas); sub ""; assinado com HS256 em vez de RS256; kid desconhecido (chaves_publicas.obter devolve None)
  Quando cada um consulta GET /api/v1/fornecimentos
  Então cada resposta é 401 com codigo "TOKEN_INVALIDO"

# CA-34
Cenário: Token expirado no limite
  Dado um token de "BUYER" com exp igual a 2026-10-26T14:00:00Z e o relógio em 2026-10-26T14:00:00Z
  Quando consulta GET /api/v1/fornecimentos
  Então a resposta é 401 com codigo "TOKEN_EXPIRADO"
  Dado o mesmo token e o relógio em 2026-10-26T13:59:59Z
  Quando consulta GET /api/v1/fornecimentos
  Então a resposta é 200

# CA-48
Cenário: Emissor e audiência do token
  Dado tokens de "BUYER", cada um com um problema: iss "falsificador"; aud "outro-sistema"; sem iss; sem aud
  Quando cada um consulta GET /api/v1/fornecimentos
  Então cada resposta é 401 com codigo "TOKEN_INVALIDO"
  Dado um token de "BUYER" com aud ["b2b-platform", "outro-sistema"]
  Quando consulta GET /api/v1/fornecimentos
  Então a resposta é 200

# CA-49
Cenário: Token sem empresa ou sem escopo selecionado
  Dado tokens válidos, cada um sem contexto: sem tenant_id e sem active_scope (token do login); tenant_id ""; sem active_scope
  Quando cada um envia POST /api/v1/fornecimentos com um corpo válido
  Então cada resposta é 403 com codigo "CONTEXTO_NAO_SELECIONADO"
  E nenhum fornecimento é gravado e nenhuma mensagem é publicada
  Dado um token sem tenant_id e sem active_scope, com exp igual a 2026-10-26T14:00:00Z
  Quando consulta GET /api/v1/fornecimentos
  Então a resposta é 401 com codigo "TOKEN_EXPIRADO"

# CA-50
Cenário: Serviço de chaves indisponível
  Dado uma porta chaves_publicas cuja obter lança exceção
  Quando envia POST /api/v1/fornecimentos com um corpo válido e um token de "SUPPLIER"
  Então a resposta é 503 com codigo "DEPENDENCIA_INDISPONIVEL"
  E nenhum fornecimento é gravado e nenhuma mensagem é publicada

# CA-59
Cenário: Token de visão de grupo econômico
  Dado o fornecimento "FORN-1" com disponível 70 e o "FORN-2" com disponível 0, ambos da empresa "EMP-34"
  E um token de "BUYER" com view_mode "MACRO_GROUP", tenant_id nulo e allowed_tenants ["EMP-34", "EMP-35"]
  Quando GET /api/v1/fornecimentos/FORN-1 e GET /api/v1/fornecimentos são enviados com esse token
  Então as respostas são 200 e a lista traz só "FORN-1"
  Quando POST /api/v1/fornecimentos e PATCH /api/v1/fornecimentos/FORN-1 são enviados com o mesmo token em escopo "SUPPLIER"
  Então as respostas são 403 com codigo "CONTEXTO_DE_GRUPO_NAO_PERMITIDO" e title "Contexto de Grupo Não Permitido"
  E nenhuma mensagem é publicada e o saldo de "FORN-1" continua 70

# CA-60
Cenário: Ofertas zeradas na visão de grupo e token de grupo inválido
  Dado o fornecimento "FORN-1" com disponível 0 da empresa "EMP-34" e o "FORN-2" com disponível 0 da empresa "EMP-99"
  Quando GET /api/v1/fornecimentos é enviado com token "MACRO_GROUP" de "SUPPLIER" e allowed_tenants ["EMP-34", "EMP-35"]
  Então a lista traz só "FORN-1"
  Quando allowed_tenants é ["EMP-35"]
  Então a lista é vazia
  Quando allowed_tenants é vazio, ausente, texto, [""] ou [3]
  Então a resposta é 401 com codigo "TOKEN_INVALIDO"
  Quando o token tem view_mode "NONE" e tenant_id nulo
  Então a resposta é 403 com codigo "CONTEXTO_NAO_SELECIONADO"
```

### RF-10 — Alterar e encerrar a oferta
- **Prioridade:** Must
- **Enunciado (EARS):** Quando o fornecedor dono enviar uma alteração válida para a API-07, o serviço deve repor a quantidade, mudar o preço de todo o estoque da oferta ou encerrá-la zerando o disponível, e publicar os eventos correspondentes.
- **Regras aplicáveis:** RN-11, RN-17, RN-18, RN-19
- **Interface:** API-07, tópicos `estoque_atualizado` e `fornecimento_atualizado`

**Critérios de aceitação**
```gherkin
# CA-53
Cenário: Reposição de quantidade
  Dado o fornecimento FORN-1 (EMP-34, preço 5.5, disponível 70, reservada 30) e o relógio em 2026-10-26T14:05:00Z
  Quando um token de "SUPPLIER" da EMP-34 envia PATCH /api/v1/fornecimentos/FORN-1 com {"repor": 50} e X-Correlation-Id "corr-repor"
  Então a resposta é 200 com quantidade_disponivel 120, quantidade_reservada 30, preco 5.5 e atualizado_em "2026-10-26T14:05:00Z"
  E exatamente 1 mensagem é publicada em "estoque_atualizado", com key "FORN-1", correlationId "corr-repor" e payload operacao "REPOSICAO", quantidadeMovimentada 50, quantidadeDisponivel 120, quantidadeReservada 30 e pedidoId null
  E exatamente 1 mensagem é publicada em "fornecimento_atualizado", com key "FORN-1" e quantidadeDisponivel 120

# CA-54
Cenário: Mudança de preço vale para todo o estoque da oferta
  Dado o fornecimento FORN-1 (EMP-34, preço 5.5, disponível 5)
  Quando o fornecedor envia PATCH com {"preco": 12}
  Então a resposta é 200 com preco 12 e quantidade_disponivel 5
  E nenhuma mensagem é publicada em "estoque_atualizado" e 1 em "fornecimento_atualizado", com preco 12, quantidadeDisponivel 5 e atualizadoPor {"empresaId": "EMP-34", "usuarioId": "USR-7"}
  Quando envia PATCH com {"preco": 0, "repor": 5}
  Então a resposta é 200 com preco 0 e quantidade_disponivel 10, com 1 mensagem REPOSICAO e mais 1 fornecimento_atualizado

# CA-55
Cenário: Encerramento mantém a reserva e tira a oferta da vitrine
  Dado o fornecimento FORN-1 (EMP-34, disponível 70, reservada 30)
  Quando o fornecedor envia PATCH com {"encerrar": true}
  Então a resposta é 200 com quantidade_disponivel 0 e quantidade_reservada 30
  E é publicada 1 mensagem em "estoque_atualizado" com operacao "ENCERRAMENTO" e quantidadeMovimentada 70, e 1 em "fornecimento_atualizado"
  E GET /api/v1/fornecimentos com token de "BUYER" tem total 0
  Quando o fornecedor envia o mesmo PATCH de novo
  Então a resposta é 200 e nenhuma mensagem é publicada

# CA-56
Cenário: Corpo inválido na alteração (partição de equivalência)
  Dado o fornecimento FORN-1 (EMP-34, preço 5.5, disponível 70)
  Quando o fornecedor envia PATCH com cada corpo: {}, {"preco": -1}, {"preco": 1.234}, {"repor": 0}, {"repor": "5"}, {"repor": 10000000000}, {"encerrar": false}, {"encerrar": true, "preco": 5}, {"encerrar": true, "repor": 5} e ["x"]
  Então cada resposta é 422 com codigo "DADOS_INVALIDOS"
  E o fornecimento continua com preço 5.5 e disponível 70, e nenhuma mensagem é publicada

# CA-57
Cenário: Permissões e fornecimento inexistente na alteração
  Dado o fornecimento FORN-1 da EMP-34
  Quando um token de "BUYER" envia PATCH com {"repor": 1}
  Então a resposta é 403 com codigo "PERFIL_NAO_PERMITIDO"
  Quando um token de "SUPPLIER" da EMP-99 envia o mesmo PATCH
  Então a resposta é 403 com codigo "FORNECIMENTO_DE_OUTRA_EMPRESA"
  Quando o fornecedor da EMP-34 envia o PATCH para FORN-X
  Então a resposta é 404 com codigo "FORNECIMENTO_NAO_ENCONTRADO"
  E o FORN-1 continua com disponível 70 e nenhuma mensagem é publicada
```

### RF-09 — Propagar o identificador de correlação
- **Prioridade:** Should
- **Enunciado (EARS):** O serviço deve devolver o correlation id no cabeçalho `X-Correlation-Id` de toda resposta, no campo `correlationId` de todo erro, e repassá-lo no `correlationId` de todo evento publicado, inclusive os publicados por handlers.
- **Regras aplicáveis:** RN-12
- **Interface:** todas

**Critérios de aceitação**
```gherkin
# CA-35
Cenário: Correlation id na API
  Quando GET /api/v1/fornecimentos/FORN-X é enviado com um token de "BUYER" e X-Correlation-Id "corr-404"
  Então a resposta é 404, tem o cabeçalho X-Correlation-Id "corr-404" e o corpo tem correlationId "corr-404"
  Quando GET /health é enviado sem X-Correlation-Id
  Então a resposta tem o cabeçalho X-Correlation-Id com um UUID4 novo

# CA-36
Cenário: Correlation id ausente no evento consumido
  Dado o fornecimento FORN-1 com 100/0
  Quando o handler recebe pedido_criado válido para PED-8 com quantidade 10 e sem o campo correlationId
  Então a mensagem publicada em "estoque_atualizado" tem correlationId UUID4
```

### RF-10 — Saúde, prontidão e métricas
- **Prioridade:** Must
- **Enunciado (EARS):** O serviço deve responder às API-01, API-02 e API-03 sem autenticação, conforme o §7.2.
- **Regras aplicáveis:** —
- **Interface:** API-01, API-02, API-03

**Critérios de aceitação**
```gherkin
# CA-37
Cenário: Saúde e prontidão
  Quando GET /health é enviado sem token
  Então a resposta é 200 com status "UP", service "fornecimentos-service" e timestamp "2026-10-26T14:00:00Z"
  Quando GET /health/ready é enviado com repositório e barramento disponíveis
  Então a resposta é 200 com status "READY"

# CA-38
Cenário: Dependência indisponível
  Dado um repositório cujo disponivel() retorna False
  Quando GET /health/ready é enviado
  Então a resposta é 503 com codigo "DEPENDENCIA_INDISPONIVEL"

# CA-39
Cenário: Métricas Prometheus por rota e latência (RNF-31)
  Dado uma aplicação nova e o produto PROD-1 conhecido
  Quando são feitas 1 requisição do CA-01 (201) e 2 do CA-08 (404)
  Então GET /metrics contém http_requests_total{service="fornecimentos-service",method="POST",path="/api/v1/fornecimentos",status_code="201"} 1 e http_requests_total{service="fornecimentos-service",method="GET",path="/api/v1/fornecimentos/{fornecimento_id}",status_code="404"} 2
  E contém o histograma http_request_duration_seconds (_bucket, _sum e _count) usando o template da rota, sem o identificador bruto do recurso
```

## 9. Regras de negócio

| ID | Regra | Exemplo concreto |
|---|---|---|
| RN-01 | Os perfis `SUPPLIER` e `TENANT_ADMIN` cadastram fornecimentos; o `TENANT_ADMIN` administra a própria empresa e pode tudo o que ela pode (professor, 26/11/2026). `BUYER` e `CARRIER` → 403 `PERFIL_NAO_PERMITIDO`. | Token de comprador em POST → 403; `TENANT_ADMIN` em POST → 201. |
| RN-02 | Corpo do cadastro: objeto JSON; `produto_id` string texto preenchido; `preco` número JSON (não booleano, não string) ≥ 0, ≤ 9999999999.99 e com no máximo 2 casas decimais; `quantidade_disponivel` número JSON ≥ 0, ≤ 9999999999.99 e com no máximo 2 casas decimais; `origem` objeto no formato do glossário (Origem). Violação, campo ausente, tipo errado, corpo não-objeto ou JSON malformado → 422 `DADOS_INVALIDOS`. Campos desconhecidos são ignorados. Casas decimais são contadas em `Decimal(str(valor))`. | `"preco": 5.555` → 422; `"preco": 0.07` e `"preco": 0` → aceitos; `"origem": {"cidade": "Goiânia", "uf": "go"}` → 422. |
| RN-03 | O `produto_id` precisa existir como produto de referência; senão → 422 `PRODUTO_INEXISTENTE`. A `unidade` do fornecimento é copiada do produto de referência. | PROD-X desconhecido → 422. |
| RN-04 | Requisição recusada (qualquer 4xx ou 5xx) não grava nada e não publica evento. | 403 → nenhuma mensagem. |
| RN-05 | Consulta e listagem: perfis `BUYER`, `SUPPLIER` e `TENANT_ADMIN`; `CARRIER` → 403 `PERFIL_NAO_PERMITIDO`. `fornecimento_id` inexistente → 404 `FORNECIMENTO_NAO_ENCONTRADO`. | Transportadora em GET → 403. |
| RN-06 | Paginação: `page` inteiro ≥ 1 (padrão 1); `size` inteiro de 1 a 100 (padrão 10); fora disso → 422 `PAGINACAO_INVALIDA`. `offset = (page − 1) × size`. | `size=101` → 422. |
| RN-07 | `produto_cadastrado` válido exige `payload.produtoId`, `payload.nome`, `payload.unidade` e `payload.tipoTransporte` como texto preenchido e `timestamp` como instante válido. Se o `produtoId` já for conhecido, a mensagem é ignorada (não sobrescreve, não publica). | 2ª mensagem para PROD-1 com outra unidade → unidade mantida. |
| RN-08 | Idempotência por `eventId`: depois que uma mensagem válida é processada, o `eventId` é registrado na mesma transação das alterações. Mensagem válida com `eventId` já registrado é ignorada sem publicar. A validação (RN-09) vem **antes** da verificação de `eventId`. | Mesmo `pedido_criado` duas vezes → 1 reserva. |
| RN-09 | Mensagem consumida é inválida se: não for objeto; faltar `eventId` como texto preenchido; faltar `payload` ou ele não for objeto; faltar campo obrigatório do payload ou ele tiver tipo ou valor inválido (RN-07, RN-13, RN-15). Mensagem inválida não altera estado, não registra `eventId` e é publicada em `fornecimentos.dlt` (formato do §7.4, `stackTrace` `""`). Exceção lançada pelo repositório durante o processamento: a transação é desfeita, o `eventId` não é registrado e a mensagem é publicada em `fornecimentos.dlt` com o *traceback* em `stackTrace`. O handler nunca propaga exceção. | Quantidade 0 → DLT. |
| RN-10 | `fornecimento_id` (UUID4), `fornecedor_id` (claim `tenant_id`), `criado_por_usuario_id` (claim `sub`), `criado_em` e `atualizado_em` (`clock.now()`) são definidos pelo serviço; valores enviados no corpo para esses campos são ignorados. `quantidade_reservada` começa em 0. | Corpo com `fornecedor_id` "EMP-99" e token de "EMP-34" → gravado "EMP-34". |
| RN-11 | Toda mudança de quantidade usa `aplicar_movimento` (§5.1). Nenhuma quantidade fica negativa. | Reservar 80 com 70 disponível → `aplicar_movimento` retorna `None`. |
| RN-12 | Nenhum evento, resposta ou log contém o token. Eventos identificam quem agiu só por `empresaId` e `usuarioId`. O correlation id é repassado conforme o glossário. | — |
| RN-13 | `pedido_criado` válido exige `payload.pedidoId`, `payload.fornecimentoId`, `payload.produtoId`, `payload.fornecedorId` e `payload.status` como texto preenchido, e `payload.quantidade` como número JSON (não booleano) > 0 com no máximo 2 casas decimais. Os demais campos são ignorados. | Sem `fornecimentoId` → DLT. |
| RN-14 | Reserva (§6.2): se já existe reserva para o par (`pedidoId`, `fornecimentoId`), em qualquer situação, nada muda e nada é publicado. Se não existe: com `aplicar_movimento(-q, +q)` bem-sucedido, grava a reserva `RESERVADA` e publica `estoque_atualizado` (`RESERVA`); se o fornecimento não existe ou o saldo é insuficiente, não grava reserva e publica `reserva_estoque_recusada`. | FORN-1 100/0, pedido de 30 → 70/30. |
| RN-15 | `pedido_atualizado` válido exige `payload.pedidoId`, `payload.fornecimentoId` e `payload.status` como texto preenchido. | Sem `status` → DLT. |
| RN-16 | Liberação e baixa (§6.2): com reserva `RESERVADA` de quantidade q, `CANCELADO` aplica `(+q, −q)` e muda para `LIBERADA`; `VENDA_CONCLUIDA` aplica `(0, −q)` e muda para `BAIXADA`; as duas publicam `estoque_atualizado`. Sem reserva, `CANCELADO` grava reserva `CANCELADA_SEM_RESERVA` com quantidade 0. Nos demais casos, nada muda e nada é publicado. Em todos os casos válidos, o `eventId` é registrado. | PED-1 RESERVADA 30 + CANCELADO → 100/0. |
| RN-17 | Alteração da oferta (API-07): só escopos `SUPPLIER` e `TENANT_ADMIN` (senão 403 `PERFIL_NAO_PERMITIDO`) e só o fornecedor dono (`fornecedor_id` igual ao claim `tenant_id`; senão 403 `FORNECIMENTO_DE_OUTRA_EMPRESA`). Corpo: ver API-07; violação, nenhum dos três campos, `encerrar` diferente de `true` ou combinado com outro campo → 422 `DADOS_INVALIDOS`. Reposição que levaria o disponível acima de 9999999999.99 → 422. | `{"encerrar": true, "preco": 5}` → 422. |
| RN-18 | Vitrine: na API-06, a oferta com `quantidade_disponivel` 0 ou com `preco` 0 não aparece, salvo para o próprio fornecedor (escopo `SUPPLIER` ou `TENANT_ADMIN` e `fornecedor_id` igual ao `tenant_id` ou, no token de visão de grupo econômico, contido em `allowed_tenants`). A API-05 mostra qualquer oferta. | Oferta encerrada ou com preço 0 some da lista do comprador (o preço 0 pelo professor, 26/11/2026). |
| RN-19 | Efeitos da API-07, numa única transação: `preco` → `alterar_preco`; `repor` q → `aplicar_movimento(+q, 0)` e `estoque_atualizado` com `REPOSICAO` e `quantidadeMovimentada` q; `encerrar` → `zerar_disponivel` e, se havia disponível maior que zero, `estoque_atualizado` com `ENCERRAMENTO` e `quantidadeMovimentada` igual ao que havia. A reserva existente continua. Se houve mudança de preço ou de quantidade, publica também `fornecimento_atualizado`. Encerrar oferta já zerada responde 200 e não publica nada. Os eventos saem depois da transação, com o correlation id da requisição. | Encerrar com 70 disponíveis e 30 reservados → 0 e 30, `ENCERRAMENTO` 70. |
| RN-20 | `produto_atualizado` válido exige os mesmos campos do RN-07; atualiza a cópia local só se o `timestamp` for mais novo que o último aplicado (`versao_evento`), mantendo `ativo`. `produto_excluido` válido exige `payload.produtoId` e `timestamp`; põe `ativo = False` se o `timestamp` for igual ou mais novo que o último aplicado. Exclusão de produto desconhecido cria a cópia já inativa, para que um `produto_cadastrado` atrasado não o reative. Produto inativo no cadastro de fornecimento → 422 `PRODUTO_INEXISTENTE`. | `produto_atualizado` mais antigo → ignorado. |

## 10. Catálogo de erros

Formato único de erro (RFC 7807, exigido pelo kit de infraestrutura; a RFC 9457, citada pelo grupo de Autenticação, substitui a 7807 com o mesmo formato), com `Content-Type: application/problem+json`:
```json
{
  "type": "https://portal-b2b.corp/erros/fornecimento-nao-encontrado",
  "title": "Fornecimento Não Encontrado",
  "status": 404,
  "detail": "Fornecimento FORN-X não cadastrado.",
  "instance": "/api/v1/fornecimentos/FORN-X",
  "codigo": "FORNECIMENTO_NAO_ENCONTRADO",
  "correlationId": "corr-404",
  "timestamp": "2026-10-26T14:00:00Z"
}
```
`type` é `https://portal-b2b.corp/erros/` seguido do `codigo` em minúsculas com `_` trocado por `-`. `title` é o da tabela abaixo. `detail` é texto livre, não vazio, em português. `instance` é o caminho da requisição, sem parâmetros de consulta. `timestamp` é `clock.now()`.

| Código | HTTP | Title | Quando ocorre |
|---|---|---|---|
| TOKEN_AUSENTE | 401 | Não Autenticado | §7.1, item 1. |
| TOKEN_INVALIDO | 401 | Token Inválido | §7.1, item 2. |
| TOKEN_EXPIRADO | 401 | Token Expirado | §7.1, item 3. |
| CONTEXTO_NAO_SELECIONADO | 403 | Contexto Não Selecionado | §7.1, item 5. |
| CONTEXTO_DE_GRUPO_NAO_PERMITIDO | 403 | Contexto de Grupo Não Permitido | §7.1, item 4. |
| PERFIL_NAO_PERMITIDO | 403 | Acesso Negado | RN-01, RN-05, RN-17. |
| FORNECIMENTO_DE_OUTRA_EMPRESA | 403 | Fornecimento de Outra Empresa | RN-17. |
| FORNECIMENTO_NAO_ENCONTRADO | 404 | Fornecimento Não Encontrado | RN-05. |
| ROTA_NAO_ENCONTRADA | 404 | Rota Não Encontrada | Rota inexistente. |
| METODO_NAO_PERMITIDO | 405 | Método Não Permitido | Método não aceito pela rota. |
| DADOS_INVALIDOS | 422 | Dados Inválidos | RN-02. |
| PRODUTO_INEXISTENTE | 422 | Produto Inexistente | RN-03, RN-20 (produto excluído). |
| PAGINACAO_INVALIDA | 422 | Paginação Inválida | RN-06. |
| ERRO_INTERNO | 500 | Erro Interno | Exceção não prevista na API, inclusive do repositório. O `detail` não expõe a mensagem da exceção. |
| DEPENDENCIA_INDISPONIVEL | 503 | Dependência Indisponível | API-02 com dependência indisponível; §7.1, item 2 (serviço de chaves indisponível). |

Respostas fora do catálogo: nenhuma. A documentação automática do framework (`/docs`, `/openapi.json`) permanece habilitada e não faz parte da avaliação.

**Ordem de verificação:** quando mais de um erro se aplica, retorna-se o primeiro da lista. A validação do corpo e dos parâmetros **não** pode ocorrer antes das verificações 1 a 6 (leia o corpo bruto e valide manualmente):
1. ROTA_NAO_ENCONTRADA / METODO_NAO_PERMITIDO
2. TOKEN_AUSENTE
3. TOKEN_INVALIDO / DEPENDENCIA_INDISPONIVEL (serviço de chaves)
4. TOKEN_EXPIRADO
5. CONTEXTO_NAO_SELECIONADO / CONTEXTO_DE_GRUPO_NAO_PERMITIDO
6. PERFIL_NAO_PERMITIDO
7. DADOS_INVALIDOS / PAGINACAO_INVALIDA
8. PRODUTO_INEXISTENTE / FORNECIMENTO_NAO_ENCONTRADO
9. FORNECIMENTO_DE_OUTRA_EMPRESA
10. ERRO_INTERNO

## 11. Requisitos não funcionais

| ID | Característica (ISO/IEC 25010) | Requisito | Métrica e limiar | Verificação |
|---|---|---|---|---|
| RNF-01 | Interoperabilidade | Formato único de erro. | 100% das respostas 4xx e 5xx no formato do §10, com os 8 campos preenchidos. | CA-40 |
| RNF-02 | Adequação funcional — exatidão | Aritmética decimal exata com `Decimal`. | Fornecimento com 0.3 disponível e três reservas de 0.1: as três aceitas e saldo final 0. Preço 0.07 aceito e devolvido como 0.07. | CA-41 |
| RNF-03 | Confiabilidade — integridade sob concorrência | Saldo nunca negativo com pedidos simultâneos. | 20 mensagens `pedido_criado` de 1 unidade, entregues por 20 threads ao mesmo tempo, para um fornecimento com 10: exatamente 10 reservas e 10 recusas; saldo final 0/10. | CA-42 |
| RNF-04 | Eficiência de desempenho | Processamento em processo. | 300 mensagens `pedido_criado` de 1 unidade processadas em sequência em menos de 3 s; 500 requisições GET /api/v1/fornecimentos?size=100 em menos de 5 s. A meta da plataforma (kit, seção 10.2) é verificada pelo Grupo de Teste com k6. | CA-43 |
| RNF-05 | Manutenibilidade — modularidade | Sem estado de negócio fora do repositório. | Duas aplicações com o mesmo repositório veem os mesmos fornecimentos; com repositórios diferentes, não. | CA-44 |
| RNF-06 | Portabilidade | Somente dependências permitidas (§5). | Nenhum `import` fora da biblioteca padrão, `fastapi`, `pydantic`, `starlette`, `jwt` ou `app`. | CA-45 |
| RNF-07 | Confiabilidade — ordenação | Envelope e chave de partição corretos. | 100% das mensagens com `key` conforme o §7.4, `aggregateId == key`, `eventId` UUID4 único, `eventType` igual ao tópico, `eventVersion` "1.0", `source` "fornecimentos-service" e `timestamp` igual ao relógio. | CA-46 |
| RNF-08 | Segurança — confidencialidade | Token nunca sai do serviço. | 0 ocorrências da string do token nas mensagens publicadas e nos logs do CA-01. | CA-47 |

```gherkin
# CA-40
Cenário: Formato de erro, inclusive para rota e método fora do contrato
  Quando GET /api/v1/inexistente é enviado com um token de "BUYER"
  Então a resposta é 404 com codigo "ROTA_NAO_ENCONTRADA"
  Quando DELETE /api/v1/fornecimentos/FORN-1 é enviado com um token de "SUPPLIER"
  Então a resposta é 405 com codigo "METODO_NAO_PERMITIDO"
  E para cada resposta 4xx e 5xx produzida por este e pelos demais cenários de erro deste documento
  Então o Content-Type é "application/problem+json" e o corpo tem type, title, status, detail, instance, codigo, correlationId e timestamp, todos não vazios, status igual ao código HTTP e type igual a "https://portal-b2b.corp/erros/" seguido do codigo em minúsculas com "_" trocado por "-"

# CA-41
Cenário: Exatidão decimal (falha com float)
  Dado o produto PROD-1 conhecido e um fornecimento criado com quantidade_disponivel 0.3 e preco 0.07
  Então a resposta do cadastro tem preco 0.07
  Quando o handler recebe três pedido_criado válidos para esse fornecimento, de pedidos diferentes, cada um com quantidade 0.1
  Então são publicadas 3 mensagens em "estoque_atualizado" com operacao "RESERVA"
  E o fornecimento fica com quantidade_disponivel 0 e quantidade_reservada 0.3

# CA-42
Cenário: Concorrência
  Dado o fornecimento FORN-1 com 10/0
  Quando 20 threads entregam ao mesmo tempo 20 mensagens pedido_criado válidas, de PED-C01 a PED-C20, cada uma com quantidade 1 para FORN-1
  Então são publicadas exatamente 10 mensagens em "estoque_atualizado" e 10 em "reserva_estoque_recusada"
  E o fornecimento fica com 0/10

# CA-43
Cenário: Desempenho
  Dado o fornecimento FORN-1 com 1000/0
  Quando 300 mensagens pedido_criado válidas de quantidade 1, de pedidos diferentes, são entregues em sequência
  Então o tempo total é inferior a 3 segundos e o fornecimento fica com 700/300
  E 500 requisições GET /api/v1/fornecimentos?size=100 em sequência, com 100 fornecimentos gravados, terminam em menos de 5 segundos, todas com 200

# CA-44
Cenário: Estado somente no repositório
  Dado duas aplicações criadas por create_app com o mesmo repositório
  Quando um fornecimento é cadastrado pela primeira
  Então a segunda retorna 200 para GET /api/v1/fornecimentos/{fornecimento_id}
  Dado duas aplicações criadas com repositórios diferentes
  Quando um fornecimento é cadastrado pela primeira
  Então a segunda retorna 404

# CA-45
Cenário: Dependências
  Ao inspecionar todos os arquivos .py do pacote app
  Então só há imports da biblioteca padrão, fastapi, pydantic, starlette, jwt ou do próprio app

# CA-46
Cenário: Envelope e chave de partição
  Quando os cenários CA-12, CA-17, CA-20 e CA-23 são executados
  Então toda mensagem publicada tem key conforme o §7.4, aggregateId igual à key, eventId UUID4 distinto das demais, eventType igual ao tópico, eventVersion "1.0", source "fornecimentos-service" e timestamp igual ao relógio

# CA-47
Cenário: Token não vaza
  Quando o CA-01 é executado capturando os logs
  Então a string do token não aparece em nenhuma mensagem publicada nem em nenhum registro de log
```

## 12. Matriz de rastreabilidade

| Requisito | Regras | Interfaces | Critérios de aceitação |
|---|---|---|---|
| RF-01 | RN-01, RN-02, RN-03, RN-04, RN-10 | API-04, `fornecimento_criado` | CA-01 a CA-06, CA-51, CA-63 |
| RF-02 | RN-05, RN-06 | API-05 | CA-07 a CA-09 |
| RF-03 | RN-05, RN-06, RN-18 | API-06 | CA-10, CA-11, CA-52, CA-60, CA-63 |
| RF-04 | RN-04, RN-12 | `fornecimento_criado` | CA-12, CA-13, CA-61 |
| RF-05 | RN-07, RN-08, RN-09, RN-20 | `produto_cadastrado`, `produto_atualizado`, `produto_excluido`, `fornecimentos.dlt` | CA-14 a CA-16, CA-58, CA-62 |
| RF-06 | RN-08, RN-09, RN-11, RN-13, RN-14 | `pedido_criado`, `estoque_atualizado`, `reserva_estoque_recusada`, `fornecimentos.dlt` | CA-17 a CA-26 |
| RF-07 | RN-08, RN-09, RN-11, RN-15, RN-16 | `pedido_atualizado`, `estoque_atualizado`, `fornecimentos.dlt` | CA-27 a CA-30 |
| RF-08 | RN-01, RN-04, RN-05 | API-04 a API-07 | CA-31 a CA-34, CA-48 a CA-50, CA-59, CA-60 |
| RF-09 | RN-12 | todas | CA-35, CA-36 |
| RF-10 | RN-11, RN-17, RN-18, RN-19 | API-07, `estoque_atualizado`, `fornecimento_atualizado` | CA-53 a CA-57 |
| RF-10 | — | API-01 a API-03 | CA-37 a CA-39 |
| RNF-01 a RNF-08 | — | todas | CA-40 a CA-47 |

Exceções justificadas à regra de um cenário de erro por RF: nenhuma. Atributos da entidade Fornecimento (§6.1) e campos da resposta da API-04 são idênticos. O payload de `fornecimento_criado` usa nomes em camelCase e não leva `quantidade_reservada` nem `atualizado_em` (mapeamento no §7.4). As entidades ProdutoReferencia e Reserva não são expostas pela API; são observáveis pelos efeitos descritos nos CAs.

## 13. Premissas, decisões e questões em aberto

| ID | Tipo | Descrição | Decisão |
|---|---|---|---|
| Q-01 | Decisão | Validação do token e nomes dos claims (P-04, P-33). | No serviço, com RS256 e a chave pública do `kid` obtida pela porta `ChavesPublicas` (JWKS do serviço de Autenticação). Claims `sub`, `tenant_id` e `active_scope`, como definido pelo grupo de Autenticação na issue #2 (2026-11-09). Substitui o HS256 com chave compartilhada do kit, que permitia a qualquer serviço emitir tokens. Versão 1.4: `iss` (`identity-service`) e `aud` (`b2b-platform`) conferidos, token sem contexto → 403 `CONTEXTO_NAO_SELECIONADO` e serviço de chaves indisponível → 503, alinhado ao grupo de Logística, que leu o código do Identity-Service (F12 do Documento de Requisitos). |
| Q-15 | Decisão | Nomes dos campos de erro: o grupo de Autenticação usa `code` e `correlation_id` (RFC 9457); o kit usa `correlationId`; esta ESP usa `codigo` e `correlationId`. | Mantidos `codigo` e `correlationId` até a turma definir um padrão único (pergunta feita na issue #2). Se mudar, esta ESP muda de versão. |
| Q-02 | Decisão | Persistência em memória (como no exemplo ESP-NEG-001) ou banco. | Porta `RepositorioFornecimentos` (§5.1). O Grupo de Teste injeta uma implementação em memória; em produção, o adaptador usa o schema `fornecimentos` do PostgreSQL com o DDL proposto em `docs/banco/`. |
| Q-03 | Decisão | Como garantir que reservas simultâneas não deixem o saldo negativo, inclusive entre duas instâncias do serviço. | `aplicar_movimento` condicional e atômico (§5.1), equivalente ao `UPDATE` condicional testado em PostgreSQL 16 (teste T11 da proposta de DDL). |
| Q-04 | Decisão | Valores dos status de cancelamento e venda concluída em `pedido_atualizado` (P-02). | `"CANCELADO"` e `"VENDA_CONCLUIDA"`. Se o grupo de Pedidos definir outros valores, esta ESP muda de versão. |
| Q-05 | Decisão | `pedido_criado` sem `fornecimentoId`, como no exemplo do guia do kit (P-02). | Mensagem inválida → DLT (RN-13). O pedido ao grupo de Pedidos está no Contrato de Eventos. |
| Q-06 | Decisão | Como avisar Pedidos quando falta estoque (P-16). | Tópico `reserva_estoque_recusada`. A criação do tópico no cluster foi pedida ao grupo de Infraestrutura (issue #12). |
| Q-07 | Decisão | Cancelamento que chega antes da criação do pedido (tópicos diferentes não garantem ordem). | Reserva `CANCELADA_SEM_RESERVA`; a criação posterior é ignorada (§6.2, CA-29). |
| Q-08 | Decisão | Venda concluída sem reserva. | Ignorada e não registrada como reserva. Na prática não ocorre, porque a venda é concluída muito depois da criação do pedido. |
| Q-09 | Decisão | Comparar `fornecedorId` e `produtoId` do pedido com os do fornecimento. | Não comparar (§3.2). |
| Q-10 | Decisão | Quem consulta e quem cadastra ofertas (P-07). | Consultam `BUYER`, `SUPPLIER` e `TENANT_ADMIN`; `CARRIER` não. Cadastram e alteram `SUPPLIER` e, desde a versão 2.4, `TENANT_ADMIN` (resposta do professor em 26/11/2026: o administrador controla tudo da própria empresa). |
| Q-11 | Decisão | Valores monetários em JSON: string (exemplo do Grupo de Teste) ou número (kit e Contrato de Eventos). | Número JSON, convertido para `Decimal` com `Decimal(str(valor))`. Mantém o padrão do kit usado pelos outros grupos e evita erro de arredondamento nas contas (CA-41). |
| Q-12 | Decisão | Novas tentativas com espera (1, 2 e 4 s) antes da DLT, previstas no kit. | Responsabilidade do adaptador de consumo. O handler envia à DLT na primeira falha (`failedAtAttempt` 1). |
| Q-13 | Decisão | Falha de `publish`. | Fora do escopo; o adaptador real grava o evento numa tabela de outbox e o publica depois (ADR-010). |
| Q-14 | Premissa | Momento em que o pedido é criado (P-29). | Definido pelo professor em 2026-11-12: na abertura do leilão ou da negociação, antes do fechamento. O serviço reserva quando receber `pedido_criado`; o `compradorId` pode vir vazio até o leilão fechar e não é usado pelo serviço. Esta ESP não muda de comportamento. |
| Q-16 | Decisão | Formato da origem (P-05). O kit guardava texto livre; a Logística pediu cidade e UF para usar como ponto de coleta (2026-11-10). | Objeto com `cidade` e `uf` (glossário), no mesmo formato do campo `origem` que a Logística propôs para o `pedido_criado`. UF validada contra a lista do IBGE. |
| Q-17 | Decisão | Alteração e encerramento de oferta (P-11, respondida pelo professor em aula, F16 do Documento de Requisitos). | Reposição, mudança de preço e encerramento pela API-07 (RN-17 a RN-19). O novo preço vale para todo o estoque, como no exemplo do professor. O encerramento zera só o disponível: a quantidade reservada para pedidos em andamento continua. Se um desses pedidos for cancelado depois, a quantidade volta ao disponível e a oferta reaparece na vitrine; o fornecedor pode encerrar de novo. |
| Q-18 | Decisão | Preço e quantidade zero (P-21; o trecho sobre preço zero com estoque está truncado na transcrição). | Zero é aceito no cadastro e na alteração (RN-02). A vitrine esconde dos compradores a oferta com disponível zero ou com preço zero (RN-18, desde a versão 2.4), o que o professor confirmou em 10/12/2026. |
| Q-19 | Decisão | Tópico da alteração de oferta (P-37). | `fornecimento_atualizado`, ainda não criado no kit. O Redpanda do kit em modo `dev-container` cria o tópico na primeira publicação, com 1 partição; a criação com 3 partições foi pedida à Infraestrutura. |
| Q-20 | Decisão | Token de visão de grupo econômico (`MACRO_GROUP`, issue #33). | Aceito nas consultas; recusado com 403 `CONTEXTO_DE_GRUPO_NAO_PERMITIDO` em cadastro, alteração e exclusão (§7.1, item 4). Regra aprovada pelo grupo de Autenticação em 2026-11-18. |
| Q-21 | Premissa | Revogação do token (issue #34). O serviço valida o token sem consultar o serviço de Autenticação, que só aplica logout e bloqueio na própria lista de revogação. | Aceito: depois de logout, suspensão do usuário ou bloqueio da empresa, o token continua aceito até o `exp`, no máximo 15 minutos. O grupo de Autenticação confirmou que esse é o comportamento esperado e indicou, para casos críticos, o consumo de `tenant_bloqueado` e `usuario_bloqueado`. Os tópicos existem no kit desde o commit `90085b3` (23/11/2026); o consumo depende de decisão do grupo. |
| Q-22 | Decisão | Grupo econômico no `fornecimento_criado` (issue #35), para Mercado e Negociação/Leilão aplicarem a trava de auto-negociação. | Campo opcional `grupoId`, do claim `group_id`. Não é guardado no fornecimento, porque nenhuma operação do serviço o lê. Mudança compatível no contrato (versão 2.2). |

### 13.1 Casos de borda obrigatórios

| Caso de borda | Decisão |
|---|---|
| String vazia ou só com espaços em campos obrigatórios | Inválida. Na API → 422 `DADOS_INVALIDOS`; em mensagem consumida → DLT. Strings válidas da API são gravadas depois de `strip()`. |
| Cabeçalho opcional presente porém vazio | `X-Correlation-Id` vazio ou só com espaços equivale a ausente. `Authorization` vazio → `TOKEN_AUSENTE`. |
| Mensagem duplicada **e** inválida (qual regra vence: duplicidade ou validação?) | Validação vence: vai para a DLT todas as vezes (RN-08, CA-25). |
| Campo de chave/ID com tipo inesperado (ex.: número no lugar de string) | Na API → 422 `DADOS_INVALIDOS`. Em mensagem consumida → DLT. Na chave da DLT, `aggregateId` e `eventId` só são usados se forem texto preenchido; senão `"desconhecido"`. |
| Data/hora sem fuso horário | `clock.now()` sem fuso é tratado como UTC. `timestamp` de `produto_cadastrado` sem fuso é tratado como UTC; ilegível → DLT. |
| Falha da porta de publicação / banco | Banco na API → 500 `ERRO_INTERNO`, sem publicar. Banco no handler → transação desfeita e DLT com *traceback* (RN-09). Publicação → fora do escopo (Q-13). |
| Rotas e métodos fora do contrato | 404 `ROTA_NAO_ENCONTRADA` e 405 `METODO_NAO_PERMITIDO` no formato do §10. |

## 14. Checklist de prontidão (Definition of Ready) — preenchido pelo QA

- [ ] Nenhum `{{ }}` restante; comentários de orientação removidos.
- [ ] Todo RF tem enunciado EARS, prioridade e CAs de sucesso e erro quando aplicáveis; exceções justificadas na matriz.
- [ ] Todo CA usa valores concretos e resultado observável.
- [ ] Todo código de erro citado em CA existe no §10 e vice-versa.
- [ ] Ordem de verificação de erros definida para cada endpoint.
- [ ] Campos de entidade, projeções de resposta e campos derivados estão mapeados; exemplos JSON respeitam os contratos.
- [ ] Todo tópico citado tem produtor/consumidor, chave e exemplo.
- [ ] Toda dependência externa está modelada como porta (§5.1).
- [ ] Todo RNF tem métrica, limiar e forma de verificação.
- [ ] Matriz de rastreabilidade completa (nenhum RF sem CA, nenhum CA órfão).
- [ ] Não há palavras vagas sem quantificação ("rápido", "adequado", "etc.", "deve tratar erros").
- [ ] Seção 13 sem questões abertas e tabela 13.1 (casos de borda) toda decidida.
- [ ] Comentários `# DECISÃO:` da última geração (se houver) analisados e incorporados como regra.

## 15. Histórico de versões

| Versão | Data | Autor | Mudança |
|---|---|---|---|
| 1.0 | 2026-10-26 | Grupo de Fornecimento e Produtos | Criação a partir do modelo ERS-LLM v1.2 do Grupo de Teste, do Documento de Requisitos v0.4, do Contrato de Eventos v1.0, da proposta de DDL e do kit de infraestrutura. |
| 1.1 | 2026-11-10 | Grupo de Fornecimento e Produtos | Token RS256 validado com a porta `ChavesPublicas` (JWKS do serviço de Autenticação) no lugar de HS256 e `jwt_secret`; claims `tenant_id` e `active_scope`; escopos `SUPPLIER`, `BUYER`, `CARRIER` e `TENANT_ADMIN`; novos casos de token inválido (HS256, kid desconhecido, escopo em minúsculas). Motivo: definições do grupo de Autenticação nas issues #2 e #13. |
| 1.2 | 2026-11-10 | Grupo de Fornecimento e Produtos | `origem` passa de texto livre a objeto com `cidade` e `uf` (glossário, §6.1, RN-02, CA-01, CA-03, CA-05, CA-10, CA-12, Q-16). Mudança incompatível com a versão 1.1 no corpo da API-04, nas respostas e no `fornecimento_criado`. Motivo: pedido do grupo de Logística/Transporte (P-05). Moeda do preço registrada como real (BRL), sem mudança de comportamento (P-15). |
| 1.3 | 2026-11-11 | Grupo de Fornecimento e Produtos | Texto sobre a falha de `publish` ajustado ao outbox implementado no adaptador (ADR-010): o evento é gravado numa tabela e publicado depois. Sem mudança de comportamento nem de critérios de aceitação. |
| 1.4 | 2026-11-12 | Grupo de Fornecimento e Produtos | Token: `iss` e `aud` conferidos (parâmetros opcionais `emissor` e `audiencia` em `create_app`); token sem empresa ou escopo → 403 `CONTEXTO_NAO_SELECIONADO` (§7.1, item 4); serviço de chaves indisponível → 503 `DEPENDENCIA_INDISPONIVEL`. CA-48 a CA-50 novos; o caso "sem tenant_id" saiu do critério de token inválido e passou ao CA-49. Motivo: formato do token do Identity-Service relatado pelo grupo de Logística (F12). |
| 1.5 | 2026-11-12 | Grupo de Fornecimento e Produtos | Q-14 confirmada pelo professor (pedido criado na abertura do leilão ou da negociação; `compradorId` pode vir vazio). Só texto, sem mudança de comportamento nem de critérios. |
| 2.0 | 2026-11-16 | Grupo de Fornecimento e Produtos | Preço e quantidade zero aceitos (RN-02, CA-51; CA-03 ajustado). Vitrine sem ofertas zeradas para compradores (RN-18, CA-52). Alteração e encerramento de oferta (API-07, RF-10, RN-17, RN-19, CA-53 a CA-57) com `fornecimento_atualizado` e as operações `REPOSICAO` e `ENCERRAMENTO` no `estoque_atualizado`. Consumo de `produto_atualizado` e `produto_excluido` (RN-20, CA-58). Novo código `FORNECIMENTO_DE_OUTRA_EMPRESA` (403). Motivo: respostas do professor em aula (F16 do Documento de Requisitos). **Mudanças incompatíveis com a 1.x:** zero passa a ser aceito no cadastro, e a listagem do comprador deixa de mostrar ofertas zeradas. |
| 2.1 | 2026-11-18 | Grupo de Fornecimento e Produtos | Token de visão de grupo econômico (`MACRO_GROUP`): aceito nas consultas, recusado com o novo código 403 `CONTEXTO_DE_GRUPO_NAO_PERMITIDO` em cadastro e alteração; na vitrine, o fornecedor vê as ofertas zeradas das empresas do grupo (§7.1, item 4; RN-18; CA-59, CA-60; Q-20). Campo `grupoId` no `fornecimento_criado` (CA-61, Q-22; CA-12 ajustado). Revogação do token registrada como premissa (Q-21). Motivo: análise do serviço de Autenticação (issues #33, #34 e #35). Mudança compatível. |
| 2.2 | 2026-11-24 | Grupo de Fornecimento e Produtos | Q-21: os tópicos `tenant_bloqueado` e `usuario_bloqueado` passaram a existir no kit (commit `90085b3`). Sem mudança de regra, API ou evento. |
| 2.3 | 2026-11-26 | Grupo de Fornecimento e Produtos | Instante de evento com milissegundos (glossário, §7.4, `versao_evento`; CA-12, CA-17, CA-20 e exemplos ajustados; CA-62 novo). Motivo: no teste no kit com o `mercado-service` (26/11/2026), a reposição e a alteração de preço feitas no mesmo segundo da liberação de uma reserva foram descartadas pelo Mercado, que só aplica instante maior que o último. O mesmo acontecia com o `produto_atualizado` neste serviço (RN-20). Mudança compatível: o schema já aceitava frações. |
| 2.4 | 2026-11-26 | Grupo de Fornecimento e Produtos | Respostas do professor (26/11/2026): oferta com preço 0 fica fora da vitrine dos outros (RN-18, glossário, API-06); `TENANT_ADMIN` cadastra e altera as ofertas da própria empresa (RN-01, RN-17, API-04, API-07, Q-10; CA-02 ajustado); CA-63 novo. **Mudanças de comportamento:** o comprador deixa de ver a oferta com preço 0, e o `TENANT_ADMIN` recebe 201 ou 200 onde recebia 403. |
| 2.5 | 2026-11-30 | Grupo de Fornecimento e Produtos | Observabilidade AWS (`docs/GUIA-OBSERVABILIDADE-GRUPOS.md` do kit, RNF-27/31/32): `GET /metrics` (CA-39) passa a expor `http_requests_total` com labels `service`, `method`, `path` (template da rota) e `status_code`, além do histograma `http_request_duration_seconds`; requisições HTTP passam a emitir log JSON com `correlationId` em `stdout`; camada de adaptadores ganha OpenTelemetry (OTLP → AWS X-Ray) e propagação W3C `traceparent` no Kafka e no outbox. |
| 2.9 | 2026-12-07 | Grupo de Fornecimento e Produtos | `origem` opcional na API-04: usada só quando a empresa não tem endereço com cidade e UF, e gravada como endereço principal dela (resumo no início). Sem mudança nos eventos. Quem já manda `origem` válida continua funcionando. |
| 2.11 | 2026-12-09 | Grupo de Fornecimento e Produtos | Consumo de `empresa_cadastrada`: grava a empresa (`tenantId`, `legalName`, `cnpj`, status `ATIVA` ou `SUSPENSA`) em `public.empresa` e os escopos `BUYER`, `SUPPLIER` e `CARRIER` como perfis em `public.empresa_perfil`, sem sobrescrever o que já existe. Como `public.empresa` exige e-mail único e `senha_hash`, mas o login é do Identity, a empresa entra com e-mail `<tenantId>@identity.invalid` (domínio reservado, que não recebe mensagens) e `senha_hash` `!IDENTITY_MANAGED!` (não é um hash, então ninguém entra com ele). Mensagem inválida vai para a DLT. Sem mudança na API nem nos eventos publicados. |
| 2.10 | 2026-12-07 | Grupo de Fornecimento e Produtos | Correção: empresa fora de `public.empresa` recebe 422 `EMPRESA_NAO_CADASTRADA` com ou sem `origem` no corpo, como diz o resumo da versão 2.6. Antes, sem `origem`, recebia `EMPRESA_SEM_ENDERECO`. |
| 2.8 | 2026-12-07 | Grupo de Fornecimento e Produtos | Com mais de um endereço principal, a origem vem do que tem cidade e UF (antes era o de menor id). Sem mudança na API nem nos eventos. |
| 2.7 | 2026-12-07 | Grupo de Fornecimento e Produtos | Oferta em `fornecimentos.oferta` e eventos processados em `fornecimentos.processed_events` (migração 008 do BDSD). `criado_em` volta preenchido na consulta. 503 `CADASTRO_INDISPONIVEL` só quando a migração não foi aplicada. Sem mudança na API nem nos eventos. |
| 2.6 | 2026-12-04 | Grupo de Fornecimento e Produtos | Adaptação ao `public` do grupo de BD (DR-BD-002, issue #52): quantidades inteiras, origem pelo endereço da empresa, reserva no disponível, sem outbox, novos códigos `EMPRESA_SEM_ENDERECO`, `EMPRESA_NAO_CADASTRADA` e `CADASTRO_INDISPONIVEL`. Resumo no início do documento. **Mudanças incompatíveis:** quantidade fracionada passa a ser recusada e `quantidade_reservada` fica sempre 0. |
