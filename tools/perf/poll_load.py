"""Adapted from SR01 reviewer poll_load.py; isolated staging only."""
import argparse
import json
import math
import os
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from urllib.parse import urlsplit
from uuid import uuid4


def require(condition, label):
    if not condition:
        raise RuntimeError(label)


def p95_ms(samples):
    require(bool(samples), "Missing latency samples")
    return sorted(samples)[math.ceil(0.95 * len(samples)) - 1]


def run_phase(n, window, operation):
    """Schedule starts evenly across [0, window); zero means immediate burst."""
    with ThreadPoolExecutor(max_workers=n) as pool:
        start = time.monotonic()
        def worker(i):
            planned = start + window * i / n
            remaining = planned - time.monotonic()
            if remaining > 0:
                time.sleep(remaining)
            actual = time.monotonic()
            result = operation(i)
            elapsed = (time.monotonic() - actual) * 1000
            return result, elapsed, (actual - start) * 1000, (actual - planned) * 1000
        rows = list(pool.map(worker, range(n)))
    return rows, time.monotonic() - start


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True, help="Backend API base, including /api if proxied")
    parser.add_argument("--participants", type=int, default=100, choices=range(1, 201))
    parser.add_argument("--mode", choices=("burst", "paced"), default="burst")
    parser.add_argument("--join-window", type=float, default=None, help="Paced join dispatch window in seconds (default 10)")
    parser.add_argument("--vote-window", type=float, default=None, help="Paced vote dispatch window in seconds (default 2)")
    parser.add_argument("--isolated-test-confirmed", action="store_true", required=True)
    args = parser.parse_args()
    if args.mode == "burst":
        require(args.join_window is None and args.vote_window is None, "Windows require paced mode")
        join_window = vote_window = 0
    else:
        join_window = 10 if args.join_window is None else args.join_window
        vote_window = 2 if args.vote_window is None else args.vote_window
        require(all(math.isfinite(w) and 0 < w <= 60 for w in (join_window, vote_window)), "Invalid dispatch window")
    base = args.base_url.rstrip("/")
    url = urlsplit(base)
    require(url.scheme == "https" or (url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1")), "Use HTTPS for remote targets")
    require(not url.username and not url.password and not url.query and not url.fragment, "Invalid API base")
    email = os.environ["QB_PERF_EMAIL"]
    password = os.environ["QB_PERF_PASSWORD"]

    def req(method, path, data=None, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        try:
            response = urlopen(Request(base + path, method=method, headers=headers,
                                       data=json.dumps(data).encode() if data is not None else None), timeout=30)
        except HTTPError as error:
            response = error
        with response:
            status = response.code
            raw = response.read()
        return status, json.loads(raw) if raw else {}

    try:
        code, login = req("POST", "/auth/login", {"email": email, "password": password})
    except Exception:
        print(json.dumps({"phase": "login", "status": "request_or_response_error", "load_started": False}))
        raise
    print(json.dumps({"phase": "login", "http_status": code,
                      "status": "ok" if code == 200 else "rate_limited" if code == 429 else "failed",
                      "load_started": False}))
    if code == 429:
        print("FAIL: login rate limit; no Poll load phases executed. Wait at least 60 seconds or the configured auth window, whichever is longer, before retrying.")
        raise SystemExit(1)
    require(code == 200, "Test account login failed")
    token = login["access_token"]
    code, poll = req("POST", "/polls", {"question": "PERF " + uuid4().hex, "options": ["A", "B", "C", "D"]}, token)
    require(code == 201, "Poll creation failed")
    code, session = req("POST", "/polls/" + poll["id"] + "/sessions", token=token)
    require(code == 201, "Session creation failed")
    sid = session["session_id"]
    prefix = "/poll-sessions/" + sid
    invite = "/poll-invites/" + session["invite"] + "/join"
    try:
        n = args.participants
        join_rows, join_seconds = run_phase(n, join_window, lambda _: req("POST", invite, {"join_key": secrets.token_urlsafe(32)}))
        joins = [row[0] for row in join_rows]
        codes = [code for code, _ in joins]
        join_p95 = p95_ms([row[1] for row in join_rows])
        print(json.dumps({"phase": "join", "mode": args.mode, "http_p95_ms": round(join_p95, 1),
                          "status_counts": {c: codes.count(c) for c in sorted(set(codes))},
                          "dispatch_window_s": join_window, "dispatch_span_ms": round(max(row[2] for row in join_rows) - min(row[2] for row in join_rows), 1),
                          "dispatch_lag_max_ms": round(max(row[3] for row in join_rows), 1)}))
        require(codes.count(200) == n, "Join failures")
        identities = [value["participant_token"] for _, value in joins]
        require(len(set(identities)) == n, "Duplicate identities")
        require(len({value["participant_id"] for _, value in joins}) == n, "Duplicate participant IDs")
        require(all(value["session_id"] == sid for _, value in joins), "Join session mismatch")
        def vote(i):
            return req("POST", prefix + "/votes", {"option_index": i % 4}, identities[i])
        vote_rows, vote_seconds = run_phase(n, vote_window, vote)
        votes = [row[0] for row in vote_rows]
        vote_codes = [code for code, _ in votes]
        vote_p95 = p95_ms([row[1] for row in vote_rows])
        print(json.dumps({"phase": "vote", "mode": args.mode, "http_p95_ms": round(vote_p95, 1),
                          "status_counts": {c: vote_codes.count(c) for c in sorted(set(vote_codes))},
                          "dispatch_window_s": vote_window, "dispatch_span_ms": round(max(row[2] for row in vote_rows) - min(row[2] for row in vote_rows), 1),
                          "dispatch_lag_max_ms": round(max(row[3] for row in vote_rows), 1)}))
        require(all(code in (200, 201) for code in vote_codes), "Vote failures")
        require(all(v["session_id"] == sid and v["option_index"] == i % 4 and v["accepted_at"] and v["vote_id"]
                    for i, (_, v) in enumerate(votes)), "Vote receipt mismatch")
        require(len({v["vote_id"] for _, v in votes}) == n, "Duplicate vote receipts")
        code, host = req("GET", prefix + "/results", token=token)
        require(code == 200, "Host results failed")
        code, display = req("GET", prefix + "/display-results", token=session["display_key"])
        require(code == 200, "Display results failed")
        expected = [sum(i % 4 == j for i in range(n)) for j in range(4)]
        for result in (host, display):
            require(result["total_votes"] == n and result["registered_participants"] == n, "Count mismatch")
            require([x["votes"] for x in result["options"]] == expected, "Distribution mismatch")
        require(req("POST", prefix + "/votes", {"option_index": 1}, identities[0])[0] == 409, "Changed vote not rejected")
        print(json.dumps({"mode": args.mode, "participants": n, "joins": n, "votes": n, "join_429": codes.count(429), "vote_429": vote_codes.count(429),
                          "join_seconds": round(join_seconds, 3), "vote_seconds": round(vote_seconds, 3),
                          "join_p95_ms": round(join_p95, 1), "vote_p95_ms": round(vote_p95, 1), "distribution": expected,
                          "host_display_match": True, "changed_vote_rejected": True}))
        require(join_p95 < 500 and vote_p95 < 500, "Phase p95 exceeds acceptance threshold")
        if args.mode == "paced":
            # Reject generator saturation rather than treating delayed starts as evidence.
            require(max(row[3] for row in join_rows + vote_rows) <= 100, "Paced dispatch lag exceeds 100 ms")
    finally:
        code, _ = req("POST", prefix + "/close", token=token)
        require(code in (200, 201), "Test session close failed")
    print("PASS: isolated Poll load scenario")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # No raw URL, token, request data or traceback in output.
        print("FAIL: Poll load test or configuration failed; inspect sanitized staging telemetry.")
        raise SystemExit(1)
