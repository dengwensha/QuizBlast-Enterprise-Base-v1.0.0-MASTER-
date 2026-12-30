"""Hosted-only PG16 bootstrap transport; no arbitrary SQL mutation API.

The disposable PG container receives its own generated admin password through
Docker's environment transport, never a command argument value or log.
Docker administrators can inspect container metadata; this is not a secret
store or an operator/production credential mechanism.
"""
import os
import re
import secrets
import subprocess
import time

from local_tools.docker_evidence import hosted_guard
from local_tools.fresh_target_contract import FreshTargetError


# A single constant read-only query. No external SQL, URL, role or password
# argument reaches the SQL grammar. The final field is the server system ID.
_ADMIN_SQL = """
BEGIN READ ONLY;
SELECT (
    current_database() = 'postgres' AND current_user = 'postgres'
    AND session_user = 'postgres'
    AND current_setting('server_version_num')::int / 10000 = 16
    AND inet_server_addr() IS NULL AND inet_client_addr() IS NULL
    AND current_setting('listen_addresses') = ''
    AND current_setting('unix_socket_directories') = '/var/run/postgresql'
    AND current_setting('password_encryption') = 'scram-sha-256'
    AND current_setting('transaction_read_only') = 'on'
    AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname = current_user AND rolsuper AND rolcanlogin)
    AND EXISTS (SELECT 1 FROM pg_database WHERE datname = current_database()
                AND pg_get_userbyid(datdba) = current_user)
    AND EXISTS (SELECT 1 FROM pg_hba_file_rules WHERE type = 'local')
    AND NOT EXISTS (SELECT 1 FROM pg_hba_file_rules
                    WHERE error IS NOT NULL OR auth_method IS DISTINCT FROM 'scram-sha-256')
), (SELECT system_identifier::text FROM pg_control_system());
COMMIT;
"""


def require(condition, category):
    if not condition:
        raise FreshTargetError(category)


def _cid(value):
    require(type(value) is str and re.fullmatch('[0-9a-f]{64}', value)
            and value != '0'*64, 'BOOTSTRAP_CONTAINER')
    return value


def _run(args, secret_env=None, *, input_text=None, timeout=35):
    hosted_guard()
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(('PG', 'POSTGRES_', 'QB_FRESH_'))}
    if secret_env is not None:
        env.update(secret_env)
    try:
        result = subprocess.run(
            ['docker', '--host', 'unix:///var/run/docker.sock', *args],
            capture_output=True, text=True, encoding='utf-8', timeout=timeout,
            check=False, env=env, input=input_text)
    except (OSError, UnicodeError, subprocess.TimeoutExpired):
        raise FreshTargetError('BOOTSTRAP_TRANSPORT') from None
    return result


class AdminBootstrap:
    def __init__(self):
        hosted_guard()
        self._password = secrets.token_hex(32)
        require(re.fullmatch('[0-9a-f]{64}', self._password)
                and self._password != '0'*64, 'BOOTSTRAP_PASSWORD')

    def create(self, args):
        require(type(args) is tuple and args[:2] == ('container', 'create')
                and re.fullmatch('sha256:[0-9a-f]{64}', args[-1]), 'BOOTSTRAP_CREATE')
        # Pass only the variable *name* to Docker; the password is present
        # only in the child process environment and the ephemeral DB container.
        options = ('--env', 'POSTGRES_PASSWORD',
                   '--env', 'POSTGRES_USER=postgres', '--env', 'POSTGRES_DB=postgres',
                   '--env', 'POSTGRES_INITDB_ARGS=--auth-local=scram-sha-256 --auth-host=scram-sha-256')
        result = _run((*args[:-1], *options, args[-1],
                       '-c', 'listen_addresses=', '-c', 'unix_socket_directories=/var/run/postgresql',
                       '-c', 'password_encryption=scram-sha-256'),
                      {'POSTGRES_PASSWORD': self._password})
        require(result.returncode == 0, 'BOOTSTRAP_CREATE')
        return _cid(result.stdout.strip())

    def provision_local(self, cid, system_id):
        # The same fresh lifecycle revalidates the running binding before and
        # after this one-shot role/database operation.
        from ci_tools.fresh_role_setup import provision
        self._installer_secrets = provision(cid, self._password, system_id)

    def install_local(self, adapter, intent, allocated, live, image, *, versioned=False, stage_acl=False):
        from ci_tools.fresh_baseline_install import install
        credentials = getattr(self, '_installer_secrets', None)
        require(credentials is not None, 'BASELINE_CREDENTIALS')
        self._installer_secrets = None
        # Never return secrets, nor retain a reusable installation permit.
        if stage_acl:
            require(versioned, 'BASELINE_TARGET_MODE')
            install(adapter, intent, allocated, live, image, credentials, versioned=True, stage_acl=True)
        elif versioned:
            install(adapter, intent, allocated, live, image, credentials, versioned=True)
        else:
            install(adapter, intent, allocated, live, image, credentials)

    def activate_local(self, cid, system_id, *, network=False):
        from ci_tools.fresh_runtime_activation import activate
        if network:
            self._network_secret = activate(cid, self._password, system_id, retain=True)
        else:
            activate(cid, self._password, system_id)

    def handoff_local(self, adapter, intent, allocated, live, image, system_id, *, application=False):
        from ci_tools.fresh_network_handoff import handoff
        secret = getattr(self, '_network_secret', None)
        require(secret is not None, 'HANDOFF_SECRET_MISSING')
        self._network_secret = None
        return handoff(adapter, intent, allocated, live, image, system_id, self._password, secret, application=application)

    def start(self, cid):
        result = _run(('container', 'start', _cid(cid)))
        require(result.returncode == 0 and result.stdout.strip() == cid, 'BOOTSTRAP_START')

    def _query(self, cid, password):
        return _run(('container', 'exec', '--user', 'postgres', '--env', 'PGPASSWORD',
                     '--env', 'LC_ALL=C', _cid(cid), 'psql', '-X', '-w', '-qAt',
                     '-v', 'ON_ERROR_STOP=1', '-h', '/var/run/postgresql',
                     '-p', '5432', '-U', 'postgres', '-d', 'postgres', '-c', _ADMIN_SQL),
                    {'PGPASSWORD': password})

    @staticmethod
    def _identity(result):
        require(result.returncode == 0, 'BOOTSTRAP_ADMIN_QUERY')
        match = re.fullmatch(r't\|([1-9][0-9]{0,19})\n?', result.stdout)
        require(match is not None, 'BOOTSTRAP_ADMIN_IDENTITY')
        return match[1]

    def verify(self, cid):
        # Official image temporarily starts an init server. Wait for final
        # postgres as PID 1 before accepting an authenticated read.
        for attempt in range(30):
            pid = _run(('container', 'exec', '--user', 'postgres', _cid(cid),
                        'cat', '/proc/1/comm'))
            if pid.returncode == 0 and pid.stdout.strip() == 'postgres':
                good = self._query(cid, self._password)
                if good.returncode == 0:
                    identity = self._identity(good)
                    break
            if attempt == 29:
                raise FreshTargetError('BOOTSTRAP_NOT_READY')
            time.sleep(2)
        # An explicit bad password must fail for authentication, not merely
        # because the container or socket is unavailable.
        bad = self._query(cid, '0'*64)
        require(bad.returncode != 0 and 'password authentication failed' in bad.stderr
                and not bad.stdout.strip(), 'BOOTSTRAP_BAD_PASSWORD')
        require(self._identity(self._query(cid, self._password)) == identity,
                'BOOTSTRAP_SERVER_CHANGED')
        return identity
