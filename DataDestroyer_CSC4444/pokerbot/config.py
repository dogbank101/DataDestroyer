from dataclasses import dataclass, field


@dataclass
class Config:
    mc_iterations: int = 4000
    mc_time_limit: float = 1.5
    use_ranges: bool = True
    postflop_reading: bool = True
    legacy_sampler: bool = False
    soft_ranges: bool = False

    open_range: dict = field(default_factory=lambda: {0: 0.40, 1: 0.27, 2: 0.20, 3: 0.16})
    open_range_early: float = 0.13
    sb_open_range: float = 0.33
    hu_open_range: float = 0.75
    hu_open_gate: bool = False
    hu_reshove_limit: float = 0.15
    hu_bb_defend_range: float = 0.0
    hu_min_eff_bb: float = 15
    open_size_bb: tuple = (2.5, 3.0)
    reraise_share: float = 0.30
    call_share: float = 0.80
    min_call_range: float = 0.04
    big_decision_share: float = 0.25
    big_call_margin: float = 0.03
    short_stack_bb: float = 10
    push_range: float = 0.30
    call_push_range: float = 0.12
    short_stack_equity_calls: bool = True
    allin_pricing: bool = True

    value_bet_equity: float = 0.58
    value_raise_equity: float = 0.72
    per_extra_opponent: float = 0.06
    call_margin: float = 0.03
    multi_street_margin: float = 0.05
    bet_sizes: tuple = (0.5, 0.75, 1.0)
    allin_commit_share: float = 0.7
    commit_equity: float = 0.70
    reraised_margin: float = 0.06
    stackoff_margin: float = 0.05

    river_ev_sizing: bool = False
    river_sizes: tuple = (0.5, 1.0)
    river_call_elasticity: float = 1.0
    river_ev_allow_check: bool = True
    river_ev_budget: float = 0.5
    late_match: bool = True
    endgame: bool = True
    endgame_window: int = 100
    endgame_trail_chips: int = 200
    endgame_lead_chips: int = 300
    endgame_protect: bool = False
    lock_mode: str = "safe"
    chase_strength: float = 1.0
    range_check: str = "log"

    bluffing: bool = True
    trapping: bool = True
    trap_equity: float = 0.85
    trap_rate: float = 0.25
    max_bluff_opponents: int = 2
    bluff_max_equity: float = 0.40
    bluff_max_stack_share: float = 0.25
    bluff_budget: bool = True

    opponent_model: bool = True
    exploits: bool = True
    balanced_mode: bool = True
    min_hands_to_classify: int = 10
    shove_prior: float = None
    shove_prior_weight: float = 5
    shove_blend: bool = False
    board_relative_floors: bool = False
    board_relative_min_bets: int = 1
    split_shoves: bool = True

    learning: bool = True
    bandit_exploration: float = 10.0
    memory: bool = True
    open_mult: float = 1.0
    bluff_mult: float = 1.0

    house_rules: bool = True
    early_cap_hands: int = 0
    early_cap_share: float = 0.80
    early_cap_calls: bool = True

    log_decisions: bool = True
