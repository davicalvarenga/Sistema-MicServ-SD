"""Testes do adaptador PostgreSQL sobre o banco do grupo de BD (rodam só com PG_ADMIN_DSN e BDSD_DIR definidos).

BDSD_DIR é uma cópia do repositório zzMaverick/BDSD; o banco é criado com 01_estrutura.sql e 02_carga_perfis.sql,
e as permissões seguem database/permissions/01_roles_e_permissoes.sql do kit (DML em todas as tabelas do public).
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


@pytest.fixture(scope="module")
def banco():
    nome = "portal_b2b_teste_" + uuid.uuid4().hex[:8]
    admin = psycopg2.connect(ADMIN)
    admin.autocommit = True
    with admin.cursor() as cursor:
        cursor.execute("DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'svc_produtos') "
                       "THEN CREATE ROLE svc_produtos LOGIN; END IF; END $$")
        cursor.execute(f"CREATE DATABASE {nome}")
    dsn_admin = ADMIN.replace("dbname=postgres", f"dbname={nome}")
    conexao = psycopg2.connect(dsn_admin)
    conexao.autocommit = True
    with conexao.cursor() as cursor:
        for arquivo in ("01_estrutura.sql", "02_carga_perfis.sql"):
            cursor.execute(pathlib.Path(BDSD, arquivo).read_text(encoding="utf-8"))
        cursor.execute("GRANT USAGE ON SCHEMA public TO svc_produtos; "
                       "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO svc_produtos")
    conexao.close()
    yield dsn_admin, dsn_admin.replace("user=postgres", "user=svc_produtos")
    admin.cursor().execute(f"DROP DATABASE {nome} WITH (FORCE)")
    admin.close()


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
    # O modelo do grupo de BD não guarda peso, autor nem datas
    nulos = ("peso_unitario_kg", "cadastrado_por_empresa_id", "cadastrado_por_usuario_id", "cadastrado_em", "atualizado_em")
    assert lido == {**criado, **{campo: None for campo in nulos}}
    cliente.post("/api/v1/produtos", json={**PRODUTO_VALIDO, "nome": "Soja", "categoria": "GRAOS"}, headers=auth("BUYER"))
    lista = cliente.get("/api/v1/produtos?categoria=GRAOS", headers=auth("BUYER")).json()
    assert lista["total"] == 1 and lista["itens"][0]["nome"] == "Soja"
    assert cliente.get("/api/v1/produtos?size=1&page=2", headers=auth("BUYER")).json()["total"] == 2
    assert cliente.get("/api/v1/produtos/nao-e-uuid", headers=auth("BUYER")).status_code == 404


def test_alteracao_exclusao_e_movimentacao(banco):
    from tests.conftest import PRODUTO_VALIDO, auth

    repo, bus, cliente = _cliente(banco[1])
    livre = cliente.post("/api/v1/produtos", json=PRODUTO_VALIDO, headers=auth()).json()
    assert livre["com_movimentacao"] is False
    r = cliente.put(f"/api/v1/produtos/{livre['produto_id']}", json={**PRODUTO_VALIDO, "nome": "Leite A2", "categoria": "GRAOS"},
                    headers=auth())
    assert r.status_code == 200
    lido = cliente.get(f"/api/v1/produtos/{livre['produto_id']}", headers=auth()).json()
    assert (lido["nome"], lido["categoria"]) == ("Leite A2", "GRAOS")
    assert cliente.delete(f"/api/v1/produtos/{livre['produto_id']}", headers=auth()).status_code == 204
    assert cliente.get(f"/api/v1/produtos/{livre['produto_id']}", headers=auth()).status_code == 404

    # Produto referenciado por uma negociação (tabela de outro serviço) passa a ter movimentação
    usado = cliente.post("/api/v1/produtos", json=PRODUTO_VALIDO, headers=auth()).json()
    with psycopg2.connect(banco[0]) as conexao, conexao.cursor() as cursor:
        cursor.execute("INSERT INTO public.processo_negociacao (produto_id) VALUES (%s)", (usado["produto_id"],))
    assert repo.obter(usado["produto_id"])["com_movimentacao"] is True
    assert cliente.put(f"/api/v1/produtos/{usado['produto_id']}", json=PRODUTO_VALIDO, headers=auth()).status_code == 409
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
