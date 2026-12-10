"""Validação ponta a ponta (E2E) na AWS de integração para Produtos e Fornecimentos.

Executa contra o gateway/ALB da AWS usando contas reais do Identity-Service,
sem dependências externas (apenas biblioteca padrão do Python 3) e sem gravar
senhas no código.

Uso:
  python servicos/integracao-kit/teste_e2e_aws.py
  python servicos/integracao-kit/teste_e2e_aws.py --fornecedor fornecedor@b2b.com --comprador comprador@b2b.com
  python servicos/integracao-kit/teste_e2e_aws.py --base https://portal-b2b-integracao-alb-846612406.us-east-2.elb.amazonaws.com --insecure

Variáveis de ambiente opcionais (evitam digitação interativa):
  E2E_BASE_URL, E2E_FORNECEDOR_EMAIL, E2E_FORNECEDOR_SENHA,
  E2E_COMPRADOR_EMAIL, E2E_COMPRADOR_SENHA,
  E2E_TRANSPORTADOR_EMAIL, E2E_TRANSPORTADOR_SENHA,
  E2E_TENANT_FORNECEDOR, E2E_TENANT_COMPRADOR
"""

import argparse
import getpass
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.request
import uuid

PADRAO_BASE = "https://portal-b2b.printf-pedro.com.br"
PADRAO_FORNECEDOR = "fornecedor@b2b.com"
PADRAO_COMPRADOR = "comprador@b2b.com"


def requisitar(base_url: str, metodo: str, caminho: str, corpo=None, token: str | None = None,
               cabecalhos_extras: dict[str, str] | None = None, contexto_ssl=None):
    url = base_url.rstrip("/") + caminho
    cabecalhos = {"Content-Type": "application/json", "Accept": "application/json"}
    if cabecalhos_extras:
        cabecalhos.update(cabecalhos_extras)
    if token:
        cabecalhos["Authorization"] = f"Bearer {token}"
    dados = json.dumps(corpo).encode("utf-8") if corpo is not None else None
    req = urllib.request.Request(url, data=dados, headers=cabecalhos, method=metodo)
    try:
        with urllib.request.urlopen(req, timeout=15, context=contexto_ssl) as resp:
            bruto = resp.read()
            try:
                conteudo = json.loads(bruto) if bruto else None
            except ValueError:
                conteudo = bruto.decode("utf-8", errors="replace")
            return resp.status, conteudo, {k.lower(): v for k, v in resp.headers.items()}
    except urllib.error.HTTPError as err:
        bruto = err.read()
        try:
            conteudo = json.loads(bruto) if bruto else None
        except ValueError:
            conteudo = bruto.decode("utf-8", errors="replace")
        return err.code, conteudo, {k.lower(): v for k, v in err.headers.items()}


def extrair_token(obj) -> str | None:
    if not isinstance(obj, dict):
        return None
    for chave in ("access_token", "accessToken", "token"):
        valor = obj.get(chave)
        if isinstance(valor, str) and valor.strip():
            return valor.strip()
    dados = obj.get("data")
    if isinstance(dados, dict):
        return extrair_token(dados)
    return None


def escolher_tenant(login_body, escopo: str, tenant_forcado: str | None) -> str | None:
    if tenant_forcado:
        return tenant_forcado.strip()
    if not isinstance(login_body, dict):
        return None
    contextos = login_body.get("available_contexts")
    if not isinstance(contextos, list):
        return None
    for ctx in contextos:
        if not isinstance(ctx, dict):
            continue
        escopos = ctx.get("available_scopes") or []
        if escopo in escopos and ctx.get("tenant_id"):
            return str(ctx["tenant_id"])
    return None


def autenticar(base_url: str, email: str, senha: str, contexto_ssl):
    status, corpo, _ = requisitar(
        base_url, "POST", "/api/v1/auth/login",
        {"email": email, "password": senha},
        contexto_ssl=contexto_ssl,
    )
    tok = extrair_token(corpo)
    if status != 200 or not tok:
        return None, None, f"login status={status}"
    return tok, corpo, "ok"


def trocar_contexto(base_url: str, token_inicial: str, login_body, escopo: str,
                    tenant_forcado: str | None, contexto_ssl):
    tenant_id = escolher_tenant(login_body, escopo, tenant_forcado)
    if not tenant_id:
        return None, f"nenhum contexto com escopo {escopo} encontrado"
    status, corpo, _ = requisitar(
        base_url, "POST", "/api/v1/auth/switch-context",
        {"target_tenant_id": tenant_id, "target_scope": escopo, "view_mode": "SINGLE"},
        token=token_inicial, contexto_ssl=contexto_ssl,
    )
    tok = extrair_token(corpo)
    if status == 200 and tok:
        return tok, f"tenant={tenant_id}"
    return None, f"switch-context status={status}"


def obter_senha(valor_env: str | None, rotulo: str, email: str) -> str:
    if valor_env:
        return valor_env
    return getpass.getpass(f"Senha de {rotulo} ({email}): ")


def executar(args: argparse.Namespace) -> int:
    contexto_ssl = ssl._create_unverified_context() if args.insecure else None
    resultados: list[bool] = []

    def verificar(nome: str, condicao: bool, detalhe: str = "") -> None:
        resultados.append(bool(condicao))
        marcador = "OK   " if condicao else "FALHA"
        sufixo = f" | {detalhe}" if detalhe else ""
        print(f"{marcador} {nome}{sufixo}")

    senha_forn = obter_senha(os.environ.get("E2E_FORNECEDOR_SENHA"), "fornecedor", args.fornecedor)
    senha_comp = obter_senha(os.environ.get("E2E_COMPRADOR_SENHA"), "comprador", args.comprador)
    senha_transp = None
    if args.transportador:
        senha_transp = obter_senha(os.environ.get("E2E_TRANSPORTADOR_SENHA"), "transportador", args.transportador)

    # 1. JWKS e rotas protegidas sem autenticação
    s, c, _ = requisitar(args.base, "GET", "/.well-known/jwks.json", contexto_ssl=contexto_ssl)
    chaves = c.get("keys") if isinstance(c, dict) else None
    verificar("JWKS /.well-known/jwks.json responde 200 com chaves",
              s == 200 and isinstance(chaves, list) and len(chaves) > 0,
              f"status={s}, keys={len(chaves) if isinstance(chaves, list) else 0}")

    corr_sem_tok = "e2e-" + uuid.uuid4().hex[:8]
    sp, cp, hp = requisitar(args.base, "GET", "/api/v1/produtos",
                            cabecalhos_extras={"X-Correlation-Id": corr_sem_tok},
                            contexto_ssl=contexto_ssl)
    verificar("GET /api/v1/produtos sem token -> 401 TOKEN_AUSENTE (RFC 7807)",
              sp == 401 and isinstance(cp, dict) and cp.get("codigo") == "TOKEN_AUSENTE"
              and hp.get("x-correlation-id") == corr_sem_tok,
              f"status={sp}, codigo={cp.get('codigo') if isinstance(cp, dict) else cp}")

    sf, cf, _ = requisitar(args.base, "GET", "/api/v1/fornecimentos", contexto_ssl=contexto_ssl)
    verificar("GET /api/v1/fornecimentos sem token -> 401 TOKEN_AUSENTE",
              sf == 401 and isinstance(cf, dict) and cf.get("codigo") == "TOKEN_AUSENTE",
              f"status={sf}, codigo={cf.get('codigo') if isinstance(cf, dict) else cf}")

    # 2. Autenticação e switch-context no Identity-Service
    raw_forn, body_forn, msg_forn = autenticar(args.base, args.fornecedor, senha_forn, contexto_ssl)
    if raw_forn:
        snc, cnc, _ = requisitar(args.base, "GET", "/api/v1/produtos", token=raw_forn, contexto_ssl=contexto_ssl)
        verificar("Token pré switch-context recusado (403 CONTEXTO_NAO_SELECIONADO)",
                  snc == 403 and isinstance(cnc, dict) and cnc.get("codigo") == "CONTEXTO_NAO_SELECIONADO",
                  f"status={snc}, codigo={cnc.get('codigo') if isinstance(cnc, dict) else cnc}")
        tok_forn, det_forn = trocar_contexto(args.base, raw_forn, body_forn, "SUPPLIER", args.tenant_fornecedor, contexto_ssl)
    else:
        tok_forn, det_forn = None, msg_forn
    verificar(f"Login + switch-context SUPPLIER ({args.fornecedor})", bool(tok_forn), det_forn)

    raw_comp, body_comp, msg_comp = autenticar(args.base, args.comprador, senha_comp, contexto_ssl)
    if raw_comp:
        tok_comp, det_comp = trocar_contexto(args.base, raw_comp, body_comp, "BUYER", args.tenant_comprador, contexto_ssl)
    else:
        tok_comp, det_comp = None, msg_comp
    verificar(f"Login + switch-context BUYER ({args.comprador})", bool(tok_comp), det_comp)

    tok_transp = None
    if args.transportador and senha_transp is not None:
        raw_t, body_t, msg_t = autenticar(args.base, args.transportador, senha_transp, contexto_ssl)
        if raw_t:
            tok_transp, det_t = trocar_contexto(args.base, raw_t, body_t, "CARRIER", None, contexto_ssl)
        else:
            det_t = msg_t
        verificar(f"Login + switch-context CARRIER ({args.transportador})", bool(tok_transp), det_t)

    if not tok_forn or not tok_comp:
        print("ABORTADO: falha na autenticação de fornecedor ou comprador.")
        return 2

    # 3. Produtos (inclui validação de RLS / migration 021)
    sls, bls, _ = requisitar(args.base, "GET", "/api/v1/produtos?page=1&size=20", token=tok_forn, contexto_ssl=contexto_ssl)
    verificar("GET /api/v1/produtos como SUPPLIER -> 200",
              sls == 200 and isinstance(bls, dict) and "itens" in bls,
              f"status={sls}, total={bls.get('total') if isinstance(bls, dict) else bls}")

    slb, blb, _ = requisitar(args.base, "GET", "/api/v1/produtos?page=1&size=20", token=tok_comp, contexto_ssl=contexto_ssl)
    verificar("GET /api/v1/produtos como BUYER -> 200",
              slb == 200 and isinstance(blb, dict) and "itens" in blb,
              f"status={slb}, total={blb.get('total') if isinstance(blb, dict) else blb}")

    sufixo = uuid.uuid4().hex[:6]
    corr = "e2e-" + sufixo
    scp, prod_cp, hcp = requisitar(
        args.base, "POST", "/api/v1/produtos",
        {"nome": f"E2E Leite UHT {sufixo}", "categoria": "LATICINIOS", "unidade": "CX",
         "tipo_transporte": "REFRIGERADO", "peso_unitario_kg": 12.35},
        token=tok_forn, cabecalhos_extras={"X-Correlation-Id": corr}, contexto_ssl=contexto_ssl,
    )
    pid = prod_cp.get("produto_id") if isinstance(prod_cp, dict) else None
    verificar("POST /api/v1/produtos -> 201 e ecoa X-Correlation-Id",
              scp == 201 and bool(pid) and hcp.get("x-correlation-id") == corr,
              f"status={scp}, produto_id={pid}")
    if scp != 201 or not pid:
        print("ABORTADO: falha ao cadastrar produto:", scp, prod_cp)
        return 1

    sgp, prod_gp, _ = requisitar(args.base, "GET", f"/api/v1/produtos/{pid}", token=tok_comp, contexto_ssl=contexto_ssl)
    verificar("GET /api/v1/produtos/{id} como BUYER -> 200 (peso 12.35, sem movimentação)",
              sgp == 200 and isinstance(prod_gp, dict) and prod_gp.get("peso_unitario_kg") == 12.35
              and prod_gp.get("com_movimentacao") is False,
              f"status={sgp}")

    sput, prod_put, _ = requisitar(
        args.base, "PUT", f"/api/v1/produtos/{pid}",
        {"nome": f"E2E Leite UHT Editado {sufixo}", "categoria": "LATICINIOS", "unidade": "CX",
         "tipo_transporte": "REFRIGERADO", "peso_unitario_kg": 12.35},
        token=tok_comp, contexto_ssl=contexto_ssl,
    )
    verificar("PUT /api/v1/produtos/{id} por BUYER sem movimentação -> 200",
              sput == 200 and isinstance(prod_put, dict) and "Editado" in (prod_put.get("nome") or ""),
              f"status={sput}")

    sd1, prod_d1, _ = requisitar(
        args.base, "POST", "/api/v1/produtos",
        {"nome": f"E2E Descartavel {sufixo}", "categoria": "OUTROS", "unidade": "UN", "tipo_transporte": "CARGA_SECA"},
        token=tok_forn, contexto_ssl=contexto_ssl,
    )
    pid2 = prod_d1.get("produto_id") if isinstance(prod_d1, dict) else None
    sdel2, _, _ = requisitar(args.base, "DELETE", f"/api/v1/produtos/{pid2}", token=tok_forn, contexto_ssl=contexto_ssl) if pid2 else (0, None, {})
    verificar("DELETE /api/v1/produtos/{id} sem movimentação -> 204",
              sd1 == 201 and sdel2 == 204, f"create={sd1}, delete={sdel2}")

    # 4. Fornecimentos e integração com Produtos
    oferta = {"produto_id": pid, "preco": 10.50, "quantidade_disponivel": 50, "origem": {"cidade": "Goiânia", "uf": "GO"}}
    scf, body_cf = 0, None
    inicio = time.time()
    for _ in range(10):
        scf, body_cf, _ = requisitar(args.base, "POST", "/api/v1/fornecimentos", oferta, token=tok_forn, contexto_ssl=contexto_ssl)
        if scf == 201:
            break
        if scf == 422 and isinstance(body_cf, dict) and body_cf.get("codigo") == "PRODUTO_INEXISTENTE":
            time.sleep(1.0)
            continue
        break
    fid = body_cf.get("fornecimento_id") if isinstance(body_cf, dict) else None
    verificar("POST /api/v1/fornecimentos -> 201",
              scf == 201 and bool(fid),
              f"status={scf} em {time.time() - inicio:.1f}s")

    sdec, body_dec, _ = requisitar(
        args.base, "POST", "/api/v1/fornecimentos",
        {**oferta, "quantidade_disponivel": 1.5}, token=tok_forn, contexto_ssl=contexto_ssl,
    )
    verificar("POST /api/v1/fornecimentos quantidade decimal (1.5) -> 422 DADOS_INVALIDOS",
              sdec == 422 and isinstance(body_dec, dict) and body_dec.get("codigo") == "DADOS_INVALIDOS",
              f"status={sdec}")

    if not fid:
        print("ABORTADO: falha ao cadastrar fornecimento:", scf, body_cf)
        return 1

    svb, body_vb, _ = requisitar(args.base, "GET", f"/api/v1/fornecimentos?produto_id={pid}", token=tok_comp, contexto_ssl=contexto_ssl)
    verificar("GET /api/v1/fornecimentos?produto_id=... como BUYER -> 200 e total == 1",
              svb == 200 and isinstance(body_vb, dict) and body_vb.get("total") == 1,
              f"status={svb}, total={body_vb.get('total') if isinstance(body_vb, dict) else body_vb}")

    if tok_transp:
        stf, ctf, _ = requisitar(args.base, "GET", "/api/v1/fornecimentos", token=tok_transp, contexto_ssl=contexto_ssl)
        stp, _, _ = requisitar(args.base, "GET", "/api/v1/produtos?page=1&size=5", token=tok_transp, contexto_ssl=contexto_ssl)
        verificar("CARRIER: /fornecimentos -> 403 PERFIL_NAO_PERMITIDO e /produtos -> 200",
                  stf == 403 and isinstance(ctf, dict) and ctf.get("codigo") == "PERFIL_NAO_PERMITIDO" and stp == 200,
                  f"forn={stf}, prod={stp}")

    spat, body_pat, _ = requisitar(
        args.base, "PATCH", f"/api/v1/fornecimentos/{fid}",
        {"preco": 12.0, "repor": 10}, token=tok_forn, contexto_ssl=contexto_ssl,
    )
    verificar("PATCH /api/v1/fornecimentos/{id} (preco=12, repor=10) -> 200 e disponível=60",
              spat == 200 and isinstance(body_pat, dict)
              and body_pat.get("quantidade_disponivel") == 60 and body_pat.get("preco") == 12.0,
              f"status={spat}")

    sgm, prod_gm, _ = requisitar(args.base, "GET", f"/api/v1/produtos/{pid}", token=tok_comp, contexto_ssl=contexto_ssl)
    sputm, bputm, _ = requisitar(
        args.base, "PUT", f"/api/v1/produtos/{pid}",
        {"nome": f"Tentativa Bloqueada {sufixo}", "categoria": "LATICINIOS", "unidade": "CX", "tipo_transporte": "REFRIGERADO"},
        token=tok_forn, contexto_ssl=contexto_ssl,
    )
    sdelm, bdelm, _ = requisitar(args.base, "DELETE", f"/api/v1/produtos/{pid}", token=tok_forn, contexto_ssl=contexto_ssl)
    verificar("Produto com oferta: com_movimentacao=True e PUT/DELETE -> 409 PRODUTO_COM_MOVIMENTACAO",
              sgm == 200 and isinstance(prod_gm, dict) and prod_gm.get("com_movimentacao") is True
              and sputm == 409 and isinstance(bputm, dict) and bputm.get("codigo") == "PRODUTO_COM_MOVIMENTACAO"
              and sdelm == 409 and isinstance(bdelm, dict) and bdelm.get("codigo") == "PRODUTO_COM_MOVIMENTACAO",
              f"put={sputm}, del={sdelm}")

    senc, body_enc, _ = requisitar(
        args.base, "PATCH", f"/api/v1/fornecimentos/{fid}",
        {"encerrar": True}, token=tok_forn, contexto_ssl=contexto_ssl,
    )
    seb, body_eb, _ = requisitar(args.base, "GET", f"/api/v1/fornecimentos?produto_id={pid}", token=tok_comp, contexto_ssl=contexto_ssl)
    ses, body_es, _ = requisitar(args.base, "GET", f"/api/v1/fornecimentos?produto_id={pid}", token=tok_forn, contexto_ssl=contexto_ssl)
    verificar("Encerramento (RN-18): disponível=0, BUYER vê total=0, SUPPLIER vê total=1",
              senc == 200 and isinstance(body_enc, dict) and body_enc.get("quantidade_disponivel") == 0
              and seb == 200 and isinstance(body_eb, dict) and body_eb.get("total") == 0
              and ses == 200 and isinstance(body_es, dict) and body_es.get("total") == 1,
              f"enc={senc}")

    falhas = resultados.count(False)
    print(f"RESUMO: {len(resultados) - falhas}/{len(resultados)} OK, {falhas} FALHA(S)")
    return 0 if falhas == 0 else 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validação ponta a ponta na AWS (Produtos e Fornecimentos).")
    parser.add_argument("--base", default=os.environ.get("E2E_BASE_URL", PADRAO_BASE),
                        help="URL base do portal/ALB na AWS.")
    parser.add_argument("--insecure", action="store_true",
                        help="Ignora validação TLS (útil ao apontar direto para o ALB autoassinado).")
    parser.add_argument("--fornecedor", default=os.environ.get("E2E_FORNECEDOR_EMAIL", PADRAO_FORNECEDOR),
                        help="E-mail da conta fornecedora no Identity-Service.")
    parser.add_argument("--comprador", default=os.environ.get("E2E_COMPRADOR_EMAIL", PADRAO_COMPRADOR),
                        help="E-mail da conta compradora no Identity-Service.")
    parser.add_argument("--transportador", default=os.environ.get("E2E_TRANSPORTADOR_EMAIL"),
                        help="E-mail opcional da conta transportadora (valida bloqueio CARRIER -> 403).")
    parser.add_argument("--tenant-fornecedor", default=os.environ.get("E2E_TENANT_FORNECEDOR"),
                        help="UUID opcional do tenant do fornecedor.")
    parser.add_argument("--tenant-comprador", default=os.environ.get("E2E_TENANT_COMPRADOR"),
                        help="UUID opcional do tenant do comprador.")
    return parser.parse_args()


if __name__ == "__main__":
    sys.exit(executar(parse_args()))
