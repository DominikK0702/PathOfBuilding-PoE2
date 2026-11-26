import pytest

from pob2_mcp.bridge import BridgeError

HELMET = "Rarity: Rare\nTest Hat\nRusted Greathelm\n+50 to maximum Life\n"
# Format of an in-game Ctrl+C copy (PoE2)
GAME_COPY = """Item Class: Helmets
Rarity: Rare
Doom Crown
Rusted Greathelm
--------
Armour: 30
--------
Requirements:
Level: 5
--------
Item Level: 20
--------
+40 to maximum Life
+20% to Fire Resistance
"""
BAD_BASE = "Rarity: Rare\nTest Hat\nIron Cap\n+50 to maximum Life\n"


def life_node(bridge):
    hits = bridge.call("search_passives", query="to maximum Life", limit=50)
    return next(h["id"] for h in hits if h["type"] in ("Normal", "Notable"))


def test_compare_item_adds_life(fresh):
    [r] = fresh.call("compare_items", slot="Helmet", items=[HELMET])
    assert r["before"]["Life"] == 65
    assert r["after"]["Life"] == 118
    assert r["name"].startswith("Test Hat")


def test_compare_game_copy_text(fresh):
    [r] = fresh.call("compare_items", slot="Helmet", items=[GAME_COPY])
    assert r["after"]["Life"] > r["before"]["Life"]
    assert r["after"]["FireResist"] > r["before"]["FireResist"]


def test_compare_item_default_slot(fresh):
    [r] = fresh.call("compare_items", items=[HELMET])
    assert r["slot"] == "Helmet"


def test_compare_multiple_items(fresh):
    rows = fresh.call("compare_items", slot="Helmet", items=[HELMET, GAME_COPY])
    assert [r["index"] for r in rows] == [1, 2]


def test_compare_item_unknown_base(fresh):
    [r] = fresh.call("compare_items", slot="Helmet", items=[BAD_BASE])
    assert r["error"]["type"] == "ItemError"
    assert "after" not in r
    assert fresh.call("ping") == "pong"


def test_compare_item_wrong_slot(fresh):
    [r] = fresh.call("compare_items", slot="Gloves", items=[HELMET])
    assert r["error"]["type"] == "SlotError"


def test_compare_unknown_slot(fresh):
    with pytest.raises(BridgeError) as e:
        fresh.call("compare_items", slot="Hat Rack", items=[HELMET])
    assert e.value.type == "SlotError"


def test_compare_does_not_mutate(fresh):
    before = fresh.call("save_xml")
    fresh.call("compare_items", slot="Helmet", items=[HELMET])
    fresh.call("compare_passives", add=[life_node(fresh)], remove=[])
    fresh.call("compare_config", changes={"conditionStationary": 1})
    fresh.call("compare_gems", group=1, change={"op": "add", "gem": "Fireball"})
    assert fresh.call("save_xml") == before
    assert fresh.call("stats", keys=["Life"])["Life"] == 65


def test_compare_passives_life_node(fresh):
    r = fresh.call("compare_passives", add=[life_node(fresh)], remove=[])
    assert r["after"]["Life"] > r["before"]["Life"]
    assert r["pathLength"] >= 1


def test_compare_passives_unknown_node(fresh):
    with pytest.raises(BridgeError) as e:
        fresh.call("compare_passives", add=[999999999], remove=[])
    assert e.value.type == "NodeError"


def test_compare_config_unknown_key(fresh):
    with pytest.raises(BridgeError) as e:
        fresh.call("compare_config", changes={"definitelyNotAnOption": True})
    assert e.value.type == "ConfigError"


def test_compare_config_wrong_type(fresh):
    with pytest.raises(BridgeError) as e:
        fresh.call("compare_config", changes={"conditionMoving": "yes"})
    assert e.value.type == "ConfigError"


def test_compare_gems_new_group_adds_dps(fresh):
    r = fresh.call("compare_gems", group=1, change={"op": "add", "gem": "Fireball"})
    assert r["after"].get("CombinedDPS", 0) > r["before"].get("CombinedDPS", 0)


def test_compare_gems_unknown_gem(fresh):
    with pytest.raises(BridgeError) as e:
        fresh.call("compare_gems", group=1, change={"op": "add", "gem": "Fireballz Supreme"})
    assert e.value.type == "GemError"


def test_compare_gems_bad_group(fresh):
    with pytest.raises(BridgeError) as e:
        fresh.call("compare_gems", group=5, change={"op": "level", "gem": "Fireball", "value": 3})
    assert e.value.type == "GemError"


def test_node_power_returns_sorted(fresh):
    rows = fresh.call("node_power", stat="Life", limit=5)
    assert 1 <= len(rows) <= 5
    per = [r["gainPerPoint"] for r in rows]
    assert per == sorted(per, reverse=True)
    assert all(r["gain"] > 0 for r in rows)


def test_compare_passives_remove_after_alloc_is_noop_error(fresh):
    with pytest.raises(BridgeError) as e:
        fresh.call("compare_passives", add=[], remove=[life_node(fresh)])
    assert e.value.type == "ArgError"


def test_failed_compare_restores_build(fresh):
    before = fresh.call("save_xml")
    with pytest.raises(BridgeError):
        fresh.call("compare_gems", group=1, change={"op": "add", "gem": "Nope Gem"})
    with pytest.raises(BridgeError):
        fresh.call("compare_config", changes={"conditionMoving": True, "bogus": 1})
    assert fresh.call("save_xml") == before
