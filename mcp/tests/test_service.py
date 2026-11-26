import httpx
import pytest

from pob2_mcp.auth import Auth, TokenStore
from pob2_mcp.bridge import PobBridge
from pob2_mcp.config import REPO_ROOT
from pob2_mcp.codec import encode_code
from pob2_mcp.service import PobService
from pob2_mcp.store import BuildStore

HELMET = "Rarity: Rare\nTest Hat\nRusted Greathelm\n+50 to maximum Life\n"


@pytest.fixture
def own_service(tmp_path):
    bridge = PobBridge(REPO_ROOT)
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    auth = Auth(TokenStore(tmp_path / "t.json"), http, "pob", pending_path=tmp_path / "p.json")
    svc = PobService(bridge, BuildStore(tmp_path / "builds"), auth, api=None)
    yield svc
    bridge.close()


def test_bridge_death_between_calls_reloads_build(own_service):
    s = own_service
    s.new_build("a")
    s.equip_item("a", HELMET, "Helmet")
    s.set_level("a", 60)
    s.bridge._proc.kill()
    s.bridge._proc.wait()
    assert s.get_build_summary("a")["level"] == 60
    s.set_level("a", 61)
    assert len(s.get_items("a")) == 1
    assert "Rusted Greathelm" in s.store.read("a")


def test_bridge_death_after_load_is_not_saved(own_service, monkeypatch):
    from pob2_mcp.bridge import BridgeError
    s = own_service
    s.new_build("a")
    s.equip_item("a", HELMET, "Helmet")
    real_call = s.bridge.call
    killed = []

    def call_killing_first(cmd, **args):
        if cmd == "set_level" and not killed:
            killed.append(1)
            s.bridge._proc.kill()
            s.bridge._proc.wait()
        return real_call(cmd, **args)

    monkeypatch.setattr(s.bridge, "call", call_killing_first)
    with pytest.raises(BridgeError) as e:
        s.set_level("a", 61)
    assert e.value.type == "BridgeDied"
    assert "Rusted Greathelm" in s.store.read("a")
    monkeypatch.setattr(s.bridge, "call", real_call)
    assert s.set_level("a", 61)["stats"]["Life"] > 0
    assert len(s.get_items("a")) == 1
