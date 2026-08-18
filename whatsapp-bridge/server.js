/**
 * WhatsApp Web bridge — one session per user via whatsapp-web.js LocalAuth.
 * FastAPI calls this service; sessions persist on disk so QR is only needed once.
 */
const express = require("express");
const cors = require("cors");
const path = require("path");
const fs = require("fs");
const QRCode = require("qrcode");
const { Client, LocalAuth } = require("whatsapp-web.js");

const PORT = Number(process.env.WHATSAPP_BRIDGE_PORT || 3001);
const BRIDGE_SECRET = process.env.WHATSAPP_BRIDGE_SECRET || "dev-bridge-secret";
const AUTH_DIR = path.join(__dirname, ".wwebjs_auth");

/** @type {Map<string, { client: import('whatsapp-web.js').Client, status: string, phone: string|null, qr: string|null, lastError: string|null }>} */
const sessions = new Map();
/** @type {Set<string>} */
const initializing = new Set();

function authMiddleware(req, res, next) {
  const secret = req.headers["x-bridge-secret"];
  if (secret !== BRIDGE_SECRET) {
    return res.status(401).json({ error: "Unauthorized" });
  }
  next();
}

function sessionKey(userId) {
  return String(userId);
}

function getEntry(userId) {
  return sessions.get(sessionKey(userId));
}

async function refreshEntryState(userId) {
  const entry = getEntry(userId);
  if (!entry?.client) return entry;

  try {
    const state = await entry.client.getState();
    if (state === "CONNECTED") {
      entry.status = "ready";
      entry.qr = null;
      entry.lastError = null;
      const info = entry.client.info;
      if (info?.wid?.user) {
        entry.phone = `+${info.wid.user}`;
      }
    }
  } catch {
    /* client may still be starting */
  }

  return entry;
}

function publicStatus(entry, userId) {
  if (!entry) {
    const sessionPath = path.join(AUTH_DIR, `session-user_${userId}`);
    const hasStoredSession = fs.existsSync(sessionPath);
    return {
      status: hasStoredSession ? "disconnected" : "none",
      connected: false,
      phone: null,
      qr: null,
      hasStoredSession,
    };
  }

  const syncing = entry.status === "authenticated" || entry.status === "initializing";
  return {
    status: entry.status,
    connected: entry.status === "ready",
    phone: entry.phone,
    qr: entry.status === "qr" ? entry.qr : null,
    syncing,
    error: entry.lastError,
  };
}

function normalizePhone(phone) {
  const digits = String(phone).replace(/\D/g, "");
  if (!digits) throw new Error("Invalid phone number");
  return `${digits}@c.us`;
}

async function startClient(userId) {
  const key = sessionKey(userId);
  const existing = sessions.get(key);
  if (
    existing?.client &&
    !["failed", "disconnected"].includes(existing.status)
  ) {
    return existing;
  }
  if (initializing.has(key)) {
    return sessions.get(key) || { status: "initializing", phone: null, qr: null };
  }

  initializing.add(key);
  const entry = { client: null, status: "initializing", phone: null, qr: null, lastError: null };
  sessions.set(key, entry);

  const client = new Client({
    authStrategy: new LocalAuth({ clientId: `user_${key}`, dataPath: AUTH_DIR }),
    puppeteer: {
      headless: true,
      ...(process.env.PUPPETEER_EXECUTABLE_PATH
        ? { executablePath: process.env.PUPPETEER_EXECUTABLE_PATH }
        : {}),
      args: ["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"],
    },
  });

  entry.client = client;

  client.on("qr", async (qr) => {
    entry.status = "qr";
    try {
      entry.qr = await QRCode.toDataURL(qr);
    } catch {
      entry.qr = qr;
    }
  });

  client.on("authenticated", () => {
    entry.status = "authenticated";
    entry.qr = null;
    entry.lastError = null;
  });

  client.on("loading_screen", (percent, message) => {
    entry.status = "authenticated";
    entry.qr = null;
  });

  client.on("ready", async () => {
    entry.status = "ready";
    entry.qr = null;
    entry.lastError = null;
    try {
      await new Promise((r) => setTimeout(r, 500));
      const info = client.info;
      entry.phone = info?.wid?.user ? `+${info.wid.user}` : entry.phone;
    } catch {
      /* info may populate slightly later */
    }
  });

  client.on("change_state", (state) => {
    if (state === "CONNECTED") {
      entry.status = "ready";
      entry.qr = null;
      try {
        const info = client.info;
        if (info?.wid?.user) entry.phone = `+${info.wid.user}`;
      } catch {
        /* ignore */
      }
    }
  });

  client.on("auth_failure", (msg) => {
    entry.status = "failed";
    entry.lastError = String(msg);
    entry.qr = null;
  });

  client.on("disconnected", (reason) => {
    entry.status = "disconnected";
    entry.lastError = String(reason);
    entry.phone = null;
    sessions.delete(key);
    initializing.delete(key);
    client.destroy().catch(() => {});
  });

  try {
    await client.initialize();
  } catch (err) {
    entry.status = "failed";
    entry.lastError = err instanceof Error ? err.message : String(err);
    sessions.delete(key);
    throw err;
  } finally {
    initializing.delete(key);
  }

  return entry;
}

const app = express();
app.use(cors());
app.use(express.json());
app.use(authMiddleware);

app.get("/health", (_req, res) => {
  res.json({ ok: true, sessions: sessions.size });
});

/** Start or restore session — reuses LocalAuth if already linked */
app.post("/session/:userId/connect", async (req, res) => {
  const userId = req.params.userId;
  try {
    await startClient(userId);
    const entry = await refreshEntryState(userId);
    res.json(publicStatus(entry, userId));
  } catch (err) {
    res.status(500).json({ error: err instanceof Error ? err.message : "Connect failed" });
  }
});

app.get("/session/:userId/status", async (req, res) => {
  const userId = req.params.userId;
  const entry = await refreshEntryState(userId);
  res.json(publicStatus(entry, userId));
});

app.post("/session/:userId/disconnect", async (req, res) => {
  const key = sessionKey(req.params.userId);
  const entry = sessions.get(key);
  if (entry?.client) {
    try {
      await entry.client.logout();
    } catch {
      /* session may already be invalid */
    }
    try {
      await entry.client.destroy();
    } catch {
      /* ignore */
    }
  }
  sessions.delete(key);
  initializing.delete(key);

  const sessionPath = path.join(AUTH_DIR, `session-user_${key}`);
  if (fs.existsSync(sessionPath)) {
    fs.rmSync(sessionPath, { recursive: true, force: true });
  }

  res.json({ message: "Disconnected" });
});

app.post("/session/:userId/send", async (req, res) => {
  const { phone, message } = req.body || {};
  if (!phone || !message) {
    return res.status(400).json({ error: "phone and message are required" });
  }
  const entry = getEntry(req.params.userId);
  if (!entry || entry.status !== "ready" || !entry.client) {
    return res.status(400).json({ error: "WhatsApp session not ready" });
  }
  try {
    const chatId = normalizePhone(phone);
    await entry.client.sendMessage(chatId, message);
    res.json({ ok: true });
  } catch (err) {
    res.status(500).json({ error: err instanceof Error ? err.message : "Send failed" });
  }
});

app.listen(PORT, () => {
  console.log(`WhatsApp bridge listening on http://127.0.0.1:${PORT}`);
});
