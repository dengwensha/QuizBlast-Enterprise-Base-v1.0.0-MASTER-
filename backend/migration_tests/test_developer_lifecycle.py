"""Receipt and stop/restart contracts; no Docker side effects."""
import copy
from pathlib import Path
import tempfile
import unittest
import sys
from unittest.mock import Mock,patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from local_tools import developer_lifecycle as life
from local_tools import developer_stack as stack
from local_tools.developer_stage import StageError

PROJECT="qb-dev-"+"1"*16
def receipt():
    names=(PROJECT+"_pgdata",PROJECT+"_pgsocket")
    return {"version":1,"status":"ready","commit":"1"*40,"source":"/source",
            "context":"default","endpoint":"unix:///var/run/docker.sock","engine":"2"*64,
            "compose_version":"2.40.0","project":PROJECT,"operation":"3"*64,
            "pg":"4"*64,"pg_image":"sha256:"+"5"*64,"system":"1234",
            "services":{k:ch*64 for k,ch in zip(stack.SERVICES,"6789")},
            "images":{k:"sha256:"+ch*64 for k,ch in zip(stack.SERVICES,"abcd")},
            "dbnet":"e"*64,"appnet":"f"*64,"volumes":{n:[n,"/vol/"+n,"date"] for n in names},
            "ipc":["/vol/ipc","date"],"port":49152,"poll":False,
            "runtime_digest":"a"*64,"app_secret_digest":"b"*64}

class DeveloperLifecycleTests(unittest.TestCase):
    def test_receipt_rejects_foreign_or_partial_target(self):
        life.valid_record(receipt())
        for key,value in (("status","pending"),("endpoint","tcp://foreign:2375"),
                          ("project","quizblast"),("commit","HEAD"),("port",80),("poll",1)):
            r=receipt();r[key]=value
            with self.assertRaises(StageError):life.valid_record(r)
        r=receipt();r["services"]["frontend"]=r["pg"]
        with self.assertRaises(StageError):life.valid_record(r)
        r=receipt();r["volumes"].pop(next(iter(r["volumes"])))
        with self.assertRaises(StageError):life.valid_record(r)
        r=receipt();r["password"]="forbidden"
        with self.assertRaises(StageError):life.valid_record(r)

    def test_receipt_outside_source_and_pending_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"source";root.mkdir()
            path=Path(d)/"receipt.json"
            self.assertEqual(life.record_path(str(path),root),path.resolve())
            for bad in (str(root/"receipt.json"),"relative.json"):
                with self.assertRaises(StageError):life.record_path(bad,root)
            path.write_text('{"status":"pending"}')
            with self.assertRaises(StageError):life.read_record(path)

    def test_explicit_lifecycle_command_and_smoke_only_create(self):
        self.assertEqual(life.args_for([life.CREATE,"/tmp/receipt"],{}),(life.CREATE,"/tmp/receipt",False))
        self.assertTrue(life.args_for([life.CREATE,"/tmp/receipt",stack.SMOKE],{})[2])
        for args in ([life.START,"/tmp/r",stack.SMOKE],[life.STOP,"/tmp/r","--force"],["--adopt","/tmp/r"]):
            with self.assertRaises(StageError):life.args_for(args,{})
        with self.assertRaises(StageError):
            life.args_for([life.START,"/tmp/r"],{"QB_DEV_RUNTIME_URL":"foreign"})

    def test_stop_order_and_recheck_before_each_mutation(self):
        obj=object.__new__(life.DeveloperLifecycle)
        obj.ids=receipt()["services"];obj.pg_id=receipt()["pg"]
        obj.verify_state=Mock();obj.system_check=Mock();obj.stop_id=Mock()
        obj.stop()
        self.assertEqual([c.args[0] for c in obj.stop_id.call_args_list],
                         [obj.ids[k] for k in ("frontend","backend","redis","pptx")]+[obj.pg_id])
        self.assertEqual(obj.verify_state.call_count,6)
        self.assertEqual(obj.verify_state.call_args.args,(set(),False))

    def test_stop_refuses_before_any_mutation_when_binding_invalid(self):
        obj=object.__new__(life.DeveloperLifecycle)
        obj.verify_state=Mock(side_effect=StageError("foreign"));obj.stop_id=Mock()
        with self.assertRaises(StageError):obj.stop()
        obj.stop_id.assert_not_called()

    def test_start_refuses_before_any_mutation_when_binding_invalid(self):
        obj=object.__new__(life.DeveloperLifecycle)
        obj.verify_state=Mock(side_effect=StageError("foreign"));obj.start_id=Mock()
        with self.assertRaises(StageError):obj.start()
        obj.start_id.assert_not_called()

    def test_start_orders_frontend_after_dependency_proof(self):
        obj=object.__new__(life.DeveloperLifecycle)
        obj.ids=receipt()["services"];obj.pg_id=receipt()["pg"];obj.port=49152;obj.smoke=False
        obj.verify_state=Mock();obj.system_check=Mock();obj.quarantine_frontend=Mock()
        calls=[]
        obj.start_id=Mock(side_effect=lambda cid:calls.append(cid))
        obj.dependency_proof=Mock(side_effect=lambda:calls.append("proof"))
        with patch.object(life,"check_ready",return_value=True),patch.object(life.proof,"request",return_value={"poll_enabled":False}):
            obj.start()
        self.assertEqual(calls,[obj.pg_id,obj.ids["redis"],obj.ids["pptx"],obj.ids["backend"],"proof",obj.ids["frontend"]])
        obj.quarantine_frontend.assert_not_called()

    def test_transition_observes_exact_state_not_cli_stdout(self):
        import json
        obj=object.__new__(life.DeveloperLifecycle)
        obj.ids=receipt()["services"];obj.pg_id=receipt()["pg"]
        cid=obj.ids["frontend"]
        for running,stdout in ((False,""),(True,cid[:12])):
            with self.subTest(running=running):
                obj.command=Mock(return_value=Mock(returncode=0,stdout=stdout))
                obj.output=Mock(return_value=json.dumps([{"Id":cid,"State":{
                    "Running":running,"Status":"running" if running else "exited","Restarting":False}}]))
                (obj.start_id if running else obj.stop_id)(cid)
                obj.command.assert_called_once_with(("container","start",cid) if running else
                    ("container","stop","--time","10",cid),timeout=35 if running else 20)
                obj.output.assert_called_once_with(("container","inspect",cid))

    def test_transition_fails_closed_on_wrong_identity_or_state(self):
        import json
        obj=object.__new__(life.DeveloperLifecycle)
        obj.ids=receipt()["services"];obj.pg_id=receipt()["pg"];cid=obj.ids["frontend"]
        obj.command=Mock()
        for row in ({"Id":obj.pg_id,"State":{"Running":False,"Status":"exited"}},
                    {"Id":cid,"State":{"Running":True,"Status":"running"}},
                    {"Id":cid,"State":{"Running":False,"Status":"dead"}},
                    {"Id":cid,"State":{"Running":False,"Status":"exited","Restarting":True}}):
            obj.output=Mock(return_value=json.dumps([row]))
            with self.assertRaises(StageError):obj.stop_id(cid)
        obj.command.reset_mock();obj.output.reset_mock()
        with self.assertRaises(StageError):obj.stop_id("0"*64)
        obj.command.assert_not_called();obj.output.assert_not_called()

if __name__=="__main__":unittest.main()
