"""One-shot hosted fixture lifecycle; not an operator provisioning entry point.

Exclusive trusted runner assumption; process lock protects cooperating
controllers only. No protection against another process or daemon admin.
Only the explicit bootstrap mode starts the same verified PG container
and runs constant read-only administrative probes. Explicit provisioning
mode additionally creates the fixed database and restricted roles. Install
mode runs the pinned baseline through a verified socket-only tool. No runtime
enablement, cleanup by name, resume, or externally supplied intent/receipts. Interrupted resources remain quarantined on disposable runner.
"""
import re
import secrets
from threading import Lock

from local_tools.docker_evidence import hosted_guard
from ci_tools.fresh_admin_bootstrap import AdminBootstrap
from local_tools.fresh_target_contract import (
    FreshTargetError, validate_allocation, validate_bound, validate_intent, validate_volume,
    validate_running,
)

_PROCESS_LOCK = Lock()
_CONSUMED_OPERATIONS = set()  # process lifetime only; never persisted as a permit
_FLAGS = ('complete', 'project_absent', 'containers_absent', 'networks_absent',
          'data_absent', 'socket_absent', 'consumers_absent')


def require(condition, category):
    if not condition:
        raise FreshTargetError(category)


class FreshTargetLifecycle:
    """Trusted CI orchestrator with permanently consumed per-instance state."""

    def __init__(self, adapter, command):
        self._adapter = adapter
        self._command = command
        self._state_lock = Lock()
        self._state = 'NEW'

    @property
    def state(self):
        with self._state_lock:
            return self._state

    def _set_state(self, state):
        with self._state_lock:
            self._state = state

    def run(self):
        return self._run(bootstrap=False)

    def run_bootstrap(self):
        return self._run(bootstrap=True)

    def run_provision(self):
        return self._run(bootstrap=True, provision=True)

    def run_install(self):
        return self._run(bootstrap=True, provision=True, install=True)

    def run_install_v2(self):
        return self._run(bootstrap=True, provision=True, install=True, versioned=True)

    def run_activate_v2(self):
        return self._run(bootstrap=True, provision=True, install=True, versioned=True, activation=True)

    def run_network_v2(self):
        return self._run(bootstrap=True, provision=True, install=True, versioned=True, activation=True, network=True)

    def run_application_v2(self):
        return self._run(bootstrap=True, provision=True, install=True, versioned=True, activation=True,
                         network=True, application=True)

    def _run(self, *, bootstrap, provision=False, install=False, versioned=False, activation=False, network=False, application=False):
        with self._state_lock:
            require(self._state == 'NEW', 'LIFECYCLE_REPLAY')
            self._state = 'CONSUMED'
        locked = False
        try:
            hosted_guard()
            locked = _PROCESS_LOCK.acquire(blocking=False)
            require(locked, 'LIFECYCLE_BUSY')
            admin = AdminBootstrap() if bootstrap else None
            match = self._allocate_and_bind(admin, provision=provision, install=install, versioned=versioned, activation=activation, network=network, application=application)
            self._set_state('APPLICATION_TERMINAL' if application else 'NETWORK_TERMINAL' if network else 'RUNTIME_ACTIVATED_TERMINAL' if activation else 'VERSIONED_TERMINAL' if versioned else 'INSTALLED_TERMINAL' if install else 'PROVISIONED_TERMINAL' if provision else
                            'BOOTSTRAP_TERMINAL' if bootstrap else 'BOUND_TERMINAL')
            return match
        except BaseException:
            self._set_state('QUARANTINED')
            raise
        finally:
            if locked:
                _PROCESS_LOCK.release()

    def _checkpoint(self, intent, expected, new_purpose=None):
        purposes = tuple(expected)
        if new_purpose is not None:
            purposes += (new_purpose,)
        snapshot = self._adapter.allocation_checkpoint(intent, purposes)
        require(type(snapshot) is dict and set(snapshot) == set(purposes),
                'LIFECYCLE_CHECKPOINT')
        fingerprints = {p: validate_volume(intent, p, snapshot[p]) for p in purposes}
        require(all(fingerprints[p] == fp for p, fp in expected.items()),
                'LIFECYCLE_VOLUME_CHANGED')
        return snapshot, fingerprints

    def _allocate_and_bind(self, admin=None, *, provision=False, install=False, versioned=False, activation=False, network=False, application=False):
        adapter, command = self._adapter, self._command
        engine = adapter.engine()
        op, data_id, sock_id = (secrets.token_hex(16) for _ in range(3))
        project = 'qb-fresh-' + op
        intent = dict(version=1, action='fresh-local', operation_id=op, project=project,
                      engine_id=engine, data_allocation_id=data_id, socket_allocation_id=sock_id,
                      data_volume=project + '-pgdata', socket_volume=project + '-pgsocket')
        validate_intent(intent)
        # The process lock is held. Even a failed attempt consumes its minted ID.
        key = (engine, op)
        require(key not in _CONSUMED_OPERATIONS, 'LIFECYCLE_OPERATION_REPLAY')
        _CONSUMED_OPERATIONS.add(key)
        identity = dict(version=1, operation_id=op, project=project, engine_id=engine)
        inventory = adapter.absence(intent)
        require(type(inventory) is dict and set(inventory) == set(_FLAGS)
                and all(inventory[k] is True for k in _FLAGS), 'LIFECYCLE_NOT_ABSENT')
        # Resolve before mutation; this is identity consistency, not an allowlist.
        image = command('image', 'inspect', '--format', '{{.Id}}', 'postgres:16')
        require(type(image) is str and re.fullmatch('sha256:[0-9a-f]{64}', image),
                'LIFECYCLE_IMAGE')
        expected, receipts = {}, {}
        self._set_state('ALLOCATING')
        for purpose, suffix, allocation in (('data', 'pgdata', data_id),
                                             ('socket', 'pgsocket', sock_id)):
            self._checkpoint(intent, expected)
            require(adapter.engine() == engine, 'LIFECYCLE_ENGINE')
            name = intent[purpose + '_volume']
            labels = {'project': project, 'operation': op, 'allocation': allocation,
                      'purpose': suffix}
            args = [arg for key, value in labels.items()
                    for arg in ('--label', 'com.quizblast.fresh.' + key + '=' + value)]
            require(command('volume', 'create', '--driver', 'local', *args, name) == name,
                    'LIFECYCLE_RECEIPT')
            receipts[purpose] = dict(success=True, operation_id=op, engine_id=engine,
                                     name=name, allocation_id=allocation)
            _, expected = self._checkpoint(intent, expected, purpose)

        # Inspect again immediately before creating a stopped container. Do
        # not adopt an existing container, conflict, or replaced volume.
        self._set_state('BINDING')
        volumes, _ = self._checkpoint(intent, expected)
        allocated = dict(**identity, inventory=inventory, receipts=receipts, volumes=volumes)
        validate_allocation(intent, allocated)
        require(adapter.engine() == engine, 'LIFECYCLE_ENGINE')
        create_args = (
            'container', 'create', '--pull=never', '--name', project + '-postgres',
            '--network', 'none', '--label', 'com.docker.compose.project=' + project,
            '--label', 'com.docker.compose.service=postgres',
            '--label', 'com.quizblast.fresh.operation=' + op,
            '--mount', 'type=volume,source=' + intent['data_volume'] +
            ',target=/var/lib/postgresql/data,volume-nocopy',
            '--mount', 'type=volume,source=' + intent['socket_volume'] +
            ',target=/var/run/postgresql,volume-nocopy', image)
        cid = command(*create_args) if admin is None else admin.create(create_args)
        bound = adapter.bound(intent, cid, image)
        match = validate_bound(intent, allocated, bound)
        require(match.container_id == cid, 'LIFECYCLE_BOUND')
        repeat = adapter.bound(intent, cid, image)
        # validate_bound checks every mount field and the exact consumer set;
        # its immutable match is order independent, unlike raw mount lists.
        require(validate_bound(intent, allocated, repeat) == match,
                'LIFECYCLE_SNAPSHOT_CHANGED')
        wrong = 'sha256:' + ('1' * 64 if image != 'sha256:' + '1' * 64 else '2' * 64)
        try:
            adapter.bound(intent, cid, wrong)
        except FreshTargetError as error:
            require(str(error) == 'DOCKER_IMAGE', 'LIFECYCLE_WRONG_REJECTION')
        else:
            raise FreshTargetError('LIFECYCLE_WRONG_IMAGE_ACCEPTED')
        if admin is not None:
            self._set_state('BOOTSTRAPPING')
            latest = adapter.bound(intent, cid, image)
            require(validate_bound(intent, allocated, latest) == match,
                    'BOOTSTRAP_PRESTART_CHANGED')
            require(adapter.engine() == engine, 'BOOTSTRAP_ENGINE')
            admin.start(cid)
            live = validate_running(intent, allocated, adapter.running(intent, cid, image))
            require(live.allocation == match.allocation and live.container_id == cid,
                    'BOOTSTRAP_TARGET_CHANGED')
            system_id = admin.verify(cid)
            final = validate_running(intent, allocated, adapter.running(intent, cid, image))
            require(final == live, 'BOOTSTRAP_TARGET_CHANGED')
            if provision:
                self._set_state('PROVISIONING')
                before = validate_running(intent, allocated, adapter.running(intent, cid, image))
                require(before == live, 'ROLE_SETUP_TARGET_CHANGED')
                admin.provision_local(cid, system_id)
                require(admin.verify(cid) == system_id, 'ROLE_SETUP_SERVER_CHANGED')
                after = validate_running(intent, allocated, adapter.running(intent, cid, image))
                require(after == live, 'ROLE_SETUP_TARGET_CHANGED')
                if install:
                    self._set_state('INSTALLING')
                    if activation:
                        admin.install_local(adapter, intent, allocated, live, image, versioned=True, stage_acl=True)
                    elif versioned:
                        admin.install_local(adapter, intent, allocated, live, image, versioned=True)
                    else:
                        admin.install_local(adapter, intent, allocated, live, image)
                    require(admin.verify(cid) == system_id, 'BASELINE_SERVER_CHANGED')
                    installed = validate_running(intent, allocated, adapter.running(intent, cid, image))
                    require(installed == live, 'BASELINE_TARGET_CHANGED')
                    if activation:
                        self._set_state('ACTIVATING')
                        if network:
                            admin.activate_local(cid, system_id, network=True)
                        else:
                            admin.activate_local(cid, system_id)
                        require(admin.verify(cid) == system_id, 'ACTIVATION_SERVER_CHANGED')
                        require(validate_running(intent, allocated, adapter.running(intent, cid, image)) == installed,
                                'ACTIVATION_TARGET_CHANGED')
                    if network:
                        self._set_state('NETWORK_HANDOFF')
                        return admin.handoff_local(adapter, intent, allocated, installed, image, system_id, application=application)
                    return installed
                return after
            return final
        return match
