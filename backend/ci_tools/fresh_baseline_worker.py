"""Hosted socket-only worker; no admin, runtime credential or Docker access."""
import os

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from local_tools import provision_database as p
from migrations.validation.postgres_inspector import inspect_schema
from migrations.validation.quizblast_profile import load_contract, validate


def require(condition):
    if not condition:
        raise RuntimeError('Fresh baseline worker rejected')


def main():
    require(os.environ.get('GITHUB_ACTIONS') == 'true'
            and os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted')
    require(not any(k in os.environ for k in ('POSTGRES_PASSWORD', 'QB_FRESH_RUNTIME',
                'QB_FRESH_MIGRATOR', 'QB_LOCAL_TEST_RUNTIME_PASSWORD', 'DOCKER_HOST',
                'DOCKER_CONTEXT')))
    env = dict(os.environ)
    target = env.get('QB_LOCAL_INSTALL_TARGET', '0001_baseline')
    require(target in ('0001_baseline', '0002_runtime_lock_columns', '0002_runtime_lock_columns_acl'))
    if target != '0001_baseline':
        from ci_tools.fresh_versioned_install import run
        run(env, stage_acl=target.endswith('_acl'))
        return
    url, _ = p.configuration([p.CONFIRM], env)
    p.initialize([p.CONFIRM], env)
    engine = create_engine(url, poolclass=NullPool, hide_parameters=True,
                           connect_args={'connect_timeout': 5})
    try:
        result = validate(load_contract(), inspect_schema(engine))
        require(result.passed and result.matched == 297)
        with engine.connect() as conn:
            row = conn.execute(text("""
                SELECT pg_catalog.shobj_description(d.oid, 'pg_database'),
                       NOT r.rolcanlogin,
                       NOT pg_catalog.has_database_privilege(r.oid,d.oid,'CONNECT'),
                       NOT pg_catalog.has_schema_privilege(r.oid,'public','USAGE')
                FROM pg_catalog.pg_database d CROSS JOIN pg_catalog.pg_roles r
                WHERE d.datname=current_database() AND r.rolname='qb_local_runtime'
            """)).one()
            require(tuple(row) == (p.INSTALLED_MARKER, True, True, True))
        try:
            p.initialize([p.CONFIRM], env)
        except p.LocalProvisionError as error:
            require(str(error) == 'Local database already initialized')
        else:
            raise RuntimeError('Fresh baseline replay accepted')
        print('FRESH_BASELINE_WORKER: PASS')
    finally:
        engine.dispose()


if __name__ == '__main__':
    try:
        main()
    except Exception:
        raise SystemExit('FRESH_BASELINE_WORKER: FAIL') from None
