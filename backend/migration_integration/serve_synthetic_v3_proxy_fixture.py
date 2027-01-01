"""A07-07-S06 CI-only V3 readiness fixture; never imported by the product app."""
from contextlib import asynccontextmanager
from http.client import HTTPConnection
import os
import sys
from threading import Lock

import uvicorn
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from migration_integration import test_product_runtime_acl as v2_acl
from migration_integration import test_synthetic_v3_acl as acl
from migration_integration.test_synthetic_v3_guard import synthetic_guard

require = v2_acl.require


def make_fixture(engine, marker):
    """Distinct synthetic ASGI service: full read-only V3 validation, no product routes."""
    probe_slot = Lock()
    blocked = True

    @asynccontextmanager
    async def lifespan(_app):
        nonlocal blocked
        try:
            synthetic_guard(engine, marker)
        except Exception:
            raise RuntimeError("Synthetic fixture startup rejected") from None
        blocked = False
        try:
            yield
        finally:
            blocked = True

    def ready(_request):
        nonlocal blocked
        passed = False
        if not blocked and probe_slot.acquire(blocking=False):
            try:
                if not blocked:
                    synthetic_guard(engine, marker)
                    passed = True
            except Exception:
                blocked = True
                # No error details or credentials in the HTTP response.
            finally:
                probe_slot.release()
        return JSONResponse({"status": "ready" if passed else "not-ready"},
                            status_code=200 if passed else 503,
                            headers={"Cache-Control": "no-store"})

    return Starlette(routes=[Route("/health/ready", ready, methods=["GET"])],
                     lifespan=lifespan)


def check_not_ready(direct_port, proxy_port):
    for port, path in ((direct_port, "/health/ready"), (proxy_port, "/api/health/ready")):
        require(1024 <= port <= 65535, "fixture port")
        connection = HTTPConnection("127.0.0.1", port, timeout=3)
        try:
            connection.request("GET", path, headers={"Accept":"application/json"})
            result = connection.getresponse()
            require(result.status == 503
                    and result.getheader("Content-Type","").split(";",1)[0] == "application/json"
                    and "no-store" in {value.strip().lower() for value in result.getheader("Cache-Control","").split(",")}
                    and result.read(64) == b'{"status":"not-ready"}', "strict 503 response")
        finally:
            connection.close()
    print("PASS A07-07-S06: actual direct/proxy HTTP 503, JSON not-ready, no-store")


def privilege_probes(engine, marker):
    synthetic_guard(engine, marker)
    acl.denied(engine, marker, "UPDATE public.qb_ci_revision_probe SET probe_id=probe_id, probe_value=probe_value")
    # PostgreSQL may reject GRANT outright or warn and grant nothing when the
    # caller has SELECT but no grant option. Prove no privilege change before
    # rollback even if the SQL command returns normally.
    with engine.connect() as conn:
        tx = conn.begin()
        try:
            acl.runtime_guard(conn, marker)
            acl.verify(conn, True)
            try:
                conn.execute(text("GRANT SELECT ON public.qb_ci_revision_probe TO PUBLIC"))
            except DBAPIError as error:
                require(getattr(error.orig,"pgcode",None) == "42501", "grant denial SQLSTATE")
            else:
                acl.verify(conn, True)
        finally:
            tx.rollback()
    synthetic_guard(engine, marker)
    print("PASS A07-07-S06: multi-column UPDATE denied and runtime grant escalation ineffective")


def main():
    require(len(sys.argv) in (2,4), "explicit test phase")
    mode = sys.argv[1]
    if mode == "assert-not-ready":
        require(len(sys.argv)==4, "direct/proxy port arguments")
        check_not_ready(int(sys.argv[2]), int(sys.argv[3]))
        return
    require(len(sys.argv)==2 and mode in ("serve","privilege-probes","role-rejection"), "fixture phase")
    url, marker = v2_acl.configuration()
    engine = acl.engine_for(url)
    try:
        if mode == "serve":
            port = int(os.environ["QB_PROXY_TEST_BACKEND_PORT"])
            require(1024 <= port <= 65535, "fixture port")
            uvicorn.run(make_fixture(engine, marker), host="127.0.0.1", port=port,
                        workers=1, proxy_headers=False, access_log=False, lifespan="on")
        elif mode == "privilege-probes":
            privilege_probes(engine, marker)
        else:
            try:
                synthetic_guard(engine, marker)
            except v2_acl.Rejected as error:
                require(str(error) == "V3 runtime identity", "role rejection reason")
            else:
                raise v2_acl.Rejected("invalid runtime role accepted")
            print("PASS A07-07-S06: invalid actual runtime role rejected")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
