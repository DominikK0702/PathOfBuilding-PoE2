import time

import httpx
import pytest

from pob2_mcp.auth import Auth, Token, TokenStore
from pob2_mcp.poeapi import ApiError, PoeApi, RateLimited


class FakeApi:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        if request.url.path == "/oauth/token":
            return httpx.Response(200, json={"access_token": "new", "refresh_token": "r2", "expires_in": 3600})
        return self.responses.pop(0)


def make_api(tmp_path, responses):
    fake = FakeApi(responses)
    http = httpx.Client(transport=httpx.MockTransport(fake))
    store = TokenStore(tmp_path / "token.json")
    store.save(Token("tok", "ref", time.time() + 3600))
    auth = Auth(store, http, "pob", pending_path=tmp_path / "p.json")
    return PoeApi(auth, http), fake


def test_list_characters(tmp_path):
    api, fake = make_api(tmp_path, [httpx.Response(200, json={"characters": [
        {"id": "1", "name": "Zap", "class": "Stormweaver", "level": 42, "league": "Standard", "realm": "poe2"},
    ]})])
    chars = api.list_characters()
    assert chars == [{"name": "Zap", "class": "Stormweaver", "level": 42, "league": "Standard"}]
    req = fake.requests[0]
    assert req.url == "https://api.pathofexile.com/character/poe2"
    assert req.headers["Authorization"] == "Bearer tok"
    assert req.headers["User-Agent"].startswith("pob2-mcp/")


def test_get_character_unwraps(tmp_path):
    api, fake = make_api(tmp_path, [httpx.Response(200, json={"character": {"name": "Zap Zap", "level": 3}})])
    assert api.get_character("Zap Zap") == {"name": "Zap Zap", "level": 3}
    assert fake.requests[0].url.raw_path == b"/character/poe2/Zap%20Zap"


def test_401_refreshes_once(tmp_path):
    api, fake = make_api(tmp_path, [httpx.Response(401), httpx.Response(200, json={"characters": []})])
    assert api.list_characters() == []
    calls = [r for r in fake.requests if r.url.path != "/oauth/token"]
    assert calls[1].headers["Authorization"] == "Bearer new"


def test_401_twice_raises(tmp_path):
    api, _ = make_api(tmp_path, [httpx.Response(401), httpx.Response(401)])
    with pytest.raises(ApiError, match="401"):
        api.list_characters()


def test_429_raises_rate_limited(tmp_path):
    api, _ = make_api(tmp_path, [httpx.Response(429, headers={
        "X-Rate-Limit-Rules": "Account", "X-Rate-Limit-Account-State": "1:10:60"})])
    with pytest.raises(RateLimited) as e:
        api.list_characters()
    assert e.value.retry_after == 60


def test_429_retry_after_header(tmp_path):
    api, _ = make_api(tmp_path, [httpx.Response(429, headers={"Retry-After": "17"})])
    with pytest.raises(RateLimited) as e:
        api.get_character("x")
    assert e.value.retry_after == 17


def test_404_character(tmp_path):
    api, _ = make_api(tmp_path, [httpx.Response(404)])
    with pytest.raises(ApiError, match="not found"):
        api.get_character("ghost")


def test_network_error_is_apierror(tmp_path):
    def boom(request):
        raise httpx.ConnectError("no route")
    http = httpx.Client(transport=httpx.MockTransport(boom))
    store = TokenStore(tmp_path / "token.json")
    store.save(Token("tok", "ref", time.time() + 3600))
    api = PoeApi(Auth(store, http, "pob", pending_path=tmp_path / "p.json"), http)
    with pytest.raises(ApiError, match="network"):
        api.list_characters()
