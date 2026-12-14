import json
import os
import random
import time

from .actions import fallback_action, legal_action
from .config import Config
from .cards import parse_cards
from .rules import apply_house_rules
from .learning import StyleBandit, apply_style, load_memory, save_memory
from .endgame import apply_mode, choose_mode, hands_left, standings
from .opponents import OpponentModel
from .strategy import Strategy
from .tracker import Tracker


def safe_fallback(state, me):
    try:
        return fallback_action(state, me)
    except Exception:
        return ("check", 0) if (state.get("current_bet") or 0) <= (me.get("bet") or 0) else ("fold", 0)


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
        self.error_count = 0
        self.last_error = None
        self.locked = False
        if log_path:
            os.makedirs(os.path.dirname(log_path) or ".", exist_ok=True)
        self.bandit = StyleBandit(self.cfg.bandit_exploration)
        self.memory_path = memory_path if self.cfg.memory else None
        if self.memory_path:
            load_memory(self.memory_path, self.model, self.bandit)
        self.style = "steady"
        self.mode, self.gap = "normal", 0
        self.hand_number = None
        self.hand_start_chips = None
        self.hand_settled = True

    def observe(self, state):
        try:
            self.tracker.update(state)
            self._learn(state)
        except Exception as error:
            self.error_count += 1
            self.last_error = f"observe: {type(error).__name__}: {error}"

    def _learn(self, state):
        me = next((p for p in state.get("players", []) if p["id"] == self.id), None)
        if me is None:
            return
        hand = state.get("hand_number")
        if hand != self.hand_number and state.get("phase") == "PREFLOP" and me.get("hole_cards"):
            self.hand_number, self.hand_settled = hand, False
            self.hand_start_chips = me["stack"] + me["bet"]
            self.style = self.bandit.choose() if self.cfg.learning else "steady"
            self.mode, self.gap = choose_mode(state, self.id, self.cfg)
            self.strategy.cfg = apply_mode(apply_style(self.cfg, self.style), self.mode)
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
        me = next((p for p in state.get("players") or [] if isinstance(p, dict) and p.get("id") == self.id), None)
        if me is None:
            return "fold", 0
        try:
            self.observe(state)
            self.locked = self._locked(state)
            if self.locked:
                to_call = state["current_bet"] - me["bet"]
                action, amount = ("check", 0) if to_call <= 0 else ("fold", 0)
                reason = "lead locked: first place is safe, check/fold"
            else:
                action, amount, reason = self._decide(state, me)
        except Exception as error:
            action, amount = safe_fallback(state, me)
            self.error_count += 1
            reason = f"ERROR {type(error).__name__}: {error} -> fallback"
            self.last_error = reason
        self.last_decision_ms = (time.perf_counter() - start) * 1000
        if self.log_path and self.cfg.log_decisions:
            try:
                self._log(state, me, action, amount, reason)
            except Exception:
                pass
        return action, amount

    def _decide(self, state, me):
        choice, amount, reason = self.strategy.decide(state, me, self.tracker.hand)
        choice, amount, reason = apply_house_rules(
            choice, amount, reason, state, me, parse_cards(me.get("hole_cards")),
            parse_cards(state.get("community_cards")),
            self.hand_start_chips if self.hand_number == state.get("hand_number") else None, self.cfg)
        action, amount = legal_action(choice, amount, state, me)
        return action, amount, reason

    def _locked(self, state):
        mode = getattr(self.cfg, "lock_mode", "off")
        if mode == "off":
            return False
        remaining = hands_left(state)
        if remaining is None:
            return False
        players = state.get("players", [])
        chips = [(p.get("stack") or 0) + (p.get("bet") or 0) for p in players]
        total = sum(chips)
        alive = [c for c in chips if c > 0]
        mine, _ = standings(state, self.id)
        if total <= 0 or mine <= 0:
            return False
        if mode == "half":
            return mine * 2 >= total
        bb, sb = state.get("big_blind") or 20, state.get("small_blind") or 10
        blinds = remaining * (bb + sb) / max(len(alive), 2) + bb
        return (mine - blinds) * 2 > total

    def _log(self, state, me, action, amount, reason):
        record = {"hand": state.get("hand_number"), "phase": state.get("phase"),
                  "cards": [c.get("label") for c in me.get("hole_cards", [])],
                  "board": [c.get("label") for c in state.get("community_cards", [])],
                  "pot": state.get("pot"), "to_call": state["current_bet"] - me["bet"], "stack": me["stack"],
                  "action": action, "amount": amount, "reason": reason, "style": self.style, "mode": self.mode, "gap": self.gap, "ms": round(self.last_decision_ms, 1),
                  "opponents": {pid: s.summary(self.cfg.min_hands_to_classify) for pid, s in self.model.stats.items()}}
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")
