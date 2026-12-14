"""Porta RepositorioFornecimentos sobre o banco do grupo de BD (zzMaverick/BDSD).

Conecta com o usuário svc_fornecimentos (RNF-24) e no máximo 5 conexões (RNF-23).
`transacao()` prende uma conexão à thread atual: todas as chamadas feitas dentro do
mesmo `with` usam a mesma transação, confirmada no fim ou desfeita em exceção.

Onde fica cada dado (migração 008_fornecimentos.sql do BDSD, resposta à BDSD#7):
- a oferta publicada pelo fornecedor fica em fornecimentos.oferta (preço, quantidade, ativo e criado_em);
  o fornecimentoId da API e dos eventos é o id dela. public.fornecimento é a oferta dentro de uma
  negociação e quem grava lá é o Mercado, que liga as duas em fornecimentos.fornecimento_oferta;
- a unidade vem de public.produto e a origem do endereço principal da empresa (public.endereco); se houver
  mais de um principal, vale o que tem cidade e UF. Sem nenhum, a cidade e a UF informadas no cadastro da
  oferta viram o endereço principal da empresa;
- reservar desconta direto da quantidade da oferta (UPDATE condicional, saldo nunca negativo);
- os eventos já processados (CT-E04) e o registro das reservas ficam em fornecimentos.processed_events.
  As reservas usam a chave "res:<pedido>:<situação>:<quantidade>".
Se a migração 008 ainda não foi aplicada no banco, as rotas respondem 503 CADASTRO_INDISPONIVEL.
"""

import logging
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal

import psycopg2
from psycopg2 import errors
from psycopg2.pool import ThreadedConnectionPool

from app.erros import ErroApi

logger = logging.getLogger(__name__)

SITUACOES = {"RESERVADA": "R", "LIBERADA": "L", "BAIXADA": "B", "CANCELADA_SEM_RESERVA": "C"}
SITUACAO_POR_CODIGO = {codigo: nome for nome, codigo in SITUACOES.items()}

SELECT = ("SELECT f.id::text, f.fornecedor_id::text, f.produto_id::text, p.unidade_medida, f.preco_unitario, "
          "f.quantidade, e.cidade, e.estado, f.criado_em "
          "FROM fornecimentos.oferta f JOIN public.produto p ON p.id = f.produto_id "
          "LEFT JOIN LATERAL (SELECT cidade, estado FROM public.endereco WHERE empresa_id = f.fornecedor_id AND principal "
          "ORDER BY (coalesce(btrim(cidade), '') = '' OR coalesce(btrim(estado), '') = ''), id LIMIT 1) e ON TRUE")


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
        "criado_por_usuario_id": None, "criado_em": linha[8], "atualizado_em": None,
    }


class RepositorioFornecimentosPostgres:
    def __init__(self, dsn: str, max_conexoes: int = 5):
        self._pool = ThreadedConnectionPool(1, max_conexoes, dsn)
        self._local = threading.local()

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
        except (errors.UndefinedTable, errors.InvalidSchemaName, errors.InsufficientPrivilege) as erro:
            if avulsa:
                conexao.rollback()
            logger.error(f"tabela ou permissão do BDSD ausente: {erro}")
            raise ErroApi(503, "CADASTRO_INDISPONIVEL", "O banco ainda não tem o schema fornecimentos "
                                                        "(migração 008_fornecimentos.sql do BDSD).") from erro
        except (errors.StringDataRightTruncation, errors.NumericValueOutOfRange, errors.CheckViolation) as erro:
            if avulsa:
                conexao.rollback()
            raise ErroApi(422, "DADOS_INVALIDOS", "Os valores enviados ultrapassam os limites aceitos pelo banco (preço, quantidade ou origem).") from erro
        except (psycopg2.OperationalError, psycopg2.InterfaceError) as erro:
            if avulsa:
                conexao.rollback()
            logger.error(f"banco de fornecimentos indisponível: {erro}")
            raise ErroApi(503, "DEPENDENCIA_INDISPONIVEL", "O banco de dados está temporariamente indisponível. Tente novamente em instantes.") from erro
        except BaseException:
            if avulsa:
                conexao.rollback()
            raise
        finally:
            if avulsa:
                self._pool.putconn(conexao)

    # ------------------------------------------------ processed_events (CT-E04)

    def evento_processado(self, event_id: str) -> bool:
        return self._executar("SELECT 1 FROM fornecimentos.processed_events WHERE event_id = %s", (event_id,), "um") is not None

    def registrar_evento_processado(self, event_id: str) -> None:
        self._executar("INSERT INTO fornecimentos.processed_events (event_id) VALUES (%s) ON CONFLICT DO NOTHING", (event_id,))

    def obter_reserva(self, pedido_id: str, fornecimento_id: str) -> dict | None:
        linha = self._executar("SELECT event_id FROM fornecimentos.processed_events WHERE starts_with(event_id, %s)",
                               (f"res:{pedido_id}:",), "um")
        if linha is None:
            return None
        situacao, quantidade = linha[0][len(f"res:{pedido_id}:"):].split(":")
        return {"pedido_id": pedido_id, "fornecimento_id": fornecimento_id, "quantidade": int(quantidade),
                "situacao": SITUACAO_POR_CODIGO[situacao], "criado_em": None, "atualizado_em": None}

    def salvar_reserva(self, reserva: dict) -> None:
        prefixo = f"res:{reserva['pedido_id']}:"
        chave = f"{prefixo}{SITUACOES[reserva['situacao']]}:{int(reserva['quantidade'])}"
        if len(chave) > 64:
            raise ValueError(f"pedidoId longo demais para registrar a reserva: {reserva['pedido_id']}")
        self._executar("DELETE FROM fornecimentos.processed_events WHERE starts_with(event_id, %s)", (prefixo,))
        self._executar("INSERT INTO fornecimentos.processed_events (event_id) VALUES (%s)", (chave,))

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

    def salvar_empresa(self, empresa: dict) -> None:
        eid = _uuid(empresa.get("empresa_id"))
        if eid is None:
            return
        self._executar(
            "INSERT INTO public.empresa (id, razao_social, cnpj, email, senha_hash, status) "
            "VALUES (%s, %s, %s, %s, '!IDENTITY_MANAGED!', %s) ON CONFLICT DO NOTHING",
            (eid, empresa["razao_social"][:150], empresa["cnpj"], f"{eid}@identity.invalid", empresa.get("status", "ATIVA")),
        )
        perfis = list(empresa.get("perfis") or ())
        if perfis:
            self._executar(
                "INSERT INTO public.empresa_perfil (empresa_id, perfil_id, ativo) "
                "SELECT e.id, p.id, TRUE FROM public.empresa e JOIN public.perfil p ON p.nome = ANY(%s) "
                "WHERE e.id = %s ON CONFLICT (empresa_id, perfil_id) DO NOTHING",
                (perfis, eid),
            )

    def origem_da_empresa(self, empresa_id: str) -> dict | None:
        eid = _uuid(empresa_id)
        if eid is None:
            raise ErroApi(422, "EMPRESA_NAO_CADASTRADA", f"Empresa {empresa_id} não está cadastrada.")
        linha = self._executar("SELECT cidade, estado FROM public.endereco WHERE empresa_id = %s AND principal "
                               "ORDER BY (coalesce(btrim(cidade), '') = '' OR coalesce(btrim(estado), '') = ''), id LIMIT 1",
                               (eid,), "um")
        if linha:
            return _origem(*linha)
        # Sem endereço: confere se a empresa existe, para não pedir origem a quem nem está em public.empresa
        if self._executar("SELECT 1 FROM public.empresa WHERE id = %s", (eid,), "um") is None:
            raise ErroApi(422, "EMPRESA_NAO_CADASTRADA", f"Empresa {empresa_id} não está cadastrada.")
        return None

    def definir_origem_da_empresa(self, empresa_id: str, origem: dict) -> dict:
        """Grava cidade e UF informadas no cadastro da oferta como endereço principal da empresa.

        Só é chamado quando a empresa não tem principal com cidade e UF. Completa o principal que já existe
        (por exemplo, só com coordenadas) ou cria um. Deve rodar dentro de transacao(): a trava por empresa
        evita dois endereços criados por cadastros simultâneos.
        """
        eid = _uuid(empresa_id)
        if eid is None:
            raise ErroApi(422, "EMPRESA_NAO_CADASTRADA", f"Empresa {empresa_id} não está cadastrada.")
        self._executar("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"endereco:{eid}",), "um")
        atual = self.origem_da_empresa(eid)
        if atual is not None:
            return atual  # outro cadastro gravou antes
        try:
            linha = self._executar(
                "UPDATE public.endereco SET cidade = %s, estado = %s WHERE id = (SELECT id FROM public.endereco "
                "WHERE empresa_id = %s AND principal ORDER BY id LIMIT 1) RETURNING id",
                (origem["cidade"], origem["uf"], eid), "um")
            if linha is None:
                self._executar("INSERT INTO public.endereco (empresa_id, tipo, cidade, estado, principal) "
                               "VALUES (%s, 'ORIGEM', %s, %s, TRUE)", (eid, origem["cidade"], origem["uf"]))
        except errors.ForeignKeyViolation:
            raise ErroApi(422, "EMPRESA_NAO_CADASTRADA", f"Empresa {empresa_id} não está cadastrada.")
        return {"cidade": origem["cidade"], "uf": origem["uf"]}

    def inserir_fornecimento(self, fornecimento: dict) -> None:
        if _uuid(fornecimento["fornecedor_id"]) is None:
            raise ErroApi(422, "EMPRESA_NAO_CADASTRADA", f"Empresa {fornecimento['fornecedor_id']} não está cadastrada.")
        criado_em = fornecimento.get("criado_em")
        if isinstance(criado_em, datetime) and criado_em.tzinfo is None:
            criado_em = criado_em.replace(tzinfo=timezone.utc)
        try:
            self._executar(
                "INSERT INTO fornecimentos.oferta (id, fornecedor_id, produto_id, preco_unitario, quantidade, criado_em) "
                "VALUES (%s, %s, %s, %s, %s, COALESCE(%s, NOW()))",
                (fornecimento["fornecimento_id"], fornecimento["fornecedor_id"], fornecimento["produto_id"],
                 fornecimento["preco"], fornecimento["quantidade_disponivel"], criado_em))
        except errors.ForeignKeyViolation as erro:
            if erro.diag.constraint_name == "oferta_fornecedor_id_fkey":
                raise ErroApi(422, "EMPRESA_NAO_CADASTRADA", f"Empresa {fornecimento['fornecedor_id']} não está cadastrada.")
            if erro.diag.constraint_name == "oferta_produto_id_fkey":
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
        condicoes = ["f.ativo", "((f.quantidade > 0 AND f.preco_unitario > 0) OR f.fornecedor_id::text = ANY(%s))"]
        parametros: tuple = (list(incluir_zeradas_de),)
        if produto_id is not None:
            condicoes.append("f.produto_id::text = %s")
            parametros += (produto_id,)
        filtro = "WHERE " + " AND ".join(condicoes)
        linhas = self._executar(f"{SELECT} {filtro} ORDER BY f.id LIMIT %s OFFSET %s", parametros + (limite, offset), "todos")
        total = self._executar(f"SELECT count(*) FROM fornecimentos.oferta f {filtro}", parametros, "um")[0]
        return [_fornecimento(linha) for linha in linhas], total

    def aplicar_movimento(self, fornecimento_id: str, delta_disponivel: int, atualizado_em: datetime) -> dict | None:
        fid = _uuid(fornecimento_id)
        if fid is None:
            return None
        linha = self._executar("UPDATE fornecimentos.oferta SET quantidade = quantidade + %s "
                               "WHERE id = %s AND ativo AND quantidade + %s >= 0 RETURNING id",
                               (delta_disponivel, fid, delta_disponivel), "um")
        return self.obter_fornecimento(fid) if linha else None

    def alterar_preco(self, fornecimento_id: str, preco: Decimal, atualizado_em: datetime) -> dict | None:
        fid = _uuid(fornecimento_id)
        if fid is None:
            return None
        linha = self._executar("UPDATE fornecimentos.oferta SET preco_unitario = %s WHERE id = %s AND ativo RETURNING id",
                               (preco, fid), "um")
        return self.obter_fornecimento(fid) if linha else None

    def zerar_disponivel(self, fornecimento_id: str, atualizado_em: datetime) -> tuple[dict, int] | None:
        """Encerra a oferta: zera o disponível e devolve quanto havia, num só comando (sem perder reserva concorrente)."""
        fid = _uuid(fornecimento_id)
        if fid is None:
            return None
        linha = self._executar(
            "WITH antes AS (SELECT id AS alvo, quantidade AS havia FROM fornecimentos.oferta WHERE id = %s AND ativo "
            "FOR UPDATE) UPDATE fornecimentos.oferta SET quantidade = 0 FROM antes WHERE id = antes.alvo "
            "RETURNING antes.havia", (fid,), "um")
        return (self.obter_fornecimento(fid), linha[0]) if linha else None

    def disponivel(self) -> bool:
        try:
            self._executar("SELECT 1", buscar="um")
            return True
        except Exception:
            return False
