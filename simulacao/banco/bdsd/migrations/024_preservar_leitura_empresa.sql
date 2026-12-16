-- #34. Reconciliar a leitura de empresa com a 021 inclusive em instalações
-- onde o runner da Infra ainda reaplica o GRANT geral depois das migrations.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = pg_catalog, pg_temp;

CREATE FUNCTION auditoria.restringir_leitura_empresa()
RETURNS void
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    papeis name[];
    papel name;
BEGIN
    SELECT ARRAY(
        SELECT rolname FROM pg_roles
        WHERE rolname IN ('svc_logistica', 'svc_transportadoras', 'svc_fornecimentos')
          AND has_column_privilege(oid, 'public.empresa', 'senha_hash', 'SELECT')
        ORDER BY rolname
    ) INTO papeis;

    -- Remova todas as concessões indevidas antes de restaurar a lista de
    -- leitura: os GRANTs por coluna também disparam o evento desta migration.
    FOREACH papel IN ARRAY papeis LOOP
        EXECUTE format('REVOKE SELECT ON TABLE public.empresa FROM %I', papel);
        EXECUTE format('REVOKE SELECT (senha_hash) ON public.empresa FROM %I', papel);
        IF has_column_privilege(papel, 'public.empresa', 'senha_hash', 'SELECT') THEN
            RAISE EXCEPTION 'Revisar concessão herdada de leitura em public.empresa para %.', papel
                USING ERRCODE = '42501';
        END IF;
    END LOOP;

    FOREACH papel IN ARRAY papeis LOOP
        IF papel = 'svc_fornecimentos' THEN
            EXECUTE format('GRANT SELECT (id) ON public.empresa TO %I', papel);
        ELSE
            EXECUTE format('GRANT SELECT (id, nome_fantasia, razao_social, telefone) ON public.empresa TO %I', papel);
        END IF;
    END LOOP;
END
$$;
REVOKE ALL ON FUNCTION auditoria.restringir_leitura_empresa() FROM PUBLIC;
SELECT auditoria.restringir_leitura_empresa();

CREATE FUNCTION auditoria.conferir_leitura_empresa_apos_grant()
RETURNS event_trigger
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    PERFORM auditoria.restringir_leitura_empresa();
END
$$;
REVOKE ALL ON FUNCTION auditoria.conferir_leitura_empresa_apos_grant() FROM PUBLIC;

CREATE EVENT TRIGGER preservar_leitura_empresa ON ddl_command_end
    WHEN TAG IN ('GRANT') EXECUTE FUNCTION auditoria.conferir_leitura_empresa_apos_grant();
ALTER EVENT TRIGGER preservar_leitura_empresa ENABLE ALWAYS;
COMMIT;
