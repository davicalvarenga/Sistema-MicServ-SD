"""Testes de observabilidade (GUIA-OBSERVABILIDADE-GRUPOS.md: RNF-27, RNF-31, RNF-32)."""

import json
import logging
import os

from fastapi.testclient import TestClient

from adaptadores.kafka import BarramentoKafka
from adaptadores.telemetria import configurar_otel, extrair_contexto_trace, iniciar_span, injetar_contexto_trace
from app.main import NOME_SERVICO, create_app
from tests.conftest import FakeBus, FakeChaves, FakeClock, auth, token


def test_log_json_stdout_com_correlation_id_e_sem_token(amb, caplog):
    segredo = token()
    with caplog.at_level(logging.INFO, logger=NOME_SERVICO):
        r = amb.cliente.get("/health/ready", headers={"X-Correlation-Id": "teste-obs-123"})
        assert r.status_code == 200 and r.headers["X-Correlation-Id"] == "teste-obs-123"
        amb.cliente.get("/api/v1/produtos", headers={"Authorization": "Bearer " + segredo, "X-Correlation-Id": "corr-auth"})

    logger = logging.getLogger(NOME_SERVICO)
    formatador = logger.handlers[0].formatter
    linhas = [json.loads(formatador.format(reg)) for reg in caplog.records if reg.name == NOME_SERVICO]
    assert any(l.get("correlationId") == "teste-obs-123" and l.get("service") == NOME_SERVICO and l.get("level") == "INFO" for l in linhas)
    assert any(l.get("correlationId") == "corr-auth" for l in linhas)
    assert all(segredo not in json.dumps(l) for l in linhas)


def test_metrics_formato_prometheus_e_cardinalidade(amb):
    amb.cliente.get("/api/v1/produtos/ID-QUALQUER-123", headers=auth("BUYER"))
    amb.cliente.get("/api/v1/produtos/ID-QUALQUER-456", headers=auth("BUYER"))
    r = amb.cliente.get("/metrics")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain; version=0.0.4")
    texto = r.text
    assert "# TYPE http_requests_total counter" in texto
    assert "# TYPE http_request_duration_seconds histogram" in texto
    assert 'http_requests_total{service="produtos-service",method="GET",path="/api/v1/produtos/{produto_id}",status_code="404"} 2' in texto
    assert 'http_request_duration_seconds_bucket{service="produtos-service",method="GET",path="/api/v1/produtos/{produto_id}",le="+Inf"} 2' in texto
    assert 'http_request_duration_seconds_count{service="produtos-service",method="GET",path="/api/v1/produtos/{produto_id}"} 2' in texto
    assert "ID-QUALQUER-123" not in texto and "ID-QUALQUER-456" not in texto


def test_otel_degradacao_graciosa_e_propagacao_kafka(monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    app = create_app(FakeBus(), FakeClock(), type("Repo", (), {"disponivel": lambda self: True})(), FakeChaves())
    assert configurar_otel(app, NOME_SERVICO) is True
    cliente = TestClient(app)
    assert cliente.get("/health/ready").status_code == 200

    # Produtor Kafka envia traceparent no header e mantém JSON do envelope limpo
    produzidos = []

    class ProdutorFalso:
        def produce(self, topic, key, value, on_delivery=None, headers=None):
            produzidos.append((topic, key, value, headers))
            if on_delivery:
                on_delivery(None, None)

        def flush(self, timeout):
            return 0

    bus = object.__new__(BarramentoKafka)
    bus._produtor = ProdutorFalso()
    bus._timeout = 5.0
    bus._grupo = NOME_SERVICO
    bus._handlers = {}

    envelope_original = {"eventId": "evt-1", "eventType": "produto_cadastrado", "payload": {}}
    with iniciar_span("teste.http", NOME_SERVICO):
        rastro = injetar_contexto_trace()
        assert "traceparent" in rastro
        bus.publish("produto_cadastrado", "PROD-1", envelope_original)

    assert len(produzidos) == 1
    topico, chave, valor_bytes, headers = produzidos[0]
    assert topico == "produto_cadastrado" and chave == b"PROD-1"
    assert json.loads(valor_bytes.decode("utf-8")) == envelope_original
    headers_dict = {k: v.decode("utf-8") for k, v in (headers or [])}
    assert headers_dict["traceparent"].startswith("00-")
    # Extração a partir do header W3C devolve contexto válido
    ctx = extrair_contexto_trace(headers_dict)
    assert ctx is not None
    # Fallback a partir de envelope com traceparent também funciona
    assert extrair_contexto_trace({"traceparent": headers_dict["traceparent"]}) is not None
    assert os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT") is None
