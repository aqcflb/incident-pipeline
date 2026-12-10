# Dockerfile for Agent Especialista
FROM python:3.11-slim

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# Create non-root user
RUN groupadd -r appuser && useradd -r -g appuser -u 1000 appuser

# Set work directory
WORKDIR /app

# Copy shared library (entire directory to preserve structure)
COPY shared ./shared/
RUN pip install --no-cache-dir -e ./shared

# Copy agent code
COPY agents/especialista ./agents/especialista/
RUN pip install --no-cache-dir -e ./agents/especialista

# Copy watcher
COPY agents/especialista/watcher.py ./agents/especialista/

# Create data directories
RUN mkdir -p /data/in /data/out && chown -R appuser:appuser /data /app

# Switch to non-root user
USER appuser

# Expose port
EXPOSE 8080

# Health check
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=3).status==200 else 1)"

# Entry point - run watcher
ENTRYPOINT ["python", "agents/especialista/watcher.py"]