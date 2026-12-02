"""Review Queue HTTP server. Stdlib only. Secrets stay in the environment."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import tempfile
import threading
import time
import traceback
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib import error, request
from urllib.parse import urlparse

from .parser import public_item, scan_vault

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
VAULT_ROOT = Path(os.environ.get("VAULT_ROOT", "/vault"))
STATIC_DIR = Path(__file__).resolve().parent / "static"
HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "8080"))
WEBHOOK_URL = os.environ.get("WEBHOOK_URL", "")
WEBHOOK_SENDER_KEY = os.environ.get("WEBHOOK_SENDER_KEY", "")
REVIEW_SYNC_TOKEN = os.environ.get("REVIEW_SYNC_TOKEN", "")
WEBHOOK_TIMEOUT = int(os.environ.get("WEBHOOK_TIMEOUT", "15"))

WAITING_PATH = DATA_DIR / "waiting.json"
PENDING_PATH = DATA_DIR / "pending.json"
LOCK = threading.Lock()

ALLOWED_ACTIONS = {"clear", "make_task", "answer"}
ALLOWED_TYPES = {"bot", "vault"}
STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
}


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def atomic_write(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except (OSError, json.JSONDecodeError):
        return default


def load_pending() -> dict:
    data = read_json(PENDING_PATH, {"items": {}})
    if not isinstance(data, dict):
        data = {"items": {}}
    items = data.get("items")
    if not isinstance(items, dict):
        items = {}
        data["items"] = items
    return data


def load_waiting() -> dict:
    data = read_json(WAITING_PATH, {"waiting": []})
    if not isinstance(data, dict):
        data = {"waiting": []}
    waiting = data.get("waiting")
    if not isinstance(waiting, list):
        waiting = []
        data["waiting"] = waiting
    return data


def bot_public(item: dict) -> dict | None:
    if not isinstance(item, dict):
        return None
    ask = (item.get("ask") or "").strip()
    if not ask:
        return None
    agent = item.get("agentId") or item.get("agent_id") or ""
    ident = item.get("id") or item.get("item_id")
    if not ident:
        # Stable id from bot + askedIso + ask, same shape as vault ids.
        raw = f"{item.get('bot','')}|{item.get('askedIso') or item.get('asked_iso') or ''}|{ask}"
        import hashlib

        ident = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    return {
        "id": ident,
        "item_type": "bot",
        "bot": item.get("bot") or "",
        "avatar": item.get("avatar") or "",
        "agent_id": agent,
        "title": ask,
        "asked": item.get("asked") or "",
        "asked_iso": item.get("askedIso") or item.get("asked_iso") or "",
        "deadline": item.get("deadline") or "",
    }


def bearer_token(header: str) -> str:
    if not header:
        return ""
    parts = header.split(None, 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return ""


def token_ok(given: str, expected: str) -> bool:
    if not expected or not given:
        return False
    gb, eb = given.encode("utf-8"), expected.encode("utf-8")
    if len(gb) != len(eb):
        secrets.compare_digest(eb, eb)
        return False
    return secrets.compare_digest(gb, eb)


def cleanup_pending(pending: dict, vault_ids: set[str], bot_ids: set[str]) -> dict:
    items = pending.get("items") or {}
    kept = {}
    for iid, rec in items.items():
        kind = (rec or {}).get("item_type")
        if kind == "vault" and iid not in vault_ids:
            continue
        if kind == "bot" and iid not in bot_ids:
            continue
        kept[iid] = rec
    pending["items"] = kept
    return pending


def collect_items() -> dict:
    vault_raw = scan_vault(VAULT_ROOT, open_only=True) if VAULT_ROOT.is_dir() else []
    waiting_doc = load_waiting()
    bots = []
    for row in waiting_doc.get("waiting") or []:
        pub = bot_public(row)
        if pub:
            bots.append(pub)

    pending = load_pending()
    vault_ids = {i["id"] for i in vault_raw}
    bot_ids = {i["id"] for i in bots}
    pending = cleanup_pending(pending, vault_ids, bot_ids)
    hidden = set((pending.get("items") or {}).keys())
    atomic_write(PENDING_PATH, pending)

    vault = [public_item(i) for i in vault_raw if i["id"] not in hidden]
    bots = [i for i in bots if i["id"] not in hidden]
    return {
        "ok": True,
        "generated": _now_iso(),
        "waiting_synced": waiting_doc.get("generated") or waiting_doc.get("isoDate") or None,
        "vault": vault,
        "bots": bots,
        "counts": {"vault": len(vault), "bots": len(bots), "pending": len(hidden)},
    }


def sign_webhook(body: bytes, key: str, ts: int | None = None) -> str:
    """Stripe-style signature over the exact JSON bytes: t=<unix>,v1=<hex HMAC-SHA256 of '{t}.{body}'>."""
    tval = int(time.time()) if ts is None else int(ts)
    message = f"{tval}.".encode("utf-8") + body
    digest = hmac.new(key.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return f"t={tval},v1={digest}"


def post_webhook(payload: dict) -> tuple[bool, str]:
    if not WEBHOOK_URL or not WEBHOOK_SENDER_KEY:
        return False, "webhook is not configured"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    signature = sign_webhook(body, WEBHOOK_SENDER_KEY)
    req = request.Request(
        WEBHOOK_URL,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Review-Queue-Signature": signature,
            "User-Agent": "review-queue/1.0",
        },
    )
    try:
        with request.urlopen(req, timeout=WEBHOOK_TIMEOUT) as resp:
            if 200 <= resp.status < 300:
                return True, "ok"
            return False, f"webhook status {resp.status}"
    except error.HTTPError as exc:
        return False, f"webhook status {exc.code}"
    except error.URLError as exc:
        return False, "webhook unreachable"
    except Exception:
        return False, "webhook failed"


def handle_sync(body: dict) -> tuple[int, dict]:
    waiting = body.get("waiting")
    if not isinstance(waiting, list):
        return 400, {"ok": False, "error": "waiting must be a list"}
    doc = {
        "generated": body.get("generated") or _now_iso(),
        "isoDate": body.get("isoDate") or "",
        "waiting": waiting,
    }
    atomic_write(WAITING_PATH, doc)
    return 200, {"ok": True, "count": len(waiting)}


def handle_action(body: dict) -> tuple[int, dict]:
    action = (body.get("action") or "").strip()
    item_type = (body.get("item_type") or "").strip()
    item_id = (body.get("item_id") or body.get("id") or "").strip()
    if action not in ALLOWED_ACTIONS:
        return 400, {"ok": False, "error": "invalid action"}
    if item_type not in ALLOWED_TYPES:
        return 400, {"ok": False, "error": "invalid item_type"}
    if not item_id:
        return 400, {"ok": False, "error": "missing item_id"}
    if item_type == "bot" and action == "answer":
        return 400, {"ok": False, "error": "answer is only for vault items"}
    answer = (body.get("answer") or "").strip()
    task_title = (body.get("task_title") or "").strip()
    if action == "answer" and not answer:
        return 400, {"ok": False, "error": "answer text is required"}

    payload = {
        "source": "review-queue",
        "action": action,
        "item_id": item_id,
        "item_type": item_type,
        "asked_iso": body.get("asked_iso") or "",
        "bot": body.get("bot") or "",
        "agent_id": body.get("agent_id") or "",
        "note_path": body.get("note_path") or "",
        "item_index": body.get("item_index") or None,
        "tag": body.get("tag") or "",
        "title": body.get("title") or "",
        "answer": answer,
        "task_title": task_title,
    }
    # Drop empty optional fields.
    payload = {k: v for k, v in payload.items() if v not in ("", None)}

    rec = {
        "id": item_id,
        "item_type": item_type,
        "action": action,
        "at": _now_iso(),
    }
    with LOCK:
        pending = load_pending()
        pending.setdefault("items", {})[item_id] = rec
        atomic_write(PENDING_PATH, pending)

    ok, detail = post_webhook(payload)
    if not ok:
        with LOCK:
            pending = load_pending()
            pending.get("items", {}).pop(item_id, None)
            atomic_write(PENDING_PATH, pending)
        return 502, {"ok": False, "error": detail}

    return 200, {"ok": True, "id": item_id, "action": action}


class Handler(BaseHTTPRequestHandler):
    server_version = "review-queue/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        # Path and status only - never item bodies or tokens.
        sys_stderr = __import__("sys").stderr
        path = urlparse(self.path).path
        sys_stderr.write("%s %s %s\n" % (self.command, path, args[1] if len(args) > 1 else fmt % args))

    def _json(self, status: int, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _bytes(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict | None:
        length = int(self.headers.get("Content-Length") or "0")
        if length > 1_000_000:
            return None
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        return data if isinstance(data, dict) else None

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/health":
            vault_ok = VAULT_ROOT.is_dir()
            self._json(200, {"ok": True, "vault": vault_ok, "time": _now_iso()})
            return
        if path == "/api/items":
            try:
                with LOCK:
                    self._json(200, collect_items())
            except Exception:
                traceback.print_exc()
                self._json(500, {"ok": False, "error": "failed to load items"})
            return
        self._static(path)

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        body = self._read_json()
        if body is None:
            self._json(400, {"ok": False, "error": "invalid json"})
            return
        if path == "/api/sync":
            token = bearer_token(self.headers.get("Authorization") or "")
            if not token_ok(token, REVIEW_SYNC_TOKEN):
                self._json(401, {"ok": False, "error": "unauthorized"})
                return
            try:
                with LOCK:
                    status, payload = handle_sync(body)
                self._json(status, payload)
            except Exception:
                traceback.print_exc()
                self._json(500, {"ok": False, "error": "sync failed"})
            return
        if path == "/api/actions":
            try:
                status, payload = handle_action(body)
                self._json(status, payload)
            except Exception:
                traceback.print_exc()
                self._json(500, {"ok": False, "error": "action failed"})
            return
        self._json(404, {"ok": False, "error": "not found"})

    def _static(self, path: str) -> None:
        rel = "index.html" if path in ("/", "/index.html") else path.lstrip("/")
        target = (STATIC_DIR / rel).resolve()
        try:
            target.relative_to(STATIC_DIR.resolve())
        except ValueError:
            self._json(404, {"ok": False, "error": "not found"})
            return
        if not target.is_file():
            self._json(404, {"ok": False, "error": "not found"})
            return
        ext = target.suffix.lower()
        content_type = STATIC_TYPES.get(ext, "application/octet-stream")
        self._bytes(200, target.read_bytes(), content_type)

    def do_HEAD(self) -> None:  # noqa: N802
        if urlparse(self.path).path == "/health":
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            return
        self.do_GET()


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not REVIEW_SYNC_TOKEN:
        print("WARNING: REVIEW_SYNC_TOKEN is empty; /api/sync will reject all posts", flush=True)
    if not WEBHOOK_URL or not WEBHOOK_SENDER_KEY:
        print("WARNING: webhook is not configured; actions will fail until .env is filled", flush=True)
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"review-queue listening on {HOST}:{PORT}", flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
