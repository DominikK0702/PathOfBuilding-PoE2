import math

import pytest

from pob2_mcp.bridge import BridgeError
from pob2_mcp.stats import CURATED_STATS, diff


def test_stats_empty_build(fresh):
    assert fresh.call("stats", keys=["Life"])["Life"] == 65


def test_stats_all_are_numbers(fresh):
    stats = fresh.call("stats")
    assert len(stats) > 50
    assert all(isinstance(v, (int, float)) and math.isfinite(v) for v in stats.values())


def test_stats_unknown_key_is_omitted(fresh):
    assert fresh.call("stats", keys=["Life", "NoSuchStat"]) == {"Life": 65}


def test_summary_shape(fresh):
    s = fresh.call("summary")
    assert s["level"] >= 1
    assert isinstance(s["class"], str) and s["class"]
    assert s["pointsUsed"] == 0
    assert s["ascendancyPointsUsed"] == 0
    assert isinstance(s["loadouts"], list) and s["loadouts"]
    assert "mainSkill" in s


def test_search_passives_finds_life_nodes(fresh):
    hits = fresh.call("search_passives", query="maximum Life", limit=5)
    assert 1 <= len(hits) <= 5
    assert all(isinstance(h["id"], int) and h["name"] for h in hits)
    assert all(any("life" in line.lower() for line in h["stats"]) or "life" in h["name"].lower() for h in hits)


def test_search_passives_requires_query(fresh):
    with pytest.raises(BridgeError) as e:
        fresh.call("search_passives", query="")
    assert e.value.type == "ArgError"


def test_items_empty(fresh):
    assert fresh.call("items") == []


def test_skills_empty(fresh):
    s = fresh.call("skills")
    assert s["groups"] == []


def test_passives_empty(fresh):
    p = fresh.call("passives")
    assert p["allocated"] == [] and p["keystones"] == [] and p["notables"] == []


def test_config_default_is_empty(fresh):
    assert fresh.call("config") == {}


def test_config_options_search(fresh):
    opts = fresh.call("config_options", query="stationary")
    assert any(o["var"] == "conditionStationary" for o in opts)
    assert all("^" not in o["label"] for o in opts)


def test_unknown_loadout(fresh):
    with pytest.raises(BridgeError) as e:
        fresh.call("stats", keys=["Life"], loadout="Nope")
    assert e.value.type == "LoadoutError"


def test_diff_math():
    d = diff({"Life": 100, "Mana": 0, "Foo": 10}, {"Life": 150, "Mana": 20, "Foo": 10})
    life = next(r for r in d["curated"] if r["stat"] == "Life")
    assert life == {"stat": "Life", "before": 100, "after": 150, "delta": 50, "pct": 50.0}
    mana = next(r for r in d["curated"] if r["stat"] == "Mana")
    assert mana["pct"] is None
    assert d["other"] == []


def test_diff_other_threshold():
    d = diff({"X": 1000, "Y": 1000}, {"X": 1001, "Y": 1100})
    assert [r["stat"] for r in d["other"]] == ["Y"]


def test_diff_skips_unchanged_curated():
    d = diff({"Life": 100}, {"Life": 100})
    assert d["curated"] == []


def test_curated_stats_contains_core():
    for k in ("Life", "CombinedDPS", "FireResist", "TotalEHP", "Spirit"):
        assert k in CURATED_STATS


HELMET = "Rarity: Rare\nTest Hat\nRusted Greathelm\n+50 to maximum Life\n"


def multi_set_xml(bridge):
    """Two tree specs ("Leveling", "Mapping") and two item sets with unrelated titles:
    "Default" (helmet) and "Endgame Gear" (empty, active)."""
    import re
    bridge.call("new_build")
    bridge.call("equip_item", slot="Helmet", item=HELMET)
    x = bridge.call("save_xml")
    spec = re.search(r"<Spec .*?</Spec>", x, re.S).group(0)
    leveling = spec.replace("<Spec ", '<Spec title="Leveling" ', 1)
    mapping = spec.replace("<Spec ", '<Spec title="Mapping" ', 1)
    x = x.replace(spec, leveling + "\n" + mapping)
    x = re.sub(r'<Items activeItemSet="1"', '<Items activeItemSet="2"', x)
    x = x.replace("</Items>", '<ItemSet id="2" title="Endgame Gear" useSecondWeaponSet="nil"/>\n</Items>')
    return x


def test_loadout_read_restores_all_active_sets(fresh):
    fresh.call("load_xml", xml=multi_set_xml(fresh))
    assert fresh.call("items") == []  # "Endgame Gear" is active and empty
    before = fresh.call("save_xml")
    fresh.call("items", loadout=fresh.call("list_loadouts")[1]["name"])
    assert fresh.call("items") == []
    assert fresh.call("save_xml") == before


def test_loadout_by_index(fresh):
    fresh.call("load_xml", xml=multi_set_xml(fresh))
    names = [l["name"] for l in fresh.call("list_loadouts")]
    assert len(names) == 2
    assert fresh.call("stats", keys=["Life"], loadout=2) == fresh.call("stats", keys=["Life"], loadout=names[1])


def test_minion_stats_exposed(fresh):
    fresh.call("set_gems", group=1, change={"op": "add", "gem": "Skeletal Sniper", "value": 5}, main=True)
    stats = fresh.call("stats")
    assert stats.get("Minion.TotalDPS", 0) > 0
    assert stats.get("Minion.Life", 0) > 0
    assert fresh.call("stats", keys=["Minion.TotalDPS"])["Minion.TotalDPS"] == stats["Minion.TotalDPS"]
