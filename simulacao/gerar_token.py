"""Gera um token RS256 no formato do Identity-Service, assinado com a chave de teste da simulação.

Uso (dentro da simulação): docker compose run --rm token [ESCOPO] [EMPRESA]
  ESCOPO: SUPPLIER (padrão), BUYER, TENANT_ADMIN ou CARRIER
  EMPRESA: UUID da empresa (tenant_id); padrão 11111111-1111-4111-8111-111111111111
O token vale 1 hora.
"""

import sys
import time
import uuid

import jwt

escopo = sys.argv[1] if len(sys.argv) > 1 else "SUPPLIER"
empresa = sys.argv[2] if len(sys.argv) > 2 else "11111111-1111-4111-8111-111111111111"
if escopo not in ("SUPPLIER", "BUYER", "TENANT_ADMIN", "CARRIER"):
    sys.exit("escopo inválido: use SUPPLIER, BUYER, TENANT_ADMIN ou CARRIER")

claims = {
    "sub": str(uuid.uuid4()), "iss": "identity-service", "aud": "b2b-platform", "exp": int(time.time()) + 3600,
    "tenant_id": empresa, "allowed_tenants": [empresa], "active_scope": escopo, "view_mode": "SINGLE",
    "group_id": "22222222-2222-4222-8222-222222222222",
}
with open("/chaves/privada.pem", encoding="utf-8") as arquivo:
    print(jwt.encode(claims, arquivo.read(), algorithm="RS256", headers={"kid": "teste-integracao"}))
