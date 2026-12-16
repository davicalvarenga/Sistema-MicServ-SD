-- BDSD — Trilha de auditoria por trigger (Aula 09: slides 7, 10, 20 e 22).
-- Registra quem inseriu, alterou ou apagou dados de negócio, quando, e o
-- estado antes e depois, no schema próprio auditoria.
--
-- Não altera nenhuma tabela existente: só cria o schema auditoria e prende
-- um trigger AFTER nas tabelas monitoradas. As 13 tabelas base do DR-BD-002
-- ficam fora: o contrato proíbe trigger nelas e o 05 reprova (linha 289).
-- Para incluir uma tabela depois, basta: SELECT auditoria.ativar('schema.tabela');
--
-- Executar como o runner das migrations (dono das tabelas ou membro do dono).
-- O schema auditoria fica com o runner, e não com portal_ddl, para que o
-- login de migração de um serviço não consiga apagar a própria trilha.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = pg_catalog, pg_temp;

CREATE SCHEMA auditoria;
REVOKE ALL ON SCHEMA auditoria FROM PUBLIC;

-- ---------------------------------------------------------------------------
-- Registro das alterações (somente inserção; ver bloqueio abaixo)
-- ---------------------------------------------------------------------------
CREATE TABLE auditoria.registro (
    id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ocorrido_em       timestamptz NOT NULL DEFAULT clock_timestamp(),
    transacao         bigint      NOT NULL DEFAULT txid_current(),
    schema_nome       text        NOT NULL,
    tabela_nome       text        NOT NULL,
    operacao          text        NOT NULL,
    -- Login que abriu a conexão (svc_*, portal_admin...). Calculado pelo
    -- PostgreSQL: o cliente não consegue informar outro valor.
    usuario_sessao    text        NOT NULL DEFAULT session_user,
    aplicacao         text,
    endereco_cliente  inet,
    -- Informado pelo cliente em app.correlation_id; serve só para rastrear
    -- a requisição, não como prova de identidade.
    correlacao        text,
    chave             jsonb,
    dados_antes       jsonb,
    dados_depois      jsonb,
    colunas_alteradas text[],
    CONSTRAINT ck_registro_operacao
        CHECK (operacao IN ('INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'EXPURGO'))
);
COMMENT ON TABLE auditoria.registro IS
    'Trilha de auditoria por trigger (migration 022). Somente inserção pela função auditoria.registrar().';

-- Histórico de um registro: WHERE tabela_nome = ... AND chave @> '{"id": "..."}'
CREATE INDEX idx_registro_tabela_data ON auditoria.registro (schema_nome, tabela_nome, ocorrido_em);
CREATE INDEX idx_registro_chave ON auditoria.registro USING gin (chave jsonb_path_ops);
CREATE INDEX idx_registro_data ON auditoria.registro USING brin (ocorrido_em);
CREATE INDEX idx_registro_usuario_data ON auditoria.registro (usuario_sessao, ocorrido_em);

-- Colunas cujo valor nunca vai para a trilha (segredos e dados pessoais).
-- O nome da coluna continua em colunas_alteradas; o valor vira "[OCULTO]".
CREATE TABLE auditoria.coluna_sensivel (
    schema_nome text NOT NULL,
    tabela_nome text NOT NULL,
    coluna_nome text NOT NULL,
    motivo      text NOT NULL,
    PRIMARY KEY (schema_nome, tabela_nome, coluna_nome)
);
INSERT INTO auditoria.coluna_sensivel VALUES
    ('public',          'empresa',         'senha_hash',         'credencial'),
    ('usuarios',        'user_account',    'password_hash',      'credencial'),
    ('usuarios',        'service_account', 'client_secret_hash', 'credencial'),
    ('usuarios',        'refresh_token',   'token_hash',         'credencial'),
    ('transportadoras', 'motorista',       'cnh_numero',         'dado pessoal (LGPD)'),
    ('transportadoras', 'motorista',       'telefone',           'dado pessoal (LGPD)'),
    ('logistica',       'entrega',         'motorista_telefone', 'dado pessoal (LGPD)');

-- Tabelas com trigger de auditoria e o modo usado.
--   COMPLETO   : INSERT, UPDATE, DELETE e TRUNCATE.
--   ALTERACOES : só UPDATE, DELETE e TRUNCATE. Para tabelas que já são
--                histórico (inserir é o uso normal; alterar ou apagar é suspeito).
CREATE TABLE auditoria.tabela_monitorada (
    schema_nome text        NOT NULL,
    tabela_nome text        NOT NULL,
    modo        text        NOT NULL CHECK (modo IN ('COMPLETO', 'ALTERACOES')),
    ativado_em  timestamptz NOT NULL DEFAULT now(),
    ativado_por text        NOT NULL DEFAULT session_user,
    PRIMARY KEY (schema_nome, tabela_nome)
);

-- ---------------------------------------------------------------------------
-- Classificação das tabelas (fonte única para a ativação e para a cobertura)
-- ---------------------------------------------------------------------------
CREATE FUNCTION auditoria.classificar(p_schema text, p_tabela text)
RETURNS text
LANGUAGE sql IMMUTABLE
SET search_path = pg_catalog, pg_temp
AS $$
    SELECT CASE
        -- 13 tabelas base do DR-BD-002: trigger proibido pelo contrato.
        WHEN p_schema = 'public' AND p_tabela IN (
            'perfil', 'empresa', 'empresa_perfil', 'endereco', 'categoria_produto',
            'produto', 'processo_negociacao', 'fornecimento', 'demanda', 'pedido',
            'transportadora', 'solicitacao_frete', 'cotacao_frete') THEN 'BASE'
        -- Controle técnico: filas, idempotência, relógio e versões de migration.
        WHEN p_tabela IN ('outbox', 'outbox_message', 'processed_events', 'idempotency_keys',
                          'relogio', '__EFMigrationsHistory', 'alembic_version', 'schema_migrations')
            THEN 'TECNICA'
        -- Tabelas que já são histórico: auditar só alteração e exclusão.
        WHEN (p_schema, p_tabela) IN (('usuarios', 'auth_audit_log'), ('pedidos', 'audit_log'),
                                      ('pedidos', 'pedido_historico'), ('logistica', 'evento_rastreio'))
            THEN 'HISTORICO'
        ELSE 'NEGOCIO'
    END
$$;

-- ---------------------------------------------------------------------------
-- Função dos triggers (slide 20: SECURITY DEFINER com search_path fixo e
-- EXECUTE revogado). Roda como o dono do schema auditoria, por isso os
-- serviços não precisam, e não recebem, nenhum privilégio na trilha.
-- Argumentos do trigger: [0] colunas da PK, [1] colunas sensíveis (vírgulas).
-- ---------------------------------------------------------------------------
CREATE FUNCTION auditoria.registrar()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    v_pk        text[] := string_to_array(nullif(TG_ARGV[0], ''), ',');
    v_sensiveis text[] := string_to_array(nullif(TG_ARGV[1], ''), ',');
    v_antes     jsonb;
    v_depois    jsonb;
    v_alteradas text[];
    v_chave     jsonb;
    v_coluna    text;
BEGIN
    IF TG_LEVEL = 'STATEMENT' THEN   -- TRUNCATE
        INSERT INTO auditoria.registro (schema_nome, tabela_nome, operacao, aplicacao,
                                        endereco_cliente, correlacao)
        VALUES (TG_TABLE_SCHEMA, TG_TABLE_NAME, TG_OP, current_setting('application_name', true),
                inet_client_addr(), current_setting('app.correlation_id', true));
        RETURN NULL;
    END IF;

    IF TG_OP IN ('UPDATE', 'DELETE') THEN v_antes  := to_jsonb(OLD); END IF;
    IF TG_OP IN ('INSERT', 'UPDATE') THEN v_depois := to_jsonb(NEW); END IF;

    IF TG_OP = 'UPDATE' THEN
        SELECT array_agg(d.k ORDER BY d.k) INTO v_alteradas
        FROM jsonb_each(v_depois) AS d(k, v)
        WHERE v_antes -> d.k IS DISTINCT FROM d.v;
        IF v_alteradas IS NULL THEN
            RETURN NULL;   -- UPDATE sem mudança de valor: nada a registrar
        END IF;
    END IF;

    -- Colunas sensíveis: o valor vira "[OCULTO]" (null continua null).
    FOREACH v_coluna IN ARRAY coalesce(v_sensiveis, '{}'::text[]) LOOP
        IF v_antes -> v_coluna IS NOT NULL AND v_antes -> v_coluna <> 'null'::jsonb THEN
            v_antes := jsonb_set(v_antes, ARRAY[v_coluna], '"[OCULTO]"');
        END IF;
        IF v_depois -> v_coluna IS NOT NULL AND v_depois -> v_coluna <> 'null'::jsonb THEN
            v_depois := jsonb_set(v_depois, ARRAY[v_coluna], '"[OCULTO]"');
        END IF;
    END LOOP;

    IF v_pk IS NOT NULL THEN
        SELECT jsonb_object_agg(c, coalesce(v_depois, v_antes) -> c) INTO v_chave
        FROM unnest(v_pk) AS c;
    END IF;

    INSERT INTO auditoria.registro (schema_nome, tabela_nome, operacao, aplicacao, endereco_cliente,
                                    correlacao, chave, dados_antes, dados_depois, colunas_alteradas)
    VALUES (TG_TABLE_SCHEMA, TG_TABLE_NAME, TG_OP, current_setting('application_name', true),
            inet_client_addr(), current_setting('app.correlation_id', true), v_chave,
            v_antes, v_depois, v_alteradas);
    RETURN NULL;
END
$$;
REVOKE ALL ON FUNCTION auditoria.registrar() FROM PUBLIC;

-- ---------------------------------------------------------------------------
-- A trilha não pode ser alterada nem apagada, nem pelo dono por engano.
-- O expurgo só acontece por auditoria.expurgar(), que também deixa registro.
-- ---------------------------------------------------------------------------
CREATE FUNCTION auditoria.bloquear_alteracao()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    IF TG_OP = 'DELETE' AND current_setting('auditoria.expurgo_autorizado', true) = 'sim' THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'A trilha de auditoria não pode ser alterada nem apagada (%).', TG_OP
        USING ERRCODE = 'insufficient_privilege';
END
$$;
REVOKE ALL ON FUNCTION auditoria.bloquear_alteracao() FROM PUBLIC;

CREATE TRIGGER bloquear_alteracao
    BEFORE UPDATE OR DELETE ON auditoria.registro
    FOR EACH ROW EXECUTE FUNCTION auditoria.bloquear_alteracao();
CREATE TRIGGER bloquear_truncate
    BEFORE TRUNCATE ON auditoria.registro
    FOR EACH STATEMENT EXECUTE FUNCTION auditoria.bloquear_alteracao();

-- Expurgo por retenção (exige DELETE na trilha: só o dono). Registra a operação.
CREATE FUNCTION auditoria.expurgar(p_antes_de timestamptz)
RETURNS bigint
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    v_linhas bigint;
BEGIN
    IF p_antes_de > now() - interval '90 days' THEN
        RAISE EXCEPTION 'Retenção mínima de 90 dias: informe uma data anterior a %.', now() - interval '90 days';
    END IF;
    PERFORM set_config('auditoria.expurgo_autorizado', 'sim', true);
    DELETE FROM auditoria.registro WHERE ocorrido_em < p_antes_de;
    GET DIAGNOSTICS v_linhas = ROW_COUNT;
    PERFORM set_config('auditoria.expurgo_autorizado', 'nao', true);
    INSERT INTO auditoria.registro (schema_nome, tabela_nome, operacao, dados_depois)
    VALUES ('auditoria', 'registro', 'EXPURGO',
            jsonb_build_object('antes_de', p_antes_de, 'linhas_removidas', v_linhas));
    RETURN v_linhas;
END
$$;
REVOKE ALL ON FUNCTION auditoria.expurgar(timestamptz) FROM PUBLIC;

-- ---------------------------------------------------------------------------
-- Ativação (também para tabelas criadas no futuro: slide 10)
-- ---------------------------------------------------------------------------
CREATE FUNCTION auditoria.ativar(p_tabela regclass, p_modo text DEFAULT NULL)
RETURNS text
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    v_schema    text;
    v_nome      text;
    v_classe    text;
    v_modo      text;
    v_pk        text;
    v_sensiveis text;
    v_eventos   text;
BEGIN
    SELECT n.nspname, c.relname INTO v_schema, v_nome
    FROM pg_class AS c JOIN pg_namespace AS n ON n.oid = c.relnamespace
    WHERE c.oid = p_tabela AND c.relkind IN ('r', 'p');
    IF v_nome IS NULL THEN
        RAISE EXCEPTION '% não é uma tabela.', p_tabela;
    END IF;
    IF v_schema = 'auditoria' THEN
        RAISE EXCEPTION 'As tabelas do schema auditoria não são monitoradas por trigger.';
    END IF;

    v_classe := auditoria.classificar(v_schema, v_nome);
    v_modo := coalesce(p_modo, CASE v_classe WHEN 'HISTORICO' THEN 'ALTERACOES' ELSE 'COMPLETO' END);
    IF v_modo NOT IN ('COMPLETO', 'ALTERACOES') THEN
        RAISE EXCEPTION 'Modo inválido: %. Use COMPLETO ou ALTERACOES.', v_modo;
    END IF;
    IF v_classe = 'BASE' AND p_modo IS NULL THEN
        RAISE EXCEPTION '%.% é tabela base do DR-BD-002, que proíbe trigger. Informe o modo explicitamente '
                        'somente depois de revisar o contrato e o 05_testes_aceitacao.sql.', v_schema, v_nome;
    END IF;

    SELECT string_agg(a.attname, ',' ORDER BY array_position(i.indkey::int2[], a.attnum))
    INTO v_pk
    FROM pg_index AS i
    JOIN pg_attribute AS a ON a.attrelid = i.indrelid AND a.attnum = ANY (i.indkey::int2[])
    WHERE i.indrelid = p_tabela AND i.indisprimary;

    SELECT string_agg(coluna_nome, ',' ORDER BY coluna_nome) INTO v_sensiveis
    FROM auditoria.coluna_sensivel WHERE schema_nome = v_schema AND tabela_nome = v_nome;

    v_eventos := CASE v_modo WHEN 'COMPLETO' THEN 'INSERT OR UPDATE OR DELETE' ELSE 'UPDATE OR DELETE' END;

    -- Prefixo zz_: dispara depois dos outros triggers AFTER da tabela.
    EXECUTE format('DROP TRIGGER IF EXISTS zz_auditoria ON %s', p_tabela);
    EXECUTE format('DROP TRIGGER IF EXISTS zz_auditoria_truncate ON %s', p_tabela);
    EXECUTE format('CREATE TRIGGER zz_auditoria AFTER %s ON %s FOR EACH ROW '
                   'EXECUTE FUNCTION auditoria.registrar(%L, %L)',
                   v_eventos, p_tabela, coalesce(v_pk, ''), coalesce(v_sensiveis, ''));
    EXECUTE format('CREATE TRIGGER zz_auditoria_truncate AFTER TRUNCATE ON %s FOR EACH STATEMENT '
                   'EXECUTE FUNCTION auditoria.registrar()', p_tabela);

    INSERT INTO auditoria.tabela_monitorada (schema_nome, tabela_nome, modo)
    VALUES (v_schema, v_nome, v_modo)
    ON CONFLICT (schema_nome, tabela_nome)
    DO UPDATE SET modo = EXCLUDED.modo, ativado_em = now(), ativado_por = session_user;

    RETURN format('%I.%I: %s', v_schema, v_nome, v_modo);
END
$$;
REVOKE ALL ON FUNCTION auditoria.ativar(regclass, text) FROM PUBLIC;

CREATE FUNCTION auditoria.desativar(p_tabela regclass)
RETURNS void
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    EXECUTE format('DROP TRIGGER IF EXISTS zz_auditoria ON %s', p_tabela);
    EXECUTE format('DROP TRIGGER IF EXISTS zz_auditoria_truncate ON %s', p_tabela);
    DELETE FROM auditoria.tabela_monitorada AS t
    USING pg_class AS c JOIN pg_namespace AS n ON n.oid = c.relnamespace
    WHERE c.oid = p_tabela AND t.schema_nome = n.nspname AND t.tabela_nome = c.relname;
END
$$;
REVOKE ALL ON FUNCTION auditoria.desativar(regclass) FROM PUBLIC;

-- Reaplica os triggers (depois de mudar auditoria.coluna_sensivel ou a PK).
CREATE FUNCTION auditoria.reaplicar()
RETURNS SETOF text
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    t record;
BEGIN
    FOR t IN SELECT schema_nome, tabela_nome, modo FROM auditoria.tabela_monitorada ORDER BY 1, 2 LOOP
        RETURN NEXT auditoria.ativar(format('%I.%I', t.schema_nome, t.tabela_nome)::regclass, t.modo);
    END LOOP;
END
$$;
REVOKE ALL ON FUNCTION auditoria.reaplicar() FROM PUBLIC;

-- ---------------------------------------------------------------------------
-- Cobertura: toda tabela do banco e se ela está sendo auditada.
-- SEM_AUDITORIA indica tabela nova que precisa de auditoria.ativar().
-- ---------------------------------------------------------------------------
CREATE VIEW auditoria.cobertura AS
SELECT n.nspname AS schema_nome,
       c.relname AS tabela_nome,
       auditoria.classificar(n.nspname, c.relname) AS classe,
       m.modo,
       CASE
           WHEN m.modo IS NOT NULL AND g.tgenabled IN ('O', 'A') THEN 'AUDITADA'
           WHEN m.modo IS NOT NULL THEN 'TRIGGER AUSENTE OU DESABILITADO'
           WHEN auditoria.classificar(n.nspname, c.relname) = 'BASE' THEN 'FORA: tabela base do DR-BD-002'
           WHEN auditoria.classificar(n.nspname, c.relname) = 'TECNICA' THEN 'FORA: controle técnico'
           ELSE 'SEM_AUDITORIA'
       END AS situacao
FROM pg_class AS c
JOIN pg_namespace AS n ON n.oid = c.relnamespace
LEFT JOIN auditoria.tabela_monitorada AS m ON m.schema_nome = n.nspname AND m.tabela_nome = c.relname
LEFT JOIN pg_trigger AS g ON g.tgrelid = c.oid AND g.tgname = 'zz_auditoria'
WHERE c.relkind IN ('r', 'p')
  AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast', 'auditoria')
  AND n.nspname NOT LIKE 'pg\_temp\_%';

-- ---------------------------------------------------------------------------
-- Ativa em todas as tabelas de negócio e de histórico existentes.
-- ---------------------------------------------------------------------------
DO $ativar$
DECLARE
    t record;
BEGIN
    FOR t IN
        SELECT c.oid::regclass AS tabela
        FROM pg_class AS c JOIN pg_namespace AS n ON n.oid = c.relnamespace
        WHERE c.relkind IN ('r', 'p')
          AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast', 'auditoria')
          AND n.nspname NOT LIKE 'pg\_temp\_%'
          AND auditoria.classificar(n.nspname, c.relname) IN ('NEGOCIO', 'HISTORICO')
        ORDER BY n.nspname, c.relname
    LOOP
        PERFORM auditoria.ativar(t.tabela);
    END LOOP;
END
$ativar$;

-- ---------------------------------------------------------------------------
-- Papel de auditor (slide 7: acesso às evidências, sem DML de negócio).
-- Sem LOGIN: a Infra concede a um login pessoal. Nenhum svc_* acessa a trilha.
-- ---------------------------------------------------------------------------
DO $papel$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'auditoria_leitor') THEN
        CREATE ROLE auditoria_leitor NOLOGIN;
    END IF;
END
$papel$;
GRANT USAGE ON SCHEMA auditoria TO auditoria_leitor;
GRANT SELECT ON auditoria.registro, auditoria.tabela_monitorada,
                auditoria.coluna_sensivel, auditoria.cobertura TO auditoria_leitor;

COMMIT;
