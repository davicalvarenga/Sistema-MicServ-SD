"""Teste de fumaça dos serviços de Fornecimento e Produtos no ambiente do kit.

Passa pelo HTTP das quatro instâncias, pelo Redpanda real, pelo PostgreSQL real e
pela validação RS256 com JWKS. Instruções em README.md, nesta pasta.

Uso:
  python teste_fumaca.py gerar-chaves PASTA        # cria PASTA/privada.pem e PASTA/.well-known/jwks.json
  python /script/teste_fumaca.py executar [PASTA]  # num contêiner da rede portal-net; PASTA padrão /t

O teste grava duas empresas em public.empresa (no ambiente real, quem grava é o Identity) com o usuário
do banco do contêiner (DB_HOST, DB_PORT, DB_NAME, DB_USER e DB_PASSWORD). Fora do kit, as URLs e o broker
podem ser trocados por FUMACA_PRODUTOS, FUMACA_FORNECIMENTOS (duas URLs separadas por vírgula) e FUMACA_BROKER.
"""

import os

import json
import pathlib
import sys
import time
import urllib.error
import urllib.request
import uuid

import jwt

KID = "teste-integracao"
P1, P2 = os.environ.get("FUMACA_PRODUTOS", "http://app1-produtos:8102,http://app2-produtos:8102").split(",")
F1, F2 = os.environ.get("FUMACA_FORNECIMENTOS", "http://app1-fornecimentos:8103,http://app2-fornecimentos:8103").split(",")
BROKER = os.environ.get("FUMACA_BROKER", "rp-0:9092")
CHAVES = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else "/t")
EMP1, EMP2, EMP3, GRP = (str(uuid.uuid4()) for _ in range(4))
PG = (f"host={os.environ.get('DB_HOST', 'pg-primary')} port={os.environ.get('DB_PORT', '5432')} "
      f"dbname={os.environ.get('DB_NAME', 'portal_b2b')} user={os.environ.get('DB_USER', 'svc_produtos')} "
      f"password={os.environ.get('DB_PASSWORD', '')} connect_timeout=5")


def gerar_chaves(pasta: str) -> None:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from jwt.algorithms import RSAAlgorithm

    destino = pathlib.Path(pasta)
    (destino / ".well-known").mkdir(parents=True, exist_ok=True)
    privada = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    (destino / "privada.pem").write_bytes(privada.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    jwk = json.loads(RSAAlgorithm.to_jwk(privada.public_key()))
    jwk.update({"kid": KID, "use": "sig", "alg": "RS256"})
    (destino / ".well-known" / "jwks.json").write_text(json.dumps({"keys": [jwk]}), encoding="utf-8")
    print(f"chaves de teste criadas em {destino}")


def token(escopo: str | None = "SUPPLIER", tenant: str | None = "", **extras) -> str:
    """Token no formato do Identity-Service: iss, aud e, depois do switch-context, empresa e escopo."""
    if tenant == "":
        tenant = EMP1  # empresa padrão do teste
    claims = {"sub": str(uuid.uuid4()), "iss": "identity-service", "aud": "b2b-platform", "exp": int(time.time()) + 600,
              "group_id": GRP, "view_mode": "SINGLE"}
    if tenant is not None:
        claims["tenant_id"] = tenant
        claims["allowed_tenants"] = [tenant]
    if escopo is not None:
        claims["active_scope"] = escopo
    claims.update(extras)
    return jwt.encode(claims, (CHAVES / "privada.pem").read_text(), algorithm="RS256", headers={"kid": KID})


def http(metodo, url, corpo=None, tok=None, cabecalhos=None):
    h = {"Content-Type": "application/json", **(cabecalhos or {})}
    if tok:
        h["Authorization"] = "Bearer " + tok
    dados = json.dumps(corpo).encode() if corpo is not None else None
    requisicao = urllib.request.Request(url, data=dados, headers=h, method=metodo)
    try:
        with urllib.request.urlopen(requisicao, timeout=10) as r:
            return r.status, json.loads(r.read() or b"null"), {k.lower(): v for k, v in r.headers.items()}
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null"), {k.lower(): v for k, v in e.headers.items()}


def esperar(condicao, segundos=40, passo=0.5):
    fim = time.time() + segundos
    while time.time() < fim:
        try:
            valor = condicao()
        except Exception:
            valor = None
        if valor:
            return valor
        time.sleep(passo)
    return None


def executar() -> int:
    import psycopg2
    from confluent_kafka import Consumer, Producer

    resultados = []

    def verificar(nome, condicao):
        resultados.append(bool(condicao))
        print(("OK   " if condicao else "FALHA"), nome)

    for url in (P1, P2, F1, F2):
        verificar(f"prontidão de {url}", http("GET", url + "/health/ready")[0] == 200)
    falso = jwt.encode({"sub": "x"}, "segredo-compartilhado", algorithm="HS256")
    s, c, _ = http("GET", P1 + "/api/v1/produtos", tok=falso)
    verificar("token HS256 recusado (401 TOKEN_INVALIDO)", s == 401 and c["codigo"] == "TOKEN_INVALIDO")
    s, c, _ = http("GET", P1 + "/api/v1/produtos", tok=token(None, None, view_mode="NONE", group_id=None, allowed_tenants=[]))
    verificar("token do login, sem empresa, recusado (403 CONTEXTO_NAO_SELECIONADO)", s == 403 and c["codigo"] == "CONTEXTO_NAO_SELECIONADO")

    corr = "fumaca-" + uuid.uuid4().hex[:8]
    s, produto, h = http("POST", P1 + "/api/v1/produtos", {
        "nome": f"Leite integral {corr[-8:]}", "categoria": "LATICINIOS", "unidade": "CX", "tipo_transporte": "REFRIGERADO",
        "peso_unitario_kg": 12.35}, token(), {"X-Correlation-Id": corr})
    verificar("cadastro de produto na instância app1 (201, mesmo X-Correlation-Id)", s == 201 and h.get("x-correlation-id") == corr)
    if s != 201:
        print("RESULTADO: interrompido, o cadastro do produto falhou:", s, produto)
        return 1
    pid = produto["produto_id"]
    nulos = {"cadastrado_por_empresa_id": None, "cadastrado_por_usuario_id": None, "cadastrado_em": None, "atualizado_em": None}
    verificar("consulta do produto na instância app2 (campos de auditoria null, ESP-PRD)", http("GET", f"{P2}/api/v1/produtos/{pid}", tok=token("BUYER"))[1] == {**produto, **nulos})
    grupo = token("SUPPLIER", None, view_mode="MACRO_GROUP", allowed_tenants=[EMP1, EMP2])
    s_lista = http("GET", P2 + "/api/v1/produtos", tok=grupo)[0]
    s, c, _ = http("POST", P1 + "/api/v1/produtos", {"nome": f"Outro {corr[-8:]}", "categoria": "OUTROS", "unidade": "UN",
                                                    "tipo_transporte": "CARGA_SECA"}, grupo)
    verificar("token de grupo econômico: consulta 200 e cadastro 403 CONTEXTO_DE_GRUPO_NAO_PERMITIDO",
              s_lista == 200 and s == 403 and c["codigo"] == "CONTEXTO_DE_GRUPO_NAO_PERMITIDO")

    # Empresas do teste em public.empresa (no ambiente real, quem grava é o Identity). EMP3 fica de fora.
    banco = psycopg2.connect(PG)
    banco.autocommit = True
    with banco.cursor() as cur:
        for i, e in enumerate((EMP1, EMP2)):
            cur.execute("INSERT INTO public.empresa (id, razao_social, cnpj, email, senha_hash) VALUES (%s,%s,%s,%s,'x')",
                        (e, f"Empresa {i}", e.replace("-", "")[:14], f"{e}@t.local"))
    sem_origem = {"produto_id": pid, "preco": 5.5, "quantidade_disponivel": 100}
    s, c, _ = http("POST", F1 + "/api/v1/fornecimentos", sem_origem, token(tenant=EMP3))
    verificar("empresa fora de public.empresa: 422 EMPRESA_NAO_CADASTRADA", s == 422 and c["codigo"] == "EMPRESA_NAO_CADASTRADA")
    s, c, _ = http("POST", F1 + "/api/v1/fornecimentos", sem_origem, token(tenant=EMP2))
    verificar("empresa sem endereço e sem origem no corpo: 422 EMPRESA_SEM_ENDERECO", s == 422 and c["codigo"] == "EMPRESA_SEM_ENDERECO")
    s, c, _ = http("POST", F1 + "/api/v1/fornecimentos", {**sem_origem, "origem": {"cidade": "X", "uf": "ZZ"}}, token(tenant=EMP2))
    verificar("origem com UF inválida: 422 DADOS_INVALIDOS", s == 422 and c["codigo"] == "DADOS_INVALIDOS")
    oferta = {"produto_id": pid, "preco": 5.5, "quantidade_disponivel": 100, "origem": {"cidade": "Goiânia", "uf": "GO"}}

    def cadastrar_fornecimento():
        s, c, _ = http("POST", F2 + "/api/v1/fornecimentos", oferta, token())
        return c if s == 201 else None

    inicio = time.time()
    fornecimento = esperar(cadastrar_fornecimento)
    verificar(f"produto chegou ao fornecimentos pelo Kafka em {time.time() - inicio:.1f}s", fornecimento)
    if not fornecimento:
        print("RESULTADO: interrompido, o fornecimentos não recebeu o produto_cadastrado")
        return 1
    fid = fornecimento["fornecimento_id"]
    with banco.cursor() as cur:
        cur.execute("SELECT cidade, estado, principal FROM public.endereco WHERE empresa_id = %s", (EMP1,))
        enderecos = cur.fetchall()
    verificar("origem informada gravada em public.endereco (Goiânia/GO, principal)", enderecos == [("Goiânia", "GO", True)])
    s, c, _ = http("POST", F1 + "/api/v1/fornecimentos", {**oferta, "origem": {"cidade": "Anápolis", "uf": "GO"}}, token())
    verificar("segunda oferta usa o endereço já gravado, não a origem do corpo",
              s == 201 and c["origem"] == {"cidade": "Goiânia", "uf": "GO"})
    s, c, _ = http("POST", F1 + "/api/v1/fornecimentos", {**oferta, "quantidade_disponivel": 1.5}, token())
    verificar("quantidade com decimal recusada (422 DADOS_INVALIDOS)", s == 422 and c["codigo"] == "DADOS_INVALIDOS")

    # v2.0: o produtos-service consome fornecimento_criado e passa a recusar alteração do produto
    movimentado = esperar(lambda: http("GET", f"{P2}/api/v1/produtos/{pid}", tok=token())[1]["com_movimentacao"])
    s, c, _ = http("PUT", f"{P1}/api/v1/produtos/{pid}", {"nome": "Outro nome", "categoria": "LATICINIOS", "unidade": "CX",
                                                         "tipo_transporte": "REFRIGERADO"}, token())
    verificar("produto marcado com movimentação pelo Kafka e alteração recusada (409 PRODUTO_COM_MOVIMENTACAO)",
              movimentado and s == 409 and c["codigo"] == "PRODUTO_COM_MOVIMENTACAO")

    produtor = Producer({"bootstrap.servers": BROKER, "acks": "all"})

    def publicar(topico, payload, chave):
        envelope = {"eventId": str(uuid.uuid4()), "eventType": topico, "eventVersion": "1.0",
                    "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "source": "teste-fumaca",
                    "correlationId": corr, "aggregateId": chave, "payload": payload}
        produtor.produce(topico, key=chave, value=json.dumps(envelope))
        produtor.flush(10)

    def saldo(disponivel, reservada):
        c = http("GET", f"{F1}/api/v1/fornecimentos/{fid}", tok=token("BUYER"))[1]
        return c["quantidade_disponivel"] == disponivel and c["quantidade_reservada"] == reservada

    pedido = str(uuid.uuid4())
    publicar("pedido_criado", {"pedidoId": pedido, "fornecimentoId": fid, "produtoId": pid, "fornecedorId": EMP1,
                               "quantidade": 4, "status": "CRIADO"}, pedido)
    verificar("pedido_criado reservou 4 (disponível 96, reservada 0: o banco só tem a quantidade)", esperar(lambda: saldo(96, 0)))
    publicar("pedido_criado", {"pedidoId": pedido, "fornecimentoId": fid, "produtoId": pid, "fornecedorId": EMP1,
                               "quantidade": 4, "status": "CRIADO"}, pedido)
    time.sleep(3)
    verificar("mesmo pedido_criado de novo não reserva duas vezes (continua 96)", saldo(96, 0))
    grande = str(uuid.uuid4())
    publicar("pedido_criado", {"pedidoId": grande, "fornecimentoId": fid, "produtoId": pid, "fornecedorId": EMP1,
                               "quantidade": 1000, "status": "CRIADO"}, grande)
    time.sleep(3)
    verificar("pedido acima do saldo não reserva (continua 96)", saldo(96, 0))
    publicar("pedido_atualizado", {"pedidoId": pedido, "fornecimentoId": fid, "status": "CANCELADO"}, pedido)
    verificar("pedido_atualizado CANCELADO liberou a reserva (disponível 100, reservada 0)", esperar(lambda: saldo(100, 0)))
    s, c, _ = http("PATCH", f"{F2}/api/v1/fornecimentos/{fid}", {"preco": 6, "repor": 20}, token(), {"X-Correlation-Id": corr})
    verificar("reposição e novo preço da oferta (PATCH 200, disponível 120, preço 6)",
              s == 200 and c["quantidade_disponivel"] == 120 and c["preco"] == 6)

    consumidor = Consumer({"bootstrap.servers": BROKER, "group.id": "fumaca-" + uuid.uuid4().hex,
                           "auto.offset.reset": "earliest"})
    consumidor.subscribe(["produto_cadastrado", "fornecimento_criado", "estoque_atualizado", "fornecimento_atualizado", "reserva_estoque_recusada"])
    vistos = {}
    fim = time.time() + 30
    while time.time() < fim and len(vistos) < 7:
        m = consumidor.poll(1.0)
        if m is None or m.error():
            continue
        e = json.loads(m.value())
        if e.get("correlationId") == corr or e.get("aggregateId") in (pid, fid):
            vistos[(m.topic(), e["payload"].get("operacao", ""))] = (m.key().decode(), e)
    consumidor.close()
    pc = vistos.get(("produto_cadastrado", ""))
    verificar("produto_cadastrado no Redpanda com chave, correlationId e pesoUnitarioKg",
              pc and pc[0] == pid and pc[1]["correlationId"] == corr and pc[1]["payload"]["pesoUnitarioKg"] == 12.35)
    fc = vistos.get(("fornecimento_criado", ""))
    verificar("fornecimento_criado no Redpanda com origem {cidade, uf} e grupoId do token",
              fc and fc[0] == fid and fc[1]["payload"]["origem"] == {"cidade": "Goiânia", "uf": "GO"}
              and fc[1]["payload"]["grupoId"] == GRP)
    verificar("estoque_atualizado com RESERVA e LIBERACAO no Redpanda",
              ("estoque_atualizado", "RESERVA") in vistos and ("estoque_atualizado", "LIBERACAO") in vistos)
    fa = vistos.get(("fornecimento_atualizado", ""))
    verificar("REPOSICAO e fornecimento_atualizado com o novo preço no Redpanda",
              ("estoque_atualizado", "REPOSICAO") in vistos and fa and fa[1]["payload"]["preco"] == 6)

    verificar("reserva_estoque_recusada publicado para o pedido acima do saldo", ("reserva_estoque_recusada", "") in vistos)
    s, c, _ = http("DELETE", f"{P1}/api/v1/produtos/{pid}", tok=token())
    verificar("exclusão de produto com oferta recusada (409)", s == 409)
    falhas = resultados.count(False)
    print("RESULTADO:", "TUDO OK" if falhas == 0 else f"{falhas} FALHA(S)")
    return 0 if falhas == 0 else 1


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "gerar-chaves":
        gerar_chaves(sys.argv[2])
    elif len(sys.argv) in (2, 3) and sys.argv[1] == "executar":
        sys.exit(executar())
    else:
        print(__doc__)
        sys.exit(2)
