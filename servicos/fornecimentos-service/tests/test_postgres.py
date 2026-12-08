"""Testes do adaptador PostgreSQL sobre o banco do grupo de BD (rodam só com PG_ADMIN_DSN e BDSD_DIR definidos).

BDSD_DIR é uma cópia do repositório zzMaverick/BDSD. Os testes usam dois bancos:
- "baseline": só 01_estrutura.sql e 02_carga_perfis.sql, para conferir a resposta sem a migração 008;
- "bdsd": o baseline seguido de todas as migrations/*.sql, na ordem, como o pipeline do BDSD aplica no RDS.
As permissões do public seguem o kit: DML em todas as tabelas do public para svc_fornecimentos.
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

def _criar_banco(com_migracoes: bool):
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
def baseline():
    nome, dsn_admin = _criar_banco(False)
    yield Banco(dsn_admin)
    _apagar_banco(nome)


@pytest.fixture(scope="module")
def bdsd():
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


def test_banco_sem_a_migracao_008_responde_503(baseline):
    """Sem o schema fornecimentos (migração 008 do BDSD), o cadastro e o consumo respondem 503."""
    from app.http_comum import ErroApi

    repo, bus, cliente = baseline.cliente()
    assert repo.disponivel()
    r = _cadastrar(cliente, baseline)
    assert r.status_code == 503 and r.json()["codigo"] == "CADASTRO_INDISPONIVEL"
    assert bus.publicadas == []
    with pytest.raises(ErroApi) as erro:
        repo.evento_processado("evt-1")
    assert erro.value.status == 503


def test_fluxo_completo_com_o_servico(bdsd):
    from tests.conftest import auth, pedido_atualizado, pedido_criado

    repo, bus, cliente = bdsd.cliente()
    r = _cadastrar(cliente, bdsd, origem={"cidade": "Ignorada", "uf": "SP"})
    assert r.status_code == 201
    criado = r.json()
    fid = criado["fornecimento_id"]
    assert (criado["origem"], criado["unidade"], criado["quantidade_disponivel"]) == ({"cidade": "Rio Verde", "uf": "GO"}, "TON", 10)
    lido = cliente.get(f"/api/v1/fornecimentos/{fid}", headers=auth("BUYER")).json()
    nulos = ("criado_por_usuario_id", "atualizado_em")
    assert lido == {**criado, **{campo: None for campo in nulos}}
    # A oferta fica em fornecimentos.oferta; public.fornecimento é do Mercado, por negociação
    with psycopg2.connect(bdsd.dsn_admin) as conexao, conexao.cursor() as cursor:
        cursor.execute("SELECT quantidade, criado_em FROM fornecimentos.oferta WHERE id = %s", (fid,))
        assert cursor.fetchone()[0] == 10
        cursor.execute("SELECT count(*) FROM public.fornecimento")
        assert cursor.fetchone()[0] == 0
    assert cliente.get("/api/v1/fornecimentos/nao-e-uuid", headers=auth("BUYER")).status_code == 404
    lista = cliente.get(f"/api/v1/fornecimentos?produto_id={bdsd.produto}", headers=auth("BUYER")).json()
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
    cabecalho = auth(tenant=bdsd.empresa)
    r = cliente.patch(f"/api/v1/fornecimentos/{fid}", json={"preco": 130.0, "repor": 5}, headers=cabecalho)
    assert r.status_code == 200 and (r.json()["preco"], r.json()["quantidade_disponivel"]) == (130.0, 12)
    r = cliente.patch(f"/api/v1/fornecimentos/{fid}", json={"encerrar": True}, headers=cabecalho)
    assert r.status_code == 200 and r.json()["quantidade_disponivel"] == 0
    # Oferta zerada some da vitrine, mas o dono ainda vê
    assert cliente.get("/api/v1/fornecimentos", headers=auth("BUYER")).json()["total"] == 0
    assert cliente.get("/api/v1/fornecimentos", headers=cabecalho).json()["total"] == 1


def test_empresa_sem_endereco_ou_nao_cadastrada(bdsd):
    from tests.conftest import auth

    repo, _, cliente = bdsd.cliente()
    corpo = {"produto_id": bdsd.produto, "preco": 1.0, "quantidade_disponivel": 1}
    r = cliente.post("/api/v1/fornecimentos", headers=auth(tenant=bdsd.empresa_sem_endereco), json=corpo)
    assert r.status_code == 422 and r.json()["codigo"] == "EMPRESA_SEM_ENDERECO"
    # Empresa fora de public.empresa recebe EMPRESA_NAO_CADASTRADA, com ou sem origem no corpo
    for tenant in (str(uuid.uuid4()), "EMP-34"):
        for extra in ({}, {"origem": {"cidade": "Jataí", "uf": "GO"}}):
            r = cliente.post("/api/v1/fornecimentos", headers=auth(tenant=tenant), json={**corpo, **extra})
            assert r.status_code == 422 and r.json()["codigo"] == "EMPRESA_NAO_CADASTRADA"
    from app.http_comum import ErroApi
    with pytest.raises(ErroApi) as erro:
        with repo.transacao():
            repo.inserir_fornecimento({"fornecimento_id": str(uuid.uuid4()), "fornecedor_id": str(uuid.uuid4()),
                                       "produto_id": bdsd.produto, "preco": 1, "quantidade_disponivel": 1})
    assert erro.value.codigo == "EMPRESA_NAO_CADASTRADA"
    r = cliente.post("/api/v1/fornecimentos", headers=auth(tenant=bdsd.empresa),
                     json={"produto_id": str(uuid.uuid4()), "preco": 1.0, "quantidade_disponivel": 1})
    assert r.status_code == 422 and r.json()["codigo"] == "PRODUTO_INEXISTENTE"


def test_dois_enderecos_principais_vale_o_que_tem_cidade_e_uf(bdsd):
    from tests.conftest import auth

    empresa = str(uuid.uuid4())
    with psycopg2.connect(bdsd.dsn_admin) as conexao, conexao.cursor() as cursor:
        cursor.execute("INSERT INTO public.empresa (id, razao_social, cnpj, email, senha_hash) "
                       "VALUES (%s, 'Empresa 33', '33333333000103', '33@teste.com', 'x')", (empresa,))
        # o de menor id só tem coordenadas, como uma carga feita a partir do tenant
        cursor.execute("INSERT INTO public.endereco (id, empresa_id, latitude, longitude, principal) "
                       "VALUES ('00000000-0000-0000-0000-000000000001', %s, -17.79, -50.92, TRUE)", (empresa,))
        cursor.execute("INSERT INTO public.endereco (id, empresa_id, cidade, estado, principal) "
                       "VALUES ('ffffffff-ffff-ffff-ffff-ffffffffffff', %s, 'Jataí', 'GO', TRUE)", (empresa,))
    repo, _, cliente = bdsd.cliente()
    assert repo.origem_da_empresa(empresa) == {"cidade": "Jataí", "uf": "GO"}
    r = cliente.post("/api/v1/fornecimentos", headers=auth(tenant=empresa),
                     json={"produto_id": bdsd.produto, "preco": 1.0, "quantidade_disponivel": 1})
    assert r.status_code == 201
    assert repo.obter_fornecimento(r.json()["fornecimento_id"])["origem"] == {"cidade": "Jataí", "uf": "GO"}


def _nova_empresa(banco, cnpj, endereco_so_com_coordenadas=False):
    empresa = str(uuid.uuid4())
    with psycopg2.connect(banco.dsn_admin) as conexao, conexao.cursor() as cursor:
        cursor.execute("INSERT INTO public.empresa (id, razao_social, cnpj, email, senha_hash) VALUES (%s, %s, %s, %s, 'x')",
                       (empresa, f"Empresa {cnpj}", cnpj, f"{cnpj}@teste.com"))
        if endereco_so_com_coordenadas:
            cursor.execute("INSERT INTO public.endereco (empresa_id, latitude, longitude, principal) "
                           "VALUES (%s, -17.79, -50.92, TRUE)", (empresa,))
    return empresa


def _enderecos(banco, empresa):
    with psycopg2.connect(banco.dsn_admin) as conexao, conexao.cursor() as cursor:
        cursor.execute("SELECT tipo, cidade, estado, latitude IS NOT NULL, principal FROM public.endereco "
                       "WHERE empresa_id = %s ORDER BY id", (empresa,))
        return cursor.fetchall()


def test_origem_informada_vira_o_endereco_da_empresa(bdsd):
    from tests.conftest import auth

    _, _, cliente = bdsd.cliente()
    corpo = {"produto_id": bdsd.produto, "preco": 1.0, "quantidade_disponivel": 1}
    sem_endereco = _nova_empresa(bdsd, "44444444000104")
    so_coordenadas = _nova_empresa(bdsd, "55555555000105", endereco_so_com_coordenadas=True)
    for empresa in (sem_endereco, so_coordenadas):
        r = cliente.post("/api/v1/fornecimentos", headers=auth(tenant=empresa), json=corpo)
        assert r.status_code == 422 and r.json()["codigo"] == "EMPRESA_SEM_ENDERECO"
        r = cliente.post("/api/v1/fornecimentos", headers=auth(tenant=empresa), json={**corpo, "origem": {"cidade": "Jataí", "uf": "GO"}})
        assert r.status_code == 201 and r.json()["origem"] == {"cidade": "Jataí", "uf": "GO"}
        r = cliente.post("/api/v1/fornecimentos", headers=auth(tenant=empresa), json=corpo)
        assert r.status_code == 201 and r.json()["origem"] == {"cidade": "Jataí", "uf": "GO"}
    # sem endereço: cria um principal; só com coordenadas: completa o mesmo, sem perder as coordenadas
    assert _enderecos(bdsd, sem_endereco) == [("ORIGEM", "Jataí", "GO", False, True)]
    assert _enderecos(bdsd, so_coordenadas) == [(None, "Jataí", "GO", True, True)]


def test_origem_informada_para_empresa_nao_cadastrada(bdsd):
    from tests.conftest import auth

    _, _, cliente = bdsd.cliente()
    empresa = str(uuid.uuid4())
    r = cliente.post("/api/v1/fornecimentos", headers=auth(tenant=empresa),
                     json={"produto_id": bdsd.produto, "preco": 1.0, "quantidade_disponivel": 1,
                           "origem": {"cidade": "Jataí", "uf": "GO"}})
    assert r.status_code == 422 and r.json()["codigo"] == "EMPRESA_NAO_CADASTRADA"
    assert _enderecos(bdsd, empresa) == []


def test_oferta_que_falha_nao_deixa_endereco(bdsd):
    from tests.conftest import auth

    _, _, cliente = bdsd.cliente()
    empresa = _nova_empresa(bdsd, "66666666000106")
    r = cliente.post("/api/v1/fornecimentos", headers=auth(tenant=empresa),
                     json={"produto_id": str(uuid.uuid4()), "preco": 1.0, "quantidade_disponivel": 1,
                           "origem": {"cidade": "Jataí", "uf": "GO"}})
    assert r.status_code == 422 and r.json()["codigo"] == "PRODUTO_INEXISTENTE"
    assert _enderecos(bdsd, empresa) == []


def test_cadastros_simultaneos_criam_um_endereco_so(bdsd):
    from tests.conftest import auth

    empresa = _nova_empresa(bdsd, "77777777000107")
    corpo = {"produto_id": bdsd.produto, "preco": 1.0, "quantidade_disponivel": 1, "origem": {"cidade": "Jataí", "uf": "GO"}}
    _, _, cliente = bdsd.cliente()
    respostas = []
    threads = [threading.Thread(target=lambda: respostas.append(
        cliente.post("/api/v1/fornecimentos", headers=auth(tenant=empresa), json=corpo).status_code)) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert respostas == [201] * 4
    assert _enderecos(bdsd, empresa) == [("ORIGEM", "Jataí", "GO", False, True)]


def test_reservas_concorrentes_nao_deixam_saldo_negativo(bdsd):
    from tests.conftest import pedido_criado

    repo, bus, cliente = bdsd.cliente()
    # 5 threads, o tamanho do pool (RNF-23), disputando 3 unidades
    fid = _cadastrar(cliente, bdsd, quantidade_disponivel=3).json()["fornecimento_id"]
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


def test_consumo_empresa_cadastrada_habilita_oferta(bdsd):
    from tests.conftest import auth, evento

    _, bus, cliente = bdsd.cliente()
    empresa = str(uuid.uuid4())
    corpo = {"produto_id": bdsd.produto, "preco": 10.0, "quantidade_disponivel": 5, "origem": {"cidade": "Goiânia", "uf": "GO"}}
    r = cliente.post("/api/v1/fornecimentos", headers=auth(tenant=empresa), json=corpo)
    assert r.status_code == 422 and r.json()["codigo"] == "EMPRESA_NAO_CADASTRADA"

    msg = evento(
        "empresa_cadastrada",
        {
            "tenantId": empresa,
            "groupId": str(uuid.uuid4()),
            "cnpj": "59082491000100",
            "legalName": "Matriz B2B Integracao",
            "branchType": "HQ",
            "geoLat": -15.79,
            "geoLng": -47.88,
            "status": "ACTIVE",
            "scopes": ["BUYER", "SUPPLIER", "TENANT_ADMIN"],
            "createdAt": "2026-12-07T23:48:23.0210000+00:00",
        },
        event_id=str(uuid.uuid4()),
        aggregate=empresa,
        timestamp="2026-12-07T23:48:23.0210000+00:00",
    )
    _entregar(bus, msg)
    _entregar(bus, msg)  # idempotência pelo mesmo eventId
    _entregar(bus, {**msg, "eventId": str(uuid.uuid4())})  # idempotência por ON CONFLICT DO NOTHING

    r = cliente.post("/api/v1/fornecimentos", headers=auth(tenant=empresa), json=corpo)
    assert r.status_code == 201 and r.json()["fornecedor_id"] == empresa

    with psycopg2.connect(bdsd.dsn_admin) as conexao, conexao.cursor() as cursor:
        cursor.execute("SELECT razao_social, cnpj, status FROM public.empresa WHERE id = %s", (empresa,))
        assert cursor.fetchone() == ("Matriz B2B Integracao", "59082491000100", "ATIVA")
        cursor.execute(
            "SELECT p.nome FROM public.empresa_perfil ep JOIN public.perfil p ON p.id = ep.perfil_id "
            "WHERE ep.empresa_id = %s ORDER BY p.nome",
            (empresa,),
        )
        assert [linha[0] for linha in cursor.fetchall()] == ["COMPRADOR", "FORNECEDOR"]

    invalida = evento("empresa_cadastrada", {"tenantId": str(uuid.uuid4()), "legalName": "X", "cnpj": "123"}, event_id=str(uuid.uuid4()))
    _entregar(bus, invalida)
    assert any(p["topic"] == "fornecimentos.dlt" and p["message"]["payload"]["originalEvent"]["eventId"] == invalida["eventId"] for p in bus.publicadas)
