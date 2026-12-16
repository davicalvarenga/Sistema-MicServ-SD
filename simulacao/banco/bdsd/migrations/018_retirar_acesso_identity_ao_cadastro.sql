-- Issue #27. Revoga os GRANTs da 015 ao papel identity_app.
-- O acesso de svc_usuarios ao public é administrado pelo kit da Infra.
BEGIN;

REVOKE SELECT, INSERT, UPDATE ON public.empresa, public.empresa_perfil FROM identity_app;
REVOKE SELECT ON public.perfil FROM identity_app;
REVOKE USAGE ON SCHEMA public FROM identity_app;

COMMIT;
