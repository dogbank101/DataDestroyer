import statistics
from dataclasses import dataclass, field

PRIOR_WEIGHT = 5
PRIOR = {"vpip": 0.25, "pfr": 0.15, "aggression": 0.40, "fold_to_bet": 0.45, "shove": 0.03}


@dataclass
class OpponentStats:
    hands: int = 0
    vpip_hands: int = 0
    pfr_hands: int = 0
    shove_hands: int = 0
    open_shove_hands: int = 0
    open_shove_chances: int = 0
    reshove_hands: int = 0
    reshove_chances: int = 0
    allin_calls: int = 0
    aggressive_actions: int = 0
    passive_actions: int = 0
    faced_bets: int = 0
    folds_to_bet: int = 0
    decisions: int = 0
    timeouts: int = 0
    showdowns: int = 0
    bluffs_shown: int = 0
    bet_fractions: list = field(default_factory=list)
    fold_by_spot: dict = field(default_factory=dict)
    recent_shoves: list = field(default_factory=list)

    def _rate(self, hits, total, prior_key):
        return (hits + PRIOR[prior_key] * PRIOR_WEIGHT) / (total + PRIOR_WEIGHT)

    @property
    def vpip(self):
        return self._rate(self.vpip_hands, self.hands, "vpip")

    @property
    def pfr(self):
        return self._rate(self.pfr_hands, self.hands, "pfr")

    @property
    def shove_rate(self):
        return self._rate(self.shove_hands, self.hands, "shove")

    @property
    def open_shove_rate(self):
        return self._rate(self.open_shove_hands, self.open_shove_chances, "shove")

    @property
    def reshove_rate(self):
        return self._rate(self.reshove_hands, self.reshove_chances, "shove")

    @property
    def recent_shove_rate(self):
        if len(self.recent_shoves) < 8:
            return None
        return sum(self.recent_shoves) / len(self.recent_shoves)

    @property
    def aggression(self):
        return self._rate(self.aggressive_actions, self.aggressive_actions + self.passive_actions, "aggression")

    @property
    def fold_to_bet(self):
        return self._rate(self.folds_to_bet, self.faced_bets, "fold_to_bet")

    def fold_rate_at(self, street, size_frac, min_obs=4):
        faced, folds = self.fold_by_spot.get(f"{street}:{'small' if size_frac < 0.6 else 'big'}", (0, 0))
        base = self.fold_to_bet
        return (folds + base * min_obs) / (faced + min_obs), faced

    def size_spread(self):
        if len(self.bet_fractions) < 6:
            return 0.0
        return statistics.pstdev(self.bet_fractions)

    def profile(self, min_hands=15):
        if self.decisions >= 4 and self.timeouts / self.decisions > 0.3:
            return "broken"
        if self.hands < min_hands:
            return "textbook"
        if self.vpip > 0.45 and self.aggression < 0.25:
            return "station"
        if self.vpip > 0.40 and self.aggression > 0.55:
            return "maniac"
        if self.vpip < 0.15:
            return "rock"
        if self.bluffs_shown >= 2 or (self.size_spread() > 0.25 and len(set(round(f, 1) for f in self.bet_fractions)) >= 4):
            return "trained"
        return "textbook"

    def summary(self, min_hands=15):
        return {"profile": self.profile(min_hands), "hands": self.hands, "vpip": round(self.vpip, 2),
                "pfr": round(self.pfr, 2), "shove": round(self.shove_rate, 2),
                "open_shove": round(self.open_shove_rate, 2), "reshove": round(self.reshove_rate, 2),
                "allin_calls": self.allin_calls, "aggression": round(self.aggression, 2),
                "fold_to_bet": round(self.fold_to_bet, 2), "bluffs_shown": self.bluffs_shown,
                "timeouts": self.timeouts}


class OpponentModel:
    def __init__(self, min_hands=15):
        self.stats = {}
        self.min_hands = min_hands

    def get(self, player_id) -> OpponentStats:
        if player_id not in self.stats:
            self.stats[player_id] = OpponentStats()
        return self.stats[player_id]

    def profile(self, player_id) -> str:
        return self.get(player_id).profile(self.min_hands)

    def range_fraction(self, player_id, raised_preflop, called_preflop, shoved=False, shove_kind=None,
                       split_shoves=True, blend_recent=True, shove_prior=None, shove_prior_weight=PRIOR_WEIGHT) -> float:
        s = self.get(player_id)
        if shoved:
            if shove_prior is None:
                rate = lambda hits, chances, default: default
            else:
                rate = lambda hits, chances, default: (hits + shove_prior * shove_prior_weight) / (chances + shove_prior_weight)
            if split_shoves and shove_kind == "re":
                return min(1.0, max(0.04, rate(s.reshove_hands, s.reshove_chances, s.reshove_rate)))
            if split_shoves and shove_kind == "open":
                long_rate, chances = rate(s.open_shove_hands, s.open_shove_chances, s.open_shove_rate), s.open_shove_chances
            else:
                long_rate, chances = rate(s.shove_hands, s.hands, s.shove_rate), s.hands
            recent = s.recent_shove_rate
            if recent is None:
                return min(1.0, max(0.04, long_rate))
            if not blend_recent:
                return min(1.0, max(0.04, long_rate, recent))
            n, k = len(s.recent_shoves), min(chances, 40)
            return min(1.0, max(0.04, (recent * n + long_rate * k) / (n + k)))
        if raised_preflop:
            return min(1.0, max(0.05, s.pfr))
        if called_preflop:
            return min(1.0, max(0.10, s.vpip))
        return 1.0
