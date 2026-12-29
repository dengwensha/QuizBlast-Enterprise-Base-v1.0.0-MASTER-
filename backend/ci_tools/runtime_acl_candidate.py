"""A03-S09 CI-only independent effective runtime ACL validator.

Candidate from A03-V04; never grants permissions, connects by itself or
activates a production role. The fixed column name is for the temporary
socket-only test variant, not a production schema contract.
"""
from types import MappingProxyType

from sqlalchemy import text
from migrations.validation.quizblast_profile import load_contract

LOCK_COLUMN = "qb_acl_lock_probe"
TABLE_POLICY = MappingProxyType({
    "closed_room_retention": (True, ()),
    "event_agendas": (True, ("steps",)),
    "event_decks": (True, ("agenda_unlinked_since",)),
    "event_drafts": (True, ("title", "organization", "scheduled_at", "revision", "updated_at")),
    "event_game_sessions": (False, ("qb_acl_lock_probe",)),
    "event_presentation_retention": (True, ("preference", "program_completed_at")),
    "event_quiz_selections": (True, ("quiz_id",)),
    "event_reports": (True, ()),
    "event_runs": (False, ("steps", "cursor", "view", "revision")),
    "event_step_reports": (True, ()),
    "event_step_sessions": (False, ("qb_acl_lock_probe",)),
    "game_players": (True, ("score", "answered_question_index")),
    "game_room_identities": (True, ()),
    "game_rooms": (True, ("phase", "question_index", "answer_stats", "remaining_seconds", "deadline_epoch")),
    "import_history": (False, ()),
    "poll_definitions": (False, ()),
    "poll_import_batches": (False, ()),
    "poll_participants": (False, ()),
    "poll_sessions": (False, ("status",)),
    "poll_votes": (False, ()),
    "published_quiz_sets": (False, ("qb_acl_lock_probe",)),
    "questions": (True, ("question", "image_url", "image_alt_text", "explanation", "option1", "option2", "option3", "option4", "correct", "time")),
    "quiz_reports": (True, ()),
    "quizzes": (True, ("qb_acl_lock_probe",)),
    "users": (False, ()),
})
SEQUENCES = frozenset({"import_history_id_seq", "published_quiz_sets_id_seq",
                       "questions_id_seq", "quizzes_id_seq", "users_id_seq"})
LOCK_TABLES = frozenset(t for t, (_, columns) in TABLE_POLICY.items() if LOCK_COLUMN in columns)


class ACLMismatch(RuntimeError):
    """Sanitized mismatch; no credentials or raw driver exceptions."""


def require(condition, label):
    if not condition:
        raise ACLMismatch(label)


def expected_columns():
    """Crosscheck candidate inventory against independently pinned V1 schema."""
    baseline = load_contract()
    names = {r["table_name"] for r in baseline["tables"]}
    require(names == set(TABLE_POLICY) and len(names) == 25, "policy table inventory")
    require({r["sequencename"] for r in baseline["sequences"]} == SEQUENCES,
            "policy sequence inventory")
    columns = {t: set() for t in names}
    for row in baseline["columns"]:
        columns[row["table_name"]].add(row["column_name"])
    require(len(LOCK_TABLES) == 4 and sum(len(c) for _, c in TABLE_POLICY.values()) == 36
            and sum(delete for delete, _ in TABLE_POLICY.values()) == 14, "policy counts")
    for table, (_, update) in TABLE_POLICY.items():
        if table in LOCK_TABLES:
            require(LOCK_COLUMN not in columns[table], "baseline already has candidate lock column")
            columns[table].add(LOCK_COLUMN)
        require(set(update).issubset(columns[table]) and len(set(update)) == len(update),
                "policy update column inventory")
    return {(table, col) for table, cols in columns.items() for col in cols}


def verify_effective_acl(engine, *, database, role, owner, installed_marker):
    """Read-only, repeatable-read catalog comparison of effective ACLs.

    Scope is the public schema in the explicitly marked disposable PG16
    Unix-socket fixture. No structural successor or cluster-wide security claim.
    """
    try:
        require(engine.dialect.name == "postgresql", "PostgreSQL required")
        expected = expected_columns()
        with engine.begin() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            conn.execute(text("SET LOCAL statement_timeout = '10s'"))
            conn.execute(text("SET LOCAL lock_timeout = '5s'"))
            conn.execute(text("SET LOCAL search_path = pg_catalog, public"))
            require(conn.execute(text("SHOW transaction_read_only")).scalar_one() == "on",
                    "read-only transaction")
            ident = conn.execute(text("""
                SELECT current_database(), current_user, session_user,
                       current_setting('server_version_num')::integer,
                       pg_catalog.inet_server_addr() IS NULL AND pg_catalog.inet_client_addr() IS NULL,
                       pg_catalog.shobj_description(d.oid,'pg_database'),
                       o.rolname,
                       r.rolcanlogin,
                       r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls,
                       EXISTS(SELECT 1 FROM pg_catalog.pg_auth_members m WHERE m.member=r.oid),
                       pg_catalog.has_database_privilege(current_user,d.oid,'CONNECT'),
                       pg_catalog.has_database_privilege(current_user,d.oid,'CONNECT WITH GRANT OPTION'),
                       pg_catalog.has_database_privilege(current_user,d.oid,'CREATE'),
                       pg_catalog.has_database_privilege(current_user,d.oid,'TEMP'),
                       pg_catalog.has_schema_privilege(current_user,'public','USAGE'),
                       pg_catalog.has_schema_privilege(current_user,'public','USAGE WITH GRANT OPTION'),
                       pg_catalog.has_schema_privilege(current_user,'public','CREATE')
                FROM pg_catalog.pg_database d
                JOIN pg_catalog.pg_roles o ON o.oid=d.datdba
                JOIN pg_catalog.pg_roles r ON r.rolname=current_user
                WHERE d.datname=current_database()
            """)).one()
            require(tuple(ident[:3]) == (database, role, role) and ident[3] // 10000 == 16
                    and tuple(ident[4:]) == (True, installed_marker, owner, True, False, False,
                                             True, False, False, False, True, False, False)
                    and role != owner, "role or target identity")
            require(not conn.execute(text("""
                SELECT EXISTS (
                    SELECT 1 FROM pg_catalog.pg_namespace n
                    WHERE n.nspname='public'
                      AND n.nspowner=(SELECT oid FROM pg_catalog.pg_roles WHERE rolname=current_user)
                    UNION ALL
                    SELECT 1 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                    WHERE n.nspname='public'
                      AND c.relowner=(SELECT oid FROM pg_catalog.pg_roles WHERE rolname=current_user)
                )
            """)).scalar_one(), "runtime object ownership")
            require(not conn.execute(text("""
                SELECT EXISTS (
                    SELECT 1 FROM pg_catalog.pg_default_acl d
                    CROSS JOIN LATERAL pg_catalog.aclexplode(d.defaclacl) a
                    WHERE (d.defaclnamespace=0 OR d.defaclnamespace='public'::regnamespace)
                      AND a.grantee IN (0,(SELECT oid FROM pg_catalog.pg_roles WHERE rolname=current_user))
                )
            """)).scalar_one(), "unexpected default ACL")
            require(not conn.execute(text("""
                SELECT EXISTS (
                    SELECT 1 FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
                    WHERE n.nspname='public'
                )
            """)).scalar_one(), "unexpected public routine")

            tables = conn.execute(text("""
                SELECT c.relname, c.relkind::text,
                       pg_catalog.has_table_privilege(current_user,c.oid,'SELECT'),
                       pg_catalog.has_table_privilege(current_user,c.oid,'INSERT'),
                       pg_catalog.has_table_privilege(current_user,c.oid,'UPDATE'),
                       pg_catalog.has_table_privilege(current_user,c.oid,'DELETE'),
                       pg_catalog.has_table_privilege(current_user,c.oid,'TRUNCATE'),
                       pg_catalog.has_table_privilege(current_user,c.oid,'REFERENCES'),
                       pg_catalog.has_table_privilege(current_user,c.oid,'TRIGGER'),
                       pg_catalog.has_table_privilege(current_user,c.oid,'SELECT WITH GRANT OPTION'),
                       pg_catalog.has_table_privilege(current_user,c.oid,'INSERT WITH GRANT OPTION'),
                       pg_catalog.has_table_privilege(current_user,c.oid,'UPDATE WITH GRANT OPTION'),
                       pg_catalog.has_table_privilege(current_user,c.oid,'DELETE WITH GRANT OPTION')
                FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f','c')
            """)).all()
            require({(r[0],r[1]) for r in tables} == {(t,"r") for t in TABLE_POLICY},
                    "unexpected or missing public relation")
            for row in tables:
                name = row[0]
                delete, _ = TABLE_POLICY[name]
                require(tuple(row[2:]) == (True, True, False, delete, False, False, False,
                                            False, False, False, False), "table ACL: " + name)
            columns = conn.execute(text("""
                SELECT c.relname,a.attname,
                       pg_catalog.has_column_privilege(current_user,c.oid,a.attnum,'SELECT'),
                       pg_catalog.has_column_privilege(current_user,c.oid,a.attnum,'INSERT'),
                       pg_catalog.has_column_privilege(current_user,c.oid,a.attnum,'UPDATE'),
                       pg_catalog.has_column_privilege(current_user,c.oid,a.attnum,'REFERENCES'),
                       pg_catalog.has_column_privilege(current_user,c.oid,a.attnum,'SELECT WITH GRANT OPTION'),
                       pg_catalog.has_column_privilege(current_user,c.oid,a.attnum,'INSERT WITH GRANT OPTION'),
                       pg_catalog.has_column_privilege(current_user,c.oid,a.attnum,'UPDATE WITH GRANT OPTION'),
                       pg_catalog.has_column_privilege(current_user,c.oid,a.attnum,'REFERENCES WITH GRANT OPTION')
                FROM pg_catalog.pg_attribute a JOIN pg_catalog.pg_class c ON c.oid=a.attrelid
                JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='public' AND c.relkind IN ('r','p')
                  AND a.attnum>0 AND NOT a.attisdropped
            """)).all()
            require({(r[0],r[1]) for r in columns} == expected, "column inventory")
            for row in columns:
                table, col = row[:2]
                _, updates = TABLE_POLICY[table]
                require(tuple(row[2:]) == (True, True, col in updates, False,
                                            False, False, False, False),
                        "column ACL: " + table + "." + col)
            sequences = conn.execute(text("""
                SELECT c.relname,
                       pg_catalog.has_sequence_privilege(current_user,c.oid,'USAGE'),
                       pg_catalog.has_sequence_privilege(current_user,c.oid,'SELECT'),
                       pg_catalog.has_sequence_privilege(current_user,c.oid,'UPDATE'),
                       pg_catalog.has_sequence_privilege(current_user,c.oid,'USAGE WITH GRANT OPTION'),
                       pg_catalog.has_sequence_privilege(current_user,c.oid,'SELECT WITH GRANT OPTION'),
                       pg_catalog.has_sequence_privilege(current_user,c.oid,'UPDATE WITH GRANT OPTION')
                FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='public' AND c.relkind='S'
            """)).all()
            require({r[0] for r in sequences} == SEQUENCES, "sequence inventory")
            for row in sequences:
                require(tuple(row[1:]) == (True, False, False, False, False, False),
                        "sequence ACL: " + row[0])
            return len(tables), len(columns), len(sequences)
    except ACLMismatch:
        raise
    except Exception:
        raise ACLMismatch("effective ACL inspection failed") from None
