FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY serveguard serveguard
RUN useradd --system app
USER app
EXPOSE 8080
# main() binds to loopback for local use; in a container listen on all interfaces.
CMD ["python", "-c", "from aiohttp import web; import os; from serveguard.gateway import create_app; web.run_app(create_app(os.environ['UPSTREAM']), host='0.0.0.0', port=8080)"]
