-- Carga de teste para o grupo de Banco de Dados (zzMaverick/BDSD): copia as empresas do Identity
-- (usuarios.tenant) para public.empresa, com o mesmo id, para destravar os testes na AWS.
--
-- Por que: o empresa_id do token é o id de usuarios.tenant, e oferta, demanda, pedido e
-- transportadora gravam esse id com chave estrangeira para public.empresa, onde hoje ninguém grava.
--
-- O que faz, só para os tenants que ainda não estão em public.empresa:
-- 1. public.empresa: mesmo id, CNPJ, razão social e situação do tenant. email e senha_hash são
--    obrigatórios e o tenant não tem nenhum dos dois (o login fica no Identity), então recebem
--    <tenant_id>@identity.invalid e '!IDENTITY_MANAGED!', que não serve para login.
--    Os mesmos valores da migração 010 que o grupo de BD escreveu e reverteu em 06/12/2026.
-- 2. public.empresa_perfil: BUYER vira COMPRADOR, SUPPLIER vira FORNECEDOR e CARRIER vira
--    TRANSPORTADORA. TENANT_ADMIN não é perfil de empresa.
-- 3. public.endereco principal, para quem ainda não tem: latitude e longitude do tenant. O tenant
--    não guarda cidade nem UF; a cidade e a UF abaixo são DADO DE TESTE (tipo = 'CARGA_TESTE').
--    Podem não bater com as coordenadas; troque no lugar marcado se quiser outra cidade.
--    O fornecimentos-service usa esse endereço como origem da oferta e a Logística, para o frete.
--
-- Limite: copia só os tenants que existem quando roda. Empresa cadastrada depois no Identity não
-- aparece sozinha; basta rodar de novo. A solução definitiva (gatilho, consumidor do evento
-- empresa_cadastrada ou o Identity gravando nas duas tabelas) ainda precisa ser combinada.
--
-- Pode rodar mais de uma vez: não altera nem duplica o que já existe.
-- Precisa das migrações 001 a 004 (schema usuarios). Roda com o usuário administrador do RDS.
-- Testado em PostgreSQL 17.6 sobre o BDSD 6532bbb (baseline e migrations 001 a 012).
-- Situação em 07/12/2026: adotada pelo grupo de BD sem o endereço, como migrations/016_carga_empresas_identity.sql.

BEGIN;

-- tenant_scope tem RLS forçada; app.auth_flow libera a leitura só nesta transação (igual à 010 revertida)
SELECT pg_catalog.set_config('app.auth_flow', 'true', true);

-- 1. Empresas
INSERT INTO public.empresa (id, razao_social, cnpj, email, senha_hash, status)
SELECT t.id,
       left(btrim(t.legal_name), 150),
       t.cnpj,
       t.id::text || '@identity.invalid',
       '!IDENTITY_MANAGED!',
       CASE t.status WHEN 'SUSPENDED' THEN 'SUSPENSA' ELSE 'ATIVA' END
FROM usuarios.tenant t
ON CONFLICT DO NOTHING;

-- 2. Perfis
INSERT INTO public.empresa_perfil (empresa_id, perfil_id, ativo)
SELECT s.tenant_id, p.id, s.is_active
FROM usuarios.tenant_scope s
JOIN public.perfil p ON p.nome = CASE s.scope WHEN 'BUYER' THEN 'COMPRADOR'
                                              WHEN 'SUPPLIER' THEN 'FORNECEDOR'
                                              WHEN 'CARRIER' THEN 'TRANSPORTADORA' END
JOIN public.empresa e ON e.id = s.tenant_id
ON CONFLICT (empresa_id, perfil_id) DO NOTHING;

-- 3. Endereço principal (cidade e UF de teste)
INSERT INTO public.endereco (empresa_id, tipo, cidade, estado, latitude, longitude, principal)
SELECT t.id, 'CARGA_TESTE', 'Goiânia', 'GO', t.geo_lat, t.geo_lng, TRUE  -- cidade e UF de teste
FROM usuarios.tenant t
JOIN public.empresa e ON e.id = t.id
WHERE NOT EXISTS (SELECT 1 FROM public.endereco x WHERE x.empresa_id = t.id AND x.principal);

SELECT pg_catalog.set_config('app.auth_flow', '', true);

COMMIT;

-- Conferência:
--   SELECT count(*) FROM usuarios.tenant t LEFT JOIN public.empresa e ON e.id = t.id WHERE e.id IS NULL;  -- deve dar 0
--
-- Para desfazer (só funciona enquanto nenhuma oferta, demanda ou pedido apontar para essas empresas):
--   DELETE FROM public.endereco WHERE tipo = 'CARGA_TESTE';
--   DELETE FROM public.empresa_perfil WHERE empresa_id IN (SELECT id FROM public.empresa WHERE email LIKE '%@identity.invalid');
--   DELETE FROM public.empresa WHERE email LIKE '%@identity.invalid';
