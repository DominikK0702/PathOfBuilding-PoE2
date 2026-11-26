import re

import pytest

from pob2_mcp.bridge import BridgeError, PobBridge
from pob2_mcp.config import REPO_ROOT


def test_ready_and_ping(bridge):
    assert bridge.call("ping") == "pong"


def test_new_build_saves_xml(fresh):
    xml = fresh.call("save_xml")
    assert xml.startswith("<?xml")
    assert "<Build " in xml


def test_unknown_command(bridge):
    with pytest.raises(BridgeError) as e:
        bridge.call("does_not_exist")
    assert e.value.type == "UnknownCommand"


def test_lua_error_keeps_alive(bridge):
    with pytest.raises(BridgeError) as e:
        bridge.call("_raise")
    assert e.value.type == "LuaError"
    assert "boom" in e.value.message
    assert bridge.call("ping") == "pong"


def test_structured_error_type(bridge):
    with pytest.raises(BridgeError) as e:
        bridge.call("_raise", type="ItemError", message="bad item")
    assert e.value.type == "ItemError"
    assert e.value.message == "bad item"


def test_all_stdin_commands_answered(bridge):
    # boot stubs io.read; afterwards every command line must get exactly one answer
    for _ in range(5):
        assert bridge.call("ping") == "pong"


def test_timeout_restarts():
    b = PobBridge(REPO_ROOT, timeout=3)
    try:
        b.start()
        with pytest.raises(BridgeError) as e:
            b.call("_hang")
        assert e.value.type == "Timeout"
        assert b.call("ping") == "pong"
    finally:
        b.close()


def test_load_save_roundtrip(fresh):
    xml = fresh.call("save_xml")
    level = re.search(r'<Build [^>]*level="(\d+)"', xml).group(1)
    assert fresh.call("load_xml", xml=xml, name="rt") is True
    xml2 = fresh.call("save_xml")
    assert re.search(r'<Build [^>]*level="(\d+)"', xml2).group(1) == level


def test_list_loadouts_on_empty_build(fresh):
    loadouts = fresh.call("list_loadouts")
    assert isinstance(loadouts, list)
