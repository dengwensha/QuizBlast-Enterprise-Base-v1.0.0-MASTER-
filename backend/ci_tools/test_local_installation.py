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


def check_catalog_lock_permissions(engine, runtime, identity):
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

    def check_access(conn, quiz_update=False, set_update=False, active=True):
        flags = conn.execute(text("""
            SELECT pg_catalog.has_table_privilege(current_user,'public.quizzes','SELECT'),
                   pg_catalog.has_table_privilege(current_user,'public.published_quiz_sets','SELECT'),
                   pg_catalog.has_table_privilege(current_user,'public.questions','SELECT'),
                   pg_catalog.has_table_privilege(current_user,'public.quizzes','UPDATE'),
                   pg_catalog.has_table_privilege(current_user,'public.published_quiz_sets','UPDATE'),
                   pg_catalog.has_any_column_privilege(current_user,'public.quizzes','UPDATE'),
                   pg_catalog.has_column_privilege(current_user,'public.quizzes','title','UPDATE'),
                   pg_catalog.has_column_privilege(current_user,'public.quizzes','owner_email','UPDATE'),
                   pg_catalog.has_any_column_privilege(current_user,'public.published_quiz_sets','UPDATE'),
                   pg_catalog.has_column_privilege(current_user,'public.published_quiz_sets','description','UPDATE'),
                   pg_catalog.has_column_privilege(current_user,'public.published_quiz_sets','is_published','UPDATE'),
                   pg_catalog.has_table_privilege(current_user,'public.quizzes','INSERT'),
                   pg_catalog.has_table_privilege(current_user,'public.questions','INSERT'),
                   pg_catalog.has_sequence_privilege(current_user,'public.quizzes_id_seq','USAGE'),
                   pg_catalog.has_sequence_privilege(current_user,'public.questions_id_seq','USAGE')
        """)).one()
        expected = (active, active, active, False, False, quiz_update, quiz_update,
                    False, set_update, set_update, False, active, active, active, active)
        require(tuple(flags) == expected, "Unexpected catalog probe ACL")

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
            conn.execute(text("GRANT UPDATE(title) ON public.quizzes TO qb_local_runtime"))
        probe(room_lock, quiz_update=True)
        # The catalog join locks PublishedQuizSet only (FOR UPDATE OF).
        # Having UPDATE on quizzes does not satisfy that lock requirement.
        probe(copy_set, quiz_update=True, expect_denied=True)
        with engine.begin() as conn:
            identity(conn, p.ROLE)
            conn.execute(text("REVOKE UPDATE(title) ON public.quizzes FROM qb_local_runtime"))
            conn.execute(text("GRANT UPDATE(description) ON public.published_quiz_sets TO qb_local_runtime"))
        probe(copy_set, set_update=True)
        probe(room_lock, set_update=True, expect_denied=True)
        probe(lambda db: db.execute(text("""
            UPDATE public.published_quiz_sets SET is_published=false WHERE id=-2147483647
        """)), set_update=True, expect_denied=True)
        # Explicitly test that the probe column can actually be changed; a
        # column grant is not a read-only lock permission. Rollback afterwards.
        def description_write(db):
            require(db.execute(text("""
                UPDATE public.published_quiz_sets SET description='changed'
                WHERE id=-2147483647 RETURNING description
            """)).scalar_one() == "changed", "Column write proof failed")
        probe(description_write, set_update=True)
        with engine.begin() as conn:
            identity(conn, p.ROLE)
            require(conn.execute(text("SELECT count(*) FROM public.quizzes")).scalar_one() == 1
                    and conn.execute(text("SELECT count(*) FROM public.questions")).scalar_one() == 1
                    and tuple(conn.execute(text("""
                        SELECT description,is_published FROM public.published_quiz_sets
                        WHERE id=-2147483647
                    """)).one()) == ("synthetic", True),
                    "Catalog copy or write rollback incomplete")
        print("PASS A03-S03: real RoomBuilder lock requires quizzes UPDATE only")
        print("PASS A03-S03: real catalog copy locks published set only; clone rolled back")
        print("PASS A03-S03: published is_published write denied 42501; probe description write rolled back")
    finally:
        with engine.begin() as conn:
            identity(conn, p.ROLE)
            conn.execute(text("REVOKE UPDATE(title) ON public.quizzes FROM qb_local_runtime"))
            conn.execute(text("REVOKE UPDATE(description) ON public.published_quiz_sets FROM qb_local_runtime"))
            for _, revoke in reversed(grants):
                conn.execute(text(revoke))
            for table in ("questions", "published_quiz_sets", "quizzes"):
                require(conn.execute(text("DELETE FROM public." + table + " WHERE id=-2147483647")).rowcount == 1,
                        "Catalog fixture cleanup failed")
    with runtime.begin() as conn:
        identity(conn, "qb_local_runtime")
        check_access(conn, active=False)
    print("PASS A03-S03: temporary catalog privileges removed")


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
