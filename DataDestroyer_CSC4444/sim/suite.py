import argparse
import ast
import multiprocessing as mp
import os
import random
import statistics
import sys
import time
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
sys.path.insert(0, PROJECT)

LINEUPS = {
    "classmate": ["station", "textbook", "rules", "shover", "adaptive"],
    "hard": ["gto", "reader", "ev", "lag", "jammer"],
    "shove": ["shover", "jammer", "shover", "textbook", "station"],
    "headsup": [["textbook"], ["station"], ["shover"], ["gto"], ["reader"], ["lag"], ["ev"], ["adaptive"]],
}

_ENGINE = None


def _engine(server_path):
    global _ENGINE
    if _ENGINE is None:
        sys.path.insert(0, os.path.abspath(server_path))
        from app.engine import PokerEngine
        _ENGINE = PokerEngine
    return _ENGINE


def _parse_set(items):
    out = {}
    for item in items or []:
        key, value = item.split("=", 1)
        try:
            out[key] = ast.literal_eval(value)
        except (ValueError, SyntaxError):
            out[key] = value
    return out


def _warm_memory(agent, arm, memory_from, pids):
    import json
    if arm == "frozen":
        from testbots.frozen_pokerbot.opponents import OpponentStats
    else:
        from pokerbot.opponents import OpponentStats
    with open(memory_from, encoding="utf-8") as f:
        saved = json.load(f).get("opponents", {})
    by_style = {pid.rsplit("-", 1)[0]: raw for pid, raw in saved.items()}
    fields = OpponentStats.__dataclass_fields__
    for pid in pids:
        raw = by_style.get(pid.rsplit("-", 1)[0])
        if raw is None or pid == agent.id:
            continue
        st = OpponentStats(**{k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
                              for k, v in raw.items() if k in fields})
        for name, ftype in fields.items():
            val = getattr(st, name)
            if isinstance(val, int) and not isinstance(val, bool):
                setattr(st, name, int(val * 0.5))
        st.recent_shoves = list(st.recent_shoves)[-20:]
        agent.model.stats[pid] = st


def make_ours(arm, pid, seed, overrides, memory_from=None, pids=()):
    if arm == "frozen":
        from testbots.frozen_pokerbot import Config, PokerAgent
    else:
        from pokerbot import Config, PokerAgent
    cfg = Config()
    cfg.mc_iterations, cfg.mc_time_limit = 300, 5.0
    cfg.log_decisions = False
    for k, v in overrides.items():
        if not hasattr(cfg, k):
            if arm == "frozen":
                continue
            raise SystemExit(f"unknown setting {k}")
        setattr(cfg, k, v)
    agent = PokerAgent(pid, cfg, seed=seed, memory_path=None)
    if memory_from:
        _warm_memory(agent, arm, memory_from, pids)
    return agent


def make_opponent(name, pid, seed):
    from testbots.baselines import STYLES
    from testbots.hardbots import HARD_STYLES
    styles = dict(STYLES, **HARD_STYLES)
    bot = styles[name](pid, seed=seed)
    if hasattr(bot, "iterations"):
        bot.iterations = 200
    if hasattr(bot, "cfg"):
        bot.cfg.mc_iterations, bot.cfg.mc_time_limit = 300, 5.0
        bot.cfg.log_decisions = False
    return bot


def play(job):
    from pokerbot.actions import retry_action
    server_path, arm, overrides, opponents, seed, memory_from = job
    Engine = _engine(server_path)
    rng = random.Random(seed)
    random.seed(seed)
    names = ["ours"] + list(opponents)
    pids = [f"{n}-{i + 1}" for i, n in enumerate(names)]
    order = list(range(len(pids)))
    rng.shuffle(order)
    engine = Engine(starting_stack=1000, small_blind=10, big_blind=20, max_hands=100)
    bots = {}
    for i in order:
        engine.add_player(pids[i], pids[i])
        bseed = seed * 31 + i
        bots[pids[i]] = (make_ours(arm, pids[i], bseed, overrides, memory_from, pids) if i == 0
                         else make_opponent(names[i], pids[i], bseed))
    me = pids[0]
    st = {"decisions": 0, "ms": 0.0, "max_ms": 0.0, "invalid": 0, "timeouts": 0}

    def broadcast():
        for pid, bot in bots.items():
            bot.observe(engine.snapshot(pid))

    while not engine.match_complete and engine.can_start_hand():
        engine.start_hand()
        broadcast()
        guard = 0
        while engine.phase not in ("WAITING", "SHOWDOWN") and guard < 500:
            guard += 1
            pid = engine.current_turn
            if pid is None:
                break
            t0 = time.perf_counter()
            action, amount = bots[pid].act(engine.snapshot(pid))
            ms = (time.perf_counter() - t0) * 1000
            if pid == me:
                st["decisions"] += 1
                st["ms"] += ms
                st["max_ms"] = max(st["max_ms"], ms)
                if ms > 5000:
                    st["timeouts"] += 1
            result = engine.place_action(pid, action, int(amount) if action in ("bet", "raise") else 0)
            if not result["ok"]:
                if pid == me:
                    st["invalid"] += 1
                snap = engine.snapshot(pid)
                mine = next(p for p in snap["players"] if p["id"] == pid)
                engine.place_action(pid, retry_action(snap, mine, action)[0], 0)
            broadcast()
        if engine.phase == "SHOWDOWN":
            engine.finalize_showdown()
            broadcast()
    stacks = {pid: engine.players[pid].stack for pid in pids}
    top = max(stacks.values())
    leaders = [p for p in pids if stacks[p] == top]
    first = 1.0 / len(leaders) if me in leaders else 0.0
    st["errors"] = getattr(bots[me], "error_count", 0)
    return {"chips": stacks[me], "first": first, **st}


def run_arm(pool, server_path, arm, overrides, opponents_list, seeds, memory_from=None):
    jobs = [(server_path, arm, overrides, opps, s, memory_from) for s in seeds for opps in opponents_list]
    return pool.map(play, jobs, chunksize=4)


def paired(a, b, key):
    d = [y[key] - x[key] for x, y in zip(a, b)]
    mean = statistics.mean(d)
    se = statistics.stdev(d) / len(d) ** 0.5 if len(d) > 1 else 0.0
    return mean, se


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", default="frozen", choices=["frozen", "ours"])
    ap.add_argument("--b", default="ours", choices=["frozen", "ours"])
    ap.add_argument("--a-set", nargs="*", default=[])
    ap.add_argument("--b-set", nargs="*", default=[])
    ap.add_argument("--lineups", nargs="+", default=["classmate", "hard", "shove", "headsup"])
    ap.add_argument("--matches", type=int, default=100, help="seeds per lineup (heads-up: per opponent)")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--memory-from", default=None,
                    help="start every match with the opponent stats in this memory file (read-only), "
                         "e.g. memory/ours.json, matched by bot style")
    ap.add_argument("--per-opponent", action="store_true", help="heads-up: one row per opponent")
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 2)
    ap.add_argument("--server-path", default=os.path.join(PROJECT, "..", "ai-poker-server"))
    args = ap.parse_args()
    a_set, b_set = _parse_set(args.a_set), _parse_set(args.b_set)

    started = time.time()
    print(f"A = {args.a} {args.a_set}   B = {args.b} {args.b_set}   {args.matches} seeds/lineup, seed {args.seed}")
    print(f"{'lineup':10} {'n':>5} {'1st A':>7} {'1st B':>7} {'diff (B-A)':>17} {'chips A':>8} {'chips B':>8} "
          f"{'chips diff':>15} {'inval A/B':>10} {'ms A/B':>11} {'max ms B':>8}")
    all_a, all_b = [], []
    with mp.Pool(args.workers) as pool:
        for lineup in args.lineups:
            opps = LINEUPS[lineup]
            opponents_list = opps if isinstance(opps[0], list) else [opps]
            seeds = [args.seed * 100003 + sum(map(ord, lineup)) * 1000 + m for m in range(args.matches)]
            a = run_arm(pool, args.server_path, args.a, a_set, opponents_list, seeds, args.memory_from)
            b = run_arm(pool, args.server_path, args.b, b_set, opponents_list, seeds, args.memory_from)
            all_a += a
            all_b += b
            _row(lineup, a, b)
            if len(opponents_list) > 1 and args.per_opponent:
                k = len(opponents_list)
                for j, opp in enumerate(opponents_list):
                    _row("  vs " + opp[0], a[j::k], b[j::k])
    if len(args.lineups) > 1:
        _row("ALL", all_a, all_b)
    print(f"({time.time() - started:.0f}s)  verdict uses 2 standard errors; |diff| < 2 SE = within noise")


def _row(name, a, b):
    f_mean, f_se = paired(a, b, "first")
    c_mean, c_se = paired(a, b, "chips")
    fa = statistics.mean(x["first"] for x in a)
    fb = statistics.mean(x["first"] for x in b)
    ca = statistics.mean(x["chips"] for x in a)
    cb = statistics.mean(x["chips"] for x in b)
    ia, ib = sum(x["invalid"] for x in a), sum(x["invalid"] for x in b)
    ma = sum(x["ms"] for x in a) / max(1, sum(x["decisions"] for x in a))
    mb = sum(x["ms"] for x in b) / max(1, sum(x["decisions"] for x in b))
    mx = max(x["max_ms"] for x in b)
    eb = sum(x.get("errors", 0) for x in b)
    if eb:
        print(f"   !! B hit the error fallback {eb} times")
    flag = "" if abs(f_mean) <= 2 * f_se or f_se == 0 else (" +" if f_mean > 0 else " -")
    print(f"{name:10} {len(a):>5} {fa:>7.1%} {fb:>7.1%} {f_mean * 100:>+8.1f} ±{f_se * 100:4.1f}pt{flag:2} "
          f"{ca:>8.0f} {cb:>8.0f} {c_mean:>+8.0f} ±{c_se:4.0f} {ia:>4}/{ib:<4} {ma:>5.1f}/{mb:<5.1f} {mx:>8.0f}", flush=True)


if __name__ == "__main__":
    main()
