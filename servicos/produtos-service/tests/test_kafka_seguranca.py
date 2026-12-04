from adaptadores.kafka import config_seguranca


def test_sem_protocolo_fica_em_texto_puro():
    assert config_seguranca({}) == {}
    assert config_seguranca({"KAFKA_SECURITY_PROTOCOL": "PLAINTEXT"}) == {}


def test_sasl_ssl_como_na_aws():
    env = {
        "KAFKA_SECURITY_PROTOCOL": "SASL_SSL",
        "KAFKA_SASL_MECHANISM": "SCRAM-SHA-256",
        "KAFKA_SASL_USERNAME": "admin",
        "KAFKA_SASL_PASSWORD": "segredo",
        "KAFKA_SSL_CAFILE": "/etc/portal-certs/ca.crt",
    }
    assert config_seguranca(env) == {
        "security.protocol": "SASL_SSL",
        "sasl.mechanism": "SCRAM-SHA-256",
        "sasl.username": "admin",
        "sasl.password": "segredo",
        "ssl.ca.location": "/etc/portal-certs/ca.crt",
    }


def test_ssl_sem_sasl():
    env = {"KAFKA_SECURITY_PROTOCOL": "ssl", "KAFKA_SSL_CAFILE": "/ca.crt"}
    assert config_seguranca(env) == {"security.protocol": "SSL", "ssl.ca.location": "/ca.crt"}
