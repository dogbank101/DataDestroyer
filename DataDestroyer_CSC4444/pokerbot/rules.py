from itertools import combinations

from .cards import evaluate


def is_nuts(hole, board):
    if len(board) < 3:
        return False
    mine = evaluate(list(hole) + list(board))
    dead = set(hole) | set(board)
    deck = [c for c in range(52) if c not in dead]
    for a, b in combinations(deck, 2):
        if evaluate([a, b] + list(board)) > mine:
            return False
    return True


def apply_house_rules(choice, amount, reason, state, me, hole, board, hand_start_chips, cfg):
    if not cfg.house_rules:
        return choice, amount, reason
    max_target_total = me["bet"] + me["stack"]

    if is_nuts(hole, board):
        if state["phase"] == "RIVER":
            if "river-EV" in reason and choice == "raise" and state["current_bet"] == me["bet"]:
                return choice, amount, reason + " | NUTS: EV size kept (smaller bet earns more)"
            if "LAST HAND: first place locked" in reason:
                return choice, amount, reason
            return "raise", max_target_total, reason + " | NUTS: all-in"
        if choice == "fold":
            return "call", 0, reason + " | NUTS: never fold"
        return choice, amount, reason + " | NUTS: cap lifted"

    if state.get("hand_number", 999) > cfg.early_cap_hands or hand_start_chips is None:
        return choice, amount, reason
    cap_total = cfg.early_cap_share * hand_start_chips
    committed_before_street = hand_start_chips - me["stack"] - me["bet"]
    cap_street = int(cap_total - committed_before_street)
    to_call = state["current_bet"] - me["bet"]

    if choice in ("raise", "bet"):
        target = min(amount, cap_street)
        if target <= state["current_bet"] or target < state["current_bet"] + state["minimum_raise"]:
            if to_call == 0:
                return "check", 0, reason + " | cap: check"
            if state["current_bet"] <= cap_street:
                return "call", 0, reason + " | cap: call instead of raise"
            return "fold", 0, reason + " | cap: fold (call exceeds 80%)"
        if target < amount:
            return "raise", target, reason + f" | cap: raise cut to {target}"
        return choice, amount, reason
    if choice == "call" and to_call > 0 and state["current_bet"] > cap_street and cfg.early_cap_calls:
        return "fold", 0, reason + " | cap: fold (call exceeds 80%)"
    return choice, amount, reason
