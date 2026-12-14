import random

from testbots.frozen_pokerbot.cards import category_of, evaluate, parse_cards, PAIR, TWO_PAIR
from testbots.frozen_pokerbot.equity import estimate_equity
from testbots.frozen_pokerbot.opponents import OpponentModel
from testbots.frozen_pokerbot.preflop import percentile
from testbots.frozen_pokerbot.tracker import Tracker
from testbots.baselines import BaseBot


def _ctx(bot, state, me):
    hole = parse_cards(me["hole_cards"])
    board = parse_cards(state["community_cards"])
    opps = [p for p in state["players"] if p["id"] != bot.id and p.get("hole_cards") and not p["folded"]]
    dealt = [p["id"] for p in state["players"] if p.get("hole_cards")]
    seat = 0
    if state.get("dealer") in dealt and bot.id in dealt:
        seat = (dealt.index(state["dealer"]) - dealt.index(bot.id)) % len(dealt)
    return {"hole": hole, "board": board, "opps": opps, "n": len(opps), "pot": state["pot"],
            "to_call": state["current_bet"] - me["bet"], "bb": state["big_blind"], "seat": seat,
            "raised": state["current_bet"] > state["big_blind"], "stack": me["stack"]}


def _preflop(bot, state, me, c, open_by_seat, threebet, call, sizes=(2.5,), light_3bet=0.0):
    p = percentile(*c["hole"])
    bb = c["bb"]
    if not c["raised"]:
        if c["to_call"] == 0:
            return ("raise", 3 * bb) if p <= 0.10 else ("check", 0)
        if p <= open_by_seat.get(c["seat"], min(open_by_seat.values())):
            return "raise", bot.rng.choice(sizes) * bb
        return "fold", 0
    price = c["to_call"] / max(c["stack"] + me["bet"], 1)
    if p <= threebet or (light_3bet and 0.25 < p < 0.45 and bot.rng.random() < light_3bet):
        return "raise", 3 * state["current_bet"]
    if p <= call * (0.6 if price > 0.3 else 1.0):
        return "call", 0
    return "fold", 0


class GTOStyleBot(BaseBot):
    OPEN = {0: 0.42, 1: 0.28, 2: 0.21, 3: 0.17, 4: 0.14, 5: 0.40}

    def choose(self, state, me):
        c = _ctx(self, state, me)
        if state["phase"] == "PREFLOP":
            return _preflop(self, state, me, c, self.OPEN, 0.04, 0.16, sizes=(2.2, 2.5, 3.0), light_3bet=0.08)
        eq, _ = estimate_equity(c["hole"], c["board"], c["n"], [0.3] * c["n"], 300, 0.3, self.rng)
        pot, to_call = c["pot"], c["to_call"]
        if to_call == 0:
            size = self.rng.choice((0.33, 0.66, 1.0))
            bluff_ratio = size / (1 + 2 * size)
            if eq >= 0.68:
                return "raise", size * pot
            if eq < 0.30 and c["n"] <= 2 and self.rng.random() < bluff_ratio:
                return "raise", size * pot
            return "check", 0
        mdf = pot / (pot + to_call)
        pot_odds = to_call / (pot + to_call)
        if eq >= 0.80:
            return "raise", state["current_bet"] + 0.8 * (pot + to_call)
        if eq >= pot_odds or (eq >= pot_odds * 0.8 and self.rng.random() < mdf - 0.5):
            return "call", 0
        if 0.2 <= eq < 0.35 and c["n"] == 1 and state["phase"] != "RIVER" and self.rng.random() < 0.08:
            return "raise", state["current_bet"] * 3
        return "fold", 0


class ReaderBot(BaseBot):
    OPEN = {0: 0.35, 1: 0.24, 2: 0.18, 3: 0.15, 4: 0.12, 5: 0.30}

    def __init__(self, player_id, seed=None):
        super().__init__(player_id, seed)
        self.hand = None
        self.pf_raised, self.pf_called, self.bets = set(), set(), {}
        self.seen = set()

    def observe(self, state):
        if state.get("hand_number") != self.hand:
            self.hand = state.get("hand_number")
            self.pf_raised, self.pf_called, self.bets, self.seen = set(), set(), {}, set()
        ev = state.get("last_action") or {}
        pid = ev.get("player")
        if not pid or pid == self.id:
            return
        key = (state.get("phase"), state.get("pot"), pid, ev.get("type"))
        if key in self.seen:
            return
        self.seen.add(key)
        if state.get("phase") == "PREFLOP":
            if ev.get("type") == "raise":
                self.pf_raised.add(pid)
            elif ev.get("type") == "call":
                self.pf_called.add(pid)
        elif ev.get("type") == "raise":
            self.bets[pid] = self.bets.get(pid, 0) + 1

    def _equity(self, hole, board, opps, iters=300):
        dead = set(hole) | set(board)
        deck = [x for x in range(52) if x not in dead]
        specs = []
        for o in opps:
            rf = 0.15 if o["id"] in self.pf_raised else 0.40 if o["id"] in self.pf_called else 1.0
            b = self.bets.get(o["id"], 0)
            floor = TWO_PAIR if b >= 2 else PAIR if b == 1 else 0
            specs.append((rf, floor))
        wins = 0.0
        for _ in range(iters):
            rem = deck[:]
            hands = []
            for rf, floor in specs:
                for attempt in range(40):
                    i, j = self.rng.sample(range(len(rem)), 2)
                    h = (rem[i], rem[j])
                    ok = percentile(*h) <= rf and (not floor or category_of(evaluate(list(h) + board)) >= floor)
                    if ok or attempt == 39:
                        break
                for k in sorted((i, j), reverse=True):
                    rem.pop(k)
                hands.append(h)
            full = board + self.rng.sample(rem, 5 - len(board))
            mine = evaluate(hole + full)
            best = max(evaluate(list(h) + full) for h in hands)
            wins += 1.0 if mine > best else 0.5 if mine == best else 0.0
        return wins / iters

    def choose(self, state, me):
        c = _ctx(self, state, me)
        if state["phase"] == "PREFLOP":
            return _preflop(self, state, me, c, self.OPEN, 0.035, 0.12)
        eq = self._equity(c["hole"], c["board"], c["opps"])
        pot, to_call = c["pot"], c["to_call"]
        if to_call == 0:
            return ("raise", 0.7 * pot) if eq >= 0.60 else ("check", 0)
        if eq >= 0.75:
            return "raise", state["current_bet"] + pot
        return ("call", 0) if eq >= to_call / (pot + to_call) else ("fold", 0)


class EVBot(BaseBot):
    OPEN = {0: 0.38, 1: 0.26, 2: 0.19, 3: 0.15, 4: 0.13, 5: 0.32}

    def __init__(self, player_id, seed=None):
        super().__init__(player_id, seed)
        self.model = OpponentModel()
        self.tracker = Tracker(player_id, self.model)

    def observe(self, state):
        self.tracker.update(state)

    def choose(self, state, me):
        self.observe(state)
        c = _ctx(self, state, me)
        if state["phase"] == "PREFLOP":
            return _preflop(self, state, me, c, self.OPEN, 0.04, 0.14, sizes=(2.5, 3.0))
        ranges = [self.model.range_fraction(o["id"], o["id"] in self.tracker.hand.raised_preflop,
                                            o["id"] in self.tracker.hand.called_preflop) for o in c["opps"]]
        eq, _ = estimate_equity(c["hole"], c["board"], c["n"], ranges, 300, 0.3, self.rng)
        pot, to_call, stack = c["pot"], c["to_call"], c["stack"]
        p_all_fold = 1.0
        for o in c["opps"]:
            p_all_fold *= self.model.get(o["id"]).fold_to_bet
        eq_called = eq * 0.85

        options = []
        if to_call == 0:
            options.append((eq * pot, "check", 0))
        else:
            options.append((0.0, "fold", 0))
            call_cost = min(to_call, stack)
            options.append((eq * (pot + call_cost) - call_cost, "call", 0))
        for frac in (0.5, 1.0, 2.0):
            add = min(stack, to_call + frac * (pot + to_call))
            if add <= to_call:
                continue
            ev = p_all_fold * pot + (1 - p_all_fold) * (eq_called * (pot + 2 * add - to_call) - add)
            options.append((ev, "raise", me["bet"] + add))
        best = max(options, key=lambda o: o[0])
        return best[1], best[2]


class LAGBot(BaseBot):
    OPEN = {0: 0.55, 1: 0.42, 2: 0.32, 3: 0.26, 4: 0.22, 5: 0.50}

    def __init__(self, player_id, seed=None):
        super().__init__(player_id, seed)
        self.was_aggressor = False
        self.hand = None

    def choose(self, state, me):
        c = _ctx(self, state, me)
        if state.get("hand_number") != self.hand:
            self.hand, self.was_aggressor = state.get("hand_number"), False
        if state["phase"] == "PREFLOP":
            act = _preflop(self, state, me, c, self.OPEN, 0.07, 0.25, sizes=(3.0, 3.5), light_3bet=0.25)
            if act[0] == "raise":
                self.was_aggressor = True
            return act
        eq, _ = estimate_equity(c["hole"], c["board"], c["n"], None, 300, 0.3, self.rng)
        pot, to_call = c["pot"], c["to_call"]
        if to_call == 0:
            if state["phase"] == "FLOP" and self.was_aggressor and self.rng.random() < 0.8:
                return "raise", 0.6 * pot
            if state["phase"] == "TURN" and (eq > 0.40 or self.rng.random() < 0.3):
                return "raise", 0.8 * pot
            if state["phase"] == "RIVER" and (eq > 0.75 or (eq < 0.2 and self.rng.random() < 0.3)):
                return "raise", 1.5 * pot
            return ("raise", 0.7 * pot) if eq > 0.6 else ("check", 0)
        if eq > 0.70:
            return "raise", state["current_bet"] * 3
        if eq > 0.55 or eq > to_call / (pot + to_call) + 0.05:
            return "call", 0
        return "fold", 0


class Jammer(BaseBot):
    def choose(self, state, me):
        return "raise", me["bet"] + me["stack"]


HARD_STYLES = {"gto": GTOStyleBot, "reader": ReaderBot, "ev": EVBot, "lag": LAGBot, "jammer": Jammer}
