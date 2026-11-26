# pob2-mcp – Path of Building (PoE2) als MCP-Server

Lässt Claude direkt mit der PoB2-Rechen-Engine arbeiten: Charaktere vom PoE-Account importieren,
Builds verwalten, Items/Passives/Gems/Config **exakt** vergleichen und Änderungen übernehmen.
PoB läuft dabei headless (ohne Fenster) im Hintergrund; an den PoB-Dateien unter `src/` wird nichts geändert.

## Voraussetzungen

- `luajit` (2.1) im `PATH`
- Python ≥ 3.11
- keine nativen Lua-Module nötig (der `lua-utf8`-Ersatz ist eingebaut), kein sudo

## Installation

```bash
cd mcp
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest -q          # optional: Tests (startet PoB headless)
claude mcp add --scope user pob2 -- "$PWD/.venv/bin/pob2-mcp"
```

## Login (funktioniert auch aus einer Remote-Session)

1. Claude ruft `login_start` auf und gibt dir einen Link.
2. Öffne den Link auf **irgendeinem** Gerät (z. B. Handy) und melde dich bei pathofexile.com an.
3. Danach versucht der Browser `http://localhost:49082/?code=…` zu öffnen – eine Fehlerseite ist normal.
4. Kopiere die **komplette Adresse** aus der Adresszeile und gib sie Claude (`login_finish`).

Der Login wird gespeichert und automatisch erneuert. Ein neuer Login ist nur nötig, wenn GGG den
Refresh-Token verwirft.

## Daten

| Was | Ort |
|---|---|
| Builds (PoB-XML) | `~/.local/share/pob2-mcp/builds/*.xml` |
| Login-Token (Rechte 600) | `~/.local/share/pob2-mcp/token.json` |
| PoB-Log | `~/.local/share/pob2-mcp/bridge.log` |

Umgebungsvariablen: `POB2_MCP_DATA` (Datenordner), `POB2_MCP_CLIENT_ID` (OAuth-Client-ID, Standard `pob`),
`POB2_MCP_REPO` (Repo-Pfad, wird sonst automatisch ermittelt).

## Tools (Auswahl)

- Konto: `login_start`, `login_finish`, `login_status`, `list_characters`, `import_character`
- Builds: `list_builds`, `new_build`, `copy_build`, `delete_build`, `import_build_code`, `export_build_code`
- Lesen: `get_build_summary`, `get_stats`, `get_items`, `get_skills`, `get_passives`, `get_config`,
  `search_passives`, `search_config_options`, `list_loadouts`
- Vergleichen (ändert nichts): `compare_items`, `compare_passives`, `compare_gems`, `compare_config`, `node_power`
- Ändern (speichert): `equip_item`, `unequip_item`, `set_passives`, `set_gems`, `set_main_skill`,
  `set_config`, `set_level`, `set_loadout`

`export_build_code` liefert einen Code, den du in PoB unter *Import/Export Build* einfügen kannst.

## Grenzen

- **Noch nicht live getestet:** der echte Login bei pathofexile.com und der Import eines echten Charakters
  (die Tests nutzen nachgebaute API-Antworten). Beim ersten echten Login bitte Rückmeldung geben.
- Rechenwerte stammen aus der PoB-Version dieses Repos. Builds, die mit einer älteren PoB-Version gespeichert
  wurden, können leicht abweichen (z. B. neue Quest-Belohnungen).
- Kein Trade (geplant als zweite Ausbaustufe).
- Import nur auf Anfrage, kein automatischer Abgleich.
- pobb.in-Links müssen vorher aufgelöst werden (Build-Code kopieren).

## Aufbau

```
Claude ⇄ MCP (stdio) ⇄ pob2_mcp (Python) ⇄ JSON-Zeilen ⇄ luajit bridge/bridge.lua ⇄ PoB headless (src/)
```

`bridge/boot.lua` lädt PoB über `src/HeadlessWrapper.lua` (entfernt die `#@`-Kopfzeile der PoB-Dateien,
ersetzt `lua-utf8`, leitet PoB-Ausgaben nach stderr um). Die `cmd_*.lua`-Dateien enthalten die Befehle;
`src/pob2_mcp/` enthält Server, Login, API-Client, Build-Ablage und Build-Codes.
