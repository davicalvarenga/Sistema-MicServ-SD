"""O consumidor Kafka continua vivo quando o tratamento de uma mensagem falha fora da transação."""

import json
import threading

import adaptadores.kafka as kafka
from adaptadores.kafka import BarramentoKafka


class RegistroFalso:
    def __init__(self, topico, dados):
        self._topico, self._valor = topico, json.dumps(dados).encode()

    def error(self):
        return None

    def value(self):
        return self._valor

    def headers(self):
        return []

    def topic(self):
        return self._topico


def test_falha_no_handler_nao_derruba_o_consumidor(monkeypatch):
    registros = [RegistroFalso("t", {"n": 1}), RegistroFalso("t", {"n": 2})]
    confirmados = []
    parar = threading.Event()

    class ConsumidorFalso:
        def __init__(self, config):
            pass

        def subscribe(self, topicos):
            pass

        def poll(self, timeout):
            if not registros:
                parar.set()
                return None
            return registros.pop(0)

        def commit(self, message, asynchronous):
            confirmados.append(json.loads(message.value())["n"])

        def close(self):
            pass

    monkeypatch.setattr(kafka, "Consumer", ConsumidorFalso)
    bus = object.__new__(BarramentoKafka)
    bus._bootstrap, bus._grupo, bus._seguranca, bus._parar = "x:1", "g", {}, parar
    tratados = []

    def handler(mensagem):
        if mensagem["n"] == 1:
            raise RuntimeError("Kafka recusou a publicação")
        tratados.append(mensagem["n"])

    bus._handlers = {"t": [handler]}
    bus._consumir()
    assert tratados == [2]
    assert confirmados == [1, 2]
