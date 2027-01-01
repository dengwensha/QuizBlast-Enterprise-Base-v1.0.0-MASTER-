"""Receipt-bound developer start/stop; existing exact IDs only, no adoption/rebuild.

The receipt contains identities and credential digests, never passwords. It
is evidence, not authority: every operation revalidates the trusted local
daemon, clean checkout, container labels, image, storage and network binding.
Partial/faulted targets are quarantined; no resume of failed installation.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time

from app.services.readiness_http import check_ready
from ci_tools import fresh_application_chain as proof
from ci_tools import fresh_network_handoff as handoff
from local_tools import developer_preflight as pre
from local_tools import developer_stack as stack
from local_tools.developer_backend import TCP_PROBE
from local_tools.developer_stage import StageError, ID, IMAGE, TOKEN, one, require

CREATE="--create"
START="--start"
STOP="--stop"
FIELDS={"version","status","commit","source","context","endpoint","engine","compose_version",
        "project","operation","pg","pg_image","system","services","images","dbnet","appnet",
        "volumes","ipc","port","poll","runtime_digest","app_secret_digest"}
PERSISTENCE_PROBE="""
import os, psycopg2
with psycopg2.connect(os.environ['DATABASE_URL'],connect_timeout=5) as conn:
    with conn.cursor() as c:
        c.execute("SET TRANSACTION READ ONLY")
        c.execute("SELECT (SELECT count(*) FROM public.users WHERE email='fresh-app-fixture@example.test'), (SELECT count(*) FROM public.quizzes WHERE title='Fresh V2 fixture')")
        a,b=c.fetchone()
        assert a==1 and b>=1
print("DEV_PERSISTENCE: PASS")
"""


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def record_path(value,root):
    raw=Path(value).expanduser()
    require(raw.is_absolute() and not raw.is_symlink(),"DEV_RECEIPT_PATH")
    path=raw.resolve()
    require(not path.is_relative_to(root.resolve()) and path.parent.is_dir(),"DEV_RECEIPT_OUTSIDE_SOURCE")
    return path


def args_for(args,env):
    require(len(args) in (2,3) and args[0] in (CREATE,START,STOP),"DEV_LIFECYCLE_OPT_IN")
    smoke=stack.cli([stack.CONFIRM]+([stack.SMOKE] if args[2:]==[stack.SMOKE] else []),env)
    require(len(args)==2 or (args[0]==CREATE and smoke),"DEV_LIFECYCLE_OPT_IN")
    return args[0],args[1],smoke


def valid_hex(value,pattern):
    return type(value) is str and pattern.fullmatch(value) is not None


def valid_record(r):
    require(type(r) is dict and set(r)==FIELDS and type(r["version"]) is int and r["version"]==1
            and r["status"]=="ready","DEV_RECEIPT_SCHEMA")
    require(valid_hex(r["project"],pre.PROJECT) and valid_hex(r["operation"],TOKEN)
            and valid_hex(r["commit"],re.compile("[0-9a-f]{40}"))
            and all(valid_hex(r[k],ID) for k in ("engine","pg","dbnet","appnet","runtime_digest","app_secret_digest"))
            and valid_hex(r["pg_image"],IMAGE) and valid_hex(r["system"],re.compile("[1-9][0-9]{0,19}"))
            and isinstance(r["source"],str) and isinstance(r["compose_version"],str)
            and (r["context"],r["endpoint"]) in pre.ENDPOINTS,
            "DEV_RECEIPT_IDENTITY")
    require(type(r["services"]) is dict and type(r["images"]) is dict
            and set(r["services"])==set(r["images"])==set(stack.SERVICES)
            and all(valid_hex(v,ID) for v in r["services"].values())
            and all(valid_hex(v,IMAGE) for v in r["images"].values())
            and len({r["pg"],*r["services"].values()})==5 and r["dbnet"]!=r["appnet"],
            "DEV_RECEIPT_CONTAINERS")
    names={r["project"]+"_pgdata",r["project"]+"_pgsocket"}
    require(type(r["volumes"]) is dict and set(r["volumes"])==names
            and all(type(v) is list and len(v)==3 and v[0]==k
                    and type(v[1]) is str and v[1].startswith("/")
                    and type(v[2]) is str and bool(v[2]) for k,v in r["volumes"].items())
            and len({v[1] for v in r["volumes"].values()})==2
            and type(r["ipc"]) is list and len(r["ipc"])==2
            and all(type(v) is str and bool(v) for v in r["ipc"])
            and r["ipc"][0].startswith("/")
            and r["ipc"][0] not in {v[1] for v in r["volumes"].values()}
            and type(r["port"]) is int and 1024<=r["port"]<=65535 and type(r["poll"]) is bool,
            "DEV_RECEIPT_RESOURCES")
    return r


def read_record(path):
    require(path.is_file() and path.stat().st_size<=16384,"DEV_RECEIPT_FILE")
    return valid_record(pre.json_value(path.read_text(encoding="utf-8")))


class DeveloperLifecycle(stack.DeveloperStack):
    def network_admin(self,system):
        super().network_admin(system)
        self.system_id=system

    def record(self):
        return valid_record({
            "version":1,"status":"ready","commit":self.plan["commit"],"source":str(self.root),
            "context":self.context,"endpoint":self.plan["local_endpoint"],
            "engine":self.plan["engine_fingerprint"],"compose_version":self.plan["compose_version"],
            "project":self.project,"operation":self.operation,"pg":self.pg_id,"pg_image":self.pg_image,
            "system":self.system_id,"services":self.ids,"images":self.imgs,"dbnet":self.network_id,
            "appnet":self.app_net_id,"volumes":{k:list(v) for k,v in self.volumes.items()},
            "ipc":list(self.ipc_fingerprint),"port":self.port,"poll":self.smoke,
            "runtime_digest":digest(self.runtime),"app_secret_digest":digest(self.app_secret),
        })

    @classmethod
    def restore(cls,r,env,root):
        valid_record(r)
        pre.check_environment(env)
        root=root.resolve()
        require(str(root)==r["source"],"DEV_RECEIPT_SOURCE")
        plan={"operation":"plan-only","writes":False,"project":r["project"],"commit":r["commit"],
              "context":r["context"],"local_endpoint":r["endpoint"],
              "engine_fingerprint":r["engine"],"compose_version":r["compose_version"]}
        obj=cls(plan,env,root,r["poll"])
        obj.operation=r["operation"]
        obj.pg_id,obj.pg_image,obj.system_id=r["pg"],r["pg_image"],r["system"]
        obj.pg_name=obj.project+"-network-pg"
        obj.ids,obj.imgs=dict(r["services"]),dict(r["images"])
        obj.tool_image=obj.imgs["backend"]
        obj.tags={k:obj.stack+"-"+k+":dev" for k in stack.SERVICES}
        obj.network_id,obj.app_net_id=r["dbnet"],r["appnet"]
        obj.volumes={k:tuple(v) for k,v in r["volumes"].items()}
        obj.ipc_fingerprint=tuple(r["ipc"])
        obj.port=r["port"]
        obj.engine_guard(source=True)
        require(hashlib.sha256(Path(obj.hba).read_bytes()).hexdigest()==handoff.HBA_DIGEST,"DEV_RECEIPT_HBA")
        # Recover only already-installed runtime/application values from the
        # exact owned backend. Never discover or use an admin/migrator secret.
        v=one(obj.output(("container","inspect",obj.ids["backend"])))
        cfg=v.get("Config") or {}
        labels=cfg.get("Labels") or {}
        require(v.get("Id")==obj.ids["backend"] and v.get("Image")==obj.imgs["backend"]
                and labels.get("com.docker.compose.project")==obj.stack
                and labels.get("com.docker.compose.service")=="backend"
                and all(labels.get(k)==val for k,val in obj.stack_labels().items()),"DEV_RECEIPT_BACKEND")
        raw=cfg.get("Env") or []
        require(type(raw) is list and all(type(x) is str and "=" in x for x in raw),"DEV_RECEIPT_ENV")
        values=dict(x.split("=",1) for x in raw)
        m=re.fullmatch(r"postgresql://qb_local_runtime:([0-9a-f]{64})@qb-local-db:5432/quizblast_local",
                       values.get("DATABASE_URL",""))
        app_secret=values.get("SECRET_KEY")
        require(len(raw)==len(values) and m is not None and valid_hex(app_secret,TOKEN)
                and m[1]!=app_secret and digest(m[1])==r["runtime_digest"]
                and digest(app_secret)==r["app_secret_digest"],"DEV_RECEIPT_CREDENTIAL_BINDING")
        obj.runtime,obj.app_secret=m[1],app_secret
        obj.admin=obj.migrator=obj.marker=None
        return obj

    def verify_state(self,active,pg_running):
        self.engine_guard(source=True)
        require(not active or pg_running,"DEV_LIFECYCLE_STATE")
        self.app_id=self.ids["backend"] if "backend" in active else None
        self.verify_stack(active,stopped=set(stack.SERVICES)-active,pg_running=pg_running)
        self.pg_network_check(pg_running,stopped=not pg_running)

    def system_check(self):
        raw=self.output(("container","exec","--user","postgres","--env","LC_ALL=C",self.pg_id,
                         "pg_controldata","/var/lib/postgresql/data"))
        found=re.findall(r"(?m)^Database system identifier:\s*([1-9][0-9]{0,19})\s*$",raw)
        require(found==[self.system_id],"DEV_LIFECYCLE_SYSTEM")

    def transition_id(self,cid,running):
        require(type(cid) is str and ID.fullmatch(cid) is not None
                and cid in {self.pg_id,*self.ids.values()},"DEV_LIFECYCLE_ID")
        # The Docker CLI's presentation output is not an identity receipt.
        # A successful exit alone is also insufficient: independently inspect
        # the same full immutable ID and require the intended actual state.
        args=("container","start",cid) if running else ("container","stop","--time","10",cid)
        self.command(args,timeout=35 if running else 20)
        observed=one(self.output(("container","inspect",cid)))
        state=observed.get("State") or {}
        require(observed.get("Id")==cid and state.get("Running") is running
                and state.get("Status")==("running" if running else "exited")
                and not state.get("Restarting"),
                "DEV_LIFECYCLE_START_STATE" if running else "DEV_LIFECYCLE_STOP_STATE")
        # Caller immediately verifies full labels, image, network, volume,
        # restart and exit-policy bindings; no success on partial observations.

    def stop_id(self,cid):
        self.transition_id(cid,False)

    def start_id(self,cid):
        self.transition_id(cid,True)

    def stop(self):
        active=set(stack.SERVICES)
        self.verify_state(active,True)
        self.system_check()
        for service in ("frontend","backend","redis","pptx"):
            self.stop_id(self.ids[service])
            active.remove(service)
            self.verify_state(active,True)
        self.stop_id(self.pg_id)
        self.verify_state(set(),False)

    def dependency_proof(self):
        for _ in range(30):
            r=self.command(("container","exec",self.ids["backend"],"python","-B","-m",
                            "app.services.readiness_http","--port","8000"),ok=False)
            if r.returncode==0:break
            time.sleep(1)
        else:raise StageError("DEV_LIFECYCLE_DIRECT_READY")
        require(self.output(("container","exec",self.ids["backend"],"python","-B","-c",TCP_PROBE),timeout=40)
                =="DEV_TCP_POLICY: PASS","DEV_LIFECYCLE_TCP")
        require(self.output(("container","exec",self.ids["redis"],"redis-cli","PING"))=="PONG","DEV_LIFECYCLE_REDIS")
        for _ in range(20):
            r=self.command(("container","exec",self.ids["backend"],"python","-c",
                "import os,stat; assert stat.S_ISSOCK(os.stat('/ipc/pptx.sock').st_mode)"),ok=False)
            if r.returncode==0:break
            time.sleep(0.5)
        else:raise StageError("DEV_LIFECYCLE_PPTX")
        if self.smoke:
            require(self.output(("container","exec",self.ids["backend"],"python","-B","-c",
                    PERSISTENCE_PROBE),timeout=20)=="DEV_PERSISTENCE: PASS","DEV_LIFECYCLE_PERSISTENCE")

    def start(self):
        active=set()
        self.verify_state(active,False)
        # No creation, build, schema mutation, credential rotation or adoption.
        # A fixed port conflict fails, never falls back to a public binding.
        self.start_id(self.pg_id)
        self.verify_state(active,True)
        self.system_check()
        for service in ("redis","pptx","backend"):
            self.start_id(self.ids[service])
            active.add(service)
            self.verify_state(active,True)
        self.dependency_proof()
        try:
            self.verify_state(active,True)
            self.start_id(self.ids["frontend"])
            active.add("frontend")
            self.verify_state(active,True)
            for _ in range(30):
                if check_ready(self.port,proxy=True):break
                time.sleep(1)
            else:raise StageError("DEV_LIFECYCLE_PROXY_READY")
            require(proof.request(self.port,"GET","/release-features")=={"poll_enabled":self.smoke},
                    "DEV_LIFECYCLE_FLAG")
            self.verify_state(active,True)
            self.system_check()
        except Exception:
            self.quarantine_frontend()
            raise

    def public_result(self,status):
        return {"status":status,"project":self.project,"commit":self.plan["commit"],
                "postgres_container_id":self.pg_id,"containers":self.ids,
                "frontend_url":"http://127.0.0.1:"+str(self.port),
                "poll_enabled":self.smoke,"persistence_verified":status=="started" and self.smoke}


def main():
    project=None
    try:
        mode,value,smoke=args_for(sys.argv[1:],os.environ)
        path=record_path(value,pre.ROOT)
        if mode==CREATE:
            plan=pre.plan([pre.CONFIRM],os.environ)
            project=plan["project"]
            # Reserve a new receipt; a crash/partial creation leaves an invalid
            # pending receipt, never a reusable or automatically repaired target.
            with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"w",encoding="utf-8") as fp:
                fp.write('{"status":"pending"}\n');fp.flush();os.fsync(fp.fileno())
                obj=DeveloperLifecycle(plan,os.environ,pre.ROOT,smoke)
                try:
                    obj.run()
                    record=obj.record()
                    fp.seek(0);fp.truncate();json.dump(record,fp,sort_keys=True);fp.write("\n")
                    fp.flush();os.fsync(fp.fileno())
                except Exception:
                    obj.quarantine_frontend()
                    raise
            print(json.dumps(obj.public_result("created"),sort_keys=True))
        else:
            r=read_record(path)
            project=r["project"]
            obj=DeveloperLifecycle.restore(r,os.environ,pre.ROOT)
            if mode==STOP:
                obj.stop();status="stopped"
            else:
                obj.start();status="started"
            print(json.dumps(obj.public_result(status),sort_keys=True))
    except (StageError,pre.PreflightError) as error:
        print(str(error),file=sys.stderr)
        if project:print("DEV_LIFECYCLE_QUARANTINED "+project,file=sys.stderr)
        raise SystemExit(1) from None
    except Exception:
        print("DEV_LIFECYCLE_FAILED",file=sys.stderr)
        if project:print("DEV_LIFECYCLE_QUARANTINED "+project,file=sys.stderr)
        raise SystemExit(1) from None


if __name__=="__main__":
    main()
