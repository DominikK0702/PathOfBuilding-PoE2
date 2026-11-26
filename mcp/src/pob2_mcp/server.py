"""MCP server exposing Path of Building (PoE2) to Claude."""

from __future__ import annotations

import functools
import inspect
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from .auth import Auth, AuthError, TokenStore
from .bridge import BridgeError, PobBridge
from .config import CLIENT_ID, REPO_ROOT, builds_dir, data_dir
from .poeapi import ApiError, PoeApi
from .service import PobService
from .store import BuildStore

INSTRUCTIONS = """\
Path of Building (PoE2) calculations for the user's characters. Values come from the real PoB engine.

Typical flow: login_status -> (login_start / login_finish once) -> list_characters -> import_character
-> get_build_summary. Re-run import_character whenever the user says their character changed; it updates
that build in place (config and other loadouts are kept) and never touches other builds.
For planning, copy_build the imported build to a new name and change the copy.

compare_* tools never change anything; equip_item / set_* save the build. Item texts may be in-game Ctrl+C
copies or PoB item text. Slot names: Weapon 1, Weapon 2, Weapon 1 Swap, Weapon 2 Swap, Helmet, Body Armour,
Gloves, Boots, Amulet, Ring 1, Ring 2, Belt, Flask 1, Flask 2, Charm 1-3. Passive node ids come from
search_passives / get_passives / node_power. Config keys come from search_config_options.
export_build_code gives a code the user can paste into PoB (Import/Export Build).
"""

TOOL_NAMES: list[str] = []


def _message(e: Exception) -> str:
    if isinstance(e, KeyError) and e.args:
        return str(e.args[0])
    if isinstance(e, BridgeError):
        return f"{e.type}: {e.message}"
    return str(e) or e.__class__.__name__


def _tool(server: MCPServer, fn):
    """Register fn as a tool; expected failures become readable tool errors."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (BridgeError, AuthError, ApiError, ValueError, KeyError, FileExistsError) as e:
            raise ToolError(_message(e)) from None

    wrapper.__signature__ = inspect.signature(fn)
    server.tool(description=inspect.getdoc(fn))(wrapper)
    if fn.__name__ not in TOOL_NAMES:
        TOOL_NAMES.append(fn.__name__)
    return wrapper


def create_server(service: PobService) -> MCPServer:
    server = MCPServer("pob2", instructions=INSTRUCTIONS)
    s = service
    t = functools.partial(_tool, server)

    # -- account ---------------------------------------------------------------
    @t
    def login_start() -> dict:
        """Start the PoE account login. Returns a URL for the user to open on any device."""
        return s.login_start()

    @t
    def login_finish(redirect_url: str) -> dict:
        """Finish login with the full address the browser showed after logging in (or just the code)."""
        return s.login_finish(redirect_url)

    @t
    def login_status() -> dict:
        """Whether a PoE account login is stored."""
        return s.login_status()

    @t
    def logout() -> dict:
        """Delete the stored PoE login."""
        return s.logout()

    @t
    def list_characters() -> list:
        """List the user's PoE2 characters (name, class, level, league)."""
        return s.list_characters()

    @t
    def import_character(character: str, build_name: str | None = None) -> dict:
        """Import a character from the PoE account into a build (default build name: character name).
        Re-importing updates that build in place."""
        return s.import_character(character, build_name)

    # -- builds ------------------------------------------------------------------
    @t
    def list_builds() -> dict:
        """List stored builds."""
        return s.list_builds()

    @t
    def new_build(name: str, overwrite: bool = False) -> dict:
        """Create an empty build."""
        return s.new_build(name, overwrite)

    @t
    def copy_build(src: str, dst: str, overwrite: bool = False) -> dict:
        """Copy a build, e.g. to plan changes without touching the imported one."""
        return s.copy_build(src, dst, overwrite)

    @t
    def delete_build(name: str) -> dict:
        """Delete a stored build."""
        return s.delete_build(name)

    @t
    def import_build_code(code: str, name: str, overwrite: bool = False) -> dict:
        """Store a PoB build code (from PoB 'Import/Export Build' or a build site) as a named build."""
        return s.import_build_code(code, name, overwrite)

    @t
    def export_build_code(name: str) -> dict:
        """PoB build code for a stored build; the user can paste it into Path of Building."""
        return s.export_build_code(name)

    # -- reading -------------------------------------------------------------------
    @t
    def get_build_summary(name: str, loadout: str | None = None) -> dict:
        """Class, level, main skill, passive points, loadouts and the key stats of a build."""
        return s.get_build_summary(name, loadout)

    @t
    def get_stats(name: str, keys: list[str] | None = None, loadout: str | None = None) -> dict:
        """Calculated stats (PoB output names, e.g. Life, CombinedDPS, FireResist). Default: curated list."""
        return s.get_stats(name, keys, loadout)

    @t
    def get_items(name: str, loadout: str | None = None) -> list:
        """Equipped items per slot, including full item text."""
        return s.get_items(name, loadout)

    @t
    def get_skills(name: str, loadout: str | None = None) -> dict:
        """Skill groups with gems; mainIndex is the main skill group."""
        return s.get_skills(name, loadout)

    @t
    def get_passives(name: str, loadout: str | None = None) -> dict:
        """Allocated passive nodes (id, name, type, stats), keystones and notables."""
        return s.get_passives(name, loadout)

    @t
    def get_config(name: str, loadout: str | None = None) -> dict:
        """Non-default configuration options of a build."""
        return s.get_config(name, loadout)

    @t
    def search_config_options(name: str, query: str | None = None) -> list:
        """Find configuration option keys (var), their type and allowed values."""
        return s.search_config_options(name, query)

    @t
    def search_passives(name: str, query: str, limit: int = 20, loadout: str | None = None) -> list:
        """Find passive nodes by name or stat text; returns ids, path length and allocation state."""
        return s.search_passives(name, query, limit, loadout)

    @t
    def list_loadouts(name: str) -> list:
        """Loadouts (tree/item/skill sets) of a build."""
        return s.list_loadouts(name)

    # -- comparing (no changes) ----------------------------------------------------
    @t
    def compare_items(name: str, item_texts: list[str], slot: str | None = None, loadout: str | None = None) -> list:
        """Compare candidate items against the item in a slot (default: the item's natural slot). Changes nothing."""
        return s.compare_items(name, item_texts, slot, loadout)

    @t
    def compare_passives(name: str, add: list[int] | None = None, remove: list[int] | None = None,
                         loadout: str | None = None) -> dict:
        """Effect of allocating (incl. path) and/or removing passive nodes. Changes nothing."""
        return s.compare_passives(name, add, remove, loadout)

    @t
    def compare_gems(name: str, group: int, change: dict[str, Any], main: bool | None = None,
                     loadout: str | None = None) -> dict:
        """Effect of a gem change. change = {op: add|remove|replace|level|quality|enable|disable, gem, with?, value?}.
        group = skill group index (use count+1 with op 'add' for a new group); main=true makes it the main skill."""
        return s.compare_gems(name, group, change, main, loadout)

    @t
    def compare_config(name: str, changes: dict[str, Any], loadout: str | None = None) -> dict:
        """Effect of configuration changes {var: value}. Changes nothing."""
        return s.compare_config(name, changes, loadout)

    @t
    def node_power(name: str, stat: str = "CombinedDPS", limit: int = 15, max_path: int = 10,
                   loadout: str | None = None) -> list:
        """Best unallocated passive nodes for a stat, ranked by gain per point (path included)."""
        return s.node_power(name, stat, limit, max_path, loadout)

    # -- modifying (saves the build) ---------------------------------------------------
    @t
    def equip_item(name: str, item_text: str, slot: str | None = None, loadout: str | None = None) -> dict:
        """Equip an item (item text) and save the build. Returns the new stats."""
        return s.equip_item(name, item_text, slot, loadout)

    @t
    def unequip_item(name: str, slot: str, loadout: str | None = None) -> dict:
        """Empty a slot and save the build."""
        return s.unequip_item(name, slot, loadout)

    @t
    def set_passives(name: str, add: list[int] | None = None, remove: list[int] | None = None,
                     loadout: str | None = None) -> dict:
        """Allocate (with path) / deallocate passive nodes and save. Returns points used and new stats."""
        return s.set_passives(name, add, remove, loadout)

    @t
    def set_gems(name: str, group: int, change: dict[str, Any], main: bool | None = None,
                 loadout: str | None = None) -> dict:
        """Apply a gem change (same format as compare_gems) and save."""
        return s.set_gems(name, group, change, main, loadout)

    @t
    def set_main_skill(name: str, group: int, active_skill: int | None = None, loadout: str | None = None) -> dict:
        """Choose the main skill group (and optionally which of its active skills, 1-based, see get_skills
        activeSkills) and save. DPS stats are calculated for this skill."""
        return s.set_main_skill(name, group, active_skill, loadout)

    @t
    def set_config(name: str, changes: dict[str, Any], loadout: str | None = None) -> dict:
        """Set configuration options {var: value} and save."""
        return s.set_config(name, changes, loadout)

    @t
    def set_level(name: str, level: int, loadout: str | None = None) -> dict:
        """Set the character level (1-100) and save."""
        return s.set_level(name, level, loadout)

    @t
    def set_loadout(name: str, loadout: str) -> dict:
        """Make a loadout the active one and save."""
        return s.set_loadout(name, loadout)

    return server


def default_service() -> PobService:
    http = httpx.Client(timeout=30)
    auth = Auth(TokenStore(data_dir() / "token.json"), http, CLIENT_ID, pending_path=data_dir() / "pending_login.json")
    return PobService(PobBridge(REPO_ROOT), BuildStore(builds_dir()), auth, PoeApi(auth, http))


def main() -> None:
    service = default_service()
    try:
        create_server(service).run()
    finally:
        service.bridge.close()


if __name__ == "__main__":
    main()
