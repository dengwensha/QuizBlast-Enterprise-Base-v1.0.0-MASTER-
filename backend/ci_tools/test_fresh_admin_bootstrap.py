"""Unit/fault-injection checks; real PG16 proof runs on disposable hosted CI."""
from subprocess import CompletedProcess
import unittest
from unittest.mock import patch

from ci_tools import fresh_admin_bootstrap as bootstrap
from ci_tools.fresh_target_lifecycle import FreshTargetLifecycle
from ci_tools.test_fresh_target_lifecycle import FixtureEngine
from local_tools.fresh_target_contract import FreshTargetError
from local_tools.test_docker_evidence import CID, IMAGE

GOOD = 't|1234567890123456789\n'
PASSWORD = 'c'*64


def result(code=0, stdout='', stderr=''):
    return CompletedProcess([], code, stdout, stderr)


class TransportTests(unittest.TestCase):
    def setUp(self):
        guard = patch.object(bootstrap, 'hosted_guard')
        guard.start()
        self.addCleanup(guard.stop)
        with patch.object(bootstrap.secrets, 'token_hex', return_value=PASSWORD):
            self.admin = bootstrap.AdminBootstrap()

    def test_password_not_in_arguments_and_fixed_options(self):
        with patch.object(bootstrap, '_run', return_value=result(stdout=CID+'\n')) as run:
            self.assertEqual(self.admin.create(('container', 'create', IMAGE)), CID)
        argv, env = run.call_args.args
        self.assertNotIn(PASSWORD, ' '.join(argv))
        self.assertEqual(env, {'POSTGRES_PASSWORD': PASSWORD})
        self.assertIn('POSTGRES_PASSWORD', argv)
        self.assertIn('listen_addresses=', argv)
        self.assertIn('POSTGRES_INITDB_ARGS=--auth-local=scram-sha-256 --auth-host=scram-sha-256', argv)

    def test_ready_good_bad_good_same_identity(self):
        with patch.object(bootstrap, '_run', side_effect=[
                result(stdout='postgres\n'), result(stdout=GOOD),
                result(2, stderr='password authentication failed'), result(stdout=GOOD)]) as run:
            self.assertEqual(self.admin.verify(CID), '1234567890123456789')
        calls = run.call_args_list
        for c in calls[1:]:
            argv, env = c.args
            self.assertNotIn(PASSWORD, ' '.join(argv))
            self.assertIn('BEGIN READ ONLY;', argv[-1])
            self.assertIn('-w', argv)
            self.assertIn('/var/run/postgresql', argv)
        self.assertEqual(calls[2].args[1], {'PGPASSWORD': '0'*64})

    def test_temp_server_not_accepted_and_bad_password_must_auth_fail(self):
        with patch.object(bootstrap, 'time') as clock, patch.object(bootstrap, '_run',
                side_effect=[result(stdout='bash\n'), result(stdout='postgres\n'),
                             result(stdout=GOOD), result(2, stderr='connection refused')]) as run:
            with self.assertRaisesRegex(FreshTargetError, '^BOOTSTRAP_BAD_PASSWORD$'):
                self.admin.verify(CID)
            clock.sleep.assert_called_once_with(2)
            self.assertEqual(run.call_count, 4)
        with patch.object(bootstrap, '_run', side_effect=[result(stdout='postgres\n'),
                           result(stdout=GOOD), result(stdout=GOOD)]):
            with self.assertRaisesRegex(FreshTargetError, '^BOOTSTRAP_BAD_PASSWORD$'):
                self.admin.verify(CID)

    def test_failed_identity_and_changed_server(self):
        with patch.object(bootstrap, '_run', side_effect=[result(stdout='postgres\n'),
                          result(stdout='f|123\n')]):
            with self.assertRaisesRegex(FreshTargetError, '^BOOTSTRAP_ADMIN_IDENTITY$'):
                self.admin.verify(CID)
        with patch.object(bootstrap, '_run', side_effect=[result(stdout='postgres\n'),
                          result(stdout=GOOD), result(2, stderr='password authentication failed'),
                          result(stdout='t|9876\n')]):
            with self.assertRaisesRegex(FreshTargetError, '^BOOTSTRAP_SERVER_CHANGED$'):
                self.admin.verify(CID)

    def test_transport_exception_is_sanitized(self):
        with patch.dict('os.environ', {'PGPASSWORD': 'old-password', 'POSTGRES_PASSWORD': 'old-admin'}), \
                patch.object(bootstrap.subprocess, 'run', side_effect=OSError('sensitive')) as run:
            with self.assertRaisesRegex(FreshTargetError, '^BOOTSTRAP_TRANSPORT$'):
                bootstrap._run(('container', 'start', CID))
            env = run.call_args.kwargs['env']
            self.assertNotIn('PGPASSWORD', env)
            self.assertNotIn('POSTGRES_PASSWORD', env)


class FakeAdmin:
    def __init__(self, engine, fault=None):
        self.engine = engine
        self.fault = fault
        self.calls = []

    def create(self, args):
        self.calls.append('create')
        return self.engine.command(*args)

    def start(self, cid):
        self.calls.append('start')
        c = self.engine.data['container'][0]
        c['State'].update(Status='running', Running=True, Pid=42,
                          StartedAt='2026-12-28T12:00:00.123Z')
        if self.fault == 'wrong_pid':
            c['State']['Pid'] = 0

    def verify(self, cid):
        self.calls.append('verify')
        if self.fault == 'restart':
            self.engine.data['container'][0]['State']['StartedAt'] = '2026-12-28T12:00:01Z'
        return '1234'


class BootstrapLifecycleTests(unittest.TestCase):
    def setUp(self):
        for target, value in [('ci_tools.fresh_target_lifecycle.hosted_guard', None),
                              ('ci_tools.fresh_target_lifecycle._CONSUMED_OPERATIONS', set())]:
            p = patch(target) if value is None else patch(target, value)
            p.start()
            self.addCleanup(p.stop)

    def test_bound_then_start_then_live_then_read_only(self):
        f = FixtureEngine()
        admin = FakeAdmin(f)
        life = FreshTargetLifecycle(f, f.command)
        with patch('ci_tools.fresh_target_lifecycle.AdminBootstrap', return_value=admin):
            match = life.run_bootstrap()
            self.assertEqual(match.container_id, CID)
            self.assertEqual(match.pid, 42)
            self.assertEqual(life.state, 'BOOTSTRAP_TERMINAL')
            self.assertEqual(admin.calls, ['create', 'start', 'verify'])
            with self.assertRaisesRegex(FreshTargetError, '^LIFECYCLE_REPLAY$'):
                life.run_bootstrap()
            with self.assertRaisesRegex(FreshTargetError, '^LIFECYCLE_REPLAY$'):
                life.run()
            self.assertEqual(admin.calls, ['create', 'start', 'verify'])

    def test_no_start_on_bound_conflict(self):
        f = FixtureEngine('extra')
        admin = FakeAdmin(f)
        life = FreshTargetLifecycle(f, f.command)
        with patch('ci_tools.fresh_target_lifecycle.AdminBootstrap', return_value=admin):
            with self.assertRaisesRegex(FreshTargetError, '^DOCKER_CHECKPOINT_CONFLICT$'):
                life.run_bootstrap()
        self.assertEqual(admin.calls, [])
        self.assertEqual(life.state, 'QUARANTINED')

    def test_running_mismatch_and_restart_quarantine(self):
        for fault, reason, operations in (
                ('wrong_pid', 'DOCKER_STATE', ['create', 'start']),
                ('restart', 'BOOTSTRAP_TARGET_CHANGED', ['create', 'start', 'verify'])):
            with self.subTest(fault=fault):
                f = FixtureEngine()
                admin = FakeAdmin(f, fault)
                life = FreshTargetLifecycle(f, f.command)
                with patch('ci_tools.fresh_target_lifecycle.AdminBootstrap', return_value=admin):
                    with self.assertRaisesRegex(FreshTargetError, '^'+reason+'$'):
                        life.run_bootstrap()
                self.assertEqual(admin.calls, operations)
                self.assertEqual(life.state, 'QUARANTINED')


if __name__ == '__main__':
    unittest.main()
