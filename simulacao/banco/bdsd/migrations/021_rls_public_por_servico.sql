-- BDSD #25, comentários de Pedidos, Negociação e Frete e decisão da #27.
-- Executar como proprietário das tabelas, após a 020 e o provisionamento das
-- roles de serviço. O banco limpo sem logins recebe as políticas, sem GRANTs.
-- Coordenar o deploy do adaptador de Produtos e do kit de Infra (ver guia).
-- RLS por serviço. A identificação do comprador por transação é do seguranca_lab.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = pg_catalog, pg_temp;

-- O kit da Infra pode reaplicar DML em todo o public no fim do deploy.
-- Cada operação exige também uma política para o papel em uso. A ausência de
-- política nega a operação. O proprietário continua apto a executar as cargas.
DO $rls$
DECLARE
    tabelas constant text[] := ARRAY[
        'perfil', 'empresa', 'empresa_perfil', 'endereco', 'categoria_produto',
        'produto', 'processo_negociacao', 'negociacao_detalhe', 'negociacao_lance',
        'negociacao_proposta', 'fornecimento', 'demanda', 'pedido', 'transportadora',
        'solicitacao_frete', 'cotacao_frete'
    ];
    tabela text;
    servico record;
    regra record;
    operacao text;
    condicao text;
    objetos text;
BEGIN
    SELECT string_agg(format('public.%I', nome), ', ') INTO objetos FROM unnest(tabelas) AS t(nome);
    FOREACH tabela IN ARRAY tabelas LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', tabela);
        -- Políticas permissivas se somam por OR. Não sobrepor uma configuração
        -- local desconhecida ou a simulação de compradores do laboratório.
        IF EXISTS (SELECT FROM pg_policy WHERE polrelid = format('public.%I', tabela)::regclass) THEN
            RAISE EXCEPTION 'public.% já tem políticas. Confira a configuração antes de aplicar a 021.', tabela;
        END IF;
    END LOOP;

    EXECUTE format('REVOKE ALL PRIVILEGES ON TABLE %s FROM PUBLIC', objetos);
    FOR servico IN
        SELECT oid, rolname, rolsuper, rolbypassrls FROM pg_roles
        WHERE rolname IN ('svc_produtos', 'svc_fornecimentos', 'svc_demanda', 'svc_mercado',
                          'svc_pedidos', 'svc_negociacao', 'svc_logistica', 'svc_transportadoras',
                          'svc_usuarios', 'identity_app')
    LOOP
        IF servico.rolsuper OR servico.rolbypassrls OR EXISTS (
            SELECT FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace
            AND c.relname = ANY(tabelas) AND pg_has_role(servico.oid, c.relowner, 'MEMBER')
        ) THEN
            RAISE EXCEPTION '% pode contornar o RLS do public', servico.rolname;
        END IF;
        EXECUTE format('REVOKE ALL PRIVILEGES ON TABLE %s FROM %I', objetos, servico.rolname);
        IF servico.rolname NOT IN ('identity_app', 'svc_usuarios')
           AND NOT has_schema_privilege(servico.oid, 'public', 'USAGE') THEN
            EXECUTE format('GRANT USAGE ON SCHEMA public TO %I', servico.rolname);
        END IF;
    END LOOP;

    -- Matriz única para GRANT e para as políticas. CURRENT_USER exige o papel
    -- efetivo, sem depender de variáveis fornecidas pela aplicação.
    FOR regra IN SELECT * FROM (VALUES
        ('perfil',               'svc_fornecimentos',  'SELECT'),
        ('empresa',              'svc_fornecimentos',  'SELECT, INSERT'),
        ('empresa',              'svc_logistica',      'SELECT'),
        ('empresa',              'svc_transportadoras','SELECT'),
        ('empresa_perfil',       'svc_fornecimentos',  'SELECT, INSERT'),
        ('endereco',             'svc_fornecimentos',  'SELECT, INSERT, UPDATE'),
        ('endereco',             'svc_pedidos',        'SELECT, INSERT'),
        ('endereco',             'svc_mercado',        'SELECT'),
        ('endereco',             'svc_logistica',      'SELECT, INSERT'),
        ('endereco',             'svc_transportadoras','SELECT'),
        ('categoria_produto',    'svc_produtos',       'SELECT, INSERT'),
        ('produto',              'svc_produtos',       'SELECT, INSERT, UPDATE, DELETE'),
        ('produto',              'svc_demanda',        'SELECT'),
        ('produto',              'svc_pedidos',        'SELECT'),
        ('produto',              'svc_mercado',        'SELECT'),
        ('produto',              'svc_fornecimentos',  'SELECT'),
        ('produto',              'svc_logistica',      'SELECT'),
        ('produto',              'svc_transportadoras','SELECT'),
        ('processo_negociacao',  'svc_negociacao',     'SELECT, INSERT, UPDATE'),
        ('negociacao_detalhe',   'svc_negociacao',     'SELECT, INSERT, UPDATE'),
        ('negociacao_lance',     'svc_negociacao',     'SELECT, INSERT'),
        ('negociacao_proposta',  'svc_negociacao',     'SELECT, INSERT'),
        ('fornecimento',         'svc_negociacao',     'SELECT, INSERT, UPDATE'),
        ('fornecimento',         'svc_mercado',        'SELECT'),
        ('fornecimento',         'svc_pedidos',        'SELECT'),
        ('demanda',              'svc_demanda',        'SELECT, INSERT, UPDATE'),
        ('demanda',              'svc_negociacao',     'SELECT'),
        ('pedido',               'svc_pedidos',        'SELECT, INSERT, UPDATE'),
        ('pedido',               'svc_logistica',      'SELECT'),
        ('pedido',               'svc_transportadoras','SELECT'),
        ('transportadora',       'svc_transportadoras','SELECT, INSERT'),
        ('transportadora',       'svc_logistica',      'SELECT'),
        ('solicitacao_frete',    'svc_logistica',      'SELECT, INSERT, UPDATE'),
        ('solicitacao_frete',    'svc_transportadoras','SELECT'),
        ('cotacao_frete',        'svc_transportadoras','SELECT, INSERT'),
        ('cotacao_frete',        'svc_logistica',      'SELECT, UPDATE')
    ) AS matriz(relacao, papel, operacoes)
    LOOP
        IF to_regrole(regra.papel) IS NOT NULL THEN
            EXECUTE format('GRANT %s ON public.%I TO %I', regra.operacoes, regra.relacao, regra.papel);
        END IF;
        condicao := format('CURRENT_USER = %L', regra.papel);
        FOREACH operacao IN ARRAY string_to_array(regra.operacoes, ', ') LOOP
            EXECUTE format('CREATE POLICY %I ON public.%I FOR %s %s %s',
                regra.papel || '_' || lower(operacao), regra.relacao, operacao,
                CASE WHEN operacao <> 'INSERT' THEN 'USING (' || condicao || ')' ELSE '' END,
                CASE WHEN operacao IN ('INSERT','UPDATE') THEN 'WITH CHECK (' || condicao || ')' ELSE '' END);
        END LOOP;
    END LOOP;
END
$rls$;

-- Produtos precisa saber se há movimentação sem receber os dados das outras
-- áreas. A função pertence ao dono das tabelas. Se perder acesso sem RLS,
-- row_security=off faz a consulta falhar em vez de devolver um falso negativo.
CREATE FUNCTION public.produto_tem_movimentacao(p_id uuid) RETURNS boolean
LANGUAGE sql STABLE STRICT SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
SET row_security = off
BEGIN ATOMIC
    SELECT EXISTS (SELECT FROM public.fornecimento WHERE produto_id = p_id)
        OR EXISTS (SELECT FROM public.demanda WHERE produto_id = p_id)
        OR EXISTS (SELECT FROM public.pedido WHERE produto_id = p_id)
        OR EXISTS (SELECT FROM public.processo_negociacao WHERE produto_id = p_id);
END;
REVOKE ALL ON FUNCTION public.produto_tem_movimentacao(uuid) FROM PUBLIC;

CREATE POLICY produto_editar_sem_movimentacao ON public.produto AS RESTRICTIVE FOR UPDATE
USING (NOT public.produto_tem_movimentacao(id));
CREATE POLICY produto_excluir_sem_movimentacao ON public.produto AS RESTRICTIVE FOR DELETE
USING (NOT public.produto_tem_movimentacao(id));

-- A origem principal é lida por Mercado e Pedidos e preenchida pelo cadastro
-- de oferta. Pedidos e Logística só inserem endereços não principais.
CREATE POLICY endereco_visivel ON public.endereco AS RESTRICTIVE FOR SELECT
USING (
    CURRENT_USER IN ('svc_logistica', 'svc_transportadoras')
    OR principal OR tipo = 'ENTREGA'
);

CREATE POLICY endereco_novo ON public.endereco AS RESTRICTIVE FOR INSERT
WITH CHECK (
    (CURRENT_USER = 'svc_pedidos' AND NOT principal AND tipo = 'ENTREGA')
    OR (CURRENT_USER = 'svc_logistica' AND NOT principal AND tipo IN ('COLETA', 'ENTREGA')
        AND latitude IS NOT NULL AND longitude IS NOT NULL)
    OR (CURRENT_USER = 'svc_fornecimentos' AND principal AND tipo = 'ORIGEM'
        AND NULLIF(btrim(cidade), '') IS NOT NULL AND NULLIF(btrim(estado), '') IS NOT NULL)
);

-- A subconsulta de SELECT enxerga a versão anterior da linha. A comparação
-- impede mudar a empresa, o tipo ou as coordenadas ao completar cidade e UF.
CREATE POLICY endereco_completar ON public.endereco AS RESTRICTIVE FOR UPDATE
USING (principal AND (NULLIF(btrim(cidade), '') IS NULL OR NULLIF(btrim(estado), '') IS NULL))
WITH CHECK (
    principal AND NULLIF(btrim(cidade), '') IS NOT NULL AND NULLIF(btrim(estado), '') IS NOT NULL
    AND EXISTS (
        SELECT FROM public.endereco a WHERE a.id = endereco.id
        AND (to_jsonb(a) - 'cidade' - 'estado') = (to_jsonb(endereco) - 'cidade' - 'estado')
    )
);

CREATE POLICY transportadora_cadastro ON public.transportadora AS RESTRICTIVE FOR INSERT
WITH CHECK (id = empresa_id);

CREATE POLICY solicitacao_status ON public.solicitacao_frete AS RESTRICTIVE FOR UPDATE
USING (true)
WITH CHECK (EXISTS (
    SELECT FROM public.solicitacao_frete a WHERE a.id = solicitacao_frete.id
    AND (to_jsonb(a) - 'status') = (to_jsonb(solicitacao_frete) - 'status')
));

CREATE POLICY cotacao_emitida ON public.cotacao_frete AS RESTRICTIVE FOR INSERT
WITH CHECK (status = 'EMITIDA');

-- RLS e GRANT UPDATE(status) se complementam. Mesmo que a Infra conceda
-- UPDATE na tabela inteira, a Logística não pode mudar valor, prazo ou vínculos.
CREATE POLICY cotacao_decisao ON public.cotacao_frete AS RESTRICTIVE FOR UPDATE
USING (status IN ('EMITIDA', 'VALIDA'))
WITH CHECK (
    status IN ('VALIDA', 'RECUSADA_TARDE', 'VIAGEM_RECUSADA')
    AND EXISTS (
        SELECT FROM public.cotacao_frete a WHERE a.id = cotacao_frete.id
        AND (to_jsonb(a) - 'status') = (to_jsonb(cotacao_frete) - 'status')
    )
);

DO $colunas$
BEGIN
    IF to_regrole('svc_produtos') IS NOT NULL THEN
        GRANT EXECUTE ON FUNCTION public.produto_tem_movimentacao(uuid) TO svc_produtos;
    END IF;
    IF to_regrole('svc_logistica') IS NOT NULL THEN
        REVOKE SELECT ON public.empresa FROM svc_logistica;
        GRANT SELECT (id, nome_fantasia, razao_social, telefone) ON public.empresa TO svc_logistica;
        REVOKE UPDATE ON public.cotacao_frete, public.solicitacao_frete FROM svc_logistica;
        GRANT UPDATE (status) ON public.cotacao_frete, public.solicitacao_frete TO svc_logistica;
    END IF;
    IF to_regrole('svc_transportadoras') IS NOT NULL THEN
        REVOKE SELECT ON public.empresa FROM svc_transportadoras;
        GRANT SELECT (id, nome_fantasia, razao_social, telefone) ON public.empresa TO svc_transportadoras;
    END IF;
    IF to_regrole('svc_fornecimentos') IS NOT NULL THEN
        REVOKE SELECT ON public.empresa FROM svc_fornecimentos;
        GRANT SELECT (id) ON public.empresa TO svc_fornecimentos;
        REVOKE UPDATE ON public.endereco FROM svc_fornecimentos;
        GRANT UPDATE (cidade, estado) ON public.endereco TO svc_fornecimentos;
    END IF;
END
$colunas$;

COMMIT;
