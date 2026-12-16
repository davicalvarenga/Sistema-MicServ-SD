-- BDSD #27 e #30. Habilita o EV-06 antes do deploy do Identity com AUTO_MIGRATE=false.
BEGIN;

SET LOCAL lock_timeout = '5s';

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM usuarios."__EFMigrationsHistory"
        WHERE migration_id = '20261204004614_AddUserProvisioning'
    ) THEN
        RAISE EXCEPTION 'Aplique AddUserProvisioning antes de habilitar o EV-06.';
    END IF;
END
$$;

ALTER TABLE usuarios.outbox_message
    DROP CONSTRAINT IF EXISTS ck_outbox_message_topic,
    ADD CONSTRAINT ck_outbox_message_topic CHECK (topic IN (
        'empresa_cadastrada',
        'tenant_bloqueado',
        'usuario_bloqueado',
        'sessao_comprometida',
        'usuario_cadastrado',
        'empresa_atualizada'
    ));

INSERT INTO usuarios."__EFMigrationsHistory" (migration_id, product_version)
VALUES ('20261208101733_AddEmpresaAtualizadaTopic', '10.0.13')
ON CONFLICT (migration_id) DO NOTHING;

COMMIT;
