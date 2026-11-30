# Образ бэкенда FINTRACK. Работает на amd64 и arm64 (Oracle Ampere).
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements.prod.lock .
RUN pip install -r requirements.prod.lock
COPY . .
RUN useradd --system --uid 10001 fintrack && chown -R fintrack /app
USER fintrack
EXPOSE 8000
# миграции при старте, затем API
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips=*"]
