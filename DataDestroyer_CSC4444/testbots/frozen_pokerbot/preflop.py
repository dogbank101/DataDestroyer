from functools import lru_cache

from .cards import rank_of, suit_of


def chen_score(r1: int, r2: int, suited: bool) -> float:
    high, low = max(r1, r2), min(r1, r2)
    points = {14: 10, 13: 8, 12: 7, 11: 6}.get(high, high / 2)
    if r1 == r2:
        return max(points * 2, 5)
    score = points
    if suited:
        score += 2
    gap = high - low - 1
    score -= {0: 0, 1: 1, 2: 2, 3: 4}.get(gap, 5)
    if gap <= 1 and high < 12:
        score += 1
    return score


@lru_cache(maxsize=None)
def _percentile_table() -> dict:
    classes = []
    for r1 in range(2, 15):
        for r2 in range(2, r1 + 1):
            if r1 == r2:
                classes.append(((r1, r2, False), 6))
            else:
                classes.append(((r1, r2, True), 4))
                classes.append(((r1, r2, False), 12))
    classes.sort(key=lambda item: (chen_score(*item[0]), item[0][0], item[0][1]), reverse=True)
    table, seen = {}, 0
    for key, combos in classes:
        seen += combos
        table[key] = seen / 1326
    return table


def hand_key(c1: int, c2: int):
    r1, r2 = rank_of(c1), rank_of(c2)
    if r1 < r2:
        r1, r2 = r2, r1
    return (r1, r2, r1 != r2 and suit_of(c1) == suit_of(c2))


def percentile(c1: int, c2: int) -> float:
    return _percentile_table()[hand_key(c1, c2)]
