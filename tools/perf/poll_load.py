"""Adapted from SR01 reviewer poll_load.py; isolated staging only."""
import argparse
import json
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True, help="Backend API base, including /api if proxied")
    parser.add_argument("--participants", type=int, default=100, choices=range(1, 201))
    parser.add_argument("--isolated-test-confirmed", action="store_true", required=True)
    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    url = urlsplit(base)
    require(url.scheme == "https" or (url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1")), "Use HTTPS for remote targets")
    require(not url.username and not url.password and not url.query and not url.fragment, "Invalid API base")
    email = os.environ["QB_PERF_EMAIL"]
    password = os.environ["QB_PERF_PASSWORD"]
    latencies = []

    def req(method, path, data=None, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        start = time.monotonic()
        try:
            response = urlopen(Request(base + path, method=method, headers=headers,
                                       data=json.dumps(data).encode() if data is not None else None), timeout=30)
        except HTTPError as error:
            response = error
        with response:
            status = response.code
            raw = response.read()
        latencies.append((time.monotonic() - start) * 1000)
        return status, json.loads(raw) if raw else {}

    code, login = req("POST", "/auth/login", {"email": email, "password": password})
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
        start = time.monotonic()
        with ThreadPoolExecutor(max_workers=n) as pool:
            joins = list(pool.map(lambda _: req("POST", invite, {"join_key": secrets.token_urlsafe(32)}), range(n)))
        join_seconds = time.monotonic() - start
        codes = [code for code, _ in joins]
        require(codes.count(200) == n, "Join failures: " + str({c: codes.count(c) for c in set(codes)}))
        identities = [value["participant_token"] for _, value in joins]
        require(len(set(identities)) == n, "Duplicate identities")
        def vote(i):
            return req("POST", prefix + "/votes", {"option_index": i % 4}, identities[i])[0]
        start = time.monotonic()
        with ThreadPoolExecutor(max_workers=n) as pool:
            votes = list(pool.map(vote, range(n)))
        vote_seconds = time.monotonic() - start
        require(all(code in (200, 201) for code in votes), "Vote failures")
        code, host = req("GET", prefix + "/results", token=token)
        require(code == 200, "Host results failed")
        code, display = req("GET", prefix + "/display-results", token=session["display_key"])
        require(code == 200, "Display results failed")
        expected = [sum(i % 4 == j for i in range(n)) for j in range(4)]
        for result in (host, display):
            require(result["total_votes"] == n and result["registered_participants"] == n, "Count mismatch")
            require([x["votes"] for x in result["options"]] == expected, "Distribution mismatch")
        require(req("POST", prefix + "/votes", {"option_index": 1}, identities[0])[0] == 409, "Changed vote not rejected")
        p95 = sorted(latencies)[max(0, (95 * len(latencies) + 99) // 100 - 1)]
        print(json.dumps({"participants": n, "joins": n, "votes": n, "join_429": 0,
                          "join_seconds": round(join_seconds, 3), "vote_seconds": round(vote_seconds, 3),
                          "http_p95_ms": round(p95, 1), "distribution": expected,
                          "host_display_match": True, "changed_vote_rejected": True}))
        require(p95 < 500, "HTTP p95 exceeds acceptance threshold")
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
