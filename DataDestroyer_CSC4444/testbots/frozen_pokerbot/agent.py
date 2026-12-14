import json
import os
import random
import time

from .actions import fallback_action, legal_action
from .config import Config
from .cards import parse_cards
from .rules import apply_house_rules
from .learning import StyleBandit, apply_style, load_memory, save_memory
from .opponents import OpponentModel
from .strategy import Strategy
from .tracker import Tracker


class PokerAgent:
    def __init__(self, player_id, config=None, seed=None, log_path=None, memory_path=None):
        self.id = player_id
        self.cfg = config or Config()
        self.rng = random.Random(seed)
        self.model = OpponentModel(self.cfg.min_hands_to_classify)
        self.tracker = Tracker(player_id, self.model)
        self.strategy = Strategy(self.cfg, self.model, self.rng)
        self.log_path = log_path
        self.last_decision_ms = 0.0
        if log_path:
            os.makedirs(os.path.dirname(log_path) or ".", exist_ok=True)
        self.bandit = StyleBandit(self.cfg.bandit_exploration)
        self.memory_path = memory_path if self.cfg.memory else None
        if self.memory_path:
            load_memory(self.memory_path, self.model, self.bandit)
        self.style = "steady"
        self.hand_number = None
        self.hand_start_chips = None
        self.hand_settled = True

    def observe(self, state):
        self.tracker.update(state)
        self._learn(state)

    def _learn(self, state):
        me = next((p for p in state.get("players", []) if p["id"] == self.id), None)
        if me is None:
            return
        hand = state.get("hand_number")
        if hand != self.hand_number and state.get("phase") == "PREFLOP" and me.get("hole_cards"):
            self.hand_number, self.hand_settled = hand, False
            self.hand_start_chips = me["stack"] + me["bet"]
            self.style = self.bandit.choose() if self.cfg.learning else "steady"
            self.strategy.cfg = apply_style(self.cfg, self.style)
        elif (state.get("phase") == "WAITING" and hand == self.hand_number and not self.hand_settled
              and self.hand_start_chips is not None):
            self.hand_settled = True
            reward = (me["stack"] - self.hand_start_chips) / max(state.get("big_blind", 20), 1)
            if self.cfg.learning:
                self.bandit.update(self.style, reward)
            if self.memory_path:
                try:
                    save_memory(self.memory_path, self.model, self.bandit)
                except OSError:
                    pass

    def act(self, state):
        start = time.perf_counter()
        me = next((p for p in state["players"] if p["id"] == self.id), None)
        if me is None:
            return "fold", 0
        try:
            self.observe(state)
            choice, amount, reason = self.strategy.decide(state, me, self.tracker.hand)
            choice, amount, reason = apply_house_rules(
                choice, amount, reason, state, me, parse_cards(me.get("hole_cards")),
                parse_cards(state.get("community_cards")),
                self.hand_start_chips if self.hand_number == state.get("hand_number") else None, self.cfg)
            action, amount = legal_action(choice, amount, state, me)
        except Exception as error:
            action, amount = fallback_action(state, me)
            reason = f"ERROR {type(error).__name__}: {error} -> fallback"
        self.last_decision_ms = (time.perf_counter() - start) * 1000
        if self.log_path and self.cfg.log_decisions:
            self._log(state, me, action, amount, reason)
        return action, amount

    def _log(self, state, me, action, amount, reason):
        record = {"hand": state.get("hand_number"), "phase": state.get("phase"),
                  "cards": [c.get("label") for c in me.get("hole_cards", [])],
                  "board": [c.get("label") for c in state.get("community_cards", [])],
                  "pot": state.get("pot"), "to_call": state["current_bet"] - me["bet"], "stack": me["stack"],
                  "action": action, "amount": amount, "reason": reason, "style": self.style, "ms": round(self.last_decision_ms, 1),
                  "opponents": {pid: s.summary(self.cfg.min_hands_to_classify) for pid, s in self.model.stats.items()}}
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")
