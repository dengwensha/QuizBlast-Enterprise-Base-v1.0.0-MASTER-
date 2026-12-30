"""Actual versioned Uvicorn instance for the marked hosted proxy test."""
import os
import sys

import uvicorn

from migration_integration.test_product_runtime_acl import require
from migration_integration.test_secure_startup import load_application


def main():
    require(len(sys.argv) == 1, "arguments")
    port = int(os.environ["QB_PROXY_TEST_BACKEND_PORT"])
    require(1024 <= port <= 65535, "fixture port")
    m = load_application()
    try:
        uvicorn.run(m.app, host="127.0.0.1", port=port, workers=1,
                    proxy_headers=False, access_log=False, lifespan="on")
    finally:
        m.engine.dispose()


if __name__ == "__main__":
    main()
