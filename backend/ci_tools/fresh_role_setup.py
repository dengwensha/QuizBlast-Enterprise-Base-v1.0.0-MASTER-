"""One-shot role/database setup for the already verified hosted fresh fixture.

No runtime grants or baseline DDL. The runtime role remains NOLOGIN.
CREATE DATABASE cannot run in a transaction; any failed phase quarantines the
target via the enclosing lifecycle. No cleanup, retry, or adoption.
"""
import re
import secrets
from dataclasses import dataclass

from ci_tools.fresh_admin_bootstrap import _cid, _run, require
from local_tools.docker_evidence import hosted_guard


# All names and SQL are fixed; only securely quoted hex credentials, marker
# and the established system identity are passed in from child environment.
# psql quiet mode and captured stderr/stdout prevent credential publication.
_SETUP_SQL = r"""
\getenv migrator_password QB_FRESH_MIGRATOR
\getenv runtime_password QB_FRESH_RUNTIME
\getenv marker_comment QB_FRESH_MARKER
\getenv expected_system QB_FRESH_SYSTEM
SET search_path = pg_catalog;
SET statement_timeout = '30s';
SET lock_timeout = '5s';
SELECT pg_try_advisory_lock(62060503) AS locked \gset
\if :locked
\else
  \quit
\endif
BEGIN;
SELECT (
    current_database() = 'postgres' AND current_user = 'postgres' AND session_user = 'postgres'
    AND inet_server_addr() IS NULL AND current_setting('server_version_num')::int / 10000 = 16
    AND NOT pg_is_in_recovery()
    AND (SELECT system_identifier::text FROM pg_control_system()) = :'expected_system'
    AND (SELECT array_agg(datname::text ORDER BY datname) FROM pg_database)
        = ARRAY['postgres','template0','template1']::text[]
    AND NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname <> 'postgres' AND rolname !~ '^pg_')
) AS fresh_ok \gset
\if :fresh_ok
\else
  ROLLBACK;
  \quit
\endif
CREATE ROLE qb_local_migrator NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS PASSWORD :'migrator_password';
CREATE ROLE qb_local_runtime NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS PASSWORD :'runtime_password';
-- These are only the default DBs of the verified disposable dedicated cluster.
REVOKE CONNECT, TEMPORARY ON DATABASE postgres, template1 FROM PUBLIC;
COMMIT;
\echo ROLE_SETUP_ROLES_COMMITTED
CREATE DATABASE quizblast_local OWNER qb_local_migrator TEMPLATE template0;
\echo ROLE_SETUP_DATABASE_CREATED
\connect quizblast_local postgres /var/run/postgresql 5432
BEGIN;
SET LOCAL search_path = pg_catalog;
SET LOCAL statement_timeout = '30s';
SET LOCAL lock_timeout = '5s';
SELECT pg_try_advisory_xact_lock(62060503) AS locked \gset
\if :locked
\else
  ROLLBACK;
  \quit
\endif
SELECT (
    current_database() = 'quizblast_local' AND current_user = 'postgres'
    AND session_user = 'postgres' AND inet_server_addr() IS NULL
    AND (SELECT system_identifier::text FROM pg_control_system()) = :'expected_system'
    AND EXISTS (SELECT 1 FROM pg_database WHERE datname = current_database()
            AND pg_get_userbyid(datdba) = 'qb_local_migrator'
            AND shobj_description(oid, 'pg_database') IS NULL)
    AND NOT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                    WHERE n.nspname='public')
    AND NOT EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
                    WHERE n.nspname='public')
    AND NOT EXISTS (SELECT 1 FROM pg_namespace
                    WHERE nspname NOT IN ('public','pg_catalog','information_schema','pg_toast'))
    AND (SELECT count(*) FROM pg_roles WHERE rolname IN ('qb_local_migrator','qb_local_runtime')
            AND NOT rolcanlogin AND NOT rolinherit AND NOT rolsuper AND NOT rolcreatedb
            AND NOT rolcreaterole AND NOT rolreplication AND NOT rolbypassrls) = 2
) AS target_ok \gset
\if :target_ok
\else
  ROLLBACK;
  \quit
\endif
REVOKE ALL ON DATABASE quizblast_local FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
COMMENT ON DATABASE quizblast_local IS :'marker_comment';
ALTER ROLE qb_local_migrator LOGIN;
SELECT (
    (SELECT count(*) FROM pg_authid WHERE rolname IN ('qb_local_migrator','qb_local_runtime')
        AND rolcanlogin = (rolname = 'qb_local_migrator')
        AND NOT rolinherit AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole
        AND NOT rolreplication AND NOT rolbypassrls AND rolpassword LIKE 'SCRAM-SHA-256$%') = 2
    AND NOT EXISTS (SELECT 1 FROM pg_auth_members m JOIN pg_roles r
                    ON r.oid=m.member OR r.oid=m.roleid
                    WHERE r.rolname IN ('qb_local_migrator','qb_local_runtime'))
    AND EXISTS (SELECT 1 FROM pg_database WHERE datname=current_database()
                AND pg_get_userbyid(datdba)='qb_local_migrator'
                AND shobj_description(oid,'pg_database')=:'marker_comment')
    AND has_database_privilege('qb_local_migrator',current_database(),'CONNECT')
    AND has_schema_privilege('qb_local_migrator','public','CREATE')
    AND has_schema_privilege('qb_local_migrator','public','USAGE')
    AND NOT has_database_privilege('qb_local_runtime',current_database(),'CONNECT')
    AND NOT has_database_privilege('qb_local_runtime',current_database(),'CREATE')
    AND NOT has_database_privilege('qb_local_runtime',current_database(),'TEMP')
    AND NOT has_schema_privilege('qb_local_runtime','public','CREATE')
    AND NOT has_schema_privilege('qb_local_runtime','public','USAGE')
    AND NOT EXISTS (SELECT 1 FROM pg_database WHERE datallowconn AND datname<>current_database()
                    AND (has_database_privilege('qb_local_migrator',oid,'CONNECT')
                    OR has_database_privilege('qb_local_runtime',oid,'CONNECT')))
) AS final_ok \gset
\if :final_ok
  COMMIT;
  \echo ROLE_SETUP_COMMITTED
\else
  ROLLBACK;
  \quit
\endif
"""

_MIGRATOR_SQL = r"""
\getenv marker_comment QB_FRESH_MARKER
BEGIN READ ONLY;
SELECT (
    current_database()='quizblast_local' AND current_user='qb_local_migrator'
    AND session_user=current_user AND inet_server_addr() IS NULL
    AND current_setting('server_version_num')::int / 10000 = 16
    AND current_setting('transaction_read_only')='on'
    AND EXISTS (SELECT 1 FROM pg_catalog.pg_database WHERE datname=current_database()
                AND pg_get_userbyid(datdba)=current_user
                AND shobj_description(oid,'pg_database')=:'marker_comment')
    AND EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname=current_user
                AND rolcanlogin AND NOT rolinherit AND NOT rolsuper AND NOT rolcreatedb
                AND NOT rolcreaterole AND NOT rolreplication AND NOT rolbypassrls)
);
COMMIT;
"""

_RUNTIME_SQL = 'SELECT 1;'


def _token():
    value = secrets.token_hex(32)
    require(type(value) is str and re.fullmatch('[0-9a-f]{64}', value)
            and value != '0'*64, 'ROLE_SETUP_SECRET')
    return value


def _psql(cid, role, database, sql, env):
    # Private fixed callers only; no external SQL or target is accepted by
    # the controller. Secret values and script text are never argv values.
    require((role, database, sql) in (
        ('postgres', 'postgres', _SETUP_SQL),
        ('qb_local_migrator', 'quizblast_local', _MIGRATOR_SQL),
        ('qb_local_runtime', 'quizblast_local', _RUNTIME_SQL)), 'ROLE_SETUP_SCOPE')
    args = ['container', 'exec', '-i', '--user', 'postgres', '--env', 'LC_ALL=C']
    for key in sorted(env):
        require(key in ('PGPASSWORD', 'QB_FRESH_MIGRATOR', 'QB_FRESH_RUNTIME',
                        'QB_FRESH_MARKER', 'QB_FRESH_SYSTEM'), 'ROLE_SETUP_ENV')
        args.extend(('--env', key))
    args.extend((_cid(cid), 'psql', '-X', '-w', '-qAt', '-v', 'ON_ERROR_STOP=1',
                 '-h', '/var/run/postgresql', '-p', '5432', '-U', role,
                 '-d', database, '-f', '-'))
    return _run(tuple(args), env, input_text=sql)


@dataclass(frozen=True, slots=True, repr=False)
class _InstallerSecrets:
    migrator: str
    nonce: str


def provision(cid, admin_password, system_id):
    """Within the same trusted controller; private installer credentials only."""
    hosted_guard()
    _cid(cid)
    require(type(admin_password) is str and re.fullmatch('[0-9a-f]{64}', admin_password)
            and admin_password != '0'*64, 'ROLE_SETUP_ADMIN_SECRET')
    require(type(system_id) is str and re.fullmatch('[1-9][0-9]{0,19}', system_id),
            'ROLE_SETUP_SYSTEM')
    migrator, runtime, nonce = (_token() for _ in range(3))
    require(len({admin_password, migrator, runtime, nonce}) == 4, 'ROLE_SETUP_SECRET_COLLISION')
    marker = 'qb-local-provision:' + nonce
    result = _psql(cid, 'postgres', 'postgres', _SETUP_SQL,
                   {'PGPASSWORD': admin_password, 'QB_FRESH_MIGRATOR': migrator,
                    'QB_FRESH_RUNTIME': runtime, 'QB_FRESH_MARKER': marker,
                    'QB_FRESH_SYSTEM': system_id})
    stages = result.stdout.splitlines()
    expected = ['ROLE_SETUP_ROLES_COMMITTED', 'ROLE_SETUP_DATABASE_CREATED', 'ROLE_SETUP_COMMITTED']
    if result.returncode != 0 or stages != expected:
        # Emit only static stage categories, never SQL, output, or stderr.
        category = ('ROLE_SETUP_PARTIAL_DATABASE' if stages[:2] == expected[:2] else
                    'ROLE_SETUP_PARTIAL_ROLES' if stages[:1] == expected[:1] else
                    'ROLE_SETUP_NOT_COMMITTED')
        require(False, category)
    login = _psql(cid, 'qb_local_migrator', 'quizblast_local', _MIGRATOR_SQL,
                  {'PGPASSWORD': migrator, 'QB_FRESH_MARKER': marker})
    require(login.returncode == 0 and login.stdout.strip() == 't', 'ROLE_SETUP_MIGRATOR')
    denied = _psql(cid, 'qb_local_runtime', 'quizblast_local', _RUNTIME_SQL,
                   {'PGPASSWORD': runtime})
    require(denied.returncode != 0 and not denied.stdout.strip()
            and 'is not permitted to log in' in denied.stderr, 'ROLE_SETUP_RUNTIME')
    return _InstallerSecrets(migrator, nonce)
