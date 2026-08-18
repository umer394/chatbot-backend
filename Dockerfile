# Production image: FastAPI + WhatsApp bridge (Node + Chromium)
FROM python:3.13-slim-bookworm

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl ca-certificates gnupg \
    chromium \
    fonts-liberation libasound2 libatk-bridge2.0-0 libatk1.0-0 libcups2 \
    libdbus-1-3 libdrm2 libgbm1 libgtk-3-0 libnspr4 libnss3 libx11-xcb1 \
    libxcomposite1 libxdamage1 libxfixes3 libxrandr2 xdg-utils \
    && curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y nodejs \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY whatsapp-bridge/package.json whatsapp-bridge/package-lock.json* whatsapp-bridge/
RUN cd whatsapp-bridge && npm ci --omit=dev 2>/dev/null || npm install --omit=dev

COPY . .

ENV PYTHONUNBUFFERED=1 \
    ENVIRONMENT=production \
    COOKIE_SECURE=true \
    PUPPETEER_EXECUTABLE_PATH=/usr/bin/chromium \
    PUPPETEER_SKIP_CHROMIUM_DOWNLOAD=true \
    WHATSAPP_BRIDGE_AUTO_START=true \
    WHATSAPP_BRIDGE_URL=http://127.0.0.1:3001 \
    WHATSAPP_BRIDGE_PORT=3001

EXPOSE 8000

CMD uv run uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}
