"""One-shot hosted handoff of the same verified fresh volumes; never initdb."""
from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
import time

from ci_tools.fresh_admin_bootstrap import _cid, _run, require
from ci_tools.fresh_baseline_install import _source, _tool_image
from local_tools.docker_evidence import hosted_guard, normalize_volume, decode_json
from local_tools.fresh_target_contract import validate_running, validate_volume

HBA_DIGEST = "e0f24346ad9c44518423db73c745894929df010c22849721c446b5f5a736d83b"
HBA_DEST = "/qb-runtime-pg_hba.conf"
PG_CMD = ("-D", "/var/lib/postgresql/data", "-c", "listen_addresses=*",
          "-c", "unix_socket_directories=/var/run/postgresql",
          "-c", "password_encryption=scram-sha-256", "-c", "hba_file=" + HBA_DEST)
ADMIN_SQL = """
BEGIN READ ONLY;
SELECT (
 current_database()='quizblast_local' AND current_user='postgres' AND session_user='postgres'
 AND inet_server_addr() IS NULL AND inet_client_addr() IS NULL
 AND current_setting('server_version_num')::int/10000=16
 AND current_setting('listen_addresses')='*'
 AND current_setting('hba_file')='/qb-runtime-pg_hba.conf'
 AND current_setting('password_encryption')='scram-sha-256'
 AND (SELECT system_identifier::text FROM pg_control_system())=:'expected_system'
 AND EXISTS(SELECT 1 FROM pg_database WHERE datname=current_database()
    AND pg_get_userbyid(datdba)='qb_local_migrator'
    AND shobj_description(oid,'pg_database')='qb-local-runtime-ready:0002_runtime_lock_columns')
 AND (SELECT array_agg(version_num::text) FROM qb_migration.alembic_version)=ARRAY['0002_runtime_lock_columns']::text[]
 AND (SELECT count(*) FROM pg_hba_file_rules)=5
 AND NOT EXISTS(SELECT 1 FROM pg_hba_file_rules WHERE error IS NOT NULL)
 AND (SELECT count(*) FROM pg_hba_file_rules WHERE type='host' AND auth_method='scram-sha-256'
      AND database=ARRAY['quizblast_local']::text[] AND user_name=ARRAY['qb_local_runtime']::text[])=2
 AND (SELECT count(*) FROM pg_hba_file_rules WHERE type='host' AND auth_method='reject')=2
);
COMMIT;
"""


@dataclass(frozen=True, slots=True)
class NetworkMatch:
    allocation: object
    container_id: str
    network_id: str


def command(args, env=None, *, input_text=None, timeout=35):
    result = _run(tuple(args), env, input_text=input_text, timeout=timeout)
    require(result.returncode == 0, "HANDOFF_DOCKER_COMMAND")
    return result.stdout.strip()


def snapshot(adapter, intent, allocation, consumers):
    observed = adapter.inventory(intent)
    i = allocation.intent
    for purpose, fp in (("data", allocation.data), ("socket", allocation.socket)):
        rows = [v for v in observed["volume"] if v["Name"] == fp.name]
        require(len(rows) == 1 and validate_volume(intent, purpose, normalize_volume(rows[0])) == fp,
                "HANDOFF_VOLUME_CHANGED")
    require(adapter._consumers(observed, i) == {"data": consumers, "socket": consumers},
            "HANDOFF_CONSUMERS")
    return observed


def no_ports(c):
    return (c["HostConfig.PortBindings"] in (None, {}) and not c["HostConfig.PublishAllPorts"]
            and all(v is None for v in (c["NetworkSettings.Ports"] or {}).values())
            and c["HostConfig.Privileged"] is False and c["HostConfig.Binds"] in (None, [])
            and c["HostConfig.VolumesFrom"] in (None, []))


def network_check(observed, i, network_id, network_name, allowed):
    owned = [n for n in observed["network"] if adapter_owned(n, i)]
    require(len(owned) == 1, "HANDOFF_NETWORK_INVENTORY")
    n = owned[0]
    require(n["Id"] == network_id and n["Name"] == network_name and n["Driver"] == "bridge"
            and n["Scope"] == "local" and n["Internal"] is True
            and n["Labels"] == {"com.quizblast.fresh.operation": i.operation_id,
                                "com.quizblast.fresh.project": i.project}
            and set((n["Containers"] or {}).keys()) == set(allowed), "HANDOFF_NETWORK")


def adapter_owned(n, i):
    return (n.get("Name", "").startswith(i.project + "-") or
            (n.get("Labels") or {}).get("com.quizblast.fresh.operation") == i.operation_id)


def container(observed, cid):
    rows = [c for c in observed["container"] if c["Id"] == cid]
    require(len(rows) == 1, "HANDOFF_CONTAINER")
    return rows[0]


def pg_check(c, allocation, image, network_id, network_name, hba, *, running):
    state = c["State"]
    require(c["Image"] == image and c["Name"] == "/" + allocation.intent.project + "-network-pg"
            and no_ports(c) and c["HostConfig.NetworkMode"] in (network_id, network_name)
            and set((c["NetworkSettings.Networks"] or {}).keys()) <= {network_name}
            and state["Status"] == ("running" if running else "created")
            and state["Running"] is running and not state["Restarting"] and c["RestartCount"] == 0,
            "HANDOFF_PG_BINDING")
    if running:
        require(set(c["NetworkSettings.Networks"]) == {network_name}
                and c["NetworkSettings.Networks"][network_name]["NetworkID"] == network_id,
                "HANDOFF_PG_NETWORK")
    mounts = {m["Destination"]: m for m in c["Mounts"]}
    require(len(c["Mounts"]) == 3 and set(mounts) == {
        "/var/lib/postgresql/data", "/var/run/postgresql", HBA_DEST}, "HANDOFF_PG_MOUNTS")
    for target, fp in (("/var/lib/postgresql/data", allocation.data), ("/var/run/postgresql", allocation.socket)):
        m = mounts[target]
        require(m["Type"] == "volume" and m["Name"] == fp.name and m["Source"] == fp.mountpoint
                and m["Driver"] == "local" and m["RW"] is True, "HANDOFF_PG_VOLUME")
    require(mounts[HBA_DEST]["Type"] == "bind" and mounts[HBA_DEST]["Source"] == hba
            and mounts[HBA_DEST]["RW"] is False, "HANDOFF_HBA_BIND")
    specs = {m.get("Target"): m for m in c["HostConfig.Mounts"]}
    require(len(c["HostConfig.Mounts"]) == 3 and set(specs) == set(mounts)
            and all(specs[target].get("VolumeOptions") == {"NoCopy": True}
                    for target in ("/var/lib/postgresql/data", "/var/run/postgresql"))
            and specs[HBA_DEST].get("ReadOnly") is True, "HANDOFF_PG_MOUNT_POLICY")
    require(c["Config.Labels"] == {"com.quizblast.fresh.operation": allocation.intent.operation_id,
                                   "com.quizblast.fresh.project": allocation.intent.project},
            "HANDOFF_PG_LABELS")
    policy = decode_json(command(("container", "inspect", "--format",
        '{"entry":{{json .Config.Entrypoint}},"cmd":{{json .Config.Cmd}},"user":{{json .Config.User}}}', c["Id"])))
    require(policy == {"entry": ["postgres"], "cmd": list(PG_CMD), "user": "postgres"},
            "HANDOFF_PG_NO_INIT")


def verify_admin(cid, password, system_id):
    sql = "\\getenv expected_system QB_FRESH_SYSTEM\n" + ADMIN_SQL
    args = ("container", "exec", "-i", "--user", "postgres", "--env", "PGPASSWORD",
            "--env", "QB_FRESH_SYSTEM", cid, "psql", "-X", "-w", "-qAt", "-v",
            "ON_ERROR_STOP=1", "-h", "/var/run/postgresql", "-U", "postgres",
            "-d", "quizblast_local", "-f", "-")
    for _ in range(30):
        result = _run(args, {"PGPASSWORD": password, "QB_FRESH_SYSTEM": system_id}, input_text=sql)
        if result.returncode == 0:
            require(result.stdout.strip() == "t", "HANDOFF_ADMIN_IDENTITY")
            return
        time.sleep(1)
    raise RuntimeError("HANDOFF_PG_NOT_READY")


def handoff(adapter, intent, allocated, live, image, system_id, admin_password, runtime_password, *, application=False):
    hosted_guard()
    i = live.allocation.intent
    require(re.fullmatch("[0-9a-f]{64}", runtime_password) and runtime_password != admin_password,
            "HANDOFF_RUNTIME_SECRET")
    require(validate_running(intent, allocated, adapter.running(intent, live.container_id, image)) == live,
            "HANDOFF_ORIGINAL_CHANGED")
    source = _source()
    hba = str(Path(source) / "ci_tools/fresh_runtime.pg_hba.conf")
    require(hashlib.sha256(Path(hba).read_bytes()).hexdigest() == HBA_DIGEST, "HANDOFF_HBA_INTEGRITY")
    network_name = i.project + "-dbnet"
    labels = ("--label", "com.quizblast.fresh.operation=" + i.operation_id,
              "--label", "com.quizblast.fresh.project=" + i.project)
    # Stop/remove only the verified original container by full ID. Never remove
    # a volume, or create/adopt a different one, and never resume after failure.
    command(("container", "stop", "--time", "10", live.container_id))
    stopped = snapshot(adapter, intent, live.allocation, [live.container_id])
    original = container(stopped, live.container_id)
    require(original["State"]["Status"] == "exited" and original["State"]["ExitCode"] == 0
            and original["Image"] == image and no_ports(original), "HANDOFF_ORIGINAL_STOP")
    command(("container", "rm", live.container_id))
    vacant = snapshot(adapter, intent, live.allocation, [])
    require(not any(c["Id"] == live.container_id for c in vacant["container"])
            and not any(adapter_owned(n, i) for n in vacant["network"]), "HANDOFF_VACANCY")
    net = _cid(command(("network", "create", "--driver", "bridge", "--internal", *labels, network_name)))
    network_check(snapshot(adapter, intent, live.allocation, []), i, net, network_name, [])
    cid = _cid(command(("container", "create", "--pull=never", "--name", i.project + "-network-pg",
        "--network", net, "--network-alias", "qb-local-db", *labels,
        "--mount", "type=volume,source=" + i.data_volume + ",target=/var/lib/postgresql/data,volume-nocopy",
        "--mount", "type=volume,source=" + i.socket_volume + ",target=/var/run/postgresql,volume-nocopy",
        "--mount", "type=bind,source=" + hba + ",target=" + HBA_DEST + ",readonly",
        "--user", "postgres", "--entrypoint", "postgres", image, *PG_CMD)))
    observed = snapshot(adapter, intent, live.allocation, [cid])
    network_check(observed, i, net, network_name, [])
    pg_check(container(observed, cid), live.allocation, image, net, network_name, hba, running=False)
    command(("container", "start", cid))
    verify_admin(cid, admin_password, system_id)
    observed = snapshot(adapter, intent, live.allocation, [cid])
    network_check(observed, i, net, network_name, [cid])
    pg_check(container(observed, cid), live.allocation, image, net, network_name, hba, running=True)

    # Actual TCP session with only the rotated runtime secret, no socket/data mount.
    tool_image = _tool_image()
    tool = _cid(command(("container", "create", "--rm", "--pull=never", "--name", i.project + "-tcp-check",
        "--network", net, "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        *labels, "--mount", "type=bind,source=" + source + ",target=/ci-source,readonly",
        "--env", "QB_LOCAL_RUNTIME_PASSWORD", "--env", "GITHUB_ACTIONS=true",
        "--env", "RUNNER_ENVIRONMENT=github-hosted", "--env", "PYTHONPATH=/ci-source:/app",
        "--env", "PYTHONDONTWRITEBYTECODE=1", "--entrypoint", "python", tool_image,
        "-m", "ci_tools.fresh_network_worker"), {"QB_LOCAL_RUNTIME_PASSWORD": runtime_password}))
    observed = snapshot(adapter, intent, live.allocation, [cid])
    tc = container(observed, tool)
    require(tc["Image"] == tool_image and no_ports(tc) and tc["State"]["Status"] == "created"
            and tc["HostConfig.NetworkMode"] in (net, network_name) and len(tc["Mounts"]) == 1
            and tc["Mounts"][0]["Type"] == "bind" and tc["Mounts"][0]["Source"] == source
            and tc["Mounts"][0]["Destination"] == "/ci-source" and not tc["Mounts"][0]["RW"],
            "HANDOFF_RUNTIME_BINDING")
    policy = decode_json(command(("container", "inspect", "--format",
        '{"entry":{{json .Config.Entrypoint}},"cmd":{{json .Config.Cmd}},"auto":{{json .HostConfig.AutoRemove}},"ro":{{json .HostConfig.ReadonlyRootfs}},"caps":{{json .HostConfig.CapDrop}},"security":{{json .HostConfig.SecurityOpt}}}', tool)))
    require(policy["entry"] == ["python"] and policy["cmd"] == ["-m", "ci_tools.fresh_network_worker"]
            and policy["auto"] is True and policy["ro"] is True
            and policy["caps"] in (["ALL"], ["all"])
            and policy["security"] in (["no-new-privileges"], ["no-new-privileges:true"]),
            "HANDOFF_RUNTIME_POLICY")
    network_check(observed, i, net, network_name, [cid])
    require(command(("container", "start", "--attach", tool), timeout=90) ==
            "FRESH_NETWORK_WORKER: PASS", "HANDOFF_RUNTIME_PROOF")
    final = snapshot(adapter, intent, live.allocation, [cid])
    network_check(final, i, net, network_name, [cid])
    pg_check(container(final, cid), live.allocation, image, net, network_name, hba, running=True)
    require(not any(c["Id"] == tool for c in final["container"]), "HANDOFF_TOOL_REMAINS")
    verify_admin(cid, admin_password, system_id)
    if application:
        from ci_tools.fresh_application_chain import run_application
        run_application(adapter, intent, live.allocation, cid, net, network_name, source, runtime_password)
        verify_admin(cid, admin_password, system_id)
    return NetworkMatch(live.allocation, cid, net)
