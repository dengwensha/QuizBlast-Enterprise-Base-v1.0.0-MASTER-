"""Developer activation and private-network boundary tests (no Docker)."""
import copy
import unittest
from unittest.mock import patch, Mock
from test_developer_stage import PROJECT, OP, CID, IMAGE, raw_container, pg_mounts
from local_tools import developer_backend as b
from local_tools import developer_stage as stage

NET="a"*64
NAME=PROJECT+"-dbnet"

class DeveloperBackendTests(unittest.TestCase):
    def test_private_network_rejects_public_and_extra_members(self):
        expected=stage.labels(PROJECT,OP,"dbnet")
        row={"Id":NET,"Name":NAME,"Driver":"bridge","Scope":"local",
             "Internal":True,"Labels":expected,"Containers":{CID:{}}}
        b.check_network(row,NET,NAME,expected,{CID})
        for key,value in (("Internal",False),("Id","b"*64),("Containers",{CID:{},"foreign":{}}),
                          ("Labels",stage.labels(PROJECT,"9"*64,"dbnet")),("Driver","host")):
            raw=copy.deepcopy(row);raw[key]=value
            with self.assertRaises(stage.StageError):b.check_network(raw,NET,NAME,expected,{CID})

    def test_network_container_binding_rejects_wrong_id_and_publication(self):
        mounts=pg_mounts()
        row=raw_container(mounts)
        row["HostConfig"]["NetworkMode"]=NET
        row["NetworkSettings"]["Networks"]={NAME:{"NetworkID":NET}}
        row["State"].update(Running=True,Status="running")
        def check(r):
            stage.check_container(r,CID,PROJECT+"-postgres",IMAGE,stage.labels(PROJECT,OP,"postgres"),
                                  mounts,True,network=(NET,NAME))
        check(row)
        raw=copy.deepcopy(row);raw["NetworkSettings"]["Networks"][NAME]["NetworkID"]="b"*64
        with self.assertRaises(stage.StageError):check(raw)
        raw=copy.deepcopy(row);raw["HostConfig"]["PortBindings"]={"5432/tcp":[{"HostPort":"5432"}]}
        with self.assertRaises(stage.StageError):check(raw)

    def test_stopped_original_requires_clean_exit(self):
        mounts=pg_mounts()
        row=raw_container(mounts)
        row["State"].update(Status="exited",ExitCode=0)
        def check(r):
            stage.check_container(r,CID,PROJECT+"-postgres",IMAGE,stage.labels(PROJECT,OP,"postgres"),
                                  mounts,False,stopped=True)
        check(row)
        row["State"]["ExitCode"]=137
        with self.assertRaises(stage.StageError):check(row)

    def test_activation_sql_fixed_scope_and_no_secret_in_arguments(self):
        obj=object.__new__(b.DeveloperBackend)
        obj.pg_id=CID
        env={"PGPASSWORD":"1"*64,"QB_FRESH_SYSTEM":"12345","QB_FRESH_RUNTIME":"2"*64}
        with patch.object(obj,"command") as command:
            obj.socket_sql("postgres",b.activation._ACTIVATE_SQL,env)
            self.assertFalse(any(value in command.call_args.args[0] for value in env.values()))
            self.assertEqual(command.call_args.kwargs["secret_env"],env)
            with self.assertRaises(stage.StageError):obj.socket_sql("postgres","DROP DATABASE postgres",env)
            with self.assertRaises(stage.StageError):obj.socket_sql("postgres",b.activation._ACTIVATE_SQL,{"PGPASSWORD":"x"})
            self.assertEqual(command.call_count,1)

    def test_activation_uncertain_commit_never_retries_or_continues(self):
        obj=object.__new__(b.DeveloperBackend)
        obj.admin="1"*64;obj.runtime="2"*64;obj.migrator="3"*64
        obj.marker="4"*64;obj.operation="5"*64;obj.app_secret="6"*64
        obj.engine_guard=Mock();obj.binding=Mock();obj.admin_identity=Mock(return_value="123")
        obj.runtime_denied=Mock()
        obj.socket_sql=Mock(return_value=Mock(stdout=""))
        with self.assertRaises(stage.StageError):obj.activate("123")
        self.assertEqual(obj.socket_sql.call_count,1)
        self.assertEqual(obj.runtime,"2"*64)

    def test_backend_env_runtime_only_and_explicit_versioned(self):
        obj=object.__new__(b.DeveloperBackend)
        obj.app_id=CID;obj.app_name=PROJECT+"-backend";obj.tool_image=IMAGE
        obj.project=PROJECT;obj.operation=OP;obj.network_id=NET;obj.network_name=NAME
        obj.runtime="2"*64;obj.app_secret="6"*64
        row=raw_container({})
        row["Name"]="/"+obj.app_name
        row["Config"]["Labels"]=stage.labels(PROJECT,OP,"backend")
        row["HostConfig"]["NetworkMode"]=NET
        row["NetworkSettings"]["Networks"]={NAME:{"NetworkID":NET}}
        row["Config"].update(Cmd=b.BACKEND_CMD,Entrypoint=None,
                             Env=[k+"="+v for k,v in obj.app_environment().items()])
        with patch.object(obj,"output",return_value=__import__("json").dumps([row])):
            obj.app_check(False)
        for name,value in (("QB_DATABASE_SECURITY_MODE","legacy"),("POSTGRES_PASSWORD","forbidden"),
                           ("QB_LOCAL_MIGRATOR_PASSWORD","forbidden")):
            raw=copy.deepcopy(row)
            raw["Config"]["Env"]=[s for s in raw["Config"]["Env"] if not s.startswith(name+"=")]+[name+"="+value]
            with patch.object(obj,"output",return_value=__import__("json").dumps([raw])),self.assertRaises(stage.StageError):
                obj.app_check(False)

    def test_cli_requires_explicit_opt_in(self):
        with patch.object(b.sys,"argv",["developer_backend","--install"]),patch.object(b.pre,"plan") as plan,patch("builtins.print"):
            with self.assertRaises(SystemExit):b.main()
            plan.assert_not_called()

if __name__=="__main__":unittest.main()
