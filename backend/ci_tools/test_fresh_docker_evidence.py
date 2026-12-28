"""Disposable hosted fixture; never starts PostgreSQL or touches legacy volumes.

Resources are left on the ephemeral runner (including on failure). No cleanup
by name, no retry/adoption and no operator installation capability.
"""
import re
import secrets
import subprocess

from local_tools.docker_evidence import DockerEvidence, hosted_guard
from local_tools.fresh_target_contract import FreshTargetError, validate_allocation, validate_bound


def fixture_command(*args):
    hosted_guard()
    try:
        result = subprocess.run(['docker', '--host', 'unix:///var/run/docker.sock', *args],
                                capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired, UnicodeError):
        raise FreshTargetError('FIXTURE_COMMAND') from None
    if result.returncode != 0:
        raise FreshTargetError('FIXTURE_COMMAND')
    return result.stdout.strip()


def require(condition, category):
    if not condition:
        raise FreshTargetError(category)


def main():
    hosted_guard()
    adapter = DockerEvidence()
    engine = adapter.engine()
    op, data_id, sock_id = (secrets.token_hex(16) for _ in range(3))
    project = 'qb-fresh-' + op
    intent = dict(version=1, action='fresh-local', operation_id=op, project=project,
                  engine_id=engine, data_allocation_id=data_id, socket_allocation_id=sock_id,
                  data_volume=project + '-pgdata', socket_volume=project + '-pgsocket')
    identity = dict(version=1, operation_id=op, project=project, engine_id=engine)
    inventory = adapter.absence(intent)
    require(all(v is True for v in inventory.values()), 'FIXTURE_NOT_ABSENT')
    receipts = {}
    for purpose, suffix, allocation in (('data', 'pgdata', data_id),
                                         ('socket', 'pgsocket', sock_id)):
        require(adapter.engine() == engine, 'FIXTURE_ENGINE')
        name = intent[purpose + '_volume']
        labels = {'project': project, 'operation': op, 'allocation': allocation, 'purpose': suffix}
        args = [arg for key, value in labels.items()
                for arg in ('--label', 'com.quizblast.fresh.' + key + '=' + value)]
        require(fixture_command('volume', 'create', '--driver', 'local', *args, name) == name,
                'FIXTURE_RECEIPT')
        receipts[purpose] = dict(success=True, operation_id=op, engine_id=engine,
                                 name=name, allocation_id=allocation)
    allocated = dict(**identity, inventory=inventory, receipts=receipts,
                     volumes=adapter.volumes(intent))
    validate_allocation(intent, allocated)
    require(adapter.absence(intent)['data_absent'] is False, 'FIXTURE_CONFLICT_CHECK')

    # Resolve the existing postgres:16 image to its actual immutable image ID.
    # This is identity consistency, not a production image allowlist.
    image = fixture_command('image', 'inspect', '--format', '{{.Id}}', 'postgres:16')
    require(re.fullmatch('sha256:[0-9a-f]{64}', image) is not None, 'FIXTURE_IMAGE')
    require(adapter.engine() == engine, 'FIXTURE_ENGINE')
    cid = fixture_command(
        'container', 'create', '--pull=never', '--name', project + '-postgres',
        '--network', 'none', '--label', 'com.docker.compose.project=' + project,
        '--label', 'com.docker.compose.service=postgres',
        '--label', 'com.quizblast.fresh.operation=' + op,
        '--mount', 'type=volume,source=' + intent['data_volume'] +
        ',target=/var/lib/postgresql/data,volume-nocopy',
        '--mount', 'type=volume,source=' + intent['socket_volume'] +
        ',target=/var/run/postgresql,volume-nocopy', image)
    bound = adapter.bound(intent, cid, image)
    match = validate_bound(intent, allocated, bound)
    require(match.container_id == cid, 'FIXTURE_BOUND')
    require(adapter.bound(intent, cid, image) == bound, 'FIXTURE_SNAPSHOT_CHANGED')
    wrong = 'sha256:' + ('1' * 64 if image != 'sha256:' + '1' * 64 else '2' * 64)
    try:
        adapter.bound(intent, cid, wrong)
    except FreshTargetError as error:
        require(str(error) == 'DOCKER_IMAGE', 'FIXTURE_WRONG_REJECTION')
    else:
        raise FreshTargetError('FIXTURE_WRONG_IMAGE_ACCEPTED')
    print('FRESH_DOCKER_EVIDENCE: PASS (stopped container; no database startup)')


if __name__ == '__main__':
    try:
        main()
    except FreshTargetError as error:
        print('FRESH_DOCKER_EVIDENCE: FAIL ' + str(error))
        raise SystemExit(1) from None
