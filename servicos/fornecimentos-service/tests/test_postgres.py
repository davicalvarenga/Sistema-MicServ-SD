"""Testes do adaptador PostgreSQL sobre o banco do grupo de BD (rodam só com PG_ADMIN_DSN e BDSD_DIR definidos).

BDSD_DIR é uma cópia do repositório zzMaverick/BDSD. Cada teste roda em dois bancos:
- "bdsd": 01_estrutura.sql e 02_carga_perfis.sql, como está hoje no RDS;
- "bdsd7": o mesmo, com o ajuste pedido ao grupo de BD em zzMaverick/BDSD#7
  (negociacao_id aceitando nulo e a tabela processed_events).
As permissões seguem o kit: DML em todas as tabelas do public para svc_fornecimentos.
"""

import os
import pathlib
import threading
import uuid

import psycopg2
import pytest
from fastapi.testclient import TestClient

ADMIN = os.environ.get("PG_ADMIN_DSN")
BDSD = os.environ.get("BDSD_DIR")

pytestmark = pytest.mark.skipif(not (ADMIN and BDSD), reason="PG_ADMIN_DSN e BDSD_DIR não definidos")

PEDIDO_BDSD7 = """
ALTER TABLE public.fornecimento ALTER COLUMN negociacao_id DROP NOT NULL;
CREATE TABLE IF NOT EXISTS public.processed_events (
    servico VARCHAR(50) NOT NULL,
    event_id VARCHAR(64) NOT NULL,
    processed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT pk_processed_events PRIMARY KEY (servico, event_id)
);
GRANT SELECT, INSERT, UPDATE, DELETE ON public.processed_events TO svc_fornecimentos;
"""


def _criar_banco(com_pedido_bdsd7: bool):
    nome = "portal_b2b_teste_" + uuid.uuid4().hex[:8]
    admin = psycopg2.connect(ADMIN)
    admin.autocommit = True
    with admin.cursor() as cursor:
        cursor.execute("DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'svc_fornecimentos') "
                       "THEN CREATE ROLE svc_fornecimentos LOGIN; END IF; END $$")
        cursor.execute(f"CREATE DATABASE {nome}")
    admin.close()
    dsn_admin = ADMIN.replace("dbname=postgres", f"dbname={nome}")
    conexao = psycopg2.connect(dsn_admin)
    conexao.autocommit = True
    with conexao.cursor() as cursor:
        for arquivo in ("01_estrutura.sql", "02_carga_perfis.sql"):
            cursor.execute(pathlib.Path(BDSD, arquivo).read_text(encoding="utf-8"))
        cursor.execute("GRANT USAGE ON SCHEMA public TO svc_fornecimentos; "
                       "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO svc_fornecimentos")
        if com_pedido_bdsd7:
            cursor.execute(PEDIDO_BDSD7)
    conexao.close()
    return nome, dsn_admin


def _apagar_banco(nome):
    admin = psycopg2.connect(ADMIN)
    admin.autocommit = True
    admin.cursor().execute(f"DROP DATABASE {nome} WITH (FORCE)")
    admin.close()


class Banco:
    """Banco de teste com uma empresa com endereço principal, uma sem endereço e um produto."""

    def __init__(self, dsn_admin):
        self.dsn_admin = dsn_admin
        self.dsn = dsn_admin.replace("user=postgres", "user=svc_fornecimentos")
        self.empresa = str(uuid.uuid4())
        self.empresa_sem_endereco = str(uuid.uuid4())
        self.produto = str(uuid.uuid4())
        with psycopg2.connect(dsn_admin) as conexao, conexao.cursor() as cursor:
            for empresa, cnpj in ((self.empresa, "11111111000101"), (self.empresa_sem_endereco, "22222222000102")):
                cursor.execute("INSERT INTO public.empresa (id, razao_social, cnpj, email, senha_hash) VALUES (%s, %s, %s, %s, 'x')",
                               (empresa, f"Empresa {cnpj}", cnpj, f"{cnpj}@teste.com"))
            cursor.execute("INSERT INTO public.endereco (empresa_id, cidade, estado, principal) VALUES (%s, 'Rio Verde', 'GO', TRUE)",
                           (self.empresa,))
            cursor.execute("INSERT INTO public.categoria_produto (nome) VALUES ('GRAOS') RETURNING id")
            categoria = cursor.fetchone()[0]
            cursor.execute("INSERT INTO public.produto (id, categoria_id, nome, unidade_medida, tipo_transporte_necessario) "
                           "VALUES (%s, %s, 'Milho', 'TON', 'GRANEL')", (self.produto, categoria))

    def cliente(self):
        from adaptadores.postgres import RepositorioFornecimentosPostgres
        from app.main import create_app
        from tests.conftest import FakeBus, FakeChaves, FakeClock

        repo = RepositorioFornecimentosPostgres(self.dsn)
        bus = FakeBus()
        return repo, bus, TestClient(create_app(bus, FakeClock(), repo, FakeChaves()))


@pytest.fixture(scope="module")
def bdsd():
    nome, dsn_admin = _criar_banco(False)
    yield Banco(dsn_admin)
    _apagar_banco(nome)


@pytest.fixture(scope="module")
def bdsd7():
    nome, dsn_admin = _criar_banco(True)
    yield Banco(dsn_admin)
    _apagar_banco(nome)


def _cadastrar(cliente, banco, **corpo):
    from tests.conftest import auth
    return cliente.post("/api/v1/fornecimentos", headers=auth(tenant=banco.empresa),
                        json={"produto_id": banco.produto, "preco": 120.0, "quantidade_disponivel": 10, **corpo})


def _entregar(bus, mensagem):
    for handler in bus.handlers[mensagem["eventType"]]:
        handler(mensagem)


def test_banco_atual_recusa_cadastro_sem_negociacao(bdsd):
    """Hoje negociacao_id é NOT NULL: o cadastro responde 503 até o grupo de BD aceitar o pedido da BDSD#7."""
    repo, bus, cliente = bdsd.cliente()
    assert repo.disponivel()
    r = _cadastrar(cliente, bdsd)
    assert r.status_code == 503 and r.json()["codigo"] == "CADASTRO_INDISPONIVEL"
    assert bus.publicadas == []
    # Sem processed_events: não deduplica nem registra reserva, mas não quebra
    assert repo.evento_processado("evt-1") is False
    repo.registrar_evento_processado("evt-1")
    repo.salvar_reserva({"pedido_id": str(uuid.uuid4()), "fornecimento_id": "x", "quantidade": 1, "situacao": "RESERVADA"})


def test_fluxo_completo_com_o_servico(bdsd7):
    from tests.conftest import auth, pedido_atualizado, pedido_criado

    repo, bus, cliente = bdsd7.cliente()
    r = _cadastrar(cliente, bdsd7, origem={"cidade": "Ignorada", "uf": "SP"})
    assert r.status_code == 201
    criado = r.json()
    fid = criado["fornecimento_id"]
    assert (criado["origem"], criado["unidade"], criado["quantidade_disponivel"]) == ({"cidade": "Rio Verde", "uf": "GO"}, "TON", 10)
    lido = cliente.get(f"/api/v1/fornecimentos/{fid}", headers=auth("BUYER")).json()
    nulos = ("criado_por_usuario_id", "criado_em", "atualizado_em")
    assert lido == {**criado, **{campo: None for campo in nulos}}
    assert cliente.get("/api/v1/fornecimentos/nao-e-uuid", headers=auth("BUYER")).status_code == 404
    lista = cliente.get(f"/api/v1/fornecimentos?produto_id={bdsd7.produto}", headers=auth("BUYER")).json()
    assert [f["fornecimento_id"] for f in lista["itens"]] == [fid]

    # Reserva desconta do disponível; evento repetido e pedido repetido não descontam de novo
    pedido = str(uuid.uuid4())
    msg = pedido_criado(pedido, fid, 4.0)
    _entregar(bus, msg)
    _entregar(bus, msg)
    _entregar(bus, pedido_criado(pedido, fid, 4))
    assert repo.obter_fornecimento(fid)["quantidade_disponivel"] == 6
    reservas = [p for p in bus.publicadas if p["topic"] == "estoque_atualizado"]
    assert len(reservas) == 1 and reservas[0]["message"]["payload"]["quantidadeReservada"] == 0
    assert repo.obter_reserva(pedido, fid)["situacao"] == "RESERVADA"

    # Cancelamento devolve; cancelar de novo não devolve outra vez
    _entregar(bus, pedido_atualizado(pedido, fid, "CANCELADO"))
    _entregar(bus, pedido_atualizado(pedido, fid, "CANCELADO"))
    assert repo.obter_fornecimento(fid)["quantidade_disponivel"] == 10

    # Venda concluída não muda o saldo (a reserva já tinha descontado)
    vendido = str(uuid.uuid4())
    _entregar(bus, pedido_criado(vendido, fid, 3))
    _entregar(bus, pedido_atualizado(vendido, fid, "VENDA_CONCLUIDA"))
    assert repo.obter_fornecimento(fid)["quantidade_disponivel"] == 7
    assert repo.obter_reserva(vendido, fid)["situacao"] == "BAIXADA"

    # Estoque insuficiente
    _entregar(bus, pedido_criado(str(uuid.uuid4()), fid, 8))
    recusa = [p for p in bus.publicadas if p["topic"] == "reserva_estoque_recusada"]
    assert len(recusa) == 1 and recusa[0]["message"]["payload"]["quantidadeDisponivel"] == 7

    # Alteração: preço, reposição e encerramento
    cabecalho = auth(tenant=bdsd7.empresa)
    r = cliente.patch(f"/api/v1/fornecimentos/{fid}", json={"preco": 130.0, "repor": 5}, headers=cabecalho)
    assert r.status_code == 200 and (r.json()["preco"], r.json()["quantidade_disponivel"]) == (130.0, 12)
    r = cliente.patch(f"/api/v1/fornecimentos/{fid}", json={"encerrar": True}, headers=cabecalho)
    assert r.status_code == 200 and r.json()["quantidade_disponivel"] == 0
    # Oferta zerada some da vitrine, mas o dono ainda vê
    assert cliente.get("/api/v1/fornecimentos", headers=auth("BUYER")).json()["total"] == 0
    assert cliente.get("/api/v1/fornecimentos", headers=cabecalho).json()["total"] == 1


def test_empresa_sem_endereco_ou_nao_cadastrada(bdsd7):
    from tests.conftest import auth

    repo, _, cliente = bdsd7.cliente()
    for tenant in (bdsd7.empresa_sem_endereco, str(uuid.uuid4()), "EMP-34"):
        r = cliente.post("/api/v1/fornecimentos", headers=auth(tenant=tenant),
                         json={"produto_id": bdsd7.produto, "preco": 1.0, "quantidade_disponivel": 1})
        assert r.status_code == 422 and r.json()["codigo"] == "EMPRESA_SEM_ENDERECO"
    from app.http_comum import ErroApi
    with pytest.raises(ErroApi) as erro:
        with repo.transacao():
            repo.inserir_fornecimento({"fornecimento_id": str(uuid.uuid4()), "fornecedor_id": str(uuid.uuid4()),
                                       "produto_id": bdsd7.produto, "preco": 1, "quantidade_disponivel": 1})
    assert erro.value.codigo == "EMPRESA_NAO_CADASTRADA"
    r = cliente.post("/api/v1/fornecimentos", headers=auth(tenant=bdsd7.empresa),
                     json={"produto_id": str(uuid.uuid4()), "preco": 1.0, "quantidade_disponivel": 1})
    assert r.status_code == 422 and r.json()["codigo"] == "PRODUTO_INEXISTENTE"


def test_reservas_concorrentes_nao_deixam_saldo_negativo(bdsd7):
    from tests.conftest import pedido_criado

    repo, bus, cliente = bdsd7.cliente()
    # 5 threads, o tamanho do pool (RNF-23), disputando 3 unidades
    fid = _cadastrar(cliente, bdsd7, quantidade_disponivel=3).json()["fornecimento_id"]
    barreira = threading.Barrier(5)

    def reservar():
        barreira.wait()
        _entregar(bus, pedido_criado(str(uuid.uuid4()), fid, 1))

    threads = [threading.Thread(target=reservar) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert repo.obter_fornecimento(fid)["quantidade_disponivel"] == 0
    assert len([p for p in bus.publicadas if p["topic"] == "estoque_atualizado"]) == 3
    assert len([p for p in bus.publicadas if p["topic"] == "reserva_estoque_recusada"]) == 2
