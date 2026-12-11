# Dockerfile for Agent Handoff (multi-stage: sem compiladores na imagem final)
FROM python:3.11-slim AS builder

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY shared ./shared/
COPY agents/handoff ./agents/handoff/
# Canais de entrega (slack/jira) vivem em extras: sem instalá-los a imagem
# sobe, loga "package não instalado" e NUNCA entrega nada.
RUN pip install --no-cache-dir ./shared './agents/handoff[slack,jira]'

# ---- Runtime ----
FROM python:3.11-slim

RUN groupadd -r appuser && useradd -r -g appuser -u 1000 appuser

WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY agents/handoff/watcher.py ./agents/handoff/watcher.py

RUN mkdir -p /data/out /data/.state && chown -R appuser:appuser /data /app

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

USER appuser
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=3).status==200 else 1)"

ENTRYPOINT ["python", "agents/handoff/watcher.py"]
