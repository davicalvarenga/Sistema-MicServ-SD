-- Sugestão ao grupo de Banco de Dados (zzMaverick/BDSD), para entrar em migrations/ depois da 012.
-- Aplicada em 07/12/2026 como migrations/013_leitura_ofertas_produtos.sql (BDSD 0c58e32). Fica só como registro.
-- O produtos-service não deixa alterar nem excluir produto que já tem fornecimento (RN da ESP-PRD-001).
-- Desde a 008, a oferta do fornecedor fica em fornecimentos.oferta, que o svc_produtos não pode ler:
-- a exclusão continua barrada pela chave estrangeira, mas a alteração passa e o campo
-- com_movimentacao volta false. Esta migração só dá leitura dessa tabela ao svc_produtos.
-- Pode rodar mais de uma vez e passa no pipeline sem a role (só avisa com NOTICE).
BEGIN;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'svc_produtos') THEN
        GRANT USAGE ON SCHEMA fornecimentos TO svc_produtos;
        GRANT SELECT ON fornecimentos.oferta TO svc_produtos;
    ELSE
        RAISE NOTICE 'svc_produtos não existe; reexecute os GRANTs depois de criá-la.';
    END IF;
END $$;

COMMIT;
