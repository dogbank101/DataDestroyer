import argparse
import statistics
import tempfile
import ast
import csv
import os
import random
import sys
import time
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
sys.path.insert(0, PROJECT)

from pokerbot import Config, PokerAgent
from testbots.baselines import STYLES
from testbots.hardbots import HARD_STYLES
from pokerbot.actions import retry_action

STYLES.update(HARD_STYLES)


def load_engine(server_path):
    sys.path.insert(0, os.path.abspath(server_path))
    from app.engine import PokerEngine
    return PokerEngine


def make_bot(name, pid, seed, fast, variant, memory_path=None):
    if name == "ours":
        cfg = Config()
        if fast:
            cfg.mc_iterations, cfg.mc_time_limit = 300, 0.2
        for key, value in variant.items():
            setattr(cfg, key, value)
        return PokerAgent(pid, cfg, seed=seed, memory_path=memory_path)
    bot = STYLES[name](pid, seed=seed)
    if fast and hasattr(bot, "iterations"):
        bot.iterations = 200
    return bot


def broadcast(engine, bots):
    for pid, bot in bots.items():
        bot.observe(engine.snapshot(pid))


def play_match(Engine, names, seed, fast, variant, memory_path=None, rotation=None, timeout_s=5.0):
    rng = random.Random(seed)
    random.seed(seed)
    engine = Engine(starting_stack=1000, small_blind=10, big_blind=20, max_hands=100)
    pids = [f"{n}-{i + 1}" for i, n in enumerate(names)]
    n = len(pids)
    if rotation is None:
        order = list(range(n))
        rng.shuffle(order)
    else:
        order = [(k + rotation) % n for k in range(n)]
    bots = {}
    for i in order:
        engine.add_player(pids[i], pids[i])
        bots[pids[i]] = make_bot(names[i], pids[i], seed * 31 + i, fast, variant, memory_path)
    stats = defaultdict(lambda: {"decisions": 0, "ms": 0.0, "max_ms": 0.0, "invalid": 0, "timeouts": 0})

    while not engine.match_complete and engine.can_start_hand():
        engine.start_hand()
        broadcast(engine, bots)
        guard = 0
        while engine.phase not in ("WAITING", "SHOWDOWN") and guard < 500:
            guard += 1
            pid = engine.current_turn
            if pid is None:
                break
            bot = bots[pid]
            t0 = time.perf_counter()
            action, amount = bot.act(engine.snapshot(pid))
            ms = (time.perf_counter() - t0) * 1000
            s = stats[pid]
            s["decisions"] += 1
            s["ms"] += ms
            s["max_ms"] = max(s["max_ms"], ms)
            if ms > timeout_s * 1000:
                s["timeouts"] += 1
                action, amount = ("check" if engine.players[pid].bet == engine.current_bet else "fold"), 0
            result = engine.place_action(pid, action, int(amount) if action in ("bet", "raise") else 0)
            if not result["ok"]:
                s["invalid"] += 1
                snap = engine.snapshot(pid)
                me = next(p for p in snap["players"] if p["id"] == pid)
                fallback, _ = retry_action(snap, me, action)
                engine.place_action(pid, fallback, 0)
            broadcast(engine, bots)
        if engine.phase == "SHOWDOWN":
            engine.finalize_showdown()
            broadcast(engine, bots)

    stacks = {pid: engine.players[pid].stack for pid in pids}
    ranking = sorted(pids, key=lambda p: stacks[p], reverse=True)
    return pids, stacks, ranking, stats, engine.hands_completed


def record(writer, args, m, rot, seed, result, totals, deal_chips):
    pids, stacks, ranking, stats, hands = result
    for pid in pids:
        style = pid.rsplit("-", 1)[0]
        deal_chips[style].append(stacks[pid])
        s = stats[pid]
        avg = s["ms"] / s["decisions"] if s["decisions"] else 0
        writer.writerow([args.label + (" dup" if args.duplicate else ""),
                         " ".join(args.set), m if rot is None else f"{m}.{rot}", seed, pid, style, stacks[pid],
                         ranking.index(pid) + 1, hands, round(avg, 1), round(s["max_ms"], 1), s["invalid"]])
        t = totals[style]
        t["chips"] += stacks[pid]
        t["matches"] += 1
        t["wins"] += ranking[0] == pid
        t["ms"] += s["ms"]
        t["dec"] += s["decisions"]
        t["max_ms"] = max(t["max_ms"], s["max_ms"])
        t["invalid"] += s["invalid"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--players", nargs="+", required=True, help="ours / " + " / ".join(sorted(STYLES)))
    parser.add_argument("--matches", type=int, default=10)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--server-path", default=os.path.join(PROJECT, "..", "ai-poker-server"))
    parser.add_argument("--full", action="store_true", help="use the full simulation count (slower)")
    parser.add_argument("--label", default="")
    parser.add_argument("--duplicate", action="store_true",
                        help="duplicate poker: each deal is replayed once per seat rotation (matches = deals x players)")
    parser.add_argument("--set", nargs="*", default=[], help="config overrides for 'ours', e.g. exploits=False")
    args = parser.parse_args()

    variant = {}
    for item in args.set:
        key, value = item.split("=", 1)
        try:
            variant[key] = ast.literal_eval(value)
        except (ValueError, SyntaxError):
            variant[key] = value

    Engine = load_engine(args.server_path)
    memory_path = os.path.join(tempfile.gettempdir(), f"holdem-sim-memory-{os.getpid()}.json")
    if os.path.exists(memory_path):
        os.remove(memory_path)
    os.makedirs(os.path.join(PROJECT, "results"), exist_ok=True)
    out = os.path.join(PROJECT, "results", "matches.csv")
    new_file = not os.path.exists(out)
    totals = defaultdict(lambda: {"chips": 0, "wins": 0, "matches": 0, "ms": 0.0, "dec": 0, "max_ms": 0.0, "invalid": 0})
    unit_means = defaultdict(list)
    started = time.time()
    with open(out, "a", newline="") as f:
        writer = csv.writer(f)
        if new_file:
            writer.writerow(["label", "settings", "match", "seed", "bot", "style", "final_stack",
                             "place", "hands", "avg_ms", "max_ms", "invalid_actions"])
        rotations = range(len(args.players)) if args.duplicate else [None]
        for m in range(args.matches):
            seed = args.seed * 10007 + m
            deal_chips = defaultdict(list)
            for rot in rotations:
                result = play_match(Engine, args.players, seed, not args.full, variant, memory_path, rot)
                record(writer, args, m, rot, seed, result, totals, deal_chips)
            for style, chips in deal_chips.items():
                unit_means[style].append(sum(chips) / len(chips))
            print(f"deal {m + 1}/{args.matches}: "
                  + ", ".join(f"{st}={sum(c) / len(c):.0f}" for st, c in deal_chips.items()), flush=True)

    if os.path.exists(memory_path):
        import json
        with open(memory_path) as mf:
            mem = json.load(mf)
        b = mem.get("bandit", {})
        print("styles learned:", {k: (b["count"][k], round(b["total"][k] / b["count"][k], 2) if b["count"][k] else None) for k in b.get("count", {})})
        os.remove(memory_path)
    print(f"\n{args.matches} matches in {time.time() - started:.0f}s  label={args.label!r} settings={args.set}")
    print(f"{'style':10} {'avg chips':>10} {'+/- SE':>8} {'1st place':>10} {'avg ms':>8} {'max ms':>8} {'invalid':>8}")
    for style, t in sorted(totals.items(), key=lambda kv: -kv[1]["chips"] / kv[1]["matches"]):
        u = unit_means[style]
        se = statistics.stdev(u) / len(u) ** 0.5 if len(u) > 1 else 0
        print(f"{style:10} {t['chips'] / t['matches']:>10.0f} {se:>8.0f} {t['wins'] / t['matches']:>10.0%} "
              f"{(t['ms'] / t['dec'] if t['dec'] else 0):>8.1f} {t['max_ms']:>8.0f} {t['invalid']:>8}")


if __name__ == "__main__":
    main()
