"""Synthetic consistency tests only: no Docker, DB or operator resources."""
from copy import deepcopy
from dataclasses import FrozenInstanceError
import unittest

from local_tools import fresh_target_contract as c


def fixture():
    operation, data_id, socket_id = 'a' * 32, 'b' * 32, 'c' * 32
    project = 'qb-fresh-' + operation
    engine = 'synthetic-engine:1'
    cid = 'd' * 64
    intent = dict(version=1, action='fresh-local', operation_id=operation,
                  project=project, engine_id=engine, data_allocation_id=data_id,
                  socket_allocation_id=socket_id, data_volume=project + '-pgdata',
                  socket_volume=project + '-pgsocket')
    identity = dict(version=1, operation_id=operation, project=project, engine_id=engine)
    volumes, receipts = {}, {}
    for purpose, allocation, suffix in (('data', data_id, 'pgdata'),
                                         ('socket', socket_id, 'pgsocket')):
        name = intent[purpose + '_volume']
        volumes[purpose] = dict(name=name, driver='local', scope='local',
                                created_at='2026-12-28T11:00:00.123456789Z',
                                labels={'com.quizblast.fresh.project': project,
                                        'com.quizblast.fresh.operation': operation,
                                        'com.quizblast.fresh.allocation': allocation,
                                        'com.quizblast.fresh.purpose': suffix},
                                options={}, mountpoint='/var/lib/docker/volumes/' + name + '/_data')
        receipts[purpose] = dict(success=True, operation_id=operation, engine_id=engine,
                                 name=name, allocation_id=allocation)
    observation = dict(identity, inventory=dict.fromkeys((
        'complete', 'project_absent', 'containers_absent', 'networks_absent',
        'data_absent', 'socket_absent', 'consumers_absent'), True),
        receipts=receipts, volumes=volumes)
    mounts = [dict(type='volume', name=volumes[purpose]['name'], driver='local',
                   source=volumes[purpose]['mountpoint'], destination=destination, rw=True)
              for purpose, destination in (('data', '/var/lib/postgresql/data'),
                                           ('socket', '/var/run/postgresql'))]
    bound = dict(identity, volumes=deepcopy(volumes), container=dict(
        id=cid, labels={'com.docker.compose.project': project,
                        'com.docker.compose.service': 'postgres',
                        'com.quizblast.fresh.operation': operation}, status='created',
        running=False, restarting=False, restart_count=0, network_mode='none',
        published_ports=[], mounts=mounts), consumers=dict(data=[cid], socket=[cid]))
    return intent, observation, bound


class FreshTargetTests(unittest.TestCase):
    def setUp(self):
        self.i, self.a, self.b = fixture()

    def rejects(self, reason=None):
        with self.assertRaises(c.FreshTargetError) as error:
            c.validate_bound(self.i, self.a, self.b)
        if reason:
            self.assertEqual(str(error.exception), reason)
        return str(error.exception)

    def test_ft01_success_and_immutable_representation(self):
        before = deepcopy((self.i, self.a, self.b))
        allocated = c.validate_allocation(self.i, self.a)
        bound = c.validate_bound(self.i, self.a, self.b)
        self.assertIsInstance(bound, c.BoundMatch)
        self.assertEqual(bound.allocation, allocated)
        self.assertEqual(bound.container_id, 'd' * 64)
        self.assertEqual((self.i, self.a, self.b), before)
        with self.assertRaises(FrozenInstanceError):
            bound.container_id = 'e' * 64
        with self.assertRaises(FrozenInstanceError):
            bound.allocation.data.name = 'other'
        self.a['volumes']['data']['labels']['com.quizblast.fresh.purpose'] = 'bad'
        self.assertIn(('com.quizblast.fresh.purpose', 'pgdata'), bound.allocation.data.labels)

    def test_ft01_mount_order_not_significant(self):
        first = c.validate_bound(self.i, self.a, self.b)
        self.b['container']['mounts'].reverse()
        self.assertEqual(c.validate_bound(self.i, self.a, self.b), first)

    def test_ft02_missing_or_extra_intent(self):
        for key in tuple(self.i):
            with self.subTest(key=key):
                self.i, self.a, self.b = fixture()
                del self.i[key]
                self.rejects('INTENT_SHAPE')
        self.i, self.a, self.b = fixture()
        self.i['confirm'] = True
        self.rejects('INTENT_SHAPE')

    def test_ft02_bad_intent_fields(self):
        for key, value, reason in (
            ('version', True, 'INTENT_VERSION'), ('version', '1', 'INTENT_VERSION'),
            ('version', 2, 'INTENT_VERSION'), ('action', 'restore', 'INTENT_ACTION'),
            ('operation_id', 'A' * 32, 'INTENT_ID'), ('operation_id', '0' * 32, 'INTENT_ID'),
            ('data_allocation_id', 'b' * 31, 'INTENT_ID'),
            ('socket_allocation_id', 'b' * 32, 'INTENT_ID_COLLISION'),
            ('data_allocation_id', 'a' * 32, 'INTENT_ID_COLLISION'),
            ('project', 'quizblast', 'INTENT_PROJECT'),
            ('data_volume', 'quizblast_postgres_data', 'INTENT_VOLUME'),
            ('socket_volume', [], 'INTENT_VOLUME'), ('engine_id', '', 'INTENT_ENGINE'),
            ('engine_id', 'tcp://other', 'INTENT_ENGINE'), ('engine_id', 'a' * 129, 'INTENT_ENGINE')):
            with self.subTest(key=key, reason=reason):
                self.i, self.a, self.b = fixture()
                self.i[key] = value
                self.rejects(reason)

    def test_ft03_absence_must_be_explicit(self):
        for flag in self.a['inventory']:
            for value in (False, None, 1, 'true'):
                with self.subTest(flag=flag, value=value):
                    self.i, self.a, self.b = fixture()
                    self.a['inventory'][flag] = value
                    self.rejects('INVENTORY_NOT_FRESH')
        del self.a['inventory']['complete']
        self.rejects('INVENTORY_SHAPE')

    def test_ft03_receipt_identity(self):
        for purpose in ('data', 'socket'):
            for key, value in (('success', False), ('success', 1),
                               ('operation_id', 'e' * 32), ('engine_id', 'other'),
                               ('name', 'legacy'), ('allocation_id', '0' * 32)):
                with self.subTest(purpose=purpose, key=key):
                    self.i, self.a, self.b = fixture()
                    self.a['receipts'][purpose][key] = value
                    self.rejects('RECEIPT_FAILED' if key == 'success' else 'RECEIPT_IDENTITY')
        self.i, self.a, self.b = fixture()
        del self.a['receipts']['data']
        self.rejects('RECEIPTS_SHAPE')

    def test_ft03_observation_mismatch_or_cross_operation_replay(self):
        for which in ('allocation', 'bound'):
            for key, wrong in (('version', True), ('operation_id', 'e' * 32),
                               ('project', 'other'), ('engine_id', 'other')):
                with self.subTest(which=which, key=key):
                    self.i, self.a, self.b = fixture()
                    (self.a if which == 'allocation' else self.b)[key] = wrong
                    self.rejects('OBSERVATION_VERSION' if key == 'version' else 'OBSERVATION_IDENTITY')

    def test_ft04_volume_properties(self):
        for stage in ('allocation', 'bound'):
            for key, value, reason in (
                ('name', 'legacy', 'VOLUME_NAME'), ('driver', 'nfs', 'VOLUME_DRIVER'),
                ('scope', 'global', 'VOLUME_SCOPE'), ('options', {'device': '/old'}, 'VOLUME_OPTIONS'),
                ('options', None, 'VOLUME_OPTIONS'), ('created_at', '', 'VOLUME_TIMESTAMP'),
                ('created_at', '2026-12-28T11:00:00', 'VOLUME_TIMESTAMP'),
                ('created_at', '2026-13-28T11:00:00Z', 'VOLUME_TIMESTAMP'),
                ('created_at', '2026-12-28T11:00:00+00:99', 'VOLUME_TIMESTAMP'),
                ('mountpoint', '../legacy', 'VOLUME_MOUNTPOINT'),
                ('mountpoint', '/var/lib/../legacy', 'VOLUME_MOUNTPOINT'),
                ('mountpoint', '/a//b', 'VOLUME_MOUNTPOINT')):
                with self.subTest(stage=stage, key=key, value=value):
                    self.i, self.a, self.b = fixture()
                    (self.a if stage == 'allocation' else self.b)['volumes']['data'][key] = value
                    self.rejects(reason)

    def test_ft04_labels_exact(self):
        for key in tuple(self.a['volumes']['data']['labels']):
            for mode in ('missing', 'wrong'):
                with self.subTest(key=key, mode=mode):
                    self.i, self.a, self.b = fixture()
                    labels = self.a['volumes']['data']['labels']
                    if mode == 'missing':
                        del labels[key]
                    else:
                        labels[key] = 'other'
                    self.rejects('VOLUME_LABELS')
        self.i, self.a, self.b = fixture()
        self.a['volumes']['socket']['labels']['unknown'] = 'extra'
        self.rejects('VOLUME_LABELS')

    def test_ft04_distinct_volumes_and_mountpoints(self):
        self.a['volumes']['socket']['name'] = self.i['data_volume']
        self.rejects('VOLUME_NAME')
        for suffix in ('', '/nested'):
            self.i, self.a, self.b = fixture()
            self.a['volumes']['socket']['mountpoint'] = self.a['volumes']['data']['mountpoint'] + suffix
            self.rejects('VOLUME_COLLISION')

    def test_ft04_changed_fingerprint_and_missing_inspect(self):
        for key, altered in (('created_at', '2026-12-28T11:00:00.123456780Z'),
                             ('mountpoint', '/new/daemon/path')):
            with self.subTest(key=key):
                self.i, self.a, self.b = fixture()
                self.b['volumes']['data'][key] = altered
                self.rejects('VOLUME_CHANGED')
        self.i, self.a, self.b = fixture()
        del self.b['volumes']['socket']
        self.rejects('VOLUMES_SHAPE')

    def test_ft05_container_identity_and_state(self):
        for key, value, reason in (
            ('id', 'd' * 12, 'CONTAINER_ID'), ('id', '0' * 64, 'CONTAINER_ID'),
            ('status', 'exited', 'CONTAINER_STATE'), ('running', True, 'CONTAINER_STATE'),
            ('restarting', True, 'CONTAINER_STATE'), ('restart_count', 1, 'CONTAINER_STATE'),
            ('restart_count', False, 'CONTAINER_STATE'), ('network_mode', 'host', 'CONTAINER_NETWORK'),
            ('published_ports', ['5432:5432'], 'CONTAINER_PORTS')):
            with self.subTest(key=key):
                self.i, self.a, self.b = fixture()
                self.b['container'][key] = value
                self.rejects(reason)
        for label in tuple(self.b['container']['labels']):
            self.i, self.a, self.b = fixture()
            self.b['container']['labels'][label] = 'other'
            self.rejects('CONTAINER_LABELS')

    def test_ft05_mount_validation(self):
        for key, value, reason in (
            ('type', 'bind', 'MOUNT_TYPE'), ('name', '', 'MOUNT_NAME'),
            ('name', 'legacy', 'MOUNT_NAME'), ('driver', 'other', 'MOUNT_DRIVER'),
            ('source', '/elsewhere', 'MOUNT_SOURCE'), ('destination', '/tmp', 'MOUNT_DESTINATION'),
            ('destination', [], 'MOUNT_DESTINATION'), ('rw', False, 'MOUNT_ACCESS'),
            ('rw', 1, 'MOUNT_ACCESS')):
            with self.subTest(key=key):
                self.i, self.a, self.b = fixture()
                self.b['container']['mounts'][0][key] = value
                self.rejects(reason)
        self.i, self.a, self.b = fixture()
        mounts = self.b['container']['mounts']
        mounts[0]['destination'], mounts[1]['destination'] = mounts[1]['destination'], mounts[0]['destination']
        self.rejects('MOUNT_NAME')
        self.i, self.a, self.b = fixture()
        self.b['container']['mounts'][1]['destination'] = self.b['container']['mounts'][0]['destination']
        self.rejects('MOUNT_DESTINATION')

    def test_ft05_wrong_mount_count_or_extra_fields(self):
        self.b['container']['mounts'].pop()
        self.rejects('MOUNT_COUNT')
        self.i, self.a, self.b = fixture()
        self.b['container']['mounts'].append(deepcopy(self.b['container']['mounts'][0]))
        self.rejects('MOUNT_COUNT')
        self.i, self.a, self.b = fixture()
        self.b['container']['mounts'][0]['options'] = 'unexpected'
        self.rejects('MOUNT_SHAPE')

    def test_ft05_unexpected_consumer(self):
        for ids in ([], ['e' * 64], ['d' * 64, 'e' * 64], ['d' * 64, 'd' * 64]):
            self.i, self.a, self.b = fixture()
            self.b['consumers']['socket'] = ids
            self.rejects('UNEXPECTED_CONSUMER')
        self.i, self.a, self.b = fixture()
        self.b['container']['id'] = 'e' * 64
        self.rejects('UNEXPECTED_CONSUMER')

    def test_ft06_sanitized_rejection_of_extra_fields_and_text(self):
        secret_like = 'postgresql://example:FAKE_SECRET@invalid/;echo nothing'
        for target in ('intent', 'allocation', 'bound'):
            self.i, self.a, self.b = fixture()
            obj = {'intent': self.i, 'allocation': self.a, 'bound': self.b}[target]
            obj['unexpected_' + secret_like] = secret_like
            msg = self.rejects()
            self.assertNotIn(secret_like, msg)
            self.assertNotIn('FAKE_SECRET', msg)
        self.i, self.a, self.b = fixture()
        self.i['engine_id'] = secret_like
        self.assertEqual(self.rejects(), 'INTENT_ENGINE')

    def test_ft06_malformed_shapes(self):
        for value in (None, [], True, 'text', {1: 'unexpected'}):
            self.i = value
            self.rejects('INTENT_SHAPE')
        self.i, self.a, self.b = fixture()
        self.a['volumes']['data'] = None
        self.rejects('VOLUME_SHAPE')
        self.i, self.a, self.b = fixture()
        self.b['container']['mounts'][0] = []
        self.rejects('MOUNT_SHAPE')


if __name__ == '__main__':
    unittest.main()
