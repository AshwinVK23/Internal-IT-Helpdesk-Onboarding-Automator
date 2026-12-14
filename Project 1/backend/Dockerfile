FROM python:3.11-slim AS builder

WORKDIR /build
COPY backend/requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.11-slim

RUN groupadd --system appgroup && useradd --system --gid appgroup appuser

WORKDIR /app
COPY --from=builder /install /usr/local
COPY backend /app/backend
COPY frontend /app/frontend

RUN chown -R appuser:appgroup /app

ENV PYTHONPATH=/app/backend \
    PYTHONUNBUFFERED=1

USER appuser
EXPOSE 8000

CMD ["sh", "-c", "python -m app.db.seed && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
