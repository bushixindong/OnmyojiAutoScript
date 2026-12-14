"""内置荒川阵容的备战上阵顺序。"""
from collections import Counter
from itertools import combinations

from tasks.Chess.strategy.grigri import grigri_bond_name
from tasks.Chess.strategy.shikigami_catalog import SHIKIGAMI_BONDS_BY_ROMAJI


def deployment_priorities(deployed, candidates, capacity, attributes):
    """比较当前人口能完成的组合，再优先上能立即激活羁绊的成员。"""
    counts = Counter()
    for name in deployed:
        bonds = set(SHIKIGAMI_BONDS_BY_ROMAJI.get(name, ()))
        for item in attributes(name)[1:]:
            if item and '纹章' in item:
                bonds.add(grigri_bond_name(item))
        counts.update(bonds)

    def tiers(additions):
        total = counts.copy()
        for name in additions:
            total.update(SHIKIGAMI_BONDS_BY_ROMAJI.get(name, ()))
        limit = 6 if capacity >= 8 else 4
        return (
            min(total['荒川'], limit) // 2,
            min(total['回响'], 4) // 2,
            min(total['护佑'], 4) // 2 + min(total['鬼火'], 4) // 2,
        )

    # 只从手牌补位，不为凑档主动撤下已登记的阵容成员。
    slots = min(capacity - len(deployed), len(candidates))
    if slots <= 0:
        return {}
    best = {}
    for group in combinations(candidates, slots):
        score = tiers(group)
        for name in group:
            best[name] = max(best.get(name, ()), score)
    return {name: (best[name], tiers((name,))) for name in candidates}
