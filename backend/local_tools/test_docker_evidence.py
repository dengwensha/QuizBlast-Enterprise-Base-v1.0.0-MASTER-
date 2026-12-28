"""Negative controls for the read-only Docker evidence boundary."""
from copy import deepcopy
import unittest
import subprocess
from unittest.mock import patch

from .docker_evidence import (DockerEvidence, decode_json, normalize_container,
                              normalize_volume, _invoke, _CONTAINER_FORMAT)
from .fresh_target_contract import FreshTargetError

IMAGE = 'sha256:' + 'a' * 64
CID = 'b' * 64


def container():
    return {
        'Id': CID, 'Name': '/fixture', 'Image': IMAGE, 'Config.Labels': {},
        'State': dict(Status='created', Running=False, Restarting=False, Paused=False,
                      Dead=False, OOMKilled=False, Pid=0),
        'RestartCount': 0, 'HostConfig.NetworkMode': 'none',
        'HostConfig.PortBindings': {}, 'HostConfig.PublishAllPorts': False,
        'HostConfig.Privileged': False, 'HostConfig.Binds': None,
        'HostConfig.VolumesFrom': None, 'NetworkSettings.Ports': {},
        'NetworkSettings.Networks': {'none': {}},
        'HostConfig.Mounts': [
            dict(Type='volume', Source='data', Target='/var/lib/postgresql/data',
                 VolumeOptions={'NoCopy': True}),
            dict(Type='volume', Source='socket', Target='/var/run/postgresql',
                 VolumeOptions={'NoCopy': True})],
        'Mounts': [dict(Type='volume', Name='data', Driver='local',
                        Source='/var/lib/docker/volumes/data/_data',
                        Destination='/var/lib/postgresql/data', RW=True),
                   dict(Type='volume', Name='socket', Driver='local',
                        Source='/var/lib/docker/volumes/socket/_data',
                        Destination='/var/run/postgresql', RW=True)],
    }


class DockerEvidenceTests(unittest.TestCase):
    def test_json_duplicate_and_nonfinite_rejected(self):
        for raw in ('{"a":1,"a":2}', '{"nested":{"a":1,"a":2}}', 'NaN', '{'):
            with self.subTest(raw=raw), self.assertRaisesRegex(FreshTargetError, '^DOCKER_JSON$'):
                decode_json(raw)

    def test_hosted_guard_and_read_only(self):
        with patch.dict('os.environ', {}, clear=True), patch('subprocess.run') as run:
            with self.assertRaisesRegex(FreshTargetError, '^DOCKER_HOSTED_ONLY$'):
                DockerEvidence()
            run.assert_not_called()
        with patch.dict('os.environ', {'GITHUB_ACTIONS': 'true',
                                       'RUNNER_ENVIRONMENT': 'github-hosted'}, clear=True):
            with patch('subprocess.run') as run:
                with self.assertRaisesRegex(FreshTargetError, '^DOCKER_READ_ONLY$'):
                    _invoke(['container', 'start', CID])
                run.assert_not_called()
            with patch.dict('os.environ', {'DOCKER_HOST': 'tcp://foreign'}):
                with self.assertRaisesRegex(FreshTargetError, '^DOCKER_HOSTED_ONLY$'):
                    DockerEvidence()

    def test_optional_mount_spec_is_not_binding_evidence(self):
        # Docker may omit HostConfig.Mounts from existing containers. The
        # projection must not directly dereference the optional map key.
        self.assertIn('{{json (index .HostConfig "Mounts")}}', _CONTAINER_FORMAT)
        self.assertNotIn('{{json .HostConfig.Mounts}}', _CONTAINER_FORMAT)
        c = container()
        c['HostConfig.Mounts'] = None
        with self.assertRaisesRegex(FreshTargetError, '^DOCKER_SHAPE$'):
            normalize_container(c, IMAGE)
        from .fresh_target_contract import Intent
        i = Intent('a'*32, 'qb-fresh-'+'a'*32, 'engine', 'b'*32, 'c'*32, 'data', 'socket')
        self.assertEqual(DockerEvidence._consumers({'container': [c]}, i),
                         {'data': [CID], 'socket': [CID]})

    def test_command_failure_is_specific_and_sanitized(self):
        with patch('local_tools.docker_evidence.hosted_guard'):
            with patch('subprocess.run', return_value=subprocess.CompletedProcess(
                    [], 1, 'sensitive stdout', 'sensitive stderr')):
                with self.assertRaisesRegex(FreshTargetError, '^DOCKER_CONTAINER_INSPECT_FAILED$'):
                    _invoke(['container', 'inspect', CID])
            with patch('subprocess.run', side_effect=subprocess.TimeoutExpired(
                    ['sensitive command'], 30)):
                with self.assertRaisesRegex(FreshTargetError, '^DOCKER_NETWORK_LIST_TIMEOUT$'):
                    _invoke(['network', 'ls', '-q'])

    def test_normalization(self):
        v = dict(Name='data', Driver='local', Scope='local', CreatedAt='2026-12-28T12:00:00Z',
                 Labels={}, Options=None, Mountpoint='/var/lib/docker/volumes/data/_data')
        self.assertEqual(normalize_volume(v)['options'], {})
        v['Options'] = ['unsupported']
        with self.assertRaisesRegex(FreshTargetError, '^DOCKER_OPTIONS$'):
            normalize_volume(v)
        c = normalize_container(container(), IMAGE)
        self.assertEqual(c['id'], CID)
        self.assertEqual(len(c['mounts']), 2)
        self.assertEqual(c['published_ports'], [])

    def test_container_dangerous_fields(self):
        for key, value, reason in (
            ('Image', 'sha256:'+'c'*64, 'DOCKER_IMAGE'),
            ('HostConfig.PortBindings', {'5432/tcp': [{}]}, 'DOCKER_PORTS'),
            ('NetworkSettings.Ports', {'5432/tcp': [{}]}, 'DOCKER_PORTS'),
            ('HostConfig.PublishAllPorts', True, 'DOCKER_PORTS'),
            ('NetworkSettings.Networks', {'bridge': {}}, 'DOCKER_NETWORK'),
            ('HostConfig.Binds', ['/host:/container'], 'DOCKER_ATTACHMENTS'),
            ('HostConfig.Privileged', True, 'DOCKER_ATTACHMENTS'),
            ('HostConfig.VolumesFrom', ['other'], 'DOCKER_ATTACHMENTS'),
            ('HostConfig.Mounts', [dict(Type='volume', VolumeOptions={})]*2,
             'DOCKER_ATTACHMENTS'),
        ):
            c = deepcopy(container())
            c[key] = value
            with self.subTest(key=key), self.assertRaisesRegex(FreshTargetError, '^'+reason+'$'):
                normalize_container(c, IMAGE)

    def test_stopped_consumer_detected(self):
        from .fresh_target_contract import Intent
        i = Intent('a'*32, 'qb-fresh-'+'a'*32, 'engine', 'b'*32, 'c'*32, 'data', 'socket')
        c = container()
        self.assertEqual(DockerEvidence._consumers({'container': [c]}, i),
                         {'data': [CID], 'socket': [CID]})

    def test_changed_engine_fails(self):
        with patch('local_tools.docker_evidence.hosted_guard'):
            adapter = DockerEvidence()
        with patch.object(adapter, 'engine', return_value='engine-other'):
            with self.assertRaisesRegex(FreshTargetError, '^DOCKER_ENGINE_CHANGED$'):
                adapter._same_engine('engine')


if __name__ == '__main__':
    unittest.main()
