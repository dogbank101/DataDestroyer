import argparse
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
sys.path.insert(0, PROJECT)

from pokerbot.cards import evaluate, rank_of, suit_of


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--hands", type=int, default=20000)
    parser.add_argument("--server-path", default=os.path.join(PROJECT, "..", "ai-poker-server"))
    args = parser.parse_args()
    sys.path.insert(0, os.path.abspath(args.server_path))
    from app.engine import Card, PokerEngine, Suit

    suits = [Suit.HEARTS, Suit.DIAMONDS, Suit.CLUBS, Suit.SPADES]
    to_server = lambda c: Card(rank_of(c), suits[suit_of(c)])
    rng = random.Random(7)
    mismatches = 0
    for _ in range(args.hands):
        cards = rng.sample(range(52), 9)
        board, a, b = cards[:5], cards[5:7], cards[7:9]
        ours = (evaluate(a + board) > evaluate(b + board)) - (evaluate(a + board) < evaluate(b + board))
        sa = PokerEngine.evaluate_best_hand([to_server(c) for c in a + board])
        sb = PokerEngine.evaluate_best_hand([to_server(c) for c in b + board])
        theirs = (sa > sb) - (sa < sb)
        if ours != theirs:
            mismatches += 1
            if mismatches <= 5:
                print("MISMATCH", a, b, board, ours, theirs)
    print(f"{args.hands} head-to-head comparisons, {mismatches} disagreements")


if __name__ == "__main__":
    main()
