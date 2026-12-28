"""Tests for fixed role provisioning transport and lifecycle quarantine."""
from subprocess import CompletedProcess
import unittest
from unittest.mock import patch

from ci_tools import fresh_role_setup as setup
from ci_tools.fresh_target_lifecycle import FreshTargetLifecycle
from ci_tools.test_fresh_target_lifecycle import FixtureEngine
from ci_tools.test_fresh_admin_bootstrap import FakeAdmin
from local_tools.fresh_target_contract import FreshTargetError
from local_tools.test_docker_evidence import CID

ADMIN = 'a'*64
MIGRATOR = 'c'*64
RUNTIME = 'd'*64
NONCE = 'e'*64
SYS = '1234567890'
COMMITTED = 'ROLE_SETUP_ROLES_COMMITTED\nROLE_SETUP_DATABASE_CREATED\nROLE_SETUP_COMMITTED\n'


def result(code=0, stdout='', stderr=''):
    return CompletedProcess([], code, stdout, stderr)


class RoleSetupTests(unittest.TestCase):
    def setUp(self):
        p = patch.object(setup, 'hosted_guard')
        p.start()
        self.addCleanup(p.stop)

    def test_fixed_sql_secrets_in_environment_not_argv_or_script(self):
        with patch.object(setup.secrets, 'token_hex', side_effect=[MIGRATOR, RUNTIME, NONCE]), \
                patch.object(setup, '_run', side_effect=[result(stdout=COMMITTED),
                                 result(stdout='t\n'), result(2, stderr='role "qb_local_runtime" is not permitted to log in')]) as run:
            setup.provision(CID, ADMIN, SYS)
        self.assertEqual(run.call_count, 3)
        initial, migrator, runtime = run.call_args_list
        args, env = initial.args
        self.assertEqual(env, {'PGPASSWORD': ADMIN, 'QB_FRESH_MIGRATOR': MIGRATOR,
                               'QB_FRESH_RUNTIME': RUNTIME, 'QB_FRESH_MARKER': 'qb-local-provision:'+NONCE,
                               'QB_FRESH_SYSTEM': SYS})
        sql = initial.kwargs['input_text']
        self.assertIn('CREATE DATABASE quizblast_local OWNER qb_local_migrator TEMPLATE template0', sql)
        self.assertIn('CREATE ROLE qb_local_runtime NOLOGIN NOINHERIT NOSUPERUSER', sql)
        self.assertIn('ALTER ROLE qb_local_migrator LOGIN;', sql)
        self.assertNotIn('ALTER ROLE qb_local_runtime LOGIN', sql)
        self.assertIn('pg_try_advisory_lock(62060503)', sql)
        self.assertIn('pg_try_advisory_xact_lock(62060503)', sql)
        for call in run.call_args_list:
            argv, env = call.args
            for secret in (ADMIN, MIGRATOR, RUNTIME, NONCE):
                self.assertNotIn(secret, ' '.join(argv))
                self.assertNotIn(secret, call.kwargs['input_text'])
        self.assertEqual(migrator.args[1]['PGPASSWORD'], MIGRATOR)
        self.assertEqual(runtime.args[1]['PGPASSWORD'], RUNTIME)
        self.assertIn('BEGIN READ ONLY;', migrator.kwargs['input_text'])

    def test_collision_before_sql_and_invalid_system(self):
        with patch.object(setup.secrets, 'token_hex', return_value=ADMIN), patch.object(setup, '_run') as run:
            with self.assertRaisesRegex(FreshTargetError, '^ROLE_SETUP_SECRET_COLLISION$'):
                setup.provision(CID, ADMIN, SYS)
            with self.assertRaisesRegex(FreshTargetError, '^ROLE_SETUP_SYSTEM$'):
                setup.provision(CID, ADMIN, 'invalid')
            run.assert_not_called()

    def test_no_login_probes_after_uncertain_commit(self):
        for response in [result(1, stderr='secret detail'), result(stdout=''), result(stdout='unexpected')]:
            with self.subTest(response=response.returncode), \
                    patch.object(setup.secrets, 'token_hex', side_effect=[MIGRATOR, RUNTIME, NONCE]), \
                    patch.object(setup, '_run', return_value=response) as run:
                with self.assertRaisesRegex(FreshTargetError, '^ROLE_SETUP_NOT_COMMITTED$'):
                    setup.provision(CID, ADMIN, SYS)
                run.assert_called_once()

    def test_partial_stages_are_distinguished_without_leak(self):
        for stdout, reason in [('ROLE_SETUP_ROLES_COMMITTED\n', 'ROLE_SETUP_PARTIAL_ROLES'),
                               ('ROLE_SETUP_ROLES_COMMITTED\nROLE_SETUP_DATABASE_CREATED\n',
                                'ROLE_SETUP_PARTIAL_DATABASE')]:
            with patch.object(setup.secrets, 'token_hex', side_effect=[MIGRATOR, RUNTIME, NONCE]), \
                    patch.object(setup, '_run', return_value=result(1, stdout, 'sensitive')):
                with self.assertRaisesRegex(FreshTargetError, '^'+reason+'$'):
                    setup.provision(CID, ADMIN, SYS)

    def test_runtime_rejection_must_be_nologin_not_unavailable(self):
        for answer in [result(0, '1\n'), result(2, stderr='connection refused')]:
            with patch.object(setup.secrets, 'token_hex', side_effect=[MIGRATOR, RUNTIME, NONCE]), \
                    patch.object(setup, '_run', side_effect=[
                        result(stdout=COMMITTED), result(stdout='t'), answer]):
                with self.assertRaisesRegex(FreshTargetError, '^ROLE_SETUP_RUNTIME$'):
                    setup.provision(CID, ADMIN, SYS)

    def test_arbitrary_sql_refused_before_transport(self):
        with patch.object(setup, '_run') as run:
            with self.assertRaisesRegex(FreshTargetError, '^ROLE_SETUP_SCOPE$'):
                setup._psql(CID, 'postgres', 'postgres', 'DROP DATABASE quizblast_local', {})
            run.assert_not_called()


class ProvisionAdmin(FakeAdmin):
    def __init__(self, engine, fault=None):
        super().__init__(engine)
        self.provision_fault = fault

    def provision_local(self, cid, system_id):
        self.calls.append('provision')
        if self.provision_fault == 'partial':
            raise FreshTargetError('ROLE_SETUP_NOT_COMMITTED')
        if self.provision_fault == 'restart':
            self.engine.data['container'][0]['State']['StartedAt'] = '2026-12-28T12:00:01Z'


class ProvisionLifecycleTests(unittest.TestCase):
    def setUp(self):
        for target, value in [('ci_tools.fresh_target_lifecycle.hosted_guard', None),
                              ('ci_tools.fresh_target_lifecycle._CONSUMED_OPERATIONS', set())]:
            p = patch(target) if value is None else patch(target, value)
            p.start()
            self.addCleanup(p.stop)

    def test_provision_only_after_authenticated_bootstrap_and_replay(self):
        f = FixtureEngine()
        admin = ProvisionAdmin(f)
        life = FreshTargetLifecycle(f, f.command)
        with patch('ci_tools.fresh_target_lifecycle.AdminBootstrap', return_value=admin):
            life.run_provision()
            self.assertEqual(life.state, 'PROVISIONED_TERMINAL')
            self.assertEqual(admin.calls, ['create', 'start', 'verify', 'provision', 'verify'])
            with self.assertRaisesRegex(FreshTargetError, '^LIFECYCLE_REPLAY$'):
                life.run_provision()
            self.assertEqual(admin.calls, ['create', 'start', 'verify', 'provision', 'verify'])

    def test_partial_failure_or_target_change_quarantines_no_retry(self):
        for fault, reason in [('partial', 'ROLE_SETUP_NOT_COMMITTED'),
                              ('restart', 'ROLE_SETUP_TARGET_CHANGED')]:
            with self.subTest(fault=fault):
                f = FixtureEngine()
                admin = ProvisionAdmin(f, fault)
                life = FreshTargetLifecycle(f, f.command)
                with patch('ci_tools.fresh_target_lifecycle.AdminBootstrap', return_value=admin):
                    with self.assertRaisesRegex(FreshTargetError, '^'+reason+'$'):
                        life.run_provision()
                    self.assertEqual(life.state, 'QUARANTINED')
                    before = list(admin.calls)
                    with self.assertRaisesRegex(FreshTargetError, '^LIFECYCLE_REPLAY$'):
                        life.run_provision()
                    self.assertEqual(admin.calls, before)
