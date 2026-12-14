import random

from .equity import estimate_equity
from .preflop import percentile
from .cards import PAIR, TWO_PAIR, parse_cards


class Strategy:
    def __init__(self, config, model, rng=None):
        self.cfg = config
        self.model = model
        self.rng = rng or random.Random()

    @staticmethod
    def _dealt(state):
        return [p for p in state["players"] if p.get("hole_cards")]

    def _seats_from_button(self, state, my_id):
        dealt = [p["id"] for p in self._dealt(state)]
        if state.get("dealer") not in dealt or my_id not in dealt:
            return 0
        n = len(dealt)
        return (dealt.index(state["dealer"]) - dealt.index(my_id)) % n

    def _profile(self, pid):
        if not self.cfg.opponent_model:
            return "textbook"
        return self.model.profile(pid)

    def _balanced(self, opponents):
        return self.cfg.balanced_mode and any(self._profile(p["id"]) == "trained" for p in opponents)

    def _bet_size(self, pot, prefer_big=False):
        sizes = self.cfg.bet_sizes
        if prefer_big:
            return sizes[-1] * pot
        return self.rng.choice(sizes) * pot

    def _floor(self, pid, hand_info):
        bets = hand_info.postflop_bets.get(pid, 0)
        floor = TWO_PAIR if bets >= 2 else PAIR if bets == 1 else 0
        if floor and self.cfg.opponent_model:
            s = self.model.get(pid)
            if self._profile(pid) in ("maniac", "trained") or s.bluffs_shown >= 1:
                floor -= 1
        return floor

    def _bluff_ok(self, hand_info, me, chips):
        if not self.cfg.bluff_budget:
            return True
        if getattr(hand_info, "bluff_budget", None) is None:
            hand_info.bluff_budget = self.cfg.bluff_max_stack_share * (me["stack"] + me["bet"])
            hand_info.bluff_spent = 0.0
        if hand_info.bluff_spent + chips > hand_info.bluff_budget:
            return False
        hand_info.bluff_spent += chips
        return True

    def decide(self, state, me, hand_info):
        hole = parse_cards(me.get("hole_cards"))
        if len(hole) != 2:
            return "check", 0, "no cards"
        opponents = [p for p in self._dealt(state) if p["id"] != me["id"] and not p["folded"]]
        if state["phase"] == "PREFLOP":
            return self._preflop(state, me, hole, opponents, hand_info)
        return self._postflop(state, me, hole, opponents, hand_info)

    def _preflop(self, state, me, hole, opponents, hand_info):
        cfg = self.cfg
        bb = state["big_blind"]
        to_call = state["current_bet"] - me["bet"]
        stack_total = me["stack"] + me["bet"]
        stack_bb = stack_total / bb
        p = percentile(*hole)
        seat = self._seats_from_button(state, me["id"])
        is_sb = me["id"] == state.get("small_blind_player")
        is_bb = me["id"] == state.get("big_blind_player")
        raisers = [pid for pid in hand_info.raised_preflop if pid != me["id"]]
        limpers = [pid for pid in hand_info.called_preflop if pid != me["id"] and pid not in raisers]
        tag = f"preflop pct={p:.2f} seat={seat}"

        if stack_bb <= cfg.short_stack_bb:
            if not raisers and p <= cfg.push_range * (1.3 if seat <= 1 else 1.0):
                return "raise", stack_total, tag + " short-stack shove"
            if raisers and p <= cfg.call_push_range:
                return "raise", stack_total, tag + " short-stack re-shove"
            return "fold", 0, tag + " short-stack fold"

        if not raisers:
            if is_bb:
                if p <= 0.08:
                    return "raise", (3 + len(limpers)) * bb, tag + " BB raise vs limps"
                return "check", 0, tag + " BB check"
            rng_open = cfg.sb_open_range if is_sb else cfg.open_range.get(seat, cfg.open_range_early)
            if cfg.exploits and cfg.opponent_model:
                behind = [o for o in opponents if o["id"] in (state.get("small_blind_player"), state.get("big_blind_player"))]
                if behind and all(self._profile(o["id"]) == "rock" for o in behind):
                    rng_open *= 1.3
            rng_open *= cfg.open_mult
            if limpers:
                rng_open *= 0.7
            if p <= rng_open:
                size = self.rng.choice(cfg.open_size_bb) * bb + len(limpers) * bb
                return "raise", size, tag + f" open-raise (range {rng_open:.2f})"
            if is_sb and p <= 0.45 and limpers:
                return "call", 0, tag + " SB complete"
            return "fold", 0, tag + f" fold (range {rng_open:.2f})"

        if to_call >= cfg.big_decision_share * stack_total and cfg.opponent_model:
            return self._big_preflop_decision(state, me, hole, opponents, hand_info, to_call, stack_total, tag)

        ranges = []
        for pid in raisers:
            r = self.model.range_fraction(pid, True, False) if cfg.opponent_model else 0.15
            prof = self._profile(pid)
            if cfg.exploits and not self._balanced(opponents):
                if prof == "maniac":
                    r = max(r, 0.40)
                elif prof == "rock":
                    r = min(r, 0.08)
            ranges.append(r)
        r = min(ranges)
        if state["current_bet"] > 4 * bb and len(raisers) == 1 and state["current_bet"] > 10 * bb:
            r *= 0.6
        if len(raisers) > 1:
            r *= 0.5
        reraise_rng = max(r * cfg.reraise_share, 0.025)
        call_rng = max(r * cfg.call_share, cfg.min_call_range)
        if to_call > 0.35 * stack_total:
            call_rng = max(r * 0.45, 0.03)
        elif is_bb and to_call <= 2 * bb:
            call_rng *= 1.4
        tag += f" vs-raise r={r:.2f}"
        if p <= reraise_rng:
            mult = 3.0 if seat <= 1 else 3.5
            return "raise", mult * state["current_bet"], tag + " re-raise"
        if p <= call_rng:
            return "call", 0, tag + " call"
        return "fold", 0, tag + " fold"

    def _big_preflop_decision(self, state, me, hole, opponents, hand_info, to_call, stack_total, tag):
        contest = [o for o in opponents if o["id"] in hand_info.raised_preflop or o["id"] in hand_info.called_preflop]
        if not contest:
            contest = opponents
        ranges = [self.model.range_fraction(o["id"], o["id"] in hand_info.raised_preflop,
                                            o["id"] in hand_info.called_preflop,
                                            o["id"] in hand_info.shoved_preflop) for o in contest]
        eq, runs = estimate_equity(hole, [], len(contest), ranges, 800, 0.3, self.rng)
        pot_odds = to_call / (state["pot"] + to_call)
        tag += f" big-decision eq={eq:.2f} odds={pot_odds:.2f} ranges={[round(r, 2) for r in ranges]}"
        if eq >= pot_odds + 0.03:
            if eq >= 0.55 and len(contest) == 1:
                return "raise", stack_total, tag + " shove"
            return "call", 0, tag + " call"
        return "fold", 0, tag + " fold"

    def _postflop(self, state, me, hole, opponents, hand_info):
        cfg = self.cfg
        board = parse_cards(state["community_cards"])
        n = len(opponents)
        pot = state["pot"]
        to_call = state["current_bet"] - me["bet"]
        stack = me["stack"]
        balanced = self._balanced(opponents)
        exploit = cfg.exploits and cfg.opponent_model and not balanced
        profiles = [self._profile(o["id"]) for o in opponents]

        ranges = None
        if cfg.use_ranges and cfg.opponent_model:
            ranges = [self.model.range_fraction(o["id"], o["id"] in hand_info.raised_preflop,
                                                o["id"] in hand_info.called_preflop) for o in opponents]
        elif cfg.use_ranges:
            ranges = [0.15 if o["id"] in hand_info.raised_preflop else 0.35 if o["id"] in hand_info.called_preflop else 1.0
                      for o in opponents]
        floors = [self._floor(o["id"], hand_info) for o in opponents] if cfg.postflop_reading else None
        eq, runs = estimate_equity(hole, board, n, ranges, cfg.mc_iterations, cfg.mc_time_limit, self.rng, floors)

        extra = max(0, n - 1) * cfg.per_extra_opponent
        value_bet = cfg.value_bet_equity + extra
        value_raise = cfg.value_raise_equity + extra
        street = state["phase"]
        tag = f"{street.lower()} eq={eq:.2f} n={n} sims={runs}" + (" balanced" if balanced else "")

        all_station = exploit and profiles and all(pr == "station" for pr in profiles)
        all_broken = exploit and profiles and all(pr == "broken" for pr in profiles)

        def commit(amount_target):
            if amount_target - me["bet"] >= cfg.allin_commit_share * stack and eq >= cfg.commit_equity:
                return me["bet"] + stack
            if eq < cfg.commit_equity:
                return min(amount_target, me["bet"] + 0.5 * stack)
            return amount_target

        if to_call == 0:
            if all_broken:
                return "raise", state["big_blind"], tag + " bet into timing-out bot"
            if eq >= value_bet:
                if cfg.trapping and eq >= cfg.trap_equity and street != "RIVER" and self.rng.random() < cfg.trap_rate:
                    return "check", 0, tag + " trap check"
                size = self._bet_size(pot, prefer_big=all_station)
                if all_station:
                    value_bet -= 0.03
                return "raise", commit(size), tag + f" value bet {size / max(pot, 1):.2f}pot"
            if cfg.bluffing and not all_station and n <= cfg.max_bluff_opponents and eq < cfg.bluff_max_equity:
                frac = self.rng.choice(cfg.bet_sizes)
                if frac * pot > cfg.bluff_max_stack_share * stack:
                    frac = cfg.bluff_max_stack_share * stack / max(pot, 1)
                share = frac / (1 + 2 * frac)
                folds = 1.0
                if exploit:
                    folds = min(1.2, sum(self.model.get(o["id"]).fold_to_bet for o in opponents) / n / 0.45)
                if street == "RIVER":
                    prob = share * folds if eq < 0.25 else 0.0
                elif eq >= 0.30:
                    prob = share * folds
                else:
                    prob = share * folds * 0.5
                prob *= cfg.bluff_mult
                if self.rng.random() < prob and frac >= 0.25 and self._bluff_ok(hand_info, me, frac * pot - me["bet"]):
                    return "raise", frac * pot, tag + f" bluff {frac:.2f}pot (p={prob:.2f})"
            return "check", 0, tag + " check"

        pot_odds = to_call / (pot + to_call)
        margin = cfg.call_margin
        if exploit:
            bettor = (state.get("last_action") or {}).get("player")
            prof = self._profile(bettor) if bettor else "textbook"
            honest = bettor and self.model.get(bettor).showdowns >= 3 and self.model.get(bettor).bluffs_shown == 0
            if prof in ("textbook", "rock") and street in ("TURN", "RIVER") and honest:
                margin += 0.07
            elif prof == "maniac":
                margin -= 0.06
        bettor_id = (state.get("last_action") or {}).get("player")
        shover = bettor_id and self.model.get(bettor_id).shove_rate > 0.5
        if me["bet"] > 0 and not shover:
            margin += cfg.reraised_margin + (0.04 if street == "RIVER" else 0.0)
            tag += " reraised"
        if to_call >= 0.5 * stack and not shover:
            margin += cfg.stackoff_margin
        if street in ("FLOP", "TURN") and eq < value_raise and to_call >= 0.2 * pot:
            margin += cfg.multi_street_margin
            tag += " multistreet"
        tag += f" odds={pot_odds:.2f} margin={margin:.2f}"

        if eq >= value_raise:
            if cfg.trapping and eq >= cfg.trap_equity and street != "RIVER" and self.rng.random() < cfg.trap_rate:
                return "call", 0, tag + " trap call"
            target = state["current_bet"] + self._bet_size(pot + to_call, prefer_big=all_station)
            return "raise", commit(target), tag + " value raise"
        if eq >= pot_odds + margin:
            return "call", 0, tag + " call (equity beats price)"
        if (cfg.bluffing and street in ("FLOP", "TURN") and n == 1 and eq >= 0.30 and not all_station
                and to_call < 0.25 * stack):
            folds = self.model.get(opponents[0]["id"]).fold_to_bet if exploit else 0.45
            if self.rng.random() < 0.15 * folds / 0.45:
                target = state["current_bet"] * 2.5 + pot * 0.25
                if target - me["bet"] <= cfg.bluff_max_stack_share * stack and self._bluff_ok(hand_info, me, target - me["bet"]):
                    return "raise", target, tag + " semi-bluff raise"
        return "fold", 0, tag + " fold"
