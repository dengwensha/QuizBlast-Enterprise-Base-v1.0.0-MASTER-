"""Strict loopback readiness client for startup/healthcheck orchestration."""
import argparse
from http.client import HTTPConnection, HTTPException

BODY = b'{"status":"ready"}'


def check_ready(port, *, proxy=False, timeout=2.0):
    """No redirects, proxies, DNS, stale cache or static HTML success."""
    connection = HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request("GET", "/api/health/ready" if proxy else "/health/ready",
                           headers={"Accept": "application/json", "Cache-Control": "no-cache"})
        response = connection.getresponse()
        if response.status != 200:
            return False
        content_type = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
        cache_control = {value.strip().lower() for value in
                         response.getheader("Cache-Control", "").split(",")}
        return (content_type == "application/json" and "no-store" in cache_control
                and response.read(len(BODY) + 1) == BODY)
    except (OSError, HTTPException, ValueError):
        return False
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--proxy", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("invalid port")
    return 0 if check_ready(args.port, proxy=args.proxy) else 1


if __name__ == "__main__":
    raise SystemExit(main())
