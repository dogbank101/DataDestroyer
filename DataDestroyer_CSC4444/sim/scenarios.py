import argparse
import importlib
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
sys.path.insert(0, PROJECT)
sys.path.insert(0, os.path.join(PROJECT, "..", "ai-poker-server"))

PKG = "pokerbot"
RESULTS = []


def mod(name):
    return importlib.import_module(f"{PKG}.{name}")


def check(name, ok, detail):
    RESULTS.append(ok)
    print(f"[{'PASS' if ok else 'FAIL'}] {name}\n       {detail}")


def engine_table(stacks):
    from app.engine import PokerEngine
    random.seed(1)
    eng = PokerEngine(starting_stack=1000, small_blind=10, big_blind=20, max_hands=100)
    for pid, stack in stacks:
        eng.add_player(pid, pid)
        eng.players[pid].stack = stack
    return eng


def feed(tracker, eng, observer):
    tracker.update(eng.snapshot(observer))


def scenario_allin_call_not_a_shove():
    Tracker, Model = mod("tracker").Tracker, mod("opponents").OpponentModel
    eng = engine_table([("shover", 1000), ("caller", 300), ("me", 1000)])
    model = Model()
    tr = Tracker("me", model)
    eng.start_hand()
    feed(tr, eng, "me")
    eng.place_action("shover", "raise", 1000); feed(tr, eng, "me")
    eng.place_action("caller", "call", 0); feed(tr, eng, "me")
    eng.place_action("me", "fold", 0); feed(tr, eng, "me")
    shover, caller = model.get("shover"), model.get("caller")
    ok = shover.shove_hands == 1 and caller.shove_hands == 0
    check("an all-in CALL is not counted as a shove",
          ok, f"shover shoves={shover.shove_hands}, caller shoves={caller.shove_hands} (want 1 and 0)"
          + (f", caller all-in calls={caller.allin_calls}" if hasattr(caller, "allin_calls") else ""))


def scenario_open_vs_reshove():
    Tracker, Model = mod("tracker").Tracker, mod("opponents").OpponentModel
    eng = engine_table([("opener", 1000), ("reshover", 1000), ("me", 1000)])
    model = Model()
    tr = Tracker("me", model)
    eng.start_hand()
    feed(tr, eng, "me")
    eng.place_action("opener", "raise", 60); feed(tr, eng, "me")
    eng.place_action("reshover", "raise", 1000); feed(tr, eng, "me")
    eng.place_action("me", "fold", 0); feed(tr, eng, "me")
    eng.place_action("opener", "fold", 0); feed(tr, eng, "me")
    r = model.get("reshover")
    if not hasattr(r, "reshove_hands"):
        check("re-shove tracked separately from open shove", False, "this version has one shove counter only")
        return
    ok = r.reshove_hands == 1 and r.open_shove_hands == 0 and r.reshove_chances == 1
    check("re-shove tracked separately from open shove", ok,
          f"reshover: re-shoves={r.reshove_hands}/{r.reshove_chances} chances, open shoves={r.open_shove_hands}")


def card(label):
    ranks = {"T": 10, "J": 11, "Q": 12, "K": 13, "A": 14}
    suits = {"h": "hearts", "d": "diamonds", "c": "clubs", "s": "spades"}
    r = ranks.get(label[0]) or int(label[0])
    return {"rank": r, "suit": suits[label[1]], "label": label}


HIDDEN = [{"rank": "?", "suit": "?", "label": "??"}] * 2


def player(pid, stack, bet, hole=None, all_in=False):
    return {"id": pid, "name": pid, "stack": stack, "bet": bet, "folded": False, "all_in": all_in,
            "connected": True, "hole_cards": [card(c) for c in hole] if hole else HIDDEN}


def state(phase, board, players, pot, current_bet, **extra):
    st = {"phase": phase, "community_cards": [card(c) for c in board], "players": players, "pot": pot,
          "current_turn": "me", "dealer": players[0]["id"], "small_blind_player": players[0]["id"],
          "big_blind_player": players[1]["id"], "hand_number": 50, "last_action": None, "small_blind": 10,
          "big_blind": 20, "current_bet": current_bet, "minimum_raise": 20, "max_hands": 100, "hands_completed": 49}
    st.update(extra)
    return st


def decide(st, setup=None, hand_setup=None, **cfg_overrides):
    Config = mod("config").Config
    cfg = Config()
    cfg.mc_iterations, cfg.mc_time_limit = 3000, 5.0
    for k, v in cfg_overrides.items():
        if hasattr(cfg, k):
            setattr(cfg, k, v)
    model = mod("opponents").OpponentModel()
    if setup:
        setup(model)
    strat = mod("strategy").Strategy(cfg, model, random.Random(3))
    me = next(p for p in st["players"] if p["id"] == "me")
    hand = mod("tracker").HandInfo(st["hand_number"])
    if hand_setup:
        hand_setup(hand)
    choice, amount, reason = strat.decide(st, me, hand)
    cards = mod("cards")
    choice, amount, reason = mod("rules").apply_house_rules(
        choice, amount, reason, st, me, cards.parse_cards(me["hole_cards"]),
        cards.parse_cards(st["community_cards"]), None, cfg)
    return (choice, amount, reason), hand


def odds_in(reason):
    import re
    m = re.search(r"odds=([0-9.]+)", reason)
    return float(m.group(1)) if m else None


def scenario_short_allin_price():
    st = state("RIVER", ["Ah", "8s", "4c", "Kd", "2h"],
               [player("opp", 0, 500, all_in=True), player("me", 100, 0, ["Qd", "Qc"])], pot=600, current_bet=500)
    (action, amount, reason), _ = decide(st)
    o = odds_in(reason)
    check("short all-in call priced at what we can pay and win", o is not None and abs(o - 0.33) < 0.01,
          f"price used = {o} (want 0.33; old formula 0.45) -> {action}")


def scenario_side_pot_price():
    st = state("FLOP", ["9h", "6s", "2c"],
               [player("A", 1000, 400), player("B", 0, 150, all_in=True), player("me", 200, 0, ["Jd", "Jc"])],
               pot=850, current_bet=400)
    (action, amount, reason), _ = decide(st)
    o = odds_in(reason)
    check("side pot: only the part of each bet we can match counts", o is not None and abs(o - 0.235) < 0.01,
          f"price used = {o} (want 0.24; old formula 0.32) -> {action}")


def scenario_range_fallback():
    eqmod = mod("equity")
    cm = mod("cards")
    hole = [cm.make_card(14, 0), cm.make_card(9, 1)]
    board = [cm.make_card(14, 2), cm.make_card(8, 3), cm.make_card(4, 0), cm.make_card(13, 1), cm.make_card(2, 2)]
    eq, runs = eqmod.estimate_equity(hole, board, 1, [0.15], 3000, 5.0, random.Random(1), [cm.TWO_PAIR])
    from itertools import combinations
    pct = mod("preflop").percentile
    dead = set(hole) | set(board)
    deck = [c for c in range(52) if c not in dead]
    fits = [(a, b) for a, b in combinations(deck, 2)
            if pct(a, b) <= 0.15 and cm.category_of(cm.evaluate([a, b] + board)) >= cm.TWO_PAIR]
    p_fit = len(fits) / 990
    p_miss30 = (1 - p_fit) ** 30
    check("river equity vs a narrow range uses only hands in that range", eq < 0.05,
          f"equity = {eq:.2f} over {runs} combos/sims (true value 0.00: all {len(fits)} combos in range beat us); "
          f"old sampler keeps an out-of-range hand {p_miss30:.0%} of the time")

def scenario_river_value_size():
    st = state("RIVER", ["9h", "Ts", "Jc", "2d", "3h"],
               [player("opp", 900, 0), player("me", 900, 0, ["Qd", "Kc"])], pot=200, current_bet=0)

    def setup(model):
        s = model.get("opp")
        if hasattr(s, "fold_by_spot"):
            s.fold_by_spot = {"RIVER:small": [20, 6], "RIVER:big": [20, 18]}
        s.faced_bets, s.folds_to_bet, s.hands = 40, 24, 40
    (action, amount, reason), _ = decide(st, setup, river_ev_sizing=True)
    ev_part = reason.split("river-EV", 1)[1].split("|")[0] if "river-EV" in reason else ""
    check("river value bet sized by expected value, when turned on (not an automatic jam)", "river-EV" in reason and amount < 900,
          f"-> {action} {amount}; expected chips:{ev_part}")


def scenario_last_hand_lock():
    st = state("RIVER", ["9h", "Ts", "Jc", "2d", "3h"],
               [player("opp", 1500, 300), player("me", 3000, 0, ["Qd", "Kc"])], pot=500, current_bet=300,
               hand_number=100, max_hands=100)
    (action, amount, reason), _ = decide(st)
    check("last hand: fold/check when first place is already locked", action in ("fold", "check"),
          f"-> {action} ({reason.split('|')[-1].strip()[:70]})")


def scenario_last_hand_must_win():
    st = state("RIVER", ["9h", "Ts", "Jc", "2d", "Kh"],
               [player("leader", 1400, 200), player("me", 900, 0, ["4d", "5c"])], pot=1100, current_bet=200,
               hand_number=100, max_hands=100)
    (action, amount, reason), _ = decide(st)
    check("last hand: never fold the pot we need to take first", action != "fold",
          f"-> {action} ({reason.split('|')[-1].strip()[:70]})")

def scenario_hot_streak_shover():
    st = state("PREFLOP", [], [player("shover", 0, 1180, all_in=True), player("x", 1000, 0),
                               player("me", 1454, 20, ["8h", "8c"])], pot=1210, current_bet=1180)
    st["small_blind_player"], st["big_blind_player"] = "x", "me"

    def setup(model):
        sh = model.get("shover")
        sh.hands, sh.shove_hands = 341, 27
        if hasattr(sh, "open_shove_chances"):
            sh.open_shove_hands, sh.open_shove_chances = 22, 220
        sh.recent_shoves = [0] * 15 + [1] * 5

    def hand_setup(hand):
        hand.raised_preflop.add("shover")
        hand.shoved_preflop.add("shover")
        if hasattr(hand, "open_shoved"):
            hand.open_shoved.add("shover")
    (action, amount, reason), _ = decide(st, setup, hand_setup, shove_blend=True)
    rng = reason.split("ranges=")[1].split("]")[0] + "]" if "ranges=" in reason else "?"
    check("a shover's hot streak does not double its estimated range (blend, OFF by default: no gain)", action == "fold",
          f"-> {action}; shover range used {rng} (true about 0.10)")


def scenario_paired_board_reading():
    st = state("TURN", ["5h", "5d", "3d", "As"],
               [player("opp", 600, 986), player("me", 825, 574, ["Ac", "7c"])], pot=1660, current_bet=986)

    def hand_setup(hand):
        hand.raised_preflop.add("me")
        hand.called_preflop.add("opp")
        hand.postflop_bets["opp"] = 2

    def setup(model):
        o = model.get("opp")
        o.hands, o.showdowns, o.bluffs_shown = 98, 6, 2
    (action, amount, reason), _ = decide(st, setup, hand_setup, board_relative_floors=True)
    import re
    m = re.search(r"eq=([0-9.]+)", reason)
    eq = float(m.group(1)) if m else None
    check("two raises on a paired board: no all-in (board-relative reading, OFF by default: it cost 0.6 pts)",
          action != "raise", f"equity {eq} -> {action}")

def scenario_chase_mode():
    try:
        endgame = mod("endgame")
    except ImportError:
        check("trailing badly: first-place mode takes more risk", False, "this version has no first-place mode")
        return
    st = state("PREFLOP", [], [player("leader", 2600, 0), player("shover", 0, 900, all_in=True),
                               player("me", 880, 20, ["Kh", "9h"])], pot=930, current_bet=900,
               hand_number=60, max_hands=100)
    st["small_blind_player"], st["big_blind_player"] = "leader", "me"

    def setup(model):
        sh = model.get("shover")
        sh.hands, sh.shove_hands = 40, 10
        if hasattr(sh, "open_shove_chances"):
            sh.open_shove_hands, sh.open_shove_chances = 10, 40

    def hand_setup(hand):
        hand.raised_preflop.add("shover")
        hand.shoved_preflop.add("shover")
        if hasattr(hand, "open_shoved"):
            hand.open_shoved.add("shover")
    Config = mod("config").Config
    cfg = Config()
    cfg.endgame = True
    mode, gap = endgame.choose_mode(st, "me", cfg)
    normal = decide(st, setup, hand_setup)[0]
    chase = decide(st, setup, hand_setup, **{k: getattr(endgame.apply_mode(cfg, mode), k)
                                            for k in ("big_call_margin", "call_margin", "endgame")})[0]
    ok = mode == "chase" and normal[0] == "fold" and chase[0] != "fold"
    check("trailing by 1,700 at hand 60: first-place mode calls a gamble normal play folds", ok,
          f"mode={mode} (gap {gap}); normal -> {normal[0]}, first-place mode -> {chase[0]}; "
          + normal[2].split("big-decision")[-1][:60])


def main():
    global PKG
    ap = argparse.ArgumentParser()
    ap.add_argument("--frozen", action="store_true", help="run against the Run 10 bot")
    args = ap.parse_args()
    PKG = "testbots.frozen_pokerbot" if args.frozen else "pokerbot"
    print(f"Fixed scenarios for {PKG}\n")
    for name, fn in list(globals().items()):
        if name.startswith("scenario_"):
            fn()
    print(f"\n{sum(RESULTS)}/{len(RESULTS)} passed")


if __name__ == "__main__":
    main()
