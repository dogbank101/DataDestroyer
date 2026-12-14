import argparse
import asyncio
import json

import websockets

from testbots.baselines import STYLES
from testbots.hardbots import HARD_STYLES

STYLES.update(HARD_STYLES)


async def run_one(bot, url):
    async with websockets.connect(url) as ws:
        await ws.send(json.dumps({"type": "join", "player_id": bot.id, "name": bot.id}))
        pending, last_turn = False, None
        async for raw in ws:
            message = json.loads(raw)
            if message["type"] in ("error", "action_result"):
                pending = False
                continue
            if message["type"] != "state":
                continue
            state = message["payload"]
            bot.observe(state)
            if state.get("hand_number") == 0:
                pending, last_turn = False, None
            if pending or state.get("current_turn") != bot.id:
                continue
            turn = (state["hand_number"], state["phase"], state["current_bet"],
                    tuple((p["id"], p["bet"], p["folded"], p["all_in"]) for p in state["players"]))
            if turn == last_turn:
                continue
            action, amount = bot.act(state)
            msg = {"type": "action", "action": action}
            if action in ("bet", "raise"):
                msg["amount"] = int(amount)
            await ws.send(json.dumps(msg))
            pending, last_turn = True, turn


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("styles", nargs="+", choices=sorted(STYLES))
    parser.add_argument("--url", default="ws://localhost:8000/ws")
    args = parser.parse_args()
    bots = [STYLES[s](f"{s}-{i + 1}") for i, s in enumerate(args.styles)]
    await asyncio.gather(*(run_one(b, args.url) for b in bots))


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
