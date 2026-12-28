"""Fault injection through the real lifecycle and adapter normalization."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from ci_tools.fresh_target_lifecycle import FreshTargetLifecycle, _PROCESS_LOCK
from local_tools.docker_evidence import DockerEvidence
from local_tools.fresh_target_contract import FreshTargetError
from local_tools.test_docker_evidence import container, IMAGE, CID


class FixtureEngine(DockerEvidence):
    def __init__(self, fault=None):
        self.events = []
        self.data = {'volume': [], 'network': [], 'container': []}
        self.fault = fault
        self.intent = None
        self.checkpoints = 0

    def engine(self):
        return 'engine-fixture'

    def inventory(self, intent):
        self.intent = intent
        return deepcopy(self.data)

    def allocation_checkpoint(self, intent, purposes):
        self.checkpoints += 1
        if self.fault == 'preexisting' and not purposes:
            self.data['volume'].append(self.raw_volume(intent['data_volume'], {}))
        if self.fault == 'changed' and purposes == ('data',) and self.checkpoints == 3:
            self.data['volume'][0]['CreatedAt'] = '2026-12-28T00:00:01Z'
        if self.fault == 'consumer' and purposes == ('data',):
            c = container()
            c['Mounts'][0]['Name'] = intent['data_volume']
            self.data['container'].append(c)
        if self.fault == 'extra' and purposes == ('data', 'socket'):
            self.data['volume'].append(self.raw_volume(intent['project'] + '-extra', {}))
        return super().allocation_checkpoint(intent, purposes)

    @staticmethod
    def raw_volume(name, labels):
        return dict(Name=name, Driver='local', Scope='local',
                    CreatedAt='2026-12-28T00:00:00Z', Labels=labels,
                    Options=None, Mountpoint='/volumes/' + name + '/_data')

    def command(self, *args):
        self.events.append(args[:2])
        if args[:2] == ('image', 'inspect'):
            return IMAGE
        if args[:2] == ('volume', 'create'):
            labels = dict(arg.split('=', 1) for index, arg in enumerate(args)
                          if index and args[index - 1] == '--label')
            self.data['volume'].append(self.raw_volume(args[-1], labels))
            return 'wrong-receipt' if self.fault == 'receipt' else args[-1]
        if args[:2] == ('container', 'create'):
            c = container()
            c['Name'] = '/' + self.intent['project'] + '-postgres'
            c['Config.Labels'] = dict(arg.split('=', 1) for index, arg in enumerate(args)
                                      if index and args[index-1] == '--label')
            for index, purpose in enumerate(('data', 'socket')):
                name = self.intent[purpose + '_volume']
                c['Mounts'][index]['Name'] = name
                c['Mounts'][index]['Source'] = '/volumes/' + name + '/_data'
                c['HostConfig.Mounts'][index]['Source'] = name
            self.data['container'].append(c)
            return CID
        raise AssertionError('unexpected command')


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.guard = patch('ci_tools.fresh_target_lifecycle.hosted_guard')
        self.guard.start()
        self.addCleanup(self.guard.stop)
        registry = patch('ci_tools.fresh_target_lifecycle._CONSUMED_OPERATIONS', set())
        registry.start()
        self.addCleanup(registry.stop)

    def test_fixture_command_cannot_start_or_delete(self):
        from ci_tools.test_fresh_docker_evidence import fixture_command
        with patch('ci_tools.test_fresh_docker_evidence.hosted_guard'), patch('subprocess.run') as run:
            for args in [('container', 'start', CID), ('container', 'rm', CID),
                         ('volume', 'rm', 'data'), ('container', 'exec', CID, 'psql')]:
                with self.assertRaisesRegex(FreshTargetError, '^FIXTURE_COMMAND_SCOPE$'):
                    fixture_command(*args)
            run.assert_not_called()

    def test_success_then_replay_does_not_touch_engine(self):
        f = FixtureEngine()
        life = FreshTargetLifecycle(f, f.command)
        self.assertEqual(life.run().container_id, CID)
        self.assertEqual(life.state, 'BOUND_TERMINAL')
        self.assertEqual(f.events, [('image', 'inspect'), ('volume', 'create'),
                                    ('volume', 'create'), ('container', 'create')])
        before = (list(f.events), f.checkpoints, deepcopy(f.data))
        with self.assertRaisesRegex(FreshTargetError, '^LIFECYCLE_REPLAY$'):
            life.run()
        self.assertEqual((f.events, f.checkpoints, f.data), before)
        self.assertEqual(life.state, 'BOUND_TERMINAL')

    def test_mount_order_variation_across_repeat_and_prestart(self):
        from ci_tools.test_fresh_role_setup import ProvisionAdmin

        class PermutedEngine(FixtureEngine):
            def __init__(self):
                super().__init__()
                self.bound_count = 0

            def bound(self, *args):
                evidence = super().bound(*args)
                self.bound_count += 1
                # Docker may present the same two mounts in either order.
                # Both repeat and immediate pre-start must use semantic proof.
                if self.bound_count > 1:
                    evidence['container']['mounts'].reverse()
                return evidence

        f = PermutedEngine()
        admin = ProvisionAdmin(f)
        life = FreshTargetLifecycle(f, f.command)
        with patch('ci_tools.fresh_target_lifecycle.AdminBootstrap', return_value=admin):
            self.assertEqual(life.run_provision().container_id, CID)
        self.assertEqual(life.state, 'PROVISIONED_TERMINAL')
        self.assertEqual(admin.calls, ['create', 'start', 'verify', 'provision', 'verify'])
        self.assertEqual(f.bound_count, 3)

    def test_real_mount_changes_at_repeat_or_prestart_still_rejected(self):
        from ci_tools.test_fresh_role_setup import ProvisionAdmin

        class ChangedEngine(FixtureEngine):
            def __init__(self, phase):
                super().__init__()
                self.bound_count = 0
                self.phase = phase

            def bound(self, *args):
                evidence = super().bound(*args)
                self.bound_count += 1
                if self.bound_count == self.phase:
                    evidence['container']['mounts'].reverse()
                    evidence['container']['mounts'][0]['rw'] = False
                return evidence

        for phase in (2, 3):
            with self.subTest(phase=phase):
                f = ChangedEngine(phase)
                admin = ProvisionAdmin(f)
                life = FreshTargetLifecycle(f, f.command)
                with patch('ci_tools.fresh_target_lifecycle.AdminBootstrap', return_value=admin):
                    with self.assertRaisesRegex(FreshTargetError, '^MOUNT_ACCESS$'):
                        life.run_provision()
                self.assertEqual(life.state, 'QUARANTINED')
                self.assertEqual(admin.calls, ['create'])

    def test_partial_faults_quarantine_no_resume(self):
        for fault, reason, mutations in [
                ('preexisting', 'DOCKER_CHECKPOINT_CONFLICT', 0),
                ('receipt', 'LIFECYCLE_RECEIPT', 1),
                ('changed', 'LIFECYCLE_VOLUME_CHANGED', 1),
                ('consumer', 'DOCKER_CHECKPOINT_CONFLICT', 1),
                ('extra', 'DOCKER_CHECKPOINT_CONFLICT', 2)]:
            with self.subTest(fault=fault):
                f = FixtureEngine(fault)
                life = FreshTargetLifecycle(f, f.command)
                with self.assertRaisesRegex(FreshTargetError, '^' + reason + '$'):
                    life.run()
                self.assertEqual(life.state, 'QUARANTINED')
                self.assertEqual(f.events.count(('volume', 'create')), mutations)
                self.assertNotIn(('container', 'create'), f.events)
                before = (list(f.events), f.checkpoints)
                with self.assertRaisesRegex(FreshTargetError, '^LIFECYCLE_REPLAY$'):
                    life.run()
                self.assertEqual((f.events, f.checkpoints), before)

    def test_process_lock_busy_consumes_without_access(self):
        f = FixtureEngine()
        life = FreshTargetLifecycle(f, f.command)
        with _PROCESS_LOCK:
            with self.assertRaisesRegex(FreshTargetError, '^LIFECYCLE_BUSY$'):
                life.run()
        self.assertEqual(life.state, 'QUARANTINED')
        self.assertEqual(f.events, [])
        self.assertIsNone(f.intent)

    def test_host_guard_failure_consumes_without_access(self):
        f = FixtureEngine()
        life = FreshTargetLifecycle(f, f.command)
        with patch('ci_tools.fresh_target_lifecycle.hosted_guard',
                   side_effect=FreshTargetError('DOCKER_HOSTED_ONLY')):
            with self.assertRaisesRegex(FreshTargetError, '^DOCKER_HOSTED_ONLY$'):
                life.run()
        self.assertEqual(life.state, 'QUARANTINED')
        self.assertEqual(f.events, [])
        self.assertIsNone(f.intent)

    def test_duplicate_minted_id_rejected_even_after_failed_attempt(self):
        ids = ['1'*32, '2'*32, '3'*32]
        first = FixtureEngine('preexisting')
        second = FixtureEngine()
        with patch('ci_tools.fresh_target_lifecycle.secrets.token_hex', side_effect=ids + ids):
            with self.assertRaisesRegex(FreshTargetError, '^DOCKER_CHECKPOINT_CONFLICT$'):
                FreshTargetLifecycle(first, first.command).run()
            later = FreshTargetLifecycle(second, second.command)
            with self.assertRaisesRegex(FreshTargetError, '^LIFECYCLE_OPERATION_REPLAY$'):
                later.run()
        self.assertEqual(later.state, 'QUARANTINED')
        self.assertEqual(second.events, [])
        self.assertIsNone(second.intent)

    def test_invalid_operation_id_never_mutates(self):
        f = FixtureEngine()
        life = FreshTargetLifecycle(f, f.command)
        with patch('ci_tools.fresh_target_lifecycle.secrets.token_hex', return_value='a'*32):
            with self.assertRaisesRegex(FreshTargetError, '^INTENT_ID_COLLISION$'):
                life.run()
        self.assertEqual(f.events, [])
        self.assertEqual(life.state, 'QUARANTINED')

    def test_bound_extra_project_resource_rejected(self):
        f = FixtureEngine()
        orig = f.command
        def command(*args):
            value = orig(*args)
            if args[:2] == ('container', 'create'):
                f.data['volume'].append(f.raw_volume(f.intent['project'] + '-foreign', {}))
            return value
        life = FreshTargetLifecycle(f, command)
        with self.assertRaisesRegex(FreshTargetError, '^DOCKER_BOUND_CONFLICT$'):
            life.run()
        self.assertEqual(life.state, 'QUARANTINED')
        self.assertEqual(f.events[-1], ('container', 'create'))


if __name__ == '__main__':
    unittest.main()
