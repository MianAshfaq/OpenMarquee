from __future__ import annotations

import asyncio
import base64
from datetime import datetime, date, timezone
import hashlib
import hmac
import ipaddress
import json
import logging
from logging.handlers import RotatingFileHandler
import mimetypes
import os
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
try:
    from pypdf import PdfReader
except Exception:  # noqa: BLE001
    PdfReader = None

WINDOWS_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def run_background_command(command: list[str], **kwargs) -> subprocess.CompletedProcess:
    """Run helper tools without flashing a console window on Windows."""
    return subprocess.run(command, creationflags=WINDOWS_NO_WINDOW, **kwargs)

SOURCE_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
ROOT = (Path(os.getenv("LOCALAPPDATA", Path.home())) / "OpenMarquee") if getattr(sys, "frozen", False) else Path(__file__).parent
DB_PATH = ROOT / "data" / "openmarquee.db"
UPLOADS = ROOT / "uploads"
STATIC = SOURCE_ROOT / "static"
SECRET_PATH = ROOT / "data" / ".secret_key"
BOOTSTRAP_PATH = ROOT / "data" / "admin-bootstrap.txt"
SUPER_BOOTSTRAP_PATH = ROOT / "data" / "super-admin-bootstrap.txt"
LOG_DIR = ROOT / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
UPLOADS.mkdir(parents=True, exist_ok=True)
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="OpenMarquee", version="0.3.3")
app.mount("/static", StaticFiles(directory=STATIC), name="static")
app.mount("/media", StaticFiles(directory=UPLOADS), name="media")
APP_STARTED_AT = int(time.time())
PING_CACHE: dict[str, tuple[int, bool]] = {}
SESSION_COOKIE = "openmarquee_session"
SESSION_TTL_SECONDS = 60 * 60 * 12
SESSION_IDLE_SECONDS = 60 * 10
MAX_UPLOAD_BYTES = int(os.getenv("OPENMARQUEE_MAX_UPLOAD_BYTES", str(1024 * 1024 * 1024)))
ADMIN_USERNAME = os.getenv("OPENMARQUEE_ADMIN_USERNAME", "admin").strip() or "admin"
SUPER_ADMIN_USERNAME = os.getenv("OPENMARQUEE_SUPER_ADMIN_USERNAME", "m.ashfaq").strip() or "m.ashfaq"
SUPER_ADMIN_PASSWORD = os.getenv("OPENMARQUEE_SUPER_ADMIN_PASSWORD", "").strip()
TRUSTED_HOSTS = {host.strip().lower() for host in os.getenv("OPENMARQUEE_TRUSTED_HOSTS", "").split(",") if host.strip()}
TRUSTED_PROXIES = {host.strip() for host in os.getenv("OPENMARQUEE_TRUSTED_PROXIES", "").split(",") if host.strip()}
COOKIE_SECURE = os.getenv("OPENMARQUEE_COOKIE_SECURE", "0").strip().lower() in {"1", "true", "yes", "on"}
PAIRING_TTL_SECONDS = 60 * 10
TRIAL_SECONDS = 30 * 24 * 60 * 60
LOGIN_MAX_FAILURES = 8
LOGIN_LOCK_SECONDS = 15 * 60
LOGIN_FAILURES: dict[str, tuple[int, int]] = {}
LICENSE_PROVIDER_URL = os.getenv("OPENMARQUEE_LICENSE_PROVIDER_URL", "https://license.cyberoly.com").strip().rstrip("/")
LICENSE_PROVIDER_TOKEN = os.getenv("OPENMARQUEE_LICENSE_PROVIDER_TOKEN", "").strip()
LICENSE_PROVIDER_VALIDATE_PATH = os.getenv("OPENMARQUEE_LICENSE_VALIDATE_PATH", "/api/v1/heartbeat").strip()
LICENSE_PROVIDER_ACTIVATE_PATH = os.getenv("OPENMARQUEE_LICENSE_ACTIVATE_PATH", "/api/v1/heartbeat").strip()
LICENSE_REMOTE_CHECK_SECONDS = int(os.getenv("OPENMARQUEE_LICENSE_REMOTE_CHECK_SECONDS", "60"))
PLAYER_PAIR_RATE_WINDOW = 60
PLAYER_PAIR_MAX_INVALID = 12
PLAYER_PAIR_ATTEMPTS: dict[str, list[int]] = {}
LICENSE_OFFLINE_GRACE_SECONDS = int(os.getenv("OPENMARQUEE_LICENSE_OFFLINE_GRACE_SECONDS", str(72 * 60 * 60)))
URL_MEDIA_KINDS = {
    "webpage",
    "dashboard",
    "youtube",
    "rss",
    "stream",
    "iptv",
    "powerpoint",
    "excel",
    "pdf",
    "audio",
    "html",
}
DIRECT_MEDIA_KINDS = {"image", "video", "pdf", "audio", "html", "text", "countdown"}
INDUSTRY_PROFILES = {
    "retail",
    "hospital",
    "office",
    "education",
    "hotel",
    "restaurant",
    "government",
    "warehouse",
    "transport",
    "events",
}
SCREEN_BRANDS = {
    "unknown",
    "samsung",
    "lg",
    "sony",
    "hisense",
    "tcl",
    "philips",
    "panasonic",
    "sharp",
    "vizio",
    "android-tv",
    "google-tv",
    "amazon-fire-tv",
    "raspberry-pi",
    "windows",
    "chromeos",
    "other",
}
SCREEN_RUNTIMES = {
    "browser",
    "android-tv-app",
    "fire-tv-app",
    "raspberry-pi-kiosk",
    "samsung-tizen",
    "lg-webos",
    "windows-kiosk",
    "chromeos-kiosk",
}
OUI_VENDOR_MAP = {
    "00:1A:11": "Google",
    "3C:5A:B4": "Google",
    "B8:27:EB": "Raspberry Pi",
    "DC:A6:32": "Raspberry Pi",
    "E4:5F:01": "Raspberry Pi",
    "28:6A:BA": "Samsung",
    "8C:77:12": "Samsung",
    "A8:F2:74": "Samsung",
    "64:BC:0C": "LG",
    "88:C9:D0": "LG",
    "D8:BB:2C": "Sony",
    "70:26:05": "Sony",
    "9C:4E:36": "TCL",
    "D0:37:45": "Hisense",
    "50:2D:F4": "Amazon",
}
VENDOR_BRAND_MAP = {
    "google": "google-tv",
    "raspberry pi": "raspberry-pi",
    "samsung": "samsung",
    "lg": "lg",
    "sony": "sony",
    "tcl": "tcl",
    "hisense": "hisense",
    "amazon": "amazon-fire-tv",
}
TEXT_ANIMATIONS = {"none", "fade", "slide-up", "slide-left", "zoom", "ticker", "pulse", "glow", "spotlight", "bounce", "flip-in", "drift", "reveal"}
TEXT_THEMES = {"midnight", "emerald", "sunset", "royal", "mono", "aurora", "velvet", "sunrise"}
TEXT_FONTS = {"clean", "display", "editorial", "condensed", "rounded", "mono", "arabic-ui", "urdu-nastaliq"}
TEXT_ALIGNMENTS = {"left", "center", "right"}
TEXT_CASES = {"none", "uppercase", "title"}


class LiveShareHub:
    def __init__(self) -> None:
        self.admins: dict[str, WebSocket] = {}
        self.players: dict[tuple[int, str], WebSocket] = {}
        self.targets: dict[int, str] = {}

    async def send(self, socket: WebSocket | None, message: dict) -> bool:
        if socket is None:
            return False
        try:
            await socket.send_json(message)
            return True
        except Exception:  # noqa: BLE001
            return False

    async def stop_session(self, session_id: str) -> None:
        screen_ids = [screen_id for screen_id, owner in self.targets.items() if owner == session_id]
        for screen_id in screen_ids:
            self.targets.pop(screen_id, None)
            for (player_screen_id, _instance_id), socket in list(self.players.items()):
                if player_screen_id == screen_id:
                    await self.send(socket, {"type": "live-stop", "session_id": session_id})

    async def refresh_screens(self, screen_ids: list[int]) -> None:
        wanted = set(screen_ids)
        for (screen_id, _instance_id), socket in list(self.players.items()):
            if screen_id in wanted:
                await self.send(socket, {"type": "manifest-refresh"})

    async def prepare_shutdown(self) -> None:
        for session_id in set(self.targets.values()):
            await self.stop_session(session_id)
        for socket in list(self.players.values()):
            await self.send(socket, {"type": "system-shutdown"})


LIVE_SHARE = LiveShareHub()


class PlaybackControlHub:
    def __init__(self) -> None:
        self.admins: set[WebSocket] = set()
        self.players: dict[tuple[int, str], WebSocket] = {}
        self.states: dict[int, dict] = {}

    async def send(self, socket: WebSocket | None, message: dict) -> None:
        if socket is None:
            return
        try:
            await socket.send_json(message)
        except Exception:  # noqa: BLE001
            self.admins.discard(socket)

    async def broadcast(self, screen_ids: list[int], message: dict) -> None:
        for (screen_id, _instance), socket in list(self.players.items()):
            if screen_id in screen_ids:
                await self.send(socket, message)

    def item_count(self, screen_id: int) -> int:
        screen_rows = rows("SELECT playlist_id FROM screens WHERE id=?", (screen_id,))
        if not screen_rows or not screen_rows[0].get("playlist_id"):
            return 1
        playlist_rows = rows("SELECT items FROM playlists WHERE id=?", (screen_rows[0]["playlist_id"],))
        if not playlist_rows:
            return 1
        try:
            return max(1, len(json.loads(playlist_rows[0]["items"])))
        except (TypeError, ValueError, json.JSONDecodeError):
            return 1


PLAYBACK_CONTROL = PlaybackControlHub()


logger = logging.getLogger("openmarquee")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    handler = RotatingFileHandler(LOG_DIR / "openmarquee.log", maxBytes=1_000_000, backupCount=5, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)


def load_secret_key() -> str:
    if SECRET_PATH.exists():
        return SECRET_PATH.read_text(encoding="utf-8").strip()
    secret = os.getenv("OPENMARQUEE_SECRET_KEY", "").strip() or secrets.token_urlsafe(48)
    SECRET_PATH.write_text(secret, encoding="utf-8")
    return secret


SECRET_KEY = load_secret_key()


def db() -> sqlite3.Connection:
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_db() -> None:
    with db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS media_folders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS media (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                filename TEXT NOT NULL UNIQUE,
                kind TEXT NOT NULL,
                size INTEGER NOT NULL,
                folder_id INTEGER,
                source_url TEXT,
                metadata TEXT NOT NULL DEFAULT '{}',
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS playlists (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                items TEXT NOT NULL DEFAULT '[]',
                layout_mode TEXT NOT NULL DEFAULT 'full',
                fit_mode TEXT NOT NULL DEFAULT 'contain',
                transition_mode TEXT NOT NULL DEFAULT 'fade',
                transition_modes TEXT NOT NULL DEFAULT '["fade"]',
                sync_mode TEXT NOT NULL DEFAULT 'independent',
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS screens (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                code TEXT NOT NULL UNIQUE,
                playlist_id INTEGER,
                override_media_id INTEGER,
                orientation TEXT NOT NULL DEFAULT 'landscape',
                brand TEXT NOT NULL DEFAULT 'unknown',
                model TEXT,
                runtime TEXT NOT NULL DEFAULT 'browser',
                ip_address TEXT,
                mac_address TEXT,
                vendor_name TEXT,
                profile TEXT,
                notes TEXT,
                paired_at INTEGER,
                code_expires_at INTEGER,
                max_players INTEGER NOT NULL DEFAULT 1,
                last_seen INTEGER,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS activity_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                actor TEXT NOT NULL,
                action TEXT NOT NULL,
                target_type TEXT NOT NULL,
                target_name TEXT,
                details TEXT NOT NULL DEFAULT '{}',
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS player_presence (
                screen_id INTEGER NOT NULL,
                instance_id TEXT NOT NULL,
                user_agent TEXT,
                last_ip TEXT,
                last_seen INTEGER NOT NULL,
                created_at INTEGER NOT NULL,
                PRIMARY KEY(screen_id, instance_id)
            );
            CREATE TABLE IF NOT EXISTS admin_sessions (
                token_hash TEXT PRIMARY KEY,
                username TEXT NOT NULL,
                last_seen INTEGER NOT NULL,
                expires_at INTEGER NOT NULL,
                created_at INTEGER NOT NULL
            );
            """
        )
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(screens)").fetchall()}
        if "ip_address" not in columns:
            conn.execute("ALTER TABLE screens ADD COLUMN ip_address TEXT")
        if "notes" not in columns:
            conn.execute("ALTER TABLE screens ADD COLUMN notes TEXT")
        if "max_players" not in columns:
            conn.execute("ALTER TABLE screens ADD COLUMN max_players INTEGER NOT NULL DEFAULT 1")
        if "brand" not in columns:
            conn.execute("ALTER TABLE screens ADD COLUMN brand TEXT NOT NULL DEFAULT 'unknown'")
        if "model" not in columns:
            conn.execute("ALTER TABLE screens ADD COLUMN model TEXT")
        if "runtime" not in columns:
            conn.execute("ALTER TABLE screens ADD COLUMN runtime TEXT NOT NULL DEFAULT 'browser'")
        if "mac_address" not in columns:
            conn.execute("ALTER TABLE screens ADD COLUMN mac_address TEXT")
        if "vendor_name" not in columns:
            conn.execute("ALTER TABLE screens ADD COLUMN vendor_name TEXT")
        if "profile" not in columns:
            conn.execute("ALTER TABLE screens ADD COLUMN profile TEXT")
        if "override_media_id" not in columns:
            conn.execute("ALTER TABLE screens ADD COLUMN override_media_id INTEGER")
        if "paired_at" not in columns:
            conn.execute("ALTER TABLE screens ADD COLUMN paired_at INTEGER")
        if "code_expires_at" not in columns:
            conn.execute("ALTER TABLE screens ADD COLUMN code_expires_at INTEGER")
        media_columns = {row["name"] for row in conn.execute("PRAGMA table_info(media)").fetchall()}
        if "source_url" not in media_columns:
            conn.execute("ALTER TABLE media ADD COLUMN source_url TEXT")
        if "folder_id" not in media_columns:
            conn.execute("ALTER TABLE media ADD COLUMN folder_id INTEGER")
        if "metadata" not in media_columns:
            conn.execute("""ALTER TABLE media ADD COLUMN metadata TEXT NOT NULL DEFAULT '{}'""")
        playlist_columns = {row["name"] for row in conn.execute("PRAGMA table_info(playlists)").fetchall()}
        if "layout_mode" not in playlist_columns:
            conn.execute("ALTER TABLE playlists ADD COLUMN layout_mode TEXT NOT NULL DEFAULT 'full'")
        if "fit_mode" not in playlist_columns:
            conn.execute("ALTER TABLE playlists ADD COLUMN fit_mode TEXT NOT NULL DEFAULT 'contain'")
        if "transition_mode" not in playlist_columns:
            conn.execute("ALTER TABLE playlists ADD COLUMN transition_mode TEXT NOT NULL DEFAULT 'fade'")
        if "transition_modes" not in playlist_columns:
            conn.execute("""ALTER TABLE playlists ADD COLUMN transition_modes TEXT NOT NULL DEFAULT '["fade"]'""")
        if "sync_mode" not in playlist_columns:
            conn.execute("ALTER TABLE playlists ADD COLUMN sync_mode TEXT NOT NULL DEFAULT 'independent'")
        password_row = conn.execute("SELECT value FROM settings WHERE key='admin_password_hash'").fetchone()
        if not password_row:
            initial_password = os.getenv("OPENMARQUEE_ADMIN_PASSWORD", "").strip() or secrets.token_urlsafe(18)
            conn.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?)",
                ("admin_password_hash", hash_password(initial_password)),
            )
            BOOTSTRAP_PATH.write_text(
                f"OpenMarquee bootstrap credentials\nusername={ADMIN_USERNAME}\npassword={initial_password}\n",
                encoding="utf-8",
            )
        super_password_row = conn.execute("SELECT value FROM settings WHERE key='super_admin_password_hash'").fetchone()
        if not super_password_row:
            initial_super_password = SUPER_ADMIN_PASSWORD or secrets.token_urlsafe(20)
            conn.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?)",
                ("super_admin_password_hash", hash_password(initial_super_password)),
            )
            SUPER_BOOTSTRAP_PATH.write_text(
                f"OpenMarquee super-admin bootstrap credentials\nusername={SUPER_ADMIN_USERNAME}\npassword={initial_super_password}\n",
                encoding="utf-8",
            )
        installed_row = conn.execute("SELECT value FROM settings WHERE key='installed_at'").fetchone()
        if not installed_row:
            conn.execute("INSERT INTO settings(key, value) VALUES(?, ?)", ("installed_at", str(int(time.time()))))
        instance_row = conn.execute("SELECT value FROM settings WHERE key='license_instance_id'").fetchone()
        if not instance_row:
            conn.execute("INSERT INTO settings(key, value) VALUES(?, ?)", ("license_instance_id", secrets.token_hex(16)))


def rows(query: str, params: tuple = ()) -> list[dict]:
    with db() as conn:
        return [dict(row) for row in conn.execute(query, params).fetchall()]


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), 240000).hex()
    return f"{salt}${digest}"


def verify_password(password: str, stored_value: str) -> bool:
    try:
        salt, expected = stored_value.split("$", 1)
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), 240000).hex()
    return hmac.compare_digest(digest, expected)


init_db()


def read_setting(key: str) -> str | None:
    with db() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else None


def write_setting(key: str, value: str) -> None:
    with db() as conn:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


def b64url_encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def b64url_decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode((value + padding).encode("ascii"))


def license_signature(payload_text: str) -> str:
    digest = hmac.new(SECRET_KEY.encode("utf-8"), payload_text.encode("utf-8"), hashlib.sha256).digest()
    return b64url_encode(digest)


def sign_license(payload: dict) -> str:
    payload_text = b64url_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    return f"OML1.{payload_text}.{license_signature(payload_text)}"


def parse_license_key(license_key: str) -> dict:
    parts = (license_key or "").strip().split(".")
    if len(parts) != 3 or parts[0] != "OML1":
        raise HTTPException(400, "Invalid license key format")
    payload_text, signature = parts[1], parts[2]
    if not hmac.compare_digest(signature, license_signature(payload_text)):
        raise HTTPException(400, "License signature is not valid for this installation")
    try:
        payload = json.loads(b64url_decode(payload_text).decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, "License payload is not readable") from exc
    if payload.get("product") != "OpenMarquee":
        raise HTTPException(400, "License is not for OpenMarquee")
    if payload.get("instance_id") != read_setting("license_instance_id"):
        raise HTTPException(400, "License is for a different installation")
    return payload


def local_license_status() -> dict:
    now = int(time.time())
    installed_at = int(read_setting("installed_at") or now)
    trial_expires_at = installed_at + TRIAL_SECONDS
    license_key = read_setting("license_key") or ""
    active_license = None
    license_valid = False
    if license_key:
        try:
            payload = parse_license_key(license_key)
            active_license = payload
            license_valid = int(payload.get("expires_at") or 0) > now
        except HTTPException:
            active_license = None
            license_valid = False
    trial_valid = now < trial_expires_at
    expires_at = int(active_license.get("expires_at")) if active_license and license_valid else trial_expires_at
    mode = "licensed" if license_valid else ("trial" if trial_valid else "expired")
    return {
        "mode": mode,
        "valid": license_valid or trial_valid,
        "trial": trial_valid and not license_valid,
        "licensed": license_valid,
        "expired": not (license_valid or trial_valid),
        "installed_at": installed_at,
        "trial_expires_at": trial_expires_at,
        "expires_at": expires_at,
        "seconds_remaining": max(0, expires_at - now),
        "days_remaining": max(0, (expires_at - now + 86399) // 86400),
        "instance_id": read_setting("license_instance_id"),
        "license": active_license,
    }


def license_provider_enabled() -> bool:
    return bool(LICENSE_PROVIDER_URL and LICENSE_PROVIDER_VALIDATE_PATH and (LICENSE_PROVIDER_TOKEN or LICENSE_PROVIDER_VALIDATE_PATH == "/api/v1/heartbeat"))


def license_provider_request(path: str, payload: dict) -> dict:
    if not license_provider_enabled():
        raise RuntimeError("Live license provider is not configured")
    url = f"{LICENSE_PROVIDER_URL}/{path.lstrip('/')}"
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": "OpenMarquee-License-Client/0.3.3",
    }
    if LICENSE_PROVIDER_TOKEN:
        headers["Authorization"] = f"Bearer {LICENSE_PROVIDER_TOKEN}"
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=12) as response:
        data = json.loads(response.read().decode("utf-8"))
    if not isinstance(data, dict):
        raise RuntimeError("License provider returned an invalid response")
    return data


def provider_timestamp(value: object) -> int:
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value or "").strip()
    if not text:
        return 0
    try:
        return int(float(text))
    except ValueError:
        pass
    try:
        normalized = text.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(normalized)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return int(parsed.timestamp())
    except ValueError:
        try:
            return int(datetime.combine(date.fromisoformat(text), datetime.min.time(), tzinfo=timezone.utc).timestamp())
        except ValueError:
            return 0


def normalize_remote_license(payload: dict) -> dict:
    now = int(time.time())
    state = payload.get("state") if isinstance(payload.get("state"), dict) else {}
    signed_payload = payload.get("payload") if isinstance(payload.get("payload"), dict) else {}
    merged = {**signed_payload, **state}
    mode = str(merged.get("mode") or "").lower()
    status = str(merged.get("status") or "").lower()
    valid = bool(payload.get("valid", mode in {"trial", "licensed", "active", "valid"} or status in {"trial", "active", "licensed", "valid"}))
    revoked = bool(payload.get("revoked", status in {"revoked", "cancelled", "canceled", "suspended"}))
    expires_at = provider_timestamp(merged.get("valid_until") or merged.get("validUntil") or merged.get("expires_at") or merged.get("expiresAt"))
    if revoked or (expires_at and expires_at <= now):
        valid = False
    grace_days = int(merged.get("offline_grace_days") or 0)
    offline_until = expires_at + grace_days * 86400 if expires_at and grace_days else now + LICENSE_OFFLINE_GRACE_SECONDS
    return {
        "valid": valid,
        "trial": valid and mode == "trial",
        "mode": mode or ("licensed" if valid else "expired"),
        "revoked": revoked,
        "status": status or ("active" if valid else "invalid"),
        "license_id": merged.get("license_id") or merged.get("licenseId") or merged.get("installation_code"),
        "plan": merged.get("plan") or merged.get("plan_name") or merged.get("product_plan"),
        "customer": merged.get("customer") or merged.get("customer_name"),
        "issued_at": provider_timestamp(merged.get("issued_at") or merged.get("issuedAt")),
        "expires_at": expires_at,
        "offline_until": offline_until,
        "message": merged.get("message") or merged.get("custom_message") or "",
        "signed_token": payload.get("signed_token") or payload.get("signedToken") or "",
        "provider": "cyberoly",
        "checked_at": now,
    }


def license_provider_payload(license_key: str = "") -> dict:
    return {
        "product": "OpenMarquee",
        "installation_code": (read_setting("license_instance_id") or "").upper(),
        "server_name": "OpenMarquee",
        "app_version": app.version,
        "version": app.version,
        "os_info": f"{sys.platform} OpenMarquee",
        "license_key": license_key.strip(),
    }


def license_status(force_remote: bool = False) -> dict:
    local = local_license_status()
    if not license_provider_enabled():
        local["provider"] = {"configured": False, "online": False, "last_checked_at": 0}
        return local

    now = int(time.time())
    cached = parse_json(read_setting("license_remote_json"), {})
    last_checked = int(read_setting("license_remote_checked_at") or 0)
    remote = cached if isinstance(cached, dict) else {}
    remote_error = ""
    should_check = force_remote or not remote or now - last_checked >= LICENSE_REMOTE_CHECK_SECONDS
    if should_check:
        try:
            remote = normalize_remote_license(license_provider_request(LICENSE_PROVIDER_VALIDATE_PATH, license_provider_payload(read_setting("license_key") or "")))
            write_setting("license_remote_json", json.dumps(remote))
            write_setting("license_remote_checked_at", str(now))
            write_setting("license_remote_error", "")
        except Exception as exc:  # noqa: BLE001
            remote_error = str(exc)[:240]
            write_setting("license_remote_error", remote_error)
    else:
        remote_error = read_setting("license_remote_error") or ""

    if remote.get("valid") and int(remote.get("expires_at") or 0) > now:
        expires_at = int(remote["expires_at"])
        remote_trial = bool(remote.get("trial") or remote.get("mode") == "trial")
        local.update({
            "mode": "trial" if remote_trial else ("licensed-online" if should_check and not remote_error else "licensed-offline"),
            "valid": True,
            "trial": remote_trial,
            "licensed": not remote_trial,
            "expired": False,
            "expires_at": expires_at,
            "seconds_remaining": max(0, expires_at - now),
            "days_remaining": max(0, (expires_at - now + 86399) // 86400),
            "license": remote,
        })
    elif remote and (remote.get("revoked") or remote.get("status") in {"expired", "invalid", "suspended", "cancelled", "canceled"}):
        local.update({"mode": "expired", "valid": False, "trial": False, "licensed": False, "expired": True, "license": remote, "seconds_remaining": 0, "days_remaining": 0})
    elif remote_error and remote.get("valid") and int(remote.get("offline_until") or 0) > now:
        expires_at = int(remote.get("expires_at") or now)
        local.update({"mode": "licensed-offline", "valid": True, "trial": False, "licensed": True, "expired": False, "expires_at": expires_at, "license": remote})

    local["provider"] = {
        "configured": True,
        "online": not bool(remote_error),
        "last_checked_at": last_checked if not should_check else int(read_setting("license_remote_checked_at") or 0),
        "error": remote_error,
        "contact": {"phone": "+923237770170", "email": "miana394@gmail.com"},
    }
    return local


def license_is_valid() -> bool:
    return bool(license_status()["valid"])


@app.on_event("startup")
async def register_installation_on_startup() -> None:
    """Start provider registration without delaying local server startup."""
    if license_provider_enabled():
        asyncio.create_task(asyncio.to_thread(license_status, True))


def log_event(actor: str, action: str, target_type: str, target_name: str | None = None, details: dict | None = None) -> None:
    payload = details or {}
    logger.info("%s %s %s %s", actor, action, target_type, target_name or "")
    with db() as conn:
        conn.execute(
            "INSERT INTO activity_logs(actor, action, target_type, target_name, details, created_at) VALUES(?,?,?,?,?,?)",
            (actor, action, target_type, target_name, json.dumps(payload), int(time.time())),
        )


def issue_session_token(username: str) -> str:
    expires_at = int(time.time()) + SESSION_TTL_SECONDS
    nonce = secrets.token_urlsafe(18)
    payload = f"{username}|{expires_at}|{nonce}"
    signature = hmac.new(SECRET_KEY.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return b64url_encode(f"{payload}|{signature}".encode("utf-8"))


def decode_session_token(token: str | None) -> str | None:
    if not token:
        return None
    try:
        raw = b64url_decode(token.strip('"')).decode("utf-8")
        username, expires_at_raw, nonce, signature = raw.split("|", 3)
        payload = f"{username}|{expires_at_raw}|{nonce}"
    except Exception:  # noqa: BLE001
        return None
    expected_signature = hmac.new(SECRET_KEY.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected_signature):
        return None
    if int(expires_at_raw) < int(time.time()):
        return None
    if username not in {ADMIN_USERNAME, SUPER_ADMIN_USERNAME}:
        return None
    return username


def session_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def register_admin_session(token: str, username: str) -> None:
    now = int(time.time())
    with db() as conn:
        conn.execute("DELETE FROM admin_sessions WHERE expires_at<? OR last_seen<?", (now, now - SESSION_IDLE_SECONDS))
        conn.execute(
            "INSERT INTO admin_sessions(token_hash,username,last_seen,expires_at,created_at) VALUES(?,?,?,?,?)",
            (session_token_hash(token), username, now, now + SESSION_TTL_SECONDS, now),
        )


def validate_admin_session(token: str | None, touch: bool = True) -> str | None:
    username = decode_session_token(token)
    if not username or not token:
        return None
    now = int(time.time())
    token_hash = session_token_hash(token)
    session_rows = rows("SELECT username,last_seen,expires_at FROM admin_sessions WHERE token_hash=?", (token_hash,))
    if not session_rows:
        return None
    session = session_rows[0]
    if int(session["expires_at"]) < now or now - int(session["last_seen"]) >= SESSION_IDLE_SECONDS:
        with db() as conn:
            conn.execute("DELETE FROM admin_sessions WHERE token_hash=?", (token_hash,))
        return None
    if touch:
        with db() as conn:
            conn.execute("UPDATE admin_sessions SET last_seen=? WHERE token_hash=?", (now, token_hash))
    return username


def set_session_cookie(response: Response, username: str) -> None:
    token = issue_session_token(username)
    register_admin_session(token, username)
    response.set_cookie(
        SESSION_COOKIE,
        token,
        httponly=True,
        samesite="lax",
        secure=COOKIE_SECURE,
        max_age=SESSION_TTL_SECONDS,
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, httponly=True, samesite="lax")


def require_admin(request: Request) -> str:
    touch = request.headers.get("x-openmarquee-passive") != "1"
    username = validate_admin_session(request.cookies.get(SESSION_COOKIE), touch=touch)
    if not username:
        raise HTTPException(401, "Please sign in")
    allowed_when_unlicensed = {
        "/api/dashboard",
        "/api/auth/session",
        "/api/auth/logout",
        "/api/auth/touch",
        "/api/dashboard",
        "/api/license/status",
        "/api/license/generate",
        "/api/license/activate",
    }
    if username != SUPER_ADMIN_USERNAME and request.url.path not in allowed_when_unlicensed and not license_is_valid():
        raise HTTPException(402, "License expired. Sign in as super admin to activate a license.")
    return username


def require_super_admin(request: Request) -> str:
    username = require_admin(request)
    if username != SUPER_ADMIN_USERNAME:
        raise HTTPException(403, "Super admin access required")
    return username


def normalize_text_animation(value: str) -> str:
    cleaned = (value or "fade").strip().lower()
    if cleaned not in TEXT_ANIMATIONS:
        raise HTTPException(400, "Invalid text animation")
    return cleaned


def normalize_text_theme(value: str) -> str:
    cleaned = (value or "midnight").strip().lower()
    if cleaned not in TEXT_THEMES:
        raise HTTPException(400, "Invalid text theme")
    return cleaned


def normalize_text_font(value: str) -> str:
    cleaned = (value or "clean").strip().lower()
    if cleaned not in TEXT_FONTS:
        raise HTTPException(400, "Invalid text font")
    return cleaned


def normalize_text_align(value: str) -> str:
    cleaned = (value or "center").strip().lower()
    if cleaned not in TEXT_ALIGNMENTS:
        raise HTTPException(400, "Invalid text alignment")
    return cleaned


def normalize_text_case(value: str) -> str:
    cleaned = (value or "none").strip().lower()
    if cleaned not in TEXT_CASES:
        raise HTTPException(400, "Invalid text case")
    return cleaned


def normalize_profile(value: str) -> str | None:
    cleaned = (value or "").strip().lower()
    if not cleaned:
        return None
    if cleaned not in INDUSTRY_PROFILES:
        raise HTTPException(400, "Invalid industry profile")
    return cleaned


def normalize_profiles(values: list[str]) -> list[str]:
    cleaned: list[str] = []
    for value in values:
        profile = normalize_profile(value)
        if profile and profile not in cleaned:
            cleaned.append(profile)
    return cleaned


def require_existing_ids(table: str, ids: list[int], label: str) -> list[int]:
    try:
        normalized = [int(value) for value in ids]
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, f"Invalid {label} identifier") from exc
    unique_ids = list(dict.fromkeys(value for value in normalized if value > 0))
    if not unique_ids:
        raise HTTPException(400, f"Select at least one {label}")
    placeholders = ",".join("?" for _ in unique_ids)
    existing = {int(row["id"]) for row in rows(f"SELECT id FROM {table} WHERE id IN ({placeholders})", tuple(unique_ids))}
    missing = [value for value in unique_ids if value not in existing]
    if missing:
        raise HTTPException(404, f"Unknown {label}: {', '.join(str(value) for value in missing)}")
    return unique_ids


def validate_playlist_items(items: list[dict]) -> list[dict]:
    if not items:
        raise HTTPException(400, "Playlist needs at least one item")
    require_existing_ids("media", [int(item["media_id"]) for item in items], "media item")
    return items


def parse_json(raw: str | None, fallback):
    try:
        return json.loads(raw or "")
    except Exception:  # noqa: BLE001
        return fallback


def parse_pdf_page_count(path: Path) -> int:
    if PdfReader is None:
        return 1
    try:
        return max(1, len(PdfReader(str(path)).pages))
    except Exception:  # noqa: BLE001
        return 1


def read_selected_profiles() -> list[str]:
    value = read_setting("selected_profiles")
    parsed = parse_json(value, [])
    if not isinstance(parsed, list):
        return []
    return [profile for profile in parsed if profile in INDUSTRY_PROFILES]


def write_selected_profiles(profiles: list[str]) -> None:
    write_setting("selected_profiles", json.dumps(normalize_profiles(profiles)))


def remote_ip(request: Request) -> str:
    direct = request.client.host if request.client else ""
    if direct in TRUSTED_PROXIES:
        forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
        return forwarded or direct
    return direct


def login_is_locked(address: str) -> int:
    failures, locked_until = LOGIN_FAILURES.get(address, (0, 0))
    now = int(time.time())
    if locked_until <= now:
        if locked_until:
            LOGIN_FAILURES.pop(address, None)
        return 0
    return locked_until - now


def record_login_failure(address: str) -> None:
    failures, locked_until = LOGIN_FAILURES.get(address, (0, 0))
    now = int(time.time())
    if locked_until > now:
        return
    failures += 1
    LOGIN_FAILURES[address] = (failures, now + LOGIN_LOCK_SECONDS if failures >= LOGIN_MAX_FAILURES else 0)


def clear_login_failures(address: str) -> None:
    LOGIN_FAILURES.pop(address, None)


def make_pairing_code() -> str:
    return secrets.token_hex(3).upper()


def next_code_expiry() -> int:
    return int(time.time()) + PAIRING_TTL_SECONDS


def ensure_pairing_code(screen: dict) -> dict:
    now = int(time.time())
    if screen.get("paired_at"):
        return screen
    expires_at = int(screen.get("code_expires_at") or 0)
    if expires_at > now:
        return screen
    screen["code"] = make_pairing_code()
    screen["code_expires_at"] = next_code_expiry()
    with db() as conn:
        conn.execute("UPDATE screens SET code=?, code_expires_at=? WHERE id=?", (screen["code"], screen["code_expires_at"], screen["id"]))
    log_event("system", "regenerate", "pairing_code", screen.get("name"), {"screen_id": screen["id"]})
    return screen


def hotp_token(secret: str, counter: int, digits: int = 6) -> str:
    key = base64.b32decode(secret.upper() + "=" * ((8 - len(secret) % 8) % 8))
    message = counter.to_bytes(8, "big")
    digest = hmac.new(key, message, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = int.from_bytes(digest[offset : offset + 4], "big") & 0x7FFFFFFF
    return str(code % (10**digits)).zfill(digits)


def verify_totp(secret: str, token: str, period: int = 10, window: int = 1) -> bool:
    cleaned = (token or "").strip().replace(" ", "")
    if not cleaned.isdigit():
        return False
    counter = int(time.time() // period)
    return any(hmac.compare_digest(hotp_token(secret, counter + offset), cleaned) for offset in range(-window, window + 1))


def make_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def normalize_brand(value: str) -> str:
    cleaned = (value or "unknown").strip().lower()
    if cleaned not in SCREEN_BRANDS:
        raise HTTPException(400, "Invalid screen brand")
    return cleaned


def normalize_runtime(value: str) -> str:
    cleaned = (value or "browser").strip().lower()
    if cleaned not in SCREEN_RUNTIMES:
        raise HTTPException(400, "Invalid screen runtime")
    return cleaned


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    if TRUSTED_HOSTS:
        host = (request.url.hostname or "").lower()
        if host and host not in TRUSTED_HOSTS and host not in {"127.0.0.1", "localhost"}:
            return PlainTextResponse("Invalid host header", status_code=400)

    response = await call_next(request)
    csp = (
        "default-src 'self'; "
        "img-src 'self' data: blob: https:; "
        "media-src 'self' data: blob: https:; "
        "font-src 'self' data: https://cdnjs.cloudflare.com; "
        "style-src 'self' 'unsafe-inline' https://cdnjs.cloudflare.com; "
        "script-src 'self'; "
        "connect-src 'self' https:; "
        "frame-src 'self' https://www.youtube.com https://www.youtube-nocookie.com https:; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    )
    response.headers["Content-Security-Policy"] = csp
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


def normalize_ip_address(value: str) -> str | None:
    cleaned = (value or "").strip()
    if not cleaned:
        return None
    try:
        return str(ipaddress.ip_address(cleaned))
    except ValueError as exc:
        raise HTTPException(400, f"Invalid IP address: {cleaned}") from exc


def screen_network_reachable(ip_address: str | None) -> tuple[bool, str]:
    if not ip_address:
        return False, "no_ip"
    try:
        normalized = str(ipaddress.ip_address(ip_address))
    except ValueError:
        return False, "invalid_ip"
    now = int(time.time())
    cached = PING_CACHE.get(normalized)
    if cached and now - cached[0] < 20:
        return cached[1], "reachable" if cached[1] else "unreachable"
    try:
        result = run_background_command(
            ["ping", "-n", "1", "-w", "900", normalized],
            capture_output=True,
            text=True,
            check=False,
            timeout=3,
        )
        reachable = result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        reachable = False
    PING_CACHE[normalized] = (now, reachable)
    return reachable, "reachable" if reachable else "unreachable"


def lookup_arp_entry(ip_address: str | None) -> tuple[str | None, str | None]:
    if not ip_address:
        return None, None
    try:
        run_background_command(
            ["ping", "-n", "1", "-w", "700", ip_address],
            capture_output=True,
            text=True,
            check=False,
            timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        result = run_background_command(["arp", "-a", ip_address], capture_output=True, text=True, check=False, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None, None
    for raw_line in result.stdout.splitlines():
        line = raw_line.strip()
        if ip_address not in line:
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        mac_address = parts[1].replace("-", ":").upper()
        vendor = OUI_VENDOR_MAP.get(mac_address[:8])
        return mac_address, vendor
    return None, None


def auto_brand_for(ip_address: str | None, current_brand: str) -> tuple[str | None, str | None, str]:
    mac_address, vendor = lookup_arp_entry(ip_address)
    next_brand = current_brand
    if current_brand == "unknown" and vendor:
        next_brand = VENDOR_BRAND_MAP.get(vendor.lower(), "unknown")
    return mac_address, vendor, next_brand


def discover_network_devices() -> list[dict]:
    devices: dict[str, dict] = {}
    try:
        result = run_background_command(["arp", "-a"], capture_output=True, text=True, check=False, timeout=8)
    except (OSError, subprocess.TimeoutExpired):
        return []
    seen = {row["ip_address"]: row["id"] for row in rows("SELECT id, ip_address FROM screens WHERE ip_address IS NOT NULL AND TRIM(ip_address) <> ''")}
    for raw_line in result.stdout.splitlines():
        line = raw_line.strip()
        parts = line.split()
        if len(parts) < 3:
            continue
        ip_address = parts[0]
        mac_address = parts[1]
        if "." not in ip_address or ip_address.startswith(("224.", "239.", "255.")):
            continue
        if ip_address.endswith(".255") or mac_address.lower() == "ff-ff-ff-ff-ff-ff":
            continue
        devices[ip_address] = {
            "ip_address": ip_address,
            "mac_address": mac_address,
            "vendor_name": OUI_VENDOR_MAP.get(mac_address.replace("-", ":").upper()[:8]),
            "hostname": "",
            "already_added": ip_address in seen,
            "screen_id": seen.get(ip_address),
        }
    return sorted(devices.values(), key=lambda item: tuple(int(part) for part in item["ip_address"].split(".")))


def normalize_source_url(value: str) -> str:
    cleaned = (value or "").strip()
    if not cleaned:
        raise HTTPException(400, "Source URL is required")
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme not in {"http", "https"}:
        raise HTTPException(400, "Only http and https URLs are supported")
    return cleaned


def assert_public_url(value: str) -> str:
    """Reject local/private destinations before the server fetches a remote feed."""
    cleaned = normalize_source_url(value)
    parsed = urllib.parse.urlparse(cleaned)
    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname or hostname in {"localhost", "localhost.localdomain"} or hostname.endswith(".local"):
        raise HTTPException(400, "RSS feeds must use a public hostname")
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(hostname, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)}
    except socket.gaierror as exc:
        raise HTTPException(400, "RSS hostname could not be resolved") from exc
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            raise HTTPException(400, "RSS feeds cannot target private or local network addresses")
    return cleaned


def normalize_layout_mode(value: str) -> str:
    cleaned = (value or "full").strip().lower()
    if cleaned not in {"full", "split-2", "split-4"}:
        raise HTTPException(400, "Invalid layout mode")
    return cleaned


def normalize_fit_mode(value: str) -> str:
    cleaned = (value or "contain").strip().lower()
    if cleaned not in {"contain", "cover"}:
        raise HTTPException(400, "Invalid fit mode")
    return cleaned


def normalize_transition_mode(value: str) -> str:
    cleaned = (value or "fade").strip().lower()
    allowed = {
        "none",
        "fade",
        "slide-left",
        "slide-right",
        "slide-up",
        "slide-down",
        "zoom-in",
        "zoom-out",
        "push",
        "wipe",
        "dissolve",
        "flip",
        "rotate",
        "cube",
        "blur",
        "crossfade",
        "split",
        "circle",
        "curtain",
        "random",
    }
    if cleaned not in allowed:
        raise HTTPException(400, "Invalid transition mode")
    return cleaned


def normalize_transition_modes(value: str) -> list[str]:
    try:
        parsed = json.loads(value or "[]")
    except json.JSONDecodeError as exc:
        raise HTTPException(400, "Invalid transition list") from exc
    if not isinstance(parsed, list):
        raise HTTPException(400, "Transition list must be an array")
    cleaned = []
    for item in parsed:
        cleaned.append(normalize_transition_mode(str(item)))
    deduped = []
    for item in cleaned:
        if item not in deduped:
            deduped.append(item)
    return deduped or ["fade"]


def normalize_sync_mode(value: str) -> str:
    return "synchronized" if str(value or "").strip().lower() == "synchronized" else "independent"


def parse_rss_feed(feed_url: str) -> dict:
    safe_url = assert_public_url(feed_url)

    class PublicRedirectHandler(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, request, response, code, msg, headers, newurl):
            safe_redirect = assert_public_url(newurl)
            return super().redirect_request(request, response, code, msg, headers, safe_redirect)

    request = urllib.request.Request(safe_url, headers={"User-Agent": "OpenMarquee/1.0"})
    try:
        opener = urllib.request.build_opener(PublicRedirectHandler)
        with opener.open(request, timeout=8) as response:
            payload = response.read(2 * 1024 * 1024 + 1)
            if len(payload) > 2 * 1024 * 1024:
                raise HTTPException(413, "RSS feed is larger than the 2 MB limit")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, "Unable to fetch RSS feed") from exc
    try:
        root = ET.fromstring(payload)
    except ET.ParseError as exc:
        raise HTTPException(400, "Invalid RSS or Atom feed") from exc

    title = root.findtext("./channel/title") or root.findtext("./title") or "RSS Feed"
    entries: list[dict] = []
    for item in root.findall("./channel/item")[:8]:
        entries.append(
            {
                "title": (item.findtext("title") or "Untitled item").strip(),
                "summary": (item.findtext("description") or "").strip(),
                "link": (item.findtext("link") or "").strip(),
            }
        )
    if not entries:
        namespace = {"atom": "http://www.w3.org/2005/Atom"}
        for entry in root.findall(".//atom:entry", namespace)[:8]:
            link_node = entry.find("atom:link", namespace)
            entries.append(
                {
                    "title": (entry.findtext("atom:title", default="", namespaces=namespace) or "Untitled item").strip(),
                    "summary": (entry.findtext("atom:summary", default="", namespaces=namespace) or entry.findtext("atom:content", default="", namespaces=namespace) or "").strip(),
                    "link": (link_node.get("href") if link_node is not None else "").strip(),
                }
            )
    return {"title": title.strip(), "items": entries}


@app.get("/")
def admin() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/player")
def player() -> FileResponse:
    return FileResponse(
        STATIC / "player.html",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0", "Pragma": "no-cache"},
    )


@app.get("/api/health")
def health() -> dict:
    return {
        "ok": True,
        "app": "OpenMarquee",
        "version": app.version,
        "started_at": APP_STARTED_AT,
        "uptime_seconds": int(time.time()) - APP_STARTED_AT,
        "database": DB_PATH.exists(),
    }


@app.get("/api/local/displays")
def local_displays(_admin: str = Depends(require_admin)) -> dict:
    if os.name != "nt":
        return {"displays": [], "detection": "Browser picker"}
    script = (
        "Add-Type -AssemblyName System.Windows.Forms;"
        "[System.Windows.Forms.Screen]::AllScreens | ForEach-Object {"
        "[PSCustomObject]@{device=$_.DeviceName;primary=$_.Primary;x=$_.Bounds.X;y=$_.Bounds.Y;"
        "width=$_.Bounds.Width;height=$_.Bounds.Height}} | ConvertTo-Json -Compress"
    )
    try:
        result = run_background_command(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        payload = json.loads(result.stdout.strip() or "[]") if result.returncode == 0 else []
        displays = payload if isinstance(payload, list) else [payload]
    except Exception:  # noqa: BLE001
        displays = []
    return {"displays": displays, "detection": "Windows display configuration"}


@app.get("/api/auth/session")
def auth_session(request: Request) -> dict:
    username = validate_admin_session(request.cookies.get(SESSION_COOKIE), touch=False)
    return {
        "authenticated": bool(username),
        "username": username or ADMIN_USERNAME,
        "is_super_admin": username == SUPER_ADMIN_USERNAME,
        "mfa_enabled": read_setting("mfa_enabled") == "1",
        "license": license_status(),
    }


@app.post("/api/auth/login")
def auth_login(
    response: Response,
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    otp: str = Form(""),
) -> dict:
    address = remote_ip(request)
    locked_for = login_is_locked(address)
    if locked_for:
        raise HTTPException(429, f"Too many failed attempts. Try again in {locked_for // 60 + 1} minutes.")
    cleaned_username = username.strip()
    if cleaned_username.casefold() == SUPER_ADMIN_USERNAME.casefold():
        stored_super_password = read_setting("super_admin_password_hash")
        if not stored_super_password or not verify_password(password, stored_super_password):
            record_login_failure(address)
            log_event("anonymous", "failed_super_login", "auth", SUPER_ADMIN_USERNAME, {"ip": address})
            raise HTTPException(401, "Invalid username or password")
        mfa_enabled = read_setting("mfa_enabled") == "1"
        mfa_secret = read_setting("mfa_secret") or ""
        if mfa_enabled and not verify_totp(mfa_secret, otp):
            record_login_failure(address)
            log_event("anonymous", "failed_mfa", "auth", SUPER_ADMIN_USERNAME, {"ip": address})
            raise HTTPException(401, "Invalid MFA code")
        clear_login_failures(address)
        set_session_cookie(response, SUPER_ADMIN_USERNAME)
        log_event(SUPER_ADMIN_USERNAME, "login", "auth", SUPER_ADMIN_USERNAME, {"ip": address})
        return {"ok": True, "username": SUPER_ADMIN_USERNAME, "is_super_admin": True, "mfa_enabled": mfa_enabled, "license": license_status()}
    if cleaned_username.casefold() != ADMIN_USERNAME.casefold():
        record_login_failure(address)
        log_event("anonymous", "failed_login", "auth", cleaned_username or "unknown", {"ip": address})
        raise HTTPException(401, "Invalid username or password")
    stored_password = read_setting("admin_password_hash")
    if not stored_password or not verify_password(password, stored_password):
        record_login_failure(address)
        log_event(ADMIN_USERNAME, "failed_login", "auth", ADMIN_USERNAME, {"ip": address})
        raise HTTPException(401, "Invalid username or password")
    mfa_enabled = read_setting("mfa_enabled") == "1"
    mfa_secret = read_setting("mfa_secret") or ""
    if mfa_enabled and not verify_totp(mfa_secret, otp):
        record_login_failure(address)
        log_event(ADMIN_USERNAME, "failed_mfa", "auth", ADMIN_USERNAME, {"ip": address})
        raise HTTPException(401, "Invalid MFA code")
    clear_login_failures(address)
    set_session_cookie(response, ADMIN_USERNAME)
    log_event(ADMIN_USERNAME, "login", "auth", ADMIN_USERNAME, {"ip": request.client.host if request.client else None})
    return {"ok": True, "username": ADMIN_USERNAME, "is_super_admin": False, "mfa_enabled": mfa_enabled, "license": license_status()}


@app.post("/api/auth/logout")
def auth_logout(response: Response, request: Request, _admin: str = Depends(require_admin)) -> dict:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        with db() as conn:
            conn.execute("DELETE FROM admin_sessions WHERE token_hash=?", (session_token_hash(token),))
    clear_session_cookie(response)
    log_event(_admin, "logout", "auth", _admin)
    return {"ok": True}


@app.post("/api/auth/touch")
def auth_touch(_admin: str = Depends(require_admin)) -> dict:
    return {"ok": True, "idle_timeout_seconds": SESSION_IDLE_SECONDS}


@app.post("/api/auth/password")
def auth_password_change(
    request: Request,
    current_password: str = Form(...),
    new_password: str = Form(...),
    _admin: str = Depends(require_admin),
) -> dict:
    stored_password = read_setting("admin_password_hash")
    if not stored_password or not verify_password(current_password, stored_password):
        raise HTTPException(400, "Current password is not correct")
    if len(new_password.strip()) < 8:
        raise HTTPException(400, "New password must be at least 8 characters")
    write_setting("admin_password_hash", hash_password(new_password.strip()))
    current_token = request.cookies.get(SESSION_COOKIE)
    current_hash = session_token_hash(current_token) if current_token else ""
    with db() as conn:
        conn.execute("DELETE FROM admin_sessions WHERE token_hash<>?", (current_hash,))
    BOOTSTRAP_PATH.unlink(missing_ok=True)
    log_event(_admin, "change_password", "auth", _admin)
    return {"ok": True}


@app.post("/api/auth/super-password")
def super_password_change(
    request: Request,
    current_password: str = Form(...),
    new_password: str = Form(...),
    _super_admin: str = Depends(require_super_admin),
) -> dict:
    stored_password = read_setting("super_admin_password_hash")
    if not stored_password or not verify_password(current_password, stored_password):
        raise HTTPException(400, "Current super-admin password is not correct")
    if len(new_password.strip()) < 12:
        raise HTTPException(400, "Super-admin password must be at least 12 characters")
    write_setting("super_admin_password_hash", hash_password(new_password.strip()))
    current_token = request.cookies.get(SESSION_COOKIE)
    current_hash = session_token_hash(current_token) if current_token else ""
    with db() as conn:
        conn.execute("DELETE FROM admin_sessions WHERE token_hash<>?", (current_hash,))
    SUPER_BOOTSTRAP_PATH.unlink(missing_ok=True)
    log_event(_super_admin, "change_super_password", "auth", _super_admin)
    return {"ok": True}


@app.post("/api/auth/mfa/setup")
def auth_mfa_setup(_admin: str = Depends(require_admin)) -> dict:
    secret = make_totp_secret()
    write_setting("mfa_secret_pending", secret)
    uri = (
        f"otpauth://totp/OpenMarquee:{urllib.parse.quote(ADMIN_USERNAME)}"
        f"?secret={secret}&issuer=OpenMarquee&algorithm=SHA1&digits=6&period=10"
    )
    return {"secret": secret, "uri": uri, "period_seconds": 10}


@app.post("/api/auth/mfa/enable")
def auth_mfa_enable(otp: str = Form(...), _admin: str = Depends(require_admin)) -> dict:
    secret = read_setting("mfa_secret_pending")
    if not secret or not verify_totp(secret, otp):
        raise HTTPException(400, "Invalid MFA code")
    write_setting("mfa_secret", secret)
    write_setting("mfa_enabled", "1")
    write_setting("mfa_secret_pending", "")
    log_event(_admin, "enable_mfa", "auth", _admin)
    return {"ok": True}


@app.post("/api/auth/mfa/disable")
def auth_mfa_disable(
    password: str = Form(...),
    otp: str = Form(""),
    _admin: str = Depends(require_admin),
) -> dict:
    stored_password = read_setting("admin_password_hash")
    if not stored_password or not verify_password(password, stored_password):
        raise HTTPException(400, "Password is not correct")
    secret = read_setting("mfa_secret") or ""
    if secret and not verify_totp(secret, otp):
        raise HTTPException(400, "Invalid MFA code")
    write_setting("mfa_enabled", "0")
    write_setting("mfa_secret", "")
    write_setting("mfa_secret_pending", "")
    log_event(_admin, "disable_mfa", "auth", _admin)
    return {"ok": True}


@app.get("/api/license/status")
def get_license_status(_admin: str = Depends(require_admin)) -> dict:
    return license_status()


@app.post("/api/license/generate")
def generate_license(
    request: Request,
    duration: str = Form(...),
    customer: str = Form("OpenMarquee customer"),
    _super_admin: str = Depends(require_super_admin),
) -> dict:
    if license_provider_enabled():
        raise HTTPException(409, "Generate this product license in the CyberOly License Hub, then activate it here.")
    durations = {
        "2m": ("2 months", 62 * 24 * 60 * 60),
        "6m": ("6 months", 183 * 24 * 60 * 60),
        "1y": ("1 year", 366 * 24 * 60 * 60),
    }
    if duration not in durations:
        raise HTTPException(400, "Choose 2 months, 6 months, or 1 year")
    now = int(time.time())
    label, seconds = durations[duration]
    payload = {
        "product": "OpenMarquee",
        "instance_id": read_setting("license_instance_id"),
        "customer": customer.strip()[:120] or "OpenMarquee customer",
        "plan": label,
        "duration": duration,
        "issued_at": now,
        "expires_at": now + seconds,
        "generated_by": SUPER_ADMIN_USERNAME,
    }
    license_key = sign_license(payload)
    log_event(_super_admin, "generate_license", "license", payload["plan"], {"ip": remote_ip(request), "expires_at": payload["expires_at"]})
    return {"ok": True, "license_key": license_key, "license": payload, "status": license_status()}


@app.post("/api/license/activate")
def activate_license(
    request: Request,
    license_key: str = Form(...),
    _super_admin: str = Depends(require_super_admin),
) -> dict:
    remote_payload = None
    if license_provider_enabled():
        try:
            remote_payload = normalize_remote_license(license_provider_request(LICENSE_PROVIDER_ACTIVATE_PATH, license_provider_payload(license_key)))
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(502, f"Live license provider could not activate this key: {str(exc)[:180]}") from exc
        if not remote_payload.get("valid"):
            raise HTTPException(400, "The live license provider rejected this license")
        payload = remote_payload
    else:
        payload = parse_license_key(license_key)
        if int(payload.get("expires_at") or 0) <= int(time.time()):
            raise HTTPException(400, "License key is already expired")
    write_setting("license_key", license_key.strip())
    if remote_payload:
        write_setting("license_remote_json", json.dumps(remote_payload))
        write_setting("license_remote_checked_at", str(int(time.time())))
        write_setting("license_remote_error", "")
    log_event(_super_admin, "activate_license", "license", payload.get("plan") or "License", {"ip": remote_ip(request), "expires_at": payload.get("expires_at")})
    return {"ok": True, "status": license_status(force_remote=True)}


@app.post("/api/license/sync")
def sync_license(request: Request, _super_admin: str = Depends(require_super_admin)) -> dict:
    if not license_provider_enabled():
        return {"ok": True, "status": license_status(), "message": "Live provider is not configured; using offline license validation."}
    status = license_status(force_remote=True)
    log_event(_super_admin, "sync_license", "license", status.get("mode"), {"ip": remote_ip(request), "provider": status.get("provider")})
    return {"ok": True, "status": status}


@app.post("/api/license/heartbeat")
def license_heartbeat(request: Request, _admin: str = Depends(require_admin)) -> dict:
    """Refresh the installation registration and cached provider status on demand."""
    status = license_status(force_remote=True)
    provider = status.get("provider") or {}
    log_event(_admin, "license_heartbeat", "license", status.get("mode"), {
        "ip": remote_ip(request),
        "online": bool(provider.get("online")),
        "instance_id": status.get("instance_id"),
    })
    return {
        "ok": True,
        "status": status,
        "registered": bool(provider.get("online")),
        "message": "Installation heartbeat sent" if provider.get("online") else "Provider unavailable; offline status retained",
    }


@app.get("/api/dashboard")
def dashboard(_admin: str = Depends(require_admin)) -> dict:
    folders = rows("SELECT * FROM media_folders ORDER BY LOWER(name)")
    media = rows("SELECT * FROM media ORDER BY created_at DESC")
    playlists = rows("SELECT * FROM playlists ORDER BY created_at DESC")
    screens = rows("SELECT * FROM screens ORDER BY created_at DESC")
    recent_logs = rows("SELECT * FROM activity_logs ORDER BY created_at DESC LIMIT 30")
    presence_rows = rows("SELECT * FROM player_presence")
    presence_by_screen: dict[int, list[dict]] = {}
    now = int(time.time())
    for row in presence_rows:
        if now - int(row.get("last_seen") or 0) > 180:
            continue
        presence_by_screen.setdefault(int(row["screen_id"]), []).append(row)
    for playlist in playlists:
        playlist["items"] = json.loads(playlist["items"])
        playlist["transition_modes"] = normalize_transition_modes(playlist.get("transition_modes") or json.dumps([playlist.get("transition_mode") or "fade"]))
        playlist["sync_mode"] = normalize_sync_mode(playlist.get("sync_mode"))
    folder_lookup = {folder["id"]: folder for folder in folders}
    for item in media:
        item["metadata"] = json.loads(item.get("metadata") or "{}")
        item["folder"] = folder_lookup.get(item.get("folder_id"))
    for screen in screens:
        screen = ensure_pairing_code(screen)
        screen["online"] = bool(screen["last_seen"] and now - screen["last_seen"] < 90)
        screen["player_status"] = "connected" if screen["online"] else "waiting"
        screen["player_status_label"] = "Player connected" if screen["online"] else "Player not connected"
        reachable, network_status = screen_network_reachable(screen.get("ip_address"))
        live_mac, live_vendor, auto_brand = auto_brand_for(screen.get("ip_address"), screen.get("brand") or "unknown")
        screen["mac_address"] = live_mac or screen.get("mac_address")
        screen["vendor_name"] = live_vendor or screen.get("vendor_name")
        if (screen.get("brand") or "unknown") == "unknown" and auto_brand != "unknown":
            screen["brand"] = auto_brand
        screen["reachable"] = reachable
        screen["network_status"] = network_status
        screen["network_status_label"] = {
            "reachable": "Reachable on network",
            "unreachable": "No ping response",
            "invalid_ip": "Invalid IP address",
            "no_ip": "No IP saved",
        }[network_status]
        screen["pairing_expires_in"] = max(0, int(screen.get("code_expires_at") or 0) - now) if not screen.get("paired_at") else None
        screen["connected_instances"] = len(presence_by_screen.get(int(screen["id"]), []))
        screen["profile"] = normalize_profile(screen.get("profile") or "") or None
    for entry in recent_logs:
        entry["details"] = json.loads(entry.get("details") or "{}")
    selected_profiles = read_selected_profiles()
    reports = {
        "playback": {
            "assigned_screens": sum(1 for screen in screens if screen.get("playlist_id")),
            "idle_screens": sum(1 for screen in screens if not screen.get("playlist_id")),
            "online_screens": sum(1 for screen in screens if screen.get("online")),
        },
        "devices": {
            "total": len(screens),
            "reachable": sum(1 for screen in screens if screen.get("reachable")),
            "offline": sum(1 for screen in screens if not screen.get("online")),
        },
        "content": {
            "total_media": len(media),
            "folders": len(folders),
            "text_assets": sum(1 for item in media if item.get("kind") == "text"),
            "countdowns": sum(1 for item in media if item.get("kind") == "countdown"),
            "remote_sources": sum(1 for item in media if item.get("source_url")),
        },
        "pairing": {
            "active_codes": sum(1 for screen in screens if screen.get("paired_at")),
            "live_instances": sum(screen.get("connected_instances", 0) for screen in screens),
            "single_instance_codes": sum(1 for screen in screens if screen.get("connected_instances", 0) == 1),
            "shared_codes": sum(1 for screen in screens if screen.get("connected_instances", 0) > 1),
        },
        "network": {
            "lan_ready": True,
            "cloud_ready": True,
            "internet_required_for_local_media": False,
            "internet_required_for_remote_urls": True,
        },
        "security": {
            "failed_logins": sum(1 for entry in recent_logs if entry["action"] in {"failed_login", "failed_mfa"}),
            "recent_logins": sum(1 for entry in recent_logs if entry["action"] == "login"),
        },
    }
    settings = {
        "selected_profiles": selected_profiles,
        "profiles_configured": bool(selected_profiles),
        "license": license_status(),
        "super_admin": SUPER_ADMIN_USERNAME,
        "server_port": int(read_setting("server_port") or os.getenv("OPENMARQUEE_PORT", "8787")),
    }
    return {"media": media, "folders": folders, "playlists": playlists, "screens": screens, "logs": recent_logs, "reports": reports, "settings": settings}


def convert_office_to_pdf(source: Path, destination: Path) -> None:
    suffix = source.suffix.lower()
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if soffice:
        result = run_background_command(
            [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(destination.parent), str(source)],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        generated = destination.parent / f"{source.stem}.pdf"
        if result.returncode == 0 and generated.exists():
            generated.replace(destination)
            return

    if os.name == "nt":
        source_ps = str(source.resolve()).replace("'", "''")
        destination_ps = str(destination.resolve()).replace("'", "''")
        if suffix in {".ppt", ".pptx", ".pps", ".ppsx"}:
            script = (
                "$app=New-Object -ComObject PowerPoint.Application;$app.AutomationSecurity=3;"
                "$app.Visible=-1;"
                f"$doc=$app.Presentations.Open('{source_ps}',-1,0,0);"
                f"$doc.SaveAs('{destination_ps}',32);"
                "$doc.Close();$app.Quit()"
            )
        elif suffix in {".doc", ".docx", ".rtf"}:
            script = (
                "$app=New-Object -ComObject Word.Application;$app.Visible=$false;$app.AutomationSecurity=3;"
                f"$doc=$app.Documents.Open('{source_ps}',0,$true);"
                f"$doc.SaveAs([ref]'{destination_ps}',[ref]17);"
                "$doc.Close();$app.Quit()"
            )
        elif suffix in {".xls", ".xlsx", ".xlsm"}:
            script = (
                "$app=New-Object -ComObject Excel.Application;$app.Visible=$false;$app.DisplayAlerts=$false;$app.AutomationSecurity=3;"
                f"$doc=$app.Workbooks.Open('{source_ps}',0,$true);"
                f"$doc.ExportAsFixedFormat(0,'{destination_ps}');"
                "$doc.Close($false);$app.Quit()"
            )
        else:
            script = ""
        if script:
            result = run_background_command(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            if result.returncode == 0 and destination.exists():
                return
    raise HTTPException(400, "This Office file could not be converted. Install Microsoft Office or LibreOffice on the OpenMarquee server.")


def save_upload_limited(file: UploadFile, destination: Path) -> int:
    total = 0
    try:
        with destination.open("wb") as output:
            while True:
                chunk = file.file.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_UPLOAD_BYTES:
                    raise HTTPException(413, f"File is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit")
                output.write(chunk)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    return total


@app.post("/api/media")
def upload_media(folder_id: int = Form(0), file: UploadFile = File(...), _admin: str = Depends(require_admin)) -> dict:
    content_type = file.content_type or mimetypes.guess_type(file.filename or "")[0] or ""
    suffix = Path(file.filename or "upload").suffix.lower()
    office_suffixes = {".ppt", ".pptx", ".pps", ".ppsx", ".doc", ".docx", ".rtf", ".xls", ".xlsx", ".xlsm"}
    if content_type.startswith("image/"):
        kind = "image"
    elif content_type.startswith("video/"):
        kind = "video"
    elif content_type == "application/pdf":
        kind = "pdf"
    elif content_type.startswith("audio/"):
        kind = "audio"
    elif content_type == "text/html":
        kind = "html"
    elif suffix in office_suffixes:
        kind = "office"
    else:
        raise HTTPException(400, "Supported uploads: images, videos, PDF, PowerPoint, Word, Excel, audio, and HTML.")
    filename = f"{secrets.token_hex(12)}{suffix}"
    destination = UPLOADS / filename
    uploaded_size = save_upload_limited(file, destination)
    if kind == "office":
        pdf_filename = f"{secrets.token_hex(12)}.pdf"
        pdf_destination = UPLOADS / pdf_filename
        try:
            convert_office_to_pdf(destination, pdf_destination)
        finally:
            destination.unlink(missing_ok=True)
        destination = pdf_destination
        filename = pdf_filename
        kind = "pdf"

    chosen_folder_id = folder_id or None
    metadata = {}
    if kind == "pdf":
        metadata["page_count"] = parse_pdf_page_count(destination)
        metadata["slide_interval"] = 10
    with db() as conn:
        cursor = conn.execute(
            "INSERT INTO media(name, filename, kind, size, folder_id, source_url, metadata, created_at) VALUES(?,?,?,?,?,?,?,?)",
            (file.filename or filename, filename, kind, uploaded_size, chosen_folder_id, None, json.dumps(metadata), int(time.time())),
        )
        media_id = cursor.lastrowid
    log_event(_admin, "upload", "media", file.filename or filename, {"media_id": media_id, "kind": kind})
    return {"id": media_id, "name": file.filename, "filename": filename, "kind": kind}


@app.post("/api/library/url")
def create_url_media(
    name: str = Form(...),
    kind: str = Form(...),
    source_url: str = Form(...),
    folder_id: int = Form(0),
    page_count: int = Form(1),
    slide_interval: int = Form(10),
    _admin: str = Depends(require_admin),
) -> dict:
    cleaned_kind = kind.strip().lower()
    if cleaned_kind not in URL_MEDIA_KINDS:
        raise HTTPException(400, "Unsupported source type")
    normalized_url = normalize_source_url(source_url)
    filename = f"url-{secrets.token_hex(8)}"
    metadata = {}
    if cleaned_kind in {"pdf", "powerpoint"}:
        metadata["page_count"] = max(1, min(500, int(page_count or 1)))
        metadata["slide_interval"] = max(2, min(300, int(slide_interval or 10)))
        metadata["office_embed"] = cleaned_kind == "powerpoint"
    with db() as conn:
        cursor = conn.execute(
            "INSERT INTO media(name, filename, kind, size, folder_id, source_url, metadata, created_at) VALUES(?,?,?,?,?,?,?,?)",
            (name.strip() or cleaned_kind.title(), filename, cleaned_kind, 0, folder_id or None, normalized_url, json.dumps(metadata), int(time.time())),
        )
        media_id = cursor.lastrowid
    log_event(_admin, "create_source", "media", name.strip() or cleaned_kind.title(), {"media_id": media_id, "kind": cleaned_kind})
    return {"id": media_id, "name": name, "filename": filename, "kind": cleaned_kind, "source_url": normalized_url}


@app.post("/api/library/text")
def create_text_media(
    name: str = Form(""),
    text: str = Form(...),
    body: str = Form(""),
    badge: str = Form(""),
    folder_id: int = Form(0),
    animation: str = Form("fade"),
    theme: str = Form("midnight"),
    font_family: str = Form("clean"),
    font_scale: int = Form(100),
    background: str = Form("#13261f"),
    foreground: str = Form("#ffffff"),
    accent: str = Form("#ffe082"),
    align: str = Form("center"),
    text_case: str = Form("none"),
    _admin: str = Depends(require_admin),
) -> dict:
    cleaned_text = text.strip()
    if not cleaned_text:
        raise HTTPException(400, "Text content is required")
    metadata = {
        "text": cleaned_text,
        "body": body.strip(),
        "badge": badge.strip(),
        "animation": normalize_text_animation(animation),
        "theme": normalize_text_theme(theme),
        "font_family": normalize_text_font(font_family),
        "font_scale": max(70, min(160, int(font_scale or 100))),
        "background": background.strip() or "#13261f",
        "foreground": foreground.strip() or "#ffffff",
        "accent": accent.strip() or "#ffe082",
        "align": normalize_text_align(align),
        "text_case": normalize_text_case(text_case),
    }
    effective_name = name.strip() or "Text slide"
    filename = f"text-{secrets.token_hex(8)}.json"
    with db() as conn:
        cursor = conn.execute(
            "INSERT INTO media(name, filename, kind, size, folder_id, source_url, metadata, created_at) VALUES(?,?,?,?,?,?,?,?)",
            (effective_name, filename, "text", len(cleaned_text.encode("utf-8")), folder_id or None, None, json.dumps(metadata), int(time.time())),
        )
        media_id = cursor.lastrowid
    log_event(_admin, "create_text", "media", effective_name, {"media_id": media_id})
    return {"id": media_id, "name": effective_name, "filename": filename, "kind": "text", "metadata": metadata}


@app.post("/api/library/countdown")
def create_countdown_media(
    name: str = Form(...),
    target_at: str = Form(...),
    badge: str = Form("Live countdown"),
    message: str = Form("The event is about to begin"),
    complete_message: str = Form("Starting now"),
    folder_id: int = Form(0),
    theme: str = Form("royal"),
    style: str = Form("flip"),
    background: str = Form("#13261f"),
    foreground: str = Form("#ffffff"),
    accent: str = Form("#7bd6ff"),
    _admin: str = Depends(require_admin),
) -> dict:
    cleaned_target = target_at.strip()
    if not cleaned_target:
        raise HTTPException(400, "Countdown target time is required")
    metadata = {
        "target_at": cleaned_target,
        "badge": badge.strip() or "Live countdown",
        "message": message.strip() or "The event is about to begin",
        "complete_message": complete_message.strip() or "Starting now",
        "theme": normalize_text_theme(theme),
        "style": (style.strip().lower() or "flip"),
        "background": background.strip() or "#13261f",
        "foreground": foreground.strip() or "#ffffff",
        "accent": accent.strip() or "#7bd6ff",
    }
    filename = f"countdown-{secrets.token_hex(8)}.json"
    with db() as conn:
        cursor = conn.execute(
            "INSERT INTO media(name, filename, kind, size, folder_id, source_url, metadata, created_at) VALUES(?,?,?,?,?,?,?,?)",
            (name.strip() or "Countdown", filename, "countdown", len(cleaned_target.encode("utf-8")), folder_id or None, None, json.dumps(metadata), int(time.time())),
        )
        media_id = cursor.lastrowid
    log_event(_admin, "create_countdown", "media", name.strip() or "Countdown", {"media_id": media_id})
    return {"id": media_id, "name": name, "filename": filename, "kind": "countdown", "metadata": metadata}


@app.put("/api/media/{media_id}/rich")
def update_rich_media(
    media_id: int,
    name: str = Form(""),
    text: str = Form(""),
    body: str = Form(""),
    badge: str = Form(""),
    target_at: str = Form(""),
    message: str = Form(""),
    complete_message: str = Form(""),
    folder_id: int = Form(0),
    animation: str = Form("fade"),
    theme: str = Form("midnight"),
    font_family: str = Form("clean"),
    font_scale: int = Form(100),
    background: str = Form("#13261f"),
    foreground: str = Form("#ffffff"),
    accent: str = Form("#ffe082"),
    align: str = Form("center"),
    text_case: str = Form("none"),
    style: str = Form("flip"),
    _admin: str = Depends(require_admin),
) -> dict:
    result = rows("SELECT kind FROM media WHERE id=?", (media_id,))
    if not result:
        raise HTTPException(404, "Media not found")
    kind = result[0]["kind"]
    if kind == "text":
        cleaned_text = text.strip()
        if not cleaned_text:
            raise HTTPException(400, "Text content is required")
        metadata = {
            "text": cleaned_text,
            "body": body.strip(),
            "badge": badge.strip(),
            "animation": normalize_text_animation(animation),
            "theme": normalize_text_theme(theme),
            "font_family": normalize_text_font(font_family),
            "font_scale": max(70, min(160, int(font_scale or 100))),
            "background": background.strip() or "#13261f",
            "foreground": foreground.strip() or "#ffffff",
            "accent": accent.strip() or "#ffe082",
            "align": normalize_text_align(align),
            "text_case": normalize_text_case(text_case),
        }
        size = len(cleaned_text.encode("utf-8"))
    elif kind == "countdown":
        cleaned_target = target_at.strip()
        if not cleaned_target:
            raise HTTPException(400, "Countdown target time is required")
        metadata = {
            "target_at": cleaned_target,
            "badge": badge.strip() or "Live countdown",
            "message": message.strip() or "The event is about to begin",
            "complete_message": complete_message.strip() or "Starting now",
            "theme": normalize_text_theme(theme),
            "style": style.strip().lower() or "flip",
            "background": background.strip() or "#13261f",
            "foreground": foreground.strip() or "#ffffff",
            "accent": accent.strip() or "#7bd6ff",
        }
        size = len(cleaned_target.encode("utf-8"))
    else:
        raise HTTPException(400, "Only text and countdown media can be edited here")
    with db() as conn:
        cursor = conn.execute(
            "UPDATE media SET name=?, folder_id=?, metadata=?, size=? WHERE id=?",
            (name.strip() or kind.title(), folder_id or None, json.dumps(metadata), size, media_id),
        )
        if cursor.rowcount == 0:
            raise HTTPException(404, "Media not found")
    log_event(_admin, "update_rich_media", "media", name.strip() or kind.title(), {"media_id": media_id, "kind": kind})
    return {"ok": True, "kind": kind, "metadata": metadata}


@app.post("/api/folders")
def create_folder(name: str = Form(...), _admin: str = Depends(require_admin)) -> dict:
    cleaned_name = name.strip()
    if not cleaned_name:
        raise HTTPException(400, "Folder name is required")
    try:
        with db() as conn:
            cursor = conn.execute("INSERT INTO media_folders(name, created_at) VALUES(?, ?)", (cleaned_name, int(time.time())))
            folder_id = cursor.lastrowid
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, "A folder with this name already exists") from exc
    log_event(_admin, "create", "folder", cleaned_name, {"folder_id": folder_id})
    return {"id": folder_id, "name": cleaned_name}


@app.put("/api/folders/{folder_id}")
def rename_folder(folder_id: int, name: str = Form(...), _admin: str = Depends(require_admin)) -> dict:
    cleaned_name = name.strip()
    if not cleaned_name:
        raise HTTPException(400, "Folder name is required")
    try:
        with db() as conn:
            cursor = conn.execute("UPDATE media_folders SET name=? WHERE id=?", (cleaned_name, folder_id))
            if cursor.rowcount == 0:
                raise HTTPException(404, "Folder not found")
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, "A folder with this name already exists") from exc
    log_event(_admin, "rename", "folder", cleaned_name, {"folder_id": folder_id})
    return {"ok": True, "name": cleaned_name}


@app.delete("/api/folders/{folder_id}")
def delete_folder(folder_id: int, _admin: str = Depends(require_admin)) -> dict:
    folder_rows = rows("SELECT name FROM media_folders WHERE id=?", (folder_id,))
    if not folder_rows:
        raise HTTPException(404, "Folder not found")
    with db() as conn:
        conn.execute("UPDATE media SET folder_id=NULL WHERE folder_id=?", (folder_id,))
        conn.execute("DELETE FROM media_folders WHERE id=?", (folder_id,))
    log_event(_admin, "delete", "folder", folder_rows[0]["name"], {"folder_id": folder_id})
    return {"ok": True, "moved_to_unfiled": True}


@app.post("/api/settings/profiles")
def update_profiles_setting(profiles: str = Form("[]"), _admin: str = Depends(require_admin)) -> dict:
    parsed = parse_json(profiles, [])
    if not isinstance(parsed, list):
        raise HTTPException(400, "Profiles must be a JSON array")
    cleaned = normalize_profiles([str(item) for item in parsed])
    if not cleaned:
        raise HTTPException(400, "Choose at least one deployment profile")
    write_selected_profiles(cleaned)
    log_event(_admin, "update_profiles", "settings", "deployment_profiles", {"profiles": cleaned})
    return {"ok": True, "selected_profiles": cleaned}


@app.put("/api/media/{media_id}/folder")
def update_media_folder(media_id: int, folder_id: int = Form(0), _admin: str = Depends(require_admin)) -> dict:
    if folder_id:
        require_existing_ids("media_folders", [folder_id], "folder")
    with db() as conn:
        cursor = conn.execute("UPDATE media SET folder_id=? WHERE id=?", (folder_id or None, media_id))
        if cursor.rowcount == 0:
            raise HTTPException(404, "Media not found")
    log_event(_admin, "move", "media", f"media:{media_id}", {"folder_id": folder_id or None})
    return {"ok": True}


@app.put("/api/media/{media_id}/name")
def rename_media(media_id: int, name: str = Form(...), _admin: str = Depends(require_admin)) -> dict:
    cleaned_name = name.strip()
    if not cleaned_name:
        raise HTTPException(400, "Media name is required")
    with db() as conn:
        cursor = conn.execute("UPDATE media SET name=? WHERE id=?", (cleaned_name, media_id))
        if cursor.rowcount == 0:
            raise HTTPException(404, "Media not found")
    log_event(_admin, "rename", "media", cleaned_name, {"media_id": media_id})
    return {"ok": True, "name": cleaned_name}


@app.delete("/api/media/{media_id}")
async def delete_media(media_id: int, _admin: str = Depends(require_admin)) -> dict:
    result = rows("SELECT filename, source_url, name FROM media WHERE id=?", (media_id,))
    if not result:
        raise HTTPException(404, "Media not found")
    if not result[0]["source_url"]:
        (UPLOADS / result[0]["filename"]).unlink(missing_ok=True)
    affected_screen_ids = {int(row["id"]) for row in rows("SELECT id FROM screens WHERE override_media_id=?", (media_id,))}
    playlist_updates: list[tuple[str, int]] = []
    for playlist in rows("SELECT id, items FROM playlists"):
        configured = parse_json(playlist.get("items"), [])
        filtered = [item for item in configured if int(item.get("media_id") or 0) != media_id]
        if len(filtered) != len(configured):
            playlist_updates.append((json.dumps(filtered), int(playlist["id"])))
            affected_screen_ids.update(int(row["id"]) for row in rows("SELECT id FROM screens WHERE playlist_id=?", (playlist["id"],)))
    with db() as conn:
        conn.execute("UPDATE screens SET override_media_id=NULL WHERE override_media_id=?", (media_id,))
        if playlist_updates:
            conn.executemany("UPDATE playlists SET items=? WHERE id=?", playlist_updates)
        conn.execute("DELETE FROM media WHERE id=?", (media_id,))
    log_event(_admin, "delete", "media", result[0]["name"], {"media_id": media_id})
    await LIVE_SHARE.refresh_screens(sorted(affected_screen_ids))
    return {"ok": True}


@app.post("/api/playlists")
def create_playlist(
    name: str = Form(...),
    items: str = Form("[]"),
    layout_mode: str = Form("full"),
    fit_mode: str = Form("contain"),
    transition_mode: str = Form("fade"),
    transition_modes: str = Form('["fade"]'),
    sync_mode: str = Form("independent"),
    _admin: str = Depends(require_admin),
) -> dict:
    try:
        parsed = json.loads(items)
    except json.JSONDecodeError as exc:
        raise HTTPException(400, "Invalid playlist") from exc
    cleaned: list[dict] = []
    for item in parsed:
        media_id = int(item.get("media_id") or 0)
        duration = max(2, int(item.get("duration") or 10))
        if media_id:
            cleaned.append({"media_id": media_id, "duration": duration})
    validate_playlist_items(cleaned)
    cleaned_layout = normalize_layout_mode(layout_mode)
    cleaned_fit = normalize_fit_mode(fit_mode)
    cleaned_transition = normalize_transition_mode(transition_mode)
    cleaned_transitions = normalize_transition_modes(transition_modes)
    cleaned_sync = normalize_sync_mode(sync_mode)
    with db() as conn:
        cursor = conn.execute(
            "INSERT INTO playlists(name, items, layout_mode, fit_mode, transition_mode, transition_modes, sync_mode, created_at) VALUES(?,?,?,?,?,?,?,?)",
            (
                name.strip() or "Untitled playlist",
                json.dumps(cleaned),
                cleaned_layout,
                cleaned_fit,
                cleaned_transition,
                json.dumps(cleaned_transitions),
                cleaned_sync,
                int(time.time()),
            ),
        )
    log_event(_admin, "create", "playlist", name.strip() or "Untitled playlist", {"playlist_id": cursor.lastrowid, "items": len(cleaned)})
    return {"id": cursor.lastrowid}


@app.put("/api/playlists/{playlist_id}")
async def update_playlist(
    playlist_id: int,
    name: str = Form(...),
    items: str = Form("[]"),
    layout_mode: str = Form("full"),
    fit_mode: str = Form("contain"),
    transition_mode: str = Form("fade"),
    transition_modes: str = Form('["fade"]'),
    sync_mode: str = Form("independent"),
    _admin: str = Depends(require_admin),
) -> dict:
    try:
        parsed = json.loads(items)
    except json.JSONDecodeError as exc:
        raise HTTPException(400, "Invalid playlist") from exc
    cleaned_layout = normalize_layout_mode(layout_mode)
    cleaned_fit = normalize_fit_mode(fit_mode)
    cleaned_transition = normalize_transition_mode(transition_mode)
    cleaned_transitions = normalize_transition_modes(transition_modes)
    cleaned_sync = normalize_sync_mode(sync_mode)
    cleaned: list[dict] = []
    for item in parsed:
        media_id = int(item.get("media_id") or 0)
        duration = max(2, int(item.get("duration") or 10))
        if media_id:
            cleaned.append({"media_id": media_id, "duration": duration})
    validate_playlist_items(cleaned)
    with db() as conn:
        cursor = conn.execute(
            "UPDATE playlists SET name=?, items=?, layout_mode=?, fit_mode=?, transition_mode=?, transition_modes=?, sync_mode=? WHERE id=?",
            (
                name.strip() or "Untitled playlist",
                json.dumps(cleaned),
                cleaned_layout,
                cleaned_fit,
                cleaned_transition,
                json.dumps(cleaned_transitions),
                cleaned_sync,
                playlist_id,
            ),
        )
        if cursor.rowcount == 0:
            raise HTTPException(404, "Playlist not found")
    log_event(_admin, "update", "playlist", name.strip() or "Untitled playlist", {"playlist_id": playlist_id, "items": len(cleaned)})
    assigned_screen_ids = [int(row["id"]) for row in rows("SELECT id FROM screens WHERE playlist_id=?", (playlist_id,))]
    await LIVE_SHARE.refresh_screens(assigned_screen_ids)
    return {"ok": True}


@app.delete("/api/playlists/{playlist_id}")
async def delete_playlist(playlist_id: int, _admin: str = Depends(require_admin)) -> dict:
    playlist_rows = rows("SELECT name FROM playlists WHERE id=?", (playlist_id,))
    if not playlist_rows:
        raise HTTPException(404, "Playlist not found")
    assigned_screen_ids = [int(row["id"]) for row in rows("SELECT id FROM screens WHERE playlist_id=?", (playlist_id,))]
    with db() as conn:
        conn.execute("UPDATE screens SET playlist_id=NULL WHERE playlist_id=?", (playlist_id,))
        cursor = conn.execute("DELETE FROM playlists WHERE id=?", (playlist_id,))
    log_event(_admin, "delete", "playlist", playlist_rows[0]["name"], {"playlist_id": playlist_id})
    await LIVE_SHARE.refresh_screens(assigned_screen_ids)
    return {"ok": True}


@app.post("/api/screens")
def create_screen(
    name: str = Form(...),
    orientation: str = Form("landscape"),
    brand: str = Form("unknown"),
    model: str = Form(""),
    runtime: str = Form("browser"),
    profile: str = Form(""),
    ip_address: str = Form(""),
    notes: str = Form(""),
    max_players: int = Form(1),
    _admin: str = Depends(require_admin),
) -> dict:
    code = secrets.token_hex(3).upper()
    normalized_ip = normalize_ip_address(ip_address)
    cleaned_brand = normalize_brand(brand)
    cleaned_runtime = normalize_runtime(runtime)
    cleaned_profile = normalize_profile(profile)
    cleaned_max_players = max(0, min(999, int(max_players or 1)))
    mac_address, vendor_name, cleaned_brand = auto_brand_for(normalized_ip, cleaned_brand)
    with db() as conn:
        cursor = conn.execute(
            "INSERT INTO screens(name, code, orientation, brand, model, runtime, ip_address, mac_address, vendor_name, profile, notes, max_players, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                name.strip() or "New screen",
                code,
                orientation,
                cleaned_brand,
                model.strip() or None,
                cleaned_runtime,
                normalized_ip,
                mac_address,
                vendor_name,
                cleaned_profile,
                notes.strip() or None,
                cleaned_max_players,
                int(time.time()),
            ),
        )
        conn.execute("UPDATE screens SET code_expires_at=? WHERE id=?", (next_code_expiry(), cursor.lastrowid))
    log_event(_admin, "create", "screen", name.strip() or "New screen", {"screen_id": cursor.lastrowid})
    return {"id": cursor.lastrowid, "code": code}


@app.get("/api/network/discover")
def network_discover(_admin: str = Depends(require_admin)) -> dict:
    return {"devices": discover_network_devices()}


@app.post("/api/screens/{screen_id}/regenerate-code")
def regenerate_pairing_code(screen_id: int, _admin: str = Depends(require_admin)) -> dict:
    next_code = make_pairing_code()
    expires_at = next_code_expiry()
    with db() as conn:
        conn.execute("DELETE FROM player_presence WHERE screen_id=?", (screen_id,))
        cursor = conn.execute("UPDATE screens SET code=?, paired_at=NULL, code_expires_at=? WHERE id=?", (next_code, expires_at, screen_id))
        if cursor.rowcount == 0:
            raise HTTPException(404, "Screen not found")
    log_event(_admin, "regenerate", "pairing_code", f"screen:{screen_id}", {"screen_id": screen_id})
    return {"ok": True, "code": next_code, "expires_at": expires_at}


@app.post("/api/screens/assign-many")
async def assign_many_screens(payload: dict, _admin: str = Depends(require_admin)) -> dict:
    screen_ids = require_existing_ids("screens", payload.get("screen_ids", []), "screen")
    playlist_id = int(payload.get("playlist_id") or 0)
    if not playlist_id:
        raise HTTPException(400, "Choose a playlist")
    require_existing_ids("playlists", [playlist_id], "playlist")
    with db() as conn:
        conn.executemany(
            "UPDATE screens SET playlist_id=?, override_media_id=NULL WHERE id=?",
            [(playlist_id, screen_id) for screen_id in screen_ids],
        )
    log_event(_admin, "assign_many", "screen", f"{len(screen_ids)} screens", {"playlist_id": playlist_id, "screen_ids": screen_ids})
    await LIVE_SHARE.refresh_screens(screen_ids)
    return {"ok": True, "updated": len(screen_ids)}


@app.post("/api/screens/{screen_id}/assign")
async def assign_playlist(screen_id: int, playlist_id: int = Form(...), _admin: str = Depends(require_admin)) -> dict:
    require_existing_ids("screens", [screen_id], "screen")
    require_existing_ids("playlists", [playlist_id], "playlist")
    with db() as conn:
        conn.execute("UPDATE screens SET playlist_id=?, override_media_id=NULL WHERE id=?", (playlist_id, screen_id))
    log_event(_admin, "assign", "screen", f"screen:{screen_id}", {"playlist_id": playlist_id})
    await LIVE_SHARE.refresh_screens([screen_id])
    return {"ok": True}


@app.post("/api/screens/stop-many")
async def stop_many_screens(payload: dict, _admin: str = Depends(require_admin)) -> dict:
    screen_ids = require_existing_ids("screens", payload.get("screen_ids", []), "screen")
    with db() as conn:
        conn.executemany("UPDATE screens SET playlist_id=NULL, override_media_id=NULL WHERE id=?", [(screen_id,) for screen_id in screen_ids])
    log_event(_admin, "stop_many", "screen", f"{len(screen_ids)} screens", {"screen_ids": screen_ids})
    await LIVE_SHARE.refresh_screens(screen_ids)
    return {"ok": True, "updated": len(screen_ids)}


@app.post("/api/screens/{screen_id}/stop")
async def stop_screen(screen_id: int, _admin: str = Depends(require_admin)) -> dict:
    require_existing_ids("screens", [screen_id], "screen")
    with db() as conn:
        conn.execute("UPDATE screens SET playlist_id=NULL, override_media_id=NULL WHERE id=?", (screen_id,))
    log_event(_admin, "stop", "screen", f"screen:{screen_id}", {"screen_id": screen_id})
    await LIVE_SHARE.refresh_screens([screen_id])
    return {"ok": True}


@app.post("/api/screens/present-media")
async def present_media(payload: dict, _admin: str = Depends(require_admin)) -> dict:
    screen_ids = require_existing_ids("screens", payload.get("screen_ids", []), "screen")
    media_id = int(payload.get("media_id") or 0)
    media_rows = rows("SELECT id, name FROM media WHERE id=?", (media_id,))
    if not media_rows:
        raise HTTPException(404, "Media not found")
    with db() as conn:
        conn.executemany("UPDATE screens SET override_media_id=? WHERE id=?", [(media_id, screen_id) for screen_id in screen_ids])
    log_event(_admin, "present_media", "screen", media_rows[0]["name"], {"media_id": media_id, "screen_ids": screen_ids})
    await LIVE_SHARE.refresh_screens(screen_ids)
    return {"ok": True, "updated": len(screen_ids)}


@app.post("/api/screens/stop-presentation")
async def stop_presentation(payload: dict, _admin: str = Depends(require_admin)) -> dict:
    screen_ids = require_existing_ids("screens", payload.get("screen_ids", []), "screen")
    with db() as conn:
        conn.executemany("UPDATE screens SET override_media_id=NULL WHERE id=?", [(screen_id,) for screen_id in screen_ids])
    log_event(_admin, "stop_presentation", "screen", f"{len(screen_ids)} screens", {"screen_ids": screen_ids})
    await LIVE_SHARE.refresh_screens(screen_ids)
    return {"ok": True, "updated": len(screen_ids)}


@app.put("/api/screens/{screen_id}")
def update_screen(
    screen_id: int,
    name: str = Form(...),
    orientation: str = Form("landscape"),
    brand: str = Form("unknown"),
    model: str = Form(""),
    runtime: str = Form("browser"),
    profile: str = Form(""),
    ip_address: str = Form(""),
    notes: str = Form(""),
    max_players: int = Form(1),
    _admin: str = Depends(require_admin),
) -> dict:
    normalized_ip = normalize_ip_address(ip_address)
    cleaned_brand = normalize_brand(brand)
    cleaned_runtime = normalize_runtime(runtime)
    cleaned_profile = normalize_profile(profile)
    cleaned_max_players = max(0, min(999, int(max_players or 1)))
    mac_address, vendor_name, cleaned_brand = auto_brand_for(normalized_ip, cleaned_brand)
    with db() as conn:
        cursor = conn.execute(
            "UPDATE screens SET name=?, orientation=?, brand=?, model=?, runtime=?, ip_address=?, mac_address=?, vendor_name=?, profile=?, notes=?, max_players=? WHERE id=?",
            (
                name.strip() or "Unnamed screen",
                orientation,
                cleaned_brand,
                model.strip() or None,
                cleaned_runtime,
                normalized_ip,
                mac_address,
                vendor_name,
                cleaned_profile,
                notes.strip() or None,
                cleaned_max_players,
                screen_id,
            ),
        )
        if cursor.rowcount == 0:
            raise HTTPException(404, "Screen not found")
    log_event(_admin, "update", "screen", name.strip() or "Unnamed screen", {"screen_id": screen_id})
    return {"ok": True}


@app.delete("/api/screens/{screen_id}")
def delete_screen(screen_id: int, _admin: str = Depends(require_admin)) -> dict:
    screen_rows = rows("SELECT name FROM screens WHERE id=?", (screen_id,))
    if not screen_rows:
        raise HTTPException(404, "Screen not found")
    with db() as conn:
        conn.execute("DELETE FROM player_presence WHERE screen_id=?", (screen_id,))
        cursor = conn.execute("DELETE FROM screens WHERE id=?", (screen_id,))
    log_event(_admin, "delete", "screen", screen_rows[0]["name"], {"screen_id": screen_id})
    return {"ok": True}


@app.get("/api/player/{code}")
def player_manifest(request: Request, code: str, instance: str = "") -> dict:
    now = int(time.time())
    client_ip = remote_ip(request)[:80]
    attempt_key = f"{client_ip}:{code[:24].upper()}"
    recent_attempts = [stamp for stamp in PLAYER_PAIR_ATTEMPTS.get(attempt_key, []) if now - stamp < PLAYER_PAIR_RATE_WINDOW]
    if len(recent_attempts) >= PLAYER_PAIR_MAX_INVALID:
        raise HTTPException(429, "Too many pairing attempts. Try again in one minute.")
    screens = rows("SELECT * FROM screens WHERE code=?", (code.upper(),))
    if not screens:
        recent_attempts.append(now)
        PLAYER_PAIR_ATTEMPTS[attempt_key] = recent_attempts
        raise HTTPException(404, "Pairing code not found")
    PLAYER_PAIR_ATTEMPTS.pop(attempt_key, None)
    screen = screens[0]
    cleaned_instance = (instance or "").strip()[:80]
    max_players = int(screen.get("max_players") or 1)
    if cleaned_instance and max_players > 0:
        active_presence = rows(
            "SELECT instance_id FROM player_presence WHERE screen_id=? AND last_seen>?",
            (screen["id"], now - 45),
        )
        known_instance = any(row["instance_id"] == cleaned_instance for row in active_presence)
        if not known_instance and len(active_presence) >= max_players:
            raise HTTPException(409, f"This pairing code allows {max_players} connected player(s)")
    if not screen.get("paired_at") and int(screen.get("code_expires_at") or 0) < now:
        screen = ensure_pairing_code(screen)
        raise HTTPException(410, "Pairing code expired. Refresh the pairing code from the admin panel.")
    with db() as conn:
        if not screen.get("paired_at"):
            conn.execute("UPDATE screens SET last_seen=?, paired_at=?, ip_address=? WHERE id=?", (now, now, client_ip, screen["id"]))
            screen["paired_at"] = now
        else:
            conn.execute("UPDATE screens SET last_seen=?, ip_address=? WHERE id=?", (now, client_ip, screen["id"]))
        screen["ip_address"] = client_ip
        if cleaned_instance:
            conn.execute(
                """
                INSERT INTO player_presence(screen_id, instance_id, user_agent, last_ip, last_seen, created_at)
                VALUES(?,?,?,?,?,?)
                ON CONFLICT(screen_id, instance_id) DO UPDATE SET
                    user_agent=excluded.user_agent,
                    last_ip=excluded.last_ip,
                    last_seen=excluded.last_seen
                """,
                (
                    screen["id"],
                    cleaned_instance,
                    (request.headers.get("user-agent") or "")[:400],
                    remote_ip(request)[:80],
                    now,
                    now,
                ),
            )
    if not license_is_valid():
        return {
            "screen": screen,
            "items": [],
            "generated_at": now,
            "license": license_status(),
            "layout_mode": "full",
            "fit_mode": "contain",
            "transition_mode": "fade",
            "transition_modes": ["fade"],
        }
    items: list[dict] = []
    playlist_meta = {"layout_mode": "full", "fit_mode": "contain", "transition_mode": "fade", "transition_modes": ["fade"], "sync_mode": "independent", "sync_started_at": now}
    if screen.get("override_media_id"):
        override_rows = rows("SELECT * FROM media WHERE id=?", (screen["override_media_id"],))
        if override_rows:
            media = override_rows[0]
            items.append({
                **media,
                "metadata": json.loads(media.get("metadata") or "{}"),
                "duration": 10,
                "url": media["source_url"] or f"/media/{media['filename']}",
            })
    elif screen["playlist_id"]:
        playlists = rows("SELECT items, layout_mode, fit_mode, transition_mode, transition_modes, sync_mode, created_at FROM playlists WHERE id=?", (screen["playlist_id"],))
        if playlists:
            transition_modes_raw = playlists[0].get("transition_modes") or json.dumps([playlists[0].get("transition_mode") or "fade"])
            transition_modes = normalize_transition_modes(transition_modes_raw)
            playlist_meta = {
                "layout_mode": normalize_layout_mode(playlists[0].get("layout_mode") or "full"),
                "fit_mode": normalize_fit_mode(playlists[0].get("fit_mode") or "contain"),
                "transition_mode": transition_modes[0],
                "transition_modes": transition_modes,
                "sync_mode": normalize_sync_mode(playlists[0].get("sync_mode")),
                "sync_started_at": int(playlists[0].get("created_at") or now),
            }
            configured = json.loads(playlists[0]["items"])
            media_lookup = {m["id"]: m for m in rows("SELECT * FROM media")}
            for item in configured:
                media = media_lookup.get(int(item["media_id"]))
                if media:
                    resolved_url = media["source_url"] or f"/media/{media['filename']}"
                    items.append({
                        **media,
                        "metadata": json.loads(media.get("metadata") or "{}"),
                        "duration": max(2, int(item.get("duration", 10))),
                        "url": resolved_url,
                    })
    return {"screen": screen, "items": items, "generated_at": now, **playlist_meta}


@app.websocket("/ws/control/admin")
async def playback_control_admin(websocket: WebSocket) -> None:
    username = validate_admin_session(websocket.cookies.get(SESSION_COOKIE), touch=True)
    if not username:
        await websocket.close(code=4401)
        return
    await websocket.accept()
    PLAYBACK_CONTROL.admins.add(websocket)
    try:
        while True:
            message = await websocket.receive_json()
            message_type = message.get("type")
            requested = sorted({int(value) for value in message.get("screen_ids", []) if str(value).isdigit()})
            allowed = {int(row["id"]) for row in rows("SELECT id FROM screens")}
            screen_ids = [screen_id for screen_id in requested if screen_id in allowed]
            if not screen_ids:
                continue
            if message_type == "master-start":
                session_id = secrets.token_urlsafe(12)
                for screen_id in screen_ids:
                    PLAYBACK_CONTROL.states[screen_id] = {"session_id": session_id, "index": 0, "paused": False}
                await PLAYBACK_CONTROL.broadcast(screen_ids, {"type": "master-state", "session_id": session_id, "index": 0, "paused": False})
                await websocket.send_json({"type": "master-started", "screen_ids": screen_ids, "session_id": session_id})
                log_event(username, "master_start", "screen", f"{len(screen_ids)} screens", {"screen_ids": screen_ids})
            elif message_type == "master-command":
                command = str(message.get("command") or "").lower()
                if command not in {"play", "pause", "next", "previous"}:
                    continue
                outbound = []
                for screen_id in screen_ids:
                    state = PLAYBACK_CONTROL.states.setdefault(screen_id, {"session_id": secrets.token_urlsafe(12), "index": 0, "paused": False})
                    count = PLAYBACK_CONTROL.item_count(screen_id)
                    if command == "next":
                        state["index"] = (int(state.get("index", 0)) + 1) % count
                    elif command == "previous":
                        state["index"] = (int(state.get("index", 0)) - 1 + count) % count
                    elif command == "pause":
                        state["paused"] = True
                    else:
                        state["paused"] = False
                    outbound.append({"screen_id": screen_id, **state})
                for state in outbound:
                    screen_id = state.pop("screen_id")
                    await PLAYBACK_CONTROL.broadcast([screen_id], {"type": "master-state", **state})
                await websocket.send_json({"type": "master-command", "command": command, "states": outbound})
                log_event(username, "master_command", "screen", command, {"screen_ids": screen_ids})
    except WebSocketDisconnect:
        pass
    finally:
        PLAYBACK_CONTROL.admins.discard(websocket)


@app.websocket("/ws/control/player")
async def playback_control_player(websocket: WebSocket, code: str = "", instance: str = "") -> None:
    screen_rows = rows("SELECT id FROM screens WHERE code=?", ((code or "").upper(),))
    cleaned_instance = (instance or "").strip()[:80]
    if not screen_rows or not cleaned_instance:
        await websocket.close(code=4404)
        return
    screen_id = int(screen_rows[0]["id"])
    screen = rows("SELECT max_players FROM screens WHERE id=?", (screen_id,))[0]
    max_players = int(screen.get("max_players") or 1)
    if max_players > 0:
        active = [key for key in PLAYBACK_CONTROL.players if key[0] == screen_id and key[1] != cleaned_instance]
        if len(active) >= max_players:
            await websocket.close(code=4429)
            return
    key = (screen_id, cleaned_instance)
    await websocket.accept()
    PLAYBACK_CONTROL.players[key] = websocket
    state = PLAYBACK_CONTROL.states.get(screen_id)
    if state:
        await PLAYBACK_CONTROL.send(websocket, {"type": "master-state", **state})
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        if PLAYBACK_CONTROL.players.get(key) is websocket:
            PLAYBACK_CONTROL.players.pop(key, None)


@app.websocket("/ws/live/admin")
async def live_admin_socket(websocket: WebSocket) -> None:
    username = validate_admin_session(websocket.cookies.get(SESSION_COOKIE), touch=True)
    if not username:
        await websocket.close(code=4401)
        return
    session_id = secrets.token_urlsafe(18)
    await websocket.accept()
    LIVE_SHARE.admins[session_id] = websocket
    await websocket.send_json({"type": "registered", "session_id": session_id})
    try:
        while True:
            try:
                message = await asyncio.wait_for(websocket.receive_json(), timeout=30)
            except TimeoutError:
                if not validate_admin_session(websocket.cookies.get(SESSION_COOKIE), touch=False):
                    await websocket.close(code=4401)
                    break
                continue
            message_type = message.get("type")
            if message_type == "live-start":
                requested = {int(value) for value in message.get("screen_ids", []) if str(value).isdigit()}
                allowed = {row["id"] for row in rows("SELECT id FROM screens")}
                screen_ids = sorted(requested & allowed)
                await LIVE_SHARE.stop_session(session_id)
                for screen_id in screen_ids:
                    previous_session = LIVE_SHARE.targets.get(screen_id)
                    if previous_session and previous_session != session_id:
                        await LIVE_SHARE.stop_session(previous_session)
                    LIVE_SHARE.targets[screen_id] = session_id
                    for (player_screen_id, instance_id), socket in list(LIVE_SHARE.players.items()):
                        if player_screen_id == screen_id:
                            await LIVE_SHARE.send(socket, {"type": "live-start", "session_id": session_id})
                            await websocket.send_json({"type": "player-ready", "screen_id": screen_id, "instance_id": instance_id})
                log_event(username, "live_start", "screen", f"{len(screen_ids)} screens", {"screen_ids": screen_ids})
                await websocket.send_json({"type": "live-active", "screen_ids": screen_ids})
            elif message_type == "live-stop":
                await LIVE_SHARE.stop_session(session_id)
                log_event(username, "live_stop", "screen", "Live screen share", {})
            elif message_type in {"offer", "ice"}:
                key = (int(message.get("screen_id") or 0), str(message.get("instance_id") or "")[:80])
                if LIVE_SHARE.targets.get(key[0]) == session_id:
                    await LIVE_SHARE.send(LIVE_SHARE.players.get(key), {**message, "session_id": session_id})
    except WebSocketDisconnect:
        pass
    finally:
        LIVE_SHARE.admins.pop(session_id, None)
        await LIVE_SHARE.stop_session(session_id)


@app.websocket("/ws/live/player")
async def live_player_socket(websocket: WebSocket, code: str = "", instance: str = "") -> None:
    screen_rows = rows("SELECT id FROM screens WHERE code=?", ((code or "").upper(),))
    cleaned_instance = (instance or "").strip()[:80]
    if not screen_rows or not cleaned_instance:
        await websocket.close(code=4404)
        return
    screen_id = int(screen_rows[0]["id"])
    key = (screen_id, cleaned_instance)
    screen = rows("SELECT max_players FROM screens WHERE id=?", (screen_id,))[0]
    max_players = int(screen.get("max_players") or 1)
    if max_players > 0:
        active = [key for key in LIVE_SHARE.players if key[0] == screen_id and key[1] != cleaned_instance]
        if len(active) >= max_players:
            await websocket.close(code=4429)
            return
    await websocket.accept()
    LIVE_SHARE.players[key] = websocket
    session_id = LIVE_SHARE.targets.get(screen_id)
    if session_id:
        await websocket.send_json({"type": "live-start", "session_id": session_id})
        await LIVE_SHARE.send(LIVE_SHARE.admins.get(session_id), {"type": "player-ready", "screen_id": screen_id, "instance_id": cleaned_instance})
    try:
        while True:
            message = await websocket.receive_json()
            session_id = LIVE_SHARE.targets.get(screen_id)
            if session_id and message.get("type") in {"answer", "ice", "player-error"}:
                await LIVE_SHARE.send(
                    LIVE_SHARE.admins.get(session_id),
                    {**message, "screen_id": screen_id, "instance_id": cleaned_instance},
                )
    except WebSocketDisconnect:
        pass
    finally:
        if LIVE_SHARE.players.get(key) is websocket:
            LIVE_SHARE.players.pop(key, None)
        session_id = LIVE_SHARE.targets.get(screen_id)
        if session_id:
            await LIVE_SHARE.send(LIVE_SHARE.admins.get(session_id), {"type": "player-left", "screen_id": screen_id, "instance_id": cleaned_instance})


@app.get("/api/rss")
def rss_proxy(url: str) -> dict:
    return parse_rss_feed(normalize_source_url(url))


@app.post("/api/system/shutdown")
async def shutdown_system(request: Request, _admin: str = Depends(require_admin)) -> dict:
    await LIVE_SHARE.prepare_shutdown()
    log_event(_admin, "shutdown", "system", "OpenMarquee", {"ip": remote_ip(request)})
    timer = threading.Timer(1.2, lambda: os._exit(0))
    timer.daemon = True
    timer.start()
    return {"ok": True, "message": "OpenMarquee is shutting down"}


@app.post("/api/system/sync")
async def sync_system(request: Request, _admin: str = Depends(require_admin)) -> dict:
    screen_ids = [int(row["id"]) for row in rows("SELECT id FROM screens")]
    await LIVE_SHARE.refresh_screens(screen_ids)
    log_event(_admin, "sync", "system", "Players", {"ip": remote_ip(request), "screen_count": len(screen_ids)})
    return {"ok": True, "message": f"Sync sent to {len(screen_ids)} screen records", "screen_count": len(screen_ids)}


@app.post("/api/settings/port")
async def update_server_port(request: Request, _admin: str = Depends(require_admin)) -> dict:
    try:
        payload = await request.json()
        port = int(payload.get("port") or 0)
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(400, "Enter a valid TCP port") from exc
    if not 1024 <= port <= 65535:
        raise HTTPException(400, "Port must be between 1024 and 65535")
    write_setting("server_port", str(port))
    log_event(_admin, "update", "system", "Server port", {"port": port, "ip": remote_ip(request)})
    return {"ok": True, "port": port, "restart_required": True}


@app.post("/api/system/restart")
async def restart_system(request: Request, _admin: str = Depends(require_admin)) -> dict:
    screen_ids = [int(row["id"]) for row in rows("SELECT id FROM screens")]
    await LIVE_SHARE.refresh_screens(screen_ids)
    log_event(_admin, "restart", "system", "OpenMarquee", {"ip": remote_ip(request)})

    def restart_process() -> None:
        if getattr(sys, "frozen", False):
            args = [sys.executable]
        else:
            args = [sys.executable, *sys.argv]
            configured_port = str(read_setting("server_port") or os.getenv("OPENMARQUEE_PORT", "8787"))
            if "--port" in args:
                port_index = args.index("--port") + 1
                if port_index < len(args):
                    args[port_index] = configured_port
        os.execv(sys.executable, args)

    timer = threading.Timer(1.2, restart_process)
    timer.daemon = True
    timer.start()
    return {"ok": True, "message": "OpenMarquee is restarting"}


if __name__ == "__main__":
    import uvicorn

    selected_port = int(read_setting("server_port") or os.getenv("OPENMARQUEE_PORT", "8787"))
    threading.Timer(1.2, lambda: __import__("webbrowser").open(f"http://localhost:{selected_port}")).start()
    uvicorn.run(app, host="0.0.0.0", port=selected_port, log_config=None, access_log=False)
