# Digest is the official multi-arch tag digest for python:3.11.15-slim.
FROM python:3.11.15-slim@sha256:90744cff8f32887f075c47d747a173ff333e9e98801667af93c357fa9f5e28ff

WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=8080 \
    HOST=0.0.0.0 \
    DATA_DIR=/data \
    VAULT_ROOT=/vault

COPY app /app/app

# Numeric uid keeps host-mounted data owned by a non-root account (PUID 1024 / PGID 100).
RUN mkdir -p /data /vault && chown -R 1024:100 /app /data

USER 1024:100
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=8s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=5).read()"

CMD ["python", "-m", "app"]
