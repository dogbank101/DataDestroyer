import random

from testbots.frozen_pokerbot.actions import legal_action
from testbots.frozen_pokerbot.cards import category_of, evaluate, parse_cards, rank_of, suit_of
from testbots.frozen_pokerbot.equity import estimate_equity
from testbots.frozen_pokerbot.preflop import chen_score


class BaseBot:
    def __init__(self, player_id, seed=None):
        self.id = player_id
        self.rng = random.Random(seed)
        self.last_decision_ms = 0.0

    def observe(self, state):
        pass

    def me(self, state):
        return next(p for p in state["players"] if p["id"] == self.id)

    def act(self, state):
        me = self.me(state)
        choice, amount = self.choose(state, me)
        return legal_action(choice, amount, state, me)


class CallingStation(BaseBot):
    def choose(self, state, me):
        return "call", 0


class Rock(BaseBot):
    def choose(self, state, me):
        hole = parse_cards(me["hole_cards"])
        board = parse_cards(state["community_cards"])
        to_call = state["current_bet"] - me["bet"]
        if state["phase"] == "PREFLOP":
            r1, r2 = rank_of(hole[0]), rank_of(hole[1])
            score = chen_score(r1, r2, suit_of(hole[0]) == suit_of(hole[1]))
            if score >= 10:
                return "raise", state["current_bet"] * 3
            if score >= 8:
                return "call", 0
            return "fold", 0
        cat = category_of(evaluate(hole + board))
        if cat >= 2:
            return "raise", state["current_bet"] + 0.75 * state["pot"]
        if cat == 1 and to_call <= 0.5 * state["pot"]:
            return "call", 0
        return "fold", 0


class Maniac(BaseBot):
    def choose(self, state, me):
        if self.rng.random() < 0.6:
            return "raise", state["current_bet"] + self.rng.choice([0.5, 1.0, 2.0]) * max(state["pot"], 40)
        return "call", 0


class RandomBot(BaseBot):
    def choose(self, state, me):
        roll = self.rng.random()
        if roll < 0.25:
            return "fold", 0
        if roll < 0.75:
            return "call", 0
        return "raise", state["current_bet"] + self.rng.random() * max(state["pot"], 40)


class TextbookAI(BaseBot):

    def __init__(self, player_id, seed=None, iterations=400):
        super().__init__(player_id, seed)
        self.iterations = iterations

    def choose(self, state, me):
        hole = parse_cards(me["hole_cards"])
        board = parse_cards(state["community_cards"])
        to_call = state["current_bet"] - me["bet"]
        bb = state["big_blind"]
        if state["phase"] == "PREFLOP":
            score = chen_score(rank_of(hole[0]), rank_of(hole[1]), suit_of(hole[0]) == suit_of(hole[1]))
            if score >= 9:
                return "raise", max(3 * bb, 3 * state["current_bet"])
            if score >= 7 and to_call <= 3 * bb:
                return "call", 0
            return ("check", 0) if to_call == 0 else ("fold", 0)
        opponents = [p for p in state["players"] if p["id"] != self.id and p.get("hole_cards") and not p["folded"]]
        eq, _ = estimate_equity(hole, board, len(opponents), None, self.iterations, 0.5, self.rng)
        pot = state["pot"]
        if to_call == 0:
            if eq > 0.6 or self.rng.random() < 0.1:
                return "raise", 0.66 * pot
            return "check", 0
        pot_odds = to_call / (pot + to_call)
        if eq > 0.7:
            return "raise", state["current_bet"] + 0.66 * (pot + to_call)
        if eq > pot_odds:
            return "call", 0
        return "fold", 0


class RulesBot(BaseBot):

    def choose(self, state, me):
        hole = parse_cards(me["hole_cards"])
        board = parse_cards(state["community_cards"])
        to_call = state["current_bet"] - me["bet"]
        bb = state["big_blind"]
        pot = state["pot"]
        if state["phase"] == "PREFLOP":
            r1, r2 = sorted((rank_of(hole[0]), rank_of(hole[1])), reverse=True)
            pair, suited = r1 == r2, suit_of(hole[0]) == suit_of(hole[1])
            if (pair and r1 >= 10) or (r1 == 14 and r2 >= 12):
                return "raise", max(4 * bb, 3 * state["current_bet"])
            if pair or (r1 >= 11 and r2 >= 10) or (r1 == 14 and suited):
                return ("call", 0) if to_call <= 4 * bb else ("fold", 0)
            return "fold", 0
        cat = category_of(evaluate(hole + board))
        top_board = max(rank_of(c) for c in board)
        top_pair = cat == 1 and any(rank_of(c) == top_board for c in hole)
        if cat >= 2 or (top_pair and to_call == 0):
            return "raise", state["current_bet"] + 0.5 * pot
        if cat >= 1 and to_call <= 0.5 * pot:
            return "call", 0
        return "fold", 0


class Shover(BaseBot):

    def choose(self, state, me):
        if state["phase"] != "PREFLOP":
            return "call", 0
        hole = parse_cards(me["hole_cards"])
        score = chen_score(rank_of(hole[0]), rank_of(hole[1]), suit_of(hole[0]) == suit_of(hole[1]))
        if score >= 8:
            return "raise", me["bet"] + me["stack"]
        return ("check", 0) if state["current_bet"] == me["bet"] else ("fold", 0)


def AdaptiveBot(player_id, seed=None):
    from testbots.frozen_pokerbot import Config, PokerAgent
    rng = random.Random(seed)
    cfg = Config()
    cfg.mc_iterations, cfg.mc_time_limit = 300, 0.2
    cfg.exploits = False
    cfg.learning = cfg.memory = False
    cfg.value_bet_equity += rng.uniform(-0.06, 0.06)
    cfg.value_raise_equity += rng.uniform(-0.06, 0.06)
    cfg.call_margin += rng.uniform(-0.03, 0.03)
    cfg.open_range = {k: v * rng.uniform(0.8, 1.3) for k, v in cfg.open_range.items()}
    cfg.bet_sizes = (0.33, 0.5, 0.75, 1.0, 1.5)
    return PokerAgent(player_id, cfg, seed=seed)


STYLES = {"rules": RulesBot, "shover": Shover, "adaptive": AdaptiveBot, "station": CallingStation, "rock": Rock, "maniac": Maniac, "random": RandomBot, "textbook": TextbookAI}
