-- Catálogo de funções de acesso ao sistema e atribuição por tipo de usuário.
--
-- Até esta migration, as funções que um usuário pode executar (por exemplo, 'pedido:visualizar')
-- existiam apenas como texto dentro de usuarios.role.permissions. Esta migration:
--   1. cria usuarios.funcao_sistema: cada função passa a ser um registro independente, com
--      código, domínio, ação e descrição;
--   2. cria usuarios.tipo_usuario_funcao: atribui cada função aos tipos de usuário
--      (BUYER, SUPPLIER, CARRIER, TENANT_ADMIN, os mesmos de usuarios.role.scope);
--   3. cadastra as funções que o projeto já usa e importa qualquer outra encontrada em usuarios.role;
--   4. mantém o catálogo em dia sozinho: quando o Identity grava um papel com uma função nova, ela é
--      registrada e atribuída ao tipo do papel, sem recusar a gravação.
--
-- Fidelidade ao projeto: nenhum papel muda e os tokens emitidos pelo Identity continuam iguais.
-- Nenhuma tabela, coluna, permissão ou papel existente é alterado. O Identity só lê as estruturas
-- novas; os demais serviços não têm acesso. Os serviços seguem autorizando pelo active_scope do token.
--
-- Fontes das funções além das 18 dos papéis:
--   - produtos:criar: seed-demo.sql do Identity-Service (BUYER_OPERATOR) e produtos-service, que aceita
--     os escopos BUYER e SUPPLIER no cadastro de produto;
--   - logistica:admin: permissão conferida pelo logistica-service para TENANT_ADMIN;
--   - pedido:visualizar para SUPPLIER e TENANT_ADMIN: API-04 a API-06 do pedidos-service (ESP-PED-001).
--
-- Requer: 001 (usuarios.role), 002 (usuario:criar), 022 e 023 (auditoria).
BEGIN;

DO $$
BEGIN
    IF to_regclass('usuarios.role') IS NULL THEN
        RAISE EXCEPTION 'usuarios.role não existe. Aplique a 001 antes da 025.';
    END IF;
    IF to_regclass('usuarios.funcao_sistema') IS NOT NULL
        OR to_regclass('usuarios.tipo_usuario_funcao') IS NOT NULL THEN
        RAISE EXCEPTION 'O catálogo de funções já existe. A 025 não deve ser reaplicada.';
    END IF;
END
$$;

-- ---------------------------------------------------------------------------
-- 1. Tabelas
-- ---------------------------------------------------------------------------
CREATE TABLE usuarios.funcao_sistema (
    codigo      varchar(64)  NOT NULL,
    dominio     text         GENERATED ALWAYS AS (split_part(codigo, ':', 1)) STORED,
    acao        text         GENERATED ALWAYS AS (split_part(codigo, ':', 2)) STORED,
    descricao   varchar(200) NOT NULL,
    criada_em   timestamptz  NOT NULL DEFAULT now(),
    CONSTRAINT pk_funcao_sistema PRIMARY KEY (codigo),
    -- Mesmo formato aceito por usuarios.role.permissions (ck_role_permissions da 001).
    CONSTRAINT ck_funcao_sistema_codigo CHECK (codigo ~ '^[a-z_]+:[a-z_]+$'),
    CONSTRAINT ck_funcao_sistema_descricao CHECK (btrim(descricao) <> '')
);

COMMENT ON TABLE usuarios.funcao_sistema IS
    'Funções de acesso ao sistema (dominio:acao) usadas em usuarios.role.permissions. Migration 025.';

CREATE TABLE usuarios.tipo_usuario_funcao (
    -- Mesmos valores de ck_role_scope (001). Um tipo novo exige migration nas duas tabelas.
    tipo_usuario  varchar(16) NOT NULL,
    funcao_codigo varchar(64) NOT NULL,
    atribuida_em  timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_tipo_usuario_funcao PRIMARY KEY (tipo_usuario, funcao_codigo),
    CONSTRAINT fk_tipo_usuario_funcao_funcao FOREIGN KEY (funcao_codigo)
        REFERENCES usuarios.funcao_sistema (codigo) ON UPDATE RESTRICT ON DELETE RESTRICT,
    CONSTRAINT ck_tipo_usuario_funcao_tipo CHECK (tipo_usuario IN ('BUYER', 'SUPPLIER', 'CARRIER', 'TENANT_ADMIN'))
);

-- Índice de apoio à FK (a PK começa por tipo_usuario).
CREATE INDEX ix_tipo_usuario_funcao_funcao ON usuarios.tipo_usuario_funcao (funcao_codigo);

COMMENT ON TABLE usuarios.tipo_usuario_funcao IS
    'Funções atribuídas a cada tipo de usuário (usuarios.role.scope). Migration 025.';

-- Só o dono (runner) escreve diretamente. O Identity apenas lê.
REVOKE ALL ON usuarios.funcao_sistema, usuarios.tipo_usuario_funcao FROM PUBLIC;
GRANT SELECT ON usuarios.funcao_sistema, usuarios.tipo_usuario_funcao TO identity_app;

-- Trilha de auditoria da 022/023: as tabelas entram antes da carga para que ela fique registrada.
DO $$
BEGIN
    IF to_regprocedure('auditoria.ativar(regclass,text)') IS NULL THEN
        RAISE EXCEPTION 'auditoria.ativar() não existe. Aplique a 022 antes da 025.';
    END IF;
    PERFORM auditoria.ativar('usuarios.funcao_sistema'::regclass);
    PERFORM auditoria.ativar('usuarios.tipo_usuario_funcao'::regclass);
END
$$;

-- ---------------------------------------------------------------------------
-- 2. Carga do catálogo e das atribuições por tipo de usuário
-- ---------------------------------------------------------------------------
INSERT INTO usuarios.funcao_sistema (codigo, descricao) VALUES
    -- Comprador (BUYER)
    ('demanda:criar',             'Cadastrar demanda de compra'),
    ('demanda:listar',            'Listar as demandas da empresa'),
    ('leilao:participar',         'Participar de leilão como comprador'),
    ('pedido:visualizar',         'Visualizar pedidos, detalhe e histórico'),
    ('produtos:criar',            'Cadastrar produto'),
    -- Fornecedor (SUPPLIER)
    ('estoque:atualizar',         'Atualizar estoque disponível'),
    ('fornecimento:publicar',     'Publicar oferta de fornecimento'),
    ('leilao:lance',              'Dar lance em leilão'),
    ('pedido:confirmar',          'Confirmar pedido recebido'),
    -- Transportadora (CARRIER)
    ('frete:cotar',               'Emitir cotação de frete'),
    ('frete:visualizar',          'Visualizar solicitações de frete'),
    ('transportadora:configurar', 'Configurar dados e regras da transportadora'),
    -- Administrador do grupo (TENANT_ADMIN)
    ('mapa:visualizar',           'Visualizar o mapa das unidades do grupo'),
    ('membro:listar',             'Listar membros das unidades'),
    ('membro:vincular',           'Vincular usuário a uma unidade'),
    ('tenant:criar',              'Cadastrar unidade (tenant)'),
    ('tenant:listar',             'Listar unidades do grupo'),
    ('usuario:criar',             'Criar usuário'),
    ('usuario:suspender',         'Suspender usuário'),
    ('logistica:admin',           'Administrar o módulo de logística')
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO usuarios.tipo_usuario_funcao (tipo_usuario, funcao_codigo) VALUES
    ('BUYER', 'demanda:criar'),
    ('BUYER', 'demanda:listar'),
    ('BUYER', 'leilao:participar'),
    ('BUYER', 'pedido:visualizar'),
    ('BUYER', 'produtos:criar'),
    ('SUPPLIER', 'estoque:atualizar'),
    ('SUPPLIER', 'fornecimento:publicar'),
    ('SUPPLIER', 'leilao:lance'),
    ('SUPPLIER', 'pedido:confirmar'),
    ('SUPPLIER', 'pedido:visualizar'),
    ('SUPPLIER', 'produtos:criar'),
    ('CARRIER', 'frete:cotar'),
    ('CARRIER', 'frete:visualizar'),
    ('CARRIER', 'transportadora:configurar'),
    ('TENANT_ADMIN', 'mapa:visualizar'),
    ('TENANT_ADMIN', 'membro:listar'),
    ('TENANT_ADMIN', 'membro:vincular'),
    ('TENANT_ADMIN', 'tenant:criar'),
    ('TENANT_ADMIN', 'tenant:listar'),
    ('TENANT_ADMIN', 'usuario:criar'),
    ('TENANT_ADMIN', 'usuario:suspender'),
    ('TENANT_ADMIN', 'pedido:visualizar'),
    ('TENANT_ADMIN', 'logistica:admin')
ON CONFLICT DO NOTHING;

-- Preserva o estado atual de produção: qualquer função já usada por um papel e ausente da lista
-- acima é importada e atribuída ao tipo desse papel, com descrição a revisar.
INSERT INTO usuarios.funcao_sistema (codigo, descricao)
SELECT DISTINCT p.codigo, 'Importada de usuarios.role pela migration 025; revisar a descrição'
FROM usuarios.role r
CROSS JOIN LATERAL unnest(r.permissions) AS p(codigo)
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO usuarios.tipo_usuario_funcao (tipo_usuario, funcao_codigo)
SELECT DISTINCT r.scope, p.codigo
FROM usuarios.role r
CROSS JOIN LATERAL unnest(r.permissions) AS p(codigo)
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------------
-- 3. Catálogo acompanha os papéis sem bloquear o Identity
-- ---------------------------------------------------------------------------
-- Ao gravar um papel, registra no catálogo as funções ainda desconhecidas e as atribui ao tipo do
-- papel. Nunca recusa a gravação: migrations e cargas do Identity seguem como antes.
-- SECURITY DEFINER porque o Identity só tem leitura no catálogo; a função só insere códigos
-- tirados da própria linha gravada, já validados por ck_role_permissions e ck_role_scope.
CREATE FUNCTION usuarios.registrar_funcoes_do_papel()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    v_novas text[];
BEGIN
    SELECT array_agg(p.codigo ORDER BY p.codigo)
      INTO v_novas
      FROM unnest(NEW.permissions) AS p(codigo)
     WHERE NOT EXISTS (SELECT 1
                         FROM usuarios.tipo_usuario_funcao t
                        WHERE t.tipo_usuario = NEW.scope
                          AND t.funcao_codigo = p.codigo);

    IF v_novas IS NOT NULL THEN
        INSERT INTO usuarios.funcao_sistema (codigo, descricao)
        SELECT c, 'Registrada automaticamente a partir de usuarios.role; revisar a descrição'
          FROM unnest(v_novas) AS c
        ON CONFLICT (codigo) DO NOTHING;

        INSERT INTO usuarios.tipo_usuario_funcao (tipo_usuario, funcao_codigo)
        SELECT NEW.scope, c
          FROM unnest(v_novas) AS c
        ON CONFLICT DO NOTHING;

        RAISE NOTICE 'Catálogo de funções: % atribuída(s) ao tipo % a partir do papel %.',
                     v_novas, NEW.scope, NEW.name;
    END IF;
    RETURN NULL;
END
$$;

REVOKE ALL ON FUNCTION usuarios.registrar_funcoes_do_papel() FROM PUBLIC;

CREATE TRIGGER trg_role_registrar_funcoes
    AFTER INSERT OR UPDATE OF permissions, scope ON usuarios.role
    FOR EACH ROW EXECUTE FUNCTION usuarios.registrar_funcoes_do_papel();

-- Manutenção do catálogo (só a equipe de BD): uma atribuição não pode ser retirada enquanto algum
-- papel daquele tipo ainda usa a função.
CREATE FUNCTION usuarios.impedir_retirada_funcao_em_uso()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    v_papeis text[];
BEGIN
    IF TG_OP = 'UPDATE'
       AND (NEW.tipo_usuario, NEW.funcao_codigo) IS NOT DISTINCT FROM (OLD.tipo_usuario, OLD.funcao_codigo) THEN
        RETURN NEW;
    END IF;

    SELECT array_agg(r.name ORDER BY r.name)
      INTO v_papeis
      FROM usuarios.role r
     WHERE r.scope = OLD.tipo_usuario
       AND OLD.funcao_codigo = ANY (r.permissions);

    IF v_papeis IS NOT NULL THEN
        RAISE EXCEPTION 'A função % ainda é usada por papéis do tipo %: %',
                        OLD.funcao_codigo, OLD.tipo_usuario, v_papeis
            USING ERRCODE = '23503',
                  HINT = 'Retire a função de usuarios.role.permissions desses papéis antes.';
    END IF;

    RETURN CASE TG_OP WHEN 'DELETE' THEN OLD ELSE NEW END;
END
$$;

REVOKE ALL ON FUNCTION usuarios.impedir_retirada_funcao_em_uso() FROM PUBLIC;

CREATE TRIGGER trg_tipo_usuario_funcao_em_uso
    BEFORE UPDATE OR DELETE ON usuarios.tipo_usuario_funcao
    FOR EACH ROW EXECUTE FUNCTION usuarios.impedir_retirada_funcao_em_uso();

-- ---------------------------------------------------------------------------
-- 4. Consulta pronta: funções de cada papel, com descrição
-- ---------------------------------------------------------------------------
CREATE VIEW usuarios.funcao_por_papel
WITH (security_invoker = true) AS
SELECT r.id        AS papel_id,
       r.name      AS papel,
       r.scope     AS tipo_usuario,
       f.codigo    AS funcao,
       f.dominio,
       f.acao,
       f.descricao
  FROM usuarios.role r
 CROSS JOIN LATERAL unnest(r.permissions) AS p(codigo)
  JOIN usuarios.funcao_sistema f ON f.codigo = p.codigo;

COMMENT ON VIEW usuarios.funcao_por_papel IS
    'Funções de cada papel com a descrição do catálogo. Respeita os privilégios de quem consulta. Migration 025.';

REVOKE ALL ON usuarios.funcao_por_papel FROM PUBLIC;
GRANT SELECT ON usuarios.funcao_por_papel TO identity_app;

-- ---------------------------------------------------------------------------
-- 5. Privilégios do login do Identity e verificação final
-- ---------------------------------------------------------------------------
DO $$
DECLARE
    v_rel text;
BEGIN
    IF to_regrole('svc_usuarios') IS NULL THEN
        RAISE NOTICE 'Role svc_usuarios ausente na instalação local; o acesso fica só via identity_app.';
    ELSE
        GRANT SELECT ON usuarios.funcao_sistema, usuarios.tipo_usuario_funcao, usuarios.funcao_por_papel
            TO svc_usuarios;
    END IF;

    FOREACH v_rel IN ARRAY ARRAY['usuarios.funcao_sistema', 'usuarios.tipo_usuario_funcao'] LOOP
        IF has_table_privilege('identity_app', v_rel, 'INSERT')
            OR has_table_privilege('identity_app', v_rel, 'UPDATE')
            OR has_table_privilege('identity_app', v_rel, 'DELETE')
            OR (to_regrole('svc_usuarios') IS NOT NULL AND (
                   has_table_privilege('svc_usuarios', v_rel, 'INSERT')
                OR has_table_privilege('svc_usuarios', v_rel, 'UPDATE')
                OR has_table_privilege('svc_usuarios', v_rel, 'DELETE'))) THEN
            RAISE EXCEPTION 'O Identity não deve ter escrita direta em %.', v_rel;
        END IF;
    END LOOP;

    IF EXISTS (SELECT 1
                 FROM usuarios.role r
                CROSS JOIN LATERAL unnest(r.permissions) AS p(codigo)
                WHERE NOT EXISTS (SELECT 1 FROM usuarios.tipo_usuario_funcao t
                                   WHERE t.tipo_usuario = r.scope AND t.funcao_codigo = p.codigo)) THEN
        RAISE EXCEPTION 'Há papel com função fora do catálogo do seu tipo de usuário.';
    END IF;
END
$$;

COMMIT;
