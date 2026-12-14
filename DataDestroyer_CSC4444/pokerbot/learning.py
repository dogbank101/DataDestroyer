import json
import math
import os
from dataclasses import asdict

from .opponents import OpponentStats

STYLES = {
    "steady": {},
    "tight": {"value_bet_equity": +0.04, "call_margin": +0.03, "open_mult": 0.8, "bluff_mult": 0.5},
    "aggressive": {"value_bet_equity": -0.04, "call_margin": -0.01, "open_mult": 1.25, "bluff_mult": 1.5},
}
REWARD_CLIP_BB = 30


class StyleBandit:
    def __init__(self, exploration=10.0):
        self.exploration = exploration
        self.count = {name: 0 for name in STYLES}
        self.total = {name: 0.0 for name in STYLES}

    def choose(self):
        for name in STYLES:
            if self.count[name] == 0:
                return name
        n = sum(self.count.values())
        return max(STYLES, key=lambda s: self.total[s] / self.count[s]
                   + self.exploration * math.sqrt(math.log(n) / self.count[s]))

    def update(self, style, reward_bb):
        reward_bb = max(-REWARD_CLIP_BB, min(REWARD_CLIP_BB, reward_bb))
        self.count[style] += 1
        self.total[style] += reward_bb

    def summary(self):
        return {s: {"hands": self.count[s], "avg_bb": round(self.total[s] / self.count[s], 2) if self.count[s] else None}
                for s in STYLES}


def apply_style(base_cfg, style):
    from copy import copy
    cfg = copy(base_cfg)
    for key, delta in STYLES[style].items():
        if key.endswith("_mult"):
            setattr(cfg, key, getattr(base_cfg, key) * delta)
        else:
            setattr(cfg, key, getattr(base_cfg, key) + delta)
    return cfg


def save_memory(path, model, bandit):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    data = {"opponents": {pid: asdict(s) for pid, s in model.stats.items()},
            "bandit": {"count": bandit.count, "total": bandit.total}}
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def load_memory(path, model, bandit, decay=0.5):
    if not path or not os.path.exists(path):
        return False
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return False
    for pid, raw in data.get("opponents", {}).items():
        known = OpponentStats.__dataclass_fields__
        s = OpponentStats(**{k: v for k, v in raw.items() if k in known})
        for field_name in ("hands", "vpip_hands", "pfr_hands", "shove_hands", "open_shove_hands", "open_shove_chances",
                           "reshove_hands", "reshove_chances", "allin_calls", "aggressive_actions", "passive_actions",
                           "faced_bets", "folds_to_bet", "decisions", "timeouts", "showdowns", "bluffs_shown"):
            setattr(s, field_name, int(getattr(s, field_name) * decay))
        s.bet_fractions = s.bet_fractions[-30:]
        s.recent_shoves = list(s.recent_shoves)[-20:]
        model.stats[pid] = s
    b = data.get("bandit", {})
    for name in STYLES:
        if name in b.get("count", {}):
            bandit.count[name] = b["count"][name]
            bandit.total[name] = b["total"][name]
    return True
