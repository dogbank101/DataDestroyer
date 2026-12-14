def legal_action(choice, amount, state, me):
    to_call = max(0, state["current_bet"] - me["bet"])
    max_target = me["bet"] + me["stack"]

    if choice == "fold":
        return ("check", 0) if to_call == 0 else ("fold", 0)
    if choice == "check":
        return ("check", 0) if to_call == 0 else ("fold", 0)
    if choice == "call":
        return ("check", 0) if to_call == 0 else ("call", 0)

    others_can_act = any(p["id"] != me["id"] and p.get("hole_cards") and not p["folded"]
                         and not p["all_in"] and p.get("connected", True) for p in state["players"])
    if not others_can_act or max_target <= state["current_bet"]:
        return ("check", 0) if to_call == 0 else ("call", 0)
    min_target = state["current_bet"] + state["minimum_raise"]
    target = int(round(amount))
    target = max(target, min_target)
    if target >= max_target or min_target > max_target:
        target = max_target
    return ("raise", target)


def fallback_action(state, me):
    return ("check", 0) if state["current_bet"] == me["bet"] else ("fold", 0)


def retry_action(state, me, rejected_action):
    if rejected_action in ("raise", "bet") and state["current_bet"] > me["bet"]:
        return ("call", 0)
    return fallback_action(state, me)
