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


def verify_runtime_schema(engine, *, sleep=time.sleep):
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
                    _check_schema(conn)
            return
        except StartupGuardError:
            raise
        except Exception:
            raise StartupGuardError("Runtime schema check failed") from None
