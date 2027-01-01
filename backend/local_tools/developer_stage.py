"""One-shot developer database staging; no application, activation or resume.

Only the fixed freshly minted project is mutated. The installed database
remains socket-only and runtime NOLOGIN. A failure is quarantined, never
repaired, retried, adopted or deleted by this entry point.
"""
import json
import os
from pathlib import Path, PureWindowsPath
import re
import secrets
import subprocess
import sys
import time

# Running from backend/ makes the stdlib host command independent of app deps.
from ci_tools.fresh_admin_bootstrap import _ADMIN_SQL
from ci_tools.fresh_role_setup import _SETUP_SQL, _MIGRATOR_SQL, _RUNTIME_SQL
from local_tools import developer_preflight as pre

CONFIRM = "--stage-fresh-developer-db"
SUCCESS = "DEV_V2_STAGE: PASS (305/305, exact ACL, runtime NOLOGIN)"
PREFIX = "com.quizblast.dev."
ID = re.compile(r"[0-9a-f]{64}")
IMAGE = re.compile(r"sha256:[0-9a-f]{64}")
TOKEN = re.compile(r"[0-9a-f]{64}")


class StageError(RuntimeError):
    pass


def require(ok, label):
    if not ok:
        raise StageError(label)


def new_secret():
    value = secrets.token_hex(32)
    require(TOKEN.fullmatch(value) is not None and value != "0"*64, "DEV_SECRET")
    return value


def labels(project, operation, purpose):
    return {"com.docker.compose.project":project, PREFIX+"project":project,
            PREFIX+"operation":operation, PREFIX+"purpose":purpose}


def label_args(expected):
    return tuple(arg for key,value in sorted(expected.items()) for arg in ("--label",key+"="+value))


def one(raw):
    parsed = pre.json_value(raw)
    require(type(parsed) is list and len(parsed)==1 and type(parsed[0]) is dict, "DEV_INSPECT_SHAPE")
    return parsed[0]


def volume_fingerprint(value, name, expected):
    require(value.get("Name")==name and value.get("Driver")=="local"
            and value.get("Scope")=="local" and not value.get("Options")
            and value.get("Labels")==expected, "DEV_VOLUME_IDENTITY")
    mount = value.get("Mountpoint")
    created = value.get("CreatedAt")
    require(type(mount) is str and mount.startswith("/") and type(created) is str and bool(created),
            "DEV_VOLUME_BINDING")
    return name, mount, created


def source_matches(actual, expected):
    if not isinstance(actual,str):
        return False
    if os.name != "nt":
        return actual == expected
    path = PureWindowsPath(expected)
    if not path.is_absolute() or len(path.drive)!=2:
        return False
    tail = "/".join(path.parts[1:])
    drive = path.drive[0].lower()
    return actual.replace("\\","/").casefold() in {
        expected.replace("\\","/").casefold(),
        ("/run/desktop/mnt/host/"+drive+"/"+tail).casefold(),
        ("/host_mnt/"+drive+"/"+tail).casefold(),
    }


def check_container(value, cid, name, image, expected_labels, mounts, running, worker=False, network=None, stopped=False):
    require(value.get("Id")==cid and value.get("Name")=="/"+name and value.get("Image")==image,
            "DEV_CONTAINER_IDENTITY")
    cfg, host, state, net = (value.get(k) for k in ("Config","HostConfig","State","NetworkSettings"))
    require(all(type(x) is dict for x in (cfg,host,state,net)), "DEV_CONTAINER_SHAPE")
    actual_labels = cfg.get("Labels") or {}
    require(all(actual_labels.get(k)==v for k,v in expected_labels.items()) and
            {k for k in actual_labels if k.startswith(PREFIX)} ==
            {k for k in expected_labels if k.startswith(PREFIX)}, "DEV_CONTAINER_LABELS")
    require(state.get("Running") is running and state.get("Status")==("exited" if stopped else "running" if running else "created")
            and not state.get("Restarting") and value.get("RestartCount",0)==0, "DEV_CONTAINER_STATE")
    require(host.get("NetworkMode") in (("none",) if network is None else network) and not host.get("PortBindings")
            and not host.get("PublishAllPorts") and not host.get("Privileged")
            and not host.get("Binds") and not host.get("CapAdd") and not host.get("VolumesFrom")
            and host.get("PidMode")!="host" and host.get("IpcMode")!="host"
            and (host.get("RestartPolicy") or {}).get("Name") in ("no",""),
            "DEV_CONTAINER_ISOLATION")
    networks=net.get("Networks") or {}
    require(set(networks) <= ({"none"} if network is None else {network[1]})
            and not any(v for v in (net.get("Ports") or {}).values()), "DEV_CONTAINER_NETWORK")
    if network is not None and running:
        require(set(networks)=={network[1]} and networks[network[1]].get("NetworkID")==network[0],
                "DEV_CONTAINER_NETWORK_ID")
    if stopped:
        require(state.get("ExitCode")==0, "DEV_CONTAINER_STOP")
    if worker:
        require(host.get("ReadonlyRootfs") is True and set(host.get("CapDrop") or [])=={"ALL"}
                and any(v in ("no-new-privileges","no-new-privileges:true") for v in host.get("SecurityOpt") or []),
                "DEV_WORKER_POLICY")
    specs=host.get("Mounts")
    if not mounts and specs is None:
        specs=[]
    require(type(specs) is list and len(specs)==len(mounts), "DEV_MOUNT_SPECS")
    specs_by_target={m.get("Target"):m for m in specs}
    require(set(specs_by_target)==set(mounts), "DEV_MOUNT_SPECS")
    for destination,(kind,fullname,source,writable) in mounts.items():
        spec=specs_by_target[destination]
        require(spec.get("Type")==kind and spec.get("ReadOnly",False) is (not writable), "DEV_MOUNT_SPEC_POLICY")
        if kind=="volume":
            require(spec.get("Source")==fullname and (spec.get("VolumeOptions") or {}).get("NoCopy") is True,
                    "DEV_MOUNT_NO_COPY")
        else:
            require(source_matches(spec.get("Source"),source), "DEV_MOUNT_SPEC_SOURCE")
    items = value.get("Mounts")
    if not mounts and items is None:
        items=[]
    require(type(items) is list and len(items)==len(mounts), "DEV_CONTAINER_MOUNTS")
    observed = {m.get("Destination"):m for m in items}
    require(set(observed)==set(mounts), "DEV_CONTAINER_MOUNTS")
    for destination,(kind,fullname,source,writable) in mounts.items():
        item = observed[destination]
        require(item.get("Type")==kind and item.get("RW") is writable, "DEV_MOUNT_POLICY")
        if kind=="volume":
            require(item.get("Name")==fullname and item.get("Source")==source
                    and item.get("Driver")=="local", "DEV_MOUNT_VOLUME")
        else:
            require(source_matches(item.get("Source"),source), "DEV_MOUNT_SOURCE")


class DeveloperStage:
    def __init__(self, plan, env, root):
        require(plan.get("operation")=="plan-only" and plan.get("writes") is False
                and pre.PROJECT.fullmatch(plan.get("project","")) is not None, "DEV_PLAN")
        self.plan, self.env, self.root = plan, dict(env), root
        self.project = plan["project"]
        self.context = plan["context"]
        self.operation = new_secret()
        self.admin, self.migrator, self.runtime, self.marker = (new_secret() for _ in range(4))
        require(len({self.operation,self.admin,self.migrator,self.runtime,self.marker})==5, "DEV_SECRET_COLLISION")
        self.source = str((root/"backend").resolve())
        require((root/"backend").is_dir() and not any(ch in self.source for ch in ",\r\n"),
                "DEV_SOURCE_BIND")
        self.data, self.socket = self.project+"_pgdata", self.project+"_pgsocket"
        self.pg_name, self.tool_name = self.project+"-postgres", self.project+"-installer"
        self.volumes = {}
        self.pg_id = self.tool_id = None

    def observe(self, command):
        return pre.invoke(command,cwd=self.root,env=self.env)

    def command(self, args, *, secret_env=None, sql=None, timeout=35, ok=True):
        # Secret values are passed in child environment only; never argv/logs.
        env = dict(self.env)
        if secret_env:
            env.update(secret_env)
        try:
            result = subprocess.run(("docker","--context",self.context,*args), cwd=self.root,
                                    env=env, input=sql, capture_output=True, text=True,
                                    encoding="utf-8", timeout=timeout, check=False)
        except (OSError,UnicodeError,subprocess.TimeoutExpired):
            raise StageError("DEV_DOCKER_TRANSPORT") from None
        require(len(result.stdout)<=2_000_000 and len(result.stderr)<=2_000_000,
                "DEV_DOCKER_OUTPUT")
        if ok:
            require(result.returncode==0, "DEV_DOCKER_REJECTED")
        return result

    def output(self, args, **kwargs):
        return self.command(args,**kwargs).stdout.strip()

    def engine_guard(self, source=False):
        context,endpoint = pre.check_context(self.observe)
        engine,compose = pre.check_engine(self.observe,context)
        require((context,endpoint,engine,compose)==(self.context,self.plan["local_endpoint"],
                self.plan["engine_fingerprint"],self.plan["compose_version"]),
                "DEV_ENGINE_CHANGED")
        if source:
            require(pre.check_source(self.root,self.observe)==self.plan["commit"], "DEV_SOURCE_CHANGED")

    def volume_labels(self, name):
        purpose = "pgdata" if name==self.data else "pgsocket"
        require(name in (self.data,self.socket), "DEV_VOLUME_NAME")
        return labels(self.project,self.operation,purpose)

    def read_volume(self, name):
        return volume_fingerprint(one(self.output(("volume","inspect",name))),name,self.volume_labels(name))

    def consumers(self, name):
        raw = self.output(("container","ls","--all","--no-trunc","--filter","volume="+name,"--format","{{.ID}}"))
        ids = raw.splitlines()
        require(all(ID.fullmatch(i) is not None for i in ids), "DEV_VOLUME_CONSUMERS")
        return set(ids)

    def verify_allocations(self, pg=None, tool=None):
        for name,fp in self.volumes.items():
            require(self.read_volume(name)==fp, "DEV_VOLUME_CHANGED")
            want = {pg} if pg else set()
            if tool and name==self.socket:
                want.add(tool)
            require(self.consumers(name)==want, "DEV_VOLUME_CONSUMERS")
        if len(self.volumes)==2:
            require(self.volumes[self.data][1]!=self.volumes[self.socket][1], "DEV_VOLUME_ALIAS")

    def allocate(self):
        self.engine_guard(source=True)
        pre.check_resources(self.observe,self.context,self.project)
        for name in (self.data,self.socket):
            self.engine_guard()
            self.verify_allocations()
            require(self.output(("volume","create","--driver","local",*label_args(self.volume_labels(name)),
                                 name))==name, "DEV_VOLUME_CREATE")
            self.volumes[name]=self.read_volume(name)
            self.verify_allocations()

    def pg_mounts(self):
        return {"/var/lib/postgresql/data":("volume",self.data,self.volumes[self.data][1],True),
                "/var/run/postgresql":("volume",self.socket,self.volumes[self.socket][1],True)}

    def tool_mounts(self):
        return {"/var/run/postgresql":("volume",self.socket,self.volumes[self.socket][1],True),
                "/dev-source":("bind",None,self.source,False)}

    def invocation(self, value, tool):
        cfg=value["Config"]
        raw=cfg.get("Env")
        require(type(raw) is list and all(type(s) is str and "=" in s for s in raw), "DEV_CONTAINER_ENV")
        env=dict(s.split("=",1) for s in raw)
        require(len(env)==len(raw), "DEV_CONTAINER_ENV")
        if tool:
            require(cfg.get("Entrypoint")==["python"] and cfg.get("Cmd")==[
                "-B","-m","local_tools.developer_versioned_worker","--stage-fresh-developer-v2"],
                "DEV_WORKER_COMMAND")
            require(env.get("QB_LOCAL_MARKER")==self.marker
                    and env.get("QB_LOCAL_MIGRATOR_PASSWORD")==self.migrator
                    and env.get("PYTHONPATH")=="/dev-source:/app"
                    and not {"POSTGRES_PASSWORD","QB_FRESH_RUNTIME","QB_FRESH_MIGRATOR",
                             "QB_LOCAL_RUNTIME_PASSWORD","QB_PRODUCT_RUNTIME_PASSWORD",
                             "DATABASE_URL","MIGRATION_DB_URL","GITHUB_ACTIONS","RUNNER_ENVIRONMENT"}
                            .intersection(env), "DEV_WORKER_ENV")
        else:
            require(cfg.get("Cmd")==["-c","listen_addresses=","-c","unix_socket_directories=/var/run/postgresql",
                                      "-c","password_encryption=scram-sha-256"]
                    and env.get("POSTGRES_PASSWORD")==self.admin
                    and env.get("POSTGRES_USER")=="postgres" and env.get("POSTGRES_DB")=="postgres"
                    and env.get("POSTGRES_INITDB_ARGS")=="--auth-local=scram-sha-256 --auth-host=scram-sha-256"
                    and not {"QB_LOCAL_MIGRATOR_PASSWORD","QB_LOCAL_RUNTIME_PASSWORD","QB_FRESH_RUNTIME"}
                            .intersection(env), "DEV_POSTGRES_COMMAND")

    def inspect(self, running, tool=False):
        cid = self.tool_id if tool else self.pg_id
        name,image,purpose,mounts = ((self.tool_name,self.tool_image,"installer",self.tool_mounts())
                                      if tool else (self.pg_name,self.pg_image,"postgres",self.pg_mounts()))
        require(cid is not None and ID.fullmatch(cid) is not None, "DEV_CONTAINER_ID")
        value=one(self.output(("container","inspect",cid)))
        check_container(value,cid,name,image,labels(self.project,self.operation,purpose),mounts,running,worker=tool)
        self.invocation(value,tool)

    def binding(self, running, tool=False):
        self.engine_guard()
        self.verify_allocations(self.pg_id,self.tool_id if tool else None)
        self.inspect(running)
        if tool:
            self.inspect(False,tool=True)

    def images(self):
        self.engine_guard(source=True)
        # Fixed upstream major, resolved immutable ID for the actual create.
        self.command(("pull","postgres:16"),timeout=300)
        value=one(self.output(("image","inspect","postgres:16")))
        self.pg_image=value.get("Id")
        require(type(self.pg_image) is str and IMAGE.fullmatch(self.pg_image) is not None
                and any(re.fullmatch(r"(?:docker.io/library/)?postgres@sha256:[0-9a-f]{64}",r)
                        for r in (value.get("RepoDigests") or [])), "DEV_POSTGRES_IMAGE")
        self.tool_image=self.output(("build","--quiet",self.source),timeout=900)
        require(IMAGE.fullmatch(self.tool_image) is not None
                and self.output(("image","inspect","--format","{{.Id}}",self.tool_image))==self.tool_image,
                "DEV_TOOL_IMAGE")

    def create_pg(self):
        self.engine_guard(source=True)
        self.verify_allocations()
        self.pg_id=self.output(("container","create","--pull=never","--name",self.pg_name,
            "--network","none","--restart","no",*label_args(labels(self.project,self.operation,"postgres")),
            "--mount","type=volume,source="+self.data+",target=/var/lib/postgresql/data,volume-nocopy",
            "--mount","type=volume,source="+self.socket+",target=/var/run/postgresql,volume-nocopy",
            "--env","POSTGRES_PASSWORD","--env","POSTGRES_USER=postgres","--env","POSTGRES_DB=postgres",
            "--env","POSTGRES_INITDB_ARGS=--auth-local=scram-sha-256 --auth-host=scram-sha-256",
            self.pg_image,"-c","listen_addresses=","-c","unix_socket_directories=/var/run/postgresql",
            "-c","password_encryption=scram-sha-256"),secret_env={"POSTGRES_PASSWORD":self.admin})
        self.binding(False)
        require(self.output(("container","start",self.pg_id))==self.pg_id, "DEV_POSTGRES_START")
        self.binding(True)

    def psql(self, role, database, sql, secret_env, *, ok=True):
        require((role,database,sql) in (("postgres","postgres",_ADMIN_SQL),
            ("postgres","postgres",_SETUP_SQL),("qb_local_migrator","quizblast_local",_MIGRATOR_SQL),
            ("qb_local_runtime","quizblast_local",_RUNTIME_SQL)), "DEV_FIXED_SQL")
        require(set(secret_env) <= {"PGPASSWORD","QB_FRESH_MIGRATOR","QB_FRESH_RUNTIME","QB_FRESH_MARKER",
                                    "QB_FRESH_SYSTEM"}, "DEV_PSQL_ENV")
        argv=["container","exec","-i","--user","postgres","--env","LC_ALL=C"]
        for key in sorted(secret_env):
            argv.extend(("--env",key))
        argv.extend((self.pg_id,"psql","-X","-w","-qAt","-v","ON_ERROR_STOP=1",
                     "-h","/var/run/postgresql","-p","5432","-U",role,"-d",database,"-f","-"))
        return self.command(tuple(argv),secret_env=secret_env,sql=sql,ok=ok)

    def admin_identity(self):
        for attempt in range(30):
            pid=self.command(("container","exec","--user","postgres",self.pg_id,"cat","/proc/1/comm"),ok=False)
            if pid.returncode==0 and pid.stdout.strip()=="postgres":
                result=self.psql("postgres","postgres",_ADMIN_SQL,{"PGPASSWORD":self.admin},ok=False)
                if result.returncode==0:
                    match=re.fullmatch(r"t\|([1-9][0-9]{0,19})",result.stdout.strip())
                    require(match is not None, "DEV_ADMIN_IDENTITY")
                    identity=match[1]
                    break
            if attempt==29:
                raise StageError("DEV_POSTGRES_NOT_READY")
            time.sleep(2)
        bad=self.psql("postgres","postgres",_ADMIN_SQL,{"PGPASSWORD":"0"*64},ok=False)
        require(bad.returncode!=0 and not bad.stdout.strip() and "password authentication failed" in bad.stderr,
                "DEV_ADMIN_AUTH")
        repeat=self.psql("postgres","postgres",_ADMIN_SQL,{"PGPASSWORD":self.admin})
        require(repeat.stdout.strip()=="t|"+identity, "DEV_ADMIN_CHANGED")
        return identity

    def runtime_denied(self):
        result=self.psql("qb_local_runtime","quizblast_local",_RUNTIME_SQL,
                         {"PGPASSWORD":self.runtime},ok=False)
        require(result.returncode!=0 and not result.stdout.strip()
                and "is not permitted to log in" in result.stderr, "DEV_RUNTIME_MUST_BE_NOLOGIN")

    def provision(self, system):
        self.binding(True)
        result=self.psql("postgres","postgres",_SETUP_SQL,{"PGPASSWORD":self.admin,
            "QB_FRESH_MIGRATOR":self.migrator,"QB_FRESH_RUNTIME":self.runtime,
            "QB_FRESH_MARKER":"qb-local-provision:"+self.marker,"QB_FRESH_SYSTEM":system})
        require(result.stdout.splitlines()==["ROLE_SETUP_ROLES_COMMITTED","ROLE_SETUP_DATABASE_CREATED",
                                             "ROLE_SETUP_COMMITTED"], "DEV_ROLE_SETUP")
        login=self.psql("qb_local_migrator","quizblast_local",_MIGRATOR_SQL,
            {"PGPASSWORD":self.migrator,"QB_FRESH_MARKER":"qb-local-provision:"+self.marker})
        require(login.stdout.strip()=="t", "DEV_MIGRATOR_LOGIN")
        self.runtime_denied()
        require(self.admin_identity()==system, "DEV_ADMIN_CHANGED")
        self.binding(True)

    def install(self, system):
        self.engine_guard(source=True)
        self.binding(True)
        self.tool_id=self.output(("container","create","--rm","--pull=never","--name",self.tool_name,
            "--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges",
            *label_args(labels(self.project,self.operation,"installer")),
            "--mount","type=volume,source="+self.socket+",target=/var/run/postgresql,volume-nocopy",
            "--mount","type=bind,source="+self.source+",target=/dev-source,readonly",
            "--env","QB_LOCAL_MARKER","--env","QB_LOCAL_MIGRATOR_PASSWORD",
            "--env","PYTHONPATH=/dev-source:/app","--env","PYTHONDONTWRITEBYTECODE=1",
            "--entrypoint","python",self.tool_image,"-B","-m","local_tools.developer_versioned_worker",
            "--stage-fresh-developer-v2"),
            secret_env={"QB_LOCAL_MARKER":self.marker,"QB_LOCAL_MIGRATOR_PASSWORD":self.migrator})
        self.binding(True,tool=True)
        result=self.command(("container","start","--attach",self.tool_id),timeout=120)
        require(result.stdout.strip()==SUCCESS, "DEV_STAGE_WORKER")
        self.tool_id=None
        self.binding(True)
        require(self.admin_identity()==system, "DEV_ADMIN_CHANGED")
        self.runtime_denied()

    def run(self):
        self.images()
        self.allocate()
        self.create_pg()
        system=self.admin_identity()
        self.provision(system)
        self.install(system)
        return {"status":"staged-nologin","project":self.project,"commit":self.plan["commit"],
                "engine_fingerprint":self.plan["engine_fingerprint"],"postgres_container_id":self.pg_id,
                "data_volume":self.data,"socket_volume":self.socket,"application_started":False,
                "runtime_login":False,"resume_supported":False}


def main():
    project=None
    try:
        require(sys.argv[1:]==[CONFIRM], "DEV_STAGE_OPT_IN_REQUIRED")
        plan=pre.plan([pre.CONFIRM],os.environ)
        project=plan["project"]
        staged=DeveloperStage(plan,os.environ,pre.ROOT).run()
        print(json.dumps(staged,sort_keys=True))
    except (StageError,pre.PreflightError) as error:
        print(str(error),file=sys.stderr)
        if project:
            print("DEV_STAGE_QUARANTINED "+project,file=sys.stderr)
        raise SystemExit(1) from None
    except Exception:
        print("DEV_STAGE_FAILED",file=sys.stderr)
        if project:
            print("DEV_STAGE_QUARANTINED "+project,file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
