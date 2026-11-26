"""Curated stat list and before/after diffs."""

from __future__ import annotations

CURATED_STATS: list[str] = [
    "CombinedDPS", "FullDPS", "TotalDPS", "TotalDotDPS", "AverageHit", "Speed",
    "CritChance", "CritMultiplier", "HitChance",
    "Life", "LifeUnreserved", "EnergyShield", "Mana", "ManaUnreserved",
    "Spirit", "SpiritUnreserved",
    "Armour", "PhysicalDamageReduction", "Evasion", "EvadeChance", "DeflectChance",
    "EffectiveBlockChance", "EffectiveSpellBlockChance",
    "FireResist", "ColdResist", "LightningResist", "ChaosResist",
    "TotalEHP", "PhysicalMaximumHitTaken", "FireMaximumHitTaken", "ColdMaximumHitTaken",
    "LightningMaximumHitTaken", "ChaosMaximumHitTaken",
    "NetLifeRegen", "EffectiveMovementSpeedMod", "Str", "Dex", "Int",
    "Minion.TotalDPS", "Minion.CombinedDPS", "Minion.Life", "Minion.EnergyShield", "Minion.Speed",
]
_CURATED = set(CURATED_STATS)


def _row(stat: str, before: float, after: float) -> dict:
    delta = after - before
    pct = None if before == 0 else round(delta / abs(before) * 100, 2)
    return {"stat": stat, "before": before, "after": after, "delta": round(delta, 4), "pct": pct}


def diff(before: dict, after: dict, threshold: float = 0.5) -> dict:
    """Changed curated stats plus other stats changing by at least `threshold` percent."""
    curated = []
    for stat in CURATED_STATS:
        if stat in before or stat in after:
            b, a = before.get(stat, 0), after.get(stat, 0)
            if b != a:
                curated.append(_row(stat, b, a))
    other = []
    for stat in sorted(set(before) | set(after)):
        if stat in _CURATED:
            continue
        b, a = before.get(stat, 0), after.get(stat, 0)
        if b == a:
            continue
        row = _row(stat, b, a)
        if row["pct"] is None or abs(row["pct"]) >= threshold:
            other.append(row)
    return {"curated": curated, "other": other}
