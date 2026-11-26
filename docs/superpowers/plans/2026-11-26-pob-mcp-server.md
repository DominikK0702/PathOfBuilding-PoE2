# PoB2 MCP-Server Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Python MCP server that lets Claude import PoE2 characters, manage PoB2 builds, and compute exact what-if comparisons via a persistent headless PoB2 process.

**Architecture:** Python (FastMCP, stdio) owns MCP tools, OAuth/HTTP, build files and import-code encoding. It drives one long-lived `luajit` child running `mcp/bridge/bridge.lua`, which boots PoB via `src/HeadlessWrapper.lua` and answers newline-delimited JSON commands. Nothing under `src/` is modified.

**Tech Stack:** Python ≥3.11, `mcp>=2.3,<3` (verified 2.3.0 installs), `httpx`, `pytest`; system LuaJIT 2.1; PoB's bundled `runtime/lua` (dkjson, xml, base64, sha2).

**Spec:** `docs/superpowers/specs/2026-11-26-pob-mcp-server-design.md` (German). Read it first.

## Global Constraints

- No changes under `src/`, `runtime/`, `spec/`. All new code lives in `mcp/`.
- No native dependencies, no sudo. `lua-utf8` is replaced by a pure-Lua shim via `package.preload["lua-utf8"]`.
- Bridge process: cwd = `<repo>/src`, env `LUA_PATH="../runtime/lua/?.lua;../runtime/lua/?/init.lua;;"`.
- PoB files start with `#@ SimpleGraphic`; bridge must replace global `dofile`/`loadfile` with versions that strip a leading `#` line (`s:gsub("^#[^\n]*", "")`, chunkname `"@"..path`).
- stdout of the bridge is reserved for protocol lines. All PoB output (`print`, `ConPrintf`) goes to stderr.
- All network access is in Python. Headless `Deflate`/`Inflate` return `""` — never use them; codes are encoded in Python.
- OAuth: `client_id` default `pob` (configurable via `POB2_MCP_CLIENT_ID`), PKCE S256, scopes `account:profile account:leagues account:characters`, redirect `http://localhost:49082`, token URL `https://www.pathofexile.com/oauth/token`, authorize URL `https://www.pathofexile.com/oauth/authorize`. API base `https://api.pathofexile.com`, character list `GET /character/poe2`, character `GET /character/poe2/<name>` (response `{"character": {...}}`). User-Agent `pob2-mcp/0.1` (no personal data).
- Data dir: `$POB2_MCP_DATA` or `~/.local/share/pob2-mcp/`; builds in `<data>/builds/*.xml`; tokens in `<data>/token.json` with mode 600.
- Comparisons never mutate the stored build; only `equip_item`/`set_*` tools save.
- Loadouts: every read/compare/modify command accepts optional `loadout` (name); default = active. Saving preserves untouched sets.

## Review Focus

1. Item text with an unknown base (e.g. PoE1 base, typo): `new("Item"):Item(text).base == nil` crashes `calcs.initEnv` (verified). Expect a clear `ItemError` response, bridge stays alive. → test in Task 4.
2. PoB writes `Loading main script...` etc. to stdout during boot; if not redirected the client hangs/misparses. Expect the `ready` line to be the first protocol line. → test in Task 1.
3. A Lua runtime error or infinite hang inside a command: expect error response for errors; for hangs (no reply within timeout) the client kills and restarts the bridge and the next call works. → test in Task 1.
4. HeadlessWrapper calls `io.read("*l")` if startup sets `promptMsg`; that would swallow the first command. Bridge must stub `io.read` during boot and report `promptMsg` as a startup error. → test in Task 1 (simulate by asserting `io.read` is restored and stdin commands are all answered).
5. Expired access token or HTTP 401/429 from the PoE API: expect one automatic refresh on 401, and a clear "rate limited, retry in N s" error on 429 (from `Retry-After` / `X-Rate-Limit-*-State`), never a crash. → tests in Task 6.

---

## File Structure

```
mcp/
  pyproject.toml            package "pob2-mcp", module pob2_mcp, script pob2-mcp = pob2_mcp.server:main
  README.md                 setup, login flow, registration
  bridge/
    boot.lua                loader patch, utf8 shim, stdout/stderr split, HeadlessWrapper boot
    bridge.lua              protocol loop + command registry (requires the cmd_*.lua files)
    json_out.lua            safe encoder helpers (numbers only, NaN/inf → nil)
    cmd_build.lua           ping, new_build, load_xml, save_xml, list_loadouts, set_loadout
    cmd_read.lua            summary, stats, items, skills, passives, config, search_passives
    cmd_compare.lua         compare_items, compare_passives, compare_gems, compare_config, node_power
    cmd_modify.lua          equip_item, set_passives, set_gems, set_config, set_main_skill
    cmd_import.lua          import_character_json
  src/pob2_mcp/
    config.py               paths, env vars, constants
    bridge.py               PobBridge: process lifecycle + request/response
    store.py                BuildStore: named XML files
    codec.py                encode_code / decode_code
    stats.py                CURATED_STATS, diff()
    auth.py                 PKCE, login start/finish, TokenStore, refresh
    poeapi.py               PoeApi: list_characters, get_character
    service.py              PobService: glue (load build → bridge → save)
    server.py               FastMCP tool definitions, main()
  tests/
    conftest.py             session-scoped bridge fixture, tmp data dir
    fixtures/character_min.json
    test_bridge.py test_store.py test_codec.py test_read.py test_compare.py
    test_modify.py test_auth.py test_poeapi.py test_import.py test_server.py
```

Tests run with: `cd mcp && .venv/bin/pytest -q` (venv created in Task 1: `python3 -m venv mcp/.venv && mcp/.venv/bin/pip install -e 'mcp[dev]'`). Add `mcp/.venv/` to `mcp/.gitignore`.

---

### Task 1: Bridge boot, protocol, and Python client

**Files:**
- Create: `mcp/pyproject.toml`, `mcp/.gitignore`, `mcp/bridge/boot.lua`, `mcp/bridge/bridge.lua`, `mcp/bridge/json_out.lua`, `mcp/bridge/cmd_build.lua`, `mcp/src/pob2_mcp/__init__.py`, `mcp/src/pob2_mcp/config.py`, `mcp/src/pob2_mcp/bridge.py`
- Test: `mcp/tests/conftest.py`, `mcp/tests/test_bridge.py`

**Interfaces:**
- Produces (protocol): request line `{"id": int, "cmd": str, "args": object}`; response `{"id": int, "ok": true, "result": any}` or `{"id": int, "ok": false, "error": {"type": str, "message": str, "traceback": str}}`. First line after boot: `{"ready": true}` or `{"ready": false, "error": str}`.
- Produces (Lua): `bridge.register(name, fn(args) -> result)`; errors raised as `error({type="ItemError", message=...})` tables or plain strings (`type="LuaError"`).
- Produces (Lua commands): `ping` → `"pong"`; `new_build` → `true`; `load_xml {xml, name?}` → `true`; `save_xml` → `xml string` (via `build:SaveDB("code")`); `list_loadouts` → `[{name, active}]`; `set_loadout {name}` → `true` (via `build:GetLoadoutByName` / `build:SetActiveLoadout`).
- Produces (Python): `class PobBridge(repo_root: Path, timeout: float = 60.0)` with `start() -> None`, `call(cmd: str, **args) -> Any` (raises `BridgeError(type, message)`), `restart() -> None`, `close() -> None`. Thread-safe via a lock (one request at a time). Auto-starts on first `call`; on timeout or dead process: kill, restart, raise `BridgeError("Timeout", ...)`.
- Produces (`config.py`): `REPO_ROOT: Path`, `data_dir() -> Path`, `builds_dir() -> Path`, `CLIENT_ID: str`.

- [ ] **Step 1: Write failing tests** in `test_bridge.py` (fixture `bridge` = session-scoped started `PobBridge(REPO_ROOT)`):
  - `test_ready_and_ping`: `bridge.call("ping") == "pong"`.
  - `test_new_build_saves_xml`: `bridge.call("new_build")`; `xml = bridge.call("save_xml")` starts with `<?xml` and contains `<Build ` (verified headless: ~13.6 kB XML).
  - `test_unknown_command`: `pytest.raises(BridgeError)` with `type == "UnknownCommand"`.
  - `test_lua_error_keeps_alive`: register a debug command `_raise` (only when env `POB2_MCP_TEST=1`) that calls `error("boom")`; after the `BridgeError`, `ping` still works.
  - `test_timeout_restarts`: debug command `_hang` (busy loop); `PobBridge(timeout=3)` raises `BridgeError("Timeout")`, then `ping` returns `"pong"`.
  - `test_load_save_roundtrip`: `xml = save_xml()`; `load_xml(xml=xml)`; `save_xml()` contains same `<Build ` level attribute.
- [ ] **Step 2: Run** `cd mcp && .venv/bin/pytest tests/test_bridge.py -q` → FAIL (import error).
- [ ] **Step 3: Implement `boot.lua`**: keep `local proto_out = io.stdout`; set `print` and later `ConPrintf` to write to `io.stderr`; install `package.preload["lua-utf8"]` (string table fallback via `__index = string`, plus UTF-8-aware `reverse` using pattern `"[%z\1-\127\194-\244][\128-\191]*"`, and `next(s, i, dir)` stepping to the next/previous UTF-8 lead byte or returning nil); patch `dofile`/`loadfile`; stub `io.read` to return nil during `dofile("HeadlessWrapper.lua")`, then restore; after boot re-assign `ConPrintf` to stderr (PoB redefines it); if `__mainObject__.promptMsg` emit `{"ready":false,"error":...}`. Return `proto_out`.
- [ ] **Step 4: Implement `bridge.lua`** loop: `for line in io.stdin:lines()` → decode with `dkjson`, dispatch inside `xpcall(fn, debug.traceback)`, after each command run `runCallback("OnFrame")` only if `build.buildFlag` is set, encode response with `dkjson.encode`, write + `flush`. `json_out.lua` provides `numbers(tbl) -> {k=v}` keeping only finite numbers/booleans/strings at top level.
- [ ] **Step 5: Implement `bridge.py`** using `subprocess.Popen(["luajit", str(repo/"mcp/bridge/bridge.lua")], cwd=repo/"src", env=..., stdin=PIPE, stdout=PIPE, stderr=<log file in data_dir()/bridge.log>, text=True, bufsize=1)`; reads stdout on a reader thread into a `queue.Queue` so `call` can wait with timeout. Startup timeout 30 s.
- [ ] **Step 6: Run** tests → PASS.
- [ ] **Step 7: Commit** `feat(mcp): headless PoB bridge with JSON protocol`.

---

### Task 2: Build store and import codes

**Files:**
- Create: `mcp/src/pob2_mcp/store.py`, `mcp/src/pob2_mcp/codec.py`
- Test: `mcp/tests/test_store.py`, `mcp/tests/test_codec.py`

**Interfaces:**
- Produces: `class BuildStore(root: Path)`: `list() -> list[str]`, `read(name) -> str`, `write(name, xml: str) -> None` (atomic: temp file + `os.replace`), `copy(src, dst, overwrite=False)`, `delete(name)`, `exists(name) -> bool`. Names: 1–64 chars of `[A-Za-z0-9 _\-]`, else `ValueError`; file = `<root>/<name>.xml`. Missing build → `KeyError`.
- Produces: `encode_code(xml: str) -> str` = `base64.urlsafe_b64encode(zlib.compress(xml.encode())).decode()`; `decode_code(code: str) -> str` accepts urlsafe or standard base64, strips whitespace, tolerates missing padding, and also accepts a full `https://pobb.in/<id>` only as `ValueError("pobb.in links must be resolved first")`.

- [ ] **Step 1: Failing tests**: `test_roundtrip` (`decode_code(encode_code(x)) == x`), `test_decodes_standard_b64_and_missing_padding`, `test_invalid_code_raises_valueerror`; store: `test_write_read_list`, `test_rejects_bad_names` (`"../x"`, `""`, 65 chars), `test_copy_refuses_overwrite`, `test_delete_missing_raises_keyerror`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** both modules.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(mcp): build store and PoB import codes`.

---

### Task 3: Read commands

**Files:**
- Create: `mcp/bridge/cmd_read.lua`, `mcp/src/pob2_mcp/stats.py`
- Test: `mcp/tests/test_read.py`

**Interfaces:**
- Consumes: bridge protocol (Task 1).
- Produces (Lua), all accept optional `loadout` (switches via `set_loadout` logic before reading, restores previous active loadout after):
  - `stats {keys?: [str]}` → `{key: number}`; without keys: all finite numeric top-level fields of `build.calcsTab.mainOutput`.
  - `summary` → `{class, ascendancy, level, mainSkill, loadouts:[...], pointsUsed, pointsAvailable}` (class/ascendancy from `build.spec.curClassName`/`curAscendClassName`, level `build.characterLevel`, main skill = name of `build.skillsTab.socketGroupList[build.mainSocketGroup]` display label).
  - `items` → `[{slot, name, base, rarity, raw}]` for non-jewel-socket slots with an equipped item (`slot.selItemId ~= 0`); jewels listed with `slot` = socket name.
  - `skills` → `[{index, label, enabled, gems:[{name, level, quality, enabled, support}]}]`, plus `mainIndex`.
  - `passives` → `{allocated:[{id, name, type}] (type ∈ "Notable","Keystone","Normal","Ascendancy","Jewel"), keystones:[name], notables:[name]}`.
  - `config` → `{key: value}` from `build.configTab.input` (non-default only).
  - `search_passives {query, limit=20}` → `[{id, name, stats:[str], allocated}]`, case-insensitive substring over `node.dn` and `node.sd`.
- Produces (Python `stats.py`): `CURATED_STATS: list[str]` = `["CombinedDPS","FullDPS","TotalDPS","TotalDotDPS","AverageHit","Speed","CritChance","CritMultiplier","HitChance","Life","LifeUnreserved","EnergyShield","Mana","ManaUnreserved","Spirit","SpiritUnreserved","Armour","PhysicalDamageReduction","Evasion","EvadeChance","DeflectChance","EffectiveBlockChance","EffectiveSpellBlockChance","FireResist","ColdResist","LightningResist","ChaosResist","TotalEHP","PhysicalMaximumHitTaken","FireMaximumHitTaken","ColdMaximumHitTaken","LightningMaximumHitTaken","ChaosMaximumHitTaken","NetLifeRegen","EffectiveMovementSpeedMod","Str","Dex","Int"]`; `diff(before: dict, after: dict, threshold: float = 0.5) -> dict` → `{"curated": [{stat, before, after, delta, pct}], "other": [... same, only |pct| ≥ threshold or curated-missing changes]}`; `pct` = `None` when `before == 0`.

- [ ] **Step 1: Failing tests** (each test starts with `new_build`): `test_stats_empty_build` (`stats(keys=["Life"])["Life"] == 65`), `test_stats_all_are_numbers`, `test_summary_shape`, `test_search_passives_finds_life_nodes` (query `"maximum Life"` returns ≥1 entry with `id` int), `test_items_empty`, `test_diff_math` (pure Python: before `{"Life":100}` after `{"Life":150}` → delta 50, pct 50.0; before 0 → pct None).
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(mcp): read commands and stat diffs`.

---

### Task 4: Compare commands (no mutation)

**Files:**
- Create: `mcp/bridge/cmd_compare.lua`
- Test: `mcp/tests/test_compare.py`

**Interfaces:**
- Consumes: `json_out.numbers` (Task 1), loadout switching helper from Task 3.
- Produces (Lua), all return `{before: {..numbers..}, after: {..numbers..}}` or for lists `[{label, before, after}]`, and leave `save_xml()` byte-identical:
  - `compare_items {slot, items: [str]}` → `[{index, name, before, after}]`. Item via `new("Item"):Item(text)`; if `item.base == nil` → `error({type="ItemError", message="Unknown item base: <first lines>"})` for that entry only (entry gets `error` field instead of `after`). Calc via `build.calcsTab:GetMiscCalculator()` → `calcFunc({repSlotName=slot, repItem=item})`; `before` = `calcFunc({})`. Unknown slot (not in `build.itemsTab.slots`) → `SlotError`.
  - `compare_passives {add: [int], remove: [int]}` → calcFunc with `addNodes`/`removeNodes` keyed by node objects (`build.spec.nodes[id]`). For `add`, include the node's path (`node.path` nodes not yet allocated), as `PassiveTreeView.lua:1989-1991` does. Unknown id → `NodeError`.
  - `compare_config {changes: {key: value}}` → copy `build.configTab.input`, apply, `configTab:BuildModList()`, `build.buildFlag = true`, run OnFrame, read `mainOutput`; then restore the copy, `BuildModList()`, recalc. Unknown key (not in `Modules/ConfigOptions.lua` var list) → `ConfigError`.
  - `compare_gems {group: int, change: {op: "replace"|"add"|"remove"|"level"|"quality", gem?: str, with?: str, value?: int}}` → modify `build.skillsTab.socketGroupList[group].gemList`, `build.skillsTab:ProcessSocketGroup(group)` (check exact name in SkillsTab.lua), recalc, read, restore deep copy, recalc. Unknown gem name → `GemError`.
  - `node_power {stat: str, limit=15}` → top unallocated nodes by gain in `stat`: for each unallocated non-ascendancy node reachable (has `node.path`), `calcFunc({addNodes = path set})`; return `[{id, name, gain, gainPerPoint, pathLength}]` sorted by `gainPerPoint`. (Simple loop; PoB's `PowerBuilder` is a coroutine for the GUI — don't use it.)
- Python side (Task 8) turns before/after into `stats.diff`.

- [ ] **Step 1: Failing tests** (new_build each):
  - `test_compare_item_adds_life`: helmet text `"Rarity: Rare\nTest Hat\nRusted Greathelm\n+50 to maximum Life\n"` in slot `"Helmet"` → `after["Life"] > before["Life"]` (verified: 65 → 118).
  - `test_compare_item_unknown_base`: base `"Iron Cap"` → entry has `error.type == "ItemError"`, bridge alive.
  - `test_compare_unknown_slot` → `BridgeError` type `SlotError`.
  - `test_compare_does_not_mutate`: `save_xml()` identical before/after each compare command.
  - `test_compare_passives_life_node`: pick first `search_passives("maximum Life")` node; add → `after["Life"] >= before["Life"]`.
  - `test_compare_config_unknown_key` → `ConfigError`.
  - `test_node_power_returns_sorted`: `node_power(stat="Life", limit=5)` → ≤5 entries, `gainPerPoint` non-increasing.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(mcp): what-if comparison commands`.

---

### Task 5: Modify commands

**Files:**
- Create: `mcp/bridge/cmd_modify.lua`
- Test: `mcp/tests/test_modify.py`

**Interfaces:**
- Consumes: validation helpers and gem-change logic from Task 4 (factor them into a shared local module `mcp/bridge/edit_util.lua` when implementing Task 4, reuse here).
- Produces (Lua), each recalculates and returns `stats` (curated keys passed in by Python as `keys`) after the change:
  - `equip_item {slot, item}` → `new("Item"):Item(text)`, validate base, `itemsTab:AddItem(item, true)`, `itemsTab.slots[slot]:SetSelItemId(item.id)`, `itemsTab:PopulateSlots()`, `build.buildFlag = true`.
  - `set_passives {add, remove}` → `build.spec:AllocNode(node)` / `DeallocNode(node)`, then `build.spec:BuildAllDependsAndPaths()`, `build.buildFlag = true`. Unknown id → `NodeError`. Over-allocation is allowed (as in PoB); return `pointsUsed`/`pointsAvailable` in the result so Claude can warn.
  - `set_gems {group, change}` (same `change` shape as Task 4).
  - `set_config {changes}`.
  - `set_main_skill {group}` → `build.mainSocketGroup = group`.

- [ ] **Step 1: Failing tests**: `test_equip_item_persists_in_xml` (after equip, `save_xml()` contains `"Rusted Greathelm"`, `stats(["Life"])` = 118), `test_set_passives_alloc_and_dealloc` (alloc then dealloc returns to initial `pointsUsed`), `test_set_config_roundtrip`, `test_equip_unknown_base_raises_itemerror`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(mcp): build modification commands`.

---

### Task 6: OAuth and PoE API client

**Files:**
- Create: `mcp/src/pob2_mcp/auth.py`, `mcp/src/pob2_mcp/poeapi.py`
- Test: `mcp/tests/test_auth.py`, `mcp/tests/test_poeapi.py`

**Interfaces:**
- Produces: `class TokenStore(path: Path)`: `load() -> Token | None`, `save(Token)` (chmod 600, atomic). `@dataclass Token(access_token: str, refresh_token: str, expires_at: float)`.
- Produces: `class Auth(store: TokenStore, http: httpx.Client, client_id: str)`: `start() -> str` (generates 64-byte verifier, S256 challenge base64url without padding, 16-hex state; keeps pending verifier/state in memory **and** in `<data>/pending_login.json` so a server restart between start and finish still works; returns authorize URL with params `client_id, response_type=code, scope, state, code_challenge, code_challenge_method=S256, redirect_uri`), `finish(redirect_url_or_code: str) -> None` (parses `code` and `state` from URL query; bare code allowed; state mismatch → `AuthError`; POST form to token URL with `client_id, grant_type=authorization_code, code, redirect_uri, scope, code_verifier`), `access_token() -> str` (refresh via `grant_type=refresh_token` if `expires_at - 60 < now`; no token → `AuthError("not logged in")`), `status() -> dict` (`logged_in`, `expires_at`).
- Produces: `class PoeApi(auth: Auth, http: httpx.Client)`: `list_characters() -> list[dict]` (`[{name, class, level, league}]` from `{"characters": [...]}`), `get_character(name) -> dict` (returns inner `character`). On 401: force refresh once and retry. On 429: raise `RateLimited(retry_after: int)` using `Retry-After` header, else max penalty seconds from `X-Rate-Limit-*-State` (format `hits:period:penalty,...`). Header `User-Agent: pob2-mcp/0.1`.

- [ ] **Step 1: Failing tests** with `httpx.MockTransport`: `test_start_url_params`, `test_finish_with_redirect_url`, `test_finish_state_mismatch`, `test_finish_after_restart_uses_pending_file`, `test_refresh_when_expired`, `test_token_file_mode_600`, `test_list_characters`, `test_401_refreshes_once`, `test_429_raises_rate_limited` (header `X-Rate-Limit-Account-State: 1:10:60` → `retry_after == 60`).
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(mcp): PoE OAuth login and character API`.

---

### Task 7: Character import

**Files:**
- Create: `mcp/bridge/cmd_import.lua`, `mcp/tests/fixtures/character_min.json`
- Test: `mcp/tests/test_import.py`

**Interfaces:**
- Produces (Lua): `import_character_json {json: str}` → `new_build`-equivalent reset, decode, then `build.importTab:ImportItemsAndSkills(char)`, `build.importTab:ImportPassiveTreeAndJewels(char)`, `build.importTab:GuessMainSocketGroup()` if exists, set build name to `char.name`, recalc; returns `summary`. Must work with the import option controls at their defaults (`charImportItemsClearSkills`/`ClearItems` = true for a fresh import).
- Fixture: build `character_min.json` from the payload shapes in `spec/System/TestImportReimport_spec.lua:25-50` and `spec/System/TestImportTab_spec.lua:60-90` — fields `name`, `class` (e.g. `"Witch2"`), `league`, `level` 30, `equipment` with one helmet (`typeLine: "Rusted Greathelm"`, `inventoryId: "Helm"`, `explicitMods: ["+50 to maximum Life"]`, `frameType: 2`), `skills: []`, `jewels: []`, `passives: {hashes: [<3 real node ids reachable from Witch start>], specialisations: {}, skill_overrides: {}, jewel_data: {}, quest_stats: {}}`.

- [ ] **Step 1: Failing tests**: `test_import_fixture` (summary level 30, class Witch, `items()` contains the helmet, `passives()` has 3 allocated), `test_import_invalid_json_raises`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(mcp): character import from API JSON`.

---

### Task 8: Service layer and MCP tools

**Files:**
- Create: `mcp/src/pob2_mcp/service.py`, `mcp/src/pob2_mcp/server.py`
- Test: `mcp/tests/test_server.py`

**Interfaces:**
- Consumes: everything above.
- Produces: `class PobService(bridge, store, auth, api)` with one method per tool below. Pattern per call: `store.read(name)` → `bridge.call("load_xml", xml=..., name=name)` only if a different build/version is active (track `(name, mtime)`), → command → for modifying tools `store.write(name, bridge.call("save_xml"))`. Compare results go through `stats.diff`.
- Produces (MCP tools in `server.py`, FastMCP, each with a German+English one-line description; errors returned as tool errors with the `BridgeError`/`AuthError`/`RateLimited` message):
  `login_start`, `login_finish(redirect_url)`, `login_status`, `list_characters`, `import_character(name, build_name=None)` (default build name = character name; overwrites only that build), `list_builds`, `copy_build(src, dst)`, `delete_build(name)`, `import_build_code(code, name)`, `export_build_code(name)`, `get_build_summary(name, loadout=None)`, `get_stats(name, keys=None, loadout=None)` (default keys = `CURATED_STATS`), `get_items`, `get_skills`, `get_passives`, `get_config`, `search_passives(name, query)`, `compare_items(name, slot, item_texts, loadout=None)`, `compare_passives(name, add=[], remove=[], loadout=None)`, `compare_gems(name, group, change, loadout=None)`, `compare_config(name, changes, loadout=None)`, `node_power(name, stat="CombinedDPS", limit=15, loadout=None)`, `equip_item`, `set_passives`, `set_gems`, `set_config`, `set_main_skill`.
- `main()` runs `FastMCP("pob2").run()` over stdio; bridge starts lazily on first tool call.

- [ ] **Step 1: Failing tests** using FastMCP's in-memory client (`mcp` SDK test client / `create_connected_server_and_client_session`) with tmp data dir and mocked `PoeApi`: `test_tools_listed` (all names above present), `test_import_code_compare_equip_flow` (import code of an empty build → `compare_items` shows Life delta 53 → `equip_item` → `get_stats` Life 118 → `export_build_code` decodes to XML containing `Rusted Greathelm`), `test_import_character_uses_api_mock` (fixture JSON), `test_tool_error_is_readable` (unknown build name → error text mentions the name).
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS (full suite).
- [ ] **Step 5: Commit** `feat(mcp): MCP server tools`.

---

### Task 9: README and Claude Code registration

**Files:**
- Create: `mcp/README.md`

- [ ] **Step 1:** README (German): what it is, setup (`python3 -m venv`, `pip install -e`), remote login flow (open link on any device → copy address bar URL after the failing localhost page → `login_finish`), data dir, env vars (`POB2_MCP_DATA`, `POB2_MCP_CLIENT_ID`), limitations (no trade, on-demand import).
- [ ] **Step 2:** Register: `claude mcp add --scope user pob2 -- <repo>/mcp/.venv/bin/pob2-mcp`. Verify with `claude mcp list` → `pob2` connected.
- [ ] **Step 3:** Smoke test in a fresh Claude Code session: call `list_builds` and `import_build_code` with a real build code; compare a few curated stats with PoB GUI values if the user can check (otherwise note as pending in the hand-off).
- [ ] **Step 4: Commit** `docs(mcp): README and setup`.
