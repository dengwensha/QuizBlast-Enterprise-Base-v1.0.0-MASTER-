"""Bounded Quiz load acceptance for an explicitly isolated staging deployment."""
import argparse
import asyncio
import json
import math
import os
import time
from contextlib import AsyncExitStack
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen
from uuid import uuid4
from pathlib import Path
from hashlib import sha256

from websockets.asyncio.client import connect


def require(ok, label):
    if not ok:
        raise RuntimeError(label)


def p95(values):
    return sorted(values)[math.ceil(len(values) * .95) - 1]


async def run(args):
    origin = urlsplit(args.origin)
    require(origin.scheme == "https" or (origin.scheme == "http" and origin.hostname in ("localhost", "127.0.0.1")), "Remote HTTPS required")
    require(origin.hostname and not origin.username and not origin.password and not origin.query and not origin.fragment and origin.path in ("", "/"), "Origin must not include path or credentials")
    base = urlunsplit((origin.scheme, origin.netloc, "", "", ""))
    wsbase = urlunsplit(("wss" if origin.scheme == "https" else "ws", origin.netloc, "", "", ""))
    http_ms = []
    delivery_ms = []
    messages = 0
    reconnect_ms = []
    player_tokens = {}
    pdf_metrics = None
    pdf_data = None
    if args.pdf:
        with Path(args.pdf).open('rb') as file:
            pdf_data = file.read(10 * 1024 * 1024 + 1)
        require(pdf_data.startswith(b'%PDF-') and len(pdf_data) <= 10 * 1024 * 1024, 'Invalid PDF fixture')
        require(args.pdf_pages is not None, 'Expected page count required')

    def request(method, path, data=None, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        body = json.dumps(data or {}).encode() if method == "POST" else None
        start = time.monotonic()
        with urlopen(Request(base + args.api_prefix + path, data=body, headers=headers, method=method), timeout=30) as response:
            result = json.load(response)
        http_ms.append((time.monotonic() - start) * 1000)
        return result

    async def api(method, path, data=None, token=None):
        return await asyncio.to_thread(request, method, path, data, token)

    async def until(socket, predicate, timeout=40):
        nonlocal messages
        async with asyncio.timeout(timeout):
            while True:
                event = json.loads(await socket.recv())
                messages += 1
                require(event.get("type") != "join_error", "Join rejected")
                if predicate(event):
                    return event

    token = (await api("POST", "/auth/login", {"email": os.environ["QB_PERF_EMAIL"], "password": os.environ["QB_PERF_PASSWORD"]}))["access_token"]
    event_id = None
    if pdf_data is not None:
        event = await api("POST", "/events", {"title": "PERF PDF " + uuid4().hex}, token)
        event_id = event["id"]

    def upload_pdf():
        boundary = uuid4().hex
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"perf.pdf\"\r\nContent-Type: application/pdf\r\n\r\n".encode() + pdf_data + f"\r\n--{boundary}--\r\n".encode())
        start = time.monotonic()
        with urlopen(Request(base + args.api_prefix + f"/events/{event_id}/decks", data=body, headers={"Authorization": "Bearer " + token, "Content-Type": "multipart/form-data; boundary=" + boundary}, method="POST"), timeout=90) as response:
            require(response.status == 201, "PDF upload status mismatch")
            deck = json.load(response)
        elapsed = time.monotonic() - start
        require(deck["page_count"] == args.pdf_pages, "PDF page count mismatch")
        return deck, elapsed

    quiz = await api("POST", "/quizzes", {"title": "PERF " + uuid4().hex}, token)
    qid = quiz["id"]
    for i in range(args.questions):
        result = await api("POST", f"/quizzes/{qid}/questions", {"question": f"PERF question {i+1}", "options": ["A", "B", "C", "D"], "correct": 0, "time": args.seconds}, token)
        require(result["status"] == "question_added", "Question creation failed")
    room = await api("POST", f"/create-room/{qid}", token=token)
    pin = room["room_pin"]
    instance = (await api("GET", f"/room-instance/{pin}"))["instance_id"]
    names = [f"PERF-{i:03d}" for i in range(args.players)]
    expected = set(names + ["HOST", "DISPLAY"])
    started = False
    completed = False
    counted = 0
    try:
        async with AsyncExitStack() as stack:
            async def open_socket(name, protocols=None):
                return await stack.enter_async_context(connect(f"{wsbase}/ws/{pin}/{name}?instance={instance}", subprotocols=protocols, open_timeout=30, max_queue=128))
            host = await open_socket("HOST", ["quizblast-host", token])
            display = await open_socket("DISPLAY")
            # Drain all connections continuously during lobby fan-out.
            async def join(name):
                socket = await open_socket(name)
                identity = await until(socket, lambda e: e.get("type") == "player_session", 60)
                player_tokens[name] = identity["token"]
                await until(socket, lambda e: e.get("type") == "players" and set(e["players"]) == expected, 60)
                return socket
            join_start = time.monotonic()
            joined = await asyncio.gather(
                until(host, lambda e: e.get("type") == "players" and set(e["players"]) == expected, 60),
                until(display, lambda e: e.get("type") == "players" and set(e["players"]) == expected, 60),
                *(join(name) for name in names))
            players = joined[2:]
            require(time.monotonic() - join_start < 60, "Join exceeded 60 seconds")
            sockets = [host, display] + players

            question_seen = asyncio.Event()

            async def question(socket, idx, player_index):
                player = player_index >= 0
                event = await until(socket, lambda e: e.get("type") == "question" and e.get("index") == idx)
                # Estimate cross-machine latency from server wall clock; clock sync is a prerequisite.
                lag = (time.time() - event["server_time_epoch"]) * 1000
                delivery_ms.append(lag)
                require(event["question_duration"] == args.seconds, "Duration mismatch")
                if idx == 0 and player_index == -2:
                    question_seen.set()
                if player:
                    await asyncio.sleep(0.3)
                    if player_index < args.reconnect_players:
                        name = names[player_index]
                        await socket.close()
                        await asyncio.sleep(0.2)
                        begin = time.monotonic()
                        socket = await open_socket(name, ["quizblast-player", player_tokens[name]])
                        sockets[player_index + 2] = socket
                        snapshot = await until(socket, lambda e: e.get("type") == "question" and e.get("is_snapshot") is True, args.seconds)
                        require(snapshot["index"] == idx and snapshot["question_duration"] == args.seconds, "Reconnect snapshot mismatch")
                        require(snapshot.get("answered") is False and snapshot["time"] > 0 and snapshot["time"] <= args.seconds, "Reconnect state mismatch")
                        reconnect_ms.append((time.monotonic() - begin) * 1000)
                    await socket.send(json.dumps({"type": "answer", "answer": 0}))
                result = await until(socket, lambda e: e.get("type") == "question_result", args.seconds + 30)
                require(result["stats"] == [args.players, 0, 0, 0], "Answer count mismatch")

            for idx in range(args.questions):
                tasks = [asyncio.create_task(question(sock, idx, i - 2)) for i, sock in enumerate(sockets)]
                pdf_task = None
                try:
                    if idx == 0:
                        result = await api("POST", f"/start-game/{pin}", token=token)
                        require(result["status"] == "started", "Start failed")
                        started = True
                    else:
                        result = await api("POST", f"/next-question/{pin}", token=token)
                        require(result["status"] == "ok", "Advance failed")
                    if idx == 0 and pdf_data is not None:
                        await asyncio.wait_for(question_seen.wait(), timeout=30)
                        require(not all(task.done() for task in tasks), "No active quiz during PDF dispatch")
                        pdf_task = asyncio.create_task(asyncio.to_thread(upload_pdf))
                    await asyncio.gather(*tasks)
                    counted += args.players
                    if pdf_task is not None:
                        deck, upload_seconds = await pdf_task
                        pdf_metrics = {"bytes": len(pdf_data), "sha256": sha256(pdf_data).hexdigest(), "pages": deck["page_count"], "upload_seconds": round(upload_seconds, 3)}
                        # Verify each rendered page separately after the active question.
                        for page in range(args.pdf_pages):
                            def preview(page=page):
                                req = Request(base + args.api_prefix + f"/events/{event_id}/decks/{deck['id']}/{page}", headers={"Authorization": "Bearer " + token})
                                with urlopen(req, timeout=30) as response:
                                    require(response.status == 200 and response.read(8) == b"\x89PNG\r\n\x1a\n", "Invalid rendered page")
                            await asyncio.to_thread(preview)
                        pdf_metrics["preview_pages_verified"] = args.pdf_pages
                finally:
                    if pdf_task is not None:
                        await asyncio.gather(pdf_task, return_exceptions=True)
                    for task in tasks:
                        if not task.done():
                            task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
                result = await api("POST", f"/reveal-leaderboard/{pin}", token=token)
                require(result["status"] == "leaderboard", "Reveal failed")
                await asyncio.gather(*(until(sock, lambda e: e.get("type") == "game_stage" and e.get("phase") == "leaderboard") for sock in sockets))
            result = await api("POST", f"/next-question/{pin}", token=token)
            require(result["status"] == "game_over", "Final transition failed")
            await asyncio.gather(*(until(sock, lambda e: e.get("type") == "game_over") for sock in sockets))
            completed = True
    finally:
        if started and not completed:
            try:
                await api("POST", f"/end-game/{pin}", token=token)
            except Exception:
                print("Cleanup incomplete: inspect isolated staging room.")
    require(counted == args.players * args.questions, "Total count mismatch")
    require(len(reconnect_ms) == args.reconnect_players * args.questions, "Reconnect count mismatch")
    require(min(delivery_ms) >= -100, "Clock skew invalidates latency sample")
    print(json.dumps({"players": args.players, "questions": args.questions, "answers_counted": counted, "question_delivery_p95_ms_estimate": round(p95(delivery_ms), 1), "http_p95_ms": round(p95(http_ms), 1), "received_messages": messages, "unexpected_disconnects": 0, "planned_reconnects": len(reconnect_ms), "reconnect_p95_ms": round(p95(reconnect_ms), 1) if reconnect_ms else None}))
    require(p95(delivery_ms) < 1000 and p95(http_ms) < 500, "Latency threshold failed")
    if pdf_data is not None:
        require(pdf_metrics is not None, "PDF metrics missing")
        print(json.dumps({"pdf": pdf_metrics}))
    print("PASS: bounded isolated Quiz scenario (server metrics separately required)")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--origin", required=True)
    p.add_argument("--api-prefix", choices=["/api", ""], default="/api")
    p.add_argument("--players", type=int, choices=range(1, 201), default=100)
    p.add_argument("--reconnect-players", type=int, choices=range(0, 21), default=0)
    p.add_argument("--pdf", help="Explicit non-sensitive PDF fixture path")
    p.add_argument("--pdf-pages", type=int, choices=range(1, 31))
    p.add_argument("--questions", type=int, choices=range(1, 11), default=10)
    p.add_argument("--seconds", type=int, choices=[10, 15, 30], default=10)
    p.add_argument("--isolated-test-confirmed", action="store_true", required=True)
    p.add_argument("--clocks-synchronized", action="store_true", required=True)
    args = p.parse_args()
    if args.reconnect_players > args.players:
        p.error('Reconnect count cannot exceed player count')
    try:
        asyncio.run(run(args))
    except Exception:
        print("FAIL: Quiz load scenario; inspect sanitized staging telemetry.")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
