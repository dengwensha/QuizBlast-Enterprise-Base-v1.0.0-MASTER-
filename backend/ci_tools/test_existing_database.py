"""Synthetic existing-record compatibility on a marked disposable CI database."""
import os
import subprocess
import sys

from passlib.context import CryptContext
from sqlalchemy import text

from ci_tools.provision_database import configuration, provision, ProvisionError
from ci_tools.restricted_runtime import engine_for, ROLE
from ci_tools.test_physical_runtime_guard import verify_identity, check_contract, require

EMAIL = "qb-existing-fixture@example.invalid"
PASSWORD = "synthetic-existing-password"
PIN = "987654"
EVENT = "e" * 32
POLL = "f" * 32
INSTANCE = "a" * 32

CHILD = """
import asyncio
from starlette.requests import Request
from sqlalchemy import text

stage = 'IMPORT'
try:
    from app import main as m
    stage = 'IDENTITY'
    with m.engine.connect() as c:
        assert c.execute(text('SELECT current_user')).scalar_one() == 'qb_ci_runtime'

    async def verify():
        global stage
        stage = 'LIFESPAN_START'
        async with m.app.router.lifespan_context(m.app):
            stage = 'LOGIN'
            request = Request({'type': 'http', 'client': ('127.0.0.1', 12345), 'headers': []})
            result = m.login_user(m.UserLogin(email='qb-existing-fixture@example.invalid', password='synthetic-existing-password'), request)
            authorization = 'Bearer ' + result['access_token']
            stage = 'QUIZ_ACCESS'
            quizzes = m.get_quizzes(authorization)
            assert len(quizzes) == 1 and quizzes[0]['id'] == -101
            stage = 'QUESTION_ACCESS'
            questions = m.get_questions(-101, authorization)
            assert len(questions) == 1 and questions[0]['question'] == 'Existing question'
            stage = 'RECOVERY'
            assert m.room_instance_map['987654'] == 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
            assert m.scores['987654']['Existing player'] == 123
            assert m.remaining_seconds['987654'] == 11
            assert m.question_deadline['987654'] is None
            stage = 'REGISTER'
            result = m.register_user(m.UserRegister(email='qb-new-fixture@example.invalid', password='synthetic-new-password'), request)
            assert result['status'] == 'registered' and result['user_id'] > 0
            stage = 'LIFESPAN_STOP'
    asyncio.run(verify())
    print('PASS: restricted application lifespan, login, quiz access, recovery and new registration')
except Exception:
    print('EDB_CHILD_STAGE:' + stage)
    raise SystemExit(1) from None
"""


def snapshot(conn):
    # Canonical JSONB text includes every stored column; no values are logged.
    tables = ("users", "quizzes", "questions", "game_rooms", "game_players",
              "game_room_identities", "poll_definitions", "event_drafts")
    return {table: conn.execute(text(
        f"SELECT to_jsonb(t)::text FROM public.{table} t ORDER BY to_jsonb(t)::text"
    )).scalars().all() for table in tables}


def run():
    global STAGE
    STAGE = "CONFIGURATION"
    url, marker = configuration()
    admin = engine_for(url)
    runtime = url.set(username=ROLE, password=os.environ["QB_CI_RUNTIME_PASSWORD"])
    try:
        STAGE = "BASELINE_CHECK"
        check_contract(admin)
        STAGE = "FIXTURE_INSERT"
        with admin.begin() as conn:
            verify_identity(conn, marker)
            for table in ("users", "quizzes", "questions", "game_rooms", "game_players",
                          "game_room_identities", "poll_definitions", "event_drafts"):
                require(conn.execute(text(f"SELECT count(*) FROM public.{table}")).scalar_one() == 0,
                        "Existing-record fixture requires empty CI tables")
            password_hash = CryptContext(schemes=["bcrypt"]).hash(PASSWORD)
            conn.execute(text("INSERT INTO users (id,email,password_hash) VALUES (-101,:email,:hash)"),
                         {"email": EMAIL, "hash": password_hash})
            conn.execute(text("INSERT INTO quizzes (id,title,owner_email) VALUES (-101,'Existing quiz',:email)"), {"email": EMAIL})
            conn.execute(text("""INSERT INTO questions (id,quiz_id,question,option1,option2,option3,option4,correct,time,explanation)
                VALUES (-101,-101,'Existing question','A','B','C','D',0,15,'Existing explanation')"""))
            conn.execute(text("""INSERT INTO game_rooms (pin,quiz_id,host_email,phase,question_index,remaining_seconds,deadline_epoch,answer_stats)
                VALUES (:pin,-101,:email,'question',0,11,1234567890,'[1,0,0,0]')"""), {"pin": PIN, "email": EMAIL})
            conn.execute(text("INSERT INTO game_room_identities (pin,instance_id) VALUES (:pin,:instance)"), {"pin": PIN, "instance": INSTANCE})
            conn.execute(text("""INSERT INTO game_players (room_pin,name,token_hash,score,answered_question_index)
                VALUES (:pin,'Existing player',:hash,123,0)"""), {"pin": PIN, "hash": "b" * 64})
            conn.execute(text("""INSERT INTO poll_definitions (id,owner_id,question,options,revision,created_at)
                VALUES (:id,-101,'Existing poll','["A","B"]',1,now())"""), {"id": POLL})
            conn.execute(text("""INSERT INTO event_drafts (id,owner_id,title,revision,created_at,updated_at)
                VALUES (:id,-101,'Existing event',1,now(),now())"""), {"id": EVENT})
            before = snapshot(conn)
        try:
            STAGE = "APP_CHILD"
            env = dict(os.environ)
            env["DATABASE_URL"] = runtime.render_as_string(hide_password=False)
            env["QB_PUBLISH_INITIAL_CONTENT"] = ""
            for key in ("QB_CI_RUNTIME_PASSWORD", "QB_CI_PROVISION_MARKER", "QB_DB_PASSWORD"):
                env.pop(key, None)
            child = subprocess.run([sys.executable, "-c", CHILD], env=env,
                                   capture_output=True, text=True, timeout=45)
            if child.returncode != 0:
                for line in child.stdout.splitlines():
                    if line in {"EDB_CHILD_STAGE:" + item for item in ("IMPORT", "IDENTITY", "LIFESPAN_START", "LOGIN", "QUIZ_ACCESS", "QUESTION_ACCESS", "RECOVERY", "REGISTER", "LIFESPAN_STOP")}:
                        print(line)
            require(child.returncode == 0 and "PASS: restricted application lifespan" in child.stdout,
                    "Existing application compatibility failed")
            STAGE = "SNAPSHOT_COMPARE"
            with admin.begin() as conn:
                verify_identity(conn, marker)
                new_id = conn.execute(text("SELECT id FROM users WHERE email='qb-new-fixture@example.invalid'")).scalar_one()
                require(new_id > 0, "New user ID collision")
                conn.execute(text("DELETE FROM users WHERE id=:id"), {"id": new_id})
                # Only the designed recovery clock transition may differ.
                require(conn.execute(text("SELECT deadline_epoch IS NULL FROM game_rooms WHERE pin=:pin"), {"pin": PIN}).scalar_one(),
                        "Recovery did not freeze deadline")
                import json
                previous_room = json.loads(before["game_rooms"][0])
                previous_room["deadline_epoch"] = None
                after = snapshot(conn)
                require(json.loads(after["game_rooms"][0]) == previous_room, "Unexpected room change")
                for table in before:
                    if table != "game_rooms":
                        require(before[table] == after[table], "Existing record changed: " + table)
            STAGE = "REPEAT_PROVISION"
            try:
                provision()
            except ProvisionError as error:
                require(str(error) == "Disposable public schema is not empty", "Unexpected provisioning rejection")
            else:
                raise AssertionError("Existing schema accepted for provisioning")
            check_contract(admin)
            print("PASS EDB-01..14: existing records preserved, recovery clock frozen, new ID unique, repeat provisioning rejected, schema 297/297")
        finally:
            with admin.begin() as conn:
                verify_identity(conn, marker)
                for sql in (
                    "DELETE FROM game_players WHERE room_pin='987654'",
                    "DELETE FROM game_room_identities WHERE pin='987654'",
                    "DELETE FROM game_rooms WHERE pin='987654'",
                    "DELETE FROM questions WHERE id=-101",
                    "DELETE FROM quizzes WHERE id=-101",
                    "DELETE FROM poll_definitions WHERE id='ffffffffffffffffffffffffffffffff'",
                    "DELETE FROM event_drafts WHERE id='eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee'",
                    "DELETE FROM users WHERE id=-101 OR email='qb-new-fixture@example.invalid'",
                ):
                    conn.execute(text(sql))
        check_contract(admin)
        print("PASS: synthetic fixture cleanup; schema 297/297")
    finally:
        admin.dispose()


if __name__ == "__main__":
    try:
        run()
    except Exception as error:
        # Emit only fixed stage and exception class; never SQL, credentials or rows.
        print("EDB_FAILURE_STAGE:" + STAGE + ":" + type(error).__name__)
        raise SystemExit("Existing database compatibility verification failed") from None
