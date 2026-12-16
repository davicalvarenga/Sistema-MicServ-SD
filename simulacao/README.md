# Simulação local de Produtos e Fornecimentos

Reproduz na sua máquina o que roda na AWS de integração, sem AWS, sem o kit e sem acesso à internet depois do download das imagens.

**Grupo Fornecimento e Produtos:** Daniel Carvalho Coutinho, Davi Coelho de Alvarenga, Gabriel Vicentte dos Santos Ferreira e Rafael de Castro Noleto.

## O que sobe

| Contêiner | Papel | Porta no seu computador |
|---|---|---|
| `postgres` | Banco `portal_b2b` do grupo de BD: `01_estrutura.sql`, `02_carga_perfis.sql` e as migrations 001 a 026, copiados de `zzMaverick/BDSD` no commit `6a12674` (pasta `banco/bdsd`) | 5432 |
| `redpanda` | Kafka (Redpanda), com os tópicos criados pelo contêiner `topicos` | |
| `chaves` e `jwks` | Par de chaves RS256 de teste e o JWKS publicado, no lugar do Identity-Service | 8000 |
| `produtos-1`, `produtos-2` | Duas instâncias do `produtos-service` | 8102 (só a 1) |
| `fornecimentos-1`, `fornecimentos-2` | Duas instâncias do `fornecimentos-service` | 8103 (só a 1) |

As imagens dos serviços são construídas a partir de `../servicos`, o mesmo código que vai para a AWS. As senhas daqui (`simulacao`) só existem nesta simulação.

## Requisitos

Docker com Docker Compose v2 (Docker Desktop no Windows ou no macOS). As portas 5432, 8000, 8102 e 8103 precisam estar livres.

## 1. Subir

Na pasta `simulacao`:

```bash
docker compose up -d --build
docker compose ps
```

Espere os serviços ficarem `healthy`. Na primeira vez leva alguns minutos, por causa do download das imagens e do build; depois, cerca de 30 segundos. Para conferir que o SQL do grupo de BD foi aplicado inteiro:

```bash
docker compose logs postgres | grep "banco portal_b2b pronto"
```

## 2. Teste de ponta a ponta automático

```bash
docker compose run --rm fumaca
```

Saída esperada: uma linha `OK` por verificação e, no fim, `RESULTADO: TUDO OK`. O teste passa pelas quatro instâncias, pelo Kafka e pelo banco:

- prontidão das quatro instâncias;
- token HS256 recusado (401) e token sem empresa recusado (403);
- cadastro de produto numa instância e consulta na outra;
- token de grupo econômico: consulta permitida, cadastro recusado (403);
- regras do cadastro de oferta: empresa não cadastrada, sem endereço, UF inválida, quantidade decimal;
- `produto_cadastrado` chegando ao Fornecimentos pelo Kafka;
- `fornecimento_criado` chegando ao Produtos e travando a alteração do produto (409);
- reserva de estoque por `pedido_criado`, sem reservar duas vezes o mesmo pedido, recusa acima do saldo e liberação por `pedido_atualizado` CANCELADO;
- reposição e novo preço (PATCH);
- eventos publicados no Kafka com chave e `correlationId`.

Pode rodar quantas vezes quiser no mesmo banco.

## 3. Testar à mão

**Documentação das APIs (Swagger):** http://localhost:8102/docs e http://localhost:8103/docs

**Cadastrar a empresa do fornecedor** em `public.empresa`. No ambiente real, quem faz isso é o Identity-Service:

```bash
docker compose run --rm empresa
```

**Gerar tokens** (valem 1 hora). O escopo pode ser `SUPPLIER`, `BUYER`, `TENANT_ADMIN` ou `CARRIER`:

```bash
FORNECEDOR=$(docker compose run --rm token SUPPLIER)
COMPRADOR=$(docker compose run --rm token BUYER)
```

**Cadastrar um produto** (201). Guarde o `produto_id` da resposta:

```bash
curl -s -X POST http://localhost:8102/api/v1/produtos \
  -H "Authorization: Bearer $FORNECEDOR" -H "Content-Type: application/json" \
  -d '{"nome":"Soja em grão","categoria":"GRAOS","unidade":"TON","tipo_transporte":"GRANEL"}'
```

**Cadastrar uma oferta** desse produto (201). Troque `PRODUTO_ID`:

```bash
curl -s -X POST http://localhost:8103/api/v1/fornecimentos \
  -H "Authorization: Bearer $FORNECEDOR" -H "Content-Type: application/json" \
  -d '{"produto_id":"PRODUTO_ID","preco":150.5,"quantidade_disponivel":500,"origem":{"cidade":"Sorriso","uf":"MT"}}'
```

**Consultar como comprador** (200):

```bash
curl -s "http://localhost:8103/api/v1/fornecimentos?produto_id=PRODUTO_ID" -H "Authorization: Bearer $COMPRADOR"
```

**Ver os eventos no Kafka:**

```bash
docker compose exec redpanda rpk topic consume produto_cadastrado -n 1
docker compose exec redpanda rpk topic consume fornecimento_criado -n 1
```

Outros casos que valem testar: o mesmo produto de novo, com outra caixa ou espaços extras (409 `PRODUTO_DUPLICADO`); sem token (401 `TOKEN_AUSENTE`); cadastro de oferta com token `BUYER` (403 `PERFIL_NAO_PERMITIDO`); e alterar ou excluir um produto que já tem oferta (409 `PRODUTO_COM_MOVIMENTACAO`).

No Windows, rode os comandos com `curl` e `$(...)` no Git Bash ou no WSL. Os comandos `docker compose` funcionam em qualquer terminal.

## 4. Desligar

```bash
docker compose down -v
```

O `-v` apaga o banco e as chaves. Na próxima subida, tudo é criado do zero.

## Diferenças em relação à AWS

| AWS de integração | Simulação |
|---|---|
| Token emitido pelo Identity-Service real, com login e troca de contexto | Token assinado com a chave de teste, no mesmo formato (claims `iss`, `aud`, `tenant_id`, `active_scope`, `view_mode`) |
| Empresa gravada pelo evento `empresa_cadastrada` do Identity | Empresa gravada pelo contêiner `empresa` ou pelo teste |
| RDS PostgreSQL e Kafka gerenciado com TLS e SASL | PostgreSQL 17 e Redpanda locais, sem TLS |
| Gateway do kit na frente dos serviços | Acesso direto às portas 8102 e 8103 |

O código dos serviços é o mesmo nos dois casos. Só mudam as variáveis de ambiente.
