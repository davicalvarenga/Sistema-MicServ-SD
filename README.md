# Fornecimento e Produtos | Portal B2B Distribuído

Microsserviços de **Produtos** e **Fornecimentos** do Portal B2B Distribuído, trabalho da disciplina de Sistemas Distribuídos, ministrada pelo professor Dr. André Luiz Barreto Esperidião. O portal é dividido entre vários grupos da turma, e os módulos se comunicam por eventos no Redpanda, compatível com a API do Apache Kafka.

## Integrantes

- Daniel Carvalho Coutinho
- Davi Coelho de Alvarenga
- Gabriel Vicentte dos Santos Ferreira
- Rafael de Castro Noleto

## Responsabilidades do grupo

| Serviço | Porta | Tabelas no banco | O que faz |
|---|---|---|---|
| `produtos-service` | 8102 | `public.produto`, `public.categoria_produto` e `produtos.produto_detalhe` (peso) | Cadastro de produtos, categoria, unidade, tipo de transporte e peso |
| `fornecimentos-service` | 8103 | `fornecimentos.oferta`, `fornecimentos.processed_events` e `public.endereco` (origem) | Ofertas do fornecedor: preço, quantidade, origem e controle de estoque |

O banco é o do grupo de Banco de Dados ([`zzMaverick/BDSD`](https://github.com/zzMaverick/BDSD), baseline e migrations 001 a 016). Quando um pedido é criado, a quantidade é reservada, descontando direto da quantidade disponível. Se o pedido for cancelado, ela volta. Se a venda for concluída, a reserva vira baixa.

O grupo se integra por eventos com os serviços de outros grupos da turma:

| Grupo | Serviços | Integração com o nosso grupo |
|---|---|---|
| Autenticação (Equipe A) | `usuarios-service` (Identity-Service) | Token JWT RS256 validado em cada requisição. Publica `empresa_cadastrada`, que o `fornecimentos-service` consome para gravar a empresa em `public.empresa` |
| Compra e Demanda | `demanda-service` | Consome `produto_cadastrado` |
| Mercado, Negociação/Leilão e Pedidos | `mercado-service`, `negociacao-service`, `pedidos-service` | Mercado consome os nossos eventos. Pedidos publica os eventos que reservam e liberam estoque |
| Logística/Transporte | `logistica-service`, `transportadoras-service` | Usa o tipo de transporte do produto |
| Banco de Dados | PostgreSQL 17.6 (RDS) | Mantém o modelo do `public` e as migrations dos schemas `produtos` e `fornecimentos` |
| Infraestrutura | Gateway, Redpanda, observabilidade | Mantém o [kit de integração](https://github.com/Printf-PedroCardoso/portal-b2b-kit-infra) usado como base |
| UX/UI | Front-ends | Faz a tela `/app/produtos`, que consome a nossa API |
| Teste | Suíte de testes | Testa os nossos serviços com base no Documento de Requisitos |

## Eventos

| Tópico | Chave | Papel do grupo |
|---|---|---|
| `produto_cadastrado`, `produto_atualizado`, `produto_excluido` | `produtoId` | Publica (Produtos) e consome (Fornecimentos) |
| `fornecimento_criado` | `fornecimentoId` | Publica (Fornecimentos) e consome (Produtos, para marcar o produto com movimentação) |
| `fornecimento_atualizado`, `estoque_atualizado` | `fornecimentoId` | Publica |
| `reserva_estoque_recusada` | `pedidoId` | Publica quando não há saldo para o pedido |
| `pedido_criado`, `pedido_atualizado` | `pedidoId` | Consome, para reservar, liberar ou dar baixa no estoque |
| `empresa_cadastrada` | `tenantId` | Consome (Fornecimentos), para gravar a empresa e seus perfis em `public.empresa` |
| `produtos.dlt`, `fornecimentos.dlt` | a do evento original | Publica as mensagens inválidas ou que falharam no processamento (hoje na 1ª falha; ver seção 14 do Relatório Técnico) |

Os tópicos e o envelope dos eventos seguem o catálogo do kit de integração. O conteúdo de cada evento está no [Contrato de Eventos](docs/contrato-eventos.md).

## Documentação

| Documento | Conteúdo |
|---|---|
| [Documento de Requisitos](docs/documento-de-requisitos.md) | Requisitos funcionais e não funcionais, regras de negócio, casos de uso e critérios de aceitação. Referência do Grupo de Teste (QA). Versão 0.20 |
| [Relatório Técnico](docs/relatorio-tecnico.md) | Arquitetura, implementação, análise do kit de infraestrutura e registro de cada decisão técnica com a sua justificativa. Versão 0.23 |
| [Contrato de Eventos](docs/contrato-eventos.md) | Conteúdo de cada evento publicado e consumido, com [JSON Schemas](docs/contratos/schemas/) e [exemplos](docs/contratos/exemplos/) |
| [ESP-PRD-001: Produtos](docs/especificacoes/ESP-PRD-001_Produtos.md) e [ESP-FRN-001: Fornecimentos](docs/especificacoes/ESP-FRN-001_Fornecimentos.md) | Especificações de cada serviço no modelo ERS-LLM do Grupo de Teste, para validação do QA e geração de código com LLM |
| [Banco](docs/banco/README.md) | Como os serviços usam o banco do grupo de Banco de Dados e os scripts que entregamos a eles (as sugestões 03 e 04 viraram as migrations 013 e 016 do BDSD) |
| [Status Reports](docs/status-reports/) | Situação do grupo em 29/11, 03/12 e 07/12, em Markdown e PDF |
| [Análise de Requisitos (SWEBOK)](docs/analise-requisitos/Analise-de-Requisitos-SWEBOK.pdf) | Análise do Documento de Requisitos v0.3 organizada pelas subáreas de *Software Requirements* do SWEBOK V3.0. Fonte em [HTML](docs/analise-requisitos/analise-requisitos.html) |

## Situação atual

Situação em 10/12/2026 (baseada no [Status Report 03](docs/status-reports/status-report-03.md) de 07/12 e nas atualizações posteriores):

- Os dois serviços estão no ambiente de integração da AWS (`https://portal-b2b.printf-pedro.com.br/api/v1/produtos` e `.../api/v1/fornecimentos`), com deploy automático: testes, varredura do Trivy e atualização de um servidor por vez.
- Testes automatizados sobre o mesmo SQL do banco da AWS: 78 no `produtos-service` e 130 no `fornecimentos-service` (09/12/2026). Teste de ponta a ponta local com duas instâncias de cada serviço: 26 de 26 verificações.
- Validação E2E na AWS em 10/12/2026 ([`teste_e2e_aws.py`](servicos/integracao-kit/teste_e2e_aws.py), após o PR #73 para compatibilidade com a RLS da migration 021 do BDSD): **21 de 21 verificações aprovadas** com contas reais do Identity-Service (`SUPPLIER`, `BUYER` e `CARRIER`).
- Na AWS, a oferta depende de a empresa estar em `public.empresa`. Desde 08/12/2026, o `fornecimentos-service` grava a empresa ao consumir `empresa_cadastrada` do Identity-Service, que deixou de gravar nessa tabela (Identity-Service#40, BDSD#27).

Issues ainda abertas:

| Issue | Assunto |
|---|---|
| [#12](https://github.com/davicalvarenga/Sistema-MicServ-SD/issues/12) | Kit de infraestrutura (falta o K15) |
| [#22](https://github.com/davicalvarenga/Sistema-MicServ-SD/issues/22) | Protótipo do UX/UI diverge da API (aberta [`portal-b2b-UI-UX#30`](https://github.com/HugoParzival007/portal-b2b-UI-UX/issues/30) para integrar o portal) |
| [#69](https://github.com/davicalvarenga/Sistema-MicServ-SD/issues/69) | Troca da senha temporária do usuário de teste no Identity (senha já alterada e validada na AWS em 10/12; aguardando fechamento) |
| [#72](https://github.com/davicalvarenga/Sistema-MicServ-SD/issues/72) | Aviso do Identity-Service sobre `empresa_atualizada` (EV-06, ainda desligado na AWS) |

## Tecnologias

| Item | Escolha | Situação |
|---|---|---|
| Mensageria | Redpanda, compatível com a API do Kafka (3 brokers) | Definido pelo kit |
| Banco de dados | PostgreSQL 17.6, banco `portal_b2b`, modelo do `public` com os schemas `produtos` e `fornecimentos` | Definido pelo grupo de Banco de Dados |
| Contêineres | Docker | Exigido pelo professor |
| Gateway | Nginx na porta 8080 | Definido pelo kit |
| Linguagem e framework | Python 3.12 com FastAPI | Adotado na implementação |
| Autenticação | JWT RS256 validado com as chaves públicas (JWKS) do serviço de Autenticação | Definido pelo grupo de Autenticação |

## Como executar

O ambiente local vem do [kit de integração](https://github.com/Printf-PedroCardoso/portal-b2b-kit-infra). É preciso ter Docker e Docker Compose instalados.

```bash
git clone https://github.com/Printf-PedroCardoso/portal-b2b-kit-infra
cd portal-b2b-kit-infra
make env        # copia .env.example para .env
make infra-up   # sobe PostgreSQL, Redpanda, gateway, PgAdmin e Kafka UI
```

| Ferramenta | Endereço |
|---|---|
| Gateway (APIs e front-ends) | http://localhost:8080 |
| PgAdmin | http://localhost:5050 |
| Kafka UI | http://localhost:8090 |
| Redpanda (clientes Kafka) | localhost:19092 |
| PostgreSQL | localhost:5432 |

Para rodar os nossos serviços e os testes, veja [`servicos/README.md`](servicos/README.md) e [`servicos/integracao-kit/`](servicos/integracao-kit/README.md). O banco local do kit aplica só o baseline do BDSD; o cadastro de oferta precisa também das migrations do [`zzMaverick/BDSD`](https://github.com/zzMaverick/BDSD).

## Estrutura do repositório

```
.
├── README.md
├── .github/workflows/testes.yml
├── servicos/
│   ├── produtos-service/
│   └── fornecimentos-service/
├── docs/
│   ├── documento-de-requisitos.md
│   ├── relatorio-tecnico.md
│   ├── contrato-eventos.md
│   ├── especificacoes/
│   │   ├── ESP-PRD-001_Produtos.md
│   │   └── ESP-FRN-001_Fornecimentos.md
│   ├── contratos/
│   │   ├── schemas/
│   │   └── exemplos/
│   ├── banco/
│   │   ├── README.md
│   │   └── 01 a 04 (scripts entregues ao grupo de Banco de Dados)
│   ├── status-reports/
│   ├── AGENTE-VALIDACAO.md
│   └── analise-requisitos/
│       ├── Analise-de-Requisitos-SWEBOK.pdf
│       └── analise-requisitos.html
└── entrega_grupo/
    ├── 1_processo/
    ├── 2_artefato_instrucoes/
    ├── 3_relatorio_tecnico/
    ├── 4_evidencias/
    └── 5_cenario_real/
```

## Como contribuir

1. Antes de implementar algo que dependa de uma decisão em aberto, confira a issue correspondente.
2. Ao tomar uma decisão técnica, registre-a no [Relatório Técnico](docs/relatorio-tecnico.md) como ADR, com contexto, alternativas e justificativa.
3. Ao implementar uma decisão, preencha o campo "Evidência na implementação" do ADR com o caminho do código.
4. Se a implementação divergir de um requisito ou de um ADR, registre na seção 14 do relatório.
