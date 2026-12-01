-- ==============================================================================
-- Migração dos schemas produtos e fornecimentos para o banco do grupo de Banco de Dados
-- Grupo: Fornecimento e Produtos
-- Destinatário: grupo de Banco de Dados (repositório zzMaverick/BDSD)
-- Versão: 1.1 (01/12/2026)
--
-- Por que existe: o professor decidiu (30/11/2026) que o banco da AWS usa só o SQL
-- do repositório do grupo de Banco de Dados e só muda por migração publicada nesse
-- repositório. O SQL deles (DR-BD-002) cria 13 tabelas no schema public e não cria
-- os schemas por serviço. Os nossos dois serviços usam só os schemas produtos e
-- fornecimentos, com as tabelas abaixo, e não usam as tabelas do public.
--
-- O que faz: cria os schemas produtos e fornecimentos, as 9 tabelas dos dois
-- serviços e as permissões de DML das roles svc_produtos e svc_fornecimentos.
-- A estrutura é a mesma do 01-init.sql do kit (commit 0db9f36) com a nossa proposta
-- de DDL (01-proposta-ddl-produtos-fornecimentos.sql, versão 1.4), conferida pela
-- comparação do pg_dump dos dois bancos.
--
-- Independência: não depende do 01-init.sql do kit nem da role portal_ddl. Não cria,
-- não altera e não apaga nada do schema public. Não muda senha de nenhuma role.
--
-- Roles: as permissões só são concedidas às roles svc_produtos e svc_fornecimentos
-- que existirem no banco. No RDS elas já existem (criadas pela Infraestrutura). No CI
-- do BDSD (PostgreSQL limpo, sem as roles), a migração cria os schemas e as tabelas e
-- só avisa (NOTICE) que pulou as permissões.
--
-- Uso no repositório BDSD: copiar para migrations/ com o número que o grupo de Banco
-- escolher (ex.: migrations/001_schemas_produtos_fornecimentos.sql). O runner do kit
-- (scripts/aws-migrate-rds.sh) aplica com o usuário administrador do RDS.
-- Execução manual:
--   psql -X -v ON_ERROR_STOP=1 -d portal_b2b -f 02-migracao-produtos-fornecimentos.sql
-- Pode ser executada mais de uma vez: tudo usa IF NOT EXISTS.
-- ==============================================================================

BEGIN;

-- ------------------------------------------------------------------------------
-- 1. Schemas
-- ------------------------------------------------------------------------------

CREATE SCHEMA IF NOT EXISTS produtos;
CREATE SCHEMA IF NOT EXISTS fornecimentos;

-- ------------------------------------------------------------------------------
-- 2. Schema produtos (produtos-service)
-- ------------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS produtos.produto (
  id VARCHAR(64) PRIMARY KEY,
  nome VARCHAR(255) NOT NULL,
  categoria VARCHAR(64) NOT NULL,
  unidade VARCHAR(32) NOT NULL,
  tipo_transporte VARCHAR(64) NOT NULL,
  criado_em TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
  atualizado_em TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
  cadastrado_por_empresa_id VARCHAR(64),
  cadastrado_por_usuario_id VARCHAR(64),
  peso_unitario_kg NUMERIC(12, 3),
  movimentado BOOLEAN NOT NULL DEFAULT FALSE,
  CONSTRAINT ck_produto_peso_unitario_positivo CHECK (peso_unitario_kg > 0)
);
CREATE INDEX IF NOT EXISTS ix_produto_categoria ON produtos.produto (categoria);

CREATE TABLE IF NOT EXISTS produtos.processed_events (
  event_id VARCHAR(64) PRIMARY KEY,
  processed_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS produtos.outbox (
  event_id VARCHAR(64) PRIMARY KEY,
  topico VARCHAR(128) NOT NULL,
  chave TEXT NOT NULL,
  envelope JSONB NOT NULL,
  criado_em TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
  publicado_em TIMESTAMP WITH TIME ZONE
);
CREATE INDEX IF NOT EXISTS ix_produtos_outbox_pendente
  ON produtos.outbox (criado_em) WHERE publicado_em IS NULL;

-- ------------------------------------------------------------------------------
-- 3. Schema fornecimentos (fornecimentos-service)
-- ------------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS fornecimentos.produto_referencia (
  id VARCHAR(64) PRIMARY KEY,
  nome VARCHAR(255) NOT NULL,
  unidade VARCHAR(32) NOT NULL,
  tipo_transporte VARCHAR(64) NOT NULL,
  ativo BOOLEAN NOT NULL DEFAULT TRUE,
  versao_evento TIMESTAMP WITH TIME ZONE NOT NULL,
  atualizado_em TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS fornecimentos.fornecimento (
  id VARCHAR(64) PRIMARY KEY,
  fornecedor_id VARCHAR(64) NOT NULL,
  produto_id VARCHAR(64) NOT NULL,
  preco NUMERIC(12, 2) NOT NULL,
  quantidade_disponivel NUMERIC(12, 2) NOT NULL,
  origem VARCHAR(255) NOT NULL,
  criado_em TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
  quantidade_reservada NUMERIC(12, 2) NOT NULL DEFAULT 0,
  atualizado_em TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
  unidade VARCHAR(32),
  criado_por_usuario_id VARCHAR(64),
  origem_uf VARCHAR(2),
  CONSTRAINT ck_fornecimento_disponivel_nao_negativo CHECK (quantidade_disponivel >= 0),
  CONSTRAINT ck_fornecimento_reservada_nao_negativa CHECK (quantidade_reservada >= 0),
  CONSTRAINT ck_fornecimento_preco_nao_negativo CHECK (preco >= 0),
  CONSTRAINT ck_fornecimento_origem_uf CHECK (origem_uf IN (
    'AC', 'AL', 'AP', 'AM', 'BA', 'CE', 'DF', 'ES', 'GO', 'MA', 'MT', 'MS', 'MG', 'PA',
    'PB', 'PR', 'PE', 'PI', 'RJ', 'RN', 'RS', 'RO', 'RR', 'SC', 'SP', 'SE', 'TO')),
  CONSTRAINT fk_fornecimento_produto_referencia
    FOREIGN KEY (produto_id) REFERENCES fornecimentos.produto_referencia (id)
);
CREATE INDEX IF NOT EXISTS ix_fornecimento_fornecedor ON fornecimentos.fornecimento (fornecedor_id);
CREATE INDEX IF NOT EXISTS ix_fornecimento_produto ON fornecimentos.fornecimento (produto_id);

CREATE TABLE IF NOT EXISTS fornecimentos.movimento_estoque (
  id SERIAL PRIMARY KEY,
  fornecimento_id VARCHAR(64) NOT NULL,
  quantidade_alterada NUMERIC(12, 2) NOT NULL,
  motivo VARCHAR(64) NOT NULL,
  criado_em TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
  pedido_id VARCHAR(64)
);

CREATE TABLE IF NOT EXISTS fornecimentos.reserva (
  pedido_id VARCHAR(64) NOT NULL,
  fornecimento_id VARCHAR(64) NOT NULL,
  quantidade NUMERIC(12, 2) NOT NULL CHECK (quantidade >= 0),
  situacao VARCHAR(32) NOT NULL
    CHECK (situacao IN ('RESERVADA', 'LIBERADA', 'BAIXADA', 'CANCELADA_SEM_RESERVA')),
  criado_em TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
  atualizado_em TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (pedido_id, fornecimento_id)
);

CREATE TABLE IF NOT EXISTS fornecimentos.processed_events (
  event_id VARCHAR(64) PRIMARY KEY,
  processed_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS fornecimentos.outbox (
  event_id VARCHAR(64) PRIMARY KEY,
  topico VARCHAR(128) NOT NULL,
  chave TEXT NOT NULL,
  envelope JSONB NOT NULL,
  criado_em TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
  publicado_em TIMESTAMP WITH TIME ZONE
);
CREATE INDEX IF NOT EXISTS ix_fornecimentos_outbox_pendente
  ON fornecimentos.outbox (criado_em) WHERE publicado_em IS NULL;

-- ------------------------------------------------------------------------------
-- 4. Permissões: só DML, cada serviço no seu schema (menor privilégio)
--    Concedidas só se a role existir (no CI do BDSD as roles não existem).
-- ------------------------------------------------------------------------------

DO $$
DECLARE
  par RECORD;
BEGIN
  FOR par IN SELECT * FROM (VALUES ('produtos', 'svc_produtos'),
                                   ('fornecimentos', 'svc_fornecimentos')) AS t(esquema, papel)
  LOOP
    IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = par.papel) THEN
      EXECUTE format('GRANT USAGE ON SCHEMA %I TO %I', par.esquema, par.papel);
      EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA %I TO %I',
                     par.esquema, par.papel);
      EXECUTE format('GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA %I TO %I',
                     par.esquema, par.papel);
      EXECUTE format('ALTER DEFAULT PRIVILEGES IN SCHEMA %I GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO %I',
                     par.esquema, par.papel);
      EXECUTE format('ALTER DEFAULT PRIVILEGES IN SCHEMA %I GRANT USAGE, SELECT ON SEQUENCES TO %I',
                     par.esquema, par.papel);
    ELSE
      RAISE NOTICE 'Role % não existe; permissões do schema % não foram concedidas', par.papel, par.esquema;
    END IF;
  END LOOP;
END $$;

COMMIT;
