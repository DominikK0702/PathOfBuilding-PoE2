import json
from pathlib import Path

import httpx
import pytest
from mcp import Client

from pob2_mcp.auth import Auth, TokenStore
from pob2_mcp.codec import decode_code, encode_code
from pob2_mcp.poeapi import RateLimited
from pob2_mcp.server import TOOL_NAMES, create_server
from pob2_mcp.service import PobService
from pob2_mcp.store import BuildStore

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "character_min.json").read_text())
HELMET = "Rarity: Rare\nTest Hat\nRusted Greathelm\n+50 to maximum Life\n"


class FakeApi:
    def __init__(self):
        self.rate_limited = False

    def list_characters(self):
        return [{"name": "Fixture Witch", "class": "Witch", "level": 30, "league": "Standard"}]

    def get_character(self, name):
        if self.rate_limited:
            raise RateLimited(42)
        if name != "Fixture Witch":
            from pob2_mcp.poeapi import ApiError
            raise ApiError("not found (check the character name; the API is case-sensitive)")
        return json.loads(json.dumps(FIXTURE))


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def service(bridge, tmp_path):
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    auth = Auth(TokenStore(tmp_path / "token.json"), http, "pob", pending_path=tmp_path / "pending.json")
    return PobService(bridge, BuildStore(tmp_path / "builds"), auth, FakeApi())


@pytest.fixture
def server(service):
    return create_server(service)


async def call(client, tool, /, **args):
    result = await client.call_tool(tool, args)
    text = "".join(getattr(c, "text", "") for c in result.content)
    if result.is_error:
        raise AssertionError(f"tool error: {text}")
    if result.structured_content is not None:
        sc = result.structured_content
        return sc.get("result", sc) if isinstance(sc, dict) and set(sc) == {"result"} else sc
    return json.loads(text)


async def call_error(client, tool, /, **args):
    result = await client.call_tool(tool, args)
    assert result.is_error, "expected a tool error"
    return "".join(getattr(c, "text", "") for c in result.content)


def empty_build_code(bridge):
    bridge.call("new_build")
    return encode_code(bridge.call("save_xml"))


@pytest.mark.anyio
async def test_tools_listed(server):
    async with Client(server) as client:
        names = {t.name for t in (await client.list_tools()).tools}
    assert set(TOOL_NAMES) <= names
    for expected in ("login_start", "import_character", "compare_items", "equip_item", "node_power", "export_build_code"):
        assert expected in names


@pytest.mark.anyio
async def test_import_code_compare_equip_flow(server, bridge):
    code = empty_build_code(bridge)
    async with Client(server) as client:
        await call(client, "import_build_code", code=code, name="plan")
        rows = await call(client, "compare_items", name="plan", slot="Helmet", item_texts=[HELMET])
        life = next(r for r in rows[0]["changes"]["curated"] if r["stat"] == "Life")
        assert (life["before"], life["after"]) == (65, 118)
        await call(client, "equip_item", name="plan", slot="Helmet", item_text=HELMET)
        stats = await call(client, "get_stats", name="plan", keys=["Life"])
        assert stats["Life"] == 118
        exported = await call(client, "export_build_code", name="plan")
        assert "Rusted Greathelm" in decode_code(exported["code"])


@pytest.mark.anyio
async def test_compare_does_not_change_saved_build(server, service, bridge):
    code = empty_build_code(bridge)
    async with Client(server) as client:
        await call(client, "import_build_code", code=code, name="plan")
        before = service.store.read("plan")
        await call(client, "compare_items", name="plan", item_texts=[HELMET])
        await call(client, "compare_config", name="plan", changes={"conditionStationary": 2})
        assert service.store.read("plan") == before


@pytest.mark.anyio
async def test_import_character_uses_api_mock(server, service):
    async with Client(server) as client:
        r = await call(client, "import_character", character="Fixture Witch")
        assert r["build"] == "Fixture Witch"
        assert r["summary"]["level"] == 30
        assert "Fixture Witch" in (await call(client, "list_builds"))["builds"]
        summary = await call(client, "get_build_summary", name="Fixture Witch")
        assert summary["class"] == "Witch"


@pytest.mark.anyio
async def test_reimport_keeps_config_and_other_builds(server, service):
    async with Client(server) as client:
        await call(client, "import_character", character="Fixture Witch")
        await call(client, "set_config", name="Fixture Witch", changes={"conditionStationary": 3})
        await call(client, "copy_build", src="Fixture Witch", dst="Plan A")
        await call(client, "equip_item", name="Plan A", slot="Helmet", item_text=HELMET)
        plan_before = service.store.read("Plan A")
        await call(client, "import_character", character="Fixture Witch")
        assert (await call(client, "get_config", name="Fixture Witch"))["conditionStationary"] == 3
        assert service.store.read("Plan A") == plan_before


@pytest.mark.anyio
async def test_switching_builds_reads_right_one(server, bridge):
    code = empty_build_code(bridge)
    async with Client(server) as client:
        await call(client, "import_build_code", code=code, name="a")
        await call(client, "import_build_code", code=code, name="b")
        await call(client, "equip_item", name="b", slot="Helmet", item_text=HELMET)
        assert (await call(client, "get_stats", name="a", keys=["Life"]))["Life"] == 65
        assert (await call(client, "get_stats", name="b", keys=["Life"]))["Life"] == 118


@pytest.mark.anyio
async def test_failed_modify_does_not_leak_into_next_read(server, bridge):
    code = empty_build_code(bridge)
    async with Client(server) as client:
        await call(client, "import_build_code", code=code, name="a")
        hits = await call(client, "search_passives", name="a", query="to maximum Life")
        node = next(h["id"] for h in hits if h["type"] in ("Normal", "Notable"))
        # first id allocates, second is invalid -> whole call fails
        await call_error(client, "set_passives", name="a", add=[node, 987654321])
        passives = await call(client, "get_passives", name="a")
        assert passives["allocated"] == []


@pytest.mark.anyio
async def test_tool_error_is_readable(server):
    async with Client(server) as client:
        text = await call_error(client, "get_stats", name="ghost")
        assert "ghost" in text
        text = await call_error(client, "compare_items", name="ghost", item_texts=[HELMET])
        assert "ghost" in text


@pytest.mark.anyio
async def test_rate_limit_message(server, service):
    service.api.rate_limited = True
    async with Client(server) as client:
        text = await call_error(client, "import_character", character="Fixture Witch")
    assert "42" in text


@pytest.mark.anyio
async def test_login_start_and_status(server):
    async with Client(server) as client:
        r = await call(client, "login_start")
        assert r["url"].startswith("https://www.pathofexile.com/oauth/authorize?")
        assert "login_finish" in r["instructions"]
        status = await call(client, "login_status")
        assert status["logged_in"] is False and status["login_pending"] is True
        text = await call_error(client, "login_finish", redirect_url="http://localhost:49082/?code=x&state=wrongwrongwrong0")
        assert "state" in text


@pytest.mark.anyio
async def test_bad_build_code_message(server):
    async with Client(server) as client:
        text = await call_error(client, "import_build_code", code="garbage!!", name="x")
        assert "build code" in text


@pytest.mark.anyio
async def test_stdio_entrypoint(tmp_path):
    import os
    import sys
    from mcp import StdioServerParameters

    exe = Path(sys.executable).with_name("pob2-mcp")
    env = {**os.environ, "POB2_MCP_DATA": str(tmp_path / "stdio")}
    async with Client(StdioServerParameters(command=str(exe), env=env)) as client:
        await call(client, "new_build", name="smoke")
        stats = await call(client, "get_stats", name="smoke", keys=["Life"])
    assert stats == {"Life": 65}
