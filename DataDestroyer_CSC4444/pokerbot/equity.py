import math
import random
import time
from itertools import combinations

from .cards import category_of, evaluate, rank_of, suit_of, FLUSH, STRAIGHT
from .preflop import percentile

MAX_RANGE_TRIES = 30


def estimate_equity_legacy(hole, board, n_opponents, ranges=None, iterations=1500,
                           time_limit=0.6, rng=random, floors=None):
    if n_opponents <= 0:
        return 1.0, 0
    ranges = list(ranges or [])
    ranges += [1.0] * (n_opponents - len(ranges))
    floors = list(floors or [])
    floors += [0] * (n_opponents - len(floors))
    board = list(board)
    dead = set(hole) | set(board)
    deck = [c for c in range(52) if c not in dead]
    board_needed = 5 - len(board)
    start = time.perf_counter()
    score_total, runs = 0.0, 0

    while runs < iterations:
        if runs % 50 == 0 and runs and time.perf_counter() - start > time_limit:
            break
        remaining = deck[:]
        opp_hands = []
        for f, floor in zip(ranges, floors):
            for attempt in range(MAX_RANGE_TRIES):
                i, j = rng.sample(range(len(remaining)), 2)
                a, b = remaining[i], remaining[j]
                in_range = f >= 0.999 or percentile(a, b) <= f
                if in_range and floor and category_of(evaluate([a, b] + board)) < floor:
                    in_range = False
                if in_range or attempt == MAX_RANGE_TRIES - 1:
                    break
            for k in sorted((i, j), reverse=True):
                remaining.pop(k)
            opp_hands.append((a, b))
        full_board = list(board) + rng.sample(remaining, board_needed)
        mine = evaluate(list(hole) + full_board)
        best_opp, ties = 0, 0
        for h in opp_hands:
            s = evaluate(list(h) + full_board)
            if s > best_opp:
                best_opp, ties = s, 1
            elif s == best_opp:
                ties += 1
        if mine > best_opp:
            score_total += 1.0
        elif mine == best_opp:
            score_total += 1.0 / (ties + 1)
        runs += 1

    return (score_total / runs if runs else 0.5), runs


LAST_NOTE = []


def _has_draw(hole, board):
    cards = list(hole) + list(board)
    suits = [0, 0, 0, 0]
    for c in cards:
        suits[suit_of(c)] += 1
    if max(suits) == 4:
        return True
    ranks = {rank_of(c) for c in cards}
    if 14 in ranks:
        ranks.add(1)
    return any(all(r + k in ranks for k in range(4)) for r in range(1, 12))


def combo_weights(f, floor, board, dead, soft=False, bluff_weight=0.10):
    deck = [c for c in range(52) if c not in dead]
    out = []
    can_draw = len(board) in (3, 4)
    for a, b in combinations(deck, 2):
        pct = percentile(a, b)
        if f >= 0.999 or pct <= f:
            w = 1.0
        elif soft:
            w = math.exp(-(pct - f) / 0.08)
        else:
            continue
        if floor and category_of(evaluate([a, b] + list(board))) < floor:
            if not soft:
                continue
            w *= 0.5 if can_draw and _has_draw((a, b), board) else bluff_weight
        if w > 1e-4:
            out.append((a, b, w))
    return out


def build_range(f, floor, board, dead, soft=False, bluff_weight=0.10, note=None):
    combos = combo_weights(f, floor, board, dead, soft, bluff_weight)
    if not combos and floor:
        combos = combo_weights(f, 0, board, dead, soft, bluff_weight)
        if note is not None:
            note.append("floor relaxed (no combo fits)")
    if not combos:
        combos = combo_weights(1.0, 0, board, dead)
        if note is not None:
            note.append("range relaxed to any hand")
    return combos


def estimate_equity(hole, board, n_opponents, ranges=None, iterations=1500,
                    time_limit=0.6, rng=random, floors=None, soft=False, bluff_weights=None,
                    legacy=False):
    if legacy:
        return estimate_equity_legacy(hole, board, n_opponents, ranges, iterations, time_limit, rng, floors)
    LAST_NOTE.clear()
    if n_opponents <= 0:
        return 1.0, 0
    ranges = list(ranges or [])
    ranges += [1.0] * (n_opponents - len(ranges))
    floors = list(floors or [])
    floors += [0] * (n_opponents - len(floors))
    bluff_weights = list(bluff_weights or [])
    bluff_weights += [0.10] * (n_opponents - len(bluff_weights))
    board = list(board)
    hole = list(hole)
    dead = set(hole) | set(board)
    start = time.perf_counter()
    opp_ranges = [build_range(f, fl, board, dead, soft, bw, LAST_NOTE)
                  for f, fl, bw in zip(ranges, floors, bluff_weights)]

    if len(board) == 5 and n_opponents == 1:
        mine = evaluate(hole + board)
        win = tie = total = 0.0
        for a, b, w in opp_ranges[0]:
            s = evaluate([a, b] + board)
            total += w
            if mine > s:
                win += w
            elif mine == s:
                tie += w
        return (win + tie / 2) / total, len(opp_ranges[0])

    cums = []
    for combos in opp_ranges:
        acc, cum = 0.0, []
        for _, _, w in combos:
            acc += w
            cum.append(acc)
        cums.append(cum)
    deck = [c for c in range(52) if c not in dead]
    board_needed = 5 - len(board)
    score_total, runs = 0.0, 0
    while runs < iterations:
        if runs % 50 == 0 and runs and time.perf_counter() - start > time_limit:
            break
        used = set()
        opp_hands = []
        for combos, cum in zip(opp_ranges, cums):
            hand = None
            for _ in range(20):
                a, b, _w = rng.choices(combos, cum_weights=cum, k=1)[0]
                if a not in used and b not in used:
                    hand = (a, b)
                    break
            if hand is None:
                free = [(a, b, w) for a, b, w in combos if a not in used and b not in used]
                if not free:
                    free = [(a, b, 1.0) for a, b in combinations([c for c in deck if c not in used], 2)]
                a, b, _w = rng.choices(free, weights=[w for *_, w in free], k=1)[0]
                hand = (a, b)
            used.update(hand)
            opp_hands.append(hand)
        remaining = [c for c in deck if c not in used]
        full_board = board + rng.sample(remaining, board_needed)
        mine = evaluate(hole + full_board)
        best_opp, ties = 0, 0
        for h in opp_hands:
            sc = evaluate(list(h) + full_board)
            if sc > best_opp:
                best_opp, ties = sc, 1
            elif sc == best_opp:
                ties += 1
        if mine > best_opp:
            score_total += 1.0
        elif mine == best_opp:
            score_total += 1.0 / (ties + 1)
        runs += 1
    return (score_total / runs if runs else 0.5), runs


def river_size_evs(hole, board, combos, pot, stack, call_small, call_big, elasticity=1.0,
                   sizes=(0.5, 1.0), jam=True):
    mine = evaluate(list(hole) + list(board))
    scored = sorted(((evaluate([a, b] + list(board)), w) for a, b, w in combos), reverse=True)
    total = sum(w for _, w in scored) or 1.0

    def share_vs_top(frac):
        need, acc, win = frac * total, 0.0, 0.0
        for sc, w in scored:
            take = min(w, need - acc)
            if take <= 0:
                break
            acc += take
            win += take * (1.0 if mine > sc else 0.5 if mine == sc else 0.0)
        return win / acc if acc else 1.0

    evs = {"check": pot * share_vs_top(1.0)}
    options = [(f"{f:g}pot", f * pot) for f in sizes]
    if jam:
        options.append(("jam", stack))
    for label, bet in options:
        bet = min(bet, stack)
        if bet <= 0:
            continue
        x = bet / max(1, pot)
        ref_x, ref_call = (0.5, call_small) if x < 0.75 else (1.0, call_big)
        call = max(0.02, min(1.0, ref_call * (ref_x / x) ** elasticity))
        share = share_vs_top(call)
        evs[label] = (1 - call) * pot + call * (share * (pot + 2 * bet) - bet)
        evs[label + "_bet"] = bet
    return evs
