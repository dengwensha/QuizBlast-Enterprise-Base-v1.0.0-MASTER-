"""Disposable hosted fixture; starts only a separately verified bootstrap target.

Resources are left on the ephemeral runner (including on failure). No cleanup
by name, no retry/adoption and no operator installation capability.
"""
import subprocess

from local_tools.docker_evidence import DockerEvidence, hosted_guard
from local_tools.fresh_target_contract import FreshTargetError
from ci_tools.fresh_target_lifecycle import FreshTargetLifecycle, require


def fixture_command(*args):
    hosted_guard()
    require(args[:2] in {('image', 'inspect'), ('volume', 'create'),
                         ('container', 'create')}, 'FIXTURE_COMMAND_SCOPE')
    try:
        result = subprocess.run(['docker', '--host', 'unix:///var/run/docker.sock', *args],
                                capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired, UnicodeError):
        raise FreshTargetError('FIXTURE_COMMAND') from None
    if result.returncode != 0:
        raise FreshTargetError('FIXTURE_COMMAND')
    return result.stdout.strip()


def main():
    hosted_guard()
    lifecycle = FreshTargetLifecycle(DockerEvidence(), fixture_command)
    lifecycle.run()
    require(lifecycle.state == 'BOUND_TERMINAL', 'FIXTURE_NOT_BOUND')
    try:
        lifecycle.run()
    except FreshTargetError as error:
        require(str(error) == 'LIFECYCLE_REPLAY', 'FIXTURE_WRONG_REJECTION')
    else:
        raise FreshTargetError('FIXTURE_REPLAY_ACCEPTED')
    print('FRESH_DOCKER_EVIDENCE: PASS (stopped container; no database startup)')
    print('FRESH_TARGET_LIFECYCLE: PASS (one-shot replay rejected)')
    bootstrap = FreshTargetLifecycle(DockerEvidence(), fixture_command)
    bootstrap.run_install()
    require(bootstrap.state == 'INSTALLED_TERMINAL', 'FIXTURE_NOT_BOOTSTRAPPED')
    try:
        bootstrap.run_install()
    except FreshTargetError as error:
        require(str(error) == 'LIFECYCLE_REPLAY', 'FIXTURE_WRONG_REJECTION')
    else:
        raise FreshTargetError('FIXTURE_BOOTSTRAP_REPLAY_ACCEPTED')
    print('FRESH_ADMIN_BOOTSTRAP: PASS (PG16 Unix socket, SCRAM, read-only admin)')
    print('FRESH_ROLE_SETUP: PASS (migrator owner, runtime NOLOGIN, target marked)')
    print('FRESH_BASELINE_INSTALL: PASS (verified socket-only tool, 297/297, consumed marker)')
    versioned = FreshTargetLifecycle(DockerEvidence(), fixture_command)
    versioned.run_install_v2()
    require(versioned.state == 'VERSIONED_TERMINAL', 'FIXTURE_NOT_VERSIONED')
    try:
        versioned.run_install_v2()
    except FreshTargetError as error:
        require(str(error) == 'LIFECYCLE_REPLAY', 'FIXTURE_WRONG_REJECTION')
    else:
        raise FreshTargetError('FIXTURE_VERSIONED_REPLAY_ACCEPTED')
    print('PASS A06-S02: verified fresh socket-only target, atomic V1/V2 305/305, rollback and replay, runtime NOLOGIN')
    activated = FreshTargetLifecycle(DockerEvidence(), fixture_command)
    activated.run_activate_v2()
    require(activated.state == 'RUNTIME_ACTIVATED_TERMINAL', 'FIXTURE_NOT_ACTIVATED')
    try:
        activated.run_activate_v2()
    except FreshTargetError as error:
        require(str(error) == 'LIFECYCLE_REPLAY', 'FIXTURE_WRONG_REJECTION')
    else:
        raise FreshTargetError('FIXTURE_ACTIVATION_REPLAY_ACCEPTED')
    print('PASS A06-S03: exact V2 ACL staged under NOLOGIN; rollback; activated socket login, bad password and metadata write denied; no network')
    networked = FreshTargetLifecycle(DockerEvidence(), fixture_command)
    networked.run_application_v2()
    require(networked.state == 'APPLICATION_TERMINAL', 'FIXTURE_NOT_NETWORKED')
    try:
        networked.run_application_v2()
    except FreshTargetError as error:
        require(str(error) == 'LIFECYCLE_REPLAY', 'FIXTURE_WRONG_REJECTION')
    else:
        raise FreshTargetError('FIXTURE_NETWORK_REPLAY_ACCEPTED')
    print('PASS A06-S04: same fresh volumes and PG system; internal TCP runtime; exact V2 ACL; admin/migrator/other DB TCP rejected')
    print('FRESH_APPLICATION_LIFECYCLE: PASS (same invocation; replay rejected)')



if __name__ == '__main__':
    try:
        main()
    except FreshTargetError as error:
        print('FRESH_DOCKER_EVIDENCE: FAIL ' + str(error))
        raise SystemExit(1) from None
