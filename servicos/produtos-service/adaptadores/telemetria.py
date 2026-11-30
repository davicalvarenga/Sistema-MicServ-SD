"""Observabilidade com OpenTelemetry (OTLP -> AWS X-Ray) e propagação W3C Trace Context (RNF-32).

Fica na camada de adaptadores para manter `app/` livre de dependências externas (CA-26 / CA-45).
Se `OTEL_EXPORTER_OTLP_ENDPOINT` não estiver definido, o serviço sobe normalmente com degradação
graciosa em desenvolvimento local, mas continua gerando e propagando `traceparent` quando há span ativo.

Este arquivo é idêntico em produtos-service e fornecimentos-service.
"""

from contextlib import nullcontext
import logging
import os
from typing import Any

logger = logging.getLogger(__name__)

_otel_inicializado = False


def configurar_otel(app, nome_servico: str) -> bool:
    """Inicializa TracerProvider com AwsXRayIdGenerator e instrumenta o FastAPI."""
    global _otel_inicializado
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.instrumentation.requests import RequestsInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        if not _otel_inicializado:
            servico = os.getenv("OTEL_SERVICE_NAME", nome_servico).strip() or nome_servico
            ambiente = os.getenv("ENVIRONMENT", "local").strip() or "local"
            resource = Resource.create({"service.name": servico, "deployment.environment": ambiente})

            id_generator = None
            try:
                from opentelemetry.sdk.extension.aws.trace import AwsXRayIdGenerator

                id_generator = AwsXRayIdGenerator()
            except ImportError:
                pass

            provider = (
                TracerProvider(resource=resource, id_generator=id_generator)
                if id_generator is not None
                else TracerProvider(resource=resource)
            )

            endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
            if endpoint:
                traces_url = endpoint if endpoint.endswith("/v1/traces") else f"{endpoint.rstrip('/')}/v1/traces"
                provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=traces_url)))
                logger.info("OpenTelemetry OTLP habilitado para %s -> %s", servico, traces_url)
            else:
                logger.info("OpenTelemetry iniciado sem OTEL_EXPORTER_OTLP_ENDPOINT (modo local)")

            trace.set_tracer_provider(provider)
            RequestsInstrumentor().instrument()
            _otel_inicializado = True

        FastAPIInstrumentor.instrument_app(app, excluded_urls="/health,/health/live,/health/ready,/metrics")
        return True
    except Exception as erro:
        logger.warning("OpenTelemetry nao inicializado (%s); seguindo sem tracing OTLP", erro)
        return False


def injetar_contexto_trace() -> dict[str, str]:
    """Extrai o contexto ativo (traceparent/tracestate) para propagação em headers Kafka/outbox."""
    carrier: dict[str, str] = {}
    try:
        from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

        TraceContextTextMapPropagator().inject(carrier)
    except Exception:
        return {}
    return carrier


def extrair_contexto_trace(carrier: dict[str, Any] | None):
    """Reconstrói o contexto W3C Trace Context a partir de headers Kafka ou envelope."""
    if not carrier:
        return None
    normalizado = {
        k.lower(): (v.decode("utf-8", errors="replace") if isinstance(v, (bytes, bytearray)) else str(v))
        for k, v in carrier.items()
        if isinstance(k, str) and v is not None
    }
    if "traceparent" not in normalizado:
        return None
    try:
        from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

        return TraceContextTextMapPropagator().extract(carrier=normalizado)
    except Exception:
        return None


def iniciar_span(nome: str, nome_tracer: str = "adaptadores", context=None):
    """Retorna um context manager de span OpenTelemetry, ou nullcontext se OTel não estiver disponível."""
    try:
        from opentelemetry import trace

        return trace.get_tracer(nome_tracer).start_as_current_span(nome, context=context)
    except Exception:
        return nullcontext()
