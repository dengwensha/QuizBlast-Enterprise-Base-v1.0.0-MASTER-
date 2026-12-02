"""SURVEY-03A HTTP contract: scoped join, snapshot, restart and closing."""
import json
import socket
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from secrets import token_urlsafe
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

import uvicorn
import app.main as main


class SurveyInviteAcceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sock = socket.socket()
        cls.sock.bind(('127.0.0.1', 0))
        cls.address = f'http://127.0.0.1:{cls.sock.getsockname()[1]}'
        cls.server = uvicorn.Server(uvicorn.Config(
            main.app, log_level='critical', lifespan='off'))
        cls.thread = threading.Thread(
            target=lambda: cls.server.run(sockets=[cls.sock]), daemon=True)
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
        self.emails = [f'survey-join-{tag}@test', f'survey-other-{tag}@test']
        self.tokens = [main.create_access_token({'sub': name}) for name in self.emails]
        with main.db_session() as db:
            db.add_all([main.User(email=name, password_hash='unused')
                        for name in self.emails])
            db.commit()

    def tearDown(self):
        with main.db_session() as db:
            user_ids = [u.id for u in db.query(main.User).filter(
                main.User.email.in_(self.emails)).all()]
            form_ids = [f.id for f in db.query(main.SurveyForm).filter(
                main.SurveyForm.owner_id.in_(user_ids)).all()]
            session_ids = [s.id for s in db.query(main.SurveySession).filter(
                main.SurveySession.form_id.in_(form_ids)).all()]
            db.query(main.SurveyParticipant).filter(
                main.SurveyParticipant.session_id.in_(session_ids)
            ).delete(synchronize_session=False)
            db.query(main.SurveySession).filter(
                main.SurveySession.id.in_(session_ids)
            ).delete(synchronize_session=False)
            db.query(main.SurveyQuestion).filter(
                main.SurveyQuestion.form_id.in_(form_ids)
            ).delete(synchronize_session=False)
            db.query(main.SurveyForm).filter(
                main.SurveyForm.id.in_(form_ids)
            ).delete(synchronize_session=False)
            db.query(main.User).filter(
                main.User.id.in_(user_ids)
            ).delete(synchronize_session=False)
            db.commit()

    def req(self, method, path, payload=None, token=None):
        headers = {}
        if token:
            headers['Authorization'] = 'Bearer ' + token
        if payload is not None:
            headers['Content-Type'] = 'application/json'
        request = Request(self.address + path, headers=headers, method=method,
                          data=json.dumps(payload).encode() if payload is not None else None)
        try:
            response = urlopen(request, timeout=12)
        except HTTPError as exc:
            response = exc
        content = response.read()
        return response.status, json.loads(content) if content else {}

    def create_session(self):
        payload = dict(title='Feedback', questions=[
            dict(question='Soru 1?', options=['Evet', 'Hayır']),
            dict(question='Soru 2?', options=['İyi', 'Orta', 'Zayıf']),
        ])
        status, form = self.req('POST', '/surveys', payload, self.tokens[0])
        self.assertEqual(status, 201, form)
        status, session = self.req('POST', f"/surveys/{form['id']}/sessions",
                                   token=self.tokens[0])
        self.assertEqual(status, 201, session)
        return form, session

    def test_owner_scope_invite_snapshot_and_resume(self):
        form, session = self.create_session()
        self.assertEqual(self.req('POST', f"/surveys/{form['id']}/sessions",
                                  token=self.tokens[1])[0], 404)
        self.assertEqual(self.req('POST', f"/surveys/{form['id']}/sessions")[0], 401)
        url = '/survey-invites/' + session['invite']
        status, public = self.req('GET', url)
        self.assertEqual(status, 200, public)
        self.assertEqual(len(public['questions']), 2)
        self.assertNotIn('display_key', public)
        self.assertNotIn('invite', public)
        self.assertEqual(public['questions'][0]['id'], form['questions'][0]['id'])
        key = token_urlsafe(32)
        code, joined = self.req('POST', url + '/join', dict(join_key=key))
        self.assertEqual(code, 200, joined)
        self.assertEqual(len(joined['participant_token']), 43)
        status, resumed = self.req('POST', url + '/join', dict(join_key=key))
        self.assertEqual((status, resumed), (200, joined))
        status, me = self.req('GET', '/survey-sessions/' + session['session_id'] + '/me',
                              token=joined['participant_token'])
        self.assertEqual(status, 200, me)
        self.assertFalse(me['completed'])
        self.assertEqual(me['answers'], [])
        self.assertEqual(me['questions'], public['questions'])
        self.assertEqual(self.req('GET', '/survey-sessions/' + session['session_id'] + '/me',
                                  token=token_urlsafe(32))[0], 401)
        with main.db_session() as db:
            row = db.get(main.SurveyParticipant, joined['participant_id'])
            self.assertEqual(row.session_id, session['session_id'])
            self.assertNotEqual(row.token_digest, joined['participant_token'])

    def test_parallel_same_key_and_closed_session_preserves_resume(self):
        _, session = self.create_session()
        url = '/survey-invites/' + session['invite'] + '/join'
        key = token_urlsafe(32)
        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(
                lambda _: self.req('POST', url, dict(join_key=key)),
                range(4)))
        self.assertTrue(all(status == 200 for status, _ in outcomes), outcomes)
        self.assertEqual(len({item['participant_id'] for _, item in outcomes}), 1)
        first = outcomes[0][1]
        code, closed = self.req(
            'POST', '/survey-sessions/' + session['session_id'] + '/close',
            token=self.tokens[0])
        self.assertEqual(code, 200, closed)
        # An owner retry after a lost HTTP response must not change the outcome.
        retry_code, retry = self.req(
            'POST', '/survey-sessions/' + session['session_id'] + '/close',
            token=self.tokens[0])
        self.assertEqual((retry_code, retry), (200, closed))
        self.assertEqual(self.req('GET', '/survey-invites/' + session['invite'])[0], 404)
        self.assertEqual(self.req('POST', url, dict(join_key=key))[0], 404)
        self.assertEqual(self.req('POST', '/survey-sessions/' + session['session_id'] + '/close',
                                  token=self.tokens[1])[0], 404)
        self.assertEqual(self.req('GET', '/survey-sessions/' + session['session_id'] + '/me',
                                  token=first['participant_token'])[1]['status'], 'closed')
        with main.db_session() as db:
            self.assertEqual(db.query(main.SurveyParticipant).filter_by(
                session_id=session['session_id']).count(), 1)

    def test_cross_session_credential_and_validation_rejected(self):
        _, one = self.create_session()
        _, two = self.create_session()
        code, joined = self.req(
            'POST', '/survey-invites/' + one['invite'] + '/join',
            dict(join_key=token_urlsafe(32)))
        self.assertEqual(code, 200, joined)
        status, _ = self.req(
            'GET', '/survey-sessions/' + two['session_id'] + '/me',
            token=joined['participant_token'])
        self.assertEqual(status, 401)
        code, _ = self.req('GET', '/survey-sessions/not-a-uuid/me')
        self.assertEqual(code, 422)
        code, _ = self.req(
            'POST', '/survey-invites/' + one['invite'] + '/join',
            dict(join_key=token_urlsafe(32), unexpected='forbidden'))
        self.assertEqual(code, 422)

    def test_survey_join_quota_blocks_new_but_not_existing_identity(self):
        _, session = self.create_session()
        path = '/survey-invites/' + session['invite'] + '/join'
        first_key = token_urlsafe(32)
        code, first = self.req('POST', path, dict(join_key=first_key))
        self.assertEqual(code, 200, first)
        for _ in range(main.POLL_JOIN_MAX_NEW_IDENTITIES - 1):
            code, result = self.req('POST', path, dict(join_key=token_urlsafe(32)))
            self.assertEqual(code, 200, result)
        code, result = self.req('POST', path, dict(join_key=token_urlsafe(32)))
        self.assertEqual(code, 429, result)
        code, replay = self.req('POST', path, dict(join_key=first_key))
        self.assertEqual((code, replay), (200, first))

    def test_host_f5_recovers_session_then_rotates_invite_without_losing_participant(self):
        from hashlib import sha256
        form, session = self.create_session()
        path = '/surveys/' + form['id'] + '/sessions'
        status, listing = self.req('GET', path, token=self.tokens[0])
        self.assertEqual(status, 200, listing)
        self.assertEqual(len(listing['items']), 1)
        saved = listing['items'][0]
        self.assertEqual(saved['session_id'], session['session_id'])
        self.assertNotIn('invite', saved)
        self.assertNotIn('display_key', saved)
        self.assertEqual(saved['invite_digest'], sha256(session['invite'].encode()).hexdigest())
        self.assertEqual(self.req('GET', path, token=self.tokens[1])[0], 404)
        self.assertEqual(self.req('GET', path)[0], 401)

        old_url = '/survey-invites/' + session['invite']
        key = token_urlsafe(32)
        joined_code, participant = self.req('POST', old_url + '/join',
                                           dict(join_key=key))
        self.assertEqual(joined_code, 200, participant)
        endpoint = '/survey-sessions/' + session['session_id'] + '/rotate-invite'
        body = dict(expected_invite_digest=saved['invite_digest'])
        self.assertEqual(self.req('POST', endpoint, body)[0], 401)
        self.assertEqual(self.req('POST', endpoint, body, self.tokens[1])[0], 404)
        code, rotated = self.req('POST', endpoint, body, self.tokens[0])
        self.assertEqual(code, 200, rotated)
        self.assertTrue(rotated['previous_invite_invalidated'])
        self.assertTrue(rotated['existing_participants_preserved'])
        self.assertNotEqual(rotated['invite'], session['invite'])
        self.assertEqual(self.req('GET', old_url)[0], 404)
        self.assertEqual(self.req('POST', old_url + '/join',
                                  dict(join_key=key))[0], 404)
        self.assertEqual(self.req('POST', endpoint, body, self.tokens[0])[0], 409)
        new_url = '/survey-invites/' + rotated['invite']
        self.assertEqual(self.req('GET', new_url)[0], 200)
        status, same = self.req('POST', new_url + '/join', dict(join_key=key))
        self.assertEqual((status, same), (200, participant))
        status, me = self.req('GET', '/survey-sessions/' + session['session_id'] + '/me',
                              token=participant['participant_token'])
        self.assertEqual(status, 200, me)
        self.assertEqual(me['participant_id'], participant['participant_id'])
        with main.db_session() as db:
            self.assertEqual(db.query(main.SurveyParticipant).filter_by(
                session_id=session['session_id']).count(), 1)

    def test_host_cannot_rotate_closed_session(self):
        form, session = self.create_session()
        path = '/surveys/' + form['id'] + '/sessions'
        code, listing = self.req('GET', path, token=self.tokens[0])
        self.assertEqual(code, 200)
        digest = listing['items'][0]['invite_digest']
        self.assertEqual(self.req('POST', '/survey-sessions/' + session['session_id'] + '/close',
                                  token=self.tokens[0])[0], 200)
        self.assertEqual(self.req('POST',
            '/survey-sessions/' + session['session_id'] + '/rotate-invite',
            dict(expected_invite_digest=digest), self.tokens[0])[0], 409)

    def test_isolation_from_live_poll_join_quota_and_bad_key(self):
        _, session = self.create_session()
        url = '/survey-invites/' + session['invite'] + '/join'
        self.assertEqual(self.req('POST', url, dict(join_key='invalid'))[0], 422)
        self.assertEqual(self.req('GET', '/survey-invites/' + token_urlsafe(32))[0], 404)
        self.assertEqual(self.req('GET', '/survey-sessions/' + session['session_id'] + '/me')[0], 401)
        with main.db_session() as db:
            self.assertEqual(db.query(main.SurveyParticipant).filter_by(
                session_id=session['session_id']).count(), 0)
        self.assertIsNot(main.survey_join_rate_limiter, main.poll_join_rate_limiter)


if __name__ == '__main__':
    unittest.main()
