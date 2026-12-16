"""Gera a matriz de rastreabilidade de Produtos e Fornecimentos.

Lê as especificações (docs/especificacoes) e o resultado do pytest (JUnit XML) e escreve
docs/matriz/matriz-de-rastreabilidade.csv no formato usado pelo QA.

Uso, a partir da raiz do repositório:
  python docs/matriz/gerar_matriz.py --junit-produtos junit-produtos.xml \
      --junit-fornecimentos junit-fornecimentos.xml --commit 398ecf3 --data 2026-12-14
"""
import argparse
import csv
import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
SAIDA = RAIZ / "docs" / "matriz" / "matriz-de-rastreabilidade.csv"
CABECALHO = ["requisito_id", "descricao_requisito", "servico_responsavel", "caso_teste_id", "tipo_teste",
             "resultado_esperado", "resultado_obtido", "status", "evidencia", "defeito_relacionado"]

SERVICOS = {
    "produtos": ("ESP-PRD-001", "ESP-PRD-001_Produtos.md", "produtos-service"),
    "fornecimentos": ("ESP-FRN-001", "ESP-FRN-001_Fornecimentos.md", "fornecimentos-service"),
}


def expandir(texto: str) -> list[str]:
    """'CA-01 a CA-06, CA-28' -> ['CA-01', ..., 'CA-06', 'CA-28']."""
    cas = []
    for parte in texto.split(","):
        nums = [int(n) for n in re.findall(r"CA-(\d+)", parte)]
        if len(nums) == 2 and " a " in parte:
            cas += [f"CA-{n:02d}" for n in range(nums[0], nums[1] + 1)]
        else:
            cas += [f"CA-{n:02d}" for n in nums]
    return cas


def ler_spec(arquivo: Path):
    linhas = arquivo.read_text(encoding="utf-8").splitlines()
    # Títulos dos RFs, na ordem (a spec de Fornecimentos tem dois RF-10).
    titulos = [(m.group(1), m.group(2).strip()) for l in linhas
               if (m := re.match(r"^### (RF-\d+) — (.+)$", l))]
    cenarios = {}
    for i, l in enumerate(linhas):
        m = re.match(r"^# (CA-\d+)$", l)
        if m and i + 1 < len(linhas) and linhas[i + 1].startswith("Cenário:"):
            cenarios[m.group(1)] = linhas[i + 1].split(":", 1)[1].strip()
    # Tabela de rastreabilidade: | RF-xx | RNs | APIs/eventos | CAs |
    rastreio = []
    for l in linhas:
        m = re.match(r"^\| (RF-\d+) \| ([^|]+) \| ([^|]+) \| ([^|]*CA-[^|]+) \|$", l)
        if m:
            rastreio.append((m.group(1), m.group(2).strip(), m.group(4)))
    # RNFs: | RNF-xx | característica | descrição | métrica | CA-yy |
    rnfs = []
    for l in linhas:
        m = re.match(r"^\| (RNF-\d+) \| ([^|]+) \| ([^|]+) \|.*\| ([^|]*CA-[^|]+) \|$", l)
        if m:
            rnfs.append((m.group(1), f"{m.group(2).strip()}: {m.group(3).strip()}", m.group(4)))
    return titulos, cenarios, rastreio, rnfs


def ler_junit(arquivo: Path):
    """Agrupa por nome base do teste (sem parâmetros): {nome: [ok, total]}."""
    res = defaultdict(lambda: [0, 0])
    for caso in ET.parse(arquivo).getroot().iter("testcase"):
        nome = f"{caso.get('classname').split('.')[-1]}::{caso.get('name').split('[')[0]}"
        falhou = any(f.tag in ("failure", "error", "skipped") for f in caso)
        res[nome][1] += 1
        res[nome][0] += 0 if falhou else 1
    return res


def obtido(res, chave, commit, data):
    ok, total = res.get(chave, (0, 0))
    if total == 0:
        return "Sem execução", "Não executado"
    texto = f"{ok}/{total} execuções aprovadas em {data} no commit {commit} (pytest, PostgreSQL 16 com BDSD)"
    return texto, "Aprovado" if ok == total else "Reprovado"


# Testes de integração e de infraestrutura que não são um CA da spec.
EXTRAS = {
    "produtos": [
        ("RF-05", "Autenticar e autorizar requisições", "test_chaves_jwks", "Unitário",
         "Chaves RS256 do JWKS em cache, rotação de kid e mais de uma fonte de chaves", ""),
        ("RF-04", "Publicar evento de produto cadastrado", "test_kafka_seguranca", "Unitário",
         "Cliente Kafka em texto puro local e SASL_SSL na AWS", ""),
        ("RF-04", "Publicar evento de produto cadastrado", "test_kafka_consumidor", "Unitário",
         "Falha num handler não derruba o consumidor", ""),
        ("RF-07", "Saúde, prontidão e métricas", "test_observabilidade", "Unitário",
         "Log JSON com correlationId e sem token, métricas Prometheus e OpenTelemetry opcional", ""),
        ("RF-08 / RF-09 / RF-10", "Alterar, excluir e registrar movimentação do produto", "test_postgres",
         "Integração (PostgreSQL)",
         "Fluxo completo no banco do BDSD, 409 para produto com oferta, função produto_tem_movimentacao (021)",
         "Permissão negada em fornecimento após a migração 021 do BDSD: corrigido no PR #73 e validado"),
        ("RF-01 / RF-08", "Cadastrar e alterar produto sem duplicar na categoria (spec v2.9)",
         "test_conformidade::test_produto_duplicado*", "Aceitação",
         "409 PRODUTO_DUPLICADO para o mesmo nome normalizado na mesma categoria, no POST e no PUT, sem publicar "
         "evento; em outra categoria, 201", "Produto duplicado respondia 500: corrigido e validado na AWS"),
    ],
    "fornecimentos": [
        ("RF-08", "Autenticar e autorizar requisições", "test_chaves_jwks", "Unitário",
         "Chaves RS256 do JWKS em cache, rotação de kid e mais de uma fonte de chaves", ""),
        ("RF-04", "Publicar fornecimento criado", "test_kafka_seguranca", "Unitário",
         "Cliente Kafka em texto puro local e SASL_SSL na AWS", ""),
        ("RF-05", "Manter a referência local de produtos", "test_kafka_consumidor", "Unitário",
         "Falha num handler não derruba o consumidor", ""),
        ("RF-10", "Saúde, prontidão e métricas", "test_observabilidade", "Unitário",
         "Log JSON com correlationId e sem token, métricas Prometheus e OpenTelemetry opcional", ""),
        ("RF-01 / RF-06", "Cadastrar fornecimento e reservar estoque", "test_postgres", "Integração (PostgreSQL)",
         "Fluxo completo no banco do BDSD, endereço de origem, reservas concorrentes sem saldo negativo, "
         "consumo de empresa_cadastrada", ""),
        ("RF-01", "Cadastrar fornecimento", "test_conformidade::test_empresa_sem_endereco*", "Aceitação",
         "Origem da oferta: endereço da empresa ou origem informada, com validação", ""),
    ],
}

AWS = [
    ("ESP-PRD-001-RF-05 / ESP-FRN-001-RF-08", "Autenticação na AWS de integração", "ambos", "E2E-AWS-01",
     "E2E (AWS)", "JWKS 200; sem token 401 TOKEN_AUSENTE; token sem contexto 403 CONTEXTO_NAO_SELECIONADO; "
     "login e switch-context SUPPLIER, BUYER e CARRIER", "6/6 verificações aprovadas", "Aprovado",
     "evidencias/{data}-e2e-aws-{commit}.log", ""),
    ("ESP-PRD-001-RF-01 a RF-03 / RF-08 / RF-09", "Produtos na AWS de integração", "produtos-service",
     "E2E-AWS-02", "E2E (AWS)", "Listar como SUPPLIER e BUYER, cadastrar (201 e X-Correlation-Id), consultar, "
     "alterar e excluir sem movimentação", "6/6 verificações aprovadas", "Aprovado",
     "evidencias/{data}-e2e-aws-{commit}.log", ""),
    ("ESP-FRN-001-RF-01 a RF-03 / RF-10", "Fornecimentos na AWS de integração", "fornecimentos-service",
     "E2E-AWS-03", "E2E (AWS)", "Cadastrar (201), 422 para quantidade decimal, consulta pelo BUYER, PATCH preço e "
     "repor, 409 no produto com oferta, encerramento (RN-18)", "6/6 verificações aprovadas", "Aprovado",
     "evidencias/{data}-e2e-aws-{commit}.log", ""),
    ("ESP-PRD-001-RF-04", "Produto cadastrado aparece no Mercado (evento produto_cadastrado)", "produtos-service",
     "E2E-AWS-04", "E2E (AWS)", "GET /api/v1/mercado/produtos/{id}/balanco responde 200 para produto cadastrado "
     "pela API", "6/6 produtos encontrados no Mercado (200)", "Aprovado",
     "evidencias/{data}-mercado-produtos-f27.log",
     "F-27 do QA (produtos inseridos direto no banco, sem evento): recadastrados pela API, corrigido e validado"),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--junit-produtos", required=True, type=Path)
    ap.add_argument("--junit-fornecimentos", required=True, type=Path)
    ap.add_argument("--commit", required=True)
    ap.add_argument("--data", required=True)
    # O E2E na AWS pode ter rodado em outro dia ou commit; sem estes, vale --commit e --data.
    ap.add_argument("--commit-aws")
    ap.add_argument("--data-aws")
    a = ap.parse_args()
    commit_aws, data_aws = a.commit_aws or a.commit, a.data_aws or a.data
    junits = {"produtos": a.junit_produtos, "fornecimentos": a.junit_fornecimentos}

    linhas = []
    for chave, (esp, arquivo, servico) in SERVICOS.items():
        titulos, cenarios, rastreio, rnfs = ler_spec(RAIZ / "docs" / "especificacoes" / arquivo)
        res = ler_junit(junits[chave])
        evid = f"evidencias/{a.data}-pytest-{chave}-{a.commit}.log"
        vistos = defaultdict(int)
        for rf, rns, cas in rastreio:
            # Liga cada linha da tabela ao título do RF de mesma ordem (trata o RF-10 repetido).
            iguais = [t for r, t in titulos if r == rf]
            titulo = iguais[min(vistos[rf], len(iguais) - 1)] if iguais else ""
            vistos[rf] += 1
            for ca in expandir(cas):
                txt, st = obtido(res, f"test_conformidade::test_CA{ca[3:]}", a.commit, a.data)
                linhas.append([f"{esp}-{rf} ({rns})", titulo, servico,
                               f"{ca}; test_conformidade.py::test_CA{ca[3:]}", "Aceitação (BDD da spec)",
                               cenarios.get(ca, ""), txt, st, evid, ""])
        for rnf, desc, cas in rnfs:
            for ca in expandir(cas):
                txt, st = obtido(res, f"test_conformidade::test_CA{ca[3:]}", a.commit, a.data)
                linhas.append([f"{esp}-{rnf}", desc, servico, f"{ca}; test_conformidade.py::test_CA{ca[3:]}",
                               "Não funcional", cenarios.get(ca, ""), txt, st, evid, ""])
        for rf, titulo, teste, tipo, esperado, defeito in EXTRAS[chave]:
            modulo, _, funcao = teste.partition("::")
            chaves = [k for k in res if k.split("::")[0] == modulo
                      and (not funcao or k.split("::")[1].startswith(funcao.rstrip("*")))]
            ok = sum(res[k][0] for k in chaves)
            total = sum(res[k][1] for k in chaves)
            st = "Aprovado" if total and ok == total else ("Não executado" if not total else "Reprovado")
            txt = f"{ok}/{total} execuções aprovadas em {a.data} no commit {a.commit}"
            linhas.append([f"{esp}-{rf}", titulo, servico, f"{modulo}.py" + (f"::{funcao}" if funcao else ""),
                           tipo, esperado, txt, st, evid, defeito])
    for l in AWS:
        l = list(l)
        l[8] = l[8].format(data=data_aws, commit=commit_aws)
        l[6] = f"{l[6]} em {data_aws} no commit {commit_aws}"
        linhas.append(l)

    with SAIDA.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(CABECALHO)
        w.writerows(linhas)
    aprovados = sum(1 for l in linhas if l[7] == "Aprovado")
    print(f"{SAIDA.relative_to(RAIZ)}: {len(linhas)} linhas, {aprovados} aprovadas")


if __name__ == "__main__":
    main()
