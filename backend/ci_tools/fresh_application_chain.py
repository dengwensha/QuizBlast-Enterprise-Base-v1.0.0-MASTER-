"""Hosted same-invocation full fresh application smoke; no operator entrypoint."""
import http.client
import json
from pathlib import Path
import re
import secrets
import socket
import time

from app.services.readiness_http import check_ready
from ci_tools.fresh_admin_bootstrap import _cid, _run, require
from ci_tools.fresh_baseline_install import _tool_image
from local_tools.docker_evidence import hosted_guard, decode_json

SERVICES = ("backend", "frontend", "redis", "pptx")


def command(args, env=None, *, timeout=35):
    result = _run(tuple(args), env, timeout=timeout)
    require(result.returncode == 0, "FRESH_APP_COMMAND")
    return result.stdout.strip()


def image_id(ref):
    value = command(("image", "inspect", "--format", "{{.Id}}", ref))
    require(re.fullmatch("sha256:[0-9a-f]{64}", value) is not None, "FRESH_APP_IMAGE")
    return value


def built_image(service):
    if service == "backend":
        return _tool_image()
    if service == "redis":
        return image_id("redis:7")
    require(service in ("frontend", "pptx"), "FRESH_APP_SERVICE")
    existing = command(("compose", "images", "-q", service)).split()
    candidates = set(existing)
    require(len(candidates) <= 1, "FRESH_APP_IMAGE_AMBIGUOUS")
    if not candidates:
        candidates = {v for v in command(("compose", "config", "--images")).split()
                      if re.fullmatch("[a-z0-9][a-z0-9_.-]{0,246}-" + service, v)}
    require(len(candidates) == 1, "FRESH_APP_IMAGE_MISSING")
    return image_id(next(iter(candidates)))


def request(port, method, path, *, data=None, token=None, status=200):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
    try:
        headers = {"Accept": "application/json"}
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        if data is not None:
            headers["Content-Type"] = "application/json"
        conn.request(method, "/api" + path, body=None if data is None else json.dumps(data), headers=headers)
        response = conn.getresponse()
        require(response.status == status, "FRESH_APP_HTTP_STATUS")
        body = response.read(100001)
        require(len(body) <= 100000, "FRESH_APP_HTTP_BODY")
        return json.loads(body)
    finally:
        conn.close()


def poll_lifecycle(port, poll_id, owner_token):
    session = request(port, "POST", f"/polls/{poll_id}/sessions", token=owner_token, status=201)
    require(session["status"] == "open", "FRESH_LIVE_POLL_OPEN")
    path = "/poll-sessions/" + session["session_id"]
    invitation = "/poll-invites/" + session["invite"]
    require(request(port, "GET", invitation)["status"] == "open", "FRESH_LIVE_POLL_INVITE")
    key = {"join_key": secrets.token_urlsafe(32)}
    joined = request(port, "POST", invitation + "/join", data=key)
    require(request(port, "POST", invitation + "/join", data=key) == joined,
            "FRESH_LIVE_POLL_REJOIN")
    participant = joined["participant_token"]
    vote = request(port, "POST", path + "/votes", data={"option_index": 0}, token=participant)
    require(request(port, "POST", path + "/votes", data={"option_index": 0}, token=participant) == vote,
            "FRESH_LIVE_POLL_RETRY")
    require(request(port, "POST", path + "/votes", data={"option_index": 1},
                    token=participant, status=409)["detail"] == "poll_vote_already_cast",
            "FRESH_LIVE_POLL_DUPLICATE")
    late = request(port, "POST", invitation + "/join", data={"join_key": secrets.token_urlsafe(32)})
    require(joined["participant_id"] != late["participant_id"], "FRESH_LIVE_POLL_IDENTITIES")
    require(request(port, "POST", path + "/close", token=owner_token)["status"] == "closed",
            "FRESH_LIVE_POLL_CLOSE")
    require(request(port, "POST", path + "/votes", data={"option_index": 1},
                    token=late["participant_token"], status=409)["detail"] == "poll_session_closed",
            "FRESH_LIVE_POLL_CLOSED_VOTE")
    results = request(port, "GET", path + "/results", token=owner_token)
    display = request(port, "GET", path + "/display-results", token=session["display_key"])
    require(results == display and results["status"] == "closed" and results["total_votes"] == 1
            and results["registered_participants"] == 2
            and [o["votes"] for o in results["options"]] == [1, 0],
            "FRESH_LIVE_POLL_RESULTS")
    require(request(port, "GET", path + "/display-results", token=participant, status=404)
            ["detail"] == "poll_display_not_found", "FRESH_LIVE_POLL_SCOPE")
    history = request(port, "GET", f"/polls/{poll_id}/sessions?limit=1", token=owner_token)
    require(history["has_more"] is False and len(history["items"]) == 1
            and set(history["items"][0]) == {"session_id", "status", "definition_revision", "created_at"}
            and history["items"][0]["session_id"] == session["session_id"]
            and history["items"][0]["status"] == "closed", "FRESH_POLL_HISTORY")
    require(request(port, "GET", f"/polls/{poll_id}/sessions", token=participant, status=401)
            ["detail"] == "invalid_authentication_credentials", "FRESH_POLL_HISTORY_SCOPE")
    print("PASS QB-POLL-01-A01-S01: versioned runtime closed history and participant denial")
    print("PASS A06-S06: restricted runtime active poll; retry, conflict, close and scoped results")


def event_lifecycle(port, event, token):
    path = "/events/" + str(event["id"])
    agenda = request(port, "PUT", path + "/agenda", token=token,
                     data={"revision": event["revision"], "retention": "keep",
                           "steps": [{"kind": "break", "title": "Synthetic break", "break_seconds": 60}]})
    require(agenda["revision"] == event["revision"] + 1 and len(agenda["steps"]) == 1,
            "FRESH_LIVE_EVENT_AGENDA")
    started = request(port, "POST", path + "/live", token=token)
    live = started["live"]
    require(live["cursor"] == 0 and live["view"] == "agenda", "FRESH_LIVE_EVENT_START")
    opened = request(port, "PUT", path + "/live", token=token,
                     data={"revision": live["revision"], "action": "open"})["live"]
    require(opened["view"] == "step" and opened["break_clock"]["duration_seconds"] == 60
            and 0 < opened["break_clock"]["remaining_seconds"] <= 60, "FRESH_LIVE_EVENT_BREAK")
    display = request(port, "GET", "/events/display/program/state", token=started["display_key"])
    require(display["revision"] == opened["revision"] and display["view"] == "step",
            "FRESH_LIVE_EVENT_DISPLAY")
    require(request(port, "PUT", path + "/live", token=token,
                    data={"revision": live["revision"], "action": "complete"}, status=409)
            ["detail"] == "event_revision_conflict", "FRESH_LIVE_EVENT_STALE")
    completed = request(port, "PUT", path + "/live", token=token,
                        data={"revision": opened["revision"], "action": "complete"})["live"]
    report = request(port, "GET", path + "/program-report", token=token)
    require(completed["cursor"] == 1 and report["status"] == "completed"
            and report["completed_steps"] == report["total_steps"] == 1
            and report["completed_at"] is not None and report["steps"][0]["status"] == "completed",
            "FRESH_LIVE_EVENT_REPORT")
    print("PASS A06-S06: restricted runtime event agenda, timed break, display, stale revision and report")


def smoke(port):
    password = secrets.token_hex(16)
    email = "fresh-app-fixture@example.test"
    credentials = {"email": email, "password": password}
    registered = request(port, "POST", "/auth/register", data=credentials)
    require(registered.get("status") == "registered" and registered.get("email") == email,
            "FRESH_APP_REGISTRATION")
    login = request(port, "POST", "/auth/login", data=credentials)
    token = login.get("access_token")
    require(type(token) is str and bool(token), "FRESH_APP_LOGIN")
    quiz = request(port, "POST", "/quizzes", data={"title": "Fresh V2 fixture"}, token=token)
    require(type(quiz.get("id")) is int, "FRESH_APP_QUIZ")
    added = request(port, "POST", f"/quizzes/{quiz['id']}/questions", token=token,
                    data={"question": "Synthetic?", "options": ["A", "B", "C", "D"],
                          "correct": 0, "time": 15})
    require(added.get("status") == "question_added", "FRESH_APP_LOCKED_QUIZ_WRITE")
    quizzes = request(port, "GET", "/quizzes", token=token)
    require(any(q["id"] == quiz["id"] and len(q["questions"]) == 1 for q in quizzes), "FRESH_APP_QUIZ_READ")
    poll = request(port, "POST", "/polls", data={"question": "Synthetic poll?", "options": ["Yes", "No"]},
                   token=token, status=201)
    require(request(port, "GET", "/polls/" + str(poll["id"]), token=token)["question"] ==
            "Synthetic poll?", "FRESH_APP_POLL")
    event = request(port, "POST", "/events", data={"title": "Synthetic event"}, token=token, status=201)
    updated = request(port, "PATCH", "/events/" + str(event["id"]),
                      data={"title": "Updated synthetic event", "revision": event["revision"]}, token=token)
    require(updated["title"] == "Updated synthetic event" and updated["revision"] == event["revision"] + 1,
            "FRESH_APP_EVENT")
    return poll["id"], updated, token


def no_published(c):
    return (c["HostConfig.PortBindings"] in (None, {}) and not c["HostConfig.PublishAllPorts"]
            and all(v is None for v in (c["NetworkSettings.Ports"] or {}).values())
            and c["HostConfig.Privileged"] is False and c["HostConfig.VolumesFrom"] in (None, []))


def run_application(adapter, intent, allocation, pg_id, network_id, network_name, source, runtime_password):
    from ci_tools.fresh_network_handoff import snapshot, network_check, container
    hosted_guard()
    i = allocation.intent
    require(re.fullmatch("[0-9a-f]{64}", runtime_password) is not None, "FRESH_APP_RUNTIME_SECRET")
    observed = snapshot(adapter, intent, allocation, [pg_id])
    network_check(observed, i, network_id, network_name, [pg_id])
    project = i.project + "-app"
    require(not any((c.get("Config.Labels") or {}).get("com.docker.compose.project") == project
                    for c in observed["container"]), "FRESH_APP_PROJECT_EXISTS")
    root = Path(source).parent
    base, overlay = root / "docker-compose.secure-ci.yml", root / "docker-compose.fresh-ci.yml"
    require(base.is_file() and overlay.is_file(), "FRESH_APP_COMPOSE_SOURCE")
    images = {service: built_image(service) for service in SERVICES}
    env = {}
    for service, ident in images.items():
        tag = project + "-" + service + ":ci"
        command(("image", "tag", ident, tag))
        require(image_id(tag) == ident, "FRESH_APP_IMAGE_CHANGED")
        env["QB_CI_FRESH_" + service.upper() + "_IMAGE"] = tag
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env.update({
        "QB_CI_COMPOSE_NETWORK": network_name,
        "QB_CI_COMPOSE_RUNTIME_URL": "postgresql://qb_local_runtime:" + runtime_password +
                                     "@qb-local-db:5432/quizblast_local",
        "QB_CI_COMPOSE_SECRET": secrets.token_hex(32),
        "QB_CI_COMPOSE_HTTP_PORT": str(port),
    })
    prefix = ("compose", "--project-name", project, "--project-directory", str(root),
              "-f", str(base), "-f", str(overlay))

    def compose(*args, timeout=35):
        return command((*prefix, *args), env, timeout=timeout)

    config = decode_json(compose("config", "--format", "json"))
    services = config["services"]
    require(set(services) == set(SERVICES) and set(config.get("volumes", {})) == {"pptx_ipc"},
            "FRESH_APP_CONFIG")
    b, f, r, p = (services[k] for k in SERVICES)
    require(set(b["networks"]) == {"app", "verified_db"} and set(f["networks"]) == {"app"}
            and set(r["networks"]) == {"app"} and p["network_mode"] == "none"
            and not any(services[k].get("ports") for k in ("backend", "redis", "pptx"))
            and f["depends_on"]["backend"]["condition"] == "service_healthy"
            and config["networks"]["verified_db"]["external"] is True
            and config["networks"]["verified_db"]["name"] == network_name
            and set(b["environment"]) == {"DATABASE_URL", "SECRET_KEY", "QB_DATABASE_SECURITY_MODE",
                                           "QB_PUBLISH_INITIAL_CONTENT", "QB_POLL_ENABLED"}
            and b["environment"]["DATABASE_URL"] == env["QB_CI_COMPOSE_RUNTIME_URL"]
            and b["environment"]["QB_DATABASE_SECURITY_MODE"] == "versioned"
            and b["environment"]["QB_POLL_ENABLED"] == "1"
            and not any(services[k].get("environment") for k in ("frontend", "redis", "pptx")),
            "FRESH_APP_CONFIG_SECURITY")
    require(all(services[k]["image"] == env["QB_CI_FRESH_" + k.upper() + "_IMAGE"]
                for k in SERVICES), "FRESH_APP_CONFIG_IMAGE")
    started = time.monotonic()
    compose("up", "-d", "--no-build", "--pull", "never", "--wait", "--wait-timeout", "60", timeout=70)
    while not check_ready(port, proxy=True):
        require(time.monotonic() - started < 60, "FRESH_APP_READINESS_DEADLINE")
        time.sleep(0.25)
    elapsed = time.monotonic() - started
    require(elapsed <= 60, "FRESH_APP_READINESS_DEADLINE")
    ids = {k: _cid(compose("ps", "-q", k)) for k in SERVICES}
    require(len(set(ids.values())) == len(SERVICES), "FRESH_APP_CONTAINER_IDS")
    observed = snapshot(adapter, intent, allocation, [pg_id])
    app_network = project + "_app"

    def check_networks(obs, *, active):
        rows = [n for n in obs["network"] if n["Name"] == app_network]
        require(len(rows) == 1, "FRESH_APP_NETWORK_INVENTORY")
        n = rows[0]
        labels = n["Labels"] or {}
        require(n["Driver"] == "bridge" and n["Scope"] == "local" and n["Internal"] is False
                and labels.get("com.docker.compose.project") == project
                and labels.get("com.docker.compose.network") == "app"
                and set((n["Containers"] or {}).keys()) ==
                    ({ids[k] for k in ("backend", "frontend", "redis")} if active else set()),
                "FRESH_APP_NETWORK")
        reduced = dict(obs, network=[row for row in obs["network"] if row["Id"] != n["Id"]])
        network_check(reduced, i, network_id, network_name, [pg_id, ids["backend"]] if active else [pg_id])

    check_networks(observed, active=True)
    for service, cid in ids.items():
        c = container(observed, cid)
        require(c["Image"] == images[service] and c["State"]["Running"] is True and c["RestartCount"] == 0
                and (c["Config.Labels"] or {}).get("com.docker.compose.project") == project
                and (c["Config.Labels"] or {}).get("com.docker.compose.service") == service,
                "FRESH_APP_CONTAINER")
        names = set((c["NetworkSettings.Networks"] or {}).keys())
        mounts = {m["Destination"]: m for m in c["Mounts"]}
        require(len(mounts) == len(c["Mounts"]), "FRESH_APP_MOUNT_DUPLICATE")
        if service == "backend":
            require(set(mounts) == {"/ipc"} and mounts["/ipc"]["Type"] == "volume"
                    and mounts["/ipc"]["Name"] == project + "_pptx_ipc"
                    and mounts["/ipc"]["RW"] is False, "FRESH_APP_BACKEND_MOUNTS")
            require(names == {app_network, network_name} and no_published(c), "FRESH_APP_BACKEND_NETWORK")
        elif service == "pptx":
            require({"/ipc", "/usr/local/share/fonts/qb-aptos"} <= set(mounts)
                    and set(mounts) <= {"/ipc", "/usr/local/share/fonts/qb-aptos", "/tmp"}
                    and mounts["/ipc"]["Type"] == "volume"
                    and mounts["/ipc"]["Name"] == project + "_pptx_ipc"
                    and mounts["/ipc"]["RW"] is True
                    and mounts["/usr/local/share/fonts/qb-aptos"]["Type"] == "bind"
                    and mounts["/usr/local/share/fonts/qb-aptos"]["Source"] == str(root / "deploy/local-fonts")
                    and mounts["/usr/local/share/fonts/qb-aptos"]["RW"] is False
                    and ("/tmp" not in mounts or mounts["/tmp"]["Type"] == "tmpfs"), "FRESH_APP_PPTX_MOUNTS")
            require(c["HostConfig.NetworkMode"] == "none" and names <= {"none"} and no_published(c),
                    "FRESH_APP_PPTX_NETWORK")
        elif service == "redis":
            require(names == {app_network} and no_published(c), "FRESH_APP_REDIS_NETWORK")
        else:
            ports = c["HostConfig.PortBindings"]
            require(names == {app_network} and set(ports) == {"80/tcp"}
                    and ports["80/tcp"] == [{"HostIp": "127.0.0.1", "HostPort": str(port)}],
                    "FRESH_APP_FRONTEND_NETWORK")
    require(command(("container", "exec", ids["backend"], "python", "-m",
                     "app.services.readiness_http", "--port", "8000")) == "", "FRESH_APP_DIRECT")
    require(command(("container", "exec", ids["redis"], "redis-cli", "PING")) == "PONG", "FRESH_APP_REDIS")
    # PPTX transport is checked without requiring an extra document library.
    for _ in range(20):
        result = _run(("container", "exec", ids["backend"], "python", "-c",
                       "import os,stat; assert stat.S_ISSOCK(os.stat('/ipc/pptx.sock').st_mode)"))
        if result.returncode == 0:
            break
        time.sleep(0.5)
    else:
        raise RuntimeError("FRESH_APP_PPTX_SOCKET")
    poll_id, event, owner_token = smoke(port)
    require(check_ready(port, proxy=True), "FRESH_APP_POST_SMOKE_READINESS")
    print(f"PASS A06-S05: actual fresh Compose direct/proxy readiness {elapsed:.3f}s, zero restarts; Redis/PPTX socket; registration, quiz, poll, event smoke")
    poll_lifecycle(port, poll_id, owner_token)
    event_lifecycle(port, event, owner_token)
    # Reuse the shipped, independently exercised direct host/player/display
    # regression (no new implementation or alternate database connection).
    require(command(("container", "exec", ids["backend"], "python", "-m",
                     "app.tests.test_game_flow_manual"), timeout=120) ==
            "Host/player/display game flow passed.", "FRESH_LIVE_QUIZ_FLOW")
    require(check_ready(port, proxy=True), "FRESH_LIVE_READINESS")
    after = snapshot(adapter, intent, allocation, [pg_id])
    check_networks(after, active=True)
    require(all(container(after, cid)["State"]["Running"] is True and
                container(after, cid)["RestartCount"] == 0 for cid in ids.values()),
            "FRESH_LIVE_SERVICE_STABILITY")
    print("PASS A06-S06: restricted runtime Host/Player/Display game flow and reports; zero service restarts")
    # Stop only the exact inspected service IDs; leave quarantined CI resources
    # on any failure, and never remove database volumes or the DB container.
    for service in ("frontend", "backend", "redis", "pptx"):
        command(("container", "stop", "--time", "10", ids[service]), timeout=20)
    final = snapshot(adapter, intent, allocation, [pg_id])
    check_networks(final, active=False)
    require(all(container(final, cid)["State"]["Running"] is False for cid in ids.values()),
            "FRESH_APP_STOPPED")
    require(not check_ready(port, proxy=True), "FRESH_APP_STOPPED_PROXY")
