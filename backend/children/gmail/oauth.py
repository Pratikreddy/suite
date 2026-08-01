#!/usr/bin/env python3
"""Local Gmail OAuth token helper.

Secrets and tokens live under runtime/secrets/google and are ignored by Git.
This module only supports Gmail-owned auth/token refresh; the old broad Google
inventory table has been removed from Suite.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import time
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
SECRET_DIR = ROOT / "runtime" / "secrets" / "google"
CLIENT_PATH = SECRET_DIR / "oauth-client-web.json"
TOKEN_PATH = SECRET_DIR / "oauth-token.json"
STATE_PATH = SECRET_DIR / "oauth-state.json"
REDIRECT_URI = "http://localhost:8765/oauth2callback"
SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
    "https://www.googleapis.com/auth/gmail.readonly",
]
PROFILE_SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
]
SCOPE_GROUPS = {"profile": PROFILE_SCOPES, "gmail": SCOPES}


def now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text())


def write_secret_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    os.chmod(path, 0o600)


def client_config() -> dict[str, Any]:
    data = read_json(CLIENT_PATH)
    client = data.get("web") or data.get("installed") or {}
    if not client.get("client_id") or not client.get("client_secret"):
        raise SystemExit(f"missing client_id/client_secret in {CLIENT_PATH}")
    redirects = set(client.get("redirect_uris") or [])
    if REDIRECT_URI not in redirects:
        raise SystemExit(f"{CLIENT_PATH} does not contain redirect URI {REDIRECT_URI}")
    return client


def auth_url(scopes: list[str] | None = None) -> str:
    client = client_config()
    scopes = scopes or SCOPES
    state = secrets.token_urlsafe(24)
    write_secret_json(STATE_PATH, {"state": state, "created_at": now_iso(), "redirect_uri": REDIRECT_URI})
    params = {
        "client_id": client["client_id"],
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": " ".join(scopes),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
    }
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(params)


def post_form(url: str, payload: dict[str, Any]) -> dict[str, Any]:
    body = urllib.parse.urlencode(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def exchange_code(code: str, state: str) -> dict[str, Any]:
    client = client_config()
    expected = read_json(STATE_PATH).get("state")
    if not expected or state != expected:
        raise ValueError("OAuth state mismatch")
    token = post_form(
        "https://oauth2.googleapis.com/token",
        {
            "code": code,
            "client_id": client["client_id"],
            "client_secret": client["client_secret"],
            "redirect_uri": REDIRECT_URI,
            "grant_type": "authorization_code",
        },
    )
    token["created_at"] = now_iso()
    token["expires_at"] = int(time.time()) + int(token.get("expires_in") or 0)
    token["scopes_requested"] = SCOPES
    write_secret_json(TOKEN_PATH, token)
    return token


class OAuthHandler(BaseHTTPRequestHandler):
    server_version = "SuiteGoogleOAuth/1.0"

    def log_message(self, *_args: Any) -> None:
        return

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        if parsed.path != "/oauth2callback":
            self.send_response(404)
            self.end_headers()
            return
        if "error" in qs:
            self.server.result = {"ok": False, "error": qs.get("error", [""])[0]}  # type: ignore[attr-defined]
            self.send_response(400)
            self.end_headers()
            self.wfile.write(b"Google OAuth failed. You can close this tab.")
            return
        try:
            token = exchange_code(qs.get("code", [""])[0], qs.get("state", [""])[0])
            token_hash = hashlib.sha256(str(token.get("access_token", "")).encode("utf-8")).hexdigest()[:12]
            self.server.result = {"ok": True, "token_hash": token_hash}  # type: ignore[attr-defined]
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Google OAuth token saved locally. You can close this tab.")
        except Exception as exc:  # pragma: no cover - operator path
            self.server.result = {"ok": False, "error": str(exc)}  # type: ignore[attr-defined]
            self.send_response(500)
            self.end_headers()
            self.wfile.write(b"Google OAuth token save failed. Check Codex output.")


def serve_auth(scopes: list[str] | None = None) -> None:
    url = auth_url(scopes)
    (SECRET_DIR / "oauth-url.txt").write_text(url + "\n")
    os.chmod(SECRET_DIR / "oauth-url.txt", 0o600)
    print(url, flush=True)
    server = HTTPServer(("127.0.0.1", 8765), OAuthHandler)
    server.result = None  # type: ignore[attr-defined]
    started = time.time()
    while time.time() - started < 600 and server.result is None:  # type: ignore[attr-defined]
        server.handle_request()
    print(json.dumps(server.result or {"ok": False, "error": "timeout"}, sort_keys=True), flush=True)


def refresh_if_needed() -> dict[str, Any]:
    if not TOKEN_PATH.exists():
        raise SystemExit(f"missing token; run auth first: {TOKEN_PATH}")
    token = read_json(TOKEN_PATH)
    if int(token.get("expires_at") or 0) > int(time.time()) + 120:
        return token
    refresh_token = token.get("refresh_token")
    if not refresh_token:
        raise SystemExit("token expired and no refresh_token present; run auth again")
    client = client_config()
    refreshed = post_form(
        "https://oauth2.googleapis.com/token",
        {
            "client_id": client["client_id"],
            "client_secret": client["client_secret"],
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
    )
    token.update(refreshed)
    token["created_at"] = now_iso()
    token["expires_at"] = int(time.time()) + int(token.get("expires_in") or 0)
    write_secret_json(TOKEN_PATH, token)
    return token


def api_get(token: dict[str, Any], url: str) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token['access_token']}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return {"ok": True, "status": resp.status, "data": json.loads(resp.read().decode("utf-8"))}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:2000]
        return {"ok": False, "status": exc.code, "error": body}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["auth-url", "auth-server", "profile-auth-url"])
    parser.add_argument("--scope-group", choices=sorted(SCOPE_GROUPS), default="gmail")
    args = parser.parse_args()
    if args.command == "auth-url":
        print(auth_url(SCOPE_GROUPS[args.scope_group]))
    elif args.command == "profile-auth-url":
        print(auth_url(PROFILE_SCOPES))
    elif args.command == "auth-server":
        serve_auth(SCOPE_GROUPS[args.scope_group])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
