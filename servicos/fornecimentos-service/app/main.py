"""fornecimentos-service: implementação da ESP-FRN-001 v2.0."""

import traceback
import uuid
from contextlib import AbstractContextManager
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Protocol

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .http_comum import (
    AUDIENCIA_PADRAO,
    EMISSOR_PADRAO,
    ChavesPublicas,
    Clock,
    ErroApi,
    agora_utc,
    autenticar,
    configurar_http,
    corpo_json,
    correlation_id,
    criar_logger,
    empresas_do_token,
    envelope,
    exigir_escopo,
    filtro_texto,
    instante,
    instante_evento,
    paginacao,
    preenchido,
)

NOME_SERVICO = "fornecimentos-service"
TOPICO_DLT = "fornecimentos.dlt"
ESCOPOS_CADASTRO = ("SUPPLIER", "TENANT_ADMIN")  # RN-01; TENANT_ADMIN administra a empresa (professor, 26/11/2026)
ESCOPOS_CONSULTA = ("BUYER", "SUPPLIER", "TENANT_ADMIN")  # RN-05
ESCOPOS_ALTERACAO = ("SUPPLIER", "TENANT_ADMIN")  # RN-17
STATUS_CANCELADO = "CANCELADO"
STATUS_VENDA_CONCLUIDA = "VENDA_CONCLUIDA"
MAXIMO = Decimal("9999999999.99")
MAXIMO_QUANTIDADE = 2147483647  # quantidade_disponivel é INT em public.fornecimento
ZERO = Decimal("0")
UFS = ("AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS", "MG", "PA", "PB", "PR", "PE", "PI",
       "RJ", "RN", "RS", "RO", "RR", "SC", "SP", "SE", "TO")
MAXIMO_CIDADE = 100  # cidade é VARCHAR(100) em public.endereco
PERFIS_ESCOPO = {"BUYER": "COMPRADOR", "SUPPLIER": "FORNECEDOR", "CARRIER": "TRANSPORTADORA"}


class EventBus(Protocol):
    def publish(self, topic: str, key: str, message: dict) -> None: ...
    def subscribe(self, topic: str, handler: Callable[[dict], None]) -> None: ...
    def disponivel(self) -> bool: ...


class RepositorioFornecimentos(Protocol):
    def transacao(self) -> AbstractContextManager[None]: ...
    def evento_processado(self, event_id: str) -> bool: ...
    def registrar_evento_processado(self, event_id: str) -> None: ...
    def salvar_produto_referencia(self, produto: dict) -> None: ...
    def obter_produto_referencia(self, produto_id: str) -> dict | None: ...
    def salvar_empresa(self, empresa: dict) -> None: ...
    def origem_da_empresa(self, empresa_id: str) -> dict | None: ...
    def definir_origem_da_empresa(self, empresa_id: str, origem: dict) -> dict: ...
    def inserir_fornecimento(self, fornecimento: dict) -> None: ...
    def obter_fornecimento(self, fornecimento_id: str) -> dict | None: ...
    def listar_fornecimentos(self, produto_id: str | None, offset: int, limite: int,
                             incluir_zeradas_de: tuple[str, ...]) -> tuple[list[dict], int]: ...
    def alterar_preco(self, fornecimento_id: str, preco: Decimal, atualizado_em: datetime) -> dict | None: ...
    def zerar_disponivel(self, fornecimento_id: str, atualizado_em: datetime) -> tuple[dict, Decimal] | None: ...
    def aplicar_movimento(self, fornecimento_id: str, delta_disponivel: int, atualizado_em: datetime) -> dict | None: ...
    def obter_reserva(self, pedido_id: str, fornecimento_id: str) -> dict | None: ...
    def salvar_reserva(self, reserva: dict) -> None: ...
    def disponivel(self) -> bool: ...


class MensagemInvalida(Exception):
    """Mensagem consumida que não atende às regras RN-07, RN-09, RN-13 ou RN-15."""


def decimal_valido(valor: Any, minimo_exclusivo: bool = True, maximo: Decimal | None = MAXIMO) -> Decimal | None:
    """Valor decimal do glossário: número JSON (não booleano), até 2 casas, dentro dos limites."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    try:
        numero = Decimal(str(valor))
    except InvalidOperation:
        return None
    if not numero.is_finite() or numero.as_tuple().exponent < -2:
        return None
    if (minimo_exclusivo and numero <= ZERO) or numero < ZERO:
        return None
    if maximo is not None and numero > maximo:
        return None
    return numero


def inteiro_valido(valor: Any, minimo_exclusivo: bool = True, maximo: int | None = MAXIMO_QUANTIDADE) -> int | None:
    """Quantidade: número inteiro (5 e 5.0 valem, 5.5 não), porque public.fornecimento guarda INT."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    if isinstance(valor, float) and not valor.is_integer():
        return None
    numero = int(valor)
    if (minimo_exclusivo and numero <= 0) or numero < 0:
        return None
    if maximo is not None and numero > maximo:
        return None
    return numero


def numero_json(valor: Decimal | None) -> float | None:
    return None if valor is None else float(valor)


def origem_valida(valor: Any) -> dict | None:
    """Origem informada no cadastro (RN-02): objeto com cidade (1 a 100 caracteres) e uf (sigla da lista UFS)."""
    if not isinstance(valor, dict):
        return None
    cidade, uf = valor.get("cidade"), valor.get("uf")
    if not isinstance(cidade, str) or not 1 <= len(cidade.strip()) <= MAXIMO_CIDADE:
        return None
    if not isinstance(uf, str) or uf.strip() not in UFS:
        return None
    return {"cidade": cidade.strip(), "uf": uf.strip()}


def copiar_origem(origem: dict | None) -> dict | None:
    """A origem vem do endereço da empresa e pode faltar se o endereço for apagado depois do cadastro."""
    return dict(origem) if origem else None


def quantidade_json(valor) -> int | None:
    return None if valor is None else int(valor)


def projecao(fornecimento: dict) -> dict:
    """Resposta da API-04/05/06: atributos do §6.1 com decimais como número JSON."""
    resposta = dict(fornecimento)
    resposta["origem"] = copiar_origem(fornecimento["origem"])
    resposta["preco"] = numero_json(fornecimento["preco"])
    for campo in ("quantidade_disponivel", "quantidade_reservada"):
        resposta[campo] = quantidade_json(fornecimento[campo])
    for campo in ("criado_em", "atualizado_em"):
        if isinstance(resposta[campo], datetime):
            resposta[campo] = instante(resposta[campo])
    return resposta


def create_app(event_bus: EventBus, clock: Clock, repositorio: RepositorioFornecimentos, chaves_publicas: ChavesPublicas,
               emissor: str = EMISSOR_PADRAO, audiencia: str = AUDIENCIA_PADRAO) -> FastAPI:
    app = FastAPI(title="Fornecimentos API", version="2.1", docs_url="/docs", openapi_url="/openapi.json")
    logger = criar_logger(NOME_SERVICO)

    def prontas() -> bool:
        return bool(repositorio.disponivel()) and bool(event_bus.disponivel())

    configurar_http(app, clock, NOME_SERVICO, prontas, logger)

    # ------------------------------------------------------------------ API REST

    @app.post("/api/v1/fornecimentos", status_code=201)
    async def cadastrar_fornecimento(request: Request):
        claims = autenticar(request, chaves_publicas, clock, emissor, audiencia)
        exigir_escopo(claims, ESCOPOS_CADASTRO)
        corpo = await corpo_json(request)
        if not isinstance(corpo, dict):
            raise ErroApi(422, "DADOS_INVALIDOS", "O corpo deve ser um objeto JSON.")
        produto_id = corpo.get("produto_id")
        if not isinstance(produto_id, str) or not preenchido(produto_id):
            raise ErroApi(422, "DADOS_INVALIDOS", "O campo produto_id é obrigatório e deve ser texto.")
        preco = decimal_valido(corpo.get("preco"), minimo_exclusivo=False)  # RN-02: zero é permitido (RN-16 do Documento)
        if preco is None:
            raise ErroApi(422, "DADOS_INVALIDOS", "preco deve ser número maior ou igual a 0, com até 2 casas decimais e até 9999999999.99.")
        quantidade = inteiro_valido(corpo.get("quantidade_disponivel"), minimo_exclusivo=False)
        if quantidade is None:
            raise ErroApi(422, "DADOS_INVALIDOS", "quantidade_disponivel deve ser número inteiro maior ou igual a 0 e até 2147483647.")
        produto_id = produto_id.strip()
        produto = repositorio.obter_produto_referencia(produto_id)
        if produto is None or not produto["ativo"]:
            raise ErroApi(422, "PRODUTO_INEXISTENTE", f"Produto {produto_id} não é conhecido ou foi excluído.")
        # A origem é o endereço principal da empresa no banco do grupo de BD. O campo origem do corpo só é usado
        # (e validado) quando a empresa ainda não tem endereço com cidade e UF: vira o endereço principal dela.
        origem = repositorio.origem_da_empresa(claims["tenant_id"])
        origem_informada = None
        if origem is None:
            if corpo.get("origem") is None:
                raise ErroApi(422, "EMPRESA_SEM_ENDERECO", "A empresa não tem endereço principal com cidade e UF cadastrado. "
                                                           "Informe origem com cidade e uf.")
            origem_informada = origem_valida(corpo["origem"])
            if origem_informada is None:
                raise ErroApi(422, "DADOS_INVALIDOS", "origem deve ser objeto com cidade (1 a 100 caracteres) e uf "
                                                      "(sigla de unidade da federação em maiúsculas).")
        agora = agora_utc(clock)
        momento = instante(agora)
        fornecimento = {
            "fornecimento_id": str(uuid.uuid4()),
            "fornecedor_id": claims["tenant_id"],
            "produto_id": produto_id,
            "unidade": produto["unidade"],
            "preco": preco,
            "quantidade_disponivel": quantidade,
            "quantidade_reservada": 0,  # o modelo do grupo de BD não separa reserva: reservar já desconta do disponível
            "origem": origem,
            "criado_por_usuario_id": claims["sub"],
            "criado_em": momento,
            "atualizado_em": momento,
        }
        try:
            with repositorio.transacao():
                if origem_informada is not None:
                    origem = repositorio.definir_origem_da_empresa(claims["tenant_id"], origem_informada)
                    fornecimento["origem"] = origem
                repositorio.inserir_fornecimento(dict(fornecimento))
        except ErroApi:
            raise
        except Exception:
            logger.exception("falha ao gravar fornecimento", extra={"correlationId": correlation_id(request)})
            raise ErroApi(500, "ERRO_INTERNO", "Não foi possível gravar o fornecimento.")
        payload = {
            "fornecimentoId": fornecimento["fornecimento_id"],
            "fornecedorId": fornecimento["fornecedor_id"],
            "produtoId": produto_id,
            "unidade": fornecimento["unidade"],
            "preco": numero_json(preco),
            "quantidadeDisponivel": quantidade,
            "origem": dict(origem),
            "criadoPor": {"empresaId": claims["tenant_id"], "usuarioId": claims["sub"]},
            "criadoEm": instante_evento(agora),
            # Grupo econômico do fornecedor (claim group_id), para Mercado e Negociação aplicarem a trava de auto-negociação
            "grupoId": claims["group_id"] if preenchido(claims.get("group_id")) else None,
        }
        chave = fornecimento["fornecimento_id"]
        event_bus.publish("fornecimento_criado", chave, envelope("fornecimento_criado", NOME_SERVICO, chave, correlation_id(request), clock, payload))
        return JSONResponse(projecao(fornecimento), status_code=201)

    @app.get("/api/v1/fornecimentos/{fornecimento_id}")
    async def consultar_fornecimento(fornecimento_id: str, request: Request):
        claims = autenticar(request, chaves_publicas, clock, emissor, audiencia, exige_empresa=False)
        exigir_escopo(claims, ESCOPOS_CONSULTA)
        fornecimento = repositorio.obter_fornecimento(fornecimento_id)
        if fornecimento is None:
            raise ErroApi(404, "FORNECIMENTO_NAO_ENCONTRADO", f"Fornecimento {fornecimento_id} não cadastrado.")
        return JSONResponse(projecao(fornecimento))

    @app.get("/api/v1/fornecimentos")
    async def listar_fornecimentos(request: Request):
        claims = autenticar(request, chaves_publicas, clock, emissor, audiencia, exige_empresa=False)
        exigir_escopo(claims, ESCOPOS_CONSULTA)
        page, size = paginacao(request)
        # RN-18: oferta com disponível zero ou preço zero não aparece, exceto para a própria empresa fornecedora
        # (histórico). Na visão de grupo econômico, o fornecedor vê as ofertas zeradas de todas as empresas do grupo.
        dono = empresas_do_token(claims) if claims["active_scope"] in ESCOPOS_CADASTRO else ()
        itens, total = repositorio.listar_fornecimentos(filtro_texto(request, "produto_id"), (page - 1) * size, size, dono)
        return JSONResponse({"itens": [projecao(f) for f in itens], "page": page, "size": size, "total": total})

    @app.patch("/api/v1/fornecimentos/{fornecimento_id}")
    async def alterar_fornecimento(fornecimento_id: str, request: Request):
        """RF-11: repor quantidade, mudar o preço (vale para todo o estoque da oferta) ou encerrar a oferta."""
        claims = autenticar(request, chaves_publicas, clock, emissor, audiencia)
        exigir_escopo(claims, ESCOPOS_ALTERACAO)
        corpo = await corpo_json(request)
        if not isinstance(corpo, dict):
            raise ErroApi(422, "DADOS_INVALIDOS", "O corpo deve ser um objeto JSON.")
        if not any(campo in corpo for campo in ("preco", "repor", "encerrar")):
            raise ErroApi(422, "DADOS_INVALIDOS", "Informe preco, repor ou encerrar.")
        encerrar = corpo.get("encerrar")
        if "encerrar" in corpo and encerrar is not True:
            raise ErroApi(422, "DADOS_INVALIDOS", "encerrar só aceita o valor true.")
        if encerrar and ("preco" in corpo or "repor" in corpo):
            raise ErroApi(422, "DADOS_INVALIDOS", "encerrar não pode ser combinado com preco ou repor.")
        preco = None
        if "preco" in corpo:
            preco = decimal_valido(corpo["preco"], minimo_exclusivo=False)
            if preco is None:
                raise ErroApi(422, "DADOS_INVALIDOS", "preco deve ser número maior ou igual a 0, com até 2 casas decimais e até 9999999999.99.")
        repor = None
        if "repor" in corpo:
            repor = inteiro_valido(corpo["repor"])
            if repor is None:
                raise ErroApi(422, "DADOS_INVALIDOS", "repor deve ser número inteiro maior que 0 e até 2147483647.")
        atual = repositorio.obter_fornecimento(fornecimento_id)
        if atual is None:
            raise ErroApi(404, "FORNECIMENTO_NAO_ENCONTRADO", f"Fornecimento {fornecimento_id} não cadastrado.")
        if atual["fornecedor_id"] != claims["tenant_id"]:
            raise ErroApi(403, "FORNECIMENTO_DE_OUTRA_EMPRESA", "Só o fornecedor dono da oferta pode alterá-la.")
        if repor is not None and int(atual["quantidade_disponivel"]) + repor > MAXIMO_QUANTIDADE:
            raise ErroApi(422, "DADOS_INVALIDOS", "A reposição deixaria a quantidade disponível acima de 2147483647.")
        momento = agora_utc(clock)
        movimentos: list[tuple[str, int]] = []
        alterado = None
        try:
            with repositorio.transacao():
                if preco is not None:
                    alterado = repositorio.alterar_preco(fornecimento_id, preco, momento)
                if repor is not None:
                    alterado = repositorio.aplicar_movimento(fornecimento_id, repor, momento)
                    movimentos.append(("REPOSICAO", repor))
                if encerrar:
                    resultado = repositorio.zerar_disponivel(fornecimento_id, momento)
                    alterado = resultado[0] if resultado else None
                    if resultado and resultado[1] > 0:
                        movimentos.append(("ENCERRAMENTO", int(resultado[1])))
                if alterado is None:
                    raise RuntimeError(f"Fornecimento {fornecimento_id} não pôde ser alterado.")
        except ErroApi:
            raise
        except Exception:
            logger.exception("falha ao alterar fornecimento", extra={"correlationId": correlation_id(request)})
            raise ErroApi(500, "ERRO_INTERNO", "Não foi possível alterar o fornecimento por uma falha interna inesperada. Tente novamente em instantes.")
        correlacao = correlation_id(request)
        for operacao, quantidade in movimentos:
            topico, chave, dados = estoque_atualizado(alterado, operacao, quantidade, None)
            publicar(topico, chave, correlacao, dados)
        if preco is not None or movimentos:
            publicar("fornecimento_atualizado", fornecimento_id, correlacao, {
                "fornecimentoId": fornecimento_id,
                "fornecedorId": alterado["fornecedor_id"],
                "produtoId": alterado["produto_id"],
                "unidade": alterado["unidade"],
                "preco": numero_json(alterado["preco"]),
                "quantidadeDisponivel": quantidade_json(alterado["quantidade_disponivel"]),
                "origem": copiar_origem(alterado["origem"]),
                "atualizadoPor": {"empresaId": claims["tenant_id"], "usuarioId": claims["sub"]},
                "atualizadoEm": instante_evento(momento),
            })
        return JSONResponse(projecao(alterado))

    # --------------------------------------------------------- Eventos consumidos

    def publicar(topico: str, chave: str, correlacao: str, payload: dict) -> None:
        event_bus.publish(topico, chave, envelope(topico, NOME_SERVICO, chave, correlacao, clock, payload))

    def enviar_dlt(mensagem: Any, erro: str, pilha: str) -> None:
        chave = "desconhecido"
        correlacao = str(uuid.uuid4())
        if isinstance(mensagem, dict):
            if preenchido(mensagem.get("aggregateId")):
                chave = mensagem["aggregateId"]
            elif preenchido(mensagem.get("eventId")):
                chave = mensagem["eventId"]
            if preenchido(mensagem.get("correlationId")):
                correlacao = mensagem["correlationId"]
        publicar(TOPICO_DLT, chave, correlacao, {"originalEvent": mensagem, "error": erro, "stackTrace": pilha, "failedAtAttempt": 1})

    def validar_envelope(mensagem: Any) -> dict:
        if not isinstance(mensagem, dict):
            raise MensagemInvalida("A mensagem não é um objeto.")
        if not preenchido(mensagem.get("eventId")):
            raise MensagemInvalida("eventId ausente ou vazio.")
        if not isinstance(mensagem.get("payload"), dict):
            raise MensagemInvalida("payload ausente ou não é objeto.")
        return mensagem["payload"]

    def exigir_textos(payload: dict, campos: tuple[str, ...]) -> None:
        for campo in campos:
            if not preenchido(payload.get(campo)):
                raise MensagemInvalida(f"payload.{campo} ausente ou vazio.")

    def ao_receber(processar: Callable[[dict, dict, str], list[tuple[str, str, dict]]], validar: Callable[[dict, dict], None]):
        """Moldura comum dos handlers: valida, aplica idempotência, processa numa transação e publica depois."""

        def handler(mensagem: Any) -> None:
            try:
                payload = validar_envelope(mensagem)
                validar(payload, mensagem)
            except MensagemInvalida as erro:
                logger.warning(f"mensagem invalida enviada para a DLT: {erro}")
                enviar_dlt(mensagem, str(erro), "")
                return
            correlacao = mensagem["correlationId"] if preenchido(mensagem.get("correlationId")) else str(uuid.uuid4())
            try:
                with repositorio.transacao():
                    if repositorio.evento_processado(mensagem["eventId"]):
                        logger.info(f"evento ja processado ignorado: {mensagem['eventId']}", extra={"correlationId": correlacao})
                        return
                    publicacoes = processar(mensagem, payload, correlacao)
                    repositorio.registrar_evento_processado(mensagem["eventId"])
            except Exception as erro:
                logger.exception("falha ao processar mensagem", extra={"correlationId": correlacao})
                enviar_dlt(mensagem, str(erro) or erro.__class__.__name__, traceback.format_exc())
                return
            for topico, chave, dados in publicacoes:
                publicar(topico, chave, correlacao, dados)

        return handler

    # empresa_cadastrada (EV-06, BDSD#27)

    def validar_empresa_cadastrada(payload: dict, mensagem: dict) -> None:
        empresa_id = payload.get("tenantId") or payload.get("empresaId")
        razao = payload.get("legalName") or payload.get("razaoSocial")
        cnpj = payload.get("cnpj")
        if not (preenchido(empresa_id) and preenchido(razao) and preenchido(cnpj)):
            raise MensagemInvalida("payload de empresa_cadastrada sem tenantId, legalName ou cnpj.")
        try:
            uuid.UUID(str(empresa_id).strip())
        except ValueError as erro:
            raise MensagemInvalida("tenantId não é UUID válido.") from erro
        if len("".join(c for c in str(cnpj) if c.isdigit())) != 14:
            raise MensagemInvalida("cnpj deve ter 14 dígitos.")

    def processar_empresa_cadastrada(mensagem: dict, payload: dict, correlacao: str):
        empresa_id = str(uuid.UUID(str(payload.get("tenantId") or payload.get("empresaId")).strip()))
        razao = str(payload.get("legalName") or payload.get("razaoSocial")).strip()[:150]
        cnpj = "".join(c for c in str(payload["cnpj"]) if c.isdigit())
        situacao = "SUSPENSA" if str(payload.get("status", "")).strip().upper() == "SUSPENDED" else "ATIVA"
        escopos = payload.get("scopes") if isinstance(payload.get("scopes"), list) else []
        perfis = [PERFIS_ESCOPO[str(s).strip()] for s in escopos if str(s).strip() in PERFIS_ESCOPO]
        repositorio.salvar_empresa({
            "empresa_id": empresa_id,
            "razao_social": razao,
            "cnpj": cnpj,
            "status": situacao,
            "perfis": perfis,
        })
        return []

    # produto_cadastrado (RF-05, RN-07)

    def validar_produto(payload: dict, mensagem: dict) -> None:
        exigir_textos(payload, ("produtoId", "nome", "unidade", "tipoTransporte"))
        texto = mensagem.get("timestamp")
        if not isinstance(texto, str):
            raise MensagemInvalida("timestamp ausente.")
        try:
            datetime.fromisoformat(texto.replace("Z", "+00:00"))
        except ValueError:
            raise MensagemInvalida("timestamp não é um instante válido.")

    def processar_produto(mensagem: dict, payload: dict, correlacao: str):
        if repositorio.obter_produto_referencia(payload["produtoId"]) is None:
            versao = datetime.fromisoformat(mensagem["timestamp"].replace("Z", "+00:00"))
            if versao.tzinfo is None:
                versao = versao.replace(tzinfo=timezone.utc)
            repositorio.salvar_produto_referencia({
                "produto_id": payload["produtoId"], "nome": payload["nome"], "unidade": payload["unidade"],
                "tipo_transporte": payload["tipoTransporte"], "ativo": True, "versao_evento": instante_evento(versao),
            })
        return []

    # produto_atualizado e produto_excluido (RN-20)

    def versao_da(mensagem: dict) -> str:
        versao = datetime.fromisoformat(mensagem["timestamp"].replace("Z", "+00:00"))
        if versao.tzinfo is None:
            versao = versao.replace(tzinfo=timezone.utc)
        return instante_evento(versao)

    def processar_produto_atualizado(mensagem: dict, payload: dict, correlacao: str):
        atual = repositorio.obter_produto_referencia(payload["produtoId"])
        versao = versao_da(mensagem)
        # Eventos de produto chegam por tópicos diferentes: só aplica o que for mais novo que o último aplicado
        if atual is None or versao > atual["versao_evento"]:
            repositorio.salvar_produto_referencia({
                "produto_id": payload["produtoId"], "nome": payload["nome"], "unidade": payload["unidade"],
                "tipo_transporte": payload["tipoTransporte"], "ativo": True if atual is None else atual["ativo"],
                "versao_evento": versao,
            })
        return []

    def validar_produto_excluido(payload: dict, mensagem: dict) -> None:
        exigir_textos(payload, ("produtoId",))
        validar_produto({"produtoId": payload["produtoId"], "nome": "-", "unidade": "-", "tipoTransporte": "-"}, mensagem)

    def processar_produto_excluido(mensagem: dict, payload: dict, correlacao: str):
        atual = repositorio.obter_produto_referencia(payload["produtoId"])
        versao = versao_da(mensagem)
        if atual is None:
            # Exclusão antes do cadastro (tópicos diferentes): guarda o produto inativo para recusar o cadastro tardio
            repositorio.salvar_produto_referencia({"produto_id": payload["produtoId"], "nome": "", "unidade": "",
                                                   "tipo_transporte": "", "ativo": False, "versao_evento": versao})
        elif versao >= atual["versao_evento"]:
            repositorio.salvar_produto_referencia({**atual, "ativo": False, "versao_evento": versao})
        return []

    # pedido_criado (RF-06, RN-13, RN-14)

    def validar_pedido_criado(payload: dict, mensagem: dict) -> None:
        exigir_textos(payload, ("pedidoId", "fornecimentoId", "produtoId", "fornecedorId", "status"))
        if inteiro_valido(payload.get("quantidade")) is None:
            raise MensagemInvalida("payload.quantidade deve ser número inteiro maior que 0.")

    def estoque_atualizado(fornecimento: dict, operacao: str, quantidade: int, pedido_id: str | None) -> tuple[str, str, dict]:
        return ("estoque_atualizado", fornecimento["fornecimento_id"], {
            "fornecimentoId": fornecimento["fornecimento_id"],
            "produtoId": fornecimento["produto_id"],
            "fornecedorId": fornecimento["fornecedor_id"],
            "operacao": operacao,
            "quantidadeMovimentada": quantidade_json(quantidade),
            "quantidadeDisponivel": quantidade_json(fornecimento["quantidade_disponivel"]),
            "quantidadeReservada": quantidade_json(fornecimento["quantidade_reservada"]),
            "pedidoId": pedido_id,
            "atualizadoEm": instante_evento(agora_utc(clock)),
        })

    def processar_pedido_criado(mensagem: dict, payload: dict, correlacao: str):
        pedido_id, fornecimento_id = payload["pedidoId"], payload["fornecimentoId"]
        quantidade = inteiro_valido(payload["quantidade"])
        if repositorio.obter_reserva(pedido_id, fornecimento_id) is not None:
            return []
        momento = agora_utc(clock)
        atual = repositorio.obter_fornecimento(fornecimento_id)
        if atual is not None:
            atualizado = repositorio.aplicar_movimento(fornecimento_id, -quantidade, momento)
            if atualizado is not None:
                repositorio.salvar_reserva({
                    "pedido_id": pedido_id, "fornecimento_id": fornecimento_id, "quantidade": quantidade,
                    "situacao": "RESERVADA", "criado_em": instante(momento), "atualizado_em": instante(momento),
                })
                return [estoque_atualizado(atualizado, "RESERVA", quantidade, pedido_id)]
        recusa = {
            "pedidoId": pedido_id,
            "fornecimentoId": fornecimento_id,
            "quantidadeSolicitada": quantidade,
            "quantidadeDisponivel": None if atual is None else quantidade_json(atual["quantidade_disponivel"]),
            "motivo": "FORNECIMENTO_INEXISTENTE" if atual is None else "ESTOQUE_INSUFICIENTE",
            "recusadoEm": instante_evento(momento),
        }
        return [("reserva_estoque_recusada", pedido_id, recusa)]

    # pedido_atualizado (RF-07, RN-15, RN-16)

    def validar_pedido_atualizado(payload: dict, mensagem: dict) -> None:
        exigir_textos(payload, ("pedidoId", "fornecimentoId", "status"))

    def processar_pedido_atualizado(mensagem: dict, payload: dict, correlacao: str):
        pedido_id, fornecimento_id, status = payload["pedidoId"], payload["fornecimentoId"], payload["status"]
        reserva = repositorio.obter_reserva(pedido_id, fornecimento_id)
        momento = agora_utc(clock)
        if status == STATUS_CANCELADO and reserva is None:
            repositorio.salvar_reserva({
                "pedido_id": pedido_id, "fornecimento_id": fornecimento_id, "quantidade": 0,
                "situacao": "CANCELADA_SEM_RESERVA", "criado_em": instante(momento), "atualizado_em": instante(momento),
            })
            return []
        if reserva is None or reserva["situacao"] != "RESERVADA" or status not in (STATUS_CANCELADO, STATUS_VENDA_CONCLUIDA):
            return []
        quantidade = int(reserva["quantidade"])
        # A reserva já descontou do disponível: liberar devolve, baixar não muda o saldo
        if status == STATUS_CANCELADO:
            delta_disponivel, nova_situacao, operacao = quantidade, "LIBERADA", "LIBERACAO"
        else:
            delta_disponivel, nova_situacao, operacao = 0, "BAIXADA", "BAIXA"
        atualizado = repositorio.aplicar_movimento(fornecimento_id, delta_disponivel, momento)
        if atualizado is None:
            raise RuntimeError(f"Reserva de {pedido_id} inconsistente com o saldo do fornecimento {fornecimento_id}.")
        repositorio.salvar_reserva({**reserva, "situacao": nova_situacao, "atualizado_em": instante(momento)})
        return [estoque_atualizado(atualizado, operacao, quantidade, pedido_id)]

    event_bus.subscribe("empresa_cadastrada", ao_receber(processar_empresa_cadastrada, validar_empresa_cadastrada))
    event_bus.subscribe("produto_cadastrado", ao_receber(processar_produto, validar_produto))
    event_bus.subscribe("produto_atualizado", ao_receber(processar_produto_atualizado, validar_produto))
    event_bus.subscribe("produto_excluido", ao_receber(processar_produto_excluido, validar_produto_excluido))
    event_bus.subscribe("pedido_criado", ao_receber(processar_pedido_criado, validar_pedido_criado))
    event_bus.subscribe("pedido_atualizado", ao_receber(processar_pedido_atualizado, validar_pedido_atualizado))

    return app
