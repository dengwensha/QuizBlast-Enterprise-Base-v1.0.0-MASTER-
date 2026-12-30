"""Render-only launcher for the single frontend/backend container."""
import os
import pathlib
import signal
import subprocess
import sys
import time

SOURCE = pathlib.Path("/etc/nginx/quizblast.conf.template")
TARGET = pathlib.Path("/etc/nginx/conf.d/quizblast.conf")
SECURE_STARTUP_SECONDS = 60.0


def configure(timeout=None):
    port = os.environ.get("PORT", "10000")
    if not port.isascii() or not port.isdecimal() or not 1 <= int(port) <= 65535:
        raise ValueError("PORT must be a valid TCP port")
    source = SOURCE.read_text(encoding="utf-8")
    if source.count("listen 80;") != 1:
        raise RuntimeError("Unexpected Nginx listen configuration")
    if source.count("backend:8000") != 3:
        raise RuntimeError("Unexpected Nginx backend routing")
    config = source.replace("listen 80;", f"listen {int(port)};")
    config = config.replace("backend:8000", "127.0.0.1:8000")
    TARGET.write_text(config, encoding="utf-8")
    subprocess.run(["nginx", "-t"], check=True, timeout=timeout)


def wait_ready(children, port, *, proxy, deadline, stopping):
    """Both readiness phases use one monotonic deadline, not independent budgets."""
    command = [sys.executable, "-m", "app.services.readiness_http", "--port", str(port)]
    if proxy:
        command.append("--proxy")
    while not stopping():
        if any(child.poll() is not None for child in children):
            raise RuntimeError("Render child exited before secure readiness")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError("Render secure startup deadline exceeded")
        try:
            result = subprocess.run(command, timeout=min(remaining, 3.0),
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            result = None
        if stopping():
            return False
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError("Render secure startup deadline exceeded")
        if any(child.poll() is not None for child in children):
            raise RuntimeError("Render child exited before secure readiness")
        if result is not None and result.returncode == 0:
            return True
        time.sleep(min(0.25, remaining))
    return False


def main():
    if sys.argv[1:] == ["--check"]:
        configure()
        print("Render Nginx configuration PASS")
        return
    mode = os.getenv("QB_DATABASE_SECURITY_MODE", "legacy")
    if mode not in ("legacy", "versioned"):
        raise RuntimeError("Invalid database security mode")
    secure = mode == "versioned"
    started = time.monotonic()
    deadline = started + SECURE_STARTUP_SECONDS
    configure(timeout=5 if secure else None)
    if not os.getenv("DATABASE_URL") or not os.getenv("SECRET_KEY"):
        raise RuntimeError("DATABASE_URL and SECRET_KEY are required")

    children = []
    shutting_down = False

    def stop(_signal, _frame):
        nonlocal shutting_down
        shutting_down = True
        for child in children:
            if child.poll() is None:
                child.terminate()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    try:
        backend_command = [
            "uvicorn", "app.main:app", "--host", "127.0.0.1",
            "--port", "8000", "--workers", "1", "--no-access-log",
        ]
        if secure:
            backend_command.extend(["--lifespan", "on"])
        children.append(subprocess.Popen(backend_command))
        if secure:
            if not wait_ready(children, 8000, proxy=False, deadline=deadline,
                              stopping=lambda: shutting_down):
                return
            print("Render secure backend readiness PASS", flush=True)
        if shutting_down:
            return
        children.append(subprocess.Popen(["nginx", "-g", "daemon off;"]))
        if secure:
            if not wait_ready(children, int(os.environ.get("PORT", "10000")), proxy=True,
                              deadline=deadline, stopping=lambda: shutting_down):
                return
            print(f"Render secure proxy readiness PASS ({time.monotonic()-started:.3f}s)", flush=True)
        while not shutting_down and all(p.poll() is None for p in children):
            time.sleep(0.5)
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
        for child in children:
            try:
                child.wait(timeout=8)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
    if not shutting_down:
        raise RuntimeError("Render application process exited unexpectedly")


if __name__ == "__main__":
    main()
