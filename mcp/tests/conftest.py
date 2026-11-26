import os

import pytest

os.environ["POB2_MCP_TEST"] = "1"

from pob2_mcp.bridge import PobBridge  # noqa: E402
from pob2_mcp.config import REPO_ROOT  # noqa: E402


@pytest.fixture(autouse=True)
def _data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("POB2_MCP_DATA", str(tmp_path / "data"))


@pytest.fixture(scope="session")
def bridge(tmp_path_factory):
    os.environ.setdefault("POB2_MCP_DATA", str(tmp_path_factory.mktemp("bridgedata")))
    b = PobBridge(REPO_ROOT)
    b.start()
    yield b
    b.close()


@pytest.fixture
def fresh(bridge):
    """Bridge with a fresh empty build loaded."""
    bridge.call("new_build")
    return bridge
