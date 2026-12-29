"""Extend an event report using a separately configured operator login."""
import argparse
import os
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from app.services.event_store import report_utc


OPERATOR_URL_ENV = 'QB_OPERATOR_DATABASE_URL'
OPERATOR_ROLE_ENV = 'QB_OPERATOR_DATABASE_ROLE'
REPORT_TABLES = frozenset({'event_reports', 'event_step_reports'})
READ_TABLES = REPORT_TABLES | {'event_step_sessions'}


class OperatorConnectionError(RuntimeError):
    """Sanitized operator identity or privilege rejection."""


def operator_url():
    """Require an explicit PostgreSQL connection; no runtime fallback."""
    try:
        url = make_url(os.environ[OPERATOR_URL_ENV])
        expected_role = os.environ[OPERATOR_ROLE_ENV]
        if (url.drivername not in ('postgresql', 'postgresql+psycopg2')
                or not expected_role or url.username != expected_role or not url.password
                or not url.database or not (url.host or url.query.get('host'))
                or set(url.query) - {'host', 'port', 'sslmode', 'sslrootcert', 'sslcert', 'sslkey'}
                or any(not isinstance(value, str) for value in url.query.values())
                or (url.host and 'host' in url.query)
                or ('port' in url.query and (url.port is not None
                    or not url.query['port'].isdigit() or not 1 <= int(url.query['port']) <= 65535))):
            raise ValueError
        return url
    except Exception:
        raise OperatorConnectionError('Explicit operator database configuration required') from None


def verify_operator(conn, url):
    """Fail closed on an unexpected login or public-schema effective ACL."""
    conn.execute(text("SET LOCAL statement_timeout = '5s'"))
    conn.execute(text("SET LOCAL lock_timeout = '5s'"))
    conn.execute(text("SET LOCAL search_path = pg_catalog, public"))
    row = conn.execute(text("""
        SELECT current_database(), current_user, session_user,
               current_setting('server_version_num')::integer,
               r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls,
               EXISTS (SELECT 1 FROM pg_catalog.pg_auth_members m WHERE m.member=r.oid),
               pg_catalog.has_database_privilege(current_user,current_database(),'CREATE'),
               pg_catalog.has_schema_privilege(current_user,'public','CREATE'),
               pg_catalog.has_schema_privilege(current_user,'public','USAGE')
        FROM pg_catalog.pg_roles r WHERE r.rolname=current_user
    """)).one()
    if (tuple(row[:3]) != (url.database, url.username, url.username)
            or row[3] // 10000 != 16 or tuple(row[4:]) != (False, False, False, False, True)):
        raise OperatorConnectionError('Operator database identity rejected')

    tables = conn.execute(text("""
        SELECT c.relname,
               pg_catalog.has_table_privilege(current_user,c.oid,'SELECT'),
               pg_catalog.has_any_column_privilege(current_user,c.oid,'SELECT'),
               pg_catalog.has_any_column_privilege(current_user,c.oid,'SELECT WITH GRANT OPTION'),
               pg_catalog.has_any_column_privilege(current_user,c.oid,'INSERT'),
               pg_catalog.has_table_privilege(current_user,c.oid,'UPDATE'),
               pg_catalog.has_any_column_privilege(current_user,c.oid,'UPDATE'),
               pg_catalog.has_table_privilege(current_user,c.oid,'DELETE'),
               pg_catalog.has_table_privilege(current_user,c.oid,'TRUNCATE'),
               pg_catalog.has_any_column_privilege(current_user,c.oid,'REFERENCES'),
               pg_catalog.has_table_privilege(current_user,c.oid,'TRIGGER')
        FROM pg_catalog.pg_class c
        JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f')
    """)).all()
    if not READ_TABLES.issubset({row[0] for row in tables}):
        raise OperatorConnectionError('Operator database schema rejected')
    for row in tables:
        name = row[0]
        read = name in READ_TABLES
        if tuple(row[1:]) != (read, read, False, False, False, name in REPORT_TABLES,
                              False, False, False, False):
            raise OperatorConnectionError('Operator database privileges rejected')
    columns = conn.execute(text("""
        SELECT c.relname,a.attname,
               pg_catalog.has_column_privilege(current_user,c.oid,a.attnum,'UPDATE'),
               pg_catalog.has_column_privilege(current_user,c.oid,a.attnum,'UPDATE WITH GRANT OPTION')
        FROM pg_catalog.pg_attribute a
        JOIN pg_catalog.pg_class c ON c.oid=a.attrelid
        JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f')
          AND a.attnum>0 AND NOT a.attisdropped
    """)).all()
    if not {(name, 'expires_at') for name in REPORT_TABLES}.issubset(
            {(row[0], row[1]) for row in columns}):
        raise OperatorConnectionError('Operator expiry columns missing')
    for name, column, allowed, grantable in columns:
        if allowed != (name in REPORT_TABLES and column == 'expires_at') or grantable:
            raise OperatorConnectionError('Operator database column privileges rejected')
    if conn.execute(text("""
        SELECT EXISTS (
            SELECT 1 FROM pg_catalog.pg_class c
            JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='public' AND c.relkind='S'
              AND (pg_catalog.has_sequence_privilege(current_user,c.oid,'USAGE')
                   OR pg_catalog.has_sequence_privilege(current_user,c.oid,'SELECT')
                   OR pg_catalog.has_sequence_privilege(current_user,c.oid,'UPDATE'))
        )
    """)).scalar_one():
        raise OperatorConnectionError('Operator sequence privileges rejected')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('event_id', type=UUID)
    parser.add_argument('expires_at', type=datetime.fromisoformat)
    parser.add_argument('--step-id', type=UUID,
                        help='Quiz step within this event; omit for a legacy single-session report')
    args = parser.parse_args()
    if args.expires_at.utcoffset() is None:
        parser.error('expires_at must include a timezone')

    engine = None
    try:
        url = operator_url()
        engine = create_engine(url, poolclass=NullPool, hide_parameters=True,
                               connect_args={'connect_timeout': 5})
        with engine.begin() as conn:
            verify_operator(conn, url)
            if args.step_id is None:
                table, key, value = 'event_reports', 'event_id', args.event_id.hex
            else:
                value = conn.execute(text("""
                    SELECT instance_id FROM public.event_step_sessions
                    WHERE event_id=:event_id AND step_id=:step_id
                """), {'event_id': args.event_id.hex, 'step_id': str(args.step_id)}).scalar_one_or_none()
                if value is None:
                    parser.error('event report not found')
                table, key = 'event_step_reports', 'instance_id'
            # Table/key are internal constants from the two existing report paths.
            expiry = conn.execute(text(
                f"SELECT expires_at FROM public.{table} WHERE {key}=:value FOR UPDATE"
            ), {'value': value}).scalar_one_or_none()
            if expiry is None:
                parser.error('event report not found')
            if report_utc(expiry) <= datetime.now(timezone.utc):
                parser.error('event report has expired')
            if args.expires_at <= report_utc(expiry):
                parser.error('new expiry must be later than current expiry')
            result = conn.execute(text(
                f"UPDATE public.{table} SET expires_at=:expiry WHERE {key}=:value"
            ), {'expiry': args.expires_at.astimezone(timezone.utc), 'value': value})
            if result.rowcount != 1:
                raise OperatorConnectionError('Operator report update rejected')
    except OperatorConnectionError as error:
        parser.error(str(error))
    except Exception:
        # Never print raw URL, driver exception or parameter details.
        parser.error('Operator database operation failed')
    finally:
        if engine is not None:
            engine.dispose()
    print(args.expires_at.isoformat())


if __name__ == '__main__':
    main()
