"""Fault injection of installer attachment, command scope and lifecycle replay."""
from copy import deepcopy
from subprocess import CompletedProcess
from unittest.mock import patch
import unittest

from ci_tools import fresh_baseline_install as worker
from ci_tools.fresh_role_setup import _InstallerSecrets
from ci_tools.fresh_target_lifecycle import FreshTargetLifecycle
from ci_tools.test_fresh_role_setup import ProvisionAdmin
from ci_tools.test_fresh_target_lifecycle import FixtureEngine
from local_tools.fresh_target_contract import FreshTargetError
from local_tools.test_docker_evidence import container, CID

TOOL = 'd'*64
IMAGE = 'sha256:'+'e'*64
SOURCE = '/hosted/workspace/backend'
CREDS = _InstallerSecrets('5'*64, '6'*64)
IMAGE_LABELS = {'com.docker.compose.project': 'quizblast-ci',
                'com.docker.compose.service': 'backend',
                'com.docker.compose.version': '2.35.1'}
SUCCESS = ('PASS: local baseline provisioned; strict schema equivalence 297/297\n'
           'FRESH_BASELINE_WORKER: PASS\n')


def result(code=0, stdout=''):
    return CompletedProcess([], code, stdout, '')


class ToolEngine(FixtureEngine):
    def __init__(self, fault=None):
        super().__init__()
        self.tool_fault = fault
        self.tool_calls = []
        self.image_reads = 0

    def _installer_image_metadata(self, image):
        self.image_reads += 1
        labels = dict(IMAGE_LABELS)
        if self.tool_fault == 'reserved_image':
            labels['com.quizblast.fresh.operation'] = 'foreign'
        if self.tool_fault == 'image_drift' and self.image_reads > 1:
            labels['com.docker.compose.version'] = 'changed'
        return {'Id': image, 'Labels': labels}

    def _installer_policy(self, installer_id):
        self.assert_tool(installer_id)
        return {
            'Config.Entrypoint': ['python'], 'Config.Cmd': ['-m', 'ci_tools.fresh_baseline_worker'],
            'HostConfig.AutoRemove': self.tool_fault != 'auto_remove',
            'HostConfig.ReadonlyRootfs': True, 'HostConfig.CapDrop': ['ALL'],
            'HostConfig.SecurityOpt': ['no-new-privileges']}

    @staticmethod
    def assert_tool(installer_id):
        if installer_id != TOOL:
            raise AssertionError('wrong installer ID')

    def tool_transport(self, args, env=None, **kwargs):
        self.tool_calls.append((args, env))
        if args[:2] == ('container', 'create'):
            project, op, socket = (self.intent['project'], self.intent['operation_id'],
                                   self.intent['socket_volume'])
            c = container()
            c['Id'], c['Image'], c['Name'] = TOOL, IMAGE, '/'+project+'-installer'
            c['Config.Labels'] = {**IMAGE_LABELS, 'com.quizblast.fresh.operation': op,
                                  'com.quizblast.fresh.project': project,
                                  'com.quizblast.fresh.purpose': 'installer'}
            c['Mounts'] = [
                dict(Type='bind', Source=SOURCE, Destination='/ci-source', RW=False),
                dict(Type='volume', Name=socket, Driver='local',
                     Source='/volumes/'+socket+'/_data', Destination='/var/run/postgresql', RW=True)]
            c['HostConfig.Mounts'] = [
                dict(Type='bind', Source=SOURCE, Target='/ci-source', ReadOnly=True),
                dict(Type='volume', Source=socket, Target='/var/run/postgresql',
                     VolumeOptions={'NoCopy': True})]
            if self.tool_fault == 'label_extra':
                c['Config.Labels']['unexpected.label'] = 'foreign'
            elif self.tool_fault == 'label_change':
                c['Config.Labels']['com.docker.compose.service'] = 'other'
            elif self.tool_fault == 'name':
                c['Name'] = '/foreign-tool'
            elif self.tool_fault == 'source_rw':
                c['Mounts'][0]['RW'] = True
            elif self.tool_fault == 'data':
                c['Mounts'][1]['Name'] = self.intent['data_volume']
            elif self.tool_fault == 'network':
                c['HostConfig.NetworkMode'] = 'bridge'
            self.data['container'].append(c)
            if self.tool_fault == 'third':
                extra = deepcopy(c)
                extra['Id'], extra['Name'], extra['Config.Labels'] = 'f'*64, '/foreign', {}
                self.data['container'].append(extra)
            return result(stdout=TOOL+'\n')
        if args == ('container', 'start', '--attach', TOOL):
            if self.tool_fault != 'leftover':
                self.data['container'] = [c for c in self.data['container'] if c['Id'] != TOOL]
            return result(1, '') if self.tool_fault == 'execution' else result(stdout=SUCCESS)
        raise AssertionError('unexpected tool command')


class InstallAdmin(ProvisionAdmin):
    def install_local(self, adapter, intent, allocated, live, image):
        self.calls.append('install')
        worker.install(adapter, intent, allocated, live, image, CREDS)


class ActivationTransportTests(unittest.TestCase):
    def test_only_runtime_secret_reaches_runtime_probes(self):
        from ci_tools import fresh_runtime_activation as activation
        secret, admin = '7'*64, '8'*64
        answers = [
            result(stdout='FRESH_RUNTIME_ACTIVATED\n'),
            result(stdout='t\n'),
            CompletedProcess([], 2, '', 'password authentication failed'),
            CompletedProcess([], 3, '', 'permission denied for table alembic_version'),
            result(stdout='t\n'),
        ]
        with patch.object(activation, 'hosted_guard'), patch.object(activation, '_token', return_value=secret), \
                patch.object(activation, '_call', side_effect=answers) as call:
            self.assertIsNone(activation.activate(CID, admin, '123456'))
        self.assertEqual(call.call_args_list[0].args[3]['PGPASSWORD'], admin)
        for item in call.call_args_list[1:]:
            self.assertEqual(item.args[1], 'qb_local_runtime')
            self.assertEqual(set(item.args[3]), {'PGPASSWORD'})
            self.assertNotEqual(item.args[3]['PGPASSWORD'], admin)

    def test_activation_without_commit_never_uses_runtime(self):
        from ci_tools import fresh_runtime_activation as activation
        with patch.object(activation, 'hosted_guard'), patch.object(activation, '_token', return_value='7'*64), \
                patch.object(activation, '_call', return_value=result(stdout='')) as call:
            with self.assertRaisesRegex(FreshTargetError, '^ACTIVATION_NOT_COMMITTED$'):
                activation.activate(CID, '8'*64, '123456')
            call.assert_called_once()

    def test_arbitrary_sql_rejected_before_transport(self):
        from ci_tools import fresh_runtime_activation as activation
        with patch.object(activation, '_run') as run:
            with self.assertRaisesRegex(FreshTargetError, '^ACTIVATION_SCOPE$'):
                activation._call(CID, 'postgres', 'SELECT 1', {})
            run.assert_not_called()


class NetworkHandoffPolicyTests(unittest.TestCase):
    def test_internal_network_and_exact_endpoint_set(self):
        from types import SimpleNamespace
        from ci_tools.fresh_network_handoff import network_check
        i = SimpleNamespace(project="qb-fresh-test", operation_id="op")
        n = {"Id": "net", "Name": "qb-fresh-test-dbnet", "Driver": "bridge",
             "Scope": "local", "Internal": True, "Labels": {
                 "com.quizblast.fresh.operation": "op", "com.quizblast.fresh.project": i.project},
             "Containers": {"pg": {}}}
        network_check({"network": [n]}, i, "net", n["Name"], ["pg"])
        for key, value in (("Internal", False), ("Containers", {"pg": {}, "foreign": {}})):
            bad = dict(n, **{key: value})
            with self.assertRaisesRegex(FreshTargetError, "^HANDOFF_NETWORK$"):
                network_check({"network": [bad]}, i, "net", n["Name"], ["pg"])

    def test_no_ports_rejects_published_port(self):
        from ci_tools.fresh_network_handoff import no_ports
        c = {"HostConfig.PortBindings": {}, "HostConfig.PublishAllPorts": False,
             "NetworkSettings.Ports": {"5432/tcp": None}, "HostConfig.Privileged": False,
             "HostConfig.Binds": None, "HostConfig.VolumesFrom": None}
        self.assertTrue(no_ports(c))
        c["HostConfig.PortBindings"] = {"5432/tcp": [{"HostPort": "5432"}]}
        self.assertFalse(no_ports(c))


class ToolImageTests(unittest.TestCase):
    def test_existing_compose_name_fallback_resolves_immutable_id(self):
        with patch.object(worker, '_run', side_effect=[
                result(stdout=''), result(stdout='postgres:16\nquizblast-backend\n'),
                result(stdout=IMAGE+'\n')]) as run:
            self.assertEqual(worker._tool_image(), IMAGE)
            self.assertEqual(run.call_args.args[0],
                             ('image','inspect','--format','{{.Id}}','quizblast-backend'))

    def test_ambiguous_compose_name_fails_before_image_access(self):
        with patch.object(worker, '_run', side_effect=[
                result(stdout=''), result(stdout='first-backend\nsecond-backend\n')]) as run:
            with self.assertRaisesRegex(FreshTargetError, '^BASELINE_TOOL_IMAGE$'):
                worker._tool_image()
            self.assertEqual(run.call_count, 2)


class BaselineInstallTests(unittest.TestCase):
    def setUp(self):
        for target, value in [('ci_tools.fresh_target_lifecycle.hosted_guard', None),
                              ('ci_tools.fresh_baseline_install.hosted_guard', None),
                              ('ci_tools.fresh_target_lifecycle._CONSUMED_OPERATIONS', set()),
                              ('ci_tools.fresh_baseline_install._tool_image', IMAGE),
                              ('ci_tools.fresh_baseline_install._source', SOURCE)]:
            p = patch(target) if value is None else (patch(target, return_value=value)
                     if isinstance(value, str) else patch(target, value))
            p.start()
            self.addCleanup(p.stop)

    def test_verified_installer_then_remove_and_replay(self):
        f = ToolEngine()
        admin = InstallAdmin(f)
        life = FreshTargetLifecycle(f, f.command)
        with patch('ci_tools.fresh_target_lifecycle.AdminBootstrap', return_value=admin), \
                patch.object(worker, '_run', side_effect=f.tool_transport):
            self.assertEqual(life.run_install().container_id, CID)
            self.assertEqual(life.state, 'INSTALLED_TERMINAL')
            with self.assertRaisesRegex(FreshTargetError, '^LIFECYCLE_REPLAY$'):
                life.run_install()
        self.assertEqual(admin.calls, ['create', 'start', 'verify', 'provision', 'verify',
                                       'install', 'verify'])
        self.assertEqual(len(f.tool_calls), 2)
        args, env = f.tool_calls[0]
        self.assertEqual(env, {'QB_LOCAL_MARKER': CREDS.nonce,
                               'QB_LOCAL_MIGRATOR_PASSWORD': CREDS.migrator})
        self.assertNotIn(CREDS.nonce, ' '.join(args))
        self.assertNotIn(CREDS.migrator, ' '.join(args))
        self.assertNotIn(self.intent_data(f), ' '.join(args))
        self.assertEqual(f.tool_calls[1], (('container', 'start', '--attach', TOOL), None))

    def test_versioned_installer_is_explicit_and_same_binding(self):
        class V2Admin(InstallAdmin):
            def install_local(self, adapter, intent, allocated, live, image, *, versioned=False):
                self.calls.append('install-v2')
                if not versioned:
                    raise AssertionError('missing explicit versioned mode')
                worker.install(adapter, intent, allocated, live, image, CREDS, versioned=True)

        f = ToolEngine()
        admin = V2Admin(f)
        life = FreshTargetLifecycle(f, f.command)

        def run(args, env=None, **kwargs):
            value = f.tool_transport(args, env, **kwargs)
            if args[:2] == ('container', 'start'):
                return result(stdout='FRESH_VERSIONED_WORKER: PASS (atomic V1/V2, rollback, repeat rejection, 305/305, runtime NOLOGIN)\n')
            return value

        with patch('ci_tools.fresh_target_lifecycle.AdminBootstrap', return_value=admin), \
                patch.object(worker, '_run', side_effect=run):
            self.assertEqual(life.run_install_v2().container_id, CID)
            self.assertEqual(life.state, 'VERSIONED_TERMINAL')
            with self.assertRaisesRegex(FreshTargetError, '^LIFECYCLE_REPLAY$'):
                life.run_install_v2()
        self.assertIn('QB_LOCAL_INSTALL_TARGET=0002_runtime_lock_columns', f.tool_calls[0][0])
        self.assertEqual(len(f.tool_calls), 2)
        self.assertEqual(f.tool_calls[0][1], {'QB_LOCAL_MARKER': CREDS.nonce,
                                               'QB_LOCAL_MIGRATOR_PASSWORD': CREDS.migrator})

    @staticmethod
    def intent_data(f):
        return f.intent['data_volume']

    def test_bad_attachment_or_policy_never_starts(self):
        for fault, reason in [('source_rw', 'DOCKER_INSTALLER_SOURCE'),
                              ('data', 'DOCKER_INSTALLER_SOCKET'),
                              ('network', 'DOCKER_INSTALLER_NETWORK'),
                              ('third', 'UNEXPECTED_CONSUMER'),
                              ('auto_remove', 'DOCKER_INSTALLER_POLICY'),
                              ('label_extra', 'DOCKER_INSTALLER_LABELS'),
                              ('label_change', 'DOCKER_INSTALLER_LABELS'),
                              ('name', 'DOCKER_INSTALLER_NAME'),
                              ('image_drift', 'DOCKER_INSTALLER_IMAGE_LABELS_CHANGED')]:
            with self.subTest(fault=fault):
                f = ToolEngine(fault)
                life = FreshTargetLifecycle(f, f.command)
                with patch('ci_tools.fresh_target_lifecycle.AdminBootstrap', return_value=InstallAdmin(f)), \
                        patch.object(worker, '_run', side_effect=f.tool_transport):
                    with self.assertRaisesRegex(FreshTargetError, '^'+reason+'$'):
                        life.run_install()
                self.assertEqual(life.state, 'QUARANTINED')
                self.assertEqual(len(f.tool_calls), 1)

    def test_reserved_image_identity_label_rejected_before_tool_creation(self):
        f = ToolEngine('reserved_image')
        life = FreshTargetLifecycle(f, f.command)
        with patch('ci_tools.fresh_target_lifecycle.AdminBootstrap', return_value=InstallAdmin(f)), \
                patch.object(worker, '_run', side_effect=f.tool_transport):
            with self.assertRaisesRegex(FreshTargetError, '^DOCKER_INSTALLER_IMAGE_LABELS$'):
                life.run_install()
        self.assertEqual(life.state, 'QUARANTINED')
        self.assertEqual(f.tool_calls, [])

    def test_failed_tool_or_leftover_quarantines_no_retry(self):
        for fault, reason in [('execution', 'BASELINE_TOOL_FAILED'),
                              ('leftover', 'DOCKER_BOUND_CONFLICT')]:
            with self.subTest(fault=fault):
                f = ToolEngine(fault)
                life = FreshTargetLifecycle(f, f.command)
                with patch('ci_tools.fresh_target_lifecycle.AdminBootstrap', return_value=InstallAdmin(f)), \
                        patch.object(worker, '_run', side_effect=f.tool_transport):
                    with self.assertRaisesRegex(FreshTargetError, '^'+reason+'$'):
                        life.run_install()
                    with self.assertRaisesRegex(FreshTargetError, '^LIFECYCLE_REPLAY$'):
                        life.run_install()
                self.assertEqual(life.state, 'QUARANTINED')
                self.assertEqual(len(f.tool_calls), 2)
