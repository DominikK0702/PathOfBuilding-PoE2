# PoB2 MCP-Server – Design

Stand: 2026-11-26

## Zweck und Warum

Der Nutzer spielt einen oder mehrere PoE2-Charaktere (PoE2 1.0 steht bevor) und will, dass Claude ihn **laufend nebenbei** bei Build und Ausrüstung optimal berät. Dafür soll Claude über einen MCP-Server direkt mit der PoB2-Rechen-Engine arbeiten: Charaktere aus dem Spiel einlesen, Builds planen und verändern, und vor allem **exakt durchrechnen**, was eine Änderung bringt („ist dieses Item besser?“, „was bringen diese Passivpunkte?“), statt zu schätzen.

„Laufend nebenbei“ heißt **auf Zuruf** (vom Nutzer entschieden): Der Nutzer sagt z. B. „neues Item, schau mal“ oder „bin Level 52, was jetzt?“, Claude importiert dann frisch und rechnet. Kein automatischer Hintergrund-Abgleich.

Der Nutzer arbeitet oft **per Remote-Session** (kein Zugriff auf eine lokale GUI, kein sudo auf dem Rechner, auf dem der Server läuft).

## Ziele

1. **Charakter-Import aus dem Spiel** über den PoE-Account (OAuth, `api.pathofexile.com`, Realm `poe2`): Liste der Charaktere, einzelnen Charakter als Build laden.
2. **Builds verwalten**: mehrere benannte Builds (pro Charakter mindestens „aktueller Stand“ und beliebige Planungsvarianten), als normale PoB-Build-XML-Dateien gespeichert.
3. **Build verstehen**: Zusammenfassung mit Skills/Main-Skill, Items je Slot, Passivbaum (Klasse, Ascendancy, Anzahl Punkte, Notables/Keystones) und den wichtigsten berechneten Werten (DPS-Werte, Life/ES/Mana, Resistenzen, Effective HP/Max-Hit-Werte, Spirit, Block/Evasion/Armour usw.).
4. **Was-wäre-wenn-Vergleiche** über die echte Engine:
   - Item (als Item-Text, z. B. Ctrl+C aus dem Spiel) in einem Slot gegen das aktuelle tauschen → Stat-Differenzen.
   - Mehrere Kandidaten-Items für einen Slot auf einmal vergleichen.
   - Passive-Knoten hinzufügen/entfernen → Stat-Differenzen.
   - Gem/Support ändern → Stat-Differenzen.
   - Konfigurationsoptionen setzen (z. B. Gegner-Zustände, Boss-Typ), die die Rechnung beeinflussen.
5. **Änderungen übernehmen**: ein Vergleich kann in einen Build (meist eine Planungsvariante) übernommen und gespeichert werden.
6. **Schwachstellen-Hinweise** als Rohdaten: Werte wie Resistenzen unter Cap, niedrige EHP, ungenutzte Punkte – die Bewertung/Beratung macht Claude, der Server liefert die Fakten.
7. **Rückweg in die PoB-GUI**: jeder Build lässt sich als PoB-Import-Code exportieren, den der Nutzer in PoB auf einem beliebigen Gerät einfügen kann. Umgekehrt kann ein PoB-Import-Code (oder pobb.in-Link-Inhalt) als Build geladen werden.
8. **Mehrere Charaktere** sauber getrennt.

## Nicht-Ziele (vorerst)

- **Trade-Suche / Preise** – bewusst zweite Ausbaustufe. Die Architektur soll sie später erlauben (PoB hat `TradeQuery*`), aber nichts davon wird jetzt gebaut.
- Automatischer Abgleich mit dem Spielcharakter (Polling, Änderungserkennung, Hintergrunddienst). Import nur auf Anfrage.
- Automatische Vollsuche/„Optimizer“ über den ganzen Baum. Einzelne Knoten-Vergleiche und PoBs vorhandene „Power“-Berechnung je Knoten sind ok, ein globaler Optimierer nicht.
- Änderungen an PoB-Quelldateien unter `src/` oder an generierten Daten.
- GUI-Integration in PoB.

## Anti-Ziele (wäre ein Fehlschlag, selbst wenn es technisch läuft)

- Werte, die von dem abweichen, was die PoB-GUI für denselben Build anzeigt. Der Server muss die echte Engine benutzen, keine Nachbildung.
- Upstream-Updates von PoB (gerade rund um 1.0) können nicht mehr problemlos gemerged werden.
- Ein Import, der jedes Mal einen umständlichen Login braucht.
- Der Server stürzt bei einem kaputten Item-Text oder Build ab und muss neu gestartet werden.

## Rahmenbedingungen (verifiziert)

- **Headless-Betrieb funktioniert**: `src/HeadlessWrapper.lua` startet PoB ohne Fenster mit dem System-`luajit` (LuaJIT 2.1, vorhanden). Start inkl. Daten ≈ 1,4 s. Globale Helfer: `newBuild()`, `loadBuildFromXML(xml, name)`, `loadBuildFromJSON(json)`; danach `build` (Build-Modul) mit `build.calcsTab.mainOutput`, `build.itemsTab`, `build.skillsTab`, `build.treeTab`, `build.configTab`, `build.importTab`.
- **Zwei Stolpersteine, beide gelöst ohne PoB-Dateien zu ändern** (durch eine Probe bestätigt):
  1. Alle PoB-Lua-Dateien beginnen mit `#@ SimpleGraphic`; das System-LuaJIT überspringt diese Zeile beim `dofile` nicht. → Die Brücke ersetzt `dofile`/`loadfile` durch eine Variante, die eine führende `#`-Zeile entfernt.
  2. Native Bibliothek `lua-utf8` fehlt, und es gibt kein sudo. PoB nutzt sie nur für Tausendertrenner-Formatierung (`Modules/Common.lua:816ff`: `reverse`, `gsub`, `find`, `sub`) und Caret-Bewegung in GUI-Textfeldern (`Classes/EditControl.lua`: `match`, `next`). → Reiner-Lua-Ersatz über `package.preload["lua-utf8"]` (string-Funktionen + UTF-8-fähiges `reverse`). Keine nativen Abhängigkeiten.
- LUA_PATH muss `../runtime/lua/?.lua;../runtime/lua/?/init.lua` enthalten (dkjson, xml, base64, sha2 liegen dort), Arbeitsverzeichnis ist `src/`.
- **Headless gibt es keine Netzwerkfunktionen** (`lcurl` wird vom Wrapper ausgeblendet, Downloads/Sub-Skripte sind Stubs). → Alle HTTP-Aufrufe (OAuth, Charakter-API) macht die Python-Seite; der Lua-Seite wird nur das JSON übergeben (`loadBuildFromJSON`-Weg über `importTab:ImportItemsAndSkills` + `ImportPassiveTreeAndJewels`).
- Ebenso sind `Deflate`/`Inflate` headless nicht verlässlich → Import-Codes (base64url + zlib um `build:SaveDB("code")`-XML, siehe `Classes/ImportTab.lua:136` und `:263`) erzeugt/liest die Python-Seite.
- **OAuth**: PoB nutzt `client_id=pob`, PKCE (S256), Scopes u. a. `account:profile`, `account:leagues`, `account:characters`, Redirect auf `http://localhost:<49082–49084>` (`Classes/PoEAPI.lua`). Auf diesem Rechner existiert **keine** PoB-Installation mit gespeichertem Token (kein Wine-Prefix, keine Settings.xml). Der Server muss den Login also selbst können – und zwar remote-tauglich (siehe unten).
- Python 3 und Node sind vorhanden; kein Docker-Daemon, kein sudo.

## Ansätze

1. **Python-MCP-Server + dauerhaft laufender headless PoB-Prozess (gewählt).** Python (offizielles MCP-SDK, FastMCP, stdio-Transport) startet einmal `luajit` mit einem Brückenskript; Kommunikation zeilenweise JSON über stdin/stdout. PoB bleibt geladen, jede Anfrage ist schnell. Nachteil: zwei Sprachen und ein eigenes kleines Protokoll.
2. MCP-Server komplett in Lua im PoB-Prozess. Ein Prozess, aber MCP-Protokoll von Hand ohne SDK, und jeder PoB-Fehler reißt den Server mit.
3. Pro Anfrage PoB neu starten. Am einfachsten, aber jede Frage kostet die volle Ladezeit; Mehrfachvergleiche werden zäh.

Der Nutzer hat Ansatz 1 gewählt („du weißt was besser ist“). Python statt TypeScript ist Claudes Wahl: FastMCP ist am schlanksten, und zlib/HTTP/OAuth sind in der Standardbibliothek bzw. mit `httpx` trivial.

## Architektur

```
Claude ⇄ (MCP stdio) ⇄ Python-Server ⇄ (JSON-Zeilen über stdin/stdout) ⇄ luajit + Bridge.lua + PoB (headless)
                           │
                           ├─ OAuth + PoE-API (HTTP)
                           ├─ Build-Ablage (XML-Dateien)
                           └─ Import-Codes (zlib/base64url)
```

- **Ort**: alles in einem neuen Top-Level-Ordner `mcp/` im Fork. Keine Änderungen unter `src/`. Die Bridge wird mit Arbeitsverzeichnis `src/` gestartet und lädt PoB über `HeadlessWrapper.lua`.
- **Python-Seite** (`mcp/`, Paket mit `pyproject.toml`, ausführbar via `uv run` oder venv – Builder-Entscheidung): MCP-Tools, Prozessverwaltung der Bridge (Start, Neustart bei Absturz/Timeout, eine Anfrage zur Zeit), OAuth, API-Client, Build-Ablage, Code-Kodierung.
- **Lua-Seite** (`mcp/bridge/Bridge.lua` + `utf8shim.lua`): Lader-Patch, utf8-Ersatz, startet HeadlessWrapper, liest JSON-Befehle von stdin, antwortet mit genau einer JSON-Zeile pro Befehl. Jeder Befehl läuft in `pcall`; Fehler werden als Fehlerantwort zurückgegeben, nicht als Absturz. PoB-Konsolenausgaben (`ConPrintf`, `print`) dürfen das Protokoll nicht verunreinigen → stdout für das Protokoll reservieren (z. B. eigenes Datei-Handle/Präfix oder `print`/`ConPrintf` auf stderr umleiten).
- **Zustand**: Die Bridge hält genau einen „aktiven“ Build geladen. Python merkt sich, welcher Build aktiv ist, und lädt bei Bedarf um (XML laden ist billig). Was-wäre-wenn-Vergleiche verändern den aktiven Build **nicht** dauerhaft: entweder über PoBs Misc-Calculator (`CalcsTabClass:GetMiscCalculator`, so macht es auch die GUI für Tooltips) oder durch Ändern → Rechnen → Zurücksetzen. Übernahme erfolgt nur über ein explizites Tool.

## Login (remote-tauglich)

Der Nutzer sitzt oft nicht am Server-Rechner. Ablauf:

1. Tool `login_start` erzeugt PKCE-Verifier/Challenge und State und gibt die Authorize-URL zurück (gleiche Parameter wie `PoEAPI.lua`, Redirect `http://localhost:49082`).
2. Der Nutzer öffnet die URL auf irgendeinem Gerät und meldet sich an. GGG leitet auf `localhost:49082/?code=…&state=…` um; auf einem fremden Gerät schlägt die Seite fehl, aber **die URL in der Adresszeile enthält den Code**.
3. Tool `login_finish(redirect_url)` nimmt diese URL (oder nur den Code), prüft State, tauscht den Code gegen Access-/Refresh-Token.
4. Tokens werden lokal gespeichert (Datei nur für den Nutzer lesbar, außerhalb des Repos) und automatisch per Refresh-Token erneuert, sodass der Login nur selten nötig ist.

Optional, falls Server und Browser doch auf demselben Rechner sind: zusätzlich kurz auf `localhost:49082` lauschen und den Code automatisch abgreifen. Nicht zwingend.

Hinweis: Der Server verwendet PoBs OAuth-Client-ID `pob`, weil er PoB-Code ausführt und als Teil dieses Forks läuft. Sollte GGG das ablehnen oder die ID sich ändern, ist die Client-ID konfigurierbar.

## MCP-Tools (Vorschlag, Zuschnitt darf der Builder verfeinern)

Konto/Import:
- `login_start`, `login_finish(redirect_url)`, `login_status`
- `list_characters(league?)` – Name, Klasse/Ascendancy, Level, Liga
- `import_character(name, build_name?)` – holt den Charakter und speichert ihn als Build (Standardname: Charaktername; erneuter Import aktualisiert den „aktuellen Stand“, Planungsvarianten bleiben unberührt)

Builds:
- `list_builds`, `copy_build(src, dst)`, `delete_build(name)`
- `import_build_code(code, name)` – PoB-Import-Code laden
- `export_build_code(name)` – PoB-Import-Code erzeugen

Lesen:
- `get_build_summary(name)` – Klasse, Level, Main-Skill, Kern-Stats
- `get_stats(name, keys?)` – Werte aus `mainOutput` (ohne `keys`: kuratierte Liste der wichtigsten; mit `keys`: genau diese)
- `get_items(name)`, `get_skills(name)`, `get_passives(name)`, `get_config(name)`
- `search_passives(name, query)` – Knoten nach Name/Text finden (für Knoten-IDs)

Vergleichen (ändern nichts):
- `compare_items(name, slot, item_texts[])` – Stat-Differenzen je Kandidat gegen das aktuelle Item
- `compare_passives(name, add_nodes[], remove_nodes[])`
- `compare_gems(name, socket_group, change)`
- `compare_config(name, changes)`
- `node_power(name, stat)` – PoBs „Power“-Report: was einzelne nicht vergebene Knoten für einen Wert bringen

Ändern (speichert):
- `equip_item(name, slot, item_text)`, `set_passives(name, add[], remove[])`, `set_gems(...)`, `set_config(...)`, `set_main_skill(...)`

Alle Vergleichs-Antworten enthalten: vorher, nachher, Differenz absolut und in Prozent – für eine kuratierte Stat-Liste plus alle Werte, die sich um mehr als eine kleine Schwelle ändern.

## Loadouts innerhalb eines Builds (Claudes Entscheidung)

Eine PoB-Build-Datei kann mehrere Baum-Specs, Item-Sets und Skill-Sets (Loadouts) enthalten, z. B. pro Leveling-Phase. Alle Lese-, Vergleichs- und Änderungs-Tools arbeiten standardmäßig auf dem **aktiven** Set und nehmen optional einen Parameter `loadout` (Name oder Index) entgegen. `list_builds`/`get_build_summary` listen die vorhandenen Loadouts. Speichern und `export_build_code` erhalten alle nicht angefassten Sets unverändert. Planungsvarianten bleiben trotzdem bevorzugt eigene Dateien (einfacher für Claude zu adressieren); Loadouts werden vor allem unterstützt, damit importierte GUI-Builds voll nutzbar sind.

## Ablage

- Builds als PoB-XML in einem Datenordner außerhalb des Repos (Standard: `~/.local/share/pob2-mcp/builds/`, per Umgebungsvariable änderbar), Unterordner je Charakter erlaubt.
- Tokens unter `~/.local/share/pob2-mcp/` mit Dateirechten 600.

## Registrierung in Claude Code

Am Ende wird der Server per `claude mcp add` (Scope user) registriert, damit er in jeder Sitzung verfügbar ist. Startbefehl und benötigte Umgebung (LUA_PATH, Arbeitsverzeichnis) kapselt der Python-Server selbst.

## Tests

- Python-Tests (pytest) für Protokoll, Code-Kodierung, OAuth-Hilfen (PKCE, URL-Parsing), Ablage.
- Integrationstests, die die echte Bridge starten: leerer Build → Stats; Item-Text ausrüsten → Stat steigt erwartbar (Muster wie in `spec/System/TestAttacks_spec.lua`: `itemsTab:CreateDisplayItemFromRaw` + `AddDisplayItem`); Import-Code hin und zurück; JSON-Charakterimport mit einer gespeicherten Beispielantwort (keine echten API-Aufrufe in Tests).
- Abgleich mit der GUI: mindestens ein realer Build, dessen Kernwerte mit der PoB-GUI übereinstimmen (manuell, sobald der Nutzer Zugriff hat).

## Dem Builder überlassen

- Genaues JSON-Protokoll zwischen Python und Lua, Fehlerformat, Timeouts.
- Konkrete kuratierte Stat-Liste und Differenz-Schwelle.
- Paketverwaltung (uv/venv), Projektlayout innerhalb von `mcp/`.
- Ob Vergleiche über Misc-Calculator oder Ändern+Zurücksetzen laufen (Hauptsache: aktiver Build bleibt unverändert, Werte = GUI-Werte).
- Feinzuschnitt der Tools (zusammenlegen/aufteilen), solange die Ziele abgedeckt sind.
