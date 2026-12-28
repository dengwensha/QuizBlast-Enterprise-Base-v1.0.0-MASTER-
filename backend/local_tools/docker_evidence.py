"""Read-only Docker observations for the isolated hosted fresh-target fixture.

Not an installer, not an authorization token. The caller must own an exclusive
trusted engine and collect allocation receipts in the same invocation.
"""
import json
import os
import re
import subprocess

from .fresh_target_contract import FreshTargetError, validate_intent

_PREFIX = 'com.quizblast.fresh.'
_HOST = 'unix:///var/run/docker.sock'
_CONTAINER_FIELDS = (
    'Id', 'Name', 'Image', 'Config.Labels', 'State', 'RestartCount',
    'HostConfig.NetworkMode', 'HostConfig.PortBindings', 'HostConfig.PublishAllPorts',
    'HostConfig.Privileged', 'HostConfig.Binds', 'HostConfig.Mounts',
    'HostConfig.VolumesFrom', 'NetworkSettings.Ports', 'NetworkSettings.Networks',
    'Mounts',
)
# HostConfig.Mounts is omitted by Docker when no explicit mount specs exist.
# Use map indexing for this optional field only, preserving strict lookup for
# all other fields. An absent value becomes null, which cannot pass binding.
_CONTAINER_FORMAT = '{' + ','.join(
    json.dumps(field) + ':{{json ' +
    ('(index .HostConfig "Mounts")' if field == 'HostConfig.Mounts' else '.' + field) +
    '}}' for field in _CONTAINER_FIELDS
) + '}'
_COMMAND_CATEGORIES = {
    ('info', '--format'): 'DOCKER_INFO',
    ('volume', 'ls'): 'DOCKER_VOLUME_LIST',
    ('network', 'ls'): 'DOCKER_NETWORK_LIST',
    ('container', 'ls'): 'DOCKER_CONTAINER_LIST',
    ('volume', 'inspect'): 'DOCKER_VOLUME_INSPECT',
    ('network', 'inspect'): 'DOCKER_NETWORK_INSPECT',
    ('container', 'inspect'): 'DOCKER_CONTAINER_INSPECT',
    ('image', 'inspect'): 'DOCKER_IMAGE_INSPECT',
}


def _check(condition, category):
    if not condition:
        raise FreshTargetError(category)


def decode_json(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            _check(key not in result, 'DOCKER_JSON')
            result[key] = value
        return result

    def invalid_constant(_):
        raise FreshTargetError('DOCKER_JSON')

    try:
        return json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid_constant)
    except (ValueError, TypeError, RecursionError):
        raise FreshTargetError('DOCKER_JSON') from None


def hosted_guard():
    _check(os.environ.get('GITHUB_ACTIONS') == 'true'
           and os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted'
           and not any(k in os.environ for k in (
               'DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_TLS', 'DOCKER_TLS_VERIFY',
               'DOCKER_CERT_PATH', 'DOCKER_API_VERSION')), 'DOCKER_HOSTED_ONLY')


def _invoke(args):
    hosted_guard()
    category = _COMMAND_CATEGORIES.get(tuple(args[:2]))
    _check(category is not None, 'DOCKER_READ_ONLY')
    try:
        result = subprocess.run(
            ['docker', '--host', _HOST, *args], capture_output=True,
            timeout=30, check=False, text=True, encoding='utf-8',
        )
    except subprocess.TimeoutExpired:
        raise FreshTargetError(category + '_TIMEOUT') from None
    except (OSError, UnicodeError):
        raise FreshTargetError(category + '_EXECUTION') from None
    _check(result.returncode == 0, category + '_FAILED')
    _check(len(result.stdout) <= 2_000_000, category + '_OUTPUT_LIMIT')
    return result.stdout


def _id(value):
    _check(type(value) is str and re.fullmatch('[0-9a-f]{64}', value)
           and value != '0' * 64, 'DOCKER_ID')
    return value


def _name(value):
    _check(type(value) is str and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.-]{0,254}', value),
           'DOCKER_NAME')
    return value


def _dict(value):
    _check(type(value) is dict, 'DOCKER_SHAPE')
    return value


def _list(value):
    _check(type(value) is list, 'DOCKER_SHAPE')
    return value


def _labels(value):
    value = {} if value is None else _dict(value)
    _check(all(type(k) is str and type(v) is str for k, v in value.items()), 'DOCKER_LABELS')
    return value


def normalize_volume(raw):
    try:
        v = _dict(raw)
        options = v['Options']
        _check(options is None or type(options) is dict, 'DOCKER_OPTIONS')
        return dict(name=v['Name'], driver=v['Driver'], scope=v['Scope'],
                    created_at=v['CreatedAt'], labels=_labels(v['Labels']),
                    options={} if options is None else options, mountpoint=v['Mountpoint'])
    except KeyError:
        raise FreshTargetError('DOCKER_SHAPE') from None


def normalize_container(raw, expected_image, *, running=False):
    try:
        c = _dict(raw)
        _check(c['Image'] == expected_image and type(expected_image) is str
               and re.fullmatch('sha256:[0-9a-f]{64}', expected_image),
               'DOCKER_IMAGE')
        ports = c['HostConfig.PortBindings']
        active_ports = c['NetworkSettings.Ports']
        networks = c['NetworkSettings.Networks']
        _check((ports is None or ports == {}) and
               (active_ports is None or (type(active_ports) is dict
                and all(v is None for v in active_ports.values()))) and
               c['HostConfig.PublishAllPorts'] is False, 'DOCKER_PORTS')
        _check(networks is None or (type(networks) is dict and set(networks) <= {'none'}), 'DOCKER_NETWORK')
        _check(c['HostConfig.Privileged'] is False and
               c['HostConfig.Binds'] in (None, []) and
               c['HostConfig.VolumesFrom'] in (None, []), 'DOCKER_ATTACHMENTS')
        requested = _list(c['HostConfig.Mounts'])
        _check(len(requested) == 2 and all(
            type(m) is dict and m.get('Type') == 'volume' and
            m.get('ReadOnly', False) is False and
            type(m.get('VolumeOptions')) is dict and
            m['VolumeOptions'].get('NoCopy') is True and
            set(m['VolumeOptions']) <= {'NoCopy'} for m in requested),
            'DOCKER_ATTACHMENTS')
        state = _dict(c['State'])
        _check(state['Paused'] is False and state['Dead'] is False
               and state['OOMKilled'] is False and type(state['Pid']) is int
               and (state['Pid'] > 0 if running else state['Pid'] == 0),
               'DOCKER_STATE')
        mounts = [dict(type=m['Type'], name=m['Name'], driver=m['Driver'],
                       source=m['Source'], destination=m['Destination'], rw=m['RW'])
                  for m in map(_dict, _list(c['Mounts']))]
        _check(sorted((m.get('Source'), m.get('Target')) for m in requested
                      if type(m.get('Source')) is str and type(m.get('Target')) is str) ==
               sorted((m['name'], m['destination']) for m in mounts
                      if type(m['name']) is str and type(m['destination']) is str)
               and len(mounts) == 2 and all(type(m['name']) is str and
                   type(m['destination']) is str for m in mounts), 'DOCKER_ATTACHMENTS')
        result = dict(id=_id(c['Id']), labels=_labels(c['Config.Labels']),
                    status=state['Status'], running=state['Running'],
                    restarting=state['Restarting'], restart_count=c['RestartCount'],
                    network_mode=c['HostConfig.NetworkMode'], published_ports=[], mounts=mounts)
        if running:
            result.update(pid=state['Pid'], started_at=state['StartedAt'])
        return result
    except KeyError:
        raise FreshTargetError('DOCKER_SHAPE') from None


def _verify_installer(raw, intent, image, source, socket, image_labels):
    """Fixed stopped tool: exact socket + read-only CI source, no other mounts."""
    try:
        c = _dict(raw)
        _check(c['Image'] == image and type(image) is str
               and re.fullmatch('sha256:[0-9a-f]{64}', image), 'DOCKER_INSTALLER_IMAGE')
        _check(c['Name'] == '/' + intent.project + '-installer', 'DOCKER_INSTALLER_NAME')
        # Docker inherits labels from the immutable image. Require exactly
        # those inspected labels plus the controlled per-operation labels.
        expected_labels = dict(image_labels)
        _check(not any(k.startswith(_PREFIX) for k in expected_labels),
               'DOCKER_INSTALLER_IMAGE_LABELS')
        expected_labels.update({
            'com.quizblast.fresh.operation': intent.operation_id,
            'com.quizblast.fresh.project': intent.project,
            'com.quizblast.fresh.purpose': 'installer'})
        _check(_labels(c['Config.Labels']) == expected_labels, 'DOCKER_INSTALLER_LABELS')
        state = _dict(c['State'])
        _check(state['Status'] == 'created' and state['Running'] is False
               and state['Restarting'] is False and state['Paused'] is False
               and state['Dead'] is False and state['OOMKilled'] is False
               and type(state['Pid']) is int and state['Pid'] == 0
               and type(c['RestartCount']) is int and c['RestartCount'] == 0,
               'DOCKER_INSTALLER_STATE')
        ports, active = c['HostConfig.PortBindings'], c['NetworkSettings.Ports']
        networks = c['NetworkSettings.Networks']
        _check(c['HostConfig.NetworkMode'] == 'none' and
               (networks is None or (type(networks) is dict and set(networks) <= {'none'}))
               and (ports is None or ports == {}) and
               (active is None or (type(active) is dict and all(v is None for v in active.values())))
               and c['HostConfig.PublishAllPorts'] is False, 'DOCKER_INSTALLER_NETWORK')
        _check(c['HostConfig.Privileged'] is False and c['HostConfig.Binds'] in (None, [])
               and c['HostConfig.VolumesFrom'] in (None, []), 'DOCKER_INSTALLER_ATTACHMENTS')
        mounts = _list(c['Mounts'])
        _check(len(mounts) == 2, 'DOCKER_INSTALLER_MOUNTS')
        by_dest = {_dict(m).get('Destination'): m for m in mounts}
        _check(set(by_dest) == {'/var/run/postgresql', '/ci-source'}, 'DOCKER_INSTALLER_MOUNTS')
        sock, bind = by_dest['/var/run/postgresql'], by_dest['/ci-source']
        _check(sock.get('Type') == 'volume' and sock.get('Name') == intent.socket_volume
               and sock.get('Driver') == 'local' and sock.get('Source') == socket['Mountpoint']
               and sock.get('RW') is True, 'DOCKER_INSTALLER_SOCKET')
        _check(bind.get('Type') == 'bind' and bind.get('Source') == source
               and bind.get('RW') is False and not bind.get('Name'), 'DOCKER_INSTALLER_SOURCE')
        requested = _list(c['HostConfig.Mounts'])
        _check(len(requested) == 2 and all(type(m) is dict for m in requested),
               'DOCKER_INSTALLER_MOUNTS')
        specs = {m.get('Target'): m for m in requested}
        _check(set(specs) == set(by_dest), 'DOCKER_INSTALLER_MOUNTS')
        s, b = specs['/var/run/postgresql'], specs['/ci-source']
        _check(s.get('Type') == 'volume' and s.get('Source') == intent.socket_volume
               and s.get('ReadOnly', False) is False
               and s.get('VolumeOptions') == {'NoCopy': True}
               and b.get('Type') == 'bind' and b.get('Source') == source
               and b.get('ReadOnly') is True, 'DOCKER_INSTALLER_MOUNTS')
    except (KeyError, TypeError):
        raise FreshTargetError('DOCKER_INSTALLER_SHAPE') from None


def _verify_installer_policy(raw):
    try:
        c = _dict(raw)
        _check(c['Config.Entrypoint'] == ['python']
               and c['Config.Cmd'] == ['-m', 'ci_tools.fresh_baseline_worker']
               and c['HostConfig.AutoRemove'] is True
               and c['HostConfig.ReadonlyRootfs'] is True
               and c['HostConfig.CapDrop'] in (['ALL'], ['all'])
               and c['HostConfig.SecurityOpt'] in (
                   ['no-new-privileges'], ['no-new-privileges:true']),
               'DOCKER_INSTALLER_POLICY')
    except KeyError:
        raise FreshTargetError('DOCKER_INSTALLER_POLICY') from None


class DockerEvidence:
    def __init__(self):
        hosted_guard()

    def engine(self):
        result = decode_json(_invoke(['info', '--format', '{{json .ID}}']))
        _check(type(result) is str and re.fullmatch('[A-Za-z0-9][A-Za-z0-9:._-]{0,127}', result),
               'DOCKER_ENGINE')
        return result

    def _same_engine(self, engine):
        _check(self.engine() == engine, 'DOCKER_ENGINE_CHANGED')

    def _ids(self, kind):
        args = {'volume': ['volume', 'ls', '-q'],
                'network': ['network', 'ls', '-q', '--no-trunc'],
                'container': ['container', 'ls', '-a', '-q', '--no-trunc']}
        values = _invoke(args[kind]).splitlines()
        check = _name if kind == 'volume' else _id
        values = [check(v) for v in values]
        _check(len(values) == len(set(values)), 'DOCKER_INVENTORY')
        return values

    def _inspect(self, kind, value):
        fmt = _CONTAINER_FORMAT if kind == 'container' else '{{json .}}'
        return _dict(decode_json(_invoke([kind, 'inspect', '--format', fmt, value])))

    def inventory(self, intent_value):
        intent = validate_intent(intent_value)
        self._same_engine(intent.engine_id)
        result = {kind: self._ids(kind) for kind in ('volume', 'network', 'container')}
        observed = {kind: [self._inspect(kind, ident) for ident in ids]
                    for kind, ids in result.items()}
        for kind, ids in result.items():
            identity = 'Name' if kind == 'volume' else 'Id'
            _check([v.get(identity) for v in observed[kind]] == ids and
                   set(self._ids(kind)) == set(ids), 'DOCKER_INVENTORY_CHANGED')
        self._same_engine(intent.engine_id)
        return observed

    @staticmethod
    def _owned(obj, i, container=False):
        label_field = 'Config.Labels' if container else 'Labels'
        _check(label_field in obj, 'DOCKER_SHAPE')
        labels = _labels(obj[label_field])
        name = obj.get('Name')
        _check(type(name) is str, 'DOCKER_SHAPE')
        name = name.removeprefix('/')
        return (name == i.project or name.startswith(i.project + '-') or
                name.startswith(i.project + '_') or
                labels.get('com.docker.compose.project') == i.project or
                labels.get(_PREFIX + 'project') == i.project or
                labels.get(_PREFIX + 'operation') == i.operation_id)

    def absence(self, intent_value):
        i = validate_intent(intent_value)
        observed = self.inventory(intent_value)
        consumers = self._consumers(observed, i)
        volumes = {v['Name'] for v in observed['volume']}
        containers_absent = not any(self._owned(c, i, True) for c in observed['container'])
        networks_absent = not any(self._owned(n, i) for n in observed['network'])
        return dict(complete=True, project_absent=containers_absent and networks_absent
                    and not any(self._owned(v, i) for v in observed['volume']),
                    containers_absent=containers_absent, networks_absent=networks_absent,
                    data_absent=i.data_volume not in volumes,
                    socket_absent=i.socket_volume not in volumes,
                    consumers_absent=not any(consumers.values()))

    def allocation_checkpoint(self, intent_value, purposes):
        """Require exactly the already-created volumes, and no consumers."""
        i = validate_intent(intent_value)
        _check(type(purposes) is tuple and purposes in ((), ('data',), ('data', 'socket')),
               'DOCKER_CHECKPOINT_PHASE')
        observed = self.inventory(intent_value)
        _check(not any(self._owned(c, i, True) for c in observed['container'])
               and not any(self._owned(n, i) for n in observed['network'])
               and not any(self._consumers(observed, i).values()), 'DOCKER_CHECKPOINT_CONFLICT')
        names = {getattr(i, p + '_volume'): p for p in purposes}
        owned = [v for v in observed['volume'] if self._owned(v, i) or
                 v.get('Name') in (i.data_volume, i.socket_volume)]
        _check(len(owned) == len(names) and {v.get('Name') for v in owned} == set(names),
               'DOCKER_CHECKPOINT_CONFLICT')
        return {names[v['Name']]: normalize_volume(v) for v in owned}

    @staticmethod
    def _consumers(observed, intent):
        result = {'data': [], 'socket': []}
        for c in observed['container']:
            cid = _id(c.get('Id'))
            for mount in _list(c.get('Mounts')):
                m = _dict(mount)
                for purpose, volume in (('data', intent.data_volume),
                                        ('socket', intent.socket_volume)):
                    if m.get('Name') == volume:
                        result[purpose].append(cid)
        return result

    def volumes(self, intent_value):
        i = validate_intent(intent_value)
        self._same_engine(i.engine_id)
        result = {purpose: normalize_volume(self._inspect('volume', name))
                  for purpose, name in (('data', i.data_volume), ('socket', i.socket_volume))}
        self._same_engine(i.engine_id)
        return result

    def bound(self, intent_value, container_id, expected_image):
        return self._binding(intent_value, container_id, expected_image, running=False)

    def running(self, intent_value, container_id, expected_image):
        return self._binding(intent_value, container_id, expected_image, running=True)

    def _installer_image_metadata(self, image):
        fmt = '{"Id":{{json .Id}},"Labels":{{json (index .Config "Labels")}}}'
        return _dict(decode_json(_invoke(['image', 'inspect', '--format', fmt, image])))

    def installer_image_labels(self, image):
        _check(type(image) is str and re.fullmatch('sha256:[0-9a-f]{64}', image),
               'DOCKER_INSTALLER_IMAGE')
        raw = self._installer_image_metadata(image)
        _check(raw.get('Id') == image and 'Labels' in raw, 'DOCKER_INSTALLER_IMAGE')
        labels = _labels(raw['Labels'])
        _check(not any(k.startswith(_PREFIX) for k in labels), 'DOCKER_INSTALLER_IMAGE_LABELS')
        return tuple(sorted(labels.items()))

    def installer_binding(self, intent_value, container_id, expected_image,
                          installer_id, installer_image, source, image_labels):
        """Inspect stopped installer and PG live binding from one inventory."""
        i = validate_intent(intent_value)
        _id(installer_id)
        _check(installer_id != container_id, 'DOCKER_INSTALLER_ID')
        observed = self.inventory(intent_value)
        tools = [c for c in observed['container'] if c['Id'] == installer_id]
        sockets = [v for v in observed['volume'] if v['Name'] == i.socket_volume]
        _check(len(tools) == 1 and len(sockets) == 1, 'DOCKER_INSTALLER_ID')
        _check(self.installer_image_labels(installer_image) == image_labels,
               'DOCKER_INSTALLER_IMAGE_LABELS_CHANGED')
        _verify_installer(tools[0], i, installer_image, source, sockets[0], image_labels)
        _verify_installer_policy(self._installer_policy(installer_id))
        return self._binding(intent_value, container_id, expected_image, running=True,
                             observed=observed, installer_id=installer_id)

    def _installer_policy(self, installer_id):
        fields = ('Config.Entrypoint', 'Config.Cmd', 'HostConfig.AutoRemove',
                  'HostConfig.ReadonlyRootfs', 'HostConfig.CapDrop', 'HostConfig.SecurityOpt')
        fmt = '{' + ','.join(json.dumps(f) + ':{{json .' + f + '}}' for f in fields) + '}'
        return _dict(decode_json(_invoke(['container', 'inspect', '--format', fmt, _id(installer_id)])))

    def _binding(self, intent_value, container_id, expected_image, *, running,
                 observed=None, installer_id=None):
        i = validate_intent(intent_value)
        _id(container_id)
        if observed is None:
            observed = self.inventory(intent_value)
        matches = [c for c in observed['container'] if c['Id'] == container_id]
        _check(len(matches) == 1, 'DOCKER_CONTAINER')
        _check(not any(c['Id'] not in (container_id, installer_id) and self._owned(c, i, True)
                       for c in observed['container'])
               and not any(self._owned(n, i) for n in observed['network'])
               and not any(self._owned(v, i) and v['Name'] not in (i.data_volume, i.socket_volume)
                           for v in observed['volume']), 'DOCKER_BOUND_CONFLICT')
        volumes = {purpose: [v for v in observed['volume'] if v['Name'] == name]
                   for purpose, name in (('data', i.data_volume), ('socket', i.socket_volume))}
        _check(all(len(v) == 1 for v in volumes.values()), 'DOCKER_VOLUME')
        return dict(version=1, operation_id=i.operation_id, project=i.project,
                    engine_id=i.engine_id,
                    volumes={p: normalize_volume(v[0]) for p, v in volumes.items()},
                    container=normalize_container(matches[0], expected_image, running=running),
                    consumers=self._consumers(observed, i))
