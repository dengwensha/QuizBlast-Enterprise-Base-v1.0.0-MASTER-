"""A03-S12: real Auth, Quiz, catalog and import regression on exact ACL.

No owner/operator credentials are passed to this process. Existing immutable
baseline is temporarily augmented only inside the disposable S10 fixture.
"""
import json
import os
import re
import secrets
import socket
import sys
import threading
import time
from io import BytesIO
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

import uvicorn
from openpyxl import Workbook
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from ci_tools.runtime_acl_candidate import expected_columns, verify_effective_acl
from local_tools import provision_database as p

ROLE = "qb_local_runtime"


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def workbook(question):
    book = Workbook()
    try:
        book.active.append(["Question","OptionA","OptionB","OptionC","OptionD","Correct","Time"])
        book.active.append([question,"A","B","C","D","A",15])
        stream = BytesIO()
        book.save(stream)
        return stream.getvalue()
    finally:
        book.close()


def main():
    require(os.getenv("GITHUB_ACTIONS") == "true" and
            os.getenv("RUNNER_ENVIRONMENT") == "github-hosted", "Hosted CI required")
    require(not {"DATABASE_URL","MIGRATION_DB_URL","SCHEMA_VALIDATION_DB_URL",
                 "QB_LOCAL_MIGRATOR_PASSWORD","QB_LOCAL_TEST_OPERATOR_PASSWORD",
                 "QB_OPERATOR_DATABASE_URL"}.intersection(os.environ),
            "Unexpected credential in S12 process")
    password = os.environ["QB_LOCAL_TEST_RUNTIME_PASSWORD"]
    require(re.fullmatch(r"[0-9a-f]{64}", password) is not None, "S12 runtime credential")
    url = URL.create("postgresql+psycopg2",username=ROLE,password=password,database=p.DATABASE,
                     query={"host":p.SOCKET,"port":"5432"})
    kwargs = dict(database=p.DATABASE,role=ROLE,owner=p.ROLE,installed_marker=p.INSTALLED_MARKER)
    expected = (25,len(expected_columns()),5)
    engine = create_engine(url,poolclass=NullPool,hide_parameters=True,connect_args={"connect_timeout":5})
    try:
        require(verify_effective_acl(engine,**kwargs) == expected, "S12 candidate ACL not exact")
        with engine.begin() as conn:
            for table in ("quizzes","questions","published_quiz_sets","import_history","game_rooms"):
                require(conn.execute(text(f"SELECT count(*) FROM public.{table}")).scalar_one() == 0,
                        "S12 empty Quiz fixture required")
    finally:
        engine.dispose()

    os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)
    os.environ["SECRET_KEY"] = secrets.token_hex(32)
    os.environ["QB_PUBLISH_INITIAL_CONTENT"] = "publish-v1"
    os.environ["QB_POLL_ENABLED"] = "0"
    import app.main as app
    from app.services.content_deploy import publish_if_requested

    sock = socket.socket()
    sock.bind(("127.0.0.1",0))
    address = f"http://127.0.0.1:{sock.getsockname()[1]}"
    server = uvicorn.Server(uvicorn.Config(app.app,log_level="critical",lifespan="on"))
    thread = threading.Thread(target=lambda: server.run(sockets=[sock]),daemon=True)
    thread.start()

    def request(method,path,data=None,token=None,upload=None):
        headers = {}
        body = None
        if token:
            headers["Authorization"] = "Bearer " + token
        if upload is not None:
            boundary = "qb-s12-" + uuid4().hex
            headers["Content-Type"] = "multipart/form-data; boundary=" + boundary
            body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="acl.xlsx"\r\n'
                    'Content-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet\r\n\r\n').encode()
            body += upload + f"\r\n--{boundary}--\r\n".encode()
        elif data is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(data).encode()
        req = Request(address+path,method=method,data=body,headers=headers)
        try:
            response = urlopen(req,timeout=15)
        except HTTPError as error:
            response = error
        with response:
            return response.code,json.loads(response.read())

    def ok(method,path,data=None,token=None,upload=None):
        status, body = request(method,path,data,token,upload)
        require(status == 200, "Unexpected HTTP status: " + method + " " + path)
        return body

    def question_count(quiz_id):
        with app.engine.begin() as conn:
            return conn.execute(text("SELECT count(*) FROM public.questions WHERE quiz_id=:id"),
                                {"id":quiz_id}).scalar_one()

    try:
        for _ in range(150):
            if server.started:
                break
            time.sleep(.02)
        require(server.started, "S12 actual application startup failed")
        require(verify_effective_acl(app.engine,**kwargs) == expected, "S12 actual app ACL not exact")

        # Opt-in initial publication occurred through the actual startup handler.
        sets = ok("GET","/content/sets")
        require(len(sets) == 4, "Initial catalog startup publication mismatch")
        with app.db_session() as db:
            require(publish_if_requested(db,app.Quiz,app.Question,app.PublishedQuizSet,flag="publish-v1")
                    == "already_published", "Initial catalog replay mismatch")
            require(publish_if_requested(db,app.Quiz,app.Question,app.PublishedQuizSet,flag="publish-education-v1")
                    == "published", "Education publication failed")
            db.commit()
        with app.db_session() as db:
            require(publish_if_requested(db,app.Quiz,app.Question,app.PublishedQuizSet,flag="publish-education-v1")
                    == "already_published", "Education replay mismatch")
        sets = ok("GET","/content/sets")
        require(len(sets) == 6, "Combined catalog count mismatch")
        print("PASS A03-S12: real startup, opt-in catalog publication and both idempotent replay paths")

        owner,foreign = "acl-quiz-"+uuid4().hex+"@test.invalid","acl-foreign-"+uuid4().hex+"@test.invalid"
        synthetic_password = secrets.token_hex(16)
        for email in (owner,foreign):
            registered = ok("POST","/auth/register",{"email":email,"password":synthetic_password})
            require(registered.get("status") == "registered", "Registration rejected")
        require(ok("POST","/auth/login",{"email":owner,"password":"wrong"}) == {"error":"invalid_credentials"},
                "Invalid login accepted")
        owner_token = ok("POST","/auth/login",{"email":owner,"password":synthetic_password}).get("access_token")
        foreign_token = ok("POST","/auth/login",{"email":foreign,"password":synthetic_password}).get("access_token")
        require(bool(owner_token and foreign_token), "Valid login rejected")
        with app.engine.begin() as conn:
            hashes = conn.execute(text("SELECT password_hash FROM public.users WHERE email IN (:a,:b)"),
                                  {"a":owner,"b":foreign}).scalars().all()
            require(len(hashes) == 2 and all(h != synthetic_password and app.verify_password(synthetic_password,h)
                                            for h in hashes), "Stored password hash invalid")
        print("PASS A03-S12: real register/login, invalid-login rejection and stored password hash")

        quiz = ok("POST","/quizzes",{"title":"Exact ACL quiz"},owner_token)["id"]
        payload = {"question":"Original?","options":["A","B","C","D"],"correct":0,"time":15}
        require(ok("POST",f"/quizzes/{quiz}/questions",payload,owner_token).get("status") == "question_added",
                "Quiz question creation rejected")
        rows = ok("GET",f"/quizzes/{quiz}/questions",token=owner_token)
        require(len(rows) == 1 and ok("GET",f"/quizzes/{quiz}/questions",token=foreign_token) == [],
                "Quiz owner isolation failed")
        qid = rows[0]["id"]
        edited = {"question":"Edited?","options":["W","X","Y","Z"],"correct":2,"time":25,
                  "image_url":"https://example.invalid/quiz.png","image_alt_text":"Synthetic image",
                  "explanation":"Synthetic explanation"}
        require(ok("PUT",f"/questions/{qid}",edited,foreign_token).get("error") == "question_not_found",
                "Foreign question update accepted")
        require(ok("PUT",f"/questions/{qid}",edited,owner_token).get("status") == "question_updated",
                "Question column-specific update rejected")
        actual = ok("GET",f"/quizzes/{quiz}/questions",token=owner_token)[0]
        require(all(actual[k] == v for k,v in edited.items()), "Question update readback mismatch")
        print("PASS A03-S12: real quiz/question create, all ten business-column updates and owner boundary")

        # Observe real SQL, then inject failure AFTER the question INSERT has executed.
        operations = []
        inject = [False]
        reached = []
        def trace(conn,cursor,statement,params,context,executemany):
            compiled = context.compiled
            table = getattr(getattr(compiled,"statement",None),"table",None)
            name = getattr(table,"name",None)
            if name in ("questions","import_history"):
                if context.isinsert:
                    operations.append((name,"INSERT"))
                    if inject[0] and name == "questions" and not reached:
                        reached.append(True)
                        raise RuntimeError("synthetic post-insert failure")
                elif context.isupdate:
                    operations.append((name,"UPDATE"))
        event.listen(app.engine,"after_cursor_execute",trace)
        try:
            path = f"/quizzes/{quiz}/import/commit"
            result = ok("POST",path,token=owner_token,upload=workbook("Imported exact ACL question"))
            require(result.get("success") is True and result.get("imported") == 1
                    and question_count(quiz) == 2 and ("questions","INSERT") in operations
                    and ("import_history","INSERT") in operations and ("import_history","UPDATE") not in operations,
                    "Exact ACL import success mismatch")
            success_id = result["session_id"]
            operations.clear()
            inject[0] = True
            failure = ok("POST",path,token=owner_token,upload=workbook("Rolled back exact ACL question"))
            require(failure.get("error") == "commit_failed" and failure.get("imported") == 0
                    and reached == [True] and question_count(quiz) == 2
                    and ("questions","INSERT") in operations and ("import_history","INSERT") in operations
                    and ("import_history","UPDATE") not in operations, "Import rollback mismatch")
            failure_id = failure["session_id"]
            require(success_id != failure_id, "Import history identity collision")
        finally:
            event.remove(app.engine,"after_cursor_execute",trace)
        histories = {row["session_id"]:row for row in ok("GET","/imports/history",token=owner_token)}
        require(set(histories) == {success_id,failure_id}
                and histories[success_id]["status"] == "SUCCESS" and histories[success_id]["imported_rows"] == 1
                and histories[failure_id]["status"] == "FAILED" and histories[failure_id]["imported_rows"] == 0
                and ok("GET","/imports/history",token=foreign_token) == [], "Import history isolation mismatch")
        print("PASS A03-S12: real HTTP import and post-INSERT rollback; INSERT-only SUCCESS/FAILED history")

        require(ok("DELETE",f"/questions/{qid}",token=owner_token).get("status") == "question_deleted"
                and question_count(quiz) == 1, "Question deletion failed")
        another = ok("POST","/quizzes",{"title":"Cascade deletion"},owner_token)["id"]
        for n in range(2):
            require(ok("POST",f"/quizzes/{another}/questions",{**payload,"question":f"Cascade {n}"},
                       owner_token).get("status") == "question_added", "Cascade seed failed")
        require(ok("DELETE",f"/quizzes/{another}",token=foreign_token).get("error") == "quiz_not_found",
                "Foreign quiz deletion accepted")
        require(ok("DELETE",f"/quizzes/{another}",token=owner_token).get("status") == "quiz_deleted"
                and question_count(another) == 0, "Quiz cascade delete failed")
        copied = ok("POST",f"/content/sets/{sets[0]['id']}/copy",token=owner_token)
        require(copied.get("id") and copied.get("question_count") > 0
                and question_count(copied["id"]) == copied["question_count"], "Catalog copy failed")
        print("PASS A03-S12: real question delete, quiz cascade delete and catalog copy")

        room = ok("POST",f"/create-room/{quiz}",token=owner_token)
        pin = room["room_pin"]
        instance = ok("GET",f"/room-instance/{pin}")["instance_id"]
        name, player_token, resumed, error = app.admit_quiz_player(pin,"Synthetic",None,instance)
        require(name == "Synthetic" and bool(player_token) and not resumed and error is None,
                "Room admission failed")
        require(app.admit_quiz_player(pin,"Synthetic",player_token,instance) == ("Synthetic",None,True,None),
                "Room admission replay failed")
        require(request("DELETE",f"/quizzes/{quiz}",token=owner_token)[0] == 409,
                "Active room failed to protect quiz")
        print("PASS A03-S12: real room creation, persisted player admission/rejoin and quiz deletion guard")

        for sql in ("UPDATE public.quizzes SET title=title","UPDATE public.users SET password_hash=password_hash",
                    "UPDATE public.import_history SET imported_rows=imported_rows",
                    "DELETE FROM public.import_history","UPDATE public.published_quiz_sets SET description=description"):
            with app.engine.connect() as conn:
                tx = conn.begin()
                try:
                    try:
                        conn.execute(text(sql))
                    except DBAPIError as exc:
                        require(getattr(exc.orig,"pgcode",None) == "42501", "Unexpected SQL denial")
                    else:
                        raise AssertionError("Forbidden S12 mutation allowed")
                finally:
                    tx.rollback()
        require(verify_effective_acl(app.engine,**kwargs) == expected, "S12 final ACL drift")
        require(question_count(quiz) == 1, "S12 durable state changed")
        print("PASS A03-S12: five forbidden mutations denied 42501; exact ACL preserved")
    finally:
        server.should_exit = True
        thread.join(10)
        sock.close()
        app.engine.dispose()
        require(not thread.is_alive(), "S12 application shutdown incomplete")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as error:
        print("S12_EXACT_QUIZ_FAILURE:" + str(error))
        sys.exit(1)
    except Exception as error:
        print("S12_EXACT_QUIZ_FAILURE:" + type(error).__name__)
        sys.exit(1)
