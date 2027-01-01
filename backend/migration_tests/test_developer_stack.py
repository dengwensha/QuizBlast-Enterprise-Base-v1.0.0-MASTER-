"""Pure developer Compose configuration and boundary tests."""
import copy
import unittest
from unittest.mock import Mock,patch

from local_tools import developer_stack as s
from local_tools.developer_stage import StageError

PROJECT="qb-dev-"+"1"*16
STACK=PROJECT+"-app"
NET=PROJECT+"-dbnet"
LABELS={"com.quizblast.dev.project":PROJECT,"com.quizblast.dev.operation":"2"*64}
PORT=49152
TAGS={k:STACK+"-"+k+":dev" for k in s.SERVICES}
ENV={"DATABASE_URL":"postgresql://qb_local_runtime:secret@qb-local-db:5432/quizblast_local",
     "SECRET_KEY":"test","QB_DATABASE_SECURITY_MODE":"versioned","QB_PUBLISH_INITIAL_CONTENT":"0",
     "QB_POLL_ENABLED":"0"}

def config():
    services={k:{"image":TAGS[k],"labels":LABELS,"restart":"no"} for k in s.SERVICES}
    b,f,r,p=(services[k] for k in s.SERVICES)
    b.update(environment=ENV,networks={"app":None,"verified_db":None},
             healthcheck={"test":["CMD","python","-m","app.services.readiness_http","--port","8000"]})
    f.update(networks={"app":None},depends_on={"backend":{"condition":"service_healthy"}},
             ports=[{"host_ip":"127.0.0.1","published":str(PORT),"target":80,"protocol":"tcp"}])
    r.update(networks={"app":None})
    p.update(network_mode="none",read_only=True,cap_drop=["ALL"])
    return {"name":STACK,"services":services,"networks":{"app":{"name":STACK+"_app","labels":LABELS},
            "verified_db":{"external":True,"name":NET}},
            "volumes":{"pptx_ipc":{"name":STACK+"_pptx_ipc","labels":LABELS}}}

def verify(value):
    s.check_config(value,STACK,NET,ENV,TAGS,PORT,LABELS)

class DeveloperStackTests(unittest.TestCase):
    def test_explicit_opt_in_and_default_poll_disabled(self):
        self.assertFalse(s.cli([s.CONFIRM],{}))
        self.assertTrue(s.cli([s.CONFIRM,s.SMOKE],{}))
        for args in ([],[s.SMOKE],[s.CONFIRM,"--production"]):
            with self.assertRaises(StageError):s.cli(args,{})

    def test_compose_environment_injection_denied(self):
        for key in ("QB_DEV_DB_NETWORK","qb_dev_runtime_url","COMPOSE_PROJECT_NAME","COMPOSE_PROFILES"):
            with self.assertRaises(StageError):s.cli([s.CONFIRM],{key:"foreign"})

    def test_config_rejects_public_port_and_early_frontend(self):
        verify(config())
        for key,value in (("host_ip","0.0.0.0"),("published","80"),("target",8000)):
            c=copy.deepcopy(config());c["services"]["frontend"]["ports"][0][key]=value
            with self.assertRaises(StageError):verify(c)
        c=copy.deepcopy(config());c["services"]["frontend"]["depends_on"]["backend"]["condition"]="service_started"
        with self.assertRaises(StageError):verify(c)

    def test_config_rejects_wrong_database_or_legacy_and_admin_env(self):
        for key,value in (("DATABASE_URL","postgresql://postgres:secret@foreign/db"),
                          ("QB_DATABASE_SECURITY_MODE","legacy"),("POSTGRES_PASSWORD","secret")):
            c=copy.deepcopy(config());c["services"]["backend"]["environment"][key]=value
            with self.assertRaises(StageError):verify(c)
        c=copy.deepcopy(config());c["networks"]["verified_db"]["name"]="foreign"
        with self.assertRaises(StageError):verify(c)

    def test_config_rejects_other_service_or_foreign_volume(self):
        c=copy.deepcopy(config());c["services"]["postgres"]={}
        with self.assertRaises(StageError):verify(c)
        c=copy.deepcopy(config());c["volumes"]["pptx_ipc"]["name"]="foreign"
        with self.assertRaises(StageError):verify(c)
        c=copy.deepcopy(config());c["services"]["redis"]["ports"]=[{"published":"6379"}]
        with self.assertRaises(StageError):verify(c)

    def test_runtime_environment_poll_flag(self):
        obj=object.__new__(s.DeveloperStack)
        obj.runtime="a"*64;obj.app_secret="b"*64;obj.smoke=False
        self.assertEqual(obj.app_environment()["QB_POLL_ENABLED"],"0")
        obj.smoke=True
        self.assertEqual(obj.app_environment()["QB_POLL_ENABLED"],"1")

    def test_quarantine_only_own_verified_frontend(self):
        obj=object.__new__(s.DeveloperStack)
        obj.ids={"frontend":"a"*64};obj.imgs={"frontend":"sha256:"+"b"*64}
        obj.stack=STACK;obj.project=PROJECT;obj.operation=LABELS["com.quizblast.dev.operation"]
        obj.engine_guard=Mock();obj.command=Mock()
        row={"Id":obj.ids["frontend"],"Image":obj.imgs["frontend"],"Config":{"Labels":LABELS|{
            "com.docker.compose.project":STACK,"com.docker.compose.service":"frontend"}},
            "State":{"Running":True}}
        import json
        with patch.object(obj,"output",side_effect=[json.dumps([row]),json.dumps([row|{"State":{"Running":False}}])]),patch("builtins.print"):
            obj.quarantine_frontend()
        obj.command.assert_called_once()
        obj.command.reset_mock()
        row["Config"]["Labels"]["com.quizblast.dev.operation"]="foreign"
        with patch.object(obj,"output",return_value=json.dumps([row])),patch("builtins.print"):
            obj.quarantine_frontend()
        obj.command.assert_not_called()

if __name__=="__main__":unittest.main()
