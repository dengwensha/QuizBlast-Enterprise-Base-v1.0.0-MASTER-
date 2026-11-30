"""SURVEY-01: owner-scoped draft persistence; Live Poll remains independent."""
import json
import socket
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

import uvicorn
from sqlalchemy import inspect, text

import app.main as main


class SurveyDraftAcceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sock = socket.socket()
        cls.sock.bind(('127.0.0.1', 0))
        cls.address = f'http://127.0.0.1:{cls.sock.getsockname()[1]}'
        cls.server = uvicorn.Server(uvicorn.Config(main.app, log_level='critical', lifespan='off'))
        cls.thread = threading.Thread(target=lambda: cls.server.run(sockets=[cls.sock]), daemon=True)
        cls.thread.start()
        for _ in range(100):
            if cls.server.started:
                break
            time.sleep(.02)
        assert cls.server.started

    @classmethod
    def tearDownClass(cls):
        cls.server.should_exit = True
        cls.thread.join(5)
        cls.sock.close()

    def setUp(self):
        tag = uuid4().hex
        self.emails = [f'survey-owner-{tag}@test', f'survey-foreign-{tag}@test']
        self.tokens = [main.create_access_token({'sub': email}) for email in self.emails]
        with main.db_session() as db:
            db.add_all([main.User(email=email, password_hash='unused')
                        for email in self.emails])
            db.commit()

    def tearDown(self):
        with main.db_session() as db:
            owners = [u.id for u in db.query(main.User).filter(
                main.User.email.in_(self.emails)).all()]
            forms = [f.id for f in db.query(main.SurveyForm)
                     .filter(main.SurveyForm.owner_id.in_(owners)).all()]
            db.query(main.SurveyQuestion).filter(
                main.SurveyQuestion.form_id.in_(forms)).delete(synchronize_session=False)
            db.query(main.SurveyForm).filter(
                main.SurveyForm.id.in_(forms)).delete(synchronize_session=False)
            db.query(main.User).filter(main.User.id.in_(owners)).delete(
                synchronize_session=False)
            db.commit()

    def req(self, method, path, token=None, payload=None):
        headers = {}
        if token:
            headers['Authorization'] = 'Bearer ' + token
        if payload is not None:
            headers['Content-Type'] = 'application/json'
        request = Request(self.address + path, method=method, headers=headers,
                          data=json.dumps(payload).encode() if payload is not None else None)
        try:
            response = urlopen(request, timeout=12)
        except HTTPError as exception:
            response = exception
        raw = response.read()
        return response.status, json.loads(raw) if raw else {}

    @staticmethod
    def payload():
        return {
            'title': 'Etkinlik memnuniyet formu',
            'questions': [
                {'question': 'Etkinlik nasıldı?', 'options': ['İyi', 'Orta', 'Zayıf']},
                {'question': 'Tekrar katılır mısınız?', 'options': ['Evet', 'Hayır']},
            ],
        }

    def test_owner_create_list_read_and_foreign_isolation(self):
        self.assertEqual(self.req('POST', '/surveys', payload=self.payload())[0], 401)
        status, created = self.req('POST', '/surveys', self.tokens[0], self.payload())
        self.assertEqual(status, 201, created)
        self.assertEqual(created['title'], self.payload()['title'])
        self.assertEqual([q['position'] for q in created['questions']], [1, 2])
        self.assertEqual([q['question'] for q in created['questions']],
                         [q['question'] for q in self.payload()['questions']])
        self.assertEqual(created['status'], 'draft')
        status, listing = self.req('GET', '/surveys', self.tokens[0])
        self.assertEqual(status, 200, listing)
        self.assertEqual([row['id'] for row in listing['items']], [created['id']])
        self.assertEqual(self.req('GET', '/surveys', self.tokens[1])[1]['items'], [])
        self.assertEqual(self.req('GET', '/surveys/' + created['id'], self.tokens[1])[0], 404)
        self.assertEqual(self.req('GET', '/surveys/' + created['id'], self.tokens[0])[1],
                         created)
        with main.db_session() as db:
            self.assertEqual(db.query(main.SurveyQuestion)
                             .filter_by(form_id=created['id']).count(), 2)

    def test_invalid_form_is_rejected_without_partial_writes(self):
        invalid = self.payload()
        invalid['questions'][1]['options'] = ['Same', ' same ']
        self.assertEqual(self.req('POST', '/surveys', self.tokens[0], invalid)[0], 422)
        invalid = self.payload()
        invalid['questions'] = []
        self.assertEqual(self.req('POST', '/surveys', self.tokens[0], invalid)[0], 422)
        with main.db_session() as db:
            owner = db.query(main.User).filter_by(email=self.emails[0]).first()
            self.assertEqual(db.query(main.SurveyForm).filter_by(owner_id=owner.id).count(), 0)
        self.assertEqual(self.req('GET', '/surveys', self.tokens[0])[1]['items'], [])

    def test_models_additive_and_restart_safe_without_touching_live_poll(self):
        tables = inspect(main.engine).get_table_names()
        for name in ('survey_forms', 'survey_questions', 'survey_sessions',
                     'survey_participants', 'survey_answers', 'survey_import_batches',
                     'poll_definitions', 'poll_votes'):
            self.assertIn(name, tables)
        before = {name: inspect(main.engine).get_columns(name)
                  for name in ('poll_definitions', 'poll_votes')}
        main.Base.metadata.create_all(bind=main.engine)
        after = {name: inspect(main.engine).get_columns(name)
                 for name in before}
        self.assertEqual(
            {k: [(c['name'], str(c['type'])) for c in v] for k, v in before.items()},
            {k: [(c['name'], str(c['type'])) for c in v] for k, v in after.items()},
        )


if __name__ == '__main__':
    unittest.main()
