import json

from .cards import HIGH_CARD, category_of, evaluate, parse_cards


class HandInfo:

    def __init__(self, hand_number):
        self.hand_number = hand_number
        self.raised_preflop = set()
        self.called_preflop = set()
        self.shoved_preflop = set()
        self.open_shoved = set()
        self.reshoved = set()
        self.allin_called = set()
        self.open_chance = set()
        self.raise_faced = set()
        self.aggressive_postflop = set()
        self.postflop_bets = {}
        self.dealt = set()
        self.showdown_done = False


class Tracker:
    def __init__(self, my_id, model):
        self.my_id = my_id
        self.model = model
        self.prev = None
        self.last_key = None
        self.hand = HandInfo(0)

    @staticmethod
    def _key(state):
        return json.dumps([state.get("hand_number"), state.get("phase"), state.get("pot"),
                           state.get("current_bet"), state.get("last_action"),
                           [(p["id"], p["bet"], p["stack"], p["folded"]) for p in state.get("players", [])]],
                          sort_keys=True, default=str)

    def update(self, state):
        key = self._key(state)
        if key == self.last_key:
            return
        self.last_key = key
        prev = self.prev
        self.prev = state
        hand_number = state.get("hand_number", 0)

        if hand_number != self.hand.hand_number:
            for pid in self.hand.dealt:
                rec = self.model.get(pid).recent_shoves
                rec.append(1 if pid in self.hand.shoved_preflop else 0)
                del rec[:-20]
            self.hand = HandInfo(hand_number)
            for p in state.get("players", []):
                if p.get("hole_cards") and p["id"] != self.my_id:
                    self.hand.dealt.add(p["id"])
                    self.model.get(p["id"]).hands += 1

        event = state.get("last_action") or {}
        if prev is not None and prev.get("hand_number") == hand_number:
            self._record_event(event, prev, state)
        if state.get("phase") == "PREFLOP":
            self._scan_preflop_allins(state, prev if prev and prev.get("hand_number") == hand_number else None)

        if state.get("phase") == "SHOWDOWN" and not self.hand.showdown_done:
            self.hand.showdown_done = True
            self._record_showdown(state)

    def _record_event(self, event, prev, state):
        timeout = event.get("timeout")
        if timeout and timeout.get("player") != self.my_id:
            self.model.get(timeout["player"]).timeouts += 1

        etype, pid = event.get("type"), event.get("player")
        if etype == "payout":
            before = {p["id"]: p for p in prev.get("players", [])}
            for p in state.get("players", []):
                old = before.get(p["id"])
                if old and p["folded"] and not old["folded"] and p["id"] != self.my_id:
                    self._count_action(p["id"], "fold", prev, None)
            return
        if etype in ("check", "call", "raise", "fold") and pid and pid != self.my_id:
            self._count_action(pid, etype, prev, event)

    def _scan_preflop_allins(self, state, prev):
        if prev is None:
            return
        big_blind = state.get("big_blind", 20)
        facing = max(prev.get("current_bet", 0), big_blind)
        for p in state.get("players", []):
            pid = p["id"]
            if (pid != self.my_id and not p.get("folded") and p.get("stack", 1) == 0
                    and p.get("bet", 0) > facing and pid not in self.hand.shoved_preflop):
                self._mark_shove(pid, facing > big_blind)

    def _mark_shove(self, pid, over_raise):
        s = self.model.get(pid)
        s.shove_hands += 1
        self.hand.shoved_preflop.add(pid)
        if over_raise:
            s.reshove_hands += 1
            self.hand.reshoved.add(pid)
        else:
            s.open_shove_hands += 1
            self.hand.open_shoved.add(pid)

    def _count_action(self, pid, etype, prev, event):
        s = self.model.get(pid)
        s.decisions += 1
        phase = prev.get("phase")
        me_prev = next((p for p in prev.get("players", []) if p["id"] == pid), None)
        facing_bet = me_prev is not None and prev.get("current_bet", 0) > me_prev["bet"]

        if phase == "PREFLOP":
            raised_before = prev.get("current_bet", 0) > prev.get("big_blind", 20)
            if etype in ("check", "call", "raise", "fold"):
                if not raised_before and pid not in self.hand.open_chance:
                    self.hand.open_chance.add(pid)
                    s.open_shove_chances += 1
                elif raised_before and pid not in self.hand.raise_faced:
                    self.hand.raise_faced.add(pid)
                    s.reshove_chances += 1
            if etype == "raise":
                if pid not in self.hand.raised_preflop:
                    s.pfr_hands += 1
                if me_prev and event and event.get("amount", 0) >= me_prev["stack"] and pid not in self.hand.shoved_preflop:
                    self._mark_shove(pid, raised_before)
                if pid not in self.hand.raised_preflop and pid not in self.hand.called_preflop:
                    s.vpip_hands += 1
                self.hand.raised_preflop.add(pid)
            elif etype == "call":
                if pid not in self.hand.raised_preflop and pid not in self.hand.called_preflop:
                    s.vpip_hands += 1
                self.hand.called_preflop.add(pid)
                if me_prev and event and event.get("amount", 0) >= me_prev["stack"] > 0:
                    s.allin_calls += 1
                    self.hand.allin_called.add(pid)
        else:
            if etype == "raise":
                s.aggressive_actions += 1
                self.hand.aggressive_postflop.add(pid)
                self.hand.postflop_bets[pid] = self.hand.postflop_bets.get(pid, 0) + 1
                pot = max(prev.get("pot", 0), 1)
                if event and event.get("amount"):
                    s.bet_fractions.append(min(event["amount"] / pot, 3.0))
            elif etype == "call":
                s.passive_actions += 1

        if facing_bet and phase != "PREFLOP":
            s.faced_bets += 1
            if etype == "fold":
                s.folds_to_bet += 1
            bet_faced = prev.get("current_bet", 0) - me_prev["bet"]
            pot_before = max(1, prev.get("pot", 0) - bet_faced)
            key = f"{phase}:{'small' if bet_faced / pot_before < 0.6 else 'big'}"
            rec = s.fold_by_spot.setdefault(key, [0, 0])
            rec[0] += 1
            rec[1] += etype == "fold"

    def _record_showdown(self, state):
        board = parse_cards(state.get("community_cards"))
        if len(board) < 5:
            return
        for p in state.get("players", []):
            if p["id"] == self.my_id or p.get("folded"):
                continue
            hole = parse_cards(p.get("hole_cards"))
            if len(hole) != 2:
                continue
            s = self.model.get(p["id"])
            s.showdowns += 1
            if p["id"] in self.hand.aggressive_postflop and category_of(evaluate(hole + board)) == HIGH_CARD:
                s.bluffs_shown += 1
