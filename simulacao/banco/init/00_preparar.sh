#!/bin/bash
# Prepara o banco portal_b2b da simulação, na mesma ordem dos testes de integração e do pipeline do BDSD:
# usuários dos serviços, 01_estrutura.sql, 02_carga_perfis.sql, permissões do kit e migrations/*.sql.
# Roda uma vez, na primeira subida do contêiner (docker-entrypoint-initdb.d).
set -euo pipefail

psql() { command psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --no-psqlrc -q "$@"; }

psql --dbname postgres <<SQL
CREATE ROLE svc_produtos LOGIN PASSWORD '${SVC_SENHA}';
CREATE ROLE svc_fornecimentos LOGIN PASSWORD '${SVC_SENHA}';
SQL

psql --dbname "$POSTGRES_DB" -f /bdsd/01_estrutura.sql
psql --dbname "$POSTGRES_DB" -f /bdsd/02_carga_perfis.sql
psql --dbname "$POSTGRES_DB" <<SQL
GRANT USAGE ON SCHEMA public TO svc_produtos, svc_fornecimentos;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO svc_produtos, svc_fornecimentos;
SQL

for arquivo in /bdsd/migrations/*.sql; do
    echo "aplicando $(basename "$arquivo")"
    psql --dbname "$POSTGRES_DB" -f "$arquivo"
done
echo "banco portal_b2b pronto"
