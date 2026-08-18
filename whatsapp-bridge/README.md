# WhatsApp Web Bridge

Node.js sidecar for FastAPI using [whatsapp-web.js](https://github.com/pedroslopez/whatsapp-web.js).

## Automatic startup (default)

The bridge **starts automatically** when you run the FastAPI backend:

```bash
cd chatbot-backend
uv run python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

No separate terminal needed. Set `WHATSAPP_BRIDGE_AUTO_START=false` in `.env` to disable.

## Manual start (optional)

```bash
cd chatbot-backend/whatsapp-bridge
npm install
npm start
```

## Environment

Set in `chatbot-backend/.env`:

```
WHATSAPP_BRIDGE_URL=http://127.0.0.1:3001
WHATSAPP_BRIDGE_SECRET=dev-bridge-secret
```

## Session behavior

- Each user gets a persistent `LocalAuth` session under `.wwebjs_auth/`
- Reconnecting reuses the saved session when still valid (no QR rescan)
- **Disconnect** logs out and deletes the session folder so a different number can be linked

## Requirements

- Node.js 18+
- Chromium (installed automatically by whatsapp-web.js / Puppeteer on first run)
