FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    MCP_HOST=0.0.0.0 \
    MCP_PORT=8001 \
    EATERY_DB_PATH=/data/eatery.db

WORKDIR /app

RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir fastapi uvicorn mcp httpx

COPY src ./src
RUN mkdir -p /data

CMD ["sh", "-c", "python -m ${MCP_MODULE:-eatery_mcp.servers.menu_pricing_server}"]
