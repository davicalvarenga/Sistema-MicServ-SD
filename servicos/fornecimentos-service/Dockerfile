FROM python:3.12-slim

WORKDIR /srv
# Atualiza os pacotes do sistema da imagem base (zlib e zstd tinham vulnerabilidade alta corrigida)
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY adaptadores ./adaptadores
COPY servidor.py .

RUN useradd --uid 1000 --create-home appuser
USER appuser

ENV PYTHONUNBUFFERED=1 PORT=8103
EXPOSE 8103
HEALTHCHECK --interval=15s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8103/health', timeout=2)"
CMD ["python", "servidor.py"]
