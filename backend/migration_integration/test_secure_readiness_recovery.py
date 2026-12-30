"""A05-S03: real runtime process, external owner fault orchestration, hosted CI only."""
import asyncio
import os
from pathlib import Path
import sys

from migration_integration.test_product_runtime_acl import require
from migration_integration.test_secure_startup import (
    blocked, load_application, readiness, request,
)


async def exchange(directory, phase):
    # The outer CI shell alone can stop the DB or change owner-managed state.
    # No owner connection or credential is passed to this runtime process.
    (directory / phase).touch(exist_ok=False)
    for _ in range(600):
        if (directory / (phase + ".go")).is_file():
            return
        await asyncio.sleep(0.1)
    raise AssertionError("fault orchestration timeout")


async def admitted(m):
    await readiness(m.app, 200)
    require((await request(m.app, "/"))[0] == 200, "recovered HTTP admission")


async def rejected(m, latched):
    await blocked(m.app)
    require((await request(m.app, "/quizzes"))[0] == 503, "business API admission")
    require(m.app.state.secure_readiness_blocked is latched, "latch classification")


async def exercise(m, directory):
    async with m.app.router.lifespan_context(m.app):
        await admitted(m)
        await exchange(directory, "ready")
        await rejected(m, False)
        print("PASS A05-S03: real database outage, readiness 503 and new HTTP/WS blocked", flush=True)
        await exchange(directory, "outage")
        await admitted(m)
        print("PASS A05-S03: real database restart, same configured identity/revision recovered", flush=True)
        await exchange(directory, "recovered")
        await rejected(m, True)
        await exchange(directory, "revision-rejected")
        await rejected(m, True)
        print("PASS A05-S03: wrong revision latched after owner repair", flush=True)
    # Full guard + real ASGI startup must run again; a probe is not a reset.
    async with m.app.router.lifespan_context(m.app):
        await admitted(m)
        await exchange(directory, "revalidated")
        await rejected(m, True)
        await exchange(directory, "metadata-rejected")
        await rejected(m, True)
        print("PASS A05-S03: metadata read denial latched after owner repair", flush=True)
    async with m.app.router.lifespan_context(m.app):
        await admitted(m)
        print("PASS A05-S03: full startup revalidation restored readiness/admission", flush=True)
    await blocked(m.app)


def main():
    require(len(sys.argv) == 1, "arguments")
    directory = Path(os.environ["QB_READINESS_EXCHANGE"]).resolve()
    require(directory.parent == Path(os.environ["RUNNER_TEMP"]).resolve()
            and directory.name.startswith("qb-readiness-") and directory.is_dir()
            and not any(directory.iterdir()), "exchange directory")
    m = load_application()
    try:
        asyncio.run(exercise(m, directory))
    finally:
        m.engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("A05_S03_FAILURE:" + type(error).__name__, flush=True)
        sys.exit(1)
