-- #35. O dono de uma tabela de domínio continua podendo fazer migrations,
-- mas a retirada da auditoria exige acesso ao cadastro protegido da 022.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = pg_catalog, pg_temp;

-- Texto canônico com nomes qualificados, eventos, função e argumentos de
-- mascaramento. A ausência de um dos dois gatilhos muda o resultado.
CREATE FUNCTION auditoria.definicoes_ativas(p_tabela regclass)
RETURNS text[]
LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp
AS $$
    SELECT ARRAY(
        SELECT pg_get_triggerdef(t.oid)
        FROM pg_trigger AS t
        WHERE t.tgrelid = p_tabela
          AND t.tgname IN ('zz_auditoria', 'zz_auditoria_truncate')
          AND t.tgfoid = 'auditoria.registrar()'::regprocedure
          AND t.tgenabled IN ('O', 'A')
          AND t.tgqual IS NULL
        ORDER BY t.tgname
    )
$$;
REVOKE ALL ON FUNCTION auditoria.definicoes_ativas(regclass) FROM PUBLIC;

ALTER TABLE auditoria.tabela_monitorada ADD COLUMN definicoes text[];

-- A retirada autorizada do cadastro e dos gatilhos é atômica. O lock
-- serializa a manutenção com o DML e com outras chamadas de ativar/desativar.
CREATE OR REPLACE FUNCTION auditoria.desativar(p_tabela regclass)
RETURNS void
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    EXECUTE format('LOCK TABLE %s IN ACCESS EXCLUSIVE MODE', p_tabela);
    DELETE FROM auditoria.tabela_monitorada AS m
    USING pg_class AS c JOIN pg_namespace AS n ON n.oid = c.relnamespace
    WHERE c.oid = p_tabela AND m.schema_nome = n.nspname AND m.tabela_nome = c.relname;

    EXECUTE format('DROP TRIGGER IF EXISTS zz_auditoria ON %s', p_tabela);
    EXECUTE format('DROP TRIGGER IF EXISTS zz_auditoria_truncate ON %s', p_tabela);
END
$$;

CREATE OR REPLACE FUNCTION auditoria.ativar(p_tabela regclass, p_modo text DEFAULT NULL)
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
    PERFORM auditoria.desativar(p_tabela);
    EXECUTE format('CREATE TRIGGER zz_auditoria AFTER %s ON %s FOR EACH ROW '
                   'EXECUTE FUNCTION auditoria.registrar(%L, %L)',
                   v_eventos, p_tabela, coalesce(v_pk, ''), coalesce(v_sensiveis, ''));
    EXECUTE format('CREATE TRIGGER zz_auditoria_truncate AFTER TRUNCATE ON %s FOR EACH STATEMENT '
                   'EXECUTE FUNCTION auditoria.registrar()', p_tabela);

    INSERT INTO auditoria.tabela_monitorada (schema_nome, tabela_nome, modo, definicoes)
    VALUES (v_schema, v_nome, v_modo, auditoria.definicoes_ativas(p_tabela));

    RETURN format('%I.%I: %s', v_schema, v_nome, v_modo);
END
$$;
-- Reinstala a partir do cadastro da 022, inclusive onde um gatilho já
-- estava ausente. A guarda e os gatilhos passam a valer no mesmo COMMIT.
SELECT count(*) FROM auditoria.reaplicar();
ALTER TABLE auditoria.tabela_monitorada
    ALTER COLUMN definicoes SET NOT NULL,
    ADD CONSTRAINT ck_par_gatilhos CHECK (cardinality(definicoes) = 2);

CREATE FUNCTION auditoria.proteger_gatilhos()
RETURNS event_trigger
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    alvo record;
BEGIN
    SELECT m.schema_nome, m.tabela_nome INTO alvo
    FROM auditoria.tabela_monitorada AS m
    WHERE m.definicoes IS DISTINCT FROM
          auditoria.definicoes_ativas(to_regclass(format('%I.%I', m.schema_nome, m.tabela_nome)))
    ORDER BY m.schema_nome, m.tabela_nome
    LIMIT 1;

    IF FOUND THEN
        -- Um INSERT na mesma transação seria desfeito junto com o DDL.
        RAISE LOG 'BDSD_AUDITORIA_DDL_RECUSADO login=% papel=% comando=% tabela=%.%',
            session_user, current_setting('role'), tg_tag, alvo.schema_nome, alvo.tabela_nome;
        RAISE EXCEPTION 'DDL recusado: os gatilhos de auditoria de %.% devem permanecer ativos.',
            alvo.schema_nome, alvo.tabela_nome USING ERRCODE = '42501';
    END IF;
END
$$;
REVOKE ALL ON FUNCTION auditoria.proteger_gatilhos() FROM PUBLIC;

CREATE EVENT TRIGGER proteger_gatilhos_auditoria
    ON ddl_command_end
    WHEN TAG IN ('ALTER TABLE', 'ALTER SCHEMA', 'CREATE TRIGGER', 'ALTER TRIGGER',
                 'DROP TRIGGER', 'DROP TABLE', 'DROP SCHEMA', 'DROP FUNCTION', 'DROP OWNED')
    EXECUTE FUNCTION auditoria.proteger_gatilhos();
ALTER EVENT TRIGGER proteger_gatilhos_auditoria ENABLE ALWAYS;

COMMIT;
