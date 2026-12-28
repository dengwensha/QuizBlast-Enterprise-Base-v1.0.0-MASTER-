"""Pure consistency checks for normalized, trusted fresh-target observations.

No authority to allocate, start, delete or write anything is conferred by a
match. A future controller must establish provenance, freshness and exclusive
operation, collect observations from the same daemon, and reject replay.
No Docker/DB access or raw JSON decoding is performed here.
"""
from dataclasses import dataclass
from datetime import datetime
import re

_LABEL = 'com.quizblast.fresh.'
_DATA_DEST = '/var/lib/postgresql/data'
_SOCKET_DEST = '/var/run/postgresql'


class FreshTargetError(ValueError):
    """Stable rejection category; never includes input values."""


def _require(ok, reason):
    if not ok:
        raise FreshTargetError(reason)


def _shape(value, keys, reason):
    _require(type(value) is dict and all(type(k) is str for k in value)
             and set(value) == set(keys.split()), reason)


def _token(value, size, reason):
    _require(type(value) is str and len(value) == size
             and re.fullmatch('[0-9a-f]+', value) is not None
             and value != '0' * size, reason)
    return value


def _literal(value, expected, reason):
    _require(type(value) is type(expected) and value == expected, reason)


def _version(value, reason):
    _literal(value, 1, reason)


def _identity(value, reason):
    _require(type(value) is str and len(value) <= 128
             and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9:._-]*', value) is not None,
             reason)
    return value


def _timestamp(value):
    reason = 'VOLUME_TIMESTAMP'
    _require(type(value) is str and len(value) <= 40 and re.fullmatch(
        r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])', value
    ) is not None, reason)
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        _require(parsed.utcoffset() is not None, reason)
    except (ValueError, OverflowError):
        raise FreshTargetError(reason) from None
    # Preserve the exact observed text, rather than truncating fractional time
    # or making a local-clock freshness assertion.
    return value


def _mountpoint(value):
    reason = 'VOLUME_MOUNTPOINT'
    _require(type(value) is str and len(value) <= 512
             and re.fullmatch(r'(?:/[A-Za-z0-9_.-]+)+', value) is not None
             and all(part not in ('.', '..') for part in value.split('/')[1:]), reason)
    return value


@dataclass(frozen=True, slots=True)
class Intent:
    operation_id: str
    project: str
    engine_id: str
    data_allocation_id: str
    socket_allocation_id: str
    data_volume: str
    socket_volume: str


@dataclass(frozen=True, slots=True)
class VolumeFingerprint:
    name: str
    driver: str
    scope: str
    created_at: str
    labels: tuple[tuple[str, str], ...]
    mountpoint: str


@dataclass(frozen=True, slots=True)
class AllocationMatch:
    intent: Intent
    data: VolumeFingerprint
    socket: VolumeFingerprint


@dataclass(frozen=True, slots=True)
class BoundMatch:
    allocation: AllocationMatch
    container_id: str


@dataclass(frozen=True, slots=True)
class RunningMatch:
    allocation: AllocationMatch
    container_id: str
    pid: int
    started_at: str


def validate_intent(value):
    _shape(value, 'version action operation_id project engine_id data_allocation_id '
           'socket_allocation_id data_volume socket_volume', 'INTENT_SHAPE')
    _version(value['version'], 'INTENT_VERSION')
    _literal(value['action'], 'fresh-local', 'INTENT_ACTION')
    operation = _token(value['operation_id'], 32, 'INTENT_ID')
    data_id = _token(value['data_allocation_id'], 32, 'INTENT_ID')
    socket_id = _token(value['socket_allocation_id'], 32, 'INTENT_ID')
    _require(len({operation, data_id, socket_id}) == 3, 'INTENT_ID_COLLISION')
    project = 'qb-fresh-' + operation
    _literal(value['project'], project, 'INTENT_PROJECT')
    _literal(value['data_volume'], project + '-pgdata', 'INTENT_VOLUME')
    _literal(value['socket_volume'], project + '-pgsocket', 'INTENT_VOLUME')
    engine = _identity(value['engine_id'], 'INTENT_ENGINE')
    return Intent(operation, project, engine, data_id, socket_id,
                  project + '-pgdata', project + '-pgsocket')


def _match_identity(intent, value):
    _version(value['version'], 'OBSERVATION_VERSION')
    for key in ('operation_id', 'project', 'engine_id'):
        _literal(value[key], getattr(intent, key), 'OBSERVATION_IDENTITY')


def _receipt(value, intent, purpose):
    _shape(value, 'success operation_id engine_id name allocation_id', 'RECEIPT_SHAPE')
    _literal(value['success'], True, 'RECEIPT_FAILED')
    _literal(value['operation_id'], intent.operation_id, 'RECEIPT_IDENTITY')
    _literal(value['engine_id'], intent.engine_id, 'RECEIPT_IDENTITY')
    _literal(value['name'], getattr(intent, purpose + '_volume'), 'RECEIPT_IDENTITY')
    _literal(value['allocation_id'], getattr(intent, purpose + '_allocation_id'),
             'RECEIPT_IDENTITY')


def _volume(value, intent, purpose):
    _shape(value, 'name driver scope created_at labels options mountpoint', 'VOLUME_SHAPE')
    _literal(value['name'], getattr(intent, purpose + '_volume'), 'VOLUME_NAME')
    _literal(value['driver'], 'local', 'VOLUME_DRIVER')
    _literal(value['scope'], 'local', 'VOLUME_SCOPE')
    _literal(value['options'], {}, 'VOLUME_OPTIONS')
    labels = {
        _LABEL + 'project': intent.project,
        _LABEL + 'operation': intent.operation_id,
        _LABEL + 'allocation': getattr(intent, purpose + '_allocation_id'),
        _LABEL + 'purpose': 'pgdata' if purpose == 'data' else 'pgsocket',
    }
    _shape(value['labels'], ' '.join(labels), 'VOLUME_LABELS')
    for key, expected in labels.items():
        _literal(value['labels'][key], expected, 'VOLUME_LABELS')
    return VolumeFingerprint(value['name'], 'local', 'local', _timestamp(value['created_at']),
                             tuple(sorted(labels.items())), _mountpoint(value['mountpoint']))


def validate_volume(intent_value, purpose, observation):
    """Match a single allocation fingerprint prior to allocating its peer."""
    intent = validate_intent(intent_value)
    _require(type(purpose) is str and purpose in ('data', 'socket'), 'VOLUME_PURPOSE')
    return _volume(observation, intent, purpose)


def _volumes(value, intent):
    _shape(value, 'data socket', 'VOLUMES_SHAPE')
    data = _volume(value['data'], intent, 'data')
    socket = _volume(value['socket'], intent, 'socket')
    _require(data.mountpoint != socket.mountpoint
             and not data.mountpoint.startswith(socket.mountpoint + '/')
             and not socket.mountpoint.startswith(data.mountpoint + '/'), 'VOLUME_COLLISION')
    return data, socket


def validate_allocation(intent_value, observation):
    """Match absent-before-create evidence, receipts and initial fingerprints."""
    intent = validate_intent(intent_value)
    _shape(observation, 'version operation_id project engine_id inventory receipts volumes',
           'ALLOCATION_SHAPE')
    _match_identity(intent, observation)
    inventory = observation['inventory']
    _shape(inventory, 'complete project_absent containers_absent networks_absent '
           'data_absent socket_absent consumers_absent', 'INVENTORY_SHAPE')
    for flag in ('complete', 'project_absent', 'containers_absent', 'networks_absent',
                 'data_absent', 'socket_absent', 'consumers_absent'):
        _literal(inventory[flag], True, 'INVENTORY_NOT_FRESH')
    receipts = observation['receipts']
    _shape(receipts, 'data socket', 'RECEIPTS_SHAPE')
    for purpose in ('data', 'socket'):
        _receipt(receipts[purpose], intent, purpose)
    data, socket = _volumes(observation['volumes'], intent)
    return AllocationMatch(intent, data, socket)


def validate_bound(intent_value, allocation_observation, bound_observation):
    """Revalidate raw allocation evidence and compare its current bound snapshot.

    Initial isolated fixture contract: network mode none before database startup.
    S02 must separately prove actual image, network and controller provenance;
    this helper is not a general Compose runtime validator.
    """
    return _validate_container_binding(intent_value, allocation_observation, bound_observation, False)


def validate_running(intent_value, allocation_observation, running_observation):
    """Separate live identity proof; does not grant SQL mutation authority."""
    return _validate_container_binding(intent_value, allocation_observation, running_observation, True)


def validate_running_with_installer(intent_value, allocation_observation, running_observation, installer_id):
    """Live PG binding with exactly one additional, independently verified socket consumer."""
    _token(installer_id, 64, 'INSTALLER_ID')
    return _validate_container_binding(intent_value, allocation_observation, running_observation,
                                       True, installer_id)


def _validate_container_binding(intent_value, allocation_observation, bound_observation,
                                running, installer_id=None):
    allocation = validate_allocation(intent_value, allocation_observation)
    intent = allocation.intent
    _shape(bound_observation, 'version operation_id project engine_id volumes container consumers',
           'BOUND_SHAPE')
    _match_identity(intent, bound_observation)
    data, socket = _volumes(bound_observation['volumes'], intent)
    _require((data, socket) == (allocation.data, allocation.socket), 'VOLUME_CHANGED')
    container = bound_observation['container']
    _shape(container, 'id labels status running restarting restart_count network_mode '
           'published_ports mounts' + (' pid started_at' if running else ''), 'CONTAINER_SHAPE')
    cid = _token(container['id'], 64, 'CONTAINER_ID')
    labels = {'com.docker.compose.project': intent.project,
              'com.docker.compose.service': 'postgres',
              _LABEL + 'operation': intent.operation_id}
    _shape(container['labels'], ' '.join(labels), 'CONTAINER_LABELS')
    for key, expected in labels.items():
        _literal(container['labels'][key], expected, 'CONTAINER_LABELS')
    _literal(container['status'], 'running' if running else 'created', 'CONTAINER_STATE')
    _literal(container['running'], running, 'CONTAINER_STATE')
    _literal(container['restarting'], False, 'CONTAINER_STATE')
    _literal(container['restart_count'], 0, 'CONTAINER_STATE')
    _literal(container['network_mode'], 'none', 'CONTAINER_NETWORK')
    _literal(container['published_ports'], [], 'CONTAINER_PORTS')
    mounts = container['mounts']
    _require(type(mounts) is list and len(mounts) == 2, 'MOUNT_COUNT')
    expected = {_DATA_DEST: data, _SOCKET_DEST: socket}
    seen = set()
    for mount in mounts:
        _shape(mount, 'type name driver source destination rw', 'MOUNT_SHAPE')
        dest = mount['destination']
        _require(type(dest) is str and dest in expected and dest not in seen, 'MOUNT_DESTINATION')
        seen.add(dest)
        volume = expected[dest]
        _literal(mount['type'], 'volume', 'MOUNT_TYPE')
        _literal(mount['name'], volume.name, 'MOUNT_NAME')
        _literal(mount['driver'], volume.driver, 'MOUNT_DRIVER')
        _literal(mount['source'], volume.mountpoint, 'MOUNT_SOURCE')
        _literal(mount['rw'], True, 'MOUNT_ACCESS')
    consumers = bound_observation['consumers']
    _shape(consumers, 'data socket', 'CONSUMERS_SHAPE')
    for purpose in ('data', 'socket'):
        ids = consumers[purpose]
        expected_ids = [cid]
        if purpose == 'socket' and installer_id is not None:
            _require(installer_id != cid, 'INSTALLER_ID')
            expected_ids.append(installer_id)
        _require(type(ids) is list and len(ids) == len(expected_ids)
                 and all(type(value) is str for value in ids)
                 and set(ids) == set(expected_ids), 'UNEXPECTED_CONSUMER')
    if running:
        pid = container['pid']
        _require(type(pid) is int and pid > 0, 'CONTAINER_PID')
        try:
            started_at = _timestamp(container['started_at'])
        except FreshTargetError:
            raise FreshTargetError('CONTAINER_START') from None
        return RunningMatch(allocation, cid, pid, started_at)
    return BoundMatch(allocation, cid)
