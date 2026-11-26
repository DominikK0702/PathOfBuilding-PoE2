import json
from pathlib import Path

import pytest

from pob2_mcp.bridge import BridgeError

FIXTURE = Path(__file__).parent / "fixtures" / "character_min.json"


def load(name="character_min.json"):
    return json.loads((Path(__file__).parent / "fixtures" / name).read_text())


def test_import_fixture(fresh):
    s = fresh.call("import_character_json", json=FIXTURE.read_text())
    assert s["level"] == 30
    assert s["class"] == "Witch"
    assert s["name"] == "Fixture Witch"
    items = fresh.call("items")
    assert [i["base"] for i in items] == ["Rusted Greathelm"]
    assert len(fresh.call("passives")["allocated"]) == 3
    skills = fresh.call("skills")
    assert skills["groups"][0]["gems"][0]["name"] == "Fireball"
    assert fresh.call("stats", keys=["CombinedDPS"])["CombinedDPS"] > 0


def test_reimport_replaces_items(fresh):
    fresh.call("import_character_json", json=FIXTURE.read_text())
    data = load()
    data["equipment"][0]["explicitMods"] = ["+5 to maximum Life"]
    fresh.call("import_character_json", json=json.dumps(data))
    assert len(fresh.call("items")) == 1


def test_import_ascendancy_class(fresh):
    data = load()
    data["class"] = "Infernalist"
    s = fresh.call("import_character_json", json=json.dumps(data))
    assert s["class"] == "Witch"
    assert s["ascendancy"] == "Infernalist"


def test_import_unknown_class(fresh):
    data = load()
    data["class"] = "Bard"
    with pytest.raises(BridgeError) as e:
        fresh.call("import_character_json", json=json.dumps(data))
    assert e.value.type == "ImportError"
    assert fresh.call("ping") == "pong"


def test_import_invalid_json_raises(fresh):
    with pytest.raises(BridgeError) as e:
        fresh.call("import_character_json", json="{not json")
    assert e.value.type == "ImportError"


def test_import_missing_sections_tolerated(fresh):
    data = {"name": "Bare", "class": "Witch", "level": 2}
    s = fresh.call("import_character_json", json=json.dumps(data))
    assert s["level"] == 2


def test_reimport_keeps_resistance_penalty(fresh):
    # PoB's importer always resets the act penalty to Endgame; a re-import must keep the user's choice.
    fresh.call("import_character_json", json=FIXTURE.read_text())
    fresh.call("set_config", changes={"resistancePenalty": -10})
    fresh.call("load_xml", xml=fresh.call("save_xml"), name="Fixture Witch")  # like the server: build reloaded from disk
    fresh.call("import_character_json", json=FIXTURE.read_text(), keep_build=True)
    assert fresh.call("config").get("resistancePenalty") == -10
    saved = fresh.call("save_xml")
    assert 'name="resistancePenalty"' in saved and 'number="-10"' in saved
