"""OAuth login (PKCE) for the PoE API, usable from a remote session.

Flow: start() returns an authorize URL. The user opens it on any device and logs in;
GGG redirects to http://localhost:49082/?code=...&state=... (which fails to load on a
different device, but the address bar holds the code). finish() takes that URL.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import tempfile
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from .config import AUTHORIZE_URL, REDIRECT_URI, SCOPES, TOKEN_URL, USER_AGENT


class AuthError(Exception):
    def __init__(self, message: str, rejected: bool = False):
        super().__init__(message)
        self.rejected = rejected  # the server refused the grant (token is really dead)


@dataclass
class Token:
    access_token: str
    refresh_token: str
    expires_at: float


def _write_private(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


class TokenStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self) -> Token | None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return Token(data["access_token"], data["refresh_token"], float(data["expires_at"]))
        except (FileNotFoundError, KeyError, ValueError, TypeError):
            return None

    def save(self, token: Token) -> None:
        _write_private(self.path, asdict(token))

    def clear(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass


class Auth:
    def __init__(self, store: TokenStore, http: httpx.Client, client_id: str, pending_path: Path):
        self.store = store
        self.http = http
        self.client_id = client_id
        self.pending_path = Path(pending_path)
        self._lock = threading.RLock()

    # -- login -----------------------------------------------------------
    def start(self) -> str:
        verifier = base64.urlsafe_b64encode(secrets.token_bytes(64)).rstrip(b"=").decode()
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        state = secrets.token_hex(8)
        _write_private(self.pending_path, {"verifier": verifier, "state": state, "created": time.time()})
        params = {
            "client_id": self.client_id,
            "response_type": "code",
            "scope": " ".join(SCOPES),
            "state": state,
            "redirect_uri": REDIRECT_URI,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        return f"{AUTHORIZE_URL}?{urlencode(params, quote_via=_quote)}"

    def finish(self, redirect_url_or_code: str) -> None:
        try:
            pending = json.loads(self.pending_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            raise AuthError("no login in progress: call login_start first") from None
        text = (redirect_url_or_code or "").strip()
        if not text:
            raise AuthError("paste the full address from the browser after logging in")
        code, state = text, None
        if "?" in text or text.startswith("http"):
            q = {k: v[0] for k, v in parse_qs(urlparse(text).query).items()}
            if "error" in q:
                raise AuthError(f"login was refused: {q['error']} {q.get('error_description', '')}".strip())
            if "code" not in q:
                raise AuthError("the address contains no 'code' parameter")
            code, state = q["code"], q.get("state")
        if state is not None and state != pending["state"]:
            raise AuthError("state mismatch: this address belongs to a different login attempt; call login_start again")
        self._token_request({
            "client_id": self.client_id,
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "scope": " ".join(SCOPES),
            "code_verifier": pending["verifier"],
        })
        try:
            self.pending_path.unlink()
        except FileNotFoundError:
            pass

    # -- tokens ----------------------------------------------------------
    def _token_request(self, form: dict) -> Token:
        try:
            resp = self.http.post(TOKEN_URL, data=form, headers={"User-Agent": USER_AGENT})
        except httpx.HTTPError as e:
            raise AuthError(f"network error talking to pathofexile.com: {e}") from None
        if resp.status_code != 200:
            detail = ""
            try:
                detail = resp.json().get("error_description") or resp.json().get("error") or ""
            except ValueError:
                pass
            raise AuthError(f"token request failed (HTTP {resp.status_code}) {detail}".strip(),
                            rejected=resp.status_code in (400, 401))
        try:
            data = resp.json()
            access = data["access_token"]
        except (ValueError, KeyError):
            raise AuthError("token endpoint returned no access token") from None
        refresh = data.get("refresh_token") or form.get("refresh_token") or ""
        token = Token(access, refresh, time.time() + float(data.get("expires_in", 0)))
        self.store.save(token)
        return token

    def refresh(self, stale_access_token: str | None = None) -> str:
        """Get a new access token. If another thread already replaced `stale_access_token`, reuse its result."""
        with self._lock:
            token = self.store.load()
            if not token:
                raise AuthError("not logged in: call login_start")
            if stale_access_token is not None and token.access_token != stale_access_token \
                    and token.expires_at - 60 > time.time():
                return token.access_token
            try:
                return self._token_request({
                    "client_id": self.client_id,
                    "grant_type": "refresh_token",
                    "refresh_token": token.refresh_token,
                }).access_token
            except AuthError as e:
                if e.rejected:
                    self.store.clear()
                    raise AuthError(f"session expired, please login again (login_start): {e}") from None
                raise

    def access_token(self) -> str:
        with self._lock:
            token = self.store.load()
            if not token:
                raise AuthError("not logged in: call login_start")
            if token.expires_at - 60 < time.time():
                return self.refresh()
            return token.access_token

    def status(self) -> dict:
        token = self.store.load()
        return {
            "logged_in": token is not None,
            "expires_at": token.expires_at if token else None,
            "login_pending": self.pending_path.exists(),
        }

    def logout(self) -> None:
        self.store.clear()


def _quote(s, safe="", encoding=None, errors=None):
    from urllib.parse import quote
    return quote(s, safe=safe + ":/", encoding=encoding, errors=errors)  # redirect_uri unencoded, like PoB
