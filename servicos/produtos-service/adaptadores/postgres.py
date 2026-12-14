"""Porta ProdutoRepositorio sobre o banco do grupo de BD (zzMaverick/BDSD).

Conecta com o usuário svc_produtos (RNF-24) e no máximo 5 conexões (RNF-23).
O produto fica em public.produto e a categoria em public.categoria_produto, pelo nome.
O peso unitário fica em produtos.produto_detalhe (migração 012_produto_detalhe.sql do BDSD), lido pelo
Pedidos e pela Logística; produto sem peso não tem linha lá. Autor e datas do produto não existem no
modelo e voltam como null na leitura.
"Com movimentação" é calculado pelas referências ao produto nas outras tabelas. fornecimentos.oferta
(migração 008) só entra na conta se svc_produtos puder lê-la; de todo modo, a chave estrangeira dela
impede excluir um produto com oferta, e a exclusão responde como produto com movimentação.
As tabelas das migrações são procuradas ao conectar: sem a 012, o peso volta null e não é gravado.
"""

import logging
import uuid

import psycopg2
from psycopg2 import errors
from psycopg2.pool import ThreadedConnectionPool

from app.erros import ErroApi

logger = logging.getLogger(__name__)

# Tabelas do baseline que apontam para public.produto (FKs do 01_estrutura.sql do BDSD)
REFERENCIAS = ("public.fornecimento", "public.demanda", "public.pedido", "public.processo_negociacao")


def _movimentado(referencias) -> str:
    return "(" + " OR ".join(f"EXISTS (SELECT 1 FROM {tabela} x WHERE x.produto_id = p.id)" for tabela in referencias) + ")"


def _uuid(valor) -> str | None:
    try:
        return str(uuid.UUID(str(valor)))
    except ValueError:
        return None


def _produto(linha) -> dict:
    return {
        "produto_id": linha[0], "nome": linha[1], "categoria": linha[2], "unidade": linha[3], "tipo_transporte": linha[4],
        "peso_unitario_kg": linha[6], "cadastrado_por_empresa_id": None, "cadastrado_por_usuario_id": None,
        "cadastrado_em": None, "atualizado_em": None, "com_movimentacao": linha[5],
    }


class RepositorioProdutosPostgres:
    def __init__(self, dsn: str, max_conexoes: int = 5, categorias: tuple[str, ...] = ()):
        self._pool = ThreadedConnectionPool(1, max_conexoes, dsn)
        self._com_detalhe = self._pode_ler("produtos", "produtos.produto_detalhe")
        if not self._com_detalhe:
            logger.warning("produtos.produto_detalhe não existe ou sem permissão (migração 012 do BDSD): peso não é gravado")
        # A 021 do BDSD protege os dados dos outros serviços com RLS. O banco
        # informa se existem referências sem expor pedidos ou demandas.
        tem_funcao = self._executar(
            "SELECT to_regprocedure('public.produto_tem_movimentacao(uuid)') IS NOT NULL", buscar="um"
        )[0]
        self._movimentado = "public.produto_tem_movimentacao(p.id)" if tem_funcao else _movimentado(REFERENCIAS)
        if self._pode_ler("fornecimentos", "fornecimentos.oferta"):
            self._movimentado = f"({self._movimentado} OR EXISTS (SELECT 1 FROM fornecimentos.oferta x WHERE x.produto_id = p.id))"
        peso = "d.peso_unitario_kg" if self._com_detalhe else "NULL::numeric"
        juncao = " LEFT JOIN produtos.produto_detalhe d ON d.produto_id = p.id" if self._com_detalhe else ""
        self._select = (f"SELECT p.id::text, p.nome, c.nome, p.unidade_medida, p.tipo_transporte_necessario, {self._movimentado}, "
                        f"{peso} FROM public.produto p JOIN public.categoria_produto c ON c.id = p.categoria_id{juncao}")
        if categorias:
            self.carregar_categorias(categorias)

    def _pode_ler(self, schema: str, tabela: str) -> bool:
        # Sem USAGE no schema, to_regclass falha; por isso o schema é conferido antes
        if not self._executar("SELECT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = %s) "
                              "AND has_schema_privilege(%s, 'USAGE')", (schema, schema), "um")[0]:
            return False
        return self._executar("SELECT CASE WHEN to_regclass(%s) IS NULL THEN FALSE ELSE has_table_privilege(%s, 'SELECT') END",
                              (tabela, tabela), "um")[0]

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
        except errors.UniqueViolation as erro:
            raise ErroApi(
                409,
                "PRODUTO_DUPLICADO",
                "Já existe um produto cadastrado com esse mesmo nome nesta categoria. Use o produto existente ou cadastre com outro nome.",
            ) from erro
        except (errors.StringDataRightTruncation, errors.NumericValueOutOfRange, errors.CheckViolation) as erro:
            raise ErroApi(
                422,
                "DADOS_INVALIDOS",
                "Um ou mais campos ultrapassam os limites aceitos pelo banco (nome até 150 caracteres ou peso inválido).",
            ) from erro
        except (errors.UndefinedTable, errors.InvalidSchemaName, errors.InsufficientPrivilege) as erro:
            logger.error("estrutura ou permissão ausente no banco de produtos: %s", erro)
            raise ErroApi(
                503,
                "CADASTRO_INDISPONIVEL",
                "Estrutura ou permissão de banco necessária para Produtos ainda não está disponível.",
            ) from erro
        except (psycopg2.OperationalError, psycopg2.InterfaceError) as erro:
            logger.error("banco de produtos indisponível: %s", erro)
            raise ErroApi(
                503,
                "DEPENDENCIA_INDISPONIVEL",
                "O banco de dados está temporariamente indisponível para concluir a operação. Tente novamente em instantes.",
            ) from erro
        finally:
            self._pool.putconn(conexao)

    def carregar_categorias(self, categorias: tuple[str, ...]) -> None:
        """Cria as categorias que faltam. A trava evita duplicar quando as duas instâncias sobem juntas."""
        self._executar(
            "SELECT pg_advisory_xact_lock(hashtext('produtos.categorias')); "
            "INSERT INTO public.categoria_produto (nome) SELECT n FROM unnest(%s::text[]) AS n "
            "WHERE NOT EXISTS (SELECT 1 FROM public.categoria_produto c WHERE c.nome = n)",
            (list(categorias),))

    def existe_duplicado(self, categoria: str, nome: str, ignorar_produto_id: str | None = None) -> bool:
        """Verifica se já existe produto ativo com o mesmo nome normalizado na categoria."""
        nome_normalizado = " ".join(nome.split()).lower()
        sql = (
            "SELECT 1 FROM public.produto p "
            "JOIN public.categoria_produto c ON c.id = p.categoria_id "
            "WHERE p.ativo AND c.nome = %s "
            "AND lower(regexp_replace(btrim(p.nome), '[[:space:]]+', ' ', 'g')) = %s"
        )
        parametros: tuple = (categoria, nome_normalizado)
        pid = _uuid(ignorar_produto_id) if ignorar_produto_id is not None else None
        if pid is not None:
            sql += " AND p.id <> %s"
            parametros += (pid,)
        return self._executar(sql + " LIMIT 1", parametros, "um") is not None

    def inserir(self, produto: dict) -> None:
        sql = ("INSERT INTO public.produto (id, categoria_id, nome, unidade_medida, tipo_transporte_necessario) "
               "SELECT %s, c.id, %s, %s, %s FROM public.categoria_produto c WHERE c.nome = %s ORDER BY c.id LIMIT 1 RETURNING id")
        parametros = (produto["produto_id"], produto["nome"], produto["unidade"], produto["tipo_transporte"], produto["categoria"])
        if self._com_detalhe:
            sql = (f"WITH novo AS ({sql}), detalhe AS (INSERT INTO produtos.produto_detalhe (produto_id, peso_unitario_kg) "
                   "SELECT id, %s FROM novo WHERE %s IS NOT NULL) SELECT id FROM novo")
            parametros += (produto.get("peso_unitario_kg"),) * 2
        linha = self._executar(sql, parametros, "um")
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
        sql = ("UPDATE public.produto p SET nome = %s, unidade_medida = %s, tipo_transporte_necessario = %s, "
               "categoria_id = (SELECT c.id FROM public.categoria_produto c WHERE c.nome = %s ORDER BY c.id LIMIT 1) "
               f"WHERE p.id = %s AND p.ativo AND NOT {self._movimentado} RETURNING p.id")
        parametros = (produto["nome"], produto["unidade"], produto["tipo_transporte"], produto["categoria"], pid)
        if self._com_detalhe:
            # A alteração substitui o produto inteiro: sem peso, a linha de detalhe sai
            peso = produto.get("peso_unitario_kg")
            sql = (f"WITH alterado AS ({sql}), "
                   "sem_peso AS (DELETE FROM produtos.produto_detalhe WHERE produto_id IN (SELECT id FROM alterado) AND %s IS NULL), "
                   "com_peso AS (INSERT INTO produtos.produto_detalhe (produto_id, peso_unitario_kg) SELECT id, %s FROM alterado "
                   "WHERE %s IS NOT NULL ON CONFLICT (produto_id) DO UPDATE SET peso_unitario_kg = EXCLUDED.peso_unitario_kg) "
                   "SELECT id FROM alterado")
            parametros += (peso, peso, peso)
        linha = self._executar(sql, parametros, "um")
        return linha is not None

    def excluir_se_sem_movimentacao(self, produto_id: str) -> bool:
        pid = _uuid(produto_id)
        if pid is None:
            return False
        try:
            linha = self._executar(f"DELETE FROM public.produto p WHERE p.id = %s AND NOT {self._movimentado} RETURNING p.id",
                                   (pid,), "um")
        except errors.ForeignKeyViolation:
            return False  # referenciado por uma tabela que svc_produtos não lê, como fornecimentos.oferta
        return linha is not None

    def obter(self, produto_id: str) -> dict | None:
        pid = _uuid(produto_id)
        if pid is None:
            return None
        linha = self._executar(f"{self._select} WHERE p.id = %s AND p.ativo", (pid,), "um")
        return _produto(linha) if linha else None

    def listar(self, categoria: str | None, offset: int, limite: int) -> tuple[list[dict], int]:
        filtro = "WHERE p.ativo" + (" AND c.nome = %s" if categoria is not None else "")
        parametros = (categoria,) if categoria is not None else ()
        linhas = self._executar(f"{self._select} {filtro} ORDER BY p.nome, p.id LIMIT %s OFFSET %s",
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
