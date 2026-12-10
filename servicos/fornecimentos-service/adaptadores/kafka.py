"""Porta EventBus sobre o Redpanda/Kafka, com confluent-kafka.

Produtor com acks=all e idempotência (ADR-009). Publicação síncrona: publish só
retorna depois da confirmação do broker. O consumo roda numa thread e confirma o
offset depois que o handler termina; os handlers do serviço nunca propagam exceção
e mandam para a DLT as mensagens que não conseguem processar.
"""

import json
import logging
import os
import threading

from confluent_kafka import Consumer, KafkaException, Producer

from adaptadores.telemetria import extrair_contexto_trace, iniciar_span, injetar_contexto_trace

logger = logging.getLogger(__name__)


def config_seguranca(env=os.environ) -> dict:
    # Mesmas variáveis do kit. Sem KAFKA_SECURITY_PROTOCOL fica como antes (sem TLS).
    protocolo = env.get("KAFKA_SECURITY_PROTOCOL", "").strip().upper()
    if not protocolo or protocolo == "PLAINTEXT":
        return {}
    config = {"security.protocol": protocolo}
    if "SASL" in protocolo:
        config["sasl.mechanism"] = env.get("KAFKA_SASL_MECHANISM", "SCRAM-SHA-256")
        config["sasl.username"] = env.get("KAFKA_SASL_USERNAME", "")
        config["sasl.password"] = env.get("KAFKA_SASL_PASSWORD", "")
    if "SSL" in protocolo and env.get("KAFKA_SSL_CAFILE"):
        config["ssl.ca.location"] = env["KAFKA_SSL_CAFILE"]
    return config


class BarramentoKafka:
    def __init__(self, bootstrap_servers: str, grupo_consumidor: str, timeout_publicacao: float = 10.0):
        self._bootstrap = bootstrap_servers
        self._grupo = grupo_consumidor
        self._timeout = timeout_publicacao
        self._seguranca = config_seguranca()
        # "logger": os logs da librdkafka passam pelo logging do Python (JSON, como o resto do serviço)
        self._produtor = Producer({"bootstrap.servers": bootstrap_servers, "acks": "all", "enable.idempotence": True,
                                   "logger": logger, **self._seguranca})
        self._handlers: dict[str, list] = {}
        self._parar = threading.Event()
        self._thread: threading.Thread | None = None

    def publish(self, topic: str, key: str, message: dict) -> None:
        falhas = []

        def ao_entregar(erro, _mensagem):
            if erro is not None:
                falhas.append(erro)

        rastro = injetar_contexto_trace()
        cabecalhos = [(k, v.encode("utf-8")) for k, v in rastro.items()] if rastro else None
        opcoes = {"on_delivery": ao_entregar}
        if cabecalhos:
            opcoes["headers"] = cabecalhos
        self._produtor.produce(topic, key=key.encode("utf-8"), value=json.dumps(message, ensure_ascii=False).encode("utf-8"),
                               **opcoes)
        pendentes = self._produtor.flush(self._timeout)
        if pendentes or falhas:
            raise KafkaException(f"Falha ao publicar em {topic}: {falhas or 'tempo esgotado'}")

    def subscribe(self, topic: str, handler) -> None:
        self._handlers.setdefault(topic, []).append(handler)

    def disponivel(self) -> bool:
        try:
            self._produtor.list_topics(timeout=2)
            return True
        except Exception:
            return False

    def iniciar(self) -> None:
        """Começa a consumir os tópicos inscritos, se houver algum."""
        if not self._handlers or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._consumir, name="consumidor-kafka", daemon=True)
        self._thread.start()

    def parar(self) -> None:
        self._parar.set()
        if self._thread is not None:
            self._thread.join(timeout=10)

    def _consumir(self) -> None:
        consumidor = Consumer({
            "bootstrap.servers": self._bootstrap,
            "group.id": self._grupo,
            "enable.auto.commit": False,
            "auto.offset.reset": "earliest",
            "logger": logger,
            **self._seguranca,
        })
        consumidor.subscribe(list(self._handlers))
        try:
            while not self._parar.is_set():
                registro = consumidor.poll(1.0)
                if registro is None:
                    continue
                if registro.error():
                    logger.warning("erro do consumidor kafka: %s", registro.error())
                    continue
                try:
                    mensagem = json.loads(registro.value())
                except (ValueError, TypeError):
                    # Mensagem que não é JSON: o handler recebe o texto e a envia para a DLT.
                    mensagem = registro.value().decode("utf-8", errors="replace") if registro.value() else None
                carrier: dict[str, str] = {}
                for chave_h, valor_h in registro.headers() or ():
                    if valor_h is None:
                        continue
                    texto_h = valor_h.decode("utf-8", errors="replace") if isinstance(valor_h, (bytes, bytearray)) else str(valor_h)
                    carrier[chave_h.lower()] = texto_h
                if "traceparent" not in carrier and isinstance(mensagem, dict) and isinstance(mensagem.get("traceparent"), str):
                    carrier["traceparent"] = mensagem["traceparent"]
                    if isinstance(mensagem.get("tracestate"), str):
                        carrier["tracestate"] = mensagem["tracestate"]
                contexto = extrair_contexto_trace(carrier)
                try:
                    with iniciar_span(f"kafka.consume {registro.topic()}", self._grupo, context=contexto):
                        for handler in self._handlers.get(registro.topic(), []):
                            handler(mensagem)
                except Exception:
                    # Falha fora da transação (por exemplo, o Kafka recusou a publicação depois do commit no banco).
                    # O consumidor segue vivo; o evento já está em processed_events e não seria reprocessado.
                    logger.exception("falha ao tratar mensagem de %s; o consumidor continua", registro.topic())
                consumidor.commit(message=registro, asynchronous=False)
        finally:
            consumidor.close()
