"""Synthetic backup/restore verification on a networkless disposable PG16 cluster.

The shell harness owns the cluster and archive. This module never receives
production data, never opens TCP connections and never changes schema.
"""
import hashlib
import json
import os
import re
import sys

from passlib.context import CryptContext
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from app.services.runtime_schema_guard import verify_runtime_schema
from migrations.validation.postgres_inspector import inspect_schema
from migrations.validation.quizblast_profile import load_contract, validate

TABLES = ("users", "quizzes", "questions", "poll_definitions", "event_drafts",
          "game_rooms", "game_players", "game_room_identities")
EMAIL = "restore-fixture@example.invalid"
PASSWORD = "synthetic-restore-password"
PIN = "654321"


def require(condition, reason):
    if not condition:
        raise AssertionError(reason)


def connect(database, role, password):
    require(database in ("quizblast_local", "qb_restore_target"), "Unknown database")
    require(role in ("qb_local_migrator", "qb_local_runtime"), "Unknown role")
    require(re.fullmatch(r"[0-9a-f]{64}", password) is not None, "Invalid credential")
    return create_engine(URL.create("postgresql+psycopg2", username=role,
                         password=password, host="/var/run/postgresql",
                         port=5432, database=database),
                         poolclass=NullPool, hide_parameters=True,
                         connect_args={"connect_timeout": 5})


def identity(conn, database, role, marker):
    row = conn.execute(text("""
        SELECT current_database(), current_user, session_user,
               current_setting('server_version_num')::integer,
               inet_server_addr() IS NULL,
               shobj_description(d.oid,'pg_database')
        FROM pg_database d WHERE d.datname=current_database()
    """)).one()
    require(tuple(row[:3]) == (database, role, role) and row[3] // 10000 == 16
            and row[4] and row[5] == "qb-restore-test:" + marker,
            "Disposable restore identity mismatch")


def snapshot(conn):
    # Canonical representation of all rows in the selected fixture tables.
    # The only emitted value is a SHA256 digest, never row content.
    data = {}
    for table in TABLES:
        data[table] = conn.execute(text(
            f"SELECT to_jsonb(t)::text FROM public.{table} t ORDER BY to_jsonb(t)::text"
        )).scalars().all()
        require(len(data[table]) == 1, "Unexpected fixture row count")
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def schema(engine):
    result = validate(load_contract(), inspect_schema(engine))
    require(result.passed and result.matched == 297, "Schema mismatch")


def main(mode):
    require(os.getenv("GITHUB_ACTIONS") == "true" and
            os.getenv("RUNNER_ENVIRONMENT") == "github-hosted", "Hosted CI required")
    require(not {"DATABASE_URL", "MIGRATION_DB_URL", "SCHEMA_VALIDATION_DB_URL"}.intersection(os.environ)
            and not any(k.startswith("PG") for k in os.environ), "Unexpected database environment")
    marker = os.environ["QB_LOCAL_MARKER"]
    require(re.fullmatch(r"[0-9a-f]{64}", marker) is not None, "Invalid marker")
    database = "quizblast_local" if mode == "seed" else "qb_restore_target"
    engine = connect(database, "qb_local_migrator", os.environ["QB_LOCAL_MIGRATOR_PASSWORD"])
    try:
        with engine.begin() as conn:
            identity(conn, database, "qb_local_migrator", marker)
        schema(engine)
        with engine.begin() as conn:
            identity(conn, database, "qb_local_migrator", marker)
            if mode == "seed":
                for table in TABLES:
                    require(conn.execute(text(f"SELECT count(*) FROM public.{table}")).scalar_one() == 0,
                            "Source fixture requires empty tables")
                password_hash = CryptContext(schemes=["bcrypt"]).hash(PASSWORD)
                uid = conn.execute(text("INSERT INTO users(email,password_hash) VALUES (:e,:h) RETURNING id"),
                                   {"e": EMAIL, "h": password_hash}).scalar_one()
                qid = conn.execute(text("INSERT INTO quizzes(title,owner_email) VALUES ('Restore quiz',:e) RETURNING id"),
                                   {"e": EMAIL}).scalar_one()
                conn.execute(text("""INSERT INTO questions(quiz_id,question,option1,option2,option3,option4,correct,time)
                    VALUES (:q,'Restore question','A','B','C','D',0,15)"""), {"q": qid})
                conn.execute(text("""INSERT INTO poll_definitions(id,owner_id,question,options,revision,created_at)
                    VALUES (:id,:u,'Restore poll','["A","B"]',1,now())"""), {"id":"a"*32,"u":uid})
                conn.execute(text("""INSERT INTO event_drafts(id,owner_id,title,revision,created_at,updated_at)
                    VALUES (:id,:u,'Restore event',1,now(),now())"""), {"id":"b"*32,"u":uid})
                conn.execute(text("""INSERT INTO game_rooms(pin,quiz_id,host_email,phase,question_index,remaining_seconds,deadline_epoch,answer_stats)
                    VALUES (:p,:q,:e,'question',0,11,1234567890,'[1,0,0,0]')"""), {"p":PIN,"q":qid,"e":EMAIL})
                conn.execute(text("INSERT INTO game_room_identities(pin,instance_id) VALUES (:p,:i)"), {"p":PIN,"i":"c"*32})
                conn.execute(text("""INSERT INTO game_players(room_pin,name,token_hash,score,answered_question_index)
                    VALUES (:p,'Restore player',:h,123,0)"""), {"p":PIN,"h":"d"*64})
            digest = snapshot(conn)
            if mode == "seed":
                print("SNAPSHOT_SHA256=" + digest)
                return
            require(digest == os.environ["QB_RESTORE_EXPECTED_SHA256"], "Restored row mismatch")
            print("PASS BR-04: eight fixture tables identical")
            require(conn.execute(text("SELECT last_value FROM public.users_id_seq")).scalar_one() >=
                    conn.execute(text("SELECT max(id) FROM public.users")).scalar_one(), "Sequence state mismatch")
            print("PASS BR-05: restored sequence state")
        runtime = connect(database, "qb_local_runtime", os.environ["QB_LOCAL_TEST_RUNTIME_PASSWORD"])
        try:
            verify_runtime_schema(runtime)
            with runtime.begin() as conn:
                identity(conn, database, "qb_local_runtime", marker)
                row = conn.execute(text("SELECT id,password_hash FROM users WHERE email=:e"), {"e":EMAIL}).one()
                require(CryptContext(schemes=["bcrypt"]).verify(PASSWORD,row[1]), "Legacy hash unusable")
                new_id = conn.execute(text("INSERT INTO users(email,password_hash) VALUES ('restore-new@example.invalid','synthetic') RETURNING id")).scalar_one()
                require(new_id > row[0], "Restored sequence collision")
                conn.execute(text("DELETE FROM users WHERE id=:i"), {"i":new_id})
            with runtime.connect() as conn:
                tx = conn.begin()
                try:
                    conn.execute(text("CREATE TABLE public.qb_restore_denied(id integer)"))
                except DBAPIError as error:
                    require(error.orig.pgcode == "42501", "Wrong DDL denial")
                else:
                    raise AssertionError("Runtime DDL allowed")
                finally:
                    tx.rollback()
            print("PASS BR-06/07/08: restricted guard, legacy bcrypt, DML and DDL denial")
        finally:
            runtime.dispose()
        with engine.begin() as conn:
            identity(conn, database, "qb_local_migrator", marker)
            require(snapshot(conn) == digest, "Existing rows changed")
        schema(engine)
        print("PASS BR-09: restored schema 297/297; existing rows unchanged")
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        require(len(sys.argv) == 2 and sys.argv[1] in ("seed","verify"), "Invalid mode")
        main(sys.argv[1])
    except Exception as error:
        print("RESTORE_TEST_FAILURE:" + type(error).__name__)
        sys.exit(1)
