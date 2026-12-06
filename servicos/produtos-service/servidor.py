"""Ponto de entrada de produção do produtos-service: monta os adaptadores e sobe o uvicorn."""

import logging
import os

import uvicorn

from adaptadores.chaves_jwks import ChavesJwks, fontes_jwks
from adaptadores.kafka import BarramentoKafka
from adaptadores.postgres import RepositorioProdutosPostgres
from adaptadores.relogio import RelogioSistema
from adaptadores.telemetria import configurar_otel
from app.http_comum import AUDIENCIA_PADRAO, EMISSOR_PADRAO
from app.main import CATEGORIAS, NOME_SERVICO, create_app


def dsn() -> str:
    return (f"host={os.environ.get('DB_HOST', 'pg-primary')} port={os.environ.get('DB_PORT', '5432')} "
            f"dbname={os.environ.get('DB_NAME', 'portal_b2b')} user={os.environ.get('DB_USER', 'svc_produtos')} "
            f"password={os.environ['DB_PASSWORD']} connect_timeout=3")


def main() -> None:
    kafka = BarramentoKafka(os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "rp-0:9092"), NOME_SERVICO)
    repositorio = RepositorioProdutosPostgres(dsn(), int(os.environ.get("DB_POOL_MAX", "5")), CATEGORIAS)
    # O banco do grupo de BD não tem tabela de outbox: os eventos vão direto ao Kafka depois do commit
    app = create_app(
        kafka,
        RelogioSistema(),
        repositorio,
        ChavesJwks(fontes_jwks(os.environ), user_agent=f"portal-b2b-{NOME_SERVICO}"),
        emissor=os.environ.get("JWT_ISSUER", EMISSOR_PADRAO),
        audiencia=os.environ.get("JWT_AUDIENCE", AUDIENCIA_PADRAO),
    )
    # Os adaptadores (Kafka e telemetria) usam o mesmo formato JSON de log do serviço
    logs_adaptadores = logging.getLogger("adaptadores")
    logs_adaptadores.handlers = list(logging.getLogger(NOME_SERVICO).handlers)
    logs_adaptadores.setLevel(logging.INFO)
    logs_adaptadores.propagate = False
    configurar_otel(app, NOME_SERVICO)
    kafka.iniciar()
    try:
        uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8102")), log_level="info", access_log=False)
    finally:
        kafka.parar()


if __name__ == "__main__":
    main()
