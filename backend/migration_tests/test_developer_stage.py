"""A07-08-S02 pure developer target binding/transport boundary tests."""
import copy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from local_tools import developer_stage as stage

ROOT=Path(__file__).resolve().parents[2]
PROJECT="qb-dev-"+"1"*16
OP="2"*64
CID="3"*64
IMAGE="sha256:"+"4"*64
DATA=PROJECT+"_pgdata"
SOCKET=PROJECT+"_pgsocket"
DATA_PATH="/var/lib/docker/volumes/"+DATA+"/_data"
SOCKET_PATH="/var/lib/docker/volumes/"+SOCKET+"/_data"


def volume(name,purpose):
    return {"Name":name,"Driver":"local","Scope":"local","Options":None,
            "Labels":stage.labels(PROJECT,OP,purpose),
            "Mountpoint":"/var/lib/docker/volumes/"+name+"/_data","CreatedAt":"2027-01-01T00:00:00Z"}


def pg_mounts():
    return {"/var/lib/postgresql/data":("volume",DATA,DATA_PATH,True),
            "/var/run/postgresql":("volume",SOCKET,SOCKET_PATH,True)}


def raw_container(mounts,worker=False):
    label=stage.labels(PROJECT,OP,"installer" if worker else "postgres")
    items=[]
    specs=[]
    for dest,(kind,name,source,rw) in mounts.items():
        item={"Destination":dest,"Type":kind,"Source":source,"RW":rw}
        if kind=="volume":
            item.update(Name=name,Driver="local")
        items.append(item)
        spec={"Target":dest,"Type":kind,"Source":name if kind=="volume" else source,"ReadOnly":not rw}
        if kind=="volume":spec["VolumeOptions"]={"NoCopy":True}
        specs.append(spec)
    return {"Id":CID,"Name":"/"+PROJECT+("-installer" if worker else "-postgres"),"Image":IMAGE,
            "Config":{"Labels":label},"State":{"Running":False,"Restarting":False,"Status":"created"},
            "HostConfig":{"NetworkMode":"none","PortBindings":None,"PublishAllPorts":False,"Mounts":specs,
                          "Privileged":False,"Binds":None,"CapAdd":None,"RestartPolicy":{"Name":"no"},
                          "ReadonlyRootfs":worker,"CapDrop":["ALL"] if worker else None,
                          "SecurityOpt":["no-new-privileges"] if worker else None},
            "NetworkSettings":{"Networks":{"none":{}},"Ports":{"5432/tcp":None}},"Mounts":items}


class DeveloperStageTests(unittest.TestCase):
    def test_volume_binding_and_foreign_labels(self):
        expected=stage.labels(PROJECT,OP,"pgdata")
        original=volume(DATA,"pgdata")
        self.assertEqual(stage.volume_fingerprint(original,DATA,expected),
                         (DATA,DATA_PATH,"2027-01-01T00:00:00Z"))
        for key,value in (("Driver","nfs"),("Options",{"device":"/foreign"}),("Scope","global"),
                          ("Labels",stage.labels(PROJECT,"9"*64,"pgdata")),("Name","foreign")):
            raw=copy.deepcopy(original); raw[key]=value
            with self.assertRaises(stage.StageError):
                stage.volume_fingerprint(raw,DATA,expected)

    def test_postgres_binding_exact_and_foreign_or_published_rejected(self):
        mounts=pg_mounts()
        original=raw_container(mounts)
        def check(value):
            stage.check_container(value,CID,PROJECT+"-postgres",IMAGE,
                                  stage.labels(PROJECT,OP,"postgres"),mounts,False)
        check(original)
        for section,key,value in (
            (None,"Image","sha256:"+"9"*64),
            ("Config","Labels",stage.labels(PROJECT,"9"*64,"postgres")),
            ("HostConfig","NetworkMode","bridge"),
            ("HostConfig","PortBindings",{"5432/tcp":[{"HostPort":"5432"}]}),
            ("HostConfig","Privileged",True),
            ("HostConfig","RestartPolicy",{"Name":"always"}),
            ("NetworkSettings","Networks",{"bridge":{}}),
            ("State","Running",True),
        ):
            raw=copy.deepcopy(original); (raw if section is None else raw[section])[key]=value
            with self.subTest(section=section,key=key),self.assertRaises(stage.StageError):
                check(raw)
        raw=copy.deepcopy(original); raw["Mounts"][0]["Name"]="foreign"
        with self.assertRaises(stage.StageError):check(raw)
        raw=copy.deepcopy(original); raw["HostConfig"]["Mounts"][0]["VolumeOptions"]["NoCopy"]=False
        with self.assertRaises(stage.StageError):check(raw)

    def test_worker_socket_only_readonly_and_exact_source(self):
        mounts={"/var/run/postgresql":("volume",SOCKET,SOCKET_PATH,True),
                "/dev-source":("bind",None,str(ROOT/"backend"),False)}
        original=raw_container(mounts,True)
        def check(value):
            stage.check_container(value,CID,PROJECT+"-installer",IMAGE,
                                  stage.labels(PROJECT,OP,"installer"),mounts,False,worker=True)
        check(original)
        for key,value in (("ReadonlyRootfs",False),("CapDrop",[]),("SecurityOpt",[])):
            raw=copy.deepcopy(original);raw["HostConfig"][key]=value
            with self.assertRaises(stage.StageError):check(raw)
        raw=copy.deepcopy(original);raw["Mounts"][1]["RW"]=True
        with self.assertRaises(stage.StageError):check(raw)
        raw=copy.deepcopy(original);raw["Mounts"].append({"Destination":"/var/lib/postgresql/data"})
        with self.assertRaises(stage.StageError):check(raw)

    def test_windows_bind_mapping_and_foreign_path(self):
        with patch.object(stage.os,"name","nt"):
            expected=r"C:\\projects\\QuizBlast\\backend"
            self.assertTrue(stage.source_matches("/run/desktop/mnt/host/c/projects/QuizBlast/backend",expected))
            self.assertTrue(stage.source_matches("/host_mnt/c/projects/QuizBlast/backend",expected))
            self.assertFalse(stage.source_matches("/host_mnt/c/unrelated/backend",expected))

    def test_cli_requires_explicit_stage_opt_in(self):
        with patch.object(stage.sys,"argv",["developer_stage","--install"]), \
                patch.object(stage.pre,"plan") as plan, patch("builtins.print"):
            with self.assertRaises(SystemExit) as exc:
                stage.main()
            self.assertEqual(exc.exception.code,1)
            plan.assert_not_called()

    def test_worker_invocation_rejects_owner_or_runtime_credentials(self):
        obj=object.__new__(stage.DeveloperStage)
        obj.marker="6"*64
        obj.migrator="7"*64
        config={"Config":{"Entrypoint":["python"],"Cmd":["-B","-m","local_tools.developer_versioned_worker",
                  "--stage-fresh-developer-v2"],"Env":["QB_LOCAL_MARKER="+obj.marker,
                  "QB_LOCAL_MIGRATOR_PASSWORD="+obj.migrator,"PYTHONPATH=/dev-source:/app"]}}
        obj.invocation(config,True)
        for name in ("POSTGRES_PASSWORD","QB_LOCAL_RUNTIME_PASSWORD","GITHUB_ACTIONS","DATABASE_URL"):
            raw=copy.deepcopy(config);raw["Config"]["Env"].append(name+"=forbidden")
            with self.assertRaises(stage.StageError):obj.invocation(raw,True)

    def test_psql_transport_has_no_raw_secret_or_arbitrary_sql(self):
        obj=object.__new__(stage.DeveloperStage)
        obj.pg_id=CID
        password="8"*64
        with patch.object(obj,"command") as command:
            obj.psql("postgres","postgres",stage._ADMIN_SQL,{"PGPASSWORD":password})
            argv=command.call_args.args[0]
            self.assertNotIn(password,argv)
            self.assertEqual(command.call_args.kwargs["secret_env"],{"PGPASSWORD":password})
            self.assertEqual(command.call_args.kwargs["sql"],stage._ADMIN_SQL)
            with self.assertRaises(stage.StageError):
                obj.psql("postgres","postgres","DROP DATABASE postgres",{"PGPASSWORD":password})
            self.assertEqual(command.call_count,1)


if __name__=="__main__":
    unittest.main()
