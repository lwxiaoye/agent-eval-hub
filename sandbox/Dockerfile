FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
      sqlite3 curl ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd -m -u 1000 -s /bin/bash sandbox \
    && mkdir -p /workspace /opt/sandbox /tmp/sandbox \
    && chown -R sandbox:sandbox /workspace /tmp/sandbox

COPY tool_runtime.py /opt/sandbox/tool_runtime.py
RUN chmod 555 /opt/sandbox/tool_runtime.py

USER sandbox
WORKDIR /workspace

CMD ["sleep", "infinity"]
