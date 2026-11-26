"""Glue between MCP tools, the build store, the PoE API and the PoB bridge."""

from __future__ import annotations

import json
import re
import threading
from typing import Any

from .auth import Auth
from .bridge import BridgeError, PobBridge
from .codec import decode_code, encode_code
from .poeapi import PoeApi
from .stats import CURATED_STATS, diff
from .store import BuildStore


def build_name_for(character: str) -> str:
    name = re.sub(r"[^A-Za-z0-9 _\-]", "_", character).strip() or "character"
    return name[:64]


class PobService:
    def __init__(self, bridge: PobBridge, store: BuildStore, auth: Auth, api: PoeApi):
        self.bridge = bridge
        self.store = store
        self.auth = auth
        self.api = api
        self._lock = threading.RLock()
        # (build name, file mtime, bridge generation) currently loaded in the bridge
        self._active: tuple[str, int, int] | None = None

    # -- bridge state ------------------------------------------------------
    def _ensure(self, name: str) -> None:
        if not self.store.exists(name):
            raise KeyError(f"no build named {name!r} (see list_builds)")
        self.bridge.start()  # respawns a dead process (new generation, empty build)
        key = (name, self.store.mtime(name), self.bridge.generation)
        if self._active != key:
            self._active = None
            self.bridge.call("load_xml", xml=self.store.read(name), name=name)
            self._active = (name, self.store.mtime(name), self.bridge.generation)

    def _call(self, cmd: str, **args: Any) -> Any:
        generation = self.bridge.generation
        try:
            result = self.bridge.call(cmd, **args)
            if self._active is not None and self.bridge.generation != generation:
                # PoB was restarted under us: the command ran against an empty build.
                self._active = None
                raise BridgeError("BridgeDied", "PoB restarted during the request; please retry")
            return result
        except BridgeError as e:
            if e.type in ("Timeout", "BridgeDied", "StartupError", "LuaError"):
                self._active = None
            raise

    def _read(self, name: str, cmd: str, **args: Any) -> Any:
        with self._lock:
            self._ensure(name)
            return self._call(cmd, **{k: v for k, v in args.items() if v is not None})

    def _modify(self, name: str, cmd: str, **args: Any) -> Any:
        with self._lock:
            self._ensure(name)
            try:
                result = self._call(cmd, **{k: v for k, v in args.items() if v is not None})
                xml = self._call("save_xml")
            except Exception:
                self._active = None  # the bridge may hold a half-applied change
                raise
            self.store.write(name, xml)
            self._active = (name, self.store.mtime(name), self.bridge.generation)
            return result

    def _save_loaded_as(self, name: str) -> None:
        xml = self._call("save_xml")
        self.store.write(name, xml)
        self._active = (name, self.store.mtime(name), self.bridge.generation)

    # -- account -----------------------------------------------------------
    def login_start(self) -> dict:
        url = self.auth.start()
        return {
            "url": url,
            "instructions": (
                "Open the URL on any device and log in. Afterwards the browser tries to open "
                "http://localhost:49082/... and may show an error page - that is expected. Copy the "
                "complete address from the address bar and pass it to login_finish."
            ),
        }

    def login_finish(self, redirect_url: str) -> dict:
        self.auth.finish(redirect_url)
        return self.auth.status()

    def login_status(self) -> dict:
        return self.auth.status()

    def logout(self) -> dict:
        self.auth.logout()
        return self.auth.status()

    def list_characters(self) -> list[dict]:
        return self.api.list_characters()

    def import_character(self, character: str, build_name: str | None = None) -> dict:
        target = build_name or build_name_for(character)
        self.store._path(target)  # validate the name before any network call
        char = self.api.get_character(character)
        with self._lock:
            keep = self.store.exists(target)
            try:
                if keep:
                    self._ensure(target)
                summary = self._call("import_character_json", json=json.dumps(char), keep_build=keep)
                self._save_loaded_as(target)
            except Exception:
                self._active = None
                raise
        return {"build": target, "updated_existing": keep, "summary": summary}

    # -- builds --------------------------------------------------------------
    def list_builds(self) -> dict:
        return {"builds": self.store.list()}

    def copy_build(self, src: str, dst: str, overwrite: bool = False) -> dict:
        self.store.copy(src, dst, overwrite=overwrite)
        return {"copied": src, "to": dst}

    def delete_build(self, name: str) -> dict:
        with self._lock:
            self.store.delete(name)
            if self._active and self._active[0] == name:
                self._active = None
        return {"deleted": name}

    def new_build(self, name: str, overwrite: bool = False) -> dict:
        with self._lock:
            if self.store.exists(name) and not overwrite:
                raise FileExistsError(f"build {name!r} already exists")
            self.store._path(name)
            self._active = None
            self._call("new_build")
            self._save_loaded_as(name)
        return {"created": name}

    def import_build_code(self, code: str, name: str, overwrite: bool = False) -> dict:
        xml = decode_code(code)
        with self._lock:
            if self.store.exists(name) and not overwrite:
                raise FileExistsError(f"build {name!r} already exists (pass overwrite=true to replace it)")
            self.store._path(name)
            self._active = None
            self._call("load_xml", xml=xml, name=name)
            self._save_loaded_as(name)  # normalised by PoB
            summary = self._call("summary")
        return {"build": name, "summary": summary}

    def export_build_code(self, name: str) -> dict:
        return {"build": name, "code": encode_code(self.store.read(name))}

    # -- reading ---------------------------------------------------------------
    def get_build_summary(self, name: str, loadout: str | None = None) -> dict:
        summary = self._read(name, "summary", loadout=loadout)
        summary["stats"] = self._read(name, "stats", keys=CURATED_STATS, loadout=loadout)
        return summary

    def get_stats(self, name: str, keys: list[str] | None = None, loadout: str | None = None) -> dict:
        return self._read(name, "stats", keys=keys or CURATED_STATS, loadout=loadout)

    def get_items(self, name: str, loadout: str | None = None) -> list:
        return self._read(name, "items", loadout=loadout)

    def get_skills(self, name: str, loadout: str | None = None) -> dict:
        return self._read(name, "skills", loadout=loadout)

    def get_passives(self, name: str, loadout: str | None = None) -> dict:
        return self._read(name, "passives", loadout=loadout)

    def get_config(self, name: str, loadout: str | None = None) -> dict:
        return self._read(name, "config", loadout=loadout)

    def search_config_options(self, name: str, query: str | None = None) -> list:
        return self._read(name, "config_options", query=query)

    def search_passives(self, name: str, query: str, limit: int = 20, loadout: str | None = None) -> list:
        return self._read(name, "search_passives", query=query, limit=limit, loadout=loadout)

    def list_loadouts(self, name: str) -> list:
        return self._read(name, "list_loadouts")

    # -- comparing ---------------------------------------------------------------
    def compare_items(self, name: str, item_texts: list[str], slot: str | None = None,
                      loadout: str | None = None) -> list[dict]:
        rows = self._read(name, "compare_items", items=item_texts, slot=slot, loadout=loadout)
        out = []
        for row in rows:
            entry = {k: row.get(k) for k in ("index", "name", "base", "slot", "replaces") if k in row}
            if "error" in row:
                entry["error"] = row["error"]
            else:
                entry["changes"] = diff(row["before"], row["after"])
            out.append(entry)
        return out

    def _diffed(self, result: dict) -> dict:
        changes = diff(result["before"], result["after"])
        extra = {k: v for k, v in result.items() if k not in ("before", "after")}
        return {**extra, "changes": changes}

    def compare_passives(self, name: str, add: list[int] | None = None, remove: list[int] | None = None,
                         loadout: str | None = None) -> dict:
        return self._diffed(self._read(name, "compare_passives", add=add or [], remove=remove or [], loadout=loadout))

    def compare_gems(self, name: str, group: int, change: dict, main: bool | None = None,
                     loadout: str | None = None) -> dict:
        return self._diffed(self._read(name, "compare_gems", group=group, change=change, main=main, loadout=loadout))

    def compare_config(self, name: str, changes: dict, loadout: str | None = None) -> dict:
        return self._diffed(self._read(name, "compare_config", changes=changes, loadout=loadout))

    def node_power(self, name: str, stat: str = "CombinedDPS", limit: int = 15, max_path: int = 10,
                   loadout: str | None = None) -> list:
        return self._read(name, "node_power", stat=stat, limit=limit, maxPath=max_path, loadout=loadout)

    # -- modifying ---------------------------------------------------------------
    def equip_item(self, name: str, item_text: str, slot: str | None = None, loadout: str | None = None) -> dict:
        return self._modify(name, "equip_item", item=item_text, slot=slot, keys=CURATED_STATS, loadout=loadout)

    def unequip_item(self, name: str, slot: str, loadout: str | None = None) -> dict:
        return self._modify(name, "unequip_item", slot=slot, keys=CURATED_STATS, loadout=loadout)

    def set_passives(self, name: str, add: list[int] | None = None, remove: list[int] | None = None,
                     loadout: str | None = None) -> dict:
        return self._modify(name, "set_passives", add=add or [], remove=remove or [], keys=CURATED_STATS, loadout=loadout)

    def set_gems(self, name: str, group: int, change: dict, main: bool | None = None,
                 loadout: str | None = None) -> dict:
        return self._modify(name, "set_gems", group=group, change=change, main=main, keys=CURATED_STATS, loadout=loadout)

    def set_main_skill(self, name: str, group: int, active_skill: int | None = None,
                       loadout: str | None = None) -> dict:
        return self._modify(name, "set_main_skill", group=group, active_skill=active_skill,
                            keys=CURATED_STATS, loadout=loadout)

    def set_config(self, name: str, changes: dict, loadout: str | None = None) -> dict:
        return self._modify(name, "set_config", changes=changes, keys=CURATED_STATS, loadout=loadout)

    def set_level(self, name: str, level: int, loadout: str | None = None) -> dict:
        return self._modify(name, "set_level", level=level, keys=CURATED_STATS, loadout=loadout)

    def set_loadout(self, name: str, loadout: str) -> dict:
        self._modify(name, "set_loadout", loadout=loadout)
        return {"build": name, "active_loadout": loadout}
