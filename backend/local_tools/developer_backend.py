"""One-shot developer V2 activation and private backend readiness.

No adoption of previous stage, public port, frontend, Compose, or resume.
The separate hosted fixture retains its original admission gate.
"""
import hashlib
import json
import os
from pathlib import Path
import sys
import time

from ci_tools import fresh_runtime_activation as activation
from ci_tools import fresh_network_handoff as handoff
from local_tools import developer_preflight as pre
from local_tools.developer_stage import (
    DeveloperStage, StageError, check_container, labels, label_args, new_secret, one, require, ID,
)

CONFIRM = "--verify-fresh-developer-backend"
ADMIN_SQL = "\\getenv expected_system QB_FRESH_SYSTEM\n" + handoff.ADMIN_SQL
BACKEND_CMD = ["uvicorn","app.main:app","--host","0.0.0.0","--port","8000",
               "--no-proxy-headers","--no-access-log"]
TCP_PROBE = """
import os
import psycopg2
from urllib.parse import urlsplit
url=urlsplit(os.environ['DATABASE_URL'])
assert (url.hostname,url.port,url.username,url.path)==('qb-local-db',5432,'qb_local_runtime','/quizblast_local')
with psycopg2.connect(os.environ['DATABASE_URL'],connect_timeout=5) as conn:
    with conn.cursor() as c:
        c.execute("SELECT current_database(),current_user,session_user,inet_server_addr() IS NOT NULL,inet_client_addr() IS NOT NULL,(SELECT array_agg(version_num::text) FROM qb_migration.alembic_version)")
        assert c.fetchone()==('quizblast_local','qb_local_runtime','qb_local_runtime',True,True,['0002_runtime_lock_columns'])
for role,db in [('postgres','quizblast_local'),('qb_local_migrator','quizblast_local'),('qb_local_runtime','postgres')]:
    try:
        with psycopg2.connect(host=url.hostname,port=url.port,user=role,dbname=db,password=url.password,connect_timeout=5):
            raise RuntimeError('Forbidden TCP identity')
    except psycopg2.OperationalError as error:
        assert 'pg_hba.conf rejects connection' in str(error)
print('DEV_TCP_POLICY: PASS')
"""


def check_network(value, net_id, name, expected_labels, allowed):
    require(value.get("Id")==net_id and value.get("Name")==name
            and value.get("Driver")=="bridge" and value.get("Scope")=="local"
            and value.get("Internal") is True and value.get("Labels")==expected_labels
            and set((value.get("Containers") or {}).keys())==set(allowed), "DEV_PRIVATE_NETWORK")


class DeveloperBackend(DeveloperStage):
    def __init__(self, plan, env, root):
        super().__init__(plan,env,root)
        self.network_name=self.project+"-dbnet"
        self.network_id=None
        self.app_id=None
        self.app_name=self.project+"-backend"
        self.hba=str((root/"backend/ci_tools/fresh_runtime.pg_hba.conf").resolve())
        self.app_secret=new_secret()
        require(self.app_secret not in {self.operation,self.admin,self.migrator,self.runtime,self.marker},
                "DEV_SECRET_COLLISION")

    def socket_sql(self, role, sql, env, *, ok=True):
        require((role,sql) in (("postgres",activation._ACTIVATE_SQL),
            ("postgres",ADMIN_SQL),("qb_local_runtime",activation._RUNTIME_SQL),
            ("qb_local_runtime",activation._DENY_SQL)), "DEV_ACTIVATION_SQL")
        expected=({"PGPASSWORD","QB_FRESH_SYSTEM","QB_FRESH_RUNTIME"} if sql==activation._ACTIVATE_SQL
                  else {"PGPASSWORD","QB_FRESH_SYSTEM"} if sql==ADMIN_SQL else {"PGPASSWORD"})
        require(set(env)==expected, "DEV_ACTIVATION_ENV")
        argv=["container","exec","-i","--user","postgres","--env","LC_ALL=C"]
        for key in sorted(env):
            argv.extend(("--env",key))
        argv.extend((self.pg_id,"psql","-X","-w","-qAt","-v","ON_ERROR_STOP=1",
                     "-h","/var/run/postgresql","-p","5432","-U",role,"-d","quizblast_local","-f","-"))
        return self.command(tuple(argv),secret_env=env,sql=sql,ok=ok)

    def activate(self, system):
        self.engine_guard(source=True)
        self.binding(True)
        require(self.admin_identity()==system, "DEV_ACTIVATION_IDENTITY")
        self.runtime_denied()
        password=new_secret()
        require(password not in {self.admin,self.runtime,self.migrator,self.marker,self.operation,self.app_secret},
                "DEV_SECRET_COLLISION")
        result=self.socket_sql("postgres",activation._ACTIVATE_SQL,
            {"PGPASSWORD":self.admin,"QB_FRESH_SYSTEM":system,"QB_FRESH_RUNTIME":password})
        require(result.stdout.splitlines()==["FRESH_RUNTIME_ACTIVATED"], "DEV_ACTIVATION_NOT_COMMITTED")
        self.runtime=password
        good=self.socket_sql("qb_local_runtime",activation._RUNTIME_SQL,{"PGPASSWORD":password})
        require(good.stdout.strip()=="t","DEV_ACTIVATION_RUNTIME")
        for sql,cred,msg in ((activation._RUNTIME_SQL,"0"*64,"password authentication failed"),
                (activation._DENY_SQL,password,"permission denied for table alembic_version")):
            bad=self.socket_sql("qb_local_runtime",sql,{"PGPASSWORD":cred},ok=False)
            require(bad.returncode!=0 and not bad.stdout.strip() and msg in bad.stderr,"DEV_ACTIVATION_DENIAL")
        good=self.socket_sql("qb_local_runtime",activation._RUNTIME_SQL,{"PGPASSWORD":password})
        require(good.stdout.strip()=="t","DEV_ACTIVATION_RUNTIME_CHANGED")
        self.binding(True)

    def network_check(self, allowed):
        require(self.network_id is not None and ID.fullmatch(self.network_id) is not None,"DEV_NETWORK_ID")
        value=one(self.output(("network","inspect",self.network_id)))
        check_network(value,self.network_id,self.network_name,labels(self.project,self.operation,"dbnet"),allowed)

    def pg_network_check(self, running, stopped=False):
        self.engine_guard()
        self.verify_allocations(self.pg_id)
        self.network_check({self.pg_id} | ({self.app_id} if self.app_id else set()) if running else set())
        mounts=self.pg_mounts() | {handoff.HBA_DEST:("bind",None,self.hba,False)}
        v=one(self.output(("container","inspect",self.pg_id)))
        check_container(v,self.pg_id,self.pg_name,self.pg_image,labels(self.project,self.operation,"network-pg"),
                        mounts,running,network=(self.network_id,self.network_name),stopped=stopped)
        cfg=v["Config"]
        require(cfg.get("Entrypoint")==["postgres"] and cfg.get("User")=="postgres"
                and cfg.get("Cmd")==list(handoff.PG_CMD)
                and not any(k.split("=",1)[0] in {"POSTGRES_PASSWORD","QB_LOCAL_MIGRATOR_PASSWORD",
                    "QB_LOCAL_RUNTIME_PASSWORD","QB_FRESH_RUNTIME","DATABASE_URL"} for k in cfg.get("Env") or []),
                "DEV_NETWORK_PG_NO_INIT")

    def network_handoff(self, system):
        self.engine_guard(source=True)
        require(not any(ch in self.hba for ch in ",\r\n") and
                hashlib.sha256(Path(self.hba).read_bytes()).hexdigest()==handoff.HBA_DIGEST,
                "DEV_HBA_INTEGRITY")
        self.binding(True)
        require(self.admin_identity()==system, "DEV_HANDOFF_SYSTEM")
        old=self.pg_id
        self.command(("container","stop","--time","10",old),timeout=20)
        self.engine_guard()
        self.verify_allocations(old)
        v=one(self.output(("container","inspect",old)))
        check_container(v,old,self.pg_name,self.pg_image,labels(self.project,self.operation,"postgres"),
                        self.pg_mounts(),False,stopped=True)
        self.invocation(v,False)
        self.command(("container","rm",old))
        self.pg_id=None
        self.verify_allocations()
        self.engine_guard(source=True)
        observed=self.output(("network","ls","--format","{{.Name}}"))
        require(self.network_name not in observed.splitlines(),"DEV_NETWORK_COLLISION")
        self.network_id=self.output(("network","create","--driver","bridge","--internal",
            *label_args(labels(self.project,self.operation,"dbnet")),self.network_name))
        self.network_check(set())
        self.pg_name=self.project+"-network-pg"
        self.pg_id=self.output(("container","create","--pull=never","--name",self.pg_name,
            "--network",self.network_id,"--network-alias","qb-local-db",
            *label_args(labels(self.project,self.operation,"network-pg")),
            "--mount","type=volume,source="+self.data+",target=/var/lib/postgresql/data,volume-nocopy",
            "--mount","type=volume,source="+self.socket+",target=/var/run/postgresql,volume-nocopy",
            "--mount","type=bind,source="+self.hba+",target="+handoff.HBA_DEST+",readonly",
            "--user","postgres","--entrypoint","postgres",self.pg_image,*handoff.PG_CMD))
        require(ID.fullmatch(self.pg_id) is not None,"DEV_NETWORK_PG_ID")
        self.pg_network_check(False)
        require(self.output(("container","start",self.pg_id))==self.pg_id,"DEV_NETWORK_PG_START")
        self.pg_network_check(True)
        self.network_admin(system)

    def network_admin(self, system):
        for _ in range(30):
            good=self.socket_sql("postgres",ADMIN_SQL,{"PGPASSWORD":self.admin,"QB_FRESH_SYSTEM":system},ok=False)
            if good.returncode==0:
                require(good.stdout.strip()=="t","DEV_NETWORK_ADMIN_IDENTITY")
                return
            time.sleep(1)
        raise StageError("DEV_NETWORK_DB_NOT_READY")

    def app_environment(self):
        return {"DATABASE_URL":"postgresql://qb_local_runtime:"+self.runtime+"@qb-local-db:5432/quizblast_local",
                "SECRET_KEY":self.app_secret,"QB_DATABASE_SECURITY_MODE":"versioned",
                "QB_PUBLISH_INITIAL_CONTENT":"0","QB_POLL_ENABLED":"0"}

    def app_check(self,running):
        v=one(self.output(("container","inspect",self.app_id)))
        check_container(v,self.app_id,self.app_name,self.tool_image,labels(self.project,self.operation,"backend"),
                        {},running,network=(self.network_id,self.network_name))
        cfg=v["Config"]
        require(cfg.get("Cmd")==BACKEND_CMD and not cfg.get("Entrypoint"),"DEV_BACKEND_COMMAND")
        raw=cfg.get("Env")
        require(type(raw) is list and all(type(x) is str and "=" in x for x in raw),"DEV_BACKEND_ENV")
        env=dict(x.split("=",1) for x in raw)
        expected=self.app_environment()
        require(len(raw)==len(env) and all(env.get(k)==v for k,v in expected.items())
                and not any(k not in expected and (k.startswith(("QB_","PG","POSTGRES","DATABASE","MIGRATION","SCHEMA_"))
                        or k in {"GITHUB_ACTIONS","RUNNER_ENVIRONMENT","DOCKER_HOST"}) for k in env),
                "DEV_BACKEND_ENV")

    def start_backend(self,system):
        self.engine_guard(source=True)
        self.pg_network_check(True)
        env=self.app_environment()
        self.app_id=self.output(("container","create","--pull=never","--name",self.app_name,
            "--network",self.network_id,*label_args(labels(self.project,self.operation,"backend")),
            "--env","DATABASE_URL","--env","SECRET_KEY","--env","QB_DATABASE_SECURITY_MODE=versioned",
            "--env","QB_PUBLISH_INITIAL_CONTENT=0","--env","QB_POLL_ENABLED=0",self.tool_image,*BACKEND_CMD),
            secret_env={"DATABASE_URL":env["DATABASE_URL"],"SECRET_KEY":env["SECRET_KEY"]})
        require(ID.fullmatch(self.app_id) is not None,"DEV_BACKEND_ID")
        self.app_check(False)
        self.network_check({self.pg_id})
        self.verify_allocations(self.pg_id)
        require(self.output(("container","start",self.app_id))==self.app_id,"DEV_BACKEND_START")
        self.pg_network_check(True)
        self.app_check(True)
        for _ in range(30):
            result=self.command(("container","exec",self.app_id,"python","-B","-m",
                "app.services.readiness_http","--port","8000"),ok=False)
            if result.returncode==0:
                break
            time.sleep(1)
        else:
            raise StageError("DEV_BACKEND_NOT_READY")
        require(self.output(("container","exec",self.app_id,"python","-B","-c",TCP_PROBE),timeout=40)
                =="DEV_TCP_POLICY: PASS","DEV_BACKEND_TCP")
        self.app_check(True)
        self.pg_network_check(True)
        self.network_admin(system)

    def run(self):
        # Recreate fresh target in this invocation; never adopt S02 receipts.
        self.images()
        self.allocate()
        self.create_pg()
        system=self.admin_identity()
        self.provision(system)
        self.install(system)
        self.activate(system)
        self.network_handoff(system)
        self.start_backend(system)
        return {"status":"private-backend-ready","project":self.project,"commit":self.plan["commit"],
                "postgres_container_id":self.pg_id,"backend_container_id":self.app_id,
                "network_id":self.network_id,"runtime_login":True,"application_started":True,
                "frontend_started":False,"published_ports":False,"resume_supported":False}


def main():
    project=None
    try:
        require(sys.argv[1:]==[CONFIRM],"DEV_BACKEND_OPT_IN_REQUIRED")
        plan=pre.plan([pre.CONFIRM],os.environ)
        project=plan["project"]
        print(json.dumps(DeveloperBackend(plan,os.environ,pre.ROOT).run(),sort_keys=True))
    except (StageError,pre.PreflightError) as error:
        print(str(error),file=sys.stderr)
        if project:
            print("DEV_BACKEND_QUARANTINED "+project,file=sys.stderr)
        raise SystemExit(1) from None
    except Exception:
        print("DEV_BACKEND_FAILED",file=sys.stderr)
        if project:
            print("DEV_BACKEND_QUARANTINED "+project,file=sys.stderr)
        raise SystemExit(1) from None


if __name__=="__main__":
    main()
