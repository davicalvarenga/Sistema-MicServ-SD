-- Migração sugerida ao grupo de Banco de Dados (zzMaverick/BDSD#7)
-- Para entrar em migrations/ do BDSD, por exemplo como migrations/001_fornecimento_sem_negociacao_e_processed_events.sql
--
-- 1. public.fornecimento.negociacao_id aceita nulo: no fluxo do documento de requisitos do kit, o
--    fornecedor publica o fornecimento (passo 1) antes de existir negociação (passo 5).
-- 2. public.processed_events: registro dos eventos já processados (CT-E04, obrigatório), uma tabela
--    para todos os serviços, separados pela coluna servico.
--
-- Pode rodar mais de uma vez. As permissões só são concedidas às roles svc_* que existirem, então
-- a migração passa na validação do pipeline do BDSD (PostgreSQL 17.6 limpo, sem as roles dos serviços).
-- Testada sobre o 01_estrutura.sql e o 02_carga_perfis.sql do BDSD (commit a547975) em PostgreSQL 17.6.

ALTER TABLE public.fornecimento ALTER COLUMN negociacao_id DROP NOT NULL;

CREATE TABLE IF NOT EXISTS public.processed_events (
    servico      VARCHAR(50)  NOT NULL,
    event_id     VARCHAR(64)  NOT NULL,
    processed_at TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT pk_processed_events PRIMARY KEY (servico, event_id)
);

DO $$
DECLARE
    papel TEXT;
BEGIN
    FOREACH papel IN ARRAY ARRAY[
        'svc_usuarios', 'svc_produtos', 'svc_fornecimentos', 'svc_demanda', 'svc_mercado',
        'svc_negociacao', 'svc_pedidos', 'svc_logistica', 'svc_transportadoras'
    ] LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = papel) THEN
            EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON public.processed_events TO %I', papel);
        END IF;
    END LOOP;
END $$;
