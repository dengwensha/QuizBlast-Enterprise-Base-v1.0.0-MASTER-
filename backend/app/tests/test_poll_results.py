"""POLL-01C-01: trusted, scoped vote counts and owner-only results."""
import csv
import io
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
from openpyxl import load_workbook
import app.main as main


class PollResultsAcceptance(unittest.TestCase):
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
        suffix = uuid4().hex
        self.email = f'poll-results-{suffix}@test'
        self.foreign = f'poll-results-foreign-{suffix}@test'
        self.tokens = {email: main.create_access_token({'sub': email})
                       for email in (self.email, self.foreign)}
        with main.db_session() as db:
            db.add_all([main.User(email=email, password_hash='unused')
                        for email in self.tokens])
            db.commit()

    def tearDown(self):
        with main.db_session() as db:
            owner_ids = [u.id for u in db.query(main.User).filter(
                main.User.email.in_([self.email, self.foreign]))]
            poll_ids = [p.id for p in db.query(main.PollDefinition).filter(
                main.PollDefinition.owner_id.in_(owner_ids))]
            session_ids = [s.id for s in db.query(main.PollSession).filter(
                main.PollSession.poll_id.in_(poll_ids))]
            db.query(main.PollVote).filter(main.PollVote.session_id.in_(
                session_ids)).delete(synchronize_session=False)
            db.query(main.PollParticipant).filter(main.PollParticipant.session_id.in_(
                session_ids)).delete(synchronize_session=False)
            db.query(main.PollSession).filter(main.PollSession.id.in_(
                session_ids)).delete(synchronize_session=False)
            db.query(main.PollDefinition).filter(main.PollDefinition.id.in_(
                poll_ids)).delete(synchronize_session=False)
            db.query(main.User).filter(main.User.id.in_(
                owner_ids)).delete(synchronize_session=False)
            db.commit()

    def req(self, method, path, data=None, token=None):
        headers = {}
        if token:
            headers['Authorization'] = 'Bearer ' + token
        if data is not None:
            headers['Content-Type'] = 'application/json'
        request = Request(self.address + path, method=method, headers=headers,
                          data=json.dumps(data).encode() if data is not None else None)
        try:
            response = urlopen(request, timeout=12)
        except HTTPError as exc:
            response = exc
        raw = response.read()
        return response.code, json.loads(raw) if raw else None

    def new_session(self):
        status, poll = self.req('POST', '/polls',
                                {'question': 'Production technology?',
                                 'options': ['CAD', 'CAM', 'AI']},
                                self.tokens[self.email])
        self.assertEqual(status, 201)
        status, session = self.req('POST', '/polls/' + poll['id'] + '/sessions',
                                   token=self.tokens[self.email])
        self.assertEqual(status, 201)
        return session

    def join(self, session):
        status, participant = self.req(
            'POST', '/poll-invites/' + session['invite'] + '/join',
            {'join_key': token_urlsafe(32)})
        self.assertEqual(status, 200)
        return participant['participant_token']

    def results(self, session, token=None):
        return self.req('GET', '/poll-sessions/' + session['session_id'] + '/results',
                        token=token or self.tokens[self.email])

    def test_display_capability_is_read_only_and_survives_close(self):
        session = self.new_session()
        display_key = session['display_key']
        results_url = '/poll-sessions/' + session['session_id'] + '/display-results'
        status, initial = self.req('GET', results_url, token=display_key)
        self.assertEqual(status, 200)
        self.assertEqual(initial['total_votes'], 0)
        self.assertEqual([row['votes'] for row in initial['options']], [0, 0, 0])
        self.assertEqual(self.req('GET', results_url)[0], 401)
        self.assertEqual(self.req('GET', results_url, token=token_urlsafe(32))[0], 404)
        self.assertEqual(self.req('GET', results_url,
                                  token=self.tokens[self.email])[0], 401)
        voter = self.join(session)
        # A well-formed but unrelated participant credential must not reveal the Display session.
        self.assertEqual(self.req('GET', results_url, token=voter)[0], 404)
        self.assertEqual(self.req('POST', '/poll-sessions/' + session['session_id'] + '/close',
                                  token=display_key)[0], 401)
        self.assertEqual(self.req('POST', '/poll-sessions/' + session['session_id'] + '/votes',
                                  {'option_index': 0}, display_key)[0], 401)
        self.assertEqual(self.req('POST', '/poll-sessions/' + session['session_id'] + '/votes',
                                  {'option_index': 1}, voter)[0], 200)
        status, active = self.req('GET', results_url, token=display_key)
        self.assertEqual(status, 200)
        self.assertEqual(active['total_votes'], 1)
        self.assertEqual(active['options'][1]['votes'], 1)
        self.assertNotIn('participant_id', str(active))
        self.assertNotIn('token_digest', str(active))
        self.assertEqual(self.req('POST', '/poll-sessions/' + session['session_id'] + '/close',
                                  token=self.tokens[self.email])[0], 200)
        status, closed = self.req('GET', results_url, token=display_key)
        self.assertEqual(status, 200)
        self.assertEqual(closed['status'], 'closed')
        self.assertEqual(closed['options'], active['options'])

    def test_empty_ballot_no_division_by_zero(self):
        session = self.new_session()
        status, result = self.results(session)
        self.assertEqual(status, 200)
        self.assertEqual(result['total_votes'], 0)
        self.assertEqual(result['registered_participants'], 0)
        self.assertEqual(result['response_rate_percent'], 0)
        self.assertEqual([item['votes'] for item in result['options']], [0, 0, 0])
        self.assertEqual([item['percent'] for item in result['options']], [0, 0, 0])
        self.assertEqual(result['definition_revision'], 1)
        self.assertNotIn('invite', result)

    def test_only_accepted_votes_count_and_response_denominator(self):
        session = self.new_session()
        first, second, abstains = (self.join(session) for _ in range(3))
        url = '/poll-sessions/' + session['session_id'] + '/votes'
        self.assertEqual(self.req('POST', url, {'option_index': 0}, first)[0], 200)
        self.assertEqual(self.req('POST', url, {'option_index': 0}, first)[0], 200)
        self.assertEqual(self.req('POST', url, {'option_index': 2}, first)[0], 409)
        self.assertEqual(self.req('POST', url, {'option_index': 2}, second)[0], 200)
        self.assertEqual(self.req('POST', url, {'option_index': 1}, abstains + 'bad')[0], 401)
        status, result = self.results(session)
        self.assertEqual(status, 200)
        self.assertEqual(result['total_votes'], 2)
        self.assertEqual(result['registered_participants'], 3)
        self.assertEqual(result['response_rate_percent'], 66.67)
        self.assertEqual([row['votes'] for row in result['options']], [1, 0, 1])
        self.assertEqual([row['percent'] for row in result['options']], [50, 0, 50])
        self.assertNotIn('participant_id', str(result))
        self.assertNotIn('token_digest', str(result))

    def test_owner_scope_anonymous_and_participant_fail_closed(self):
        session = self.new_session()
        token = self.join(session)
        path = '/poll-sessions/' + session['session_id'] + '/results'
        self.assertEqual(self.req('GET', path)[0], 401)
        self.assertEqual(self.req('GET', path, token=token)[0], 401)
        self.assertEqual(self.req('GET', path, token=self.tokens[self.foreign])[0], 404)
        self.assertEqual(self.req('GET', '/poll-sessions/' + uuid4().hex + '/results',
                                  token=self.tokens[self.email])[0], 404)

    def test_closed_history_owner_projection_pagination_and_recovery(self):
        owner = self.tokens[self.email]
        status, poll = self.req('POST', '/polls',
            {'question': 'Historical poll?', 'options': ['A', 'B']}, owner)
        self.assertEqual(status, 201)
        path = '/polls/' + poll['id'] + '/sessions'
        self.assertEqual(self.req('GET', path, token=owner), (200, {'items': [], 'has_more': False}))
        sessions = []
        for _ in range(3):
            status, session = self.req('POST', path, token=owner)
            self.assertEqual(status, 201)
            sessions.append(session)
        voter = self.join(sessions[0])
        self.assertEqual(self.req('POST', '/poll-sessions/' + sessions[0]['session_id'] + '/votes',
                                  {'option_index': 1}, voter)[0], 200)
        for session in sessions[:2]:
            self.assertEqual(self.req('POST', '/poll-sessions/' + session['session_id'] + '/close',
                                      token=owner)[0], 200)
        # Third remains open, even though it is newest.
        status, first = self.req('GET', path + '?limit=1', token=owner)
        self.assertEqual(status, 200)
        self.assertTrue(first['has_more'])
        self.assertEqual(first['items'][0]['session_id'], sessions[1]['session_id'])
        self.assertEqual(set(first['items'][0]), {'session_id', 'status', 'definition_revision', 'created_at'})
        self.assertEqual(first['items'][0]['status'], 'closed')
        self.assertEqual(first['items'][0]['definition_revision'], 1)
        self.assertTrue(first['items'][0]['created_at'])
        status, second = self.req('GET', path + '?limit=1&offset=1', token=owner)
        self.assertEqual(status, 200)
        self.assertFalse(second['has_more'])
        self.assertEqual(second['items'][0]['session_id'], sessions[0]['session_id'])
        self.assertEqual(self.req('GET', path + '?offset=2', token=owner), (200, {'items': [], 'has_more': False}))
        status, recovered = self.results(sessions[0])
        self.assertEqual(status, 200)
        self.assertEqual(recovered['status'], 'closed')
        self.assertEqual(recovered['total_votes'], 1)
        self.assertEqual(recovered['options'][1]['votes'], 1)

    def test_closed_history_scope_and_bounds(self):
        owner = self.tokens[self.email]
        status, poll = self.req('POST', '/polls',
            {'question': 'Owner only?', 'options': ['Yes', 'No']}, owner)
        self.assertEqual(status, 201)
        path = '/polls/' + poll['id'] + '/sessions'
        status, session = self.req('POST', path, token=owner)
        self.assertEqual(status, 201)
        participant = self.join(session)
        for token in (None, participant, session['display_key'], session['invite']):
            self.assertEqual(self.req('GET', path, token=token)[0], 401)
        self.assertEqual(self.req('GET', path, token=self.tokens[self.foreign])[0], 404)
        self.assertEqual(self.req('GET', '/polls/' + uuid4().hex + '/sessions', token=owner)[0], 404)
        for query in ('?limit=0', '?limit=101', '?offset=-1', '?offset=1000001'):
            self.assertEqual(self.req('GET', path + query, token=owner)[0], 422)
        self.assertEqual(self.req('GET', path, token=owner), (200, {'items': [], 'has_more': False}))

    def test_closed_session_csv_xlsx_exports_are_owner_scoped_and_formula_safe(self):
        owner = self.tokens[self.email]
        question = '=1+1\nTest question'
        options = ['=SUM(1,2)', '+option']
        status, poll = self.req('POST', '/polls', {'question': question, 'options': options}, owner)
        self.assertEqual(status, 201)
        status, session = self.req('POST', '/polls/' + poll['id'] + '/sessions', token=owner)
        self.assertEqual(status, 201)
        stem = '/poll-sessions/' + session['session_id']
        self.assertEqual(self.req('GET', stem + '/export', token=owner)[0], 409)
        voter = self.join(session)
        self.join(session)  # abstaining participant
        self.assertEqual(self.req('POST', stem + '/votes', {'option_index': 0}, voter)[0], 200)
        self.assertEqual(self.req('POST', stem + '/close', token=owner)[0], 200)
        for fmt in ('csv', 'xlsx'):
            path = stem + '/export?format=' + fmt
            for token in (None, voter, session['display_key'], session['invite']):
                self.assertEqual(self.req('GET', path, token=token)[0], 401)
            self.assertEqual(self.req('GET', path, token=self.tokens[self.foreign])[0], 404)
        self.assertEqual(self.req('GET', stem + '/export?format=pdf', token=owner)[0], 422)

        def download(session_id, fmt):
            path = '/poll-sessions/' + session_id + '/export?format=' + fmt
            request = Request(self.address + path, headers={'Authorization': 'Bearer ' + owner})
            with urlopen(request, timeout=10) as response:
                self.assertEqual(response.code, 200)
                self.assertEqual(response.headers['Cache-Control'], 'no-store')
                self.assertEqual(response.headers['Content-Disposition'],
                                 f'attachment; filename="quizblast-poll-{session_id}.{fmt}"')
                self.assertEqual(response.headers.get_content_type(), 'text/csv' if fmt == 'csv'
                    else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
                return response.read()

        csv_bytes = download(session['session_id'], 'csv')
        self.assertTrue(csv_bytes.startswith(b'\xef\xbb\xbf'))
        parsed = list(csv.DictReader(io.StringIO(csv_bytes.decode('utf-8-sig'), newline='')))
        self.assertEqual(len(parsed), 2)
        self.assertEqual(set(parsed[0]), {
            'session_id', 'status', 'definition_revision', 'started_at_utc', 'question',
            'registered_participants', 'total_votes', 'response_rate_percent',
            'option_index', 'option_label', 'option_votes', 'option_share_percent',
        })
        self.assertEqual(parsed[0]['question'], "'" + question)
        self.assertEqual([row['option_label'] for row in parsed], ["'" + option for option in options])
        self.assertEqual([int(row['option_votes']) for row in parsed], [1, 0])
        self.assertEqual([float(row['option_share_percent']) for row in parsed], [100, 0])
        self.assertEqual(float(parsed[0]['response_rate_percent']), 50)
        self.assertEqual(parsed[0]['registered_participants'], '2')
        self.assertEqual(parsed[0]['status'], 'closed')
        self.assertNotIn(session['invite'].encode(), csv_bytes)
        self.assertNotIn(voter.encode(), csv_bytes)

        xlsx = load_workbook(io.BytesIO(download(session['session_id'], 'xlsx')), data_only=False)
        sheet = xlsx.active
        self.assertEqual(sheet.max_row, 3)
        self.assertEqual(sheet.max_column, 12)
        self.assertEqual(sheet['E2'].value, question)
        self.assertEqual(sheet['E2'].data_type, 's')
        for index, option in enumerate(options, 2):
            self.assertEqual(sheet[f'J{index}'].value, option)
            self.assertEqual(sheet[f'J{index}'].data_type, 's')
        self.assertEqual(sheet['F2'].value, 2)
        self.assertEqual(sheet['G2'].value, 1)
        self.assertEqual(sheet['H2'].value, 50)
        self.assertEqual([sheet['L2'].value, sheet['L3'].value], [100, 0])
        self.assertFalse(any(cell.data_type == 'f' for row in sheet.iter_rows() for cell in row))
        xlsx.close()

        status, empty = self.req('POST', '/polls/' + poll['id'] + '/sessions', token=owner)
        self.assertEqual(status, 201)
        self.assertEqual(self.req('POST', '/poll-sessions/' + empty['session_id'] + '/close', token=owner)[0], 200)
        blank = list(csv.DictReader(io.StringIO(download(empty['session_id'], 'csv').decode('utf-8-sig'))))
        self.assertEqual(blank[0]['response_rate_percent'], '')
        self.assertEqual(blank[0]['option_share_percent'], '')
        empty_book = load_workbook(io.BytesIO(download(empty['session_id'], 'xlsx')))
        self.assertIsNone(empty_book.active['H2'].value)
        self.assertIsNone(empty_book.active['L2'].value)
        empty_book.close()

    def test_comparison_export_requires_two_compatible_owned_closed_sessions(self):
        from app.services.poll_export import rounded_percent, percent_delta
        self.assertEqual(rounded_percent(1, 32), 3.13)
        self.assertEqual(percent_delta(1, 32, 0, 32), -3.13)
        owner = self.tokens[self.email]
        foreign = self.tokens[self.foreign]
        question = '=1+1'
        options = ['=CAD', '+CAM']
        status, poll = self.req('POST', '/polls', {'question': question, 'options': options}, owner)
        self.assertEqual(status, 201)

        def create_session(poll_id, token=owner):
            status, session = self.req('POST', '/polls/' + poll_id + '/sessions', token=token)
            self.assertEqual(status, 201)
            return session

        def close(session, token=owner):
            self.assertEqual(self.req('POST', '/poll-sessions/' + session['session_id'] + '/close', token=token)[0], 200)

        a = create_session(poll['id'])
        b = create_session(poll['id'])
        a_voters = [self.join(a) for _ in range(3)]
        b_voters = [self.join(b) for _ in range(4)]
        for session, voters, choices in ((a, a_voters, (0, 1)), (b, b_voters, (0, 1, 1))):
            for voter, choice in zip(voters, choices):
                self.assertEqual(self.req('POST', '/poll-sessions/' + session['session_id'] + '/votes',
                                          {'option_index': choice}, voter)[0], 200)
        close(a)
        stem = '/poll-sessions/' + a['session_id'] + '/export'
        def comparison_path(b_id, fmt='csv'):
            return stem + '?format=' + fmt + '&compare_to=' + b_id

        self.assertEqual(self.req('GET', comparison_path(b['session_id']), token=owner)[0], 409)
        close(b)
        for token in (None, a_voters[0], a['display_key'], a['invite']):
            self.assertEqual(self.req('GET', comparison_path(b['session_id']), token=token)[0], 401)
        self.assertEqual(self.req('GET', comparison_path(b['session_id']), token=foreign)[0], 404)
        self.assertEqual(self.req('GET', comparison_path(a['session_id']), token=owner)[0], 409)
        self.assertEqual(self.req('GET', comparison_path(uuid4().hex), token=owner)[0], 404)
        self.assertEqual(self.req('GET', comparison_path('invalid'), token=owner)[0], 422)
        # Identical text is insufficient: two different definitions are not comparable.
        status, other_poll = self.req('POST', '/polls', {'question': question, 'options': options}, owner)
        self.assertEqual(status, 201)
        other = create_session(other_poll['id'])
        close(other)
        self.assertEqual(self.req('GET', comparison_path(other['session_id']), token=owner)[0], 409)
        status, foreign_poll = self.req('POST', '/polls', {'question': question, 'options': options}, foreign)
        self.assertEqual(status, 201)
        foreign_session = create_session(foreign_poll['id'], foreign)
        close(foreign_session, foreign)
        self.assertEqual(self.req('GET', comparison_path(foreign_session['session_id']), token=owner)[0], 404)

        def download(b_id, fmt):
            request = Request(self.address + comparison_path(b_id, fmt),
                              headers={'Authorization': 'Bearer ' + owner})
            with urlopen(request, timeout=10) as response:
                self.assertEqual(response.headers['Cache-Control'], 'no-store')
                self.assertEqual(response.headers['Content-Disposition'],
                    f'attachment; filename="quizblast-poll-comparison-{a["session_id"]}-{b_id}.{fmt}"')
                self.assertEqual(response.headers.get_content_type(), 'text/csv' if fmt == 'csv'
                    else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
                return response.read()

        data = download(b['session_id'], 'csv')
        rows = list(csv.DictReader(io.StringIO(data.decode('utf-8-sig'))))
        self.assertEqual(len(rows), 2)
        self.assertEqual(len(rows[0]), 23)
        first, second = rows
        self.assertEqual(first['session_a_id'], a['session_id'])
        self.assertEqual(first['session_b_id'], b['session_id'])
        self.assertEqual(first['question'], "'" + question)
        self.assertEqual([row['option_label'] for row in rows], ["'" + label for label in options])
        self.assertEqual([int(first[k]) for k in ('registered_a', 'registered_b', 'registered_delta_b_minus_a')], [3, 4, 1])
        self.assertEqual([int(first[k]) for k in ('total_votes_a', 'total_votes_b', 'total_votes_delta_b_minus_a')], [2, 3, 1])
        self.assertEqual([float(first[k]) for k in ('response_rate_a_percent', 'response_rate_b_percent', 'response_rate_delta_pp')], [66.67, 75.0, 8.33])
        self.assertEqual([float(first[k]) for k in ('option_share_a_percent', 'option_share_b_percent', 'option_share_delta_pp')], [50.0, 33.33, -16.67])
        self.assertEqual(float(second['option_share_delta_pp']), 16.67)
        self.assertNotIn(a['invite'].encode(), data)
        self.assertNotIn(b_voters[0].encode(), data)
        reversed_path = '/poll-sessions/' + b['session_id'] + '/export?compare_to=' + a['session_id']
        with urlopen(Request(self.address + reversed_path, headers={'Authorization': 'Bearer ' + owner}), timeout=10) as response:
            swapped = list(csv.DictReader(io.StringIO(response.read().decode('utf-8-sig'))))
        self.assertEqual(float(swapped[0]['response_rate_delta_pp']), -8.33)
        self.assertEqual(float(swapped[0]['option_share_delta_pp']), 16.67)
        book = load_workbook(io.BytesIO(download(b['session_id'], 'xlsx')), data_only=False)
        sheet = book.active
        self.assertEqual(sheet.title, 'Poll comparison')
        self.assertEqual((sheet.max_row, sheet.max_column), (3, 23))
        self.assertEqual(sheet['F2'].value, question)
        self.assertEqual(sheet['Q2'].value, options[0])
        self.assertEqual(sheet['F2'].data_type, 's')
        self.assertEqual(sheet['Q2'].data_type, 's')
        self.assertEqual(sheet['O2'].value, 8.33)
        self.assertEqual(sheet['W2'].value, -16.67)
        self.assertFalse(any(cell.data_type == 'f' for row in sheet.iter_rows() for cell in row))
        book.close()

        empty = create_session(poll['id'])
        close(empty)
        rows = list(csv.DictReader(io.StringIO(download(empty['session_id'], 'csv').decode('utf-8-sig'))))
        for row in rows:
            self.assertEqual(row['response_rate_b_percent'], '')
            self.assertEqual(row['response_rate_delta_pp'], '')
            self.assertEqual(row['option_share_b_percent'], '')
            self.assertEqual(row['option_share_delta_pp'], '')
        empty_book = load_workbook(io.BytesIO(download(empty['session_id'], 'xlsx')))
        self.assertIsNone(empty_book.active['N2'].value)
        self.assertIsNone(empty_book.active['O2'].value)
        self.assertIsNone(empty_book.active['V2'].value)
        self.assertIsNone(empty_book.active['W2'].value)
        empty_book.close()

    def test_parallel_votes_stable_aggregate_and_closed_snapshot(self):
        session = self.new_session()
        tokens = [self.join(session) for _ in range(8)]
        url = '/poll-sessions/' + session['session_id']
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(
                lambda pair: self.req('POST', url + '/votes',
                                      {'option_index': pair[0] % 3}, pair[1]),
                enumerate(tokens)))
        self.assertTrue(all(code == 200 for code, _ in results), results)
        status, before = self.results(session)
        self.assertEqual(status, 200)
        self.assertEqual(before['total_votes'], 8)
        self.assertEqual(sum(row['votes'] for row in before['options']), 8)
        self.assertEqual(before['registered_participants'], 8)
        self.assertEqual(before['response_rate_percent'], 100)
        self.assertEqual(self.req('POST', url + '/close',
                                  token=self.tokens[self.email])[0], 200)
        # An accepted same-choice retry returns the original receipt even after close.
        replay_status, replay = self.req('POST', url + '/votes',
                                         {'option_index': 0}, tokens[0])
        self.assertEqual(replay_status, 200)
        self.assertEqual(replay, results[0][1])
        # Changing the already accepted ballot remains forbidden.
        self.assertEqual(self.req('POST', url + '/votes',
                                  {'option_index': 1}, tokens[0])[0], 409)
        status, after = self.results(session)
        self.assertEqual(status, 200)
        self.assertEqual(after['status'], 'closed')
        self.assertEqual(after['options'], before['options'])
        self.assertEqual(after['total_votes'], before['total_votes'])


if __name__ == '__main__':
    unittest.main()
