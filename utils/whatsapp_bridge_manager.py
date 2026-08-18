import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

BRIDGE_DIR = Path(__file__).resolve().parent.parent / "whatsapp-bridge"
BRIDGE_URL = os.getenv("WHATSAPP_BRIDGE_URL", "http://127.0.0.1:3001")
BRIDGE_PORT = int(os.getenv("WHATSAPP_BRIDGE_PORT", "3001"))
BRIDGE_SECRET = os.getenv("WHATSAPP_BRIDGE_SECRET", "dev-bridge-secret")
AUTO_START = os.getenv("WHATSAPP_BRIDGE_AUTO_START", "true").lower() in ("1", "true", "yes")

_process: subprocess.Popen | None = None
_we_started = False


def _bridge_healthy() -> bool:
    try:
        with httpx.Client(timeout=2.0) as client:
            resp = client.get(
                f"{BRIDGE_URL}/health",
                headers={"X-Bridge-Secret": BRIDGE_SECRET},
            )
            return resp.status_code == 200
    except Exception:
        return False


def _wait_for_bridge(timeout_sec: int = 90) -> bool:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        if _bridge_healthy():
            return True
        if _process and _process.poll() is not None:
            return False
        time.sleep(1)
    return False


def start_whatsapp_bridge() -> None:
    """Start the Node whatsapp-web.js bridge if not already running."""
    global _process, _we_started

    if not AUTO_START:
        print("[whatsapp-bridge] auto-start disabled (WHATSAPP_BRIDGE_AUTO_START=false)")
        return

    if _bridge_healthy():
        print(f"[whatsapp-bridge] already running at {BRIDGE_URL}")
        return

    server_js = BRIDGE_DIR / "server.js"
    if not server_js.exists():
        print(f"[whatsapp-bridge] not found: {server_js}")
        return

    if not (BRIDGE_DIR / "node_modules").exists():
        print("[whatsapp-bridge] run `npm install` in chatbot-backend/whatsapp-bridge first")
        return

    node = os.getenv("NODE_BIN", "node")
    env = os.environ.copy()
    env.setdefault("WHATSAPP_BRIDGE_PORT", str(BRIDGE_PORT))
    env.setdefault("WHATSAPP_BRIDGE_SECRET", BRIDGE_SECRET)

    log_path = BRIDGE_DIR / "bridge.log"
    log_file = open(log_path, "a", encoding="utf-8")
    log_file.write(f"\n--- bridge start {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n")
    log_file.flush()

    popen_kwargs: dict = {
        "cwd": BRIDGE_DIR,
        "env": env,
        "stdout": log_file,
        "stderr": log_file,
    }
    if sys.platform == "win32":
        popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]

    try:
        _process = subprocess.Popen([node, "server.js"], **popen_kwargs)
        _we_started = True
    except FileNotFoundError:
        print(f"[whatsapp-bridge] `{node}` not found — install Node.js or set NODE_BIN")
        return
    except Exception as exc:
        print(f"[whatsapp-bridge] failed to start: {exc}")
        return

    if _wait_for_bridge():
        print(f"[whatsapp-bridge] started at {BRIDGE_URL}")
    else:
        print("[whatsapp-bridge] process started but health check failed — check Node/Chromium setup")


def stop_whatsapp_bridge() -> None:
    """Stop the bridge only if this process started it."""
    global _process, _we_started

    if not _we_started or _process is None:
        return

    try:
        _process.terminate()
        _process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        _process.kill()
        _process.wait(timeout=3)
    except Exception:
        pass
    finally:
        _process = None
        _we_started = False
        print("[whatsapp-bridge] stopped")
