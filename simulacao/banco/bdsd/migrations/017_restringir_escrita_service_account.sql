-- Issue #28. O provisionamento inicial das contas de serviço foi concluído.
-- Preserva a leitura que o Identity usa durante o login de serviço.
BEGIN;

DO $$
BEGIN
    IF to_regrole('svc_usuarios') IS NULL THEN
        RAISE NOTICE 'Role svc_usuarios ausente na instalação local.';
        RETURN;
    END IF;

    REVOKE INSERT, UPDATE ON usuarios.service_account FROM svc_usuarios;

    IF has_any_column_privilege('svc_usuarios', 'usuarios.service_account', 'INSERT')
        OR has_any_column_privilege('svc_usuarios', 'usuarios.service_account', 'UPDATE')
        OR has_any_column_privilege('identity_app', 'usuarios.service_account', 'INSERT')
        OR has_any_column_privilege('identity_app', 'usuarios.service_account', 'UPDATE') THEN
        RAISE EXCEPTION 'Ainda existe escrita efetiva em usuarios.service_account para o Identity.';
    END IF;

    IF NOT has_table_privilege('svc_usuarios', 'usuarios.service_account', 'SELECT')
        OR NOT has_table_privilege('identity_app', 'usuarios.service_account', 'SELECT') THEN
        RAISE EXCEPTION 'A leitura de usuarios.service_account deve permanecer disponível para o Identity.';
    END IF;
END
$$;

COMMIT;
