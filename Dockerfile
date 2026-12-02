FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY eval_hub /app/eval_hub
COPY web /app/web
COPY scripts /app/scripts
COPY examples /app/examples

EXPOSE 8090

CMD ["uvicorn", "eval_hub.api:app", "--host", "0.0.0.0", "--port", "8090"]
