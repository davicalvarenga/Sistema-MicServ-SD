"""Infraestrutura HTTP comum aos serviços do grupo Fornecimento e Produtos.

Autenticação RS256 (§7.1 das ESPs), erros RFC 7807 (§10), correlation id,
métricas (API-03) e paginação (RN-06). Este arquivo é idêntico em
produtos-service e fornecimentos-service, porque cada pacote `app` só pode
importar a si mesmo e as dependências permitidas.
"""

import json
import re
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Protocol

import jwt
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException


class Clock(Protocol):
    def now(self) -> datetime: ...


class ChavesPublicas(Protocol):
    def obter(self, kid: str) -> object | None: ...


ESCOPOS = ("SUPPLIER", "BUYER", "CARRIER", "TENANT_ADMIN")
# Emissor e audiência dos tokens do Identity-Service (§7.1). Podem ser trocados em create_app.
EMISSOR_PADRAO = "identity-service"
AUDIENCIA_PADRAO = "b2b-platform"

TITULOS = {
    "TOKEN_AUSENTE": "Não Autenticado",
    "TOKEN_INVALIDO": "Token Inválido",
    "TOKEN_EXPIRADO": "Token Expirado",
    "PERFIL_NAO_PERMITIDO": "Acesso Negado",
    "CONTEXTO_NAO_SELECIONADO": "Contexto Não Selecionado",
    "CONTEXTO_DE_GRUPO_NAO_PERMITIDO": "Contexto de Grupo Não Permitido",
    "PRODUTO_DE_OUTRA_EMPRESA": "Produto de Outra Empresa",
    "FORNECIMENTO_DE_OUTRA_EMPRESA": "Fornecimento de Outra Empresa",
    "PRODUTO_COM_MOVIMENTACAO": "Produto com Movimentação",
    "PRODUTO_DUPLICADO": "Produto Duplicado",
    "PRODUTO_NAO_ENCONTRADO": "Produto Não Encontrado",
    "FORNECIMENTO_NAO_ENCONTRADO": "Fornecimento Não Encontrado",
    "ROTA_NAO_ENCONTRADA": "Rota Não Encontrada",
    "METODO_NAO_PERMITIDO": "Método Não Permitido",
    "DADOS_INVALIDOS": "Dados Inválidos",
    "PRODUTO_INEXISTENTE": "Produto Inexistente",
    "PAGINACAO_INVALIDA": "Paginação Inválida",
    "ERRO_INTERNO": "Erro Interno",
    "DEPENDENCIA_INDISPONIVEL": "Dependência Indisponível",
    "EMPRESA_SEM_ENDERECO": "Empresa sem Endereço",
    "EMPRESA_NAO_CADASTRADA": "Empresa Não Cadastrada",
    "CADASTRO_INDISPONIVEL": "Cadastro Indisponível",
}

ROTAS_PUBLICAS = ("/health", "/health/live", "/health/ready", "/metrics", "/docs", "/openapi.json", "/docs/oauth2-redirect")

_INTEIRO = re.compile(r"^[0-9]+$")


class ErroApi(Exception):
    """Erro de negócio que vira uma resposta RFC 7807."""

    def __init__(self, status: int, codigo: str, detalhe: str):
        super().__init__(detalhe)
        self.status = status
        self.codigo = codigo
        self.detalhe = detalhe


def preenchido(valor: Any) -> bool:
    """Texto preenchido: string com pelo menos 1 caractere depois de strip()."""
    return isinstance(valor, str) and valor.strip() != ""


def agora_utc(clock: Clock) -> datetime:
    momento = clock.now()
    if momento.tzinfo is None:
        return momento.replace(tzinfo=timezone.utc)
    return momento.astimezone(timezone.utc)


def instante(momento: datetime) -> str:
    """Instante ISO-8601 em UTC com sufixo Z e sem frações de segundo."""
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=timezone.utc)
    return momento.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def instante_evento(momento: datetime) -> str:
    """Instante dos eventos: ISO-8601 em UTC com milissegundos e sufixo Z (contrato de eventos, seção 1).

    Os consumidores comparam os instantes para descartar eventos antigos; sem a fração, duas mudanças
    no mesmo segundo empatam e a segunda é descartada."""
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=timezone.utc)
    momento = momento.astimezone(timezone.utc)
    return momento.strftime("%Y-%m-%dT%H:%M:%S.") + f"{momento.microsecond // 1000:03d}Z"


def correlation_id(request: Request) -> str:
    return request.state.correlation_id


def resposta_erro(request: Request, clock: Clock, status: int, codigo: str, detalhe: str) -> JSONResponse:
    corpo = {
        "type": "https://portal-b2b.corp/erros/" + codigo.lower().replace("_", "-"),
        "title": TITULOS[codigo],
        "status": status,
        "detail": detalhe,
        "instance": request.url.path,
        "codigo": codigo,
        "correlationId": correlation_id(request),
        "timestamp": instante(agora_utc(clock)),
    }
    return JSONResponse(corpo, status_code=status, media_type="application/problem+json")


def autenticar(request: Request, chaves: ChavesPublicas, clock: Clock,
               emissor: str = EMISSOR_PADRAO, audiencia: str = AUDIENCIA_PADRAO, exige_empresa: bool = True) -> dict:
    """Valida o token na ordem do §7.1 e devolve os claims.

    `exige_empresa=False` só nas consultas: aceita o token de visão de grupo econômico
    (`view_mode` MACRO_GROUP, `tenant_id` nulo e lista `allowed_tenants`). Cadastro e alteração
    precisam de uma única empresa dona e recusam esse token com 403 (§7.1, passo 5).
    """
    cabecalho = request.headers.get("authorization")
    if cabecalho is None or not cabecalho.startswith("Bearer ") or not preenchido(cabecalho[7:]):
        raise ErroApi(401, "TOKEN_AUSENTE", "Cabeçalho Authorization Bearer ausente.")
    token = cabecalho[7:].strip()
    try:
        cabecalho_token = jwt.get_unverified_header(token)
    except jwt.InvalidTokenError:
        raise ErroApi(401, "TOKEN_INVALIDO", "Token malformado.")
    kid = cabecalho_token.get("kid")
    if cabecalho_token.get("alg") != "RS256" or not preenchido(kid):
        raise ErroApi(401, "TOKEN_INVALIDO", "Token sem kid ou com algoritmo diferente de RS256.")
    try:
        chave = chaves.obter(kid)
    except Exception:
        # Serviço de chaves fora do ar: 503 (tentar de novo), não 401, para a tela não deslogar o usuário
        raise ErroApi(503, "DEPENDENCIA_INDISPONIVEL", "Não foi possível obter as chaves do serviço de Autenticação.")
    if chave is None:
        raise ErroApi(401, "TOKEN_INVALIDO", "Chave do token desconhecida.")
    try:
        claims = jwt.decode(
            token,
            chave,
            algorithms=["RS256"],
            issuer=emissor,
            audience=audiencia,
            options={"verify_exp": False, "verify_nbf": False, "verify_iat": False, "verify_aud": True, "verify_iss": True},
        )
    except jwt.InvalidTokenError:
        raise ErroApi(401, "TOKEN_INVALIDO", "Assinatura, emissor ou audiência do token inválidos.")
    exp = claims.get("exp")
    escopo = claims.get("active_scope")
    empresa = claims.get("tenant_id")
    if (
        not preenchido(claims.get("sub"))
        or (escopo is not None and escopo not in ESCOPOS)
        or (empresa is not None and not isinstance(empresa, str))
        or not isinstance(exp, int)
        or isinstance(exp, bool)
    ):
        raise ErroApi(401, "TOKEN_INVALIDO", "Claims do token ausentes ou inválidos.")
    if exp <= int(agora_utc(clock).timestamp()):
        raise ErroApi(401, "TOKEN_EXPIRADO", "O token está expirado.")
    if escopo is not None and empresa is None and claims.get("view_mode") == "MACRO_GROUP":
        permitidas = claims.get("allowed_tenants")
        if not isinstance(permitidas, list) or not permitidas or not all(preenchido(t) for t in permitidas):
            raise ErroApi(401, "TOKEN_INVALIDO", "Token de grupo econômico sem a lista allowed_tenants.")
        if exige_empresa:
            raise ErroApi(403, "CONTEXTO_DE_GRUPO_NAO_PERMITIDO",
                          "Esta operação exige uma única empresa. Use o switch-context com view_mode SINGLE.")
        return claims
    if not preenchido(empresa) or escopo is None:
        # Token do login, antes da escolha de empresa e escopo (switch-context): válido, mas sem contexto
        raise ErroApi(403, "CONTEXTO_NAO_SELECIONADO", "Selecione a empresa e o escopo de atuação antes de usar o serviço.")
    return claims


def empresas_do_token(claims: dict) -> tuple[str, ...]:
    """Empresas em nome das quais o token atua: a empresa ativa ou, na visão de grupo, as do grupo."""
    if preenchido(claims.get("tenant_id")):
        return (claims["tenant_id"],)
    return tuple(claims.get("allowed_tenants") or ())


def exigir_escopo(claims: dict, permitidos: tuple[str, ...]) -> None:
    if claims["active_scope"] not in permitidos:
        raise ErroApi(403, "PERFIL_NAO_PERMITIDO", f"O escopo {claims['active_scope']} não tem permissão para esta operação.")


def paginacao(request: Request) -> tuple[int, int]:
    """Lê page e size (RN-06) sem a validação automática do framework."""
    texto_page = request.query_params.get("page")
    texto_size = request.query_params.get("size")
    page, size = 1, 10
    if texto_page is not None:
        if not _INTEIRO.match(texto_page):
            raise ErroApi(422, "PAGINACAO_INVALIDA", "page deve ser inteiro maior ou igual a 1.")
        page = int(texto_page)
    if texto_size is not None:
        if not _INTEIRO.match(texto_size):
            raise ErroApi(422, "PAGINACAO_INVALIDA", "size deve ser inteiro de 1 a 100.")
        size = int(texto_size)
    if page < 1:
        raise ErroApi(422, "PAGINACAO_INVALIDA", "page deve ser inteiro maior ou igual a 1.")
    if size < 1 or size > 100:
        raise ErroApi(422, "PAGINACAO_INVALIDA", "size deve ser inteiro de 1 a 100.")
    return page, size


def filtro_texto(request: Request, nome: str) -> str | None:
    valor = request.query_params.get(nome)
    return valor.strip() if preenchido(valor) else None


async def corpo_json(request: Request) -> Any:
    """Lê o corpo bruto e devolve o JSON; JSON malformado vira DADOS_INVALIDOS."""

    def rejeitar_constante(nome: str) -> Any:
        raise ValueError(nome)

    bruto = await request.body()
    try:
        return json.loads(bruto, parse_constant=rejeitar_constante)
    except ValueError:
        raise ErroApi(422, "DADOS_INVALIDOS", "Corpo da requisição não é um JSON válido.")


BUCKETS_LATENCIA = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)


def _escapar_label(valor: str) -> str:
    return valor.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _rota_metrica(request: Request) -> str:
    """Usa o template da rota (ex.: /api/v1/produtos/{produto_id}) para evitar explosão de cardinalidade."""
    rota = request.scope.get("route")
    if rota is not None and getattr(rota, "path", None):
        return rota.path
    return request.url.path


def configurar_http(app: FastAPI, clock: Clock, nome_servico: str, dependencias_prontas: Callable[[], bool], logger) -> None:
    """Registra correlation id, métricas Prometheus (RNF-31), logs JSON (RNF-27), erros e endpoints técnicos."""
    trava = threading.Lock()
    contadores: dict[tuple[str, str, int], int] = {}
    histogramas: dict[tuple[str, str], dict[str, Any]] = {}

    @app.middleware("http")
    async def contexto(request: Request, call_next):
        recebido = request.headers.get("x-correlation-id")
        request.state.correlation_id = recebido.strip() if preenchido(recebido) else str(uuid.uuid4())
        inicio = time.perf_counter()
        try:
            resposta = await call_next(request)
        except Exception:
            logger.exception("erro nao tratado", extra={"correlationId": request.state.correlation_id})
            resposta = resposta_erro(request, clock, 500, "ERRO_INTERNO", "Erro interno do serviço.")
        resposta.headers["X-Correlation-Id"] = request.state.correlation_id
        if request.url.path != "/metrics":
            duracao = time.perf_counter() - inicio
            rota = _rota_metrica(request)
            metodo = request.method
            chave_req = (metodo, rota, resposta.status_code)
            chave_lat = (metodo, rota)
            with trava:
                contadores[chave_req] = contadores.get(chave_req, 0) + 1
                hist = histogramas.get(chave_lat)
                if hist is None:
                    hist = {"buckets": [0] * len(BUCKETS_LATENCIA), "count": 0, "sum": 0.0}
                    histogramas[chave_lat] = hist
                for idx, limite in enumerate(BUCKETS_LATENCIA):
                    if duracao <= limite:
                        hist["buckets"][idx] += 1
                hist["count"] += 1
                hist["sum"] += duracao
            logger.info("%s %s %s %.1fms", metodo, rota, resposta.status_code, duracao * 1000,
                        extra={"correlationId": request.state.correlation_id})
        return resposta

    @app.exception_handler(ErroApi)
    async def tratar_erro_api(request: Request, erro: ErroApi):
        return resposta_erro(request, clock, erro.status, erro.codigo, erro.detalhe)

    @app.exception_handler(StarletteHTTPException)
    async def tratar_http(request: Request, erro: StarletteHTTPException):
        if erro.status_code == 405:
            return resposta_erro(request, clock, 405, "METODO_NAO_PERMITIDO", "Método não permitido para esta rota.")
        if erro.status_code == 404:
            return resposta_erro(request, clock, 404, "ROTA_NAO_ENCONTRADA", "Rota não encontrada.")
        return resposta_erro(request, clock, 500, "ERRO_INTERNO", "Erro interno do serviço.")

    @app.get("/health", include_in_schema=False)
    async def saude():
        return {"status": "UP", "service": nome_servico, "timestamp": instante(agora_utc(clock))}

    # RNF-05 do kit: /health/live só diz que o processo responde; banco e Kafka ficam no /health/ready
    @app.get("/health/live", include_in_schema=False)
    async def vivacidade():
        return {"status": "UP", "service": nome_servico, "timestamp": instante(agora_utc(clock))}

    @app.get("/health/ready", include_in_schema=False)
    async def prontidao(request: Request):
        try:
            pronto = bool(dependencias_prontas())
        except Exception:
            pronto = False
        if not pronto:
            return resposta_erro(request, clock, 503, "DEPENDENCIA_INDISPONIVEL", "Banco ou barramento indisponível.")
        return {"status": "READY", "service": nome_servico, "timestamp": instante(agora_utc(clock))}

    @app.get("/metrics", include_in_schema=False)
    async def metricas():
        svc = _escapar_label(nome_servico)
        with trava:
            snapshot_contadores = sorted(contadores.items())
            snapshot_histogramas = [
                (chave, list(dados["buckets"]), dados["count"], dados["sum"])
                for chave, dados in sorted(histogramas.items())
            ]
        linhas = [
            "# HELP http_requests_total Total de requisicoes HTTP por servico, metodo, rota e status",
            "# TYPE http_requests_total counter",
        ]
        for (metodo, rota, status), total in snapshot_contadores:
            linhas.append(
                f'http_requests_total{{service="{svc}",method="{_escapar_label(metodo)}",'
                f'path="{_escapar_label(rota)}",status_code="{status}"}} {total}'
            )
        linhas.extend([
            "# HELP http_request_duration_seconds Latencia das requisicoes HTTP em segundos por servico, metodo e rota",
            "# TYPE http_request_duration_seconds histogram",
        ])
        for (metodo, rota), buckets, count, soma in snapshot_histogramas:
            base = f'service="{svc}",method="{_escapar_label(metodo)}",path="{_escapar_label(rota)}"'
            for limite, contagem in zip(BUCKETS_LATENCIA, buckets):
                linhas.append(f'http_request_duration_seconds_bucket{{{base},le="{limite}"}} {contagem}')
            linhas.append(f'http_request_duration_seconds_bucket{{{base},le="+Inf"}} {count}')
            linhas.append(f"http_request_duration_seconds_sum{{{base}}} {soma:.6f}")
            linhas.append(f"http_request_duration_seconds_count{{{base}}} {count}")
        return PlainTextResponse("\n".join(linhas) + "\n", media_type="text/plain; version=0.0.4; charset=utf-8")


def envelope(evento: str, origem: str, chave: str, correlacao: str, clock: Clock, payload: dict) -> dict:
    """Envelope canônico do kit de infraestrutura (§7.4)."""
    return {
        "eventId": str(uuid.uuid4()),
        "eventType": evento,
        "eventVersion": "1.0",
        "timestamp": instante_evento(agora_utc(clock)),
        "source": origem,
        "correlationId": correlacao,
        "aggregateId": chave,
        "payload": payload,
    }


def criar_logger(nome: str):
    """Logger com saída JSON em stdout, uma linha por registro, sem dados do token."""
    import logging
    import sys

    class FormatoJson(logging.Formatter):
        def format(self, registro: logging.LogRecord) -> str:
            dados = {
                "timestamp": datetime.fromtimestamp(registro.created, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "level": registro.levelname,
                "service": nome,
                "message": registro.getMessage(),
            }
            correlacao = getattr(registro, "correlationId", None)
            if correlacao:
                dados["correlationId"] = correlacao
            if registro.exc_info:
                dados["exception"] = self.formatException(registro.exc_info)
            return json.dumps(dados, ensure_ascii=False)

    logger = logging.getLogger(nome)
    if not logger.handlers:
        saida = logging.StreamHandler(sys.stdout)
        saida.setFormatter(FormatoJson())
        logger.addHandler(saida)
        logger.setLevel(logging.INFO)
        logger.propagate = True
    return logger


__all__ = [
    "AUDIENCIA_PADRAO", "ChavesPublicas", "Clock", "EMISSOR_PADRAO", "ErroApi", "ESCOPOS", "ROTAS_PUBLICAS", "Response", "agora_utc", "autenticar",
    "configurar_http", "corpo_json", "correlation_id", "criar_logger", "empresas_do_token", "envelope", "exigir_escopo",
    "filtro_texto", "instante", "paginacao", "preenchido", "resposta_erro",
]
