FROM python:3.12-slim
LABEL org.opencontainers.image.licenses="Apache-2.0"
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY serveguard serveguard
RUN useradd --system app
USER app
EXPOSE 8080
# Listening on all interfaces requires API keys (SERVEGUARD_API_KEYS or SERVEGUARD_KEYS_FILE).
ENV SERVEGUARD_HOST=0.0.0.0 PYTHONUNBUFFERED=1
HEALTHCHECK CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=2)"]
# Exec form, so SIGTERM reaches the gateway and it can drain.
ENTRYPOINT ["python", "-m", "serveguard"]
