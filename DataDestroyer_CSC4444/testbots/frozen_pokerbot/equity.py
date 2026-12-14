import random
import time

from .cards import category_of, evaluate
from .preflop import percentile

MAX_RANGE_TRIES = 30


def estimate_equity(hole, board, n_opponents, ranges=None, iterations=1500,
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
