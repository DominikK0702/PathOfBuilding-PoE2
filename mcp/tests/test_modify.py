import pytest

from pob2_mcp.bridge import BridgeError

HELMET = "Rarity: Rare\nTest Hat\nRusted Greathelm\n+50 to maximum Life\n"
HELMET2 = "Rarity: Rare\nOther Hat\nRusted Greathelm\n+10 to maximum Life\n"


def life_node(bridge):
    hits = bridge.call("search_passives", query="to maximum Life", limit=50)
    return next(h["id"] for h in hits if h["type"] in ("Normal", "Notable"))


def test_equip_item_persists_in_xml(fresh):
    r = fresh.call("equip_item", slot="Helmet", item=HELMET, keys=["Life"])
    assert r["stats"]["Life"] == 118
    assert "Rusted Greathelm" in fresh.call("save_xml")
    assert [i["slot"] for i in fresh.call("items")] == ["Helmet"]


def test_equip_replaces_previous_item(fresh):
    fresh.call("equip_item", slot="Helmet", item=HELMET)
    r = fresh.call("equip_item", slot="Helmet", item=HELMET2, keys=["Life"])
    assert 65 < r["stats"]["Life"] < 118
    items = fresh.call("items")
    assert len(items) == 1 and items[0]["name"].startswith("Other Hat")


def test_equip_survives_save_load(fresh):
    fresh.call("equip_item", slot="Helmet", item=HELMET)
    xml = fresh.call("save_xml")
    fresh.call("new_build")
    fresh.call("load_xml", xml=xml)
    assert fresh.call("stats", keys=["Life"])["Life"] == 118


def test_equip_unknown_base_raises_itemerror(fresh):
    with pytest.raises(BridgeError) as e:
        fresh.call("equip_item", slot="Helmet", item="Rarity: Rare\nX\nIron Cap\n")
    assert e.value.type == "ItemError"
    assert fresh.call("items") == []


def test_equip_wrong_slot(fresh):
    with pytest.raises(BridgeError) as e:
        fresh.call("equip_item", slot="Boots", item=HELMET)
    assert e.value.type == "SlotError"


def test_unequip(fresh):
    fresh.call("equip_item", slot="Helmet", item=HELMET)
    r = fresh.call("unequip_item", slot="Helmet", keys=["Life"])
    assert r["stats"]["Life"] == 65
    assert fresh.call("items") == []


def test_set_passives_alloc_and_dealloc(fresh):
    node = life_node(fresh)
    r = fresh.call("set_passives", add=[node], remove=[], keys=["Life"])
    assert r["pointsUsed"] > 0
    assert r["stats"]["Life"] > 65
    assert any(p["id"] == node for p in fresh.call("passives")["allocated"])
    r2 = fresh.call("set_passives", add=[], remove=[node], keys=["Life"])
    assert r2["pointsUsed"] < r["pointsUsed"]


def test_set_passives_unknown_node(fresh):
    with pytest.raises(BridgeError) as e:
        fresh.call("set_passives", add=[123456789], remove=[])
    assert e.value.type == "NodeError"


def test_set_config_roundtrip(fresh):
    fresh.call("set_config", changes={"conditionStationary": 1})
    assert fresh.call("config") == {"conditionStationary": 1}
    xml = fresh.call("save_xml")
    fresh.call("new_build")
    fresh.call("load_xml", xml=xml)
    assert fresh.call("config") == {"conditionStationary": 1}


def test_set_gems_and_main_skill(fresh):
    fresh.call("set_gems", group=1, change={"op": "add", "gem": "Fireball"})
    r = fresh.call("set_main_skill", group=1, keys=["CombinedDPS"])
    assert r["stats"]["CombinedDPS"] > 0
    skills = fresh.call("skills")
    assert skills["groups"][0]["gems"][0]["name"] == "Fireball"
    assert fresh.call("summary")["mainSkill"]


def test_set_main_skill_bad_group(fresh):
    with pytest.raises(BridgeError) as e:
        fresh.call("set_main_skill", group=3)
    assert e.value.type == "GemError"


def test_set_level(fresh):
    r = fresh.call("set_level", level=50, keys=["Life"])
    assert r["stats"]["Life"] > 65
    assert fresh.call("summary")["level"] == 50
    with pytest.raises(BridgeError):
        fresh.call("set_level", level=101)


def two_active_skills(bridge):
    bridge.call("set_gems", group=1, change={"op": "add", "gem": "Fireball"})
    bridge.call("set_gems", group=1, change={"op": "add", "gem": "Frostbolt"})


def test_skills_list_active_skills_per_group(fresh):
    two_active_skills(fresh)
    group = fresh.call("skills")["groups"][0]
    assert len(group["activeSkills"]) == 2
    assert group["mainActiveSkill"] == 1


def test_set_main_skill_active_skill(fresh):
    two_active_skills(fresh)
    fresh.call("set_main_skill", group=1, active_skill=2)
    group = fresh.call("skills")["groups"][0]
    assert group["mainActiveSkill"] == 2
    assert fresh.call("summary")["mainSkill"] == group["activeSkills"][1]
    with pytest.raises(BridgeError) as e:
        fresh.call("set_main_skill", group=1, active_skill=5)
    assert e.value.type == "GemError"
