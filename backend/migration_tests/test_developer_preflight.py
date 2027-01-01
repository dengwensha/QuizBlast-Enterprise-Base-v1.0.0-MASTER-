"""A07-08-S01 database-free exact read-only command and rejection tests."""
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from local_tools import developer_preflight as dev

ROOT = Path(__file__).resolve().parents[2]
HEAD = "1" * 40
TOKEN = "2" * 16
PROJECT = "qb-dev-" + TOKEN


class FakeRunner:
    def __init__(self, root=ROOT):
        self.root = root
        self.calls = []
        self.context = "default"
        self.endpoint = "unix:///var/run/docker.sock"
        self.dirty = ""
        self.info = {"ID": "engine-id-123456", "OSType": "linux"}
        self.compose = "v2.39.1"
        self.resources = {}
        self.labelled = {}
        self.change_engine = False
        self.change_context = False
        self.change_source = False
        self.info_calls = 0
        self.context_calls = 0
        self.head_calls = 0
        self.raw_context = None

    def __call__(self, command, *, cwd, env):
        command = tuple(command)
        self.calls.append(command)
        assert cwd == self.root.resolve()
        if command == ("git","--no-optional-locks","rev-parse","--show-toplevel"):
            return str(self.root)
        if command == ("git","--no-optional-locks","rev-parse","--verify","HEAD"):
            self.head_calls += 1
            return "3"*40 if self.change_source and self.head_calls > 1 else HEAD
        if command == ("git","--no-optional-locks","status","--porcelain=v1","--untracked-files=normal"):
            return self.dirty
        if command == ("docker","context","show"):
            self.context_calls += 1
            return self.context
        if command == ("docker","context","inspect",self.context):
            if self.raw_context is not None:
                return self.raw_context
            host = "npipe:////./pipe/docker_engine" if self.change_context and self.context_calls > 1 else self.endpoint
            return json.dumps([{"Name":self.context,"Endpoints":{"docker":{"Host":host,"SkipTLSVerify":False}},
                                "TLSMaterial":{}}])
        if command[:3] == ("docker","--context",self.context):
            rest = command[3:]
            if rest == ("info","--format","{{json .}}"):
                self.info_calls += 1
                value = dict(self.info)
                if self.change_engine and self.info_calls > 1:
                    value["ID"] = "changed-engine-id"
                return json.dumps(value)
            if rest == ("compose","version","--short"):
                return self.compose
            for kind, action, template in (
                ("container",("ls","--all"),"{{.Names}}"),
                ("volume",("ls",),"{{.Name}}"),
                ("network",("ls",),"{{.Name}}"),
            ):
                prefix = (kind,) + action
                if rest == prefix + ("--format",template):
                    return self.resources.get(kind,"")
                if rest == prefix + ("--filter","label=com.docker.compose.project="+PROJECT,"--format",template):
                    return self.labelled.get(kind,"")
        raise AssertionError("unexpected command: "+repr(command))


class DeveloperPreflightTests(unittest.TestCase):
    def run_plan(self, runner=None, env=None, args=(dev.CONFIRM,), root=ROOT):
        return dev.plan(args, {} if env is None else env, root=root,
                        runner=runner or FakeRunner(root), token_factory=lambda n:TOKEN)

    def reject(self, runner, reason, *, env=None, args=(dev.CONFIRM,), root=ROOT):
        with self.assertRaisesRegex(dev.PreflightError, "^"+reason+"$"):
            self.run_plan(runner, env, args, root)

    def test_linux_readonly_plan_and_exact_inventory(self):
        runner = FakeRunner()
        runner.resources = {"container":"unrelated\nother-app","volume":"existing_data","network":"bridge"}
        result = self.run_plan(runner)
        self.assertEqual(result["project"],PROJECT)
        self.assertEqual(result["commit"],HEAD)
        self.assertEqual(result["context"],"default")
        self.assertEqual(result["candidate_volumes"],[PROJECT+"_pgdata",PROJECT+"_pgsocket"])
        self.assertEqual(result["candidate_network"],PROJECT+"_app")
        self.assertIs(result["writes"],False)
        self.assertIs(result["database_port_published"],False)
        self.assertEqual(result["frontend_binding"],"127.0.0.1")
        self.assertEqual(result["database_security_mode"],"versioned")
        self.assertEqual(len(result["engine_fingerprint"]),64)
        self.assertNotIn(runner.info["ID"],json.dumps(result))
        self.assertEqual(len(runner.calls),20)
        self.assertTrue(all(command[0] in ("git","docker") for command in runner.calls))

    def test_windows_desktop_and_default_named_pipe(self):
        for context, endpoint in (("desktop-linux","npipe:////./pipe/dockerDesktopLinuxEngine"),
                                  ("default","npipe:////./pipe/docker_engine")):
            with self.subTest(context=context):
                runner = FakeRunner()
                runner.context, runner.endpoint = context, endpoint
                runner.compose = "5.0.0-desktop.1"
                self.assertEqual(self.run_plan(runner)["context"],context)

    def test_explicit_opt_in_before_any_command(self):
        for args in ((),("--install",),(dev.CONFIRM,"--context","remote")):
            runner = FakeRunner()
            self.reject(runner,"DEV_PLAN_OPT_IN_REQUIRED",args=args)
            self.assertEqual(runner.calls,[])

    def test_environment_overrides_before_any_command(self):
        for key in ("DOCKER_HOST","docker_context","DOCKER_CONFIG","DOCKER_TLS_VERIFY",
                    "COMPOSE_FILE","COMPOSE_PROJECT_NAME","GIT_DIR","DATABASE_URL",
                    "MIGRATION_DB_URL","QB_LOCAL_MIGRATOR_PASSWORD","QB_DB_PASSWORD","POSTGRES_PASSWORD","PGHOST"):
            with self.subTest(key=key):
                runner = FakeRunner()
                self.reject(runner,"DEV_ENV_OVERRIDE",env={key:""})
                self.assertEqual(runner.calls,[])

    def test_dirty_or_changed_source_rejected(self):
        runner = FakeRunner()
        runner.dirty = " M backend/app/main.py"
        self.reject(runner,"DEV_SOURCE_DIRTY")
        self.assertTrue(all(c[0]=="git" for c in runner.calls))
        runner = FakeRunner()
        runner.change_source = True
        self.reject(runner,"DEV_SOURCE_CHANGED")

    def test_remote_context_or_endpoint_rejected_before_engine(self):
        for context, endpoint, reason in (
            ("remote","ssh://some-host","DEV_CONTEXT_NAME"),
            ("default","tcp://127.0.0.1:2375","DEV_CONTEXT_NOT_LOCAL"),
            ("desktop-linux","ssh://remote","DEV_CONTEXT_NOT_LOCAL"),
            ("default","unix:///tmp/unknown.sock","DEV_CONTEXT_NOT_LOCAL"),
        ):
            with self.subTest(context=context,endpoint=endpoint):
                runner = FakeRunner()
                runner.context,runner.endpoint = context,endpoint
                self.reject(runner,reason)
                self.assertFalse(any("info" in c for c in runner.calls))

    def test_malformed_context_rejected(self):
        for raw, reason in (("not json","DEV_JSON_INVALID"),
                            ('[{"Name":"default","Name":"duplicate"}]',"DEV_JSON_DUPLICATE"),
                            ('[]',"DEV_CONTEXT_SHAPE"),
                            ('[{"Name":"default","Endpoints":{"docker":{"Host":[]}}}]',"DEV_CONTEXT_NOT_LOCAL")):
            runner = FakeRunner()
            runner.raw_context = raw
            self.reject(runner,reason)

    def test_linux_engine_and_compose_required(self):
        runner = FakeRunner()
        runner.info["OSType"] = "windows"
        self.reject(runner,"DEV_ENGINE_NOT_LINUX")
        runner = FakeRunner()
        runner.info["ID"] = ""
        self.reject(runner,"DEV_ENGINE_ID")
        runner = FakeRunner()
        runner.compose = "1.29.2"
        self.reject(runner,"DEV_COMPOSE_VERSION")

    def test_name_collision_in_each_resource_type(self):
        for kind, suffix in (("container","-postgres-1"),("volume","_pgdata"),("network","_app")):
            with self.subTest(kind=kind):
                runner = FakeRunner()
                runner.resources[kind] = PROJECT+suffix
                self.reject(runner,"DEV_RESOURCE_COLLISION")

    def test_exact_project_label_collision_even_unexpected_name(self):
        for kind in ("container","volume","network"):
            runner = FakeRunner()
            runner.labelled[kind] = "foreign-resource"
            self.reject(runner,"DEV_PROJECT_LABEL_COLLISION")

    def test_context_or_engine_change_rejected_after_inventory(self):
        runner = FakeRunner()
        runner.change_context = True
        self.reject(runner,"DEV_CONTEXT_CHANGED")
        runner = FakeRunner()
        runner.change_engine = True
        self.reject(runner,"DEV_ENGINE_CHANGED")

    def test_pins_and_inventory_rejected_before_docker(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for relative in dev.PINS:
                target = root/relative
                target.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(ROOT/relative,target)
            dev.verify_sources(root)
            first = root/next(iter(dev.PINS))
            original = first.read_bytes()
            first.write_bytes(original+b"\n")
            runner = FakeRunner(root)
            self.reject(runner,"DEV_PIN_MISMATCH",root=root)
            self.assertTrue(all(c[0]=="git" for c in runner.calls))
            first.write_bytes(original)
            (root/"backend/migrations/versions/0003_test.py").touch()
            runner = FakeRunner(root)
            self.reject(runner,"DEV_REVISION_INVENTORY",root=root)
            self.assertTrue(all(c[0]=="git" for c in runner.calls))


if __name__ == "__main__":
    unittest.main()
