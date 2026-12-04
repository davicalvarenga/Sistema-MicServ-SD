"""Porta ProdutoRepositorio sobre a tabela public.produto do banco do grupo de BD (zzMaverick/BDSD).

Conecta com o usuário svc_produtos (RNF-24) e no máximo 5 conexões (RNF-23).
O modelo do grupo de BD não guarda peso unitário, autor nem datas do produto: esses campos
voltam como null na leitura. A categoria fica em public.categoria_produto, pelo nome.
"Com movimentação" é calculado pelas referências ao produto nas outras tabelas.
"""

import uuid

from psycopg2.pool import ThreadedConnectionPool

# Tabelas que apontam para public.produto (FKs do 01_estrutura.sql do BDSD)
MOVIMENTADO = ("(EXISTS (SELECT 1 FROM public.fornecimento x WHERE x.produto_id = p.id) "
               "OR EXISTS (SELECT 1 FROM public.demanda x WHERE x.produto_id = p.id) "
               "OR EXISTS (SELECT 1 FROM public.pedido x WHERE x.produto_id = p.id) "
               "OR EXISTS (SELECT 1 FROM public.processo_negociacao x WHERE x.produto_id = p.id))")

SELECT = (f"SELECT p.id::text, p.nome, c.nome, p.unidade_medida, p.tipo_transporte_necessario, {MOVIMENTADO} "
          "FROM public.produto p JOIN public.categoria_produto c ON c.id = p.categoria_id")


def _uuid(valor) -> str | None:
    try:
        return str(uuid.UUID(str(valor)))
    except ValueError:
        return None


def _produto(linha) -> dict:
    return {
        "produto_id": linha[0], "nome": linha[1], "categoria": linha[2], "unidade": linha[3], "tipo_transporte": linha[4],
        "peso_unitario_kg": None, "cadastrado_por_empresa_id": None, "cadastrado_por_usuario_id": None,
        "cadastrado_em": None, "atualizado_em": None, "com_movimentacao": linha[5],
    }


class RepositorioProdutosPostgres:
    def __init__(self, dsn: str, max_conexoes: int = 5, categorias: tuple[str, ...] = ()):
        self._pool = ThreadedConnectionPool(1, max_conexoes, dsn)
        if categorias:
            self.carregar_categorias(categorias)

    def _executar(self, sql: str, parametros=(), buscar: str | None = None):
        conexao = self._pool.getconn()
        try:
            with conexao, conexao.cursor() as cursor:
                cursor.execute(sql, parametros)
                if buscar == "um":
                    return cursor.fetchone()
                if buscar == "todos":
                    return cursor.fetchall()
                return None
        finally:
            self._pool.putconn(conexao)

    def carregar_categorias(self, categorias: tuple[str, ...]) -> None:
        """Cria as categorias que faltam. A trava evita duplicar quando as duas instâncias sobem juntas."""
        self._executar(
            "SELECT pg_advisory_xact_lock(hashtext('produtos.categorias')); "
            "INSERT INTO public.categoria_produto (nome) SELECT n FROM unnest(%s::text[]) AS n "
            "WHERE NOT EXISTS (SELECT 1 FROM public.categoria_produto c WHERE c.nome = n)",
            (list(categorias),))

    def inserir(self, produto: dict) -> None:
        linha = self._executar(
            "INSERT INTO public.produto (id, categoria_id, nome, unidade_medida, tipo_transporte_necessario) "
            "SELECT %s, c.id, %s, %s, %s FROM public.categoria_produto c WHERE c.nome = %s ORDER BY c.id LIMIT 1 RETURNING id",
            (produto["produto_id"], produto["nome"], produto["unidade"], produto["tipo_transporte"], produto["categoria"]), "um")
        if linha is None:
            raise RuntimeError(f"Categoria {produto['categoria']} não existe em public.categoria_produto.")

    def marcar_movimentado(self, produto_id: str) -> bool:
        """A movimentação vem das outras tabelas; aqui só diz se o produto existe."""
        return self.obter(produto_id) is not None

    def atualizar_se_sem_movimentacao(self, produto: dict) -> bool:
        """UPDATE condicional: falha se outro serviço passou a referenciar o produto entre a leitura e a gravação."""
        pid = _uuid(produto["produto_id"])
        if pid is None:
            return False
        linha = self._executar(
            "UPDATE public.produto p SET nome = %s, unidade_medida = %s, tipo_transporte_necessario = %s, "
            "categoria_id = (SELECT c.id FROM public.categoria_produto c WHERE c.nome = %s ORDER BY c.id LIMIT 1) "
            f"WHERE p.id = %s AND p.ativo AND NOT {MOVIMENTADO} RETURNING p.id",
            (produto["nome"], produto["unidade"], produto["tipo_transporte"], produto["categoria"], pid), "um")
        return linha is not None

    def excluir_se_sem_movimentacao(self, produto_id: str) -> bool:
        pid = _uuid(produto_id)
        if pid is None:
            return False
        linha = self._executar(f"DELETE FROM public.produto p WHERE p.id = %s AND NOT {MOVIMENTADO} RETURNING p.id",
                               (pid,), "um")
        return linha is not None

    def obter(self, produto_id: str) -> dict | None:
        pid = _uuid(produto_id)
        if pid is None:
            return None
        linha = self._executar(f"{SELECT} WHERE p.id = %s AND p.ativo", (pid,), "um")
        return _produto(linha) if linha else None

    def listar(self, categoria: str | None, offset: int, limite: int) -> tuple[list[dict], int]:
        filtro = "WHERE p.ativo" + (" AND c.nome = %s" if categoria is not None else "")
        parametros = (categoria,) if categoria is not None else ()
        linhas = self._executar(f"{SELECT} {filtro} ORDER BY p.nome, p.id LIMIT %s OFFSET %s",
                                parametros + (limite, offset), "todos")
        total = self._executar("SELECT count(*) FROM public.produto p JOIN public.categoria_produto c ON c.id = p.categoria_id "
                               f"{filtro}", parametros, "um")[0]
        return [_produto(linha) for linha in linhas], total

    def disponivel(self) -> bool:
        try:
            self._executar("SELECT 1", buscar="um")
            return True
        except Exception:
            return False
