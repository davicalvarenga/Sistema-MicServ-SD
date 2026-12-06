"""Porta ChavesPublicas: chaves RSA do serviço de Autenticação, lidas do JWKS com cache.

O endpoint é o /.well-known/jwks.json do serviço de Autenticação (issue #2). Pode haver mais de
um endereço (fontes), tentados em ordem até um deles conhecer o `kid` do token: na AWS a chave
pode estar no serviço de Autenticação do kit ou no servidor do próprio grupo de Autenticação.
As chaves ficam em cache por 1 hora, então não há requisição por token.

- `kid` desconhecido: busca o JWKS de novo (a Autenticação pode ter trocado a chave), mas
  no máximo uma vez a cada `intervalo_minimo_segundos` por fonte. Tokens com `kid` inventado
  não conseguem fazer o serviço chamar a Autenticação a cada requisição. Se a chave continuar
  desconhecida, devolve None (o serviço responde 401).
- Fonte fora do ar: passa para a próxima e só tenta aquela de novo depois de
  `intervalo_falha_segundos`. Se nenhuma fonte responder, lança a exceção (o serviço responde
  503, e não 401).

Este arquivo é idêntico em produtos-service e fornecimentos-service.
"""

import logging
import threading
import time

import jwt

logger = logging.getLogger(__name__)


# Ordem padrão: o serviço de Autenticação indicado pelo kit, o gateway e o servidor do grupo de Autenticação
JWKS_GATEWAY = "http://gateway:8080/.well-known/jwks.json"
JWKS_SERVIDOR_AUTENTICACAO = "https://identity.matheus-alves.dev/.well-known/jwks.json"


def fontes_jwks(env) -> list[str]:
    """AUTH_JWKS_URL (uma ou mais, separadas por vírgula) substitui a lista padrão.

    Sem ela, usa o JWT_JWKS_URL ou o JWKS_URL que o docker-compose.aws.yml do kit injeta,
    depois o gateway e o servidor do grupo de Autenticação.
    """
    if env.get("AUTH_JWKS_URL", "").strip():
        candidatas = env["AUTH_JWKS_URL"].split(",")
    else:
        candidatas = [env.get("JWT_JWKS_URL", ""), env.get("JWKS_URL", ""), JWKS_GATEWAY, JWKS_SERVIDOR_AUTENTICACAO]
    fontes = []
    for url in (c.strip() for c in candidatas):
        if url and url not in fontes:
            fontes.append(url)
    return fontes


class _Fonte:
    def __init__(self, url: str, validade_cache_segundos: int, timeout: float, user_agent: str):
        self.url = url
        # O servidor do grupo de Autenticação recusa (403) o User-Agent padrão do Python; o serviço se identifica
        self.cliente = jwt.PyJWKClient(url, cache_keys=True, max_cached_keys=16, lifespan=validade_cache_segundos,
                                       timeout=timeout, headers={"User-Agent": user_agent})
        self.ultima_atualizacao: float | None = None
        self.falhou_em: float | None = None


class ChavesJwks:
    def __init__(self, url, validade_cache_segundos: int = 3600, intervalo_minimo_segundos: float = 5.0,
                 relogio=time.monotonic, intervalo_falha_segundos: float = 30.0, timeout_segundos: float = 5.0,
                 user_agent: str = "portal-b2b-servico"):
        urls = [u.strip() for u in url.split(",")] if isinstance(url, str) else list(url)
        urls = [u for u in urls if u]
        if not urls:
            raise ValueError("Informe ao menos um endereço de JWKS.")
        self._fontes = [_Fonte(u, validade_cache_segundos, timeout_segundos, user_agent) for u in urls]
        self._intervalo = intervalo_minimo_segundos
        self._intervalo_falha = intervalo_falha_segundos
        self._relogio = relogio
        self._trava = threading.Lock()

    def obter(self, kid: str):
        ultimo_erro = None
        alguma_respondeu = False
        for fonte in self._fontes:
            with self._trava:
                agora = self._relogio()
                if fonte.falhou_em is not None and agora - fonte.falhou_em < self._intervalo_falha:
                    continue
            try:
                chave = self._obter_da_fonte(fonte, kid)
                with self._trava:
                    fonte.falhou_em = None
                alguma_respondeu = True
                if chave is not None:
                    return chave
            except jwt.PyJWKClientConnectionError as erro:
                logger.warning("servico de chaves (JWKS) indisponivel: %s", fonte.url)
                with self._trava:
                    fonte.falhou_em = self._relogio()
                ultimo_erro = erro
        if not alguma_respondeu:
            raise ultimo_erro or jwt.PyJWKClientConnectionError("Nenhuma fonte de JWKS disponível.")
        return None

    def _obter_da_fonte(self, fonte: _Fonte, kid: str):
        try:
            chave = self._procurar(fonte.cliente.get_signing_keys(), kid)
            if chave is not None:
                return chave
            with self._trava:
                agora = self._relogio()
                if fonte.ultima_atualizacao is not None and agora - fonte.ultima_atualizacao < self._intervalo:
                    return None
                fonte.ultima_atualizacao = agora
            return self._procurar(fonte.cliente.get_signing_keys(refresh=True), kid)
        except jwt.PyJWKClientConnectionError:
            raise
        except jwt.PyJWKClientError as erro:
            # JWKS sem chaves de assinatura ou com formato inesperado: nenhuma chave serve para o token
            logger.warning("JWKS sem chave utilizavel em %s: %s", fonte.url, erro)
            return None

    @staticmethod
    def _procurar(chaves, kid: str):
        for chave in chaves:
            if chave.key_id == kid:
                return chave.key
        return None
