"""Native ASGI WebSocket handler streaming live flamegraphs & alerts every 2 seconds."""
from __future__ import annotations

import asyncio
import json
import time
from urllib.parse import parse_qs

from asgiref.sync import sync_to_async
from django.conf import settings

from .sampler import attach_and_sample, generate_demo_folded_stacks
from .stack_parser import analyze_folded_stacks, build_flamegraph_tree


async def websocket_application(scope, receive, send) -> None:
    path = scope.get("path", "")
    if not path.startswith("/ws/live"):
        await send({"type": "websocket.close", "code": 4004})
        return

    await send({"type": "websocket.accept"})

    qs = parse_qs((scope.get("query_string") or b"").decode("utf-8", errors="ignore"))
    pid_raw = (qs.get("pid") or [""])[0]
    mode = (qs.get("mode") or ["auto"])[0]  # auto | demo | attach
    rate = (qs.get("rate") or ["1khz"])[0]
    interval_s = max(1.5, float(settings.TACHYON_LIVE_INTERVAL_S))
    pid = int(pid_raw) if pid_raw.isdigit() else None
    tick = 0

    stop_event = asyncio.Event()

    async def listener():
        nonlocal pid, mode, rate
        while not stop_event.is_set():
            event = await receive()
            if event["type"] == "websocket.disconnect":
                stop_event.set()
                break
            if event["type"] == "websocket.receive" and event.get("text"):
                try:
                    msg = json.loads(event["text"])
                    if msg.get("action") == "configure":
                        new_pid = msg.get("pid")
                        pid = int(new_pid) if str(new_pid).isdigit() else None
                        mode = msg.get("mode", mode)
                        rate = msg.get("rate", rate)
                    elif msg.get("action") == "stop":
                        stop_event.set()
                        break
                except Exception:
                    pass

    listen_task = asyncio.create_task(listener())
    try:
        while not stop_event.is_set():
            tick += 1
            payload = await sync_to_async(_collect_live_frame)(pid, mode, rate, tick)
            await send({"type": "websocket.send", "text": json.dumps(payload)})
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=interval_s)
            except asyncio.TimeoutError:
                pass
    except Exception:
        pass
    finally:
        stop_event.set()
        listen_task.cancel()


def _collect_live_frame(pid: int | None, mode: str, rate: str, tick: int) -> dict:
    ts = time.strftime("%H:%M:%S")
    if pid and mode in ("auto", "attach"):
        res = attach_and_sample(
            pid,
            duration_s=1.2,
            sampling_rate=rate,
            all_threads=True,
            async_aware=True,
        )
        if res.ok and res.folded_stacks.strip():
            return {
                "type": "live_frame",
                "tick": tick,
                "timestamp": ts,
                "source": "tachyon",
                "pid": pid,
                "summary": res.summary,
                "tree": build_flamegraph_tree(res.folded_stacks, root_name=f"live PID {pid}"),
            }
        # Fallback to demo frame if attach failed in non-admin or idle process
        note = res.error
    else:
        note = ""

    folded = generate_demo_folded_stacks(variant="current" if tick % 3 != 0 else "baseline", seed=tick)
    summary = analyze_folded_stacks(folded, threshold_ms=settings.TACHYON_DEFAULT_BLOCKER_MS)
    return {
        "type": "live_frame",
        "tick": tick,
        "timestamp": ts,
        "source": "synthetic",
        "pid": pid,
        "note": note,
        "summary": summary,
        "tree": build_flamegraph_tree(folded, root_name=f"live stream #{tick}"),
    }
