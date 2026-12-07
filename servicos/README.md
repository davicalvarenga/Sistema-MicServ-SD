# Serviços do grupo Fornecimento e Produtos

| Serviço | Porta | Especificação | Testes |
|---|---|---|---|
| [`produtos-service`](produtos-service/) | 8102 | [ESP-PRD-001](../docs/especificacoes/ESP-PRD-001_Produtos.md) | CA-01 a CA-27 |
| [`fornecimentos-service`](fornecimentos-service/) | 8103 | [ESP-FRN-001](../docs/especificacoes/ESP-FRN-001_Fornecimentos.md) | CA-01 a CA-47 |

Os dois seguem a arquitetura de portas das ESPs: o pacote `app` contém o domínio e a API e só conhece interfaces (`EventBus`, `Clock`, repositório e `ChavesPublicas`). As implementações reais ficam em `adaptadores/` e são montadas em `servidor.py`.

```
<servico>/
├── app/                  domínio e API (create_app)
├── adaptadores/          PostgreSQL, Kafka, JWKS e relógio
├── servidor.py           ponto de entrada de produção
├── tests/
│   ├── test_conformidade.py   um teste por critério de aceitação
│   └── test_postgres.py       integração com PostgreSQL
├── Dockerfile
├── requirements.txt
└── requirements-dev.txt
```

## Rodar os testes

Requer Python 3.12.

```bash
cd servicos/fornecimentos-service      # ou produtos-service
pip install -r requirements-dev.txt
python -m pytest
```

Sem banco configurado, os testes de integração são pulados. Para incluí-los, informe um PostgreSQL 17 com usuário administrador e uma cópia do repositório do grupo de BD ([zzMaverick/BDSD](https://github.com/zzMaverick/BDSD)):

```bash
export PG_ADMIN_DSN="host=localhost port=5432 dbname=postgres user=postgres"
export BDSD_DIR=/caminho/para/BDSD
python -m pytest
```

Os testes criam um banco temporário com o `01_estrutura.sql`, o `02_carga_perfis.sql` e as `migrations/` do BDSD, conectam como `svc_produtos` ou `svc_fornecimentos` e apagam o banco no fim. Um segundo banco, só com o baseline, confere a resposta sem as migrações. O GitHub roda tudo isso automaticamente (`.github/workflows/testes.yml`).

## Rodar no ambiente do kit

1. Suba a infraestrutura do [kit](https://github.com/Printf-PedroCardoso/portal-b2b-kit-infra) (`make env` e `make infra-up`). O banco do kit já é o do grupo de BD.
2. Construa a imagem na pasta do serviço (`docker build -t fornecimentos-service .`) e rode na rede do kit com as variáveis abaixo.

| Variável | Padrão | Uso |
|---|---|---|
| `DB_HOST`, `DB_PORT`, `DB_NAME` | `pg-primary`, `5432`, `portal_b2b` | PostgreSQL |
| `DB_USER` | `svc_produtos` / `svc_fornecimentos` | Usuário com DML nas tabelas do `public` |
| `DB_PASSWORD` | obrigatória | Senha do usuário do banco |
| `DB_POOL_MAX` | `5` | Conexões por instância |
| `KAFKA_BOOTSTRAP_SERVERS` | `rp-0:9092` | Redpanda |
| `KAFKA_SECURITY_PROTOCOL`, `KAFKA_SASL_MECHANISM`, `KAFKA_SASL_USERNAME`, `KAFKA_SASL_PASSWORD`, `KAFKA_SSL_CAFILE` | vazio | TLS e SASL do Kafka, como na AWS |
| `AUTH_JWKS_URL` | vazio | Lista de URLs do JWKS separadas por vírgula; quando definida, substitui a lista padrão |
| `JWT_JWKS_URL`, `JWKS_URL` | injetadas pelo compose do kit | Primeiras fontes do JWKS quando `AUTH_JWKS_URL` está vazia |
| (sem variável) | `http://gateway:8080/.well-known/jwks.json` e `https://identity.matheus-alves.dev/.well-known/jwks.json` | Fontes seguintes da lista padrão: o gateway e o servidor do grupo de Autenticação |
| `JWT_ISSUER`, `JWT_AUDIENCE` | `identity-service`, `b2b-platform` | Emissor (`iss`) e audiência (`aud`) esperados no token |
| `PORT` | `8102` / `8103` | Porta HTTP |

## Situação

- Testes de conformidade e de integração com PostgreSQL aprovados.
- Os serviços rodam dentro do kit de infraestrutura, com duas instâncias de cada um: passo a passo, teste de fumaça e problemas encontrados no kit em [`integracao-kit/`](integracao-kit/README.md).
- Desde 04/12/2026 os serviços usam as tabelas do `public` do grupo de BD (DR-BD-002) e, desde 07/12/2026, os schemas `fornecimentos` (oferta) e `produtos` (peso) criados pelas migrações 008 e 012 do BDSD. O que mudou está em [`docs/banco/README.md`](../docs/banco/README.md).
- Sem tabela de outbox no banco do grupo de BD, os eventos vão direto ao Kafka depois do commit: com o Redpanda fora, a requisição falha depois de gravar.
- Novas tentativas antes da DLT não foram implementadas. Detalhes nas seções 13 e 14 do [Relatório Técnico](../docs/relatorio-tecnico.md).
