"""Testes do adaptador PostgreSQL sobre o banco do grupo de BD (rodam só com PG_ADMIN_DSN e BDSD_DIR definidos).

BDSD_DIR é uma cópia do repositório zzMaverick/BDSD. O banco "banco" é criado com 01_estrutura.sql, 02_carga_perfis.sql
e todas as migrations/*.sql, na ordem, como o pipeline do BDSD aplica no RDS; o "baseline" fica sem as migrações.
As permissões do public seguem database/permissions/01_roles_e_permissoes.sql do kit (DML em todas as tabelas do public).
"""

import os
import pathlib
import uuid

import psycopg2
import pytest
from fastapi.testclient import TestClient

ADMIN = os.environ.get("PG_ADMIN_DSN")
BDSD = os.environ.get("BDSD_DIR")

pytestmark = pytest.mark.skipif(not (ADMIN and BDSD), reason="PG_ADMIN_DSN e BDSD_DIR não definidos")


def _criar_banco(com_migracoes: bool):
    nome = "portal_b2b_teste_" + uuid.uuid4().hex[:8]
    admin = psycopg2.connect(ADMIN)
    admin.autocommit = True
    with admin.cursor() as cursor:
        cursor.execute("DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'svc_produtos') "
                       "THEN CREATE ROLE svc_produtos LOGIN; END IF; END $$")
        cursor.execute(f"CREATE DATABASE {nome}")
    admin.close()
    dsn_admin = ADMIN.replace("dbname=postgres", f"dbname={nome}")
    conexao = psycopg2.connect(dsn_admin)
    conexao.autocommit = True
    with conexao.cursor() as cursor:
        for arquivo in ("01_estrutura.sql", "02_carga_perfis.sql"):
            cursor.execute(pathlib.Path(BDSD, arquivo).read_text(encoding="utf-8"))
        cursor.execute("GRANT USAGE ON SCHEMA public TO svc_produtos; "
                       "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO svc_produtos")
        if com_migracoes:
            for arquivo in sorted(pathlib.Path(BDSD, "migrations").glob("*.sql")):
                cursor.execute(arquivo.read_text(encoding="utf-8"))
    conexao.close()
    return nome, dsn_admin


def _apagar_banco(nome):
    admin = psycopg2.connect(ADMIN)
    admin.autocommit = True
    admin.cursor().execute(f"DROP DATABASE {nome} WITH (FORCE)")
    admin.close()


@pytest.fixture(scope="module")
def banco():
    nome, dsn_admin = _criar_banco(True)
    yield dsn_admin, dsn_admin.replace("user=postgres", "user=svc_produtos")
    _apagar_banco(nome)


@pytest.fixture(scope="module")
def baseline():
    nome, dsn_admin = _criar_banco(False)
    yield dsn_admin, dsn_admin.replace("user=postgres", "user=svc_produtos")
    _apagar_banco(nome)


def _cliente(dsn):
    from adaptadores.postgres import RepositorioProdutosPostgres
    from app.main import CATEGORIAS, create_app
    from tests.conftest import FakeBus, FakeChaves, FakeClock

    repo = RepositorioProdutosPostgres(dsn, categorias=CATEGORIAS)
    bus = FakeBus()
    return repo, bus, TestClient(create_app(bus, FakeClock(), repo, FakeChaves()))


def test_categorias_carregadas_uma_vez(banco):
    from adaptadores.postgres import RepositorioProdutosPostgres
    from app.main import CATEGORIAS

    _cliente(banco[1])
    RepositorioProdutosPostgres(banco[1], categorias=CATEGORIAS)  # segunda instância não duplica
    with psycopg2.connect(banco[0]) as conexao, conexao.cursor() as cursor:
        cursor.execute("SELECT nome, count(*) FROM public.categoria_produto GROUP BY nome")
        assert dict(cursor.fetchall()) == {c: 1 for c in CATEGORIAS}


def test_fluxo_completo_com_o_servico(banco):
    from tests.conftest import PRODUTO_VALIDO, auth

    repo, _, cliente = _cliente(banco[1])
    assert repo.disponivel()
    r = cliente.post("/api/v1/produtos", json={**PRODUTO_VALIDO, "peso_unitario_kg": 1.5}, headers=auth())
    assert r.status_code == 201
    criado = r.json()
    lido = cliente.get(f"/api/v1/produtos/{criado['produto_id']}", headers=auth("BUYER")).json()
    # O peso fica em produtos.produto_detalhe; o modelo do grupo de BD não guarda autor nem datas
    assert lido["peso_unitario_kg"] == 1.5
    with psycopg2.connect(banco[0]) as conexao, conexao.cursor() as cursor:
        cursor.execute("SELECT peso_unitario_kg FROM produtos.produto_detalhe WHERE produto_id = %s", (criado["produto_id"],))
        assert cursor.fetchone()[0] == 1.5
    nulos = ("cadastrado_por_empresa_id", "cadastrado_por_usuario_id", "cadastrado_em", "atualizado_em")
    assert lido == {**criado, **{campo: None for campo in nulos}}
    cliente.post("/api/v1/produtos", json={**PRODUTO_VALIDO, "nome": "Soja", "categoria": "GRAOS"}, headers=auth("BUYER"))
    lista = cliente.get("/api/v1/produtos?categoria=GRAOS", headers=auth("BUYER")).json()
    assert lista["total"] == 1 and lista["itens"][0]["nome"] == "Soja"
    assert cliente.get("/api/v1/produtos?size=1&page=2", headers=auth("BUYER")).json()["total"] == 2
    assert cliente.get("/api/v1/produtos/nao-e-uuid", headers=auth("BUYER")).status_code == 404


def test_alteracao_exclusao_e_movimentacao(banco):
    from tests.conftest import PRODUTO_VALIDO, auth

    repo, bus, cliente = _cliente(banco[1])
    livre = cliente.post("/api/v1/produtos", json={**PRODUTO_VALIDO, "nome": "Leite alteravel"}, headers=auth()).json()
    assert livre["com_movimentacao"] is False
    r = cliente.put(f"/api/v1/produtos/{livre['produto_id']}", json={**PRODUTO_VALIDO, "nome": "Leite A2", "categoria": "GRAOS"},
                    headers=auth())
    assert r.status_code == 200
    lido = cliente.get(f"/api/v1/produtos/{livre['produto_id']}", headers=auth()).json()
    assert (lido["nome"], lido["categoria"], lido["peso_unitario_kg"]) == ("Leite A2", "GRAOS", None)
    # A alteração troca o peso e, sem peso, apaga a linha de detalhe
    corpo = {**PRODUTO_VALIDO, "nome": "Leite A2", "categoria": "GRAOS"}
    cliente.put(f"/api/v1/produtos/{livre['produto_id']}", json={**corpo, "peso_unitario_kg": 2.25}, headers=auth())
    assert repo.obter(livre["produto_id"])["peso_unitario_kg"] == 2.25
    cliente.put(f"/api/v1/produtos/{livre['produto_id']}", json={**corpo, "peso_unitario_kg": 3}, headers=auth())
    assert repo.obter(livre["produto_id"])["peso_unitario_kg"] == 3
    cliente.put(f"/api/v1/produtos/{livre['produto_id']}", json=corpo, headers=auth())
    assert repo.obter(livre["produto_id"])["peso_unitario_kg"] is None
    assert cliente.delete(f"/api/v1/produtos/{livre['produto_id']}", headers=auth()).status_code == 204
    assert cliente.get(f"/api/v1/produtos/{livre['produto_id']}", headers=auth()).status_code == 404

    # Produto referenciado por uma negociação (tabela de outro serviço) passa a ter movimentação
    corpo_usado = {**PRODUTO_VALIDO, "nome": "Leite usado em negociacao"}
    usado = cliente.post("/api/v1/produtos", json=corpo_usado, headers=auth()).json()
    with psycopg2.connect(banco[0]) as conexao, conexao.cursor() as cursor:
        cursor.execute("INSERT INTO public.processo_negociacao (produto_id) VALUES (%s)", (usado["produto_id"],))
    assert repo.obter(usado["produto_id"])["com_movimentacao"] is True
    assert cliente.put(f"/api/v1/produtos/{usado['produto_id']}", json=corpo_usado, headers=auth()).status_code == 409
    assert cliente.delete(f"/api/v1/produtos/{usado['produto_id']}", headers=auth()).status_code == 409
    assert repo.atualizar_se_sem_movimentacao({**repo.obter(usado["produto_id"]), "nome": "X"}) is False
    assert repo.excluir_se_sem_movimentacao(usado["produto_id"]) is False

    # O fornecimento_criado não grava nada: só confere se o produto existe
    for handler in bus.handlers["fornecimento_criado"]:
        handler({"eventId": "evt-pg-1", "payload": {"produtoId": usado["produto_id"]}})
    assert not [p for p in bus.publicadas if p["topic"] == "produtos.dlt"]
    assert repo.marcar_movimentado(usado["produto_id"]) is True
    assert repo.marcar_movimentado(str(uuid.uuid4())) is False
    assert repo.marcar_movimentado("nao-existe") is False


def test_produto_com_oferta_nao_e_excluido(banco):
    """svc_produtos não lê fornecimentos.oferta, mas a chave estrangeira dela impede a exclusão (409)."""
    from tests.conftest import PRODUTO_VALIDO, auth

    repo, _, cliente = _cliente(banco[1])
    produto = cliente.post("/api/v1/produtos", json={**PRODUTO_VALIDO, "nome": "Leite com oferta", "peso_unitario_kg": 10}, headers=auth()).json()
    empresa = str(uuid.uuid4())
    with psycopg2.connect(banco[0]) as conexao, conexao.cursor() as cursor:
        cursor.execute("INSERT INTO public.empresa (id, razao_social, cnpj, email, senha_hash) "
                       "VALUES (%s, 'Fornecedor', '33333333000103', 'f@teste.com', 'x')", (empresa,))
        cursor.execute("INSERT INTO fornecimentos.oferta (fornecedor_id, produto_id, preco_unitario, quantidade) "
                       "VALUES (%s, %s, 10, 5)", (empresa, produto["produto_id"]))
    assert cliente.delete(f"/api/v1/produtos/{produto['produto_id']}", headers=auth()).status_code == 409
    assert repo.obter(produto["produto_id"])["peso_unitario_kg"] == 10


def test_banco_sem_as_migracoes(baseline):
    """Sem a migração 012, o produto é gravado e o peso volta null."""
    from tests.conftest import PRODUTO_VALIDO, auth

    repo, _, cliente = _cliente(baseline[1])
    r = cliente.post("/api/v1/produtos", json={**PRODUTO_VALIDO, "peso_unitario_kg": 1.5}, headers=auth())
    assert r.status_code == 201
    assert repo.obter(r.json()["produto_id"])["peso_unitario_kg"] is None
    cliente.put(f"/api/v1/produtos/{r.json()['produto_id']}", json=PRODUTO_VALIDO, headers=auth())
    assert cliente.delete(f"/api/v1/produtos/{r.json()['produto_id']}", headers=auth()).status_code == 204


def test_produto_duplicado_mesma_categoria_no_postgres(banco):
    from tests.conftest import PRODUTO_VALIDO, auth

    repo, _, cliente = _cliente(banco[1])
    base = {**PRODUTO_VALIDO, "nome": "Arroz branco", "categoria": "GRAOS"}
    p1 = cliente.post("/api/v1/produtos", json=base, headers=auth())
    assert p1.status_code == 201
    pid1 = p1.json()["produto_id"]

    assert repo.existe_duplicado("GRAOS", "  arroz   branco ") is True
    assert repo.existe_duplicado("GRAOS", "arroz branco", ignorar_produto_id=pid1) is False
    assert repo.existe_duplicado("OUTROS", "arroz branco") is False

    dup = cliente.post("/api/v1/produtos", json={**base, "nome": "  ARROZ   branco "}, headers=auth())
    assert dup.status_code == 409 and dup.json()["codigo"] == "PRODUTO_DUPLICADO"

    p2 = cliente.post("/api/v1/produtos", json={**base, "categoria": "OUTROS"}, headers=auth())
    assert p2.status_code == 201
    pid2 = p2.json()["produto_id"]

    assert cliente.put(f"/api/v1/produtos/{pid1}", json={**base, "unidade": "TON"}, headers=auth()).status_code == 200
    colisao = cliente.put(f"/api/v1/produtos/{pid2}", json=base, headers=auth())
    assert colisao.status_code == 409 and colisao.json()["codigo"] == "PRODUTO_DUPLICADO"

    assert cliente.delete(f"/api/v1/produtos/{pid1}", headers=auth()).status_code == 204
    r3 = cliente.post("/api/v1/produtos", json=base, headers=auth())
    assert r3.status_code == 201
    assert cliente.delete(f"/api/v1/produtos/{pid2}", headers=auth()).status_code == 204
    assert cliente.delete(f"/api/v1/produtos/{r3.json()['produto_id']}", headers=auth()).status_code == 204
