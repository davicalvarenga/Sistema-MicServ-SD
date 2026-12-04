"""Porta RepositorioFornecimentos sobre o banco do grupo de BD (zzMaverick/BDSD, tabelas do public).

Conecta com o usuário svc_fornecimentos (RNF-24) e no máximo 5 conexões (RNF-23).
`transacao()` prende uma conexão à thread atual: todas as chamadas feitas dentro do
mesmo `with` usam a mesma transação, confirmada no fim ou desfeita em exceção.

Como o modelo do grupo de BD guarda o fornecimento:
- public.fornecimento tem preço, quantidade disponível (INT) e ativo; não tem reserva, origem nem datas;
- a unidade vem de public.produto e a origem do endereço principal da empresa (public.endereco);
- reservar desconta direto do disponível (UPDATE condicional, saldo nunca negativo).

O que ainda depende do grupo de BD (zzMaverick/BDSD#7):
- negociacao_id é NOT NULL: até aceitar nulo, o cadastro responde 503 CADASTRO_INDISPONIVEL;
- public.processed_events (servico, event_id): sem ela não há deduplicação de eventos (CT-E04)
  nem registro das reservas. Quando existir, as reservas ficam nela como "res:<pedido>:<situação>:<quantidade>".
"""

import logging
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal

from psycopg2 import errors
from psycopg2.pool import ThreadedConnectionPool

from app.http_comum import ErroApi

logger = logging.getLogger(__name__)

SERVICO = "fornecimentos-service"
SITUACOES = {"RESERVADA": "R", "LIBERADA": "L", "BAIXADA": "B", "CANCELADA_SEM_RESERVA": "C"}
SITUACAO_POR_CODIGO = {codigo: nome for nome, codigo in SITUACOES.items()}

SELECT = ("SELECT f.id::text, f.fornecedor_id::text, f.produto_id::text, p.unidade_medida, f.preco_unitario, "
          "f.quantidade_disponivel, e.cidade, e.estado "
          "FROM public.fornecimento f JOIN public.produto p ON p.id = f.produto_id "
          "LEFT JOIN LATERAL (SELECT cidade, estado FROM public.endereco WHERE empresa_id = f.fornecedor_id AND principal "
          "ORDER BY id LIMIT 1) e ON TRUE")


def _uuid(valor) -> str | None:
    try:
        return str(uuid.UUID(str(valor)))
    except ValueError:
        return None


def _origem(cidade, uf) -> dict | None:
    if not cidade or not uf:
        return None
    return {"cidade": cidade.strip(), "uf": uf.strip().upper()}


def _fornecimento(linha) -> dict:
    return {
        "fornecimento_id": linha[0], "fornecedor_id": linha[1], "produto_id": linha[2], "unidade": linha[3],
        "preco": linha[4], "quantidade_disponivel": linha[5], "quantidade_reservada": 0,
        "origem": _origem(linha[6], linha[7]),
        "criado_por_usuario_id": None, "criado_em": None, "atualizado_em": None,
    }


class RepositorioFornecimentosPostgres:
    def __init__(self, dsn: str, max_conexoes: int = 5):
        self._pool = ThreadedConnectionPool(1, max_conexoes, dsn)
        self._local = threading.local()
        self._tem_processed_events = False

    @contextmanager
    def transacao(self):
        if getattr(self._local, "conexao", None) is not None:
            yield  # já dentro de uma transação desta thread
            return
        conexao = self._pool.getconn()
        self._local.conexao = conexao
        try:
            yield
            conexao.commit()
        except BaseException:
            conexao.rollback()
            raise
        finally:
            self._local.conexao = None
            self._pool.putconn(conexao)

    def _executar(self, sql: str, parametros=(), buscar: str | None = None):
        conexao = getattr(self._local, "conexao", None)
        avulsa = conexao is None
        if avulsa:
            conexao = self._pool.getconn()
        try:
            with conexao.cursor() as cursor:
                cursor.execute(sql, parametros)
                resultado = cursor.fetchone() if buscar == "um" else cursor.fetchall() if buscar == "todos" else None
            if avulsa:
                conexao.commit()
            return resultado
        except BaseException:
            if avulsa:
                conexao.rollback()
            raise
        finally:
            if avulsa:
                self._pool.putconn(conexao)

    # ------------------------------------------------ processed_events (CT-E04)

    def _processed_events(self) -> bool:
        """Confere se o grupo de BD já criou a tabela; depois de achar, não consulta de novo."""
        if not self._tem_processed_events:
            self._tem_processed_events = self._executar(
                "SELECT to_regclass('public.processed_events') IS NOT NULL", buscar="um")[0]
            if not self._tem_processed_events:
                logger.warning("public.processed_events não existe: eventos sem deduplicação e reservas sem registro")
        return self._tem_processed_events

    def evento_processado(self, event_id: str) -> bool:
        if not self._processed_events():
            return False
        return self._executar("SELECT 1 FROM public.processed_events WHERE servico = %s AND event_id = %s",
                              (SERVICO, event_id), "um") is not None

    def registrar_evento_processado(self, event_id: str) -> None:
        if self._processed_events():
            self._executar("INSERT INTO public.processed_events (servico, event_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                           (SERVICO, event_id))

    def obter_reserva(self, pedido_id: str, fornecimento_id: str) -> dict | None:
        if not self._processed_events():
            return None
        linha = self._executar("SELECT event_id FROM public.processed_events WHERE servico = %s AND starts_with(event_id, %s)",
                               (SERVICO, f"res:{pedido_id}:"), "um")
        if linha is None:
            return None
        situacao, quantidade = linha[0][len(f"res:{pedido_id}:"):].split(":")
        return {"pedido_id": pedido_id, "fornecimento_id": fornecimento_id, "quantidade": int(quantidade),
                "situacao": SITUACAO_POR_CODIGO[situacao], "criado_em": None, "atualizado_em": None}

    def salvar_reserva(self, reserva: dict) -> None:
        if not self._processed_events():
            logger.warning(f"reserva do pedido {reserva['pedido_id']} sem registro (falta public.processed_events)")
            return
        prefixo = f"res:{reserva['pedido_id']}:"
        chave = f"{prefixo}{SITUACOES[reserva['situacao']]}:{int(reserva['quantidade'])}"
        if len(chave) > 64:
            raise ValueError(f"pedidoId longo demais para registrar a reserva: {reserva['pedido_id']}")
        self._executar("DELETE FROM public.processed_events WHERE servico = %s AND starts_with(event_id, %s)", (SERVICO, prefixo))
        self._executar("INSERT INTO public.processed_events (servico, event_id) VALUES (%s, %s)", (SERVICO, chave))

    # ------------------------------------------------ produtos (tabela compartilhada)

    def salvar_produto_referencia(self, produto: dict) -> None:
        """Nada a gravar: o produto já está em public.produto, gravado pelo produtos-service."""

    def obter_produto_referencia(self, produto_id: str) -> dict | None:
        pid = _uuid(produto_id)
        if pid is None:
            return None
        linha = self._executar("SELECT id::text, nome, unidade_medida, tipo_transporte_necessario, ativo FROM public.produto "
                               "WHERE id = %s", (pid,), "um")
        if linha is None:
            return None
        return {"produto_id": linha[0], "nome": linha[1], "unidade": linha[2], "tipo_transporte": linha[3], "ativo": linha[4],
                "versao_evento": ""}

    # ------------------------------------------------ fornecimentos

    def origem_da_empresa(self, empresa_id: str) -> dict | None:
        eid = _uuid(empresa_id)
        if eid is None:
            return None
        linha = self._executar("SELECT cidade, estado FROM public.endereco WHERE empresa_id = %s AND principal ORDER BY id LIMIT 1",
                               (eid,), "um")
        return _origem(*linha) if linha else None

    def inserir_fornecimento(self, fornecimento: dict) -> None:
        if _uuid(fornecimento["fornecedor_id"]) is None:
            raise ErroApi(422, "EMPRESA_NAO_CADASTRADA", f"Empresa {fornecimento['fornecedor_id']} não está cadastrada.")
        try:
            self._executar(
                "INSERT INTO public.fornecimento (id, negociacao_id, fornecedor_id, produto_id, preco_unitario, quantidade_disponivel) "
                "VALUES (%s, NULL, %s, %s, %s, %s)",
                (fornecimento["fornecimento_id"], fornecimento["fornecedor_id"], fornecimento["produto_id"],
                 fornecimento["preco"], fornecimento["quantidade_disponivel"]))
        except errors.NotNullViolation as erro:
            if erro.diag.column_name == "negociacao_id":
                raise ErroApi(503, "CADASTRO_INDISPONIVEL", "O banco ainda exige negociacao_id no fornecimento; "
                                                            "a mudança foi pedida ao grupo de BD (zzMaverick/BDSD#7).")
            raise
        except errors.ForeignKeyViolation as erro:
            if erro.diag.constraint_name == "fk_fornecimento_fornecedor":
                raise ErroApi(422, "EMPRESA_NAO_CADASTRADA", f"Empresa {fornecimento['fornecedor_id']} não está cadastrada.")
            if erro.diag.constraint_name == "fk_fornecimento_produto":
                raise ErroApi(422, "PRODUTO_INEXISTENTE", f"Produto {fornecimento['produto_id']} não é conhecido ou foi excluído.")
            raise

    def obter_fornecimento(self, fornecimento_id: str) -> dict | None:
        fid = _uuid(fornecimento_id)
        if fid is None:
            return None
        linha = self._executar(f"{SELECT} WHERE f.id = %s AND f.ativo", (fid,), "um")
        return _fornecimento(linha) if linha else None

    def listar_fornecimentos(self, produto_id: str | None, offset: int, limite: int,
                             incluir_zeradas_de: tuple[str, ...] = ()) -> tuple[list[dict], int]:
        # Oferta com disponível zero ou preço zero só aparece para o próprio fornecedor (RN-18 da ESP-FRN-001)
        condicoes = ["f.ativo", "((f.quantidade_disponivel > 0 AND f.preco_unitario > 0) OR f.fornecedor_id::text = ANY(%s))"]
        parametros: tuple = (list(incluir_zeradas_de),)
        if produto_id is not None:
            condicoes.append("f.produto_id::text = %s")
            parametros += (produto_id,)
        filtro = "WHERE " + " AND ".join(condicoes)
        linhas = self._executar(f"{SELECT} {filtro} ORDER BY f.id LIMIT %s OFFSET %s", parametros + (limite, offset), "todos")
        total = self._executar(f"SELECT count(*) FROM public.fornecimento f {filtro}", parametros, "um")[0]
        return [_fornecimento(linha) for linha in linhas], total

    def aplicar_movimento(self, fornecimento_id: str, delta_disponivel: int, atualizado_em: datetime) -> dict | None:
        fid = _uuid(fornecimento_id)
        if fid is None:
            return None
        linha = self._executar("UPDATE public.fornecimento SET quantidade_disponivel = quantidade_disponivel + %s "
                               "WHERE id = %s AND ativo AND quantidade_disponivel + %s >= 0 RETURNING id",
                               (delta_disponivel, fid, delta_disponivel), "um")
        return self.obter_fornecimento(fid) if linha else None

    def alterar_preco(self, fornecimento_id: str, preco: Decimal, atualizado_em: datetime) -> dict | None:
        fid = _uuid(fornecimento_id)
        if fid is None:
            return None
        linha = self._executar("UPDATE public.fornecimento SET preco_unitario = %s WHERE id = %s AND ativo RETURNING id",
                               (preco, fid), "um")
        return self.obter_fornecimento(fid) if linha else None

    def zerar_disponivel(self, fornecimento_id: str, atualizado_em: datetime) -> tuple[dict, int] | None:
        """Encerra a oferta: zera o disponível e devolve quanto havia, num só comando (sem perder reserva concorrente)."""
        fid = _uuid(fornecimento_id)
        if fid is None:
            return None
        linha = self._executar(
            "WITH antes AS (SELECT id AS alvo, quantidade_disponivel AS havia FROM public.fornecimento WHERE id = %s AND ativo "
            "FOR UPDATE) UPDATE public.fornecimento SET quantidade_disponivel = 0 FROM antes WHERE id = antes.alvo "
            "RETURNING antes.havia", (fid,), "um")
        return (self.obter_fornecimento(fid), linha[0]) if linha else None

    def disponivel(self) -> bool:
        try:
            self._executar("SELECT 1", buscar="um")
            return True
        except Exception:
            return False
