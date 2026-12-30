"""A05-S02: actual ASGI startup/admission on the marked hosted V2 fixture."""
import asyncio
import json
import os
import secrets
import sys
from unittest.mock import patch

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from migration_integration.test_product_runtime_acl import configuration, require


async def request(app, path):
    messages = []
    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}
    async def send(message):
        messages.append(message)
    await app({"type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
               "http_version": "1.1", "method": "GET", "scheme": "http",
               "path": path, "raw_path": path.encode(), "root_path": "",
               "query_string": b"", "headers": [], "client": ("127.0.0.1", 1),
               "server": ("127.0.0.1", 80)}, receive, send)
    start = next(m for m in messages if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
    return start["status"], dict(start["headers"]), json.loads(body)


async def readiness(app, expected):
    status, headers, body = await request(app, "/health/ready")
    require(status == expected and headers.get(b"cache-control") == b"no-store"
            and body == {"status": "ready" if expected == 200 else "not-ready"}, "readiness")


async def blocked(app):
    await readiness(app, 503)
    require((await request(app, "/"))[0] == 503, "HTTP admission")
    messages = []
    async def receive():
        return {"type": "websocket.connect"}
    async def send(message):
        messages.append(message)
    await app({"type": "websocket", "path": "/ws/invalid", "headers": [],
               "query_string": b"", "subprotocols": [], "scheme": "ws",
               "root_path": "", "asgi": {"version": "3.0"}}, receive, send)
    require(messages == [{"type": "websocket.close", "code": 1013}], "WS admission")


async def exercise(m, mode):
    from app.services.runtime_schema_guard import StartupGuardError
    await blocked(m.app)
    if mode == "valid":
        async with m.app.router.lifespan_context(m.app):
            await readiness(m.app, 200)
            require((await request(m.app, "/"))[0] == 200, "API admission")
            # A concurrent probe is not allowed to queue additional DB work.
            require(m.readiness_slot.acquire(blocking=False), "probe slot")
            try:
                await readiness(m.app, 503)
            finally:
                m.readiness_slot.release()
            await readiness(m.app, 200)
        await blocked(m.app)
    else:
        with patch.object(m, "db_session", side_effect=AssertionError("startup DML reached")) as db:
            try:
                async with m.app.router.lifespan_context(m.app):
                    raise AssertionError("invalid startup accepted")
            except StartupGuardError as error:
                require(str(error) == "Runtime migration revision rejected", "rejection reason")
            db.assert_not_called()
        await blocked(m.app)
    print("PASS A05-S02: actual ASGI " + mode)


def load_application():
    """Configure and import the real app only for the verified CI fixture."""
    url, marker = configuration()
    check = create_engine(url, poolclass=NullPool, hide_parameters=True)
    try:
        with check.connect() as conn:
            actual = conn.execute(text("""
                SELECT pg_catalog.shobj_description(d.oid,'pg_database')
                FROM pg_catalog.pg_database d WHERE d.datname=current_database()
            """)).scalar_one()
            require(actual == "qb-product-fresh:" + marker, "fixture marker")
    finally:
        check.dispose()
    os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)
    os.environ["SECRET_KEY"] = secrets.token_hex(32)
    os.environ["QB_DATABASE_SECURITY_MODE"] = "versioned"
    os.environ["QB_PUBLISH_INITIAL_CONTENT"] = ""
    os.environ["QB_POLL_ENABLED"] = "0"
    import app.main as m
    return m


def main():
    require(len(sys.argv) == 2 and sys.argv[1] in {"valid", "version"}, "mode")
    m = load_application()
    try:
        asyncio.run(exercise(m, sys.argv[1]))
    finally:
        m.engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("A05_S02_FAILURE:" + type(error).__name__)
        sys.exit(1)
