"""Exercise the actual local provisioner on a dedicated networkless CI cluster."""
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep
from unittest.mock import patch

from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool
from local_tools import provision_database as p
from app.services.runtime_schema_guard import verify_runtime_schema
from migrations.validation.postgres_inspector import inspect_schema
from migrations.validation.quizblast_profile import load_contract, validate


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def check_column_and_sequence_privileges(engine, runtime):
    """A03-S01: real PostgreSQL privilege semantics on this CI fixture only.

    The existing test role is deliberately not the integrated NOLOGIN role.
    The title grant is a disposable probe, not a product lock-column decision.
    """
    def identity(conn, role):
        conn.execute(text("SET LOCAL statement_timeout = '10s'"))
        conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        row = conn.execute(text("""
            SELECT current_database(), current_user, session_user,
                   current_setting('server_version_num')::integer,
                   pg_catalog.inet_server_addr() IS NULL
                       AND pg_catalog.inet_client_addr() IS NULL,
                   pg_catalog.shobj_description(d.oid, 'pg_database'),
                   r.rolsuper, r.rolcreatedb, r.rolcreaterole,
                   r.rolreplication, r.rolbypassrls,
                   d.datdba = (SELECT oid FROM pg_catalog.pg_roles
                                WHERE rolname='qb_local_migrator'),
                   NOT EXISTS (SELECT 1 FROM pg_catalog.pg_auth_members m
                               WHERE m.member=r.oid)
            FROM pg_catalog.pg_database d
            JOIN pg_catalog.pg_roles r ON r.rolname=current_user
            WHERE d.datname=current_database()
        """)).one()
        require(tuple(row[:3]) == (p.DATABASE, role, role)
                and row[3] // 10000 == 16 and row[4] is True
                and row[5] == p.INSTALLED_MARKER
                and tuple(row[6:11]) == (False,) * 5
                and tuple(row[11:]) == (True, True),
                "Privilege fixture identity mismatch")

    def denied(sql, params=None):
        with runtime.connect() as conn:
            tx = conn.begin()
            try:
                identity(conn, "qb_local_runtime")
                try:
                    conn.execute(text(sql), params or {})
                except DBAPIError as error:
                    require(getattr(error.orig, "pgcode", None) == "42501",
                            "Privilege probe wrong SQLSTATE")
                else:
                    raise AssertionError("Privilege denial unexpectedly succeeded")
            finally:
                tx.rollback()

    def verify_catalog(conn, expected_title):
        # Each individual privilege is checked; comma lists mean OR in PG.
        flags = conn.execute(text("""
            SELECT pg_catalog.has_table_privilege(current_user,'public.quizzes','SELECT'),
                   pg_catalog.has_table_privilege(current_user,'public.quizzes','UPDATE'),
                   pg_catalog.has_any_column_privilege(current_user,'public.quizzes','UPDATE'),
                   pg_catalog.has_column_privilege(current_user,'public.quizzes','title','UPDATE'),
                   pg_catalog.has_column_privilege(current_user,'public.quizzes','title','UPDATE WITH GRANT OPTION'),
                   pg_catalog.has_column_privilege(current_user,'public.quizzes','owner_email','UPDATE'),
                   pg_catalog.has_column_privilege(current_user,'public.quizzes','id','UPDATE'),
                   pg_catalog.has_sequence_privilege(current_user,'public.users_id_seq','USAGE'),
                   pg_catalog.has_sequence_privilege(current_user,'public.users_id_seq','SELECT'),
                   pg_catalog.has_sequence_privilege(current_user,'public.users_id_seq','UPDATE'),
                   pg_catalog.has_sequence_privilege(current_user,'public.users_id_seq','USAGE WITH GRANT OPTION')
        """)).one()
        require(tuple(flags) == (True, False, expected_title, expected_title,
                                  False, False, False, True, False, False, False),
                "Unexpected effective privilege set")

    def verify_no_probe_access():
        with runtime.begin() as conn:
            identity(conn, "qb_local_runtime")
            remaining = conn.execute(text("""
                SELECT pg_catalog.has_any_column_privilege(current_user,'public.quizzes','SELECT'),
                       pg_catalog.has_any_column_privilege(current_user,'public.quizzes','UPDATE'),
                       pg_catalog.has_any_column_privilege(current_user,'public.users','SELECT'),
                       pg_catalog.has_any_column_privilege(current_user,'public.users','INSERT'),
                       pg_catalog.has_sequence_privilege(current_user,'public.users_id_seq','USAGE')
            """)).one()
            require(tuple(remaining) == (False,) * 5, "Unexpected probe privileges")

    verify_no_probe_access()
    with engine.begin() as conn:
        identity(conn, p.ROLE)
        require(conn.execute(text("SELECT count(*) FROM public.quizzes")).scalar_one() == 0
                and conn.execute(text("SELECT count(*) FROM public.users")).scalar_one() == 0,
                "Empty synthetic fixture required")
        conn.execute(text("INSERT INTO public.quizzes(id,title) VALUES (-2147483647,'acl-probe')"))
        conn.execute(text("GRANT USAGE ON SCHEMA public TO qb_local_runtime"))
        conn.execute(text("GRANT SELECT ON public.quizzes TO qb_local_runtime"))
        conn.execute(text("GRANT SELECT, INSERT ON public.users TO qb_local_runtime"))
        conn.execute(text("GRANT USAGE ON SEQUENCE public.users_id_seq TO qb_local_runtime"))
    try:
        # Existing positive row proves that the negative locks are meaningful.
        with runtime.begin() as conn:
            identity(conn, "qb_local_runtime")
            verify_catalog(conn, False)
            require(conn.execute(text("SELECT title FROM public.quizzes WHERE id=-2147483647")).scalar_one()
                    == "acl-probe", "Synthetic row missing")
        denied("SELECT title FROM public.quizzes WHERE id=-2147483647 FOR UPDATE")
        denied("SELECT title FROM public.quizzes WHERE id=-2147483647 FOR SHARE")
        print("PASS A03-S01: SELECT works; both row locks denied 42501 without UPDATE")

        with engine.begin() as conn:
            identity(conn, p.ROLE)
            conn.execute(text("GRANT UPDATE(title) ON public.quizzes TO qb_local_runtime"))
        # A column grant gives real data mutation permission, not lock-only
        # authorization. Deliberately change the existing row then rollback.
        with runtime.connect() as conn:
            tx = conn.begin()
            try:
                identity(conn, "qb_local_runtime")
                verify_catalog(conn, True)
                for stmt in (
                    "SELECT title FROM public.quizzes WHERE id=-2147483647 FOR UPDATE",
                    "SELECT title FROM public.quizzes WHERE id=-2147483647 FOR SHARE",
                ):
                    require(conn.execute(text(stmt)).scalar_one() == "acl-probe",
                            "Row lock did not select synthetic row")
                require(conn.execute(text("""
                    UPDATE public.quizzes SET title='acl-probe-changed'
                    WHERE id=-2147483647 RETURNING title
                """)).scalar_one() == "acl-probe-changed", "Column update failed")
            finally:
                tx.rollback()
        denied("UPDATE public.quizzes SET owner_email='acl@example.invalid' WHERE id=-2147483647")
        denied("UPDATE public.quizzes SET id=-2147483646 WHERE id=-2147483647")
        with engine.begin() as conn:
            identity(conn, p.ROLE)
            require(conn.execute(text("SELECT title,owner_email FROM public.quizzes WHERE id=-2147483647")).one()
                    == ("acl-probe", None), "Column probe rollback incomplete")
        print("PASS A03-S01: column UPDATE enables both locks and actual write; other columns denied 42501")

        with runtime.connect() as conn:
            tx = conn.begin()
            try:
                identity(conn, "qb_local_runtime")
                generated = conn.execute(text("""
                    INSERT INTO public.users(email,password_hash)
                    VALUES ('acl-sequence@example.invalid','synthetic')
                    RETURNING id
                """)).scalar_one()
                require(type(generated) is int and generated > 0,
                        "Generated ID unavailable")
                require(conn.execute(text("SELECT pg_catalog.currval('public.users_id_seq')")).scalar_one()
                        == generated, "USAGE currval failed")
                next_id = conn.execute(text("SELECT pg_catalog.nextval('public.users_id_seq')")).scalar_one()
                require(next_id > generated, "USAGE nextval failed")
            finally:
                tx.rollback()
        denied("SELECT last_value FROM public.users_id_seq")
        # If denial unexpectedly fails, target the already observed value;
        # no intentional rewind of a nontransactional sequence.
        denied("SELECT pg_catalog.setval('public.users_id_seq',:value)", {"value": next_id})
        with engine.begin() as conn:
            identity(conn, p.ROLE)
            require(conn.execute(text("SELECT count(*) FROM public.users")).scalar_one() == 0,
                    "Sequence insert rollback incomplete")
            require(conn.execute(text("SELECT last_value FROM public.users_id_seq")).scalar_one()
                    == next_id, "Unexpected sequence state")
        # nextval advances were real and intentionally not rolled back.
        print("PASS A03-S01: USAGE generated ID, currval and nextval; SELECT/setval denied 42501")
    finally:
        # Exact fixture-local cleanup only. No generic reset or role deletion.
        with engine.begin() as conn:
            identity(conn, p.ROLE)
            conn.execute(text("REVOKE UPDATE(title) ON public.quizzes FROM qb_local_runtime"))
            conn.execute(text("REVOKE SELECT ON public.quizzes FROM qb_local_runtime"))
            conn.execute(text("REVOKE SELECT, INSERT ON public.users FROM qb_local_runtime"))
            conn.execute(text("REVOKE USAGE ON SEQUENCE public.users_id_seq FROM qb_local_runtime"))
            conn.execute(text("REVOKE USAGE ON SCHEMA public FROM qb_local_runtime"))
            require(conn.execute(text("DELETE FROM public.quizzes WHERE id=-2147483647")).rowcount == 1,
                    "Synthetic probe cleanup failed")
    verify_no_probe_access()
    print("PASS A03-S01: temporary probe privileges removed before existing CI grants")
    check_import_history_permissions(engine, runtime, identity)
    check_fixed_lock_application_paths(engine, runtime, identity)
    check_candidate_effective_acl(engine, runtime, identity)


def check_candidate_effective_acl(engine, runtime, identity):
    """A03-S09: exact candidate grants, independent catalog fault probes."""
    from ci_tools.runtime_acl_candidate import (
        ACLMismatch, LOCK_COLUMN, LOCK_TABLES, SEQUENCES, TABLE_POLICY,
        expected_columns, verify_effective_acl,
    )

    role = "qb_local_runtime"
    kwargs = dict(database=p.DATABASE, role=role, owner=p.ROLE, installed_marker=p.INSTALLED_MARKER)

    def verify():
        return verify_effective_acl(runtime, **kwargs)

    grants = [
        ("GRANT CONNECT ON DATABASE quizblast_local TO " + role,
         "REVOKE CONNECT ON DATABASE quizblast_local FROM " + role),
        ("GRANT USAGE ON SCHEMA public TO " + role, "REVOKE USAGE ON SCHEMA public FROM " + role),
    ]
    for table, (delete, update) in TABLE_POLICY.items():
        privilege = "SELECT, INSERT" + (", DELETE" if delete else "")
        grants.append((f"GRANT {privilege} ON public.{table} TO {role}",
                       f"REVOKE {privilege} ON public.{table} FROM {role}"))
        if update:
            columns = ",".join(update)
            grants.append((f"GRANT UPDATE({columns}) ON public.{table} TO {role}",
                           f"REVOKE UPDATE({columns}) ON public.{table} FROM {role}"))
    for sequence in sorted(SEQUENCES):
        grants.append((f"GRANT USAGE ON SEQUENCE public.{sequence} TO {role}",
                       f"REVOKE USAGE ON SEQUENCE public.{sequence} FROM {role}"))

    with engine.begin() as conn:
        identity(conn, p.ROLE)
        conn.execute(text("REVOKE CREATE, TEMPORARY ON DATABASE quizblast_local FROM PUBLIC"))
        conn.execute(text("REVOKE CREATE ON SCHEMA public FROM PUBLIC"))
        for table in sorted(LOCK_TABLES):
            conn.execute(text(f"ALTER TABLE public.{table} ADD COLUMN {LOCK_COLUMN} "
                              f"boolean NOT NULL DEFAULT true CHECK ({LOCK_COLUMN} = true)"))
        for grant, _ in grants:
            conn.execute(text(grant))

    def fault(add, restore, expected):
        # Independent negative mutations; validator only reads and may not fix
        # the injected defect. Re-run against the same defect before restoration.
        with engine.begin() as conn:
            identity(conn, p.ROLE)
            conn.execute(text(add))
        try:
            for _ in range(2):
                try:
                    verify()
                except ACLMismatch as error:
                    require(str(error) == expected, "Wrong ACL mismatch: " + str(error))
                else:
                    raise AssertionError("ACL drift passed: " + expected)
        finally:
            with engine.begin() as conn:
                identity(conn, p.ROLE)
                conn.execute(text(restore))
        require(verify() == (25, len(expected_columns()), 5), "ACL drift restoration failed")
        print("PASS A03-S09: rejected " + expected)

    try:
        require(verify() == (25, len(expected_columns()), 5), "Exact ACL candidate rejected")
        print("PASS A03-S09: exact candidate; 25 tables, all columns, 5 sequences")
        for add, restore, reason in (
            ("REVOKE SELECT ON public.users FROM qb_local_runtime",
             "GRANT SELECT ON public.users TO qb_local_runtime", "table ACL: users"),
            ("GRANT UPDATE ON public.users TO qb_local_runtime",
             "REVOKE UPDATE ON public.users FROM qb_local_runtime", "table ACL: users"),
            ("GRANT UPDATE(title) ON public.quizzes TO PUBLIC",
             "REVOKE UPDATE(title) ON public.quizzes FROM PUBLIC", "column ACL: quizzes.title"),
            ("GRANT UPDATE(qb_acl_lock_probe) ON public.quizzes TO qb_local_runtime WITH GRANT OPTION",
             "REVOKE GRANT OPTION FOR UPDATE(qb_acl_lock_probe) ON public.quizzes FROM qb_local_runtime",
             "column ACL: quizzes.qb_acl_lock_probe"),
            ("REVOKE USAGE ON SEQUENCE public.users_id_seq FROM qb_local_runtime",
             "GRANT USAGE ON SEQUENCE public.users_id_seq TO qb_local_runtime", "sequence ACL: users_id_seq"),
            ("GRANT SELECT ON SEQUENCE public.users_id_seq TO qb_local_runtime",
             "REVOKE SELECT ON SEQUENCE public.users_id_seq FROM qb_local_runtime", "sequence ACL: users_id_seq"),
            ("ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO qb_local_runtime",
             "ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE SELECT ON TABLES FROM qb_local_runtime",
             "unexpected default ACL"),
            ("CREATE TABLE public.qb_acl_unexpected(id integer)",
             "DROP TABLE public.qb_acl_unexpected", "unexpected or missing public relation"),
            ("GRANT CREATE ON SCHEMA public TO qb_local_runtime",
             "REVOKE CREATE ON SCHEMA public FROM qb_local_runtime", "role or target identity"),
            ("GRANT TEMPORARY ON DATABASE quizblast_local TO qb_local_runtime",
             "REVOKE TEMPORARY ON DATABASE quizblast_local FROM qb_local_runtime", "role or target identity"),
        ):
            fault(add, restore, reason)
    finally:
        with engine.begin() as conn:
            identity(conn, p.ROLE)
            for _, revoke in reversed(grants):
                conn.execute(text(revoke))
            for table in sorted(LOCK_TABLES):
                conn.execute(text(f"ALTER TABLE public.{table} DROP COLUMN {LOCK_COLUMN}"))
    result = validate(load_contract(), inspect_schema(engine))
    require(result.passed and result.matched == 297, "S09 baseline cleanup mismatch")
    with runtime.begin() as conn:
        identity(conn, role)
        require(not conn.execute(text("""
            SELECT EXISTS (
                SELECT 1 FROM pg_catalog.pg_class c
                JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='public' AND c.relkind='r'
                  AND (pg_catalog.has_any_column_privilege(current_user,c.oid,'SELECT')
                       OR pg_catalog.has_any_column_privilege(current_user,c.oid,'INSERT')
                       OR pg_catalog.has_any_column_privilege(current_user,c.oid,'UPDATE')
                       OR pg_catalog.has_table_privilege(current_user,c.oid,'DELETE'))
            )
        """)).scalar_one(), "Candidate ACL cleanup retained table grants")
        require(not conn.execute(text("""
            SELECT EXISTS (
                SELECT 1 FROM pg_catalog.pg_class c
                JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='public' AND c.relkind='S'
                  AND (pg_catalog.has_sequence_privilege(current_user,c.oid,'USAGE')
                       OR pg_catalog.has_sequence_privilege(current_user,c.oid,'SELECT')
                       OR pg_catalog.has_sequence_privilege(current_user,c.oid,'UPDATE'))
            )
        """)).scalar_one(), "Candidate ACL cleanup retained sequence grants")
    print("PASS A03-S09: candidate grants and columns removed; strict baseline 297/297")


def check_import_history_permissions(engine, runtime, identity):
    """A03-S02: actual import path with no UPDATE on import history.

    This is a narrow, temporary entitlement probe in the existing isolated
    socket fixture. It is not the final runtime grant set.
    """
    from io import BytesIO
    from secrets import token_hex
    from fastapi import UploadFile
    from openpyxl import Workbook
    from sqlalchemy.engine import URL

    owner = "acl-import@example.invalid"
    quiz_id = -2147483647
    grants = (
        ("GRANT USAGE ON SCHEMA public TO qb_local_runtime",
         "REVOKE USAGE ON SCHEMA public FROM qb_local_runtime"),
        ("GRANT SELECT ON public.quizzes, public.game_rooms TO qb_local_runtime",
         "REVOKE SELECT ON public.quizzes, public.game_rooms FROM qb_local_runtime"),
        ("GRANT UPDATE(title) ON public.quizzes TO qb_local_runtime",
         "REVOKE UPDATE(title) ON public.quizzes FROM qb_local_runtime"),
        ("GRANT SELECT, INSERT ON public.questions, public.import_history TO qb_local_runtime",
         "REVOKE SELECT, INSERT ON public.questions, public.import_history FROM qb_local_runtime"),
        ("GRANT USAGE ON SEQUENCE public.questions_id_seq, public.import_history_id_seq TO qb_local_runtime",
         "REVOKE USAGE ON SEQUENCE public.questions_id_seq, public.import_history_id_seq FROM qb_local_runtime"),
    )

    def verify_no_import_access(conn):
        flags = conn.execute(text("""
            SELECT pg_catalog.has_any_column_privilege(current_user,'public.quizzes','SELECT'),
                   pg_catalog.has_any_column_privilege(current_user,'public.quizzes','UPDATE'),
                   pg_catalog.has_any_column_privilege(current_user,'public.game_rooms','SELECT'),
                   pg_catalog.has_any_column_privilege(current_user,'public.questions','SELECT'),
                   pg_catalog.has_any_column_privilege(current_user,'public.questions','INSERT'),
                   pg_catalog.has_any_column_privilege(current_user,'public.import_history','SELECT'),
                   pg_catalog.has_any_column_privilege(current_user,'public.import_history','INSERT'),
                   pg_catalog.has_any_column_privilege(current_user,'public.import_history','UPDATE'),
                   pg_catalog.has_sequence_privilege(current_user,'public.questions_id_seq','USAGE'),
                   pg_catalog.has_sequence_privilege(current_user,'public.import_history_id_seq','USAGE')
        """)).one()
        require(tuple(flags) == (False,) * 10, "Unexpected import probe privileges")

    with runtime.begin() as conn:
        identity(conn, "qb_local_runtime")
        verify_no_import_access(conn)
    with engine.begin() as conn:
        identity(conn, p.ROLE)
        for table in ("quizzes", "questions", "import_history", "game_rooms"):
            # Fixed test-only inventory; all four must be empty.
            require(conn.execute(text("SELECT count(*) FROM public." + table)).scalar_one() == 0,
                    "Empty import fixture required")
        conn.execute(text("INSERT INTO public.quizzes(id,title,owner_email) VALUES (:id,'acl-import',:owner)"),
                     {"id": quiz_id, "owner": owner})
        for grant, _ in grants:
            conn.execute(text(grant))

    def upload(question):
        workbook = Workbook()
        try:
            ws = workbook.active
            ws.append(["Question", "OptionA", "OptionB", "OptionC", "OptionD", "Correct", "Time"])
            ws.append([question, "A", "B", "C", "D", "A", 15])
            stream = BytesIO()
            workbook.save(stream)
            stream.seek(0)
            return stream
        finally:
            workbook.close()

    def verify_history(session_id, status, count):
        with runtime.begin() as conn:
            identity(conn, "qb_local_runtime")
            flags = conn.execute(text("""
                SELECT pg_catalog.has_table_privilege(current_user,'public.import_history','SELECT'),
                       pg_catalog.has_table_privilege(current_user,'public.import_history','INSERT'),
                       pg_catalog.has_table_privilege(current_user,'public.import_history','UPDATE'),
                       pg_catalog.has_any_column_privilege(current_user,'public.import_history','UPDATE')
            """)).one()
            require(tuple(flags) == (True, True, False, False), "Import UPDATE unexpectedly granted")
            history = conn.execute(text("""
                SELECT status,imported_rows,total_rows,error_rows
                FROM public.import_history WHERE session_id=:sid AND owner_email=:owner AND quiz_id=:id
            """), {"sid": session_id, "owner": owner, "id": quiz_id}).one()
            require(tuple(history[:3]) == (status, 1 if status == "SUCCESS" else 0, 1)
                    and history[3] == (0 if status == "SUCCESS" else 1),
                    "Unexpected persisted import history")
            require(conn.execute(text("SELECT count(*) FROM public.questions WHERE quiz_id=:id"),
                                 {"id": quiz_id}).scalar_one() == count,
                    "Unexpected persisted question count")

    # Use a URL query parameter for the Unix socket directory, rather than
    # serializing the directory as a URL authority/hostname. No TCP fallback.
    url = URL.create(runtime.url.drivername, username=runtime.url.username,
                     password=runtime.url.password, database=p.DATABASE,
                     query={"host": p.SOCKET, "port": "5432"})
    try:
        require("app.main" not in sys.modules, "Application already initialized")
        with patch.dict(os.environ, {"DATABASE_URL": url.render_as_string(hide_password=False),
                                    "SECRET_KEY": token_hex(32), "QB_POLL_ENABLED": "0"}):
            import app.main as main_app
            try:
                with main_app.engine.begin() as conn:
                    identity(conn, "qb_local_runtime")
                token = "Bearer " + main_app.create_access_token({"sub": owner})
                operations = []
                inject_fault = [False]
                fault_reached = []

                def trace(conn, cursor, statement, params, context, executemany):
                    compiled = context.compiled
                    table = getattr(getattr(compiled, "statement", None), "table", None)
                    name = getattr(table, "name", None)
                    if name not in ("questions", "import_history"):
                        return
                    if context.isinsert:
                        operations.append((name, "INSERT"))
                        if inject_fault[0] and name == "questions" and not fault_reached:
                            # The real question INSERT has executed. Raising now
                            # forces the import transaction to roll back, then
                            # the app writes FAILED history in a new transaction.
                            fault_reached.append(True)
                            raise RuntimeError("synthetic import transaction fault")
                    elif context.isupdate:
                        operations.append((name, "UPDATE"))

                event.listen(main_app.engine, "after_cursor_execute", trace)
                try:
                    with upload("ACL successful synthetic question") as stream:
                        result = main_app._commit_quiz_import(
                            quiz_id, UploadFile(file=stream, filename="acl-success.xlsx"), token)
                    require(result.get("success") is True and result.get("imported") == 1,
                            "Restricted successful import failed")
                    success_id = result.get("session_id")
                    require(bool(success_id) and operations.count(("import_history", "INSERT")) == 1
                            and operations.count(("questions", "INSERT")) == 1
                            and ("import_history", "UPDATE") not in operations,
                            "Unexpected successful import SQL")
                    verify_history(success_id, "SUCCESS", 1)
                    with runtime.connect() as conn:
                        tx = conn.begin()
                        try:
                            identity(conn, "qb_local_runtime")
                            try:
                                conn.execute(text("""
                                    UPDATE public.import_history SET imported_rows=0
                                    WHERE session_id=:sid
                                """), {"sid": success_id})
                            except DBAPIError as error:
                                require(getattr(error.orig, "pgcode", None) == "42501",
                                        "Import history denial wrong SQLSTATE")
                            else:
                                raise AssertionError("Import history UPDATE unexpectedly allowed")
                        finally:
                            tx.rollback()
                    verify_history(success_id, "SUCCESS", 1)
                    print("PASS A03-S02: real import SUCCESS with INSERT-only history, no UPDATE entitlement")

                    operations.clear()
                    inject_fault[0] = True
                    with upload("ACL rolled-back synthetic question") as stream:
                        result = main_app._commit_quiz_import(
                            quiz_id, UploadFile(file=stream, filename="acl-failure.xlsx"), token)
                    failure_id = result.get("session_id")
                    require(result.get("error") == "commit_failed" and result.get("imported") == 0
                            and bool(failure_id) and failure_id != success_id and fault_reached == [True],
                            "Restricted import failure not reached")
                    require(operations.count(("questions", "INSERT")) == 1
                            and operations.count(("import_history", "INSERT")) >= 1
                            and ("import_history", "UPDATE") not in operations,
                            "Unexpected failed import SQL")
                    verify_history(failure_id, "FAILED", 1)
                    verify_history(success_id, "SUCCESS", 1)
                    with runtime.begin() as conn:
                        identity(conn, "qb_local_runtime")
                        require(conn.execute(text("SELECT count(*) FROM public.import_history WHERE quiz_id=:id"),
                                             {"id": quiz_id}).scalar_one() == 2, "Unexpected history rows")
                    print("PASS A03-S02: real question INSERT rolled back; FAILED history inserted without UPDATE")
                finally:
                    event.remove(main_app.engine, "after_cursor_execute", trace)
            finally:
                main_app.engine.dispose()
    finally:
        with engine.begin() as conn:
            identity(conn, p.ROLE)
            for _, revoke in reversed(grants):
                conn.execute(text(revoke))
            conn.execute(text("DELETE FROM public.questions WHERE quiz_id=:id"), {"id": quiz_id})
            conn.execute(text("DELETE FROM public.import_history WHERE quiz_id=:id AND owner_email=:owner"),
                         {"id": quiz_id, "owner": owner})
            require(conn.execute(text("DELETE FROM public.quizzes WHERE id=:id AND owner_email=:owner"),
                                 {"id": quiz_id, "owner": owner}).rowcount == 1,
                    "Synthetic import quiz cleanup failed")
    with runtime.begin() as conn:
        identity(conn, "qb_local_runtime")
        verify_no_import_access(conn)
    print("PASS A03-S02: temporary import privileges removed before existing CI grants")
    check_catalog_lock_permissions(engine, runtime, identity)


def check_fixed_lock_column(engine, runtime, identity, table):
    """A03-S05: temporary constant column on an existing isolated fixture row."""
    require(table in ("quizzes", "published_quiz_sets", "event_game_sessions",
                      "event_step_sessions"), "Unexpected fixed lock table")
    relation = "public." + table
    column = "qb_acl_lock_probe"
    with engine.begin() as conn:
        identity(conn, p.ROLE)
        require(conn.execute(text(f"SELECT count(*) FROM {relation}")).scalar_one() == 1,
                "Single existing fixed lock fixture row required")
        conn.execute(text(f"ALTER TABLE {relation} ADD COLUMN {column} "
                          f"boolean NOT NULL DEFAULT true CHECK ({column} = true)"))
    try:
        def deny(sql, expected):
            with runtime.connect() as conn:
                tx = conn.begin()
                try:
                    identity(conn, "qb_local_runtime")
                    try:
                        conn.execute(text(sql))
                    except DBAPIError as error:
                        require(getattr(error.orig, "pgcode", None) == expected,
                                "Unexpected fixed lock SQLSTATE: " + table)
                    else:
                        raise AssertionError("Fixed lock denial not reached: " + table)
                finally:
                    tx.rollback()

        with runtime.begin() as conn:
            identity(conn, "qb_local_runtime")
            require(conn.execute(text(f"SELECT {column} FROM {relation}")).scalar_one() is True,
                    "Fixed lock default missing")
            require(not conn.execute(text("""
                SELECT pg_catalog.has_any_column_privilege(current_user,:relation,'UPDATE')
            """), {"relation": relation}).scalar_one(), "Unexpected pre-grant UPDATE")
        deny(f"SELECT {column} FROM {relation} FOR UPDATE", "42501")
        deny(f"SELECT {column} FROM {relation} FOR SHARE", "42501")

        with engine.begin() as conn:
            identity(conn, p.ROLE)
            conn.execute(text(f"GRANT UPDATE({column}) ON {relation} TO qb_local_runtime"))
        with runtime.begin() as conn:
            identity(conn, "qb_local_runtime")
            flags = conn.execute(text("""
                SELECT a.attname,
                       pg_catalog.has_column_privilege(current_user,c.oid,a.attnum,'UPDATE'),
                       pg_catalog.has_column_privilege(current_user,c.oid,a.attnum,'UPDATE WITH GRANT OPTION')
                FROM pg_catalog.pg_attribute a
                JOIN pg_catalog.pg_class c ON c.oid=a.attrelid
                WHERE c.oid=CAST(:relation AS regclass)
                  AND a.attnum > 0 AND NOT a.attisdropped
                ORDER BY a.attnum
            """), {"relation": relation}).all()
            require(len(flags) > 1 and sum(name == column for name, _, _ in flags) == 1,
                    "Expected fixed and business columns")
            for name, allowed, grantable in flags:
                require(allowed == (name == column) and not grantable,
                        "Unexpected effective column privilege: " + table + "." + name)
            require(not conn.execute(text("""
                SELECT pg_catalog.has_table_privilege(current_user,:relation,'UPDATE')
            """), {"relation": relation}).scalar_one(), "Whole-table UPDATE allowed")
        for name, _, _ in flags:
            if name != column:
                quoted = runtime.dialect.identifier_preparer.quote(name)
                deny(f"UPDATE {relation} SET {quoted} = {quoted}", "42501")
        deny(f"UPDATE {relation} SET {column} = false", "23514")
        deny(f"UPDATE {relation} SET {column} = NULL", "23502")

        with runtime.connect() as conn:
            tx = conn.begin()
            try:
                identity(conn, "qb_local_runtime")
                require(conn.execute(text(f"UPDATE {relation} SET {column}=true RETURNING {column}"))
                        .scalar_one() is True, "Fixed constant UPDATE failed")
                require(conn.execute(text(f"SELECT {column} FROM {relation} FOR UPDATE"))
                        .scalar_one() is True, "Fixed row lock failed")
                deny(f"SELECT {column} FROM {relation} FOR UPDATE NOWAIT", "55P03")
            finally:
                tx.rollback()
        with runtime.begin() as conn:
            identity(conn, "qb_local_runtime")
            require(conn.execute(text(f"SELECT {column} FROM {relation} FOR SHARE"))
                    .scalar_one() is True, "Fixed share lock failed")
        print("PASS A03-S05: " + table + " fixed-only UPDATE, business columns denied, constraints and lock conflict")
    finally:
        with engine.begin() as conn:
            identity(conn, p.ROLE)
            conn.execute(text(f"REVOKE UPDATE({column}) ON {relation} FROM qb_local_runtime"))
            conn.execute(text(f"ALTER TABLE {relation} DROP COLUMN {column}"))
    with runtime.begin() as conn:
        identity(conn, "qb_local_runtime")
        require(not conn.execute(text("""
            SELECT pg_catalog.has_any_column_privilege(current_user,:relation,'UPDATE')
        """), {"relation": relation}).scalar_one(), "Fixed lock cleanup retained UPDATE")
    print("PASS A03-S05: " + table + " temporary column and grant removed")


def check_operator_report_permissions(engine, runtime, identity, legacy_event, step_instance, step_event):
    """A03-S07: distinct disposable login and real operator CLI SQL paths.

    S08 uses the explicit CLI configuration, not the runtime session
    factory. Production provisioning and credential delivery remain open.
    """
    from contextlib import redirect_stdout, redirect_stderr
    from datetime import timedelta
    from io import StringIO
    from sqlalchemy.engine import URL
    from app.services import extend_event_report
    from app.services.event_store import report_utc

    role = "qb_local_operator"
    password = os.environ["QB_LOCAL_TEST_OPERATOR_PASSWORD"]
    require(password and password not in (runtime.url.password, engine.url.password),
            "Distinct disposable operator password required")
    operator = create_engine(runtime.url.set(username=role, password=password),
                             poolclass=NullPool, hide_parameters=True)
    reports = ("event_reports", "event_step_reports")
    read_tables = (*reports, "event_step_sessions")
    grant_pairs = (
        ("GRANT USAGE ON SCHEMA public TO " + role, "REVOKE USAGE ON SCHEMA public FROM " + role),
        ("GRANT SELECT ON " + ", ".join("public." + t for t in read_tables) + " TO " + role,
         "REVOKE SELECT ON " + ", ".join("public." + t for t in read_tables) + " FROM " + role),
        ("GRANT UPDATE(expires_at) ON public.event_reports TO " + role,
         "REVOKE UPDATE(expires_at) ON public.event_reports FROM " + role),
        ("GRANT UPDATE(expires_at) ON public.event_step_reports TO " + role,
         "REVOKE UPDATE(expires_at) ON public.event_step_reports FROM " + role),
    )

    def verify_access(active):
        with operator.begin() as conn:
            identity(conn, role)
            rows = conn.execute(text("""
                SELECT c.relname,
                       pg_catalog.has_table_privilege(current_user,c.oid,'SELECT'),
                       pg_catalog.has_any_column_privilege(current_user,c.oid,'INSERT'),
                       pg_catalog.has_table_privilege(current_user,c.oid,'UPDATE'),
                       pg_catalog.has_table_privilege(current_user,c.oid,'DELETE'),
                       pg_catalog.has_any_column_privilege(current_user,c.oid,'UPDATE')
                FROM pg_catalog.pg_class c
                JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='public' AND c.relkind IN ('r','p')
            """)).all()
            require(set(read_tables).issubset({row[0] for row in rows}), "Missing operator tables")
            for table, read, insert, update, delete, column_update in rows:
                require((read, insert, update, delete, column_update) ==
                        (active and table in read_tables, False, False, False,
                         active and table in reports), "Unexpected operator table ACL: " + table)
            columns = conn.execute(text("""
                SELECT c.relname,a.attname,
                       pg_catalog.has_column_privilege(current_user,c.oid,a.attnum,'UPDATE'),
                       pg_catalog.has_column_privilege(current_user,c.oid,a.attnum,'UPDATE WITH GRANT OPTION')
                FROM pg_catalog.pg_attribute a
                JOIN pg_catalog.pg_class c ON c.oid=a.attrelid
                JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='public' AND c.relkind IN ('r','p')
                  AND a.attnum>0 AND NOT a.attisdropped
            """)).all()
            for table, name, allowed, grantable in columns:
                require(allowed == (active and table in reports and name == "expires_at")
                        and not grantable, "Unexpected operator column ACL: " + table + "." + name)

    def deny(db_engine, user, sql):
        with db_engine.connect() as conn:
            tx = conn.begin()
            try:
                identity(conn, user)
                try:
                    conn.execute(text(sql))
                except DBAPIError as error:
                    require(getattr(error.orig, "pgcode", None) == "42501",
                            "Unexpected operator probe SQLSTATE")
                else:
                    raise AssertionError("Operator boundary denial not reached")
            finally:
                tx.rollback()

    def expiries():
        with engine.begin() as conn:
            identity(conn, p.ROLE)
            return (
                report_utc(conn.execute(text("SELECT expires_at FROM public.event_reports WHERE event_id=:id"),
                                        {"id": legacy_event}).scalar_one()),
                report_utc(conn.execute(text("SELECT expires_at FROM public.event_step_reports WHERE instance_id=:id"),
                                        {"id": step_instance}).scalar_one()),
            )

    def credentials(db_engine, expected_role=None, invalid_password=False):
        # URL.create host is a socket directory in this CI fixture. Serialize
        # it as a query parameter for a lossless libpq URL round-trip.
        url = db_engine.url
        explicit_url = URL.create(url.drivername, username=url.username,
                                  password=url.password + ("invalid" if invalid_password else ""),
                                  database=url.database, query={"host": url.host, "port": str(url.port)})
        return {extend_event_report.OPERATOR_URL_ENV: explicit_url.render_as_string(hide_password=False),
                extend_event_report.OPERATOR_ROLE_ENV: expected_role or url.username}

    def invoke(event_id, expiry, step=False, rejected=False, config=None):
        argv = ["extend_event_report", event_id, expiry.isoformat()]
        if step:
            argv.extend(["--step-id", "00000000-0000-4000-8000-000000000001"])
        env = dict(os.environ)
        for name in (extend_event_report.OPERATOR_URL_ENV, extend_event_report.OPERATOR_ROLE_ENV,
                     "DATABASE_URL", "SECRET_KEY"):
            env.pop(name, None)
        env.update(credentials(operator) if config is None else config)
        with patch.dict(os.environ, env, clear=True), patch.object(sys, "argv", argv), \
                redirect_stdout(StringIO()) as output, redirect_stderr(StringIO()) as errors:
            try:
                extend_event_report.main()
            except SystemExit as error:
                require(rejected and error.code == 2, "Unexpected operator CLI rejection")
                require(output.getvalue() == "" and all(secret not in errors.getvalue() for secret in (
                    password, runtime.url.password, engine.url.password)),
                    "Operator rejection leaked credentials or wrote success output")
            else:
                require(not rejected and output.getvalue().strip() == expiry.isoformat(),
                        "Unexpected operator CLI result")

    try:
        verify_access(False)
        before = expiries()
        for table in reports:
            deny(runtime, "qb_local_runtime", f"UPDATE public.{table} SET expires_at=expires_at")
        deny(runtime, "qb_local_runtime", "SET ROLE qb_local_operator")
        with engine.begin() as conn:
            identity(conn, p.ROLE)
            for grant, _ in grant_pairs:
                conn.execute(text(grant))
        verify_access(True)
        deny(operator, role, "SET ROLE qb_local_migrator")
        deny(operator, role, "SET ROLE qb_local_runtime")
        deny(operator, role, "SELECT count(*) FROM public.users")
        deny(operator, role, "CREATE TABLE public.qb_operator_denied(id integer)")
        for table in reports:
            deny(operator, role, f"UPDATE public.{table} SET event_title=event_title")
            deny(operator, role, f"DELETE FROM public.{table}")
        deny(operator, role, "UPDATE public.event_step_sessions SET quiz_id=quiz_id")
        require(expiries() == before, "Denied operation changed report expiration")
        legacy_new = before[0] + timedelta(days=1)
        step_new = before[1] + timedelta(days=2)
        for rejected_config in ({}, credentials(operator, expected_role="qb_local_runtime"),
                                credentials(runtime), credentials(engine),
                                credentials(operator, invalid_password=True)):
            invoke(legacy_event, legacy_new, rejected=True, config=rejected_config)
        require(expiries() == before, "Rejected configuration changed report expiration")
        print("PASS A03-S08: missing, wrong-role, runtime, owner and invalid-credential configurations rejected without disclosure")
        invoke(legacy_event, legacy_new)
        require(expiries() == (legacy_new, before[1]), "Legacy operator extension mismatch")
        invoke(step_event, step_new, step=True)
        require(expiries() == (legacy_new, step_new), "Step operator extension mismatch")
        invoke(legacy_event, legacy_new, rejected=True)
        invoke(step_event, before[1], step=True, rejected=True)
        require(expiries() == (legacy_new, step_new), "Rejected expiry changed stored report")
        print("PASS A03-S07: separate operator login; runtime expiry and role assumption denied 42501")
        print("PASS A03-S07: actual legacy and step CLI extensions; invalid expiry rejected without mutation")
        print("PASS A03-S08: explicit operator URL works without runtime URL or application secret")
        print("PASS A03-S07: operator effective UPDATE restricted to two expiry columns; other writes and persistent DDL denied")
    finally:
        with engine.begin() as conn:
            identity(conn, p.ROLE)
            for _, revoke in reversed(grant_pairs):
                conn.execute(text(revoke))
        try:
            verify_access(False)
        finally:
            operator.dispose()
    print("PASS A03-S07: disposable operator grants removed")


def check_fixed_lock_application_paths(engine, runtime, identity):
    """A03-S06: repeat actual application pathways with the S05 column only.

    Install and remove the candidate DDL in the existing disposable CI
    fixture. No baseline, production ACL, or ORM model changes.
    """
    tables = ("quizzes", "published_quiz_sets", "event_game_sessions", "event_step_sessions")
    with engine.begin() as conn:
        identity(conn, p.ROLE)
        for table in tables:
            conn.execute(text(f"ALTER TABLE public.{table} ADD COLUMN qb_acl_lock_probe "
                              "boolean NOT NULL DEFAULT true CHECK (qb_acl_lock_probe = true)"))
    try:
        check_catalog_lock_permissions(engine, runtime, identity, fixed=True)
    finally:
        with engine.begin() as conn:
            identity(conn, p.ROLE)
            for table in reversed(tables):
                conn.execute(text(f"ALTER TABLE public.{table} DROP COLUMN qb_acl_lock_probe"))
    result = validate(load_contract(), inspect_schema(engine))
    require(result.passed and result.matched == 297, "S06 final schema mismatch")
    print("PASS A03-S06: temporary fixed columns removed; exact baseline 297/297")


def verify_fixed_lock_acl(conn, table, active):
    """Verify every effective column UPDATE and grant option, not just a sample."""
    require(table in ("quizzes", "published_quiz_sets", "event_game_sessions",
                      "event_step_sessions"), "Unexpected fixed ACL table")
    rows = conn.execute(text("""
        SELECT a.attname,
               pg_catalog.has_column_privilege(current_user,c.oid,a.attnum,'UPDATE'),
               pg_catalog.has_column_privilege(current_user,c.oid,a.attnum,'UPDATE WITH GRANT OPTION')
        FROM pg_catalog.pg_attribute a
        JOIN pg_catalog.pg_class c ON c.oid=a.attrelid
        WHERE c.oid=CAST(:relation AS regclass)
          AND a.attnum>0 AND NOT a.attisdropped
    """), {"relation": "public." + table}).all()
    require(len(rows) > 1 and sum(name == "qb_acl_lock_probe" for name, _, _ in rows) == 1,
            "Missing fixed-column ACL target")
    for name, allowed, grantable in rows:
        require(allowed == (active and name == "qb_acl_lock_probe") and not grantable,
                "Unexpected fixed application ACL: " + table + "." + name)


def check_catalog_lock_permissions(engine, runtime, identity, *, fixed=False):
    """A03-S03: actual room eligibility and content-copy locking paths.

    Probe columns are temporary and do not authorize production mutation.
    Both helpers run on the exact restricted fixture role, with rollback.
    """
    from sqlalchemy.orm import Session
    main_app = sys.modules.get("app.main")
    require(main_app is not None, "Application model import required")
    quiz_id = -2147483647
    set_id = -2147483647
    owner = "acl-catalog@example.invalid"
    tables = ("quizzes", "published_quiz_sets", "questions")
    quiz_column = "qb_acl_lock_probe" if fixed else "title"
    set_column = "qb_acl_lock_probe" if fixed else "description"
    label = "A03-S06" if fixed else "A03-S03"

    def check_access(conn, quiz_update=False, set_update=False, active=True):
        flags = conn.execute(text(f"""
            SELECT pg_catalog.has_table_privilege(current_user,'public.quizzes','SELECT'),
                   pg_catalog.has_table_privilege(current_user,'public.published_quiz_sets','SELECT'),
                   pg_catalog.has_table_privilege(current_user,'public.questions','SELECT'),
                   pg_catalog.has_table_privilege(current_user,'public.quizzes','UPDATE'),
                   pg_catalog.has_table_privilege(current_user,'public.published_quiz_sets','UPDATE'),
                   pg_catalog.has_any_column_privilege(current_user,'public.quizzes','UPDATE'),
                   pg_catalog.has_column_privilege(current_user,'public.quizzes','{quiz_column}','UPDATE'),
                   pg_catalog.has_column_privilege(current_user,'public.quizzes','owner_email','UPDATE'),
                   pg_catalog.has_any_column_privilege(current_user,'public.published_quiz_sets','UPDATE'),
                   pg_catalog.has_column_privilege(current_user,'public.published_quiz_sets','{set_column}','UPDATE'),
                   pg_catalog.has_column_privilege(current_user,'public.published_quiz_sets','is_published','UPDATE'),
                   pg_catalog.has_table_privilege(current_user,'public.quizzes','INSERT'),
                   pg_catalog.has_table_privilege(current_user,'public.questions','INSERT'),
                   pg_catalog.has_sequence_privilege(current_user,'public.quizzes_id_seq','USAGE'),
                   pg_catalog.has_sequence_privilege(current_user,'public.questions_id_seq','USAGE')
        """)).one()
        expected = (active, active, active, False, False, quiz_update, quiz_update,
                    False, set_update, set_update, False, active, active, active, active)
        require(tuple(flags) == expected, "Unexpected catalog probe ACL")
        if fixed:
            verify_fixed_lock_acl(conn, "quizzes", quiz_update)
            verify_fixed_lock_acl(conn, "published_quiz_sets", set_update)

    def room_lock(db):
        quiz = main_app.room_builder.lock_quiz(db, quiz_id, owner, require_questions=True)
        require(quiz.id == quiz_id and quiz.owner_email is None, "Unexpected locked quiz")

    def copy_set(db):
        result = main_app.copy_published_set(
            db, set_id, owner, main_app.Quiz, main_app.Question, main_app.PublishedQuizSet)
        require(result["id"] > 0 and result["question_count"] == 1,
                "Catalog copy result mismatch")
        copy = db.get(main_app.Quiz, result["id"])
        require(copy.owner_email == owner and len(copy.questions) == 1,
                "Catalog copy data mismatch")

    def probe(action, *, quiz_update=False, set_update=False, expect_denied=False):
        with Session(runtime, autoflush=False) as db:
            try:
                conn = db.connection()
                identity(conn, "qb_local_runtime")
                check_access(conn, quiz_update, set_update)
                try:
                    action(db)
                except DBAPIError as error:
                    require(expect_denied and getattr(error.orig, "pgcode", None) == "42501",
                            "Catalog probe unexpected SQLSTATE")
                else:
                    require(not expect_denied, "Catalog privilege denial not reached")
            finally:
                db.rollback()

    grants = (
        ("GRANT USAGE ON SCHEMA public TO qb_local_runtime",
         "REVOKE USAGE ON SCHEMA public FROM qb_local_runtime"),
        ("GRANT SELECT ON public.quizzes, public.published_quiz_sets, public.questions TO qb_local_runtime",
         "REVOKE SELECT ON public.quizzes, public.published_quiz_sets, public.questions FROM qb_local_runtime"),
        ("GRANT INSERT ON public.quizzes, public.questions TO qb_local_runtime",
         "REVOKE INSERT ON public.quizzes, public.questions FROM qb_local_runtime"),
        ("GRANT USAGE ON SEQUENCE public.quizzes_id_seq, public.questions_id_seq TO qb_local_runtime",
         "REVOKE USAGE ON SEQUENCE public.quizzes_id_seq, public.questions_id_seq FROM qb_local_runtime"),
    )
    with runtime.begin() as conn:
        identity(conn, "qb_local_runtime")
        check_access(conn, active=False)
    with engine.begin() as conn:
        identity(conn, p.ROLE)
        for table in tables:
            require(conn.execute(text("SELECT count(*) FROM public." + table)).scalar_one() == 0,
                    "Empty catalog fixture required")
        conn.execute(text("INSERT INTO public.quizzes(id,title) VALUES (-2147483647,'acl-catalog')"))
        conn.execute(text("""
            INSERT INTO public.published_quiz_sets(id,quiz_id,slug,description,topic,audience,difficulty,version,is_published)
            VALUES (-2147483647,-2147483647,'acl-catalog','synthetic','test','test','easy',1,true)
        """))
        conn.execute(text("""
            INSERT INTO public.questions(id,quiz_id,question,option1,option2,option3,option4,correct,time)
            VALUES (-2147483647,-2147483647,'Synthetic catalog question','A','B','C','D',0,15)
        """))
        for grant, _ in grants:
            conn.execute(text(grant))
    try:
        # Actual room_builder includes a published-set EXISTS subquery.
        # Prove both source records are visible before expecting lock denial.
        with runtime.begin() as conn:
            identity(conn, "qb_local_runtime")
            require(conn.execute(text("""
                SELECT count(*) FROM public.quizzes q
                JOIN public.published_quiz_sets p ON p.quiz_id=q.id
                JOIN public.questions s ON s.quiz_id=q.id
                WHERE q.id=-2147483647 AND p.is_published AND q.owner_email IS NULL
            """)).scalar_one() == 1, "Published fixture not visible")
        probe(room_lock, expect_denied=True)
        with engine.begin() as conn:
            identity(conn, p.ROLE)
            conn.execute(text(f"GRANT UPDATE({quiz_column}) ON public.quizzes TO qb_local_runtime"))
        probe(room_lock, quiz_update=True)
        if fixed:
            probe(lambda db: db.execute(text("UPDATE public.quizzes SET title=title WHERE id=-2147483647")),
                  quiz_update=True, expect_denied=True)
        # The catalog join locks PublishedQuizSet only (FOR UPDATE OF).
        # Having UPDATE on quizzes does not satisfy that lock requirement.
        probe(copy_set, quiz_update=True, expect_denied=True)
        with engine.begin() as conn:
            identity(conn, p.ROLE)
            conn.execute(text(f"REVOKE UPDATE({quiz_column}) ON public.quizzes FROM qb_local_runtime"))
            conn.execute(text(f"GRANT UPDATE({set_column}) ON public.published_quiz_sets TO qb_local_runtime"))
        probe(copy_set, set_update=True)
        probe(room_lock, set_update=True, expect_denied=True)
        probe(lambda db: db.execute(text("""
            UPDATE public.published_quiz_sets SET is_published=false WHERE id=-2147483647
        """)), set_update=True, expect_denied=True)
        # Old probe grants allow a business-column write; the fixed-only
        # candidate must deny that same statement. Rollback afterwards.
        def description_write(db):
            require(db.execute(text("""
                UPDATE public.published_quiz_sets SET description='changed'
                WHERE id=-2147483647 RETURNING description
            """)).scalar_one() == "changed", "Column write proof failed")
        probe(description_write, set_update=True, expect_denied=fixed)
        with engine.begin() as conn:
            identity(conn, p.ROLE)
            require(conn.execute(text("SELECT count(*) FROM public.quizzes")).scalar_one() == 1
                    and conn.execute(text("SELECT count(*) FROM public.questions")).scalar_one() == 1
                    and tuple(conn.execute(text("""
                        SELECT description,is_published FROM public.published_quiz_sets
                        WHERE id=-2147483647
                    """)).one()) == ("synthetic", True),
                    "Catalog copy or write rollback incomplete")
        print(f"PASS {label}: real RoomBuilder lock requires quizzes UPDATE only")
        print(f"PASS {label}: real catalog copy locks published set only; clone rolled back")
        if fixed:
            print("PASS A03-S06: published business writes denied 42501; description preserved")
        else:
            print("PASS A03-S03: published is_published write denied 42501; probe description write rolled back")
        if not fixed:
            # Old candidates must not coexist with the fixed-column proof.
            with engine.begin() as conn:
                identity(conn, p.ROLE)
                conn.execute(text(f"REVOKE UPDATE({set_column}) ON public.published_quiz_sets FROM qb_local_runtime"))
            for table in ("quizzes", "published_quiz_sets"):
                check_fixed_lock_column(engine, runtime, identity, table)
    finally:
        with engine.begin() as conn:
            identity(conn, p.ROLE)
            conn.execute(text(f"REVOKE UPDATE({quiz_column}) ON public.quizzes FROM qb_local_runtime"))
            conn.execute(text(f"REVOKE UPDATE({set_column}) ON public.published_quiz_sets FROM qb_local_runtime"))
            for _, revoke in reversed(grants):
                conn.execute(text(revoke))
            for table in ("questions", "published_quiz_sets", "quizzes"):
                require(conn.execute(text("DELETE FROM public." + table + " WHERE id=-2147483647")).rowcount == 1,
                        "Catalog fixture cleanup failed")
    with runtime.begin() as conn:
        identity(conn, "qb_local_runtime")
        check_access(conn, active=False)
    print(f"PASS {label}: temporary catalog privileges removed")
    check_event_session_lock_permissions(engine, runtime, identity, fixed=fixed)


def check_event_session_lock_permissions(engine, runtime, identity, *, fixed=False):
    """A03-S04: actual save_game completion, no table-wide link UPDATE.

    Isolated fixture only. created_at and quiz_id are probe columns, not
    a final grant decision; particularly a step quiz_id write is risky.
    """
    from contextlib import ExitStack
    main_app = sys.modules.get("app.main")
    require(main_app is not None, "Application model import required")
    tables = ("quizzes", "event_drafts", "event_game_sessions", "event_step_sessions",
              "event_reports", "event_step_reports", "game_rooms", "game_players")
    legacy_column = "qb_acl_lock_probe" if fixed else "created_at"
    step_column = "qb_acl_lock_probe" if fixed else "quiz_id"
    label = "A03-S06" if fixed else "A03-S04"
    legacy_event, step_event = "a" * 32, "b" * 32
    legacy_pin, step_pin = "910001", "910002"
    legacy_instance, step_instance = "1" * 32, "2" * 32
    grants = (
        ("GRANT USAGE ON SCHEMA public TO qb_local_runtime",
         "REVOKE USAGE ON SCHEMA public FROM qb_local_runtime"),
        ("GRANT SELECT ON " + ", ".join("public." + t for t in tables) + " TO qb_local_runtime",
         "REVOKE SELECT ON " + ", ".join("public." + t for t in tables) + " FROM qb_local_runtime"),
        ("GRANT INSERT ON public.event_reports, public.event_step_reports TO qb_local_runtime",
         "REVOKE INSERT ON public.event_reports, public.event_step_reports FROM qb_local_runtime"),
        ("GRANT UPDATE(phase,question_index,answer_stats,remaining_seconds,deadline_epoch) ON public.game_rooms TO qb_local_runtime",
         "REVOKE UPDATE(phase,question_index,answer_stats,remaining_seconds,deadline_epoch) ON public.game_rooms FROM qb_local_runtime"),
        ("GRANT UPDATE(score,answered_question_index) ON public.game_players TO qb_local_runtime",
         "REVOKE UPDATE(score,answered_question_index) ON public.game_players FROM qb_local_runtime"),
    )

    def check_access(conn, legacy=False, step=False, active=True):
        for table in tables:
            flags = conn.execute(text("""
                SELECT pg_catalog.has_table_privilege(current_user,:t,'SELECT'),
                       pg_catalog.has_table_privilege(current_user,:t,'INSERT'),
                       pg_catalog.has_table_privilege(current_user,:t,'UPDATE'),
                       pg_catalog.has_table_privilege(current_user,:t,'DELETE'),
                       pg_catalog.has_any_column_privilege(current_user,:t,'UPDATE')
            """), {"t": "public." + table}).one()
            column_update = (legacy if table == "event_game_sessions" else
                             step if table == "event_step_sessions" else
                             active and table in ("game_rooms", "game_players"))
            require(tuple(flags) == (active, active and table in ("event_reports", "event_step_reports"),
                                    False, False, column_update), "Unexpected event table privilege")
        flags = conn.execute(text(f"""
            SELECT pg_catalog.has_any_column_privilege(current_user,'public.event_game_sessions','UPDATE'),
                   pg_catalog.has_column_privilege(current_user,'public.event_game_sessions','{legacy_column}','UPDATE'),
                   pg_catalog.has_column_privilege(current_user,'public.event_game_sessions','quiz_id','UPDATE'),
                   pg_catalog.has_column_privilege(current_user,'public.event_game_sessions','instance_id','UPDATE'),
                   pg_catalog.has_column_privilege(current_user,'public.event_game_sessions','pin','UPDATE'),
                   pg_catalog.has_column_privilege(current_user,'public.event_game_sessions','event_id','UPDATE'),
                   pg_catalog.has_any_column_privilege(current_user,'public.event_step_sessions','UPDATE'),
                   pg_catalog.has_column_privilege(current_user,'public.event_step_sessions','{step_column}','UPDATE'),
                   pg_catalog.has_column_privilege(current_user,'public.event_step_sessions','instance_id','UPDATE'),
                   pg_catalog.has_column_privilege(current_user,'public.event_step_sessions','pin','UPDATE'),
                   pg_catalog.has_column_privilege(current_user,'public.event_step_sessions','event_id','UPDATE'),
                   pg_catalog.has_column_privilege(current_user,'public.event_step_sessions','step_id','UPDATE'),
                   pg_catalog.has_column_privilege(current_user,'public.event_game_sessions','{legacy_column}','UPDATE WITH GRANT OPTION'),
                   pg_catalog.has_column_privilege(current_user,'public.event_step_sessions','{step_column}','UPDATE WITH GRANT OPTION')
        """)).one()
        require(tuple(flags) == (legacy, legacy, False, False, False, False,
                                  step, step, False, False, False, False, False, False),
                "Unexpected link column privilege")
        if fixed:
            verify_fixed_lock_acl(conn, "event_game_sessions", legacy)
            verify_fixed_lock_acl(conn, "event_step_sessions", step)

    def check_state(legacy_done, step_done):
        with engine.begin() as conn:
            identity(conn, p.ROLE)
            for event, pin, instance, done, report, key, value in (
                (legacy_event, legacy_pin, legacy_instance, legacy_done, "event_reports", "event_id", legacy_event),
                (step_event, step_pin, step_instance, step_done, "event_step_reports", "instance_id", step_instance),
            ):
                row = conn.execute(text("""
                    SELECT phase,question_index,answer_stats FROM public.game_rooms WHERE pin=:pin
                """), {"pin": pin}).one()
                require(tuple(row) == (("completed", 1, [1, 0, 0, 0]) if done else ("lobby", 0, [0, 0, 0, 0])),
                        "Unexpected persisted room state")
                player = conn.execute(text("""
                    SELECT score,answered_question_index FROM public.game_players WHERE room_pin=:pin
                """), {"pin": pin}).one()
                require(tuple(player) == ((7, 1) if done else (0, None)), "Unexpected persisted player state")
                reports = conn.execute(text("SELECT event_title,quiz_title,ranking FROM public." + report
                                            + " WHERE " + key + "=:key"), {"key": value}).all()
                require(len(reports) == int(done), "Unexpected event report count")
                if done:
                    require(tuple(reports[0]) == ("acl-event", "acl-event-quiz", [{"name": "Synthetic", "score": 7}]),
                            "Unexpected persisted event report")
                link_table = "event_game_sessions" if pin == legacy_pin else "event_step_sessions"
                link = conn.execute(text("SELECT pin,instance_id,quiz_id FROM public." + link_table
                                         + " WHERE event_id=:id"), {"id": event}).one()
                require(tuple(link) == (pin, instance, -2147483647), "Event link modified")

    def complete(pin, instance, *, legacy=False, step=False, denied=False):
        with main_app.engine.begin() as conn:
            identity(conn, "qb_local_runtime")
            check_access(conn, legacy, step)
        # Actual completion function, actual DB session and commit.
        # Patch only synthetic in-memory state, never persistence or SQL.
        with ExitStack() as stack:
            for name, value in (
                ("game_phase", "completed"), ("room_instance_map", instance),
                ("scores", {"Synthetic": 7}), ("current_question_index", 1),
                ("answered_players", {"Synthetic"}), ("answer_stats_map", [1, 0, 0, 0]),
                ("remaining_seconds", None), ("question_deadline", None),
            ):
                stack.enter_context(patch.dict(getattr(main_app, name), {pin: value}))
            try:
                main_app.save_game(pin)
            except DBAPIError as error:
                require(denied and getattr(error.orig, "pgcode", None) == "42501",
                        "Event completion unexpected SQLSTATE")
            else:
                require(not denied, "Event completion privilege denial not reached")

    with runtime.begin() as conn:
        identity(conn, "qb_local_runtime")
        check_access(conn, active=False)
    with engine.begin() as conn:
        identity(conn, p.ROLE)
        for table in (*tables, "users", "game_room_identities"):
            require(conn.execute(text("SELECT count(*) FROM public." + table)).scalar_one() == 0,
                    "Empty event fixture required")
        conn.execute(text("INSERT INTO public.users(id,email,password_hash) VALUES (-2147483647,'acl-event@example.invalid','synthetic')"))
        conn.execute(text("INSERT INTO public.quizzes(id,title,owner_email) VALUES (-2147483647,'acl-event-quiz','acl-event@example.invalid')"))
        for event, pin, instance in ((legacy_event, legacy_pin, legacy_instance), (step_event, step_pin, step_instance)):
            args = {"id": event, "pin": pin, "instance": instance}
            conn.execute(text("""
                INSERT INTO public.event_drafts(id,owner_id,title,revision,created_at,updated_at)
                VALUES (:id,-2147483647,'acl-event',1,now(),now())
            """), args)
            conn.execute(text("""
                INSERT INTO public.game_rooms(pin,quiz_id,host_email,phase,question_index,answer_stats)
                VALUES (:pin,-2147483647,'acl-event@example.invalid','lobby',0,'[0,0,0,0]')
            """), args)
            conn.execute(text("INSERT INTO public.game_room_identities(pin,instance_id) VALUES (:pin,:instance)"), args)
            conn.execute(text("""
                INSERT INTO public.game_players(room_pin,name,token_hash,score)
                VALUES (:pin,'Synthetic',repeat('a',64),0)
            """), args)
        conn.execute(text("""
            INSERT INTO public.event_game_sessions(event_id,pin,instance_id,quiz_id,created_at)
            VALUES (:id,:pin,:instance,-2147483647,now())
        """), {"id": legacy_event, "pin": legacy_pin, "instance": legacy_instance})
        conn.execute(text("""
            INSERT INTO public.event_step_sessions(event_id,step_id,pin,instance_id,quiz_id)
            VALUES (:id,'00000000-0000-4000-8000-000000000001',:pin,:instance,-2147483647)
        """), {"id": step_event, "pin": step_pin, "instance": step_instance})
        for grant, _ in grants:
            conn.execute(text(grant))

    try:
        check_state(False, False)
        complete(legacy_pin, legacy_instance, denied=True)
        check_state(False, False)
        with engine.begin() as conn:
            identity(conn, p.ROLE)
            conn.execute(text(f"GRANT UPDATE({legacy_column}) ON public.event_game_sessions TO qb_local_runtime"))
        complete(legacy_pin, legacy_instance, legacy=True)
        check_state(True, False)
        complete(legacy_pin, legacy_instance, legacy=True)
        check_state(True, False)
        # The legacy link is checked before step lookup, even if absent.
        # With legacy UPDATE alone, step lookup must reject.
        complete(step_pin, step_instance, legacy=True, denied=True)
        check_state(True, False)
        with engine.begin() as conn:
            identity(conn, p.ROLE)
            conn.execute(text(f"GRANT UPDATE({step_column}) ON public.event_step_sessions TO qb_local_runtime"))
        complete(step_pin, step_instance, legacy=True, step=True)
        check_state(True, True)
        complete(step_pin, step_instance, legacy=True, step=True)
        check_state(True, True)
        with engine.begin() as conn:
            identity(conn, p.ROLE)
            conn.execute(text(f"REVOKE UPDATE({legacy_column}) ON public.event_game_sessions FROM qb_local_runtime"))
        complete(step_pin, step_instance, step=True, denied=True)
        check_state(True, True)
        print(f"PASS {label}: legacy completion and idempotent report with narrow link UPDATE")
        print(f"PASS {label}: step completion requires both link lock privileges; absent legacy row still checked")
        print(f"PASS {label}: denied completions leave reports, room, players and links unchanged")
        if fixed:
            check_operator_report_permissions(engine, runtime, identity, legacy_event, step_instance, step_event)
            check_state(True, True)
        if not fixed:
            with engine.begin() as conn:
                identity(conn, p.ROLE)
                conn.execute(text(f"REVOKE UPDATE({step_column}) ON public.event_step_sessions FROM qb_local_runtime"))
            for table in ("event_game_sessions", "event_step_sessions"):
                check_fixed_lock_column(engine, runtime, identity, table)
            check_state(True, True)
    finally:
        main_app.engine.dispose()
        with engine.begin() as conn:
            identity(conn, p.ROLE)
            conn.execute(text(f"REVOKE UPDATE({legacy_column}) ON public.event_game_sessions FROM qb_local_runtime"))
            conn.execute(text(f"REVOKE UPDATE({step_column}) ON public.event_step_sessions FROM qb_local_runtime"))
            for _, revoke in reversed(grants):
                conn.execute(text(revoke))
            for table, key, values in (
                ("event_step_reports", "instance_id", [step_instance]),
                ("event_reports", "event_id", [legacy_event]),
                ("event_step_sessions", "event_id", [step_event]),
                ("event_game_sessions", "event_id", [legacy_event]),
                ("game_players", "room_pin", [legacy_pin, step_pin]),
                ("game_room_identities", "pin", [legacy_pin, step_pin]),
                ("game_rooms", "pin", [legacy_pin, step_pin]),
                ("event_drafts", "id", [legacy_event, step_event]),
                ("quizzes", "id", [-2147483647]),
                ("users", "id", [-2147483647]),
            ):
                for value in values:
                    conn.execute(text("DELETE FROM public." + table + " WHERE " + key + "=:key"), {"key": value})
                require(conn.execute(text("SELECT count(*) FROM public." + table)).scalar_one() == 0,
                        "Synthetic event cleanup incomplete")
    with runtime.begin() as conn:
        identity(conn, "qb_local_runtime")
        check_access(conn, active=False)
    print(f"PASS {label}: temporary event privileges removed")


def run():
    require(os.getenv("GITHUB_ACTIONS") == "true" and
            os.getenv("RUNNER_ENVIRONMENT") == "github-hosted", "Hosted CI required")
    env = dict(os.environ)
    url, marker = p.configuration([p.CONFIRM], env)
    engine = create_engine(url, poolclass=NullPool, hide_parameters=True)
    runtime_password = env["QB_LOCAL_TEST_RUNTIME_PASSWORD"]
    runtime = create_engine(url.set(username="qb_local_runtime", password=runtime_password),
                            poolclass=NullPool, hide_parameters=True)
    def empty():
        with engine.connect() as conn:
            return conn.execute(text("""
                SELECT count(*) FROM pg_catalog.pg_class c
                JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='public'
            """)).scalar_one() == 0
    def comment():
        with engine.connect() as conn:
            return conn.execute(text("""
                SELECT pg_catalog.shobj_description(oid, 'pg_database')
                FROM pg_catalog.pg_database WHERE datname=current_database()
            """)).scalar_one()

    pending = p.PENDING_PREFIX + marker
    try:
        require(empty() and comment() == pending, "Fresh marked cluster required")
        for label, altered in (
            ("LP-03", dict(env, QB_LOCAL_MARKER="0"*64)),
            ("LP-04", dict(env, QB_LOCAL_MIGRATOR_PASSWORD=runtime_password)),
        ):
            try:
                p.initialize([p.CONFIRM], altered)
            except (p.LocalProvisionError, DBAPIError):
                require(empty(), "Rejected target was modified")
                print("PASS " + label + ": invalid target rejected")
            else:
                raise AssertionError("Invalid target accepted")
        # Standalone types are nonempty even when there are no relations.
        with engine.begin() as conn:
            conn.execute(text("CREATE TYPE public.qb_empty_probe AS ENUM ('synthetic')"))
        require(empty(), "Standalone type fixture unexpectedly has relations")
        try:
            p.initialize([p.CONFIRM], env)
        except p.LocalProvisionError as error:
            require(str(error) == "Local database is not empty" and comment() == pending,
                    "Nonrelation object rejection changed the target")
        else:
            raise AssertionError("Standalone object accepted")
        with engine.begin() as conn:
            require(conn.execute(text("SELECT to_regtype('public.qb_empty_probe') IS NOT NULL")).scalar_one(),
                    "Existing type was not preserved")
            conn.execute(text("DROP TYPE public.qb_empty_probe"))
        print("PASS: nonrelation object rejected before baseline")
        # An actual server error after ten successful DDLs, without modifying
        # the immutable revision or adding a fault hook to the provisioner.
        original = p.create_engine
        ddl = set(p.load_revision()["DDL"])
        completed = []
        def instrumented(*args, **kwargs):
            e = original(*args, **kwargs)
            @event.listens_for(e, "after_cursor_execute")
            def fail(connection, cursor, statement, parameters, context, executemany):
                if statement in ddl:
                    completed.append(statement)
                    if len(completed) == 10:
                        cursor.execute("SELECT 1 / 0")
            return e
        with patch.object(p, "create_engine", instrumented):
            try:
                p.initialize([p.CONFIRM], env)
            except DBAPIError as error:
                require(getattr(error.orig, "pgcode", None) == "22012", "Wrong injected error")
            else:
                raise AssertionError("Injected fault not reached")
        require(len(completed) == 10 and empty() and comment() == pending, "DDL rollback incomplete")
        print("PASS LP-08: ten DDLs rolled back")
        # Inject after the marker COMMENT succeeds but before transaction
        # commit; both the already validated DDL and marker must roll back.
        marker_written = []
        def after_marker(*args, **kwargs):
            e = original(*args, **kwargs)
            @event.listens_for(e, "after_cursor_execute")
            def fail(connection, cursor, statement, parameters, context, executemany):
                if statement == p._CONSUME_SQL:
                    marker_written.append(True)
                    cursor.execute("SELECT 1 / 0")
            return e
        with patch.object(p, "create_engine", after_marker):
            try:
                p.initialize([p.CONFIRM], env)
            except DBAPIError as error:
                require(getattr(error.orig, "pgcode", None) == "22012", "Wrong marker fault")
            else:
                raise AssertionError("Marker fault not reached")
        require(marker_written == [True] and empty() and comment() == pending,
                "Marker/DDL rollback incomplete")
        print("PASS: marker and DDL roll back together")
        # BOOT-06: use the real transaction advisory lock. A separate
        # fixture connection holds it so both installers must pass their
        # pre-lock checks and queue before either can execute DDL.
        lock_sql = text("SELECT pg_catalog.pg_advisory_xact_lock(62060503)")
        waiting_sql = text("""
            SELECT count(*) FROM pg_catalog.pg_locks
            WHERE locktype='advisory' AND database=(
                SELECT oid FROM pg_catalog.pg_database
                WHERE datname=current_database())
              AND classid=0 AND objid=62060503 AND objsubid=1
              AND mode='ExclusiveLock' AND NOT granted
        """)
        with engine.begin() as gate:
            gate.execute(lock_sql)
            try:
                p.initialize([p.CONFIRM], env)
            except DBAPIError as error:
                require(getattr(error.orig, "pgcode", None) == "55P03",
                        "Wrong lock timeout SQLSTATE")
            else:
                raise AssertionError("Contended installation did not time out")
            require(empty() and comment() == pending,
                    "Lock timeout modified target")
        print("PASS BOOT-06: real lock timeout 55P03; target unchanged")

        def competing_install():
            try:
                p.initialize([p.CONFIRM], env)
            except p.LocalProvisionError as error:
                require(str(error) == "Local database already initialized",
                        "Competing installer rejected for wrong reason")
                return "rejected"
            return "installed"

        with ThreadPoolExecutor(max_workers=2) as pool:
            with engine.begin() as gate:
                gate.execute(lock_sql)
                attempts = [pool.submit(competing_install) for _ in range(2)]
                deadline = monotonic() + 3.5
                with engine.connect() as observer:
                    while observer.execute(waiting_sql).scalar_one() != 2:
                        require(not any(f.done() for f in attempts),
                                "Installer finished before real contention")
                        require(monotonic() < deadline,
                                "Two queued installers not observed")
                        sleep(0.025)
                require(empty() and comment() == pending,
                        "Queued installers modified target before lock")
            # Gate transaction releases the lock before waiting for workers.
            outcomes = sorted(f.result(timeout=45) for f in attempts)
        require(outcomes == ["installed", "rejected"],
                "Expected exactly one committed installer and one replay denial")
        print("PASS BOOT-06: two queued installers; one commit, one rejection")
        require(comment() == p.INSTALLED_MARKER, "Marker was not consumed")
        result = validate(load_contract(), inspect_schema(engine))
        require(result.passed and result.matched == 297, "Schema mismatch")
        print("PASS LP-07/10: fresh installation 297/297")
        try:
            p.initialize([p.CONFIRM], env)
        except p.LocalProvisionError as error:
            require(str(error) == "Local database already initialized" and comment() == p.INSTALLED_MARKER,
                    "Wrong repeat rejection")
        else:
            raise AssertionError("Repeat provisioning accepted")
        print("PASS LP-06/09: consumed marker rejects replay")
        check_column_and_sequence_privileges(engine, runtime)
        with engine.begin() as conn:
            conn.execute(text("REVOKE CREATE, TEMPORARY ON DATABASE quizblast_local FROM PUBLIC"))
            conn.execute(text("REVOKE CREATE ON SCHEMA public FROM PUBLIC"))
            conn.execute(text("GRANT USAGE ON SCHEMA public TO qb_local_runtime"))
            conn.execute(text("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO qb_local_runtime"))
            conn.execute(text("GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO qb_local_runtime"))
        verify_runtime_schema(runtime)
        with runtime.begin() as conn:
            require(conn.execute(text("SELECT current_user")).scalar_one() == "qb_local_runtime", "Wrong runtime identity")
            conn.execute(text("INSERT INTO public.users(email,password_hash) VALUES ('local-ci@example.invalid','synthetic')"))
            require(conn.execute(text("SELECT count(*) FROM public.users")).scalar_one() == 1, "Runtime DML failed")
        with runtime.connect() as conn:
            tx = conn.begin()
            try:
                conn.execute(text("CREATE TABLE public.qb_denied(id integer)"))
            except DBAPIError as error:
                require(error.orig.pgcode == "42501", "Wrong denial")
            else:
                raise AssertionError("Runtime DDL allowed")
            finally:
                tx.rollback()
        print("PASS LP-11: restricted runtime guard, DML and DDL denial")
        result = validate(load_contract(), inspect_schema(engine))
        require(result.passed and result.matched == 297, "Final schema mismatch")
        print("PASS: final local installation schema 297/297")
    finally:
        runtime.dispose()
        engine.dispose()


if __name__ == "__main__":
    try:
        run()
    except Exception as error:
        print("LOCAL_INSTALL_FAILURE:" + type(error).__name__)
        sys.exit(1)
