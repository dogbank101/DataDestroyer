from copy import copy


def match_length(state):
    try:
        value = int(state.get("max_hands"))
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def hands_left(state):
    limit = match_length(state)
    if limit is None:
        return None
    try:
        current = int(state.get("hand_number") or 0)
    except (TypeError, ValueError):
        current = 0
    left = limit - current + 1
    return left if left >= 1 else None


def standings(state, my_id):
    mine, others = 0, []
    for p in state.get("players", []):
        chips = (p.get("stack") or 0) + (p.get("bet") or 0)
        if p["id"] == my_id:
            mine = chips
        else:
            others.append(chips)
    return mine, (max(others) if others else 0)


def choose_mode(state, my_id, cfg):
    remaining = hands_left(state)
    if not cfg.endgame or remaining is None:
        return "normal", 0
    mine, leader = standings(state, my_id)
    gap = leader - mine
    if remaining > cfg.endgame_window or mine <= 0:
        return "normal", gap
    if gap >= cfg.endgame_trail_chips:
        return "chase", gap
    if cfg.endgame_protect and -gap >= cfg.endgame_lead_chips:
        return "protect", gap
    return "normal", gap


def apply_mode(cfg, mode):
    if mode == "normal":
        return cfg
    c = copy(cfg)
    if mode == "chase":
        s = cfg.chase_strength
        c.call_margin -= 0.03 * s
        c.reraised_margin *= max(0.0, 1 - s)
        c.stackoff_margin *= max(0.0, 1 - s)
        c.multi_street_margin *= max(0.0, 1 - s)
        c.big_call_margin -= 0.05 * s
        c.value_bet_equity -= 0.04 * s
        c.commit_equity -= 0.10 * s
        c.open_mult *= 1 + 0.4 * s
        c.bluff_mult *= 1 + 0.5 * s
        c.push_range *= 1 + 0.5 * s
        c.call_push_range *= 1 + 0.5 * s
    elif mode == "protect":
        c.stackoff_margin += 0.08
        c.reraised_margin += 0.04
        c.big_call_margin += 0.05
        c.bluff_mult *= 0.5
    return c
