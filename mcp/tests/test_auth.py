import base64
import hashlib
import json
import stat
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from pob2_mcp.auth import Auth, AuthError, Token, TokenStore


class TokenServer:
    """Fake https://www.pathofexile.com/oauth/token endpoint."""

    def __init__(self):
        self.requests = []
        self.counter = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.url == "https://www.pathofexile.com/oauth/token"
        form = parse_qs(request.content.decode())
        self.requests.append({k: v[0] for k, v in form.items()})
        self.counter += 1
        return httpx.Response(200, json={
            "access_token": f"access-{self.counter}",
            "refresh_token": f"refresh-{self.counter}",
            "expires_in": 3600,
            "token_type": "bearer",
        })


@pytest.fixture
def server():
    return TokenServer()


@pytest.fixture
def make_auth(tmp_path, server):
    def make():
        http = httpx.Client(transport=httpx.MockTransport(server))
        return Auth(TokenStore(tmp_path / "token.json"), http, "pob", pending_path=tmp_path / "pending.json")
    return make


def query(url):
    return {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}


def test_start_url_params(make_auth):
    url = make_auth().start()
    assert url.startswith("https://www.pathofexile.com/oauth/authorize?")
    q = query(url)
    assert q["client_id"] == "pob"
    assert q["response_type"] == "code"
    assert q["code_challenge_method"] == "S256"
    assert q["redirect_uri"] == "http://localhost:49082"
    assert q["scope"] == "account:profile account:leagues account:characters account:trade"
    assert len(q["state"]) == 16


def test_finish_with_redirect_url(make_auth, server, tmp_path):
    auth = make_auth()
    q = query(auth.start())
    auth.finish(f"http://localhost:49082/?code=abc123&state={q['state']}")
    req = server.requests[-1]
    assert req["grant_type"] == "authorization_code"
    assert req["code"] == "abc123"
    assert req["redirect_uri"] == "http://localhost:49082"
    challenge = base64.urlsafe_b64encode(hashlib.sha256(req["code_verifier"].encode()).digest()).rstrip(b"=").decode()
    assert challenge == q["code_challenge"]
    assert auth.access_token() == "access-1"
    assert not (tmp_path / "pending.json").exists()


def test_finish_with_bare_code(make_auth):
    auth = make_auth()
    auth.start()
    auth.finish("  abc123  ")
    assert auth.status()["logged_in"] is True


def test_finish_state_mismatch(make_auth):
    auth = make_auth()
    auth.start()
    with pytest.raises(AuthError, match="state"):
        auth.finish("http://localhost:49082/?code=abc&state=0000000000000000")


def test_finish_error_param(make_auth):
    auth = make_auth()
    auth.start()
    with pytest.raises(AuthError, match="access_denied"):
        auth.finish("http://localhost:49082/?error=access_denied&error_description=nope")


def test_finish_without_start(make_auth):
    with pytest.raises(AuthError, match="login_start"):
        make_auth().finish("abc")


def test_finish_after_restart_uses_pending_file(make_auth):
    q = query(make_auth().start())
    fresh = make_auth()  # new process: only the pending file survives
    fresh.finish(f"http://localhost:49082/?code=xyz&state={q['state']}")
    assert fresh.access_token() == "access-1"


def test_refresh_when_expired(make_auth, server, tmp_path):
    store = TokenStore(tmp_path / "token.json")
    store.save(Token("old", "refresh-old", time.time() - 10))
    auth = make_auth()
    assert auth.access_token() == "access-1"
    assert server.requests[-1] == {"client_id": "pob", "grant_type": "refresh_token", "refresh_token": "refresh-old"}
    assert TokenStore(tmp_path / "token.json").load().refresh_token == "refresh-1"


def test_valid_token_not_refreshed(make_auth, server, tmp_path):
    TokenStore(tmp_path / "token.json").save(Token("live", "r", time.time() + 3600))
    assert make_auth().access_token() == "live"
    assert server.requests == []


def test_not_logged_in(make_auth):
    with pytest.raises(AuthError, match="not logged in"):
        make_auth().access_token()


def test_token_file_mode_600(tmp_path):
    store = TokenStore(tmp_path / "token.json")
    store.save(Token("a", "b", 1.0))
    assert stat.S_IMODE((tmp_path / "token.json").stat().st_mode) == 0o600
    assert json.loads((tmp_path / "token.json").read_text())["access_token"] == "a"


def test_refresh_failure_clears_token(tmp_path):
    def deny(request):
        return httpx.Response(400, json={"error": "invalid_grant"})
    store = TokenStore(tmp_path / "token.json")
    store.save(Token("old", "bad", time.time() - 10))
    auth = Auth(store, httpx.Client(transport=httpx.MockTransport(deny)), "pob", pending_path=tmp_path / "p.json")
    with pytest.raises(AuthError, match="login"):
        auth.access_token()
    assert store.load() is None


class RotatingTokenServer:
    """Refresh tokens are single-use, like a rotating OAuth server."""

    def __init__(self, valid_refresh):
        self.valid = {valid_refresh}
        self.calls = 0
        import threading
        self.lock = threading.Lock()

    def __call__(self, request):
        import time as _t
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        _t.sleep(0.05)  # widen the race window
        with self.lock:
            self.calls += 1
            if form.get("refresh_token") not in self.valid:
                return httpx.Response(400, json={"error": "invalid_grant"})
            self.valid.discard(form["refresh_token"])
            new = f"r{self.calls}"
            self.valid.add(new)
            return httpx.Response(200, json={"access_token": f"a{self.calls}", "refresh_token": new, "expires_in": 3600})


def test_concurrent_refresh_uses_refresh_token_once(tmp_path):
    import threading
    store = TokenStore(tmp_path / "token.json")
    store.save(Token("old", "r0", time.time() - 10))
    server = RotatingTokenServer("r0")
    auth = Auth(store, httpx.Client(transport=httpx.MockTransport(server)), "pob", pending_path=tmp_path / "p.json")
    results, errors = [], []

    def worker():
        try:
            results.append(auth.access_token())
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert server.calls == 1
    assert set(results) == {"a1"}
    assert store.load() is not None


def test_network_error_on_refresh_keeps_token(tmp_path):
    def boom(request):
        raise httpx.ConnectError("offline")
    store = TokenStore(tmp_path / "token.json")
    store.save(Token("old", "keep-me", time.time() - 10))
    auth = Auth(store, httpx.Client(transport=httpx.MockTransport(boom)), "pob", pending_path=tmp_path / "p.json")
    with pytest.raises(AuthError, match="network"):
        auth.access_token()
    assert store.load().refresh_token == "keep-me"


def test_server_error_on_refresh_keeps_token(tmp_path):
    store = TokenStore(tmp_path / "token.json")
    store.save(Token("old", "keep-me", time.time() - 10))
    auth = Auth(store, httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503))), "pob",
                pending_path=tmp_path / "p.json")
    with pytest.raises(AuthError):
        auth.access_token()
    assert store.load().refresh_token == "keep-me"


def test_refresh_without_new_refresh_token_keeps_old(tmp_path):
    store = TokenStore(tmp_path / "token.json")
    store.save(Token("old", "stay", time.time() - 10))
    auth = Auth(store, httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, json={"access_token": "fresh", "expires_in": 60}))), "pob",
        pending_path=tmp_path / "p.json")
    assert auth.access_token() == "fresh"
    assert store.load().refresh_token == "stay"
