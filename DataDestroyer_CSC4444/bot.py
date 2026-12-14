import asyncio
import json
import os
import sys
import time

import websockets

from pokerbot import PokerAgent
from pokerbot.actions import retry_action


def safe_move(state, my_id):
    try:
        me = next(p for p in state["players"] if p["id"] == my_id)
        return "check" if (state.get("current_bet") or 0) <= (me.get("bet") or 0) else "fold"
    except Exception:
        return "fold"


def turn_key(state):
    return (state.get("hand_number"), state.get("phase"), state.get("current_bet"),
            tuple((p.get("id"), p.get("bet"), p.get("folded"), p.get("all_in")) for p in state.get("players", [])))


async def play(agent, url):
    async with websockets.connect(url) as ws:
        await ws.send(json.dumps({"type": "join", "player_id": agent.id, "name": agent.id}))
        print(f"[{agent.id}] joined {url}", flush=True)
        pending, last_turn, last_state, retried, last_action = False, None, None, False, None

        async def handle(message):
            nonlocal pending, last_turn, last_state, retried, last_action
            kind = message.get("type")
            if kind == "error":
                print(f"[{agent.id}] server error: {message.get('message')}", flush=True)
                pending = False
            elif kind == "action_result":
                pending = False
                if not message["payload"].get("ok"):
                    print(f"[{agent.id}] rejected: {message['payload'].get('error')}", flush=True)
                    if last_state and not retried and last_state.get("current_turn") == agent.id:
                        me = next(p for p in last_state["players"] if p["id"] == agent.id)
                        action, _ = retry_action(last_state, me, last_action)
                        await ws.send(json.dumps({"type": "action", "action": action}))
                        pending, retried = True, True
            elif kind == "state":
                state = message["payload"]
                agent.observe(state)
                if state.get("hand_number") == 0:
                    pending, last_turn = False, None
                if pending or state.get("current_turn") != agent.id:
                    return
                turn = turn_key(state)
                if turn == last_turn:
                    return
                action, amount = agent.act(state)
                msg = {"type": "action", "action": action}
                if action in ("bet", "raise"):
                    msg["amount"] = int(amount)
                await ws.send(json.dumps(msg))
                pending, last_turn, last_state, retried, last_action = True, turn, state, False, action
                mode = getattr(agent, "mode", "normal")
                note = (" [lead locked]" if getattr(agent, "locked", False)
                        else f" [{mode}, {agent.gap:+d} behind leader]" if mode != "normal" else "")
                print(f"[{agent.id}] hand {state.get('hand_number')} {state.get('phase')}: {action} {amount or ''}"
                      f" ({agent.last_decision_ms:.0f} ms){note}", flush=True)

        async for raw in ws:
            message = None
            try:
                message = json.loads(raw)
                await handle(message)
            except websockets.ConnectionClosed:
                raise
            except Exception as error:
                print(f"[{agent.id}] skipped a message ({type(error).__name__}: {error})", flush=True)
                state = message.get("payload") if isinstance(message, dict) else None
                if not pending and isinstance(state, dict) and state.get("current_turn") == agent.id:
                    await ws.send(json.dumps({"type": "action", "action": safe_move(state, agent.id)}))
                    pending = True


async def main(player_id, url):
    log_path = os.path.join("logs", f"{player_id}-{time.strftime('%Y%m%d-%H%M%S')}.jsonl")
    memory_path = os.path.join("memory", f"{player_id}.json")
    agent = PokerAgent(player_id, log_path=log_path, memory_path=memory_path)
    while True:
        try:
            await play(agent, url)
        except (OSError, websockets.ConnectionClosed) as error:
            print(f"[{player_id}] connection lost ({error}); reconnecting in 2 s", flush=True)
        except Exception as error:
            print(f"[{player_id}] unexpected error ({type(error).__name__}: {error}); reconnecting in 2 s", flush=True)
        else:
            print(f"[{player_id}] server closed the connection; reconnecting in 2 s", flush=True)
        await asyncio.sleep(2)


if __name__ == "__main__":
    if len(sys.argv) > 3:
        raise SystemExit("Usage: python bot.py [PLAYER_ID] [WS_URL]")
    player = sys.argv[1] if len(sys.argv) >= 2 else "DataDestroyer"
    try:
        asyncio.run(main(player, sys.argv[2] if len(sys.argv) == 3 else "ws://localhost:8000/ws"))
    except KeyboardInterrupt:
        pass
