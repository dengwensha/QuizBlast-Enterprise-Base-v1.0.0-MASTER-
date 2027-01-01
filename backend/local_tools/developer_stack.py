"""Explicit fresh developer Compose stack. No adoption, deployment, or resume."""
from contextlib import redirect_stdout
import json
import os
import socket
import sys
import time

from app.services.readiness_http import check_ready
from ci_tools import fresh_application_chain as proof
from local_tools import developer_preflight as pre
from local_tools.developer_backend import DeveloperBackend, TCP_PROBE, BACKEND_CMD
from local_tools.developer_stage import StageError, require, one, ID, IMAGE, source_matches

CONFIRM="--verify-fresh-developer-stack"
SMOKE="--smoke-poll"
SERVICES=("backend","frontend","redis","pptx")


def cli(args,env):
    require(list(args) in ([CONFIRM],[CONFIRM,SMOKE]),"DEV_STACK_OPT_IN_REQUIRED")
    require(not any(k.upper().startswith(("QB_DEV_","COMPOSE_")) for k in env),"DEV_STACK_ENV_OVERRIDE")
    return list(args)==[CONFIRM,SMOKE]


def port_binding(port):
    return {"80/tcp":[{"HostIp":"127.0.0.1","HostPort":str(port)}]}


def check_config(config, project, network, expected, tags, port, labels):
    services=config.get("services",{})
    require(set(services)==set(SERVICES) and set(config.get("volumes",{}))=={"pptx_ipc"}
            and set(config.get("networks",{}))=={"app","verified_db"}
            and config.get("name")==project,"DEV_STACK_CONFIG")
    b,f,r,p=(services[k] for k in SERVICES)
    require(all(s.get("image")==tags[k] and s.get("labels")==labels and s.get("restart")=="no"
                and not any(s.get(x) for x in ("build","privileged","secrets","env_file","devices","cap_add"))
                for k,s in services.items()),"DEV_STACK_CONFIG_POLICY")
    require(b.get("environment")==expected and not any(s.get("environment") for s in (f,r,p))
            and set(b.get("networks",{}))=={"app","verified_db"}
            and set(f.get("networks",{}))==set(r.get("networks",{}))=={"app"}
            and p.get("network_mode")=="none"
            and not any(s.get("ports") for s in (b,r,p))
            and f.get("depends_on",{}).get("backend",{}).get("condition")=="service_healthy"
            and b.get("healthcheck",{}).get("test")==["CMD","python","-m","app.services.readiness_http","--port","8000"]
            and p.get("read_only") is True and set(p.get("cap_drop",[]))=={"ALL"},
            "DEV_STACK_CONFIG_SECURITY")
    ports=f.get("ports",[])
    require(len(ports)==1 and ports[0].get("host_ip")=="127.0.0.1"
            and str(ports[0].get("published"))==str(port) and ports[0].get("target")==80
            and ports[0].get("protocol","tcp")=="tcp","DEV_STACK_CONFIG_PORT")
    networks=config["networks"]
    require(networks["verified_db"].get("external") is True and networks["verified_db"].get("name")==network
            and networks["app"].get("name")==project+"_app" and not networks["app"].get("external")
            and networks["app"].get("labels")==labels
            and config["volumes"]["pptx_ipc"].get("name")==project+"_pptx_ipc"
            and config["volumes"]["pptx_ipc"].get("labels")==labels
            and not config["volumes"]["pptx_ipc"].get("external"),"DEV_STACK_CONFIG_RESOURCES")


class DeveloperStack(DeveloperBackend):
    def __init__(self,plan,env,root,smoke=False):
        super().__init__(plan,env,root)
        self.smoke=smoke
        self.stack=self.project+"-app"
        self.app_net=self.stack+"_app"
        self.ipc=self.stack+"_pptx_ipc"
        self.compose_file=root/"docker-compose.developer.yml"
        self.env_file=root/"deploy/developer-empty.env"
        self.ids={}
        self.imgs={}
        self.tags={}
        self.port=None
        self.app_net_id=None
        self.ipc_fingerprint=None

    def stack_labels(self):
        return {"com.quizblast.dev.project":self.project,"com.quizblast.dev.operation":self.operation}

    def app_environment(self):
        return super().app_environment() | {"QB_POLL_ENABLED":"1" if self.smoke else "0"}

    def compose(self,*args,timeout=35):
        expected=self.app_environment()
        env={"QB_DEV_"+k.upper()+"_IMAGE":v for k,v in self.tags.items()}
        env.update(QB_DEV_RUNTIME_URL=expected["DATABASE_URL"],QB_DEV_APP_SECRET=expected["SECRET_KEY"],
                   QB_DEV_POLL=expected["QB_POLL_ENABLED"],QB_DEV_HTTP_PORT=str(self.port),
                   QB_DEV_DB_NETWORK=self.network_name,QB_DEV_PROJECT=self.project,QB_DEV_OPERATION=self.operation)
        return self.output(("compose","--project-name",self.stack,"--project-directory",str(self.root),
                           "--env-file",str(self.env_file),"-f",str(self.compose_file),*args),
                           secret_env=env,timeout=timeout)

    def prepare_images(self):
        self.engine_guard(source=True)
        self.imgs={"backend":self.tool_image}
        for service,context in (("frontend","frontend"),("pptx","deploy/pptx")):
            image=self.output(("build","--quiet",str(self.root/context)),timeout=900)
            require(IMAGE.fullmatch(image) is not None,"DEV_STACK_IMAGE")
            self.imgs[service]=image
        self.command(("pull","redis:7"),timeout=300)
        redis=one(self.output(("image","inspect","redis:7")))
        require(any(x.startswith(("redis@sha256:","docker.io/library/redis@sha256:"))
                    for x in redis.get("RepoDigests") or []),"DEV_STACK_REDIS_IMAGE")
        self.imgs["redis"]=redis.get("Id")
        for service,image in self.imgs.items():
            require(type(image) is str and IMAGE.fullmatch(image) is not None,"DEV_STACK_IMAGE")
            tag=self.stack+"-"+service+":dev"
            require(self.command(("image","inspect",tag),ok=False).returncode!=0,"DEV_STACK_TAG_EXISTS")
            self.command(("image","tag",image,tag))
            require(self.output(("image","inspect","--format","{{.Id}}",tag))==image,"DEV_STACK_IMAGE_CHANGED")
            self.tags[service]=tag

    def stack_absent(self):
        # Restrict checks to the new Compose project; existing DB is separately bound.
        for kind,args in (("container",("ls","--all")),("network",("ls",)),("volume",("ls",))):
            require(not self.output((kind,*args,"--filter","label=com.docker.compose.project="+self.stack,
                                     "--format","{{.ID}}" if kind!="volume" else "{{.Name}}")),"DEV_STACK_EXISTS")
        for kind,name in (("network",self.app_net),("volume",self.ipc)):
            names=self.output((kind,"ls","--format","{{.Name}}")).splitlines()
            require(name not in names,"DEV_STACK_RESOURCE_EXISTS")

    def get_ids(self):
        ids={k:self.compose("ps","--all","--quiet",k) for k in SERVICES}
        require(all(ID.fullmatch(v) is not None for v in ids.values()) and len(set(ids.values()))==4,
                "DEV_STACK_CONTAINER_IDS")
        return ids

    def check_resources(self,active,pg_running=True):
        n=one(self.output(("network","inspect",self.app_net_id or self.app_net)))
        labels=n.get("Labels") or {}
        require(n.get("Name")==self.app_net and n.get("Driver")=="bridge" and n.get("Scope")=="local"
                and n.get("Internal") is False and labels.get("com.docker.compose.project")==self.stack
                and labels.get("com.docker.compose.network")=="app"
                and all(labels.get(k)==v for k,v in self.stack_labels().items())
                and ID.fullmatch(n.get("Id","")) is not None
                and (self.app_net_id is None or n["Id"]==self.app_net_id)
                and set((n.get("Containers") or {}).keys())==
                    {self.ids[k] for k in active if k!="pptx"},"DEV_STACK_APP_NETWORK")
        self.app_net_id=n["Id"]
        volume=one(self.output(("volume","inspect",self.ipc)))
        labels=volume.get("Labels") or {}
        require(volume.get("Name")==self.ipc and volume.get("Driver")=="local" and volume.get("Scope")=="local"
                and not volume.get("Options") and labels.get("com.docker.compose.project")==self.stack
                and labels.get("com.docker.compose.volume")=="pptx_ipc"
                and all(labels.get(k)==v for k,v in self.stack_labels().items())
                and isinstance(volume.get("Mountpoint"),str) and volume["Mountpoint"].startswith("/")
                and isinstance(volume.get("CreatedAt"),str),"DEV_STACK_IPC_VOLUME")
        fp=(volume["Mountpoint"],volume["CreatedAt"])
        require(self.ipc_fingerprint is None or self.ipc_fingerprint==fp,"DEV_STACK_IPC_CHANGED")
        self.ipc_fingerprint=fp
        require(self.consumers(self.ipc)=={self.ids["backend"],self.ids["pptx"]},"DEV_STACK_IPC_CONSUMERS")
        self.verify_allocations(self.pg_id)
        self.network_check(({self.pg_id} if pg_running else set())|({self.ids["backend"]} if "backend" in active else set()))

    def check_service(self,k,running,stopped=False):
        cid=self.ids[k]
        c=one(self.output(("container","inspect",cid)))
        cfg,host,state,net=(c[z] for z in ("Config","HostConfig","State","NetworkSettings"))
        labels=cfg.get("Labels") or {}
        require(c.get("Id")==cid and c.get("Image")==self.imgs[k]
                and labels.get("com.docker.compose.project")==self.stack
                and labels.get("com.docker.compose.service")==k
                and all(labels.get(n)==v for n,v in self.stack_labels().items())
                and state.get("Running") is running and state.get("Status")==("running" if running else "exited" if stopped else "created")
                and not state.get("Restarting") and c.get("RestartCount")==0,"DEV_STACK_SERVICE_IDENTITY")
        if stopped:
            require(not state.get("OOMKilled") and state.get("ExitCode") in ((0,143,137) if k=="pptx" else (0,143)),
                    "DEV_STACK_STOP_EXIT")
        require(not host.get("Privileged") and not host.get("PublishAllPorts") and not host.get("CapAdd")
                and not host.get("Devices") and not host.get("VolumesFrom") and host.get("PidMode")!="host"
                and host.get("IpcMode")!="host" and (host.get("RestartPolicy") or {}).get("Name") in ("no",""),
                "DEV_STACK_SERVICE_POLICY")
        allowed={"backend":{self.app_net,self.network_name},"frontend":{self.app_net},
                 "redis":{self.app_net},"pptx":{"none"}}[k]
        observed=net.get("Networks") or {}
        require(set(observed)<=allowed and (not running or k=="pptx" or set(observed)==allowed),
                "DEV_STACK_SERVICE_NETWORK")
        if running and k!="pptx":
            require(all(v.get("NetworkID")== (self.network_id if name==self.network_name else self.app_net_id)
                        for name,v in observed.items()),"DEV_STACK_SERVICE_NETWORK_ID")
        if k=="frontend":
            require(host.get("PortBindings")==port_binding(self.port)
                    and (not running or net.get("Ports")==port_binding(self.port)),"DEV_STACK_FRONTEND_PORT")
        else:
            require(not host.get("PortBindings") and not any((net.get("Ports") or {}).values()),
                    "DEV_STACK_UNEXPECTED_PORT")
        mounts={m["Destination"]:m for m in c.get("Mounts") or []}
        require(len(mounts)==len(c.get("Mounts") or []),"DEV_STACK_MOUNT_DUPLICATE")
        if k in ("backend","pptx"):
            m=mounts.get("/ipc",{})
            require(m.get("Type")=="volume" and m.get("Name")==self.ipc and m.get("Driver")=="local"
                    and m.get("Source")==self.ipc_fingerprint[0] and m.get("RW") is (k=="pptx"),
                    "DEV_STACK_IPC_MOUNT")
        if k=="backend":
            require(set(mounts)=={"/ipc"} and cfg.get("Cmd")==BACKEND_CMD,"DEV_STACK_BACKEND_MOUNTS")
        elif k=="pptx":
            f=mounts.get("/usr/local/share/fonts/qb-aptos",{})
            require(set(mounts) in ({"/ipc","/usr/local/share/fonts/qb-aptos"},
                                    {"/ipc","/usr/local/share/fonts/qb-aptos","/tmp"})
                    and f.get("Type")=="bind" and source_matches(f.get("Source"),str(self.root/"deploy/local-fonts"))
                    and f.get("RW") is False and ("/tmp" not in mounts or mounts["/tmp"].get("Type")=="tmpfs")
                    and host.get("ReadonlyRootfs") is True and set(host.get("CapDrop") or []) in ({"ALL"},{"all"})
                    and "no-new-privileges" in ":".join(host.get("SecurityOpt") or [])
                    and host.get("NetworkMode")=="none","DEV_STACK_PPTX_POLICY")
        else:
            # Redis image declares /data anonymously; reject any bind or external named volume.
            require(not mounts or k=="redis" and set(mounts)=={"/data"}
                    and mounts["/data"].get("Type")=="volume" and ID.fullmatch(mounts["/data"].get("Name",""))
                    is not None,"DEV_STACK_EXTRA_MOUNT")
        raw=cfg.get("Env") or []
        env=dict(x.split("=",1) for x in raw)
        expected=self.app_environment() if k=="backend" else {}
        require(len(env)==len(raw) and all(env.get(n)==v for n,v in expected.items())
                and not any(n not in expected and (n.startswith(("QB_","PG","POSTGRES","DATABASE","MIGRATION","SCHEMA_"))
                        or n in {"SECRET_KEY","GITHUB_ACTIONS","RUNNER_ENVIRONMENT","DOCKER_HOST"}) for n in env),
                "DEV_STACK_SERVICE_ENV")

    def verify_stack(self,active,stopped=None,pg_running=True):
        self.engine_guard()
        require(self.get_ids()==self.ids,"DEV_STACK_ID_CHANGED")
        self.check_resources(active,pg_running)
        for k in SERVICES:
            self.check_service(k,k in active,stopped=k in (stopped or set()))

    def start_stack(self,system):
        self.prepare_images()
        self.engine_guard(source=True)
        self.pg_network_check(True)
        self.stack_absent()
        require(self.compose_file.is_file() and self.env_file.read_text().strip().startswith("#")
                and all(not l.strip() or l.strip().startswith("#") for l in self.env_file.read_text().splitlines()),
                "DEV_STACK_SOURCE")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            self.port=sock.getsockname()[1]
        check_config(pre.json_value(self.compose("config","--format","json")),self.stack,self.network_name,
                     self.app_environment(),self.tags,self.port,self.stack_labels())
        self.compose("create","--no-build","--pull","never",timeout=90)
        self.ids=self.get_ids()
        self.verify_stack(set())
        # Start dependencies/backend first; frontend remains unstarted until
        # exact direct readiness, network, mount and role proof.
        core={"redis","pptx","backend"}
        self.compose("up","-d","--no-build","--pull","never","--no-recreate","--wait",
                     "--wait-timeout","60","redis","pptx","backend",timeout=85)
        self.app_id=self.ids["backend"]
        self.verify_stack(core)
        self.pg_network_check(True)
        require(self.output(("container","exec",self.app_id,"python","-B","-m",
                             "app.services.readiness_http","--port","8000"))=="","DEV_STACK_DIRECT_READY")
        require(self.output(("container","exec",self.app_id,"python","-B","-c",TCP_PROBE),timeout=40)
                =="DEV_TCP_POLICY: PASS","DEV_STACK_TCP")
        require(self.output(("container","exec",self.ids["redis"],"redis-cli","PING"))=="PONG","DEV_STACK_REDIS")
        for _ in range(20):
            r=self.command(("container","exec",self.app_id,"python","-c",
                "import os,stat; assert stat.S_ISSOCK(os.stat('/ipc/pptx.sock').st_mode)"),ok=False)
            if r.returncode==0:break
            time.sleep(0.5)
        else:raise StageError("DEV_STACK_PPTX_SOCKET")
        self.engine_guard(source=True)
        self.verify_stack(core)
        self.compose("up","-d","--no-deps","--no-build","--pull","never","--no-recreate","frontend",timeout=40)
        self.verify_stack(set(SERVICES))
        for _ in range(30):
            if check_ready(self.port,proxy=True):break
            time.sleep(1)
        else:raise StageError("DEV_STACK_PROXY_READY")
        require(proof.request(self.port,"GET","/release-features")=={"poll_enabled":self.smoke},
                "DEV_STACK_FEATURE_FLAG")
        if self.smoke:
            with redirect_stdout(sys.stderr):
                poll,event,token=proof.smoke(self.port)
                proof.poll_lifecycle(self.port,poll,token)
                proof.event_lifecycle(self.port,event,token)
            require(self.output(("container","exec",self.app_id,"python","-m",
                    "app.tests.test_game_flow_manual"),timeout=120)=="Host/player/display game flow passed.",
                    "DEV_STACK_QUIZ_FLOW")
        require(check_ready(self.port,proxy=True),"DEV_STACK_POST_SMOKE_READY")
        self.verify_stack(set(SERVICES))
        self.pg_network_check(True)
        self.network_admin(system)

    def quarantine_frontend(self):
        # Stop only the independently re-observed owned frontend if a later
        # readiness or smoke gate fails. No deletion or broad Compose down.
        cid=self.ids.get("frontend")
        if cid is None or ID.fullmatch(cid) is None:
            return
        try:
            self.engine_guard()
            v=one(self.output(("container","inspect",cid)))
            cfg=v.get("Config") or {}
            labels=cfg.get("Labels") or {}
            require(v.get("Id")==cid and v.get("Image")==self.imgs.get("frontend")
                    and labels.get("com.docker.compose.project")==self.stack
                    and labels.get("com.docker.compose.service")=="frontend"
                    and all(labels.get(k)==val for k,val in self.stack_labels().items()),
                    "DEV_STACK_QUARANTINE_ID")
            if (v.get("State") or {}).get("Running") is True:
                self.command(("container","stop","--time","10",cid),timeout=20)
                require(one(self.output(("container","inspect",cid)))["State"]["Running"] is False,
                        "DEV_STACK_QUARANTINE_STOP")
        except Exception:
            print("DEV_STACK_FRONTEND_STOP_UNVERIFIED",file=sys.stderr)

    def run(self):
        self.images()
        self.allocate()
        self.create_pg()
        system=self.admin_identity()
        self.provision(system)
        self.install(system)
        self.activate(system)
        self.network_handoff(system)
        try:
            self.start_stack(system)
        except Exception:
            self.quarantine_frontend()
            raise
        return {"status":"developer-stack-ready","project":self.project,"commit":self.plan["commit"],
                "postgres_container_id":self.pg_id,"containers":self.ids,"network_id":self.network_id,
                "http_port":self.port,"frontend_url":"http://127.0.0.1:"+str(self.port),
                "poll_enabled":self.smoke,"smoke_completed":self.smoke,"resume_supported":False}


def main():
    project=None
    try:
        smoke=cli(sys.argv[1:],os.environ)
        plan=pre.plan([pre.CONFIRM],os.environ)
        project=plan["project"]
        receipt=DeveloperStack(plan,os.environ,pre.ROOT,smoke).run()
        print(json.dumps(receipt,sort_keys=True))
    except (StageError,pre.PreflightError) as error:
        print(str(error),file=sys.stderr)
        if project:print("DEV_STACK_QUARANTINED "+project,file=sys.stderr)
        raise SystemExit(1) from None
    except Exception:
        print("DEV_STACK_FAILED",file=sys.stderr)
        if project:print("DEV_STACK_QUARANTINED "+project,file=sys.stderr)
        raise SystemExit(1) from None


if __name__=="__main__":
    main()
