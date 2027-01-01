"""Developer-only read-only installation preflight. No Docker mutation or credentials.

The plan is information, not an authorization token. A future installer must
repeat source, endpoint, identity and resource checks immediately before writes.
No hosted guard is bypassed and no deployment target is configurable.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
CONFIRM = "--plan-only"
PINS = {
    "backend/migrations/versions/0001_production_baseline.py":
        "f7f3d60fe72750eb34504841262cea54dce3178ab720aa15b28c7aba6681a0c7",
    "backend/migrations/versions/0002_runtime_lock_columns.py":
        "75358bc39848b6182f85a58f02beb24c471933b9edf350bd2ac6ad0398659802",
    "backend/migrations/baseline/schema_contract_v1.json":
        "398f42cfea2c6f0d4e9f11932b3f26ce1fb04c34230b855cbc4ac1a71c11d9ff",
    "backend/migrations/successor/schema_contract_v2_delta.json":
        "aff3fec76cc1190c973b350e0ec0befb3a77d3a6f8e5666ceb5bb020782b95c3",
    "backend/migration_integration/product_runtime_grants.sql":
        "26f6e6b6582659edae03edd09776991e7c98de21cf8f7dd8d0c89bd27bdf5ef1",
}
ENDPOINTS = {
    ("default", "unix:///var/run/docker.sock"),
    ("default", "npipe:////./pipe/docker_engine"),
    ("desktop-linux", "npipe:////./pipe/dockerDesktopLinuxEngine"),
}
FORBIDDEN = {
    "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "DOCKER_TLS", "DOCKER_TLS_VERIFY",
    "DOCKER_CERT_PATH", "DOCKER_API_VERSION", "COMPOSE_FILE", "COMPOSE_PROJECT_NAME",
    "COMPOSE_PROFILES", "COMPOSE_PATH_SEPARATOR", "COMPOSE_ENV_FILES", "COMPOSE_DISABLE_ENV_FILE",
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_CONFIG", "GIT_CONFIG_COUNT",
    "DATABASE_URL", "MIGRATION_DB_URL", "SCHEMA_VALIDATION_DB_URL", "QB_OPERATOR_DATABASE_URL",
    "QB_LOCAL_MIGRATOR_PASSWORD", "QB_LOCAL_RUNTIME_PASSWORD", "QB_TEST_PASSWORD",
    "QB_DB_PASSWORD", "QB_LOCAL_MARKER", "QB_FRESH_RUNTIME", "QB_PRODUCT_RUNTIME_PASSWORD",
    "QB_TEST_MARKER", "QB_CI_COMPOSE_RUNTIME_URL", "QB_CI_COMPOSE_SECRET", "POSTGRES_PASSWORD",
}
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
PROJECT = re.compile(r"qb-dev-[0-9a-f]{16}")


class PreflightError(RuntimeError):
    """Sanitized rejection; never include command output or credentials."""


def require(condition, label):
    if not condition:
        raise PreflightError(label)


def check_environment(env):
    names = {name.upper() for name in env}
    require(not names.intersection(FORBIDDEN) and not any(k.startswith("PG") for k in names),
            "DEV_ENV_OVERRIDE")


def invoke(args, *, cwd, env):
    # All callers construct fixed read-only argument lists. Never use a shell.
    try:
        result = subprocess.run(args, cwd=cwd, env=dict(env), capture_output=True,
                                text=True, encoding="utf-8", timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired, UnicodeError):
        raise PreflightError("DEV_COMMAND_UNAVAILABLE") from None
    require(result.returncode == 0 and len(result.stdout) <= 2_000_000,
            "DEV_COMMAND_REJECTED")
    return result.stdout.strip()


def json_value(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, "DEV_JSON_DUPLICATE")
            result[key] = value
        return result
    def invalid_constant(_value):
        raise PreflightError("DEV_JSON_INVALID")
    try:
        return json.loads(raw, object_pairs_hook=unique, parse_constant=invalid_constant)
    except (ValueError, TypeError):
        raise PreflightError("DEV_JSON_INVALID") from None


def verify_sources(root):
    root = root.resolve()
    revision_dir = root / "backend/migrations/versions"
    require(revision_dir.is_dir() and not revision_dir.is_symlink()
            and revision_dir.resolve().is_relative_to(root), "DEV_REVISION_DIRECTORY")
    require({p.name for p in revision_dir.glob("*.py")} ==
            {"0001_production_baseline.py", "0002_runtime_lock_columns.py"},
            "DEV_REVISION_INVENTORY")
    for relative, digest in PINS.items():
        path = root / relative
        require(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root),
                "DEV_PIN_MISSING")
        try:
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            raise PreflightError("DEV_PIN_UNREADABLE") from None
        require(actual == digest, "DEV_PIN_MISMATCH")


def check_source(root, run):
    top = run(("git", "--no-optional-locks", "rev-parse", "--show-toplevel"))
    require(top and Path(top).resolve() == root.resolve(), "DEV_SOURCE_ROOT")
    head = run(("git", "--no-optional-locks", "rev-parse", "--verify", "HEAD"))
    require(re.fullmatch(r"[0-9a-f]{40}", head) is not None, "DEV_SOURCE_HEAD")
    require(not run(("git", "--no-optional-locks", "status", "--porcelain=v1", "--untracked-files=normal")),
            "DEV_SOURCE_DIRTY")
    verify_sources(root)
    return head


def check_context(run):
    name = run(("docker", "context", "show"))
    require(name in {"default", "desktop-linux"}, "DEV_CONTEXT_NAME")
    raw = json_value(run(("docker", "context", "inspect", name)))
    require(type(raw) is list and len(raw) == 1 and type(raw[0]) is dict, "DEV_CONTEXT_SHAPE")
    item = raw[0]
    endpoints = item.get("Endpoints")
    require(item.get("Name") == name and type(endpoints) is dict, "DEV_CONTEXT_IDENTITY")
    endpoint = endpoints.get("docker")
    require(type(endpoint) is dict and type(endpoint.get("Host")) is str
            and (name, endpoint.get("Host")) in ENDPOINTS
            and endpoint.get("SkipTLSVerify", False) is False
            and not item.get("TLSMaterial"), "DEV_CONTEXT_NOT_LOCAL")
    return name, endpoint["Host"]


def check_engine(run, context):
    prefix = ("docker", "--context", context)
    info = json_value(run(prefix + ("info", "--format", "{{json .}}")))
    require(type(info) is dict and info.get("OSType") == "linux", "DEV_ENGINE_NOT_LINUX")
    identity = info.get("ID")
    require(type(identity) is str and 8 <= len(identity) <= 256
            and re.fullmatch(r"[A-Za-z0-9:._-]+", identity) is not None, "DEV_ENGINE_ID")
    version = run(prefix + ("compose", "version", "--short"))
    match = re.fullmatch(r"v?([0-9]+)\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]+)?", version)
    require(match is not None and int(match.group(1)) >= 2, "DEV_COMPOSE_VERSION")
    return hashlib.sha256(identity.encode("utf-8")).hexdigest(), version


def checked_names(raw):
    names = raw.splitlines()
    require(all(NAME.fullmatch(name) is not None for name in names), "DEV_RESOURCE_INVENTORY")
    return names


def check_resources(run, context, project):
    require(PROJECT.fullmatch(project) is not None, "DEV_PROJECT_ID")
    prefix = ("docker", "--context", context)
    # Inventory both names and Compose project labels. A matching foreign or
    # unexpected resource blocks the plan; never adopt, delete or overwrite.
    specs = (("container", ("ls", "--all"), "{{.Names}}"),
             ("volume", ("ls",), "{{.Name}}"),
             ("network", ("ls",), "{{.Name}}"))
    for kind, command, template in specs:
        args = prefix + (kind,) + command
        names = checked_names(run(args + ("--format", template)))
        require(not any(n == project or n.startswith(project + "-") or n.startswith(project + "_")
                        for n in names), "DEV_RESOURCE_COLLISION")
        labelled = checked_names(run(args + (
            "--filter", "label=com.docker.compose.project=" + project, "--format", template)))
        require(not labelled, "DEV_PROJECT_LABEL_COLLISION")


def plan(args, env, *, root=ROOT, runner=invoke, token_factory=secrets.token_hex):
    require(list(args) == [CONFIRM], "DEV_PLAN_OPT_IN_REQUIRED")
    check_environment(env)
    root = root.resolve()

    def run(command):
        return runner(command, cwd=root, env=env)

    head = check_source(root, run)
    context, endpoint = check_context(run)
    engine, compose = check_engine(run, context)
    token = token_factory(8)
    require(type(token) is str and re.fullmatch(r"[0-9a-f]{16}", token) is not None,
            "DEV_PROJECT_ID")
    project = "qb-dev-" + token
    check_resources(run, context, project)
    # Re-observe identity after inventory; this is read-only and never authorizes
    # a subsequent mutating invocation. A future installer must repeat checks.
    require(check_context(run) == (context, endpoint), "DEV_CONTEXT_CHANGED")
    require(check_engine(run, context) == (engine, compose), "DEV_ENGINE_CHANGED")
    require(check_source(root, run) == head, "DEV_SOURCE_CHANGED")
    return {
        "status": "preflight-passed",
        "operation": "plan-only",
        "commit": head,
        "context": context,
        "local_endpoint": endpoint,
        "engine_fingerprint": engine,
        "compose_version": compose,
        "project": project,
        "candidate_volumes": [project + "_pgdata", project + "_pgsocket"],
        "candidate_network": project + "_app",
        "database_security_mode": "versioned",
        "frontend_binding": "127.0.0.1",
        "database_port_published": False,
        "writes": False,
    }


def main():
    try:
        print(json.dumps(plan(sys.argv[1:], os.environ), sort_keys=True))
    except PreflightError as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from None
    except Exception:
        print("DEV_PREFLIGHT_FAILED", file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
