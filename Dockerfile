FROM node:22-alpine AS frontend-builder

WORKDIR /build
COPY frontend/package.json /build/package.json
RUN npm install --no-audit --no-fund
COPY frontend /build
RUN npm run build

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt /app/requirements.txt
COPY pyproject.toml /app/pyproject.toml
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY eval_hub /app/eval_hub
COPY scripts /app/scripts
COPY examples /app/examples
COPY alembic.ini /app/alembic.ini
COPY alembic /app/alembic
COPY sandbox /app/sandbox
COPY --from=frontend-builder /build/dist /app/frontend/dist

EXPOSE 8090

CMD ["uvicorn", "eval_hub.api:app", "--host", "0.0.0.0", "--port", "8090"]
