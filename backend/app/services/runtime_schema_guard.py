"""Read-only PostgreSQL 16 startup compatibility check.

Inventory derived from Schema Contract V1; not a full drift or ACL validator.
"""
import time

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, OperationalError, InterfaceError, TimeoutError

REQUIRED_COLUMNS = {
    "closed_room_retention": "pin closed_at",
    "event_agendas": "event_id steps",
    "event_decks": "id event_id name agenda_unlinked_since page_count pages",
    "event_drafts": "id owner_id title organization scheduled_at revision created_at updated_at",
    "event_game_sessions": "event_id pin instance_id quiz_id created_at",
    "event_presentation_retention": "event_id preference program_completed_at",
    "event_quiz_selections": "event_id quiz_id",
    "event_reports": "event_id event_title quiz_title completed_at expires_at ranking",
    "event_runs": "event_id display_key title steps cursor view revision",
    "event_step_reports": "instance_id event_title quiz_title completed_at expires_at ranking",
    "event_step_sessions": "event_id step_id pin instance_id quiz_id",
    "game_players": "room_pin name token_hash score answered_question_index",
    "game_room_identities": "pin instance_id",
    "game_rooms": "pin quiz_id host_email phase question_index remaining_seconds deadline_epoch answer_stats",
    "import_history": "id session_id filename owner_email quiz_id created_at total_rows imported_rows skipped_rows warning_rows error_rows status message",
    "poll_definitions": "id owner_id question options revision created_at",
    "poll_import_batches": "id owner_id file_sha256 poll_ids created_at",
    "poll_participants": "id session_id join_key_digest token_digest joined_at",
    "poll_sessions": "id poll_id definition_revision invite_digest display_digest status created_at",
    "poll_votes": "id session_id participant_id option_index accepted_at",
    "published_quiz_sets": "id quiz_id slug description topic audience difficulty collection stage grade subject school_topic version is_published",
    "questions": "id quiz_id question image_url image_alt_text explanation option1 option2 option3 option4 correct time",
    "quiz_reports": "id instance_id pin host_email quiz_id quiz_title completed_at expires_at ranking",
    "quizzes": "id title owner_email",
    "users": "id email password_hash",
}
REQUIRED_UNIQUE_KEYS = frozenset({
    ("closed_room_retention", ("pin",)),
    ("event_agendas", ("event_id",)),
    ("event_decks", ("id",)),
    ("event_drafts", ("id",)),
    ("event_game_sessions", ("instance_id",)),
    ("event_game_sessions", ("event_id",)),
    ("event_presentation_retention", ("event_id",)),
    ("event_quiz_selections", ("event_id",)),
    ("event_reports", ("event_id",)),
    ("event_runs", ("display_key",)),
    ("event_runs", ("event_id",)),
    ("event_step_reports", ("instance_id",)),
    ("event_step_sessions", ("instance_id",)),
    ("event_step_sessions", ("event_id", "step_id",)),
    ("game_players", ("room_pin", "name",)),
    ("game_room_identities", ("instance_id",)),
    ("game_room_identities", ("pin",)),
    ("game_rooms", ("pin",)),
    ("import_history", ("id",)),
    ("import_history", ("session_id",)),
    ("poll_definitions", ("id",)),
    ("poll_import_batches", ("id",)),
    ("poll_import_batches", ("owner_id", "file_sha256",)),
    ("poll_participants", ("id",)),
    ("poll_participants", ("session_id", "join_key_digest",)),
    ("poll_sessions", ("display_digest",)),
    ("poll_sessions", ("invite_digest",)),
    ("poll_sessions", ("id",)),
    ("poll_votes", ("id",)),
    ("poll_votes", ("session_id", "participant_id",)),
    ("published_quiz_sets", ("id",)),
    ("published_quiz_sets", ("quiz_id",)),
    ("published_quiz_sets", ("slug",)),
    ("questions", ("id",)),
    ("quiz_reports", ("id",)),
    ("quizzes", ("id",)),
    ("users", ("email",)),
    ("users", ("id",)),
})
ATTEMPTS = 5
RETRY_DELAY_SECONDS = 2


class StartupGuardError(RuntimeError):
    """Sanitized startup rejection."""


def _check_schema(conn):
    conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
    conn.execute(text("SET LOCAL statement_timeout = '5s'"))
    conn.execute(text("SET LOCAL lock_timeout = '5s'"))
    if conn.execute(text("SHOW transaction_read_only")).scalar_one() != "on":
        raise StartupGuardError("Runtime read-only guard failed")
    version = conn.execute(text("SHOW server_version_num")).scalar_one()
    if not isinstance(version, str) or not version.isdecimal() or int(version) // 10000 != 16:
        raise StartupGuardError("Runtime PostgreSQL 16 required")
    rows = conn.execute(text("""
        SELECT c.relname, a.attname
        FROM pg_catalog.pg_class c
        JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid
        WHERE n.nspname='public' AND c.relkind='r'
          AND a.attnum>0 AND NOT a.attisdropped
          AND pg_catalog.pg_table_is_visible(c.oid)
    """))
    actual = {tuple(row) for row in rows}
    required = {(table, col) for table, cols in REQUIRED_COLUMNS.items()
                for col in cols.split()}
    if not required.issubset(actual):
        raise StartupGuardError("Runtime required schema missing or shadowed")
    rows = conn.execute(text("""
        SELECT c.relname, array_agg(a.attname::text ORDER BY k.ord)
        FROM pg_catalog.pg_index i
        JOIN pg_catalog.pg_class c ON c.oid=i.indrelid
        JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        CROSS JOIN LATERAL unnest(i.indkey) WITH ORDINALITY AS k(attnum, ord)
        JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid AND a.attnum=k.attnum
        WHERE n.nspname='public' AND c.relkind='r'
          AND i.indisunique AND i.indisvalid AND i.indisready
          AND i.indislive AND i.indimmediate
          AND i.indpred IS NULL AND i.indexprs IS NULL
          AND k.ord <= i.indnkeyatts
        GROUP BY c.relname, i.indexrelid
    """))
    keys = {(table, tuple(columns)) for table, columns in rows}
    if not REQUIRED_UNIQUE_KEYS.issubset(keys):
        raise StartupGuardError("Runtime required unique keys missing")


def _retryable_connection(error):
    if isinstance(error, TimeoutError):
        return True
    if not isinstance(error, (OperationalError, InterfaceError)):
        return False
    code = getattr(error.orig, "pgcode", None)
    # libpq can omit SQLSTATE for connection-establishment failures.
    return code is None or code.startswith("08") or code == "57P03"


def _verify_runtime(engine, check, sleep):
    """Bound connection attempts; never retry a failed schema check."""
    if engine.dialect.name != "postgresql":
        raise StartupGuardError("Runtime PostgreSQL required")
    for attempt in range(ATTEMPTS):
        try:
            conn = engine.connect()
        except (DBAPIError, TimeoutError) as error:
            if not _retryable_connection(error):
                raise StartupGuardError("Runtime database connection rejected") from None
            if attempt == ATTEMPTS - 1:
                raise StartupGuardError("Runtime database unavailable") from None
            sleep(RETRY_DELAY_SECONDS)
            continue
        except Exception:
            raise StartupGuardError("Runtime database connection failed") from None
        try:
            with conn:
                with conn.begin():
                    check(conn)
            return
        except StartupGuardError:
            raise
        except Exception:
            raise StartupGuardError("Runtime schema check failed") from None


def verify_runtime_schema(engine, *, sleep=time.sleep):
    """Legacy compatibility gate; unchanged until explicit startup integration."""
    _verify_runtime(engine, _check_schema, sleep)


EXPECTED_REVISION = "0002_runtime_lock_columns"
LOCK_TABLES = frozenset({
    "quizzes", "event_game_sessions", "event_step_sessions", "published_quiz_sets",
})


def _check_versioned_security(conn, role, database):
    # All checks share the compatibility gate's read-only snapshot.
    identity = conn.execute(text("""
        SELECT current_database(), current_user, session_user,
               r.rolcanlogin AND NOT (r.rolinherit OR r.rolsuper OR r.rolcreatedb
                   OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls)
                   AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_auth_members m
                                   WHERE m.member=r.oid)
                   AND d.datdba<>r.oid
                   AND pg_catalog.has_database_privilege(current_user,d.oid,'CONNECT')
                   AND NOT pg_catalog.has_database_privilege(current_user,d.oid,'CONNECT WITH GRANT OPTION')
                   AND NOT pg_catalog.has_database_privilege(current_user,d.oid,'CREATE')
                   AND NOT pg_catalog.has_database_privilege(current_user,d.oid,'TEMP')
        FROM pg_catalog.pg_database d JOIN pg_catalog.pg_roles r ON r.rolname=current_user
        WHERE d.datname=current_database()
    """)).one()
    if tuple(identity[:3]) != (database, role, role) or identity[3] is not True:
        raise StartupGuardError("Runtime role or identity rejected")

    schemas = conn.execute(text("""
        SELECT n.nspname,
               pg_catalog.pg_get_userbyid(n.nspowner)<>current_user
               AND pg_catalog.has_schema_privilege(current_user,n.oid,'USAGE')
               AND NOT pg_catalog.has_schema_privilege(current_user,n.oid,'USAGE WITH GRANT OPTION')
               AND NOT pg_catalog.has_schema_privilege(current_user,n.oid,'CREATE')
               AND NOT EXISTS (SELECT 1 FROM pg_catalog.aclexplode(
                   COALESCE(n.nspacl,pg_catalog.acldefault('n',n.nspowner))) a
                   WHERE a.grantee=0)
        FROM pg_catalog.pg_namespace n WHERE n.nspname IN ('public','qb_migration')
    """)).tuples().all()
    if set(schemas) != {("public", True), ("qb_migration", True)}:
        raise StartupGuardError("Runtime schema privileges rejected")
    if conn.execute(text("""
        SELECT EXISTS (
            SELECT 1 FROM pg_catalog.pg_class c
            JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname IN ('public','qb_migration')
              AND pg_catalog.pg_get_userbyid(c.relowner)=current_user
        )
    """)).scalar_one():
        raise StartupGuardError("Runtime object ownership rejected")

    metadata = conn.execute(text("""
        SELECT c.relkind='r' AND NOT (c.relrowsecurity OR c.relforcerowsecurity)
            AND pg_catalog.has_table_privilege(current_user,c.oid,'SELECT')
            AND NOT pg_catalog.has_any_column_privilege(current_user,c.oid,'SELECT WITH GRANT OPTION')
            AND NOT pg_catalog.has_any_column_privilege(current_user,c.oid,'INSERT')
            AND NOT pg_catalog.has_any_column_privilege(current_user,c.oid,'UPDATE')
            AND NOT pg_catalog.has_any_column_privilege(current_user,c.oid,'REFERENCES')
            AND NOT pg_catalog.has_table_privilege(current_user,c.oid,'DELETE')
            AND NOT pg_catalog.has_table_privilege(current_user,c.oid,'TRUNCATE')
            AND NOT pg_catalog.has_table_privilege(current_user,c.oid,'TRIGGER')
            AND NOT EXISTS (SELECT 1 FROM pg_catalog.aclexplode(
                COALESCE(c.relacl,pg_catalog.acldefault('r',c.relowner))) a WHERE a.grantee=0)
            AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_attribute a
                CROSS JOIN LATERAL pg_catalog.aclexplode(a.attacl) acl
                WHERE a.attrelid=c.oid AND acl.grantee=0)
        FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='qb_migration' AND c.relname='alembic_version'
    """)).scalar_one_or_none()
    if metadata is not True:
        raise StartupGuardError("Runtime revision privileges rejected")
    versions = conn.execute(text("""
        SELECT version_num FROM qb_migration.alembic_version LIMIT 2
    """)).scalars().all()
    if versions != [EXPECTED_REVISION]:
        raise StartupGuardError("Runtime migration revision rejected")

    locks = conn.execute(text("""
        SELECT c.relname, a.attnotnull
               AND a.atttypid='pg_catalog.bool'::pg_catalog.regtype
               AND EXISTS (SELECT 1 FROM pg_catalog.pg_attrdef d
                   WHERE d.adrelid=c.oid AND d.adnum=a.attnum
                     AND pg_catalog.pg_get_expr(d.adbin,d.adrelid)='true')
               AND EXISTS (SELECT 1 FROM pg_catalog.pg_constraint k
                   WHERE k.conrelid=c.oid AND k.contype='c' AND k.convalidated
                     AND k.conname='ck_' || c.relname || '_qb_lock_constant'
                     AND pg_catalog.pg_get_constraintdef(k.oid)='CHECK ((qb_lock_constant = true))')
               AND pg_catalog.has_column_privilege(current_user,c.oid,a.attnum,'UPDATE')
               AND NOT pg_catalog.has_column_privilege(current_user,c.oid,a.attnum,'UPDATE WITH GRANT OPTION')
               AND NOT pg_catalog.has_table_privilege(current_user,c.oid,'UPDATE')
        FROM pg_catalog.pg_class c
        JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid
        WHERE n.nspname='public' AND c.relkind='r' AND a.attname='qb_lock_constant'
            AND a.attnum>0 AND NOT a.attisdropped
    """)).tuples().all()
    if set(locks) != {(table, True) for table in LOCK_TABLES}:
        raise StartupGuardError("Runtime lock column privileges rejected")


def verify_versioned_runtime_schema(engine, *, sleep=time.sleep):
    """V2 startup candidate; does not replace full migration/ACL validation."""
    role, database = engine.url.username, engine.url.database
    if not role or not database:
        raise StartupGuardError("Runtime identity configuration rejected")

    def check(conn):
        _check_schema(conn)
        _check_versioned_security(conn, role, database)

    _verify_runtime(engine, check, sleep)


def probe_versioned_runtime(engine):
    """Single, bounded-operation, read-only identity/revision readiness probe.

    Unavailability is false; confirmed identity/revision or non-transient
    database rejection requires full startup revalidation.
    """
    try:
        with engine.connect() as conn:
            with conn.begin():
                conn.execute(text("SET TRANSACTION READ ONLY"))
                conn.execute(text("SET LOCAL statement_timeout = '5s'"))
                conn.execute(text("SET LOCAL lock_timeout = '5s'"))
                row = conn.execute(text("""
                    SELECT current_database(), current_user, session_user
                """)).one()
                if tuple(row) != (engine.url.database, engine.url.username, engine.url.username):
                    raise StartupGuardError("Runtime readiness identity rejected")
                revisions = conn.execute(text("""
                    SELECT version_num FROM qb_migration.alembic_version LIMIT 2
                """)).scalars().all()
                if revisions != [EXPECTED_REVISION]:
                    raise StartupGuardError("Runtime readiness revision rejected")
        return True
    except StartupGuardError:
        raise
    except (DBAPIError, TimeoutError) as error:
        if _retryable_connection(error) or getattr(getattr(error, "orig", None), "pgcode", None) in (
            "57P01", "57P02", "57014", "55P03",
        ):
            return False
        raise StartupGuardError("Runtime readiness database rejected") from None
    except Exception:
        raise StartupGuardError("Runtime readiness check failed") from None
