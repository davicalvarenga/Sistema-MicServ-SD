-- Issue: SKU e prevenção de produtos duplicados no catálogo.
-- Nome e unidade continuam sendo armazenados como informados; os índices aplicam
-- a normalização somente para comparar: caixa baixa, espaços externos removidos e
-- espaços internos consecutivos reduzidos a um espaço.
BEGIN;

LOCK TABLE public.produto IN ACCESS EXCLUSIVE MODE;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM public.produto
        WHERE nome ~ '^[[:space:]]*$'
    ) THEN
        RAISE EXCEPTION
            'Migration 026 abortada: o catálogo contém nomes de produto vazios ou somente com espaços.';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.produto
        GROUP BY categoria_id,
                 lower(btrim(regexp_replace(nome, '[[:space:]]+', ' ', 'g'))),
                 lower(btrim(regexp_replace(coalesce(unidade_medida, ''), '[[:space:]]+', ' ', 'g')))
        HAVING count(*) > 1
    ) THEN
        RAISE EXCEPTION
            'Migration 026 abortada: há produtos com nomes iguais após normalização na mesma categoria e unidade de medida. Consolide os registros preservando as referências e reaplique a migration.';
    END IF;
END
$$;

ALTER TABLE public.produto
    ADD COLUMN sku VARCHAR(64),
    ADD CONSTRAINT ck_produto_nome_nao_vazio
        CHECK (nome !~ '^[[:space:]]*$'),
    ADD CONSTRAINT ck_produto_sku_nao_vazio
        CHECK (sku IS NULL OR (sku <> '' AND sku = btrim(sku)));

CREATE UNIQUE INDEX uq_produto_nome_normalizado
    ON public.produto (
        categoria_id,
        lower(btrim(regexp_replace(nome, '[[:space:]]+', ' ', 'g'))),
        lower(btrim(regexp_replace(coalesce(unidade_medida, ''), '[[:space:]]+', ' ', 'g')))
    );

CREATE UNIQUE INDEX uq_produto_sku_normalizado
    ON public.produto (upper(btrim(sku)))
    WHERE sku IS NOT NULL;

COMMENT ON COLUMN public.produto.sku IS
    'SKU opcional do catálogo; valores informados são únicos sem distinção de maiúsculas/minúsculas.';

COMMENT ON INDEX public.uq_produto_nome_normalizado IS
    'Impede nomes de produto repetidos após normalizar caixa e sequências de espaços, dentro da mesma categoria e unidade de medida.';

COMMENT ON INDEX public.uq_produto_sku_normalizado IS
    'Impede SKUs repetidos sem distinção de maiúsculas/minúsculas.';

COMMIT;
