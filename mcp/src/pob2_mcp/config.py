"""Paths, environment variables and constants."""

from __future__ import annotations

import os
from pathlib import Path

# mcp/src/pob2_mcp/config.py -> repo root is three levels above mcp/
REPO_ROOT = Path(os.environ.get("POB2_MCP_REPO", Path(__file__).resolve().parents[3]))

CLIENT_ID = os.environ.get("POB2_MCP_CLIENT_ID", "pob")
USER_AGENT = "pob2-mcp/0.1"
REALM = "poe2"
API_BASE = "https://api.pathofexile.com"
AUTHORIZE_URL = "https://www.pathofexile.com/oauth/authorize"
TOKEN_URL = "https://www.pathofexile.com/oauth/token"
REDIRECT_URI = "http://localhost:49082"
SCOPES = ["account:profile", "account:leagues", "account:characters", "account:trade"]  # same as PoB


def data_dir() -> Path:
    path = Path(os.environ.get("POB2_MCP_DATA") or Path.home() / ".local/share/pob2-mcp")
    path.mkdir(parents=True, exist_ok=True)
    return path


def builds_dir() -> Path:
    path = data_dir() / "builds"
    path.mkdir(parents=True, exist_ok=True)
    return path
