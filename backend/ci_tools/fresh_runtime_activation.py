"""Hosted-only, same-invocation socket activation after exact ACL staging."""
import re

from ci_tools.fresh_admin_bootstrap import _cid, _run, require
from ci_tools.fresh_role_setup import _token
from local_tools.docker_evidence import hosted_guard

_ACTIVATE_SQL = r"""
\getenv expected_system QB_FRESH_SYSTEM
\getenv runtime_password QB_FRESH_RUNTIME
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
 current_database()='quizblast_local' AND current_user='postgres' AND session_user='postgres'
 AND inet_server_addr() IS NULL AND inet_client_addr() IS NULL
 AND current_setting('listen_addresses')='' AND current_setting('server_version_num')::int / 10000=16
 AND (SELECT system_identifier::text FROM pg_control_system())=:'expected_system'
 AND EXISTS(SELECT 1 FROM pg_database WHERE datname=current_database()
     AND pg_get_userbyid(datdba)='qb_local_migrator'
     AND shobj_description(oid,'pg_database')='qb-local-acl-staged:0002_runtime_lock_columns')
 AND (SELECT array_agg(version_num::text) FROM qb_migration.alembic_version)=ARRAY['0002_runtime_lock_columns']::text[]
 AND EXISTS(SELECT 1 FROM pg_roles r WHERE rolname='qb_local_runtime'
     AND NOT rolcanlogin AND NOT rolinherit AND NOT rolsuper AND NOT rolcreatedb
     AND NOT rolcreaterole AND NOT rolreplication AND NOT rolbypassrls
     AND NOT EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=r.oid OR m.roleid=r.oid))
 AND has_database_privilege('qb_local_runtime',current_database(),'CONNECT')
 AND NOT has_database_privilege('qb_local_runtime',current_database(),'CREATE')
 AND NOT has_database_privilege('qb_local_runtime',current_database(),'TEMP')
 AND has_table_privilege('qb_local_runtime','qb_migration.alembic_version','SELECT')
 AND NOT has_any_column_privilege('qb_local_runtime','qb_migration.alembic_version','UPDATE')
) AS ready \gset
\if :ready
\else
 ROLLBACK;
 \quit
\endif
ALTER ROLE qb_local_runtime LOGIN PASSWORD :'runtime_password';
COMMENT ON DATABASE quizblast_local IS 'qb-local-runtime-ready:0002_runtime_lock_columns';
COMMIT;
\echo FRESH_RUNTIME_ACTIVATED
"""
_RUNTIME_SQL = """
BEGIN READ ONLY;
SELECT (
 current_database()='quizblast_local' AND current_user='qb_local_runtime' AND session_user=current_user
 AND inet_server_addr() IS NULL AND inet_client_addr() IS NULL
 AND current_setting('listen_addresses')='' AND current_setting('server_version_num')::int / 10000=16
 AND current_setting('transaction_read_only')='on'
 AND EXISTS(SELECT 1 FROM pg_database WHERE datname=current_database()
     AND pg_get_userbyid(datdba)='qb_local_migrator'
     AND shobj_description(oid,'pg_database')='qb-local-runtime-ready:0002_runtime_lock_columns')
 AND (SELECT array_agg(version_num::text) FROM qb_migration.alembic_version)=ARRAY['0002_runtime_lock_columns']::text[]
 AND EXISTS(SELECT 1 FROM pg_roles WHERE rolname=current_user AND rolcanlogin
     AND NOT rolinherit AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole
     AND NOT rolreplication AND NOT rolbypassrls)
 AND NOT has_database_privilege(current_user,current_database(),'CREATE')
 AND NOT has_database_privilege(current_user,current_database(),'TEMP')
 AND NOT has_table_privilege(current_user,'public.quizzes','UPDATE')
 AND has_column_privilege(current_user,'public.quizzes','qb_lock_constant','UPDATE')
 AND NOT has_column_privilege(current_user,'public.quizzes','title','UPDATE')
);
COMMIT;
"""
_DENY_SQL = "BEGIN; UPDATE qb_migration.alembic_version SET version_num=version_num; ROLLBACK;"


def _call(cid, role, sql, env):
    require((role, sql) in (('postgres', _ACTIVATE_SQL),
                            ('qb_local_runtime', _RUNTIME_SQL), ('qb_local_runtime', _DENY_SQL)),
            'ACTIVATION_SCOPE')
    require(set(env) == ({'PGPASSWORD', 'QB_FRESH_SYSTEM', 'QB_FRESH_RUNTIME'} if role == 'postgres'
                         else {'PGPASSWORD'}), 'ACTIVATION_ENV')
    args = ['container', 'exec', '-i', '--user', 'postgres', '--env', 'LC_ALL=C']
    for key in sorted(env):
        args.extend(('--env', key))
    args.extend((_cid(cid), 'psql', '-X', '-w', '-qAt', '-v', 'ON_ERROR_STOP=1',
                 '-h', '/var/run/postgresql', '-p', '5432', '-U', role,
                 '-d', 'quizblast_local', '-f', '-'))
    return _run(tuple(args), env, input_text=sql)


def activate(cid, admin_password, system_id, *, retain=False):
    hosted_guard()
    require(re.fullmatch('[0-9a-f]{64}', admin_password) and admin_password != '0'*64
            and re.fullmatch('[1-9][0-9]{0,19}', system_id), 'ACTIVATION_IDENTITY')
    password = _token()
    require(password != admin_password, 'ACTIVATION_SECRET_COLLISION')
    result = _call(cid, 'postgres', _ACTIVATE_SQL,
                   {'PGPASSWORD': admin_password, 'QB_FRESH_SYSTEM': system_id,
                    'QB_FRESH_RUNTIME': password})
    require(result.returncode == 0 and result.stdout.splitlines() == ['FRESH_RUNTIME_ACTIVATED'],
            'ACTIVATION_NOT_COMMITTED')
    good = _call(cid, 'qb_local_runtime', _RUNTIME_SQL, {'PGPASSWORD': password})
    require(good.returncode == 0 and good.stdout.strip() == 't', 'ACTIVATION_RUNTIME_IDENTITY')
    bad = _call(cid, 'qb_local_runtime', _RUNTIME_SQL, {'PGPASSWORD': '0'*64})
    require(bad.returncode != 0 and not bad.stdout.strip()
            and 'password authentication failed' in bad.stderr, 'ACTIVATION_BAD_PASSWORD')
    denied = _call(cid, 'qb_local_runtime', _DENY_SQL, {'PGPASSWORD': password})
    require(denied.returncode != 0 and not denied.stdout.strip()
            and 'permission denied for table alembic_version' in denied.stderr, 'ACTIVATION_METADATA_WRITE')
    good = _call(cid, 'qb_local_runtime', _RUNTIME_SQL, {'PGPASSWORD': password})
    require(good.returncode == 0 and good.stdout.strip() == 't', 'ACTIVATION_RUNTIME_CHANGED')
    # Only the same-invocation controller may consume the handoff secret.
    return password if retain else None
