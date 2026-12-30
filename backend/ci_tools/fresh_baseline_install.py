"""Same-invocation hosted baseline installation, via inspected socket-only tool.

The installer receives only its migrator password and nonce. It is created
stopped, inspected against the current live PG binding and started by full ID.
Auto-removal applies only to this newly created disposable tool container.
No retry, operator support, general SQL, or runtime role activation.
"""
import os
from pathlib import Path
import re

from ci_tools.fresh_admin_bootstrap import _cid, _run, require
from local_tools.docker_evidence import hosted_guard
from local_tools.fresh_target_contract import validate_running, validate_running_with_installer


def _tool_image():
    result = _run(('compose', 'images', '-q', 'backend'))
    candidates = set(result.stdout.split())
    require(result.returncode == 0 and len(candidates) <= 1, 'BASELINE_TOOL_IMAGE')
    if candidates:
        candidate = next(iter(candidates))
        require(re.fullmatch('(?:sha256:)?[0-9a-f]{12,64}', candidate), 'BASELINE_TOOL_IMAGE')
    else:
        # The existing local installation CI likewise resolves the Compose
        # built backend name when no backend service container remains.
        result = _run(('compose', 'config', '--images'))
        candidates = {v for v in result.stdout.split()
                      if re.fullmatch('[a-z0-9][a-z0-9_.-]{0,246}-backend', v)}
        require(result.returncode == 0 and len(candidates) == 1, 'BASELINE_TOOL_IMAGE')
        candidate = next(iter(candidates))
    result = _run(('image', 'inspect', '--format', '{{.Id}}', candidate))
    image = result.stdout.strip()
    require(result.returncode == 0 and re.fullmatch('sha256:[0-9a-f]{64}', image),
            'BASELINE_TOOL_IMAGE')
    return image


def _source():
    raw = os.environ.get('GITHUB_WORKSPACE', '')
    require(raw.startswith('/'), 'BASELINE_SOURCE')
    try:
        workspace = Path(raw).resolve(strict=True)
        source = (workspace / 'backend').resolve(strict=True)
        require(source.parent == workspace and source.name == 'backend' and source.is_dir()
                and (source / 'local_tools/provision_database.py').is_file()
                and (source / 'ci_tools/fresh_baseline_worker.py').is_file(), 'BASELINE_SOURCE')
        text = str(source)
    except (OSError, RuntimeError):
        require(False, 'BASELINE_SOURCE')
    require(',' not in text and '\n' not in text and '\r' not in text, 'BASELINE_SOURCE')
    return text


def install(adapter, intent, allocated, live, pg_image, credentials, *, versioned=False, stage_acl=False):
    hosted_guard()
    image, source = _tool_image(), _source()
    image_labels = adapter.installer_image_labels(image)
    cid = live.container_id
    require(validate_running(intent, allocated, adapter.running(intent, cid, pg_image)) == live,
            'BASELINE_TARGET_CHANGED')
    i = live.allocation.intent
    env = {'QB_LOCAL_MARKER': credentials.nonce, 'QB_LOCAL_MIGRATOR_PASSWORD': credentials.migrator}
    require(all(type(v) is str and re.fullmatch('[0-9a-f]{64}', v) and v != '0'*64
                for v in env.values()) and len(set(env.values())) == 2, 'BASELINE_CREDENTIALS')
    require(not stage_acl or versioned, 'BASELINE_TARGET_MODE')
    target_option = (('--env', 'QB_LOCAL_INSTALL_TARGET=0002_runtime_lock_columns' + ('_acl' if stage_acl else ''))
                     if versioned else ())
    args = ('container', 'create', '--rm', '--pull=never', '--name', i.project + '-installer',
            '--network', 'none', '--read-only', '--cap-drop', 'ALL',
            '--security-opt', 'no-new-privileges',
            '--label', 'com.quizblast.fresh.operation=' + i.operation_id,
            '--label', 'com.quizblast.fresh.project=' + i.project,
            '--label', 'com.quizblast.fresh.purpose=installer',
            '--mount', 'type=volume,source=' + i.socket_volume +
            ',target=/var/run/postgresql,volume-nocopy',
            '--mount', 'type=bind,source=' + source + ',target=/ci-source,readonly',
            '--env', 'QB_LOCAL_MARKER', '--env', 'QB_LOCAL_MIGRATOR_PASSWORD',
            '--env', 'GITHUB_ACTIONS=true', '--env', 'RUNNER_ENVIRONMENT=github-hosted',
            '--env', 'PYTHONPATH=/ci-source:/app', '--env', 'PYTHONDONTWRITEBYTECODE=1',
            *target_option, '--entrypoint', 'python', image, '-m', 'ci_tools.fresh_baseline_worker')
    created = _run(args, env)
    require(created.returncode == 0, 'BASELINE_TOOL_CREATE')
    tool_id = _cid(created.stdout.strip())
    observed = adapter.installer_binding(intent, cid, pg_image, tool_id, image, source,
                                          image_labels)
    require(validate_running_with_installer(intent, allocated, observed, tool_id) == live,
            'BASELINE_TOOL_TARGET_CHANGED')
    require(adapter.engine() == i.engine_id, 'BASELINE_ENGINE_CHANGED')
    completed = _run(('container', 'start', '--attach', tool_id), timeout=120)
    expected = (['FRESH_ACL_WORKER: PASS (V2 305/305, exact ACL staged, rollback, runtime NOLOGIN)'] if stage_acl else
                ['FRESH_VERSIONED_WORKER: PASS (atomic V1/V2, rollback, repeat rejection, 305/305, runtime NOLOGIN)']
                if versioned else ['PASS: local baseline provisioned; strict schema equivalence 297/297',
                                   'FRESH_BASELINE_WORKER: PASS'])
    require(completed.returncode == 0 and completed.stdout.splitlines() == expected, 'BASELINE_TOOL_FAILED')
    # Auto-removal must have completed. Revalidate exact original PG identity
    # and its sole-consumer proof, not name-based cleanup or a retry.
    require(validate_running(intent, allocated, adapter.running(intent, cid, pg_image)) == live,
            'BASELINE_TARGET_CHANGED')
