-- BDSD #13 e #25. Permissão para o adaptador de Negociação gravar o vínculo
-- na transação do fornecimento que gera o ID usado por Pedidos.
BEGIN;

DO $$
BEGIN
    IF to_regrole('svc_negociacao') IS NOT NULL THEN
        GRANT INSERT ON fornecimentos.fornecimento_oferta TO svc_negociacao;
    END IF;
END
$$;

COMMIT;
