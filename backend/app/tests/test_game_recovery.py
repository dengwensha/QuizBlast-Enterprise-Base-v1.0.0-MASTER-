"""Persisted room and player state survives a new database session."""

import unittest
import uuid

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.services.game_recovery import (
    GamePlayer, GameRoom, RoomIdentity, ClosedRoomRetention, RecoveryBase,
    CLOSED_ROOM_RETENTION_SECONDS, backfill_room_identities,
    backfill_closed_room_retention, purge_expired_closed_rooms, new_player_token,
    checkpoint_question, freeze_after_restart, pause_question, persist_game_state,
    player_token_matches, resume_question, room_state, token_digest,
)


class GameRecoveryTests(unittest.TestCase):
    def test_closed_room_retention_boundary_and_cascade(self):
        engine = create_engine('sqlite://')
        RecoveryBase.metadata.create_all(engine)
        cutoff = CLOSED_ROOM_RETENTION_SECONDS
        with Session(engine) as db:
            for pin, phase, closed_at in (
                ('100001', 'closed', 0.0),
                ('100002', 'closed', 0.1),
                ('100003', 'question', 0.0),
            ):
                db.add(GameRoom(
                    pin=pin, quiz_id=7, host_email='host@example.com', phase=phase,
                    identity=RoomIdentity(instance_id=uuid.uuid4().hex),
                    retention=ClosedRoomRetention(closed_at=closed_at),
                    players=[GamePlayer(name='Ada', token_hash='a' * 64, score=300)],
                ))
            db.commit()
            self.assertEqual(purge_expired_closed_rooms(db, now=cutoff), 1)
            db.commit()
            self.assertIsNone(db.get(GameRoom, '100001'))
            self.assertIsNone(db.get(RoomIdentity, '100001'))
            self.assertIsNone(db.get(ClosedRoomRetention, '100001'))
            self.assertIsNone(db.get(GamePlayer, ('100001', 'Ada')))
            self.assertIsNotNone(db.get(GameRoom, '100002'))
            self.assertIsNotNone(db.get(GameRoom, '100003'))

    def test_legacy_closed_room_gets_full_retention_window(self):
        engine = create_engine('sqlite://')
        RecoveryBase.metadata.create_all(engine)
        with Session(engine) as db:
            db.add(GameRoom(pin='100004', quiz_id=7, host_email='host@example.com',
                            phase='closed'))
            db.commit()
            backfill_closed_room_retention(db, now=500.0)
            db.commit()
            backfill_closed_room_retention(db, now=900.0)
            self.assertEqual(db.get(ClosedRoomRetention, '100004').closed_at, 500.0)
            self.assertEqual(purge_expired_closed_rooms(
                db, now=500.0 + CLOSED_ROOM_RETENTION_SECONDS - 0.1), 0)

    def test_legacy_room_identity_is_stable_and_new_room_gets_distinct_id(self):
        engine = create_engine('sqlite://')
        RecoveryBase.metadata.create_all(engine)
        with Session(engine) as db:
            db.add(GameRoom(pin='123456', quiz_id=7, host_email='host@example.com'))
            db.commit()
            backfill_room_identities(db)
            original = db.get(RoomIdentity, '123456').instance_id
            db.commit()
            backfill_room_identities(db)
            self.assertEqual(db.get(RoomIdentity, '123456').instance_id, original)
            db.delete(db.get(GameRoom, '123456'))
            db.commit()
            replacement = RoomIdentity(instance_id=uuid.uuid4().hex)
            db.add(GameRoom(pin='123456', quiz_id=8, host_email='host@example.com',
                            identity=replacement))
            db.commit()
            self.assertNotEqual(db.get(RoomIdentity, '123456').instance_id, original)

    def test_room_and_answer_ownership_survive_new_session(self):
        engine = create_engine('sqlite://')
        RecoveryBase.metadata.create_all(engine)
        token, digest = new_player_token()
        with Session(engine) as db:
            room = GameRoom(pin='123456', quiz_id=7, host_email='host@example.com',
                            phase='question', question_index=2, answer_stats=[1, 0, 0, 0],
                            deadline_epoch=110.0)
            room.players.append(GamePlayer(name='Ada', token_hash=digest, score=240,
                                           answered_question_index=2))
            db.add(room)
            pause_question(room, now=105.0)
            db.commit()
        with Session(engine) as db:
            room = db.get(GameRoom, '123456')
            self.assertEqual((room.phase, room.question_index, room.answer_stats),
                             ('question', 2, [1, 0, 0, 0]))
            self.assertEqual((room.remaining_seconds, room.deadline_epoch), (5.0, None))
            player = db.scalar(select(GamePlayer).where(GamePlayer.room_pin == room.pin))
            self.assertEqual((player.score, player.answered_question_index), (240, 2))
            self.assertEqual(player.token_hash, token_digest(token))
            self.assertNotEqual(player.token_hash, token)
            self.assertTrue(player_token_matches(player, token))
            self.assertFalse(player_token_matches(player, 'someone-else'))
            resume_question(room, now=500.0)
            self.assertEqual(room.deadline_epoch, 505.0)

    def test_result_phase_does_not_restart_question(self):
        room = GameRoom(pin='654321', quiz_id=3, host_email='host@example.com',
                        phase='result', question_index=0)
        pause_question(room, now=100.0)
        resume_question(room, now=200.0)
        self.assertIsNone(room.deadline_epoch)

    def test_restart_uses_last_clock_checkpoint_not_downtime(self):
        room = GameRoom(pin='654321', quiz_id=3, host_email='host@example.com',
                        phase='question', remaining_seconds=10.0,
                        deadline_epoch=110.0)
        checkpoint_question(room, now=103.0)
        freeze_after_restart(room)
        self.assertEqual(room.remaining_seconds, 7.0)
        self.assertIsNone(room.deadline_epoch)
        resume_question(room, now=1000.0)
        self.assertEqual(room.deadline_epoch, 1007.0)

    def test_preparation_checkpoint_restart_preserves_full_answer_window(self):
        from app.services.answer_acceptance import answer_is_open
        room = GameRoom(pin='654321', quiz_id=3, host_email='host@example.com',
                        phase='question', remaining_seconds=33.0, deadline_epoch=133.0)
        checkpoint_question(room, now=101.25)
        freeze_after_restart(room)
        self.assertEqual(room.remaining_seconds, 31.75)
        self.assertIsNone(room.deadline_epoch)
        resume_question(room, now=500.0)
        self.assertEqual(room.deadline_epoch, 531.75)
        start = room.deadline_epoch - 30
        self.assertFalse(answer_is_open(start, 30, 501.74))
        self.assertTrue(answer_is_open(start, 30, 501.75))
        self.assertTrue(answer_is_open(start, 30, 531.75))
        self.assertFalse(answer_is_open(start, 30, 531.76))
        pause_question(room, now=502.75)
        self.assertEqual(room.remaining_seconds, 29.0)
        resume_question(room, now=700.0)
        self.assertEqual(room.deadline_epoch, 729.0)

    def test_standalone_report_snapshot_survives_replay_close_and_purge(self):
        from datetime import datetime, timezone, timedelta
        from app.services.quiz_report_store import register_quiz_report_model, stage_quiz_report
        from sqlalchemy.orm import declarative_base
        ReportBase = declarative_base()
        Report = register_quiz_report_model(ReportBase)
        engine = create_engine('sqlite://')
        RecoveryBase.metadata.create_all(engine)
        ReportBase.metadata.create_all(engine)
        now = datetime(2026, 12, 8, tzinfo=timezone.utc)
        with Session(engine) as db:
            room = GameRoom(pin='100101', quiz_id=7, host_email='h@example.com',
                            phase='leaderboard',
                            identity=RoomIdentity(instance_id='a'*32))
            db.add(room)
            db.commit()
            first = stage_quiz_report(db, Report, room, 'First title',
                                      {'Ada': 250, 'Bora': 100, 'HOST': 999, 'DISPLAY': 999}, now)
            persist_game_state(db, room.pin, phase='completed', index=1,
                               scores={}, answered=set(), stats=[0,0,0,0])
            first_id = first.id
            self.assertIsNone(stage_quiz_report(db, Report, room, 'Retry', {'Ada': 0}, now))
            self.assertEqual(db.query(Report).count(), 1)
            room.phase = 'question'
            db.commit()
            second = stage_quiz_report(db, Report, room, 'Second title', {'Ada': 0}, now)
            persist_game_state(db, room.pin, phase='completed', index=1,
                               scores={}, answered=set(), stats=[0,0,0,0])
            self.assertNotEqual(first_id, second.id)
            room.phase = 'closed'
            room.retention = ClosedRoomRetention(closed_at=0)
            db.commit()
            purge_expired_closed_rooms(db, now=CLOSED_ROOM_RETENTION_SECONDS)
            db.commit()
            self.assertIsNone(db.get(GameRoom, '100101'))
            self.assertEqual(db.query(Report).count(), 2)
            first = db.get(Report, first_id)
            self.assertEqual(first.ranking, [{'name':'Ada','score':250}, {'name':'Bora','score':100}])
            self.assertEqual(first.quiz_title, 'First title')
            self.assertEqual(first.host_email, 'h@example.com')
            self.assertEqual(first.expires_at.replace(tzinfo=timezone.utc), now+timedelta(days=15))

    def test_quiz_report_api_owner_expiry_and_pagination(self):
        from datetime import datetime, timezone, timedelta
        from fastapi import FastAPI, HTTPException
        import asyncio
        import json
        from sqlalchemy import Column, Integer, String
        from sqlalchemy.orm import declarative_base, sessionmaker
        from sqlalchemy.pool import StaticPool
        from app.routes.quiz_reports import create_quiz_reports_router
        from app.services.quiz_report_store import register_quiz_report_model
        Base = declarative_base()

        class User(Base):
            __tablename__ = 'users'
            id = Column(Integer, primary_key=True)
            email = Column(String, nullable=False)

        Report = register_quiz_report_model(Base)
        engine = create_engine('sqlite://', connect_args={'check_same_thread': False},
                               poolclass=StaticPool)
        Base.metadata.create_all(engine)
        factory = sessionmaker(bind=engine)
        now = datetime.now(timezone.utc)
        with factory() as db:
            db.add_all([User(email='owner@example.com'), User(email='other@example.com')])
            for ident, owner, expired, age in (
                ('a'*32, 'owner@example.com', False, 1),
                ('b'*32, 'owner@example.com', False, 2),
                ('c'*32, 'other@example.com', False, 1),
                ('d'*32, 'owner@example.com', True, 16),
            ):
                db.add(Report(id=ident, instance_id='e'*32, pin='123456',
                              host_email=owner, quiz_id=7, quiz_title='Test',
                              completed_at=now-timedelta(days=age),
                              expires_at=now+timedelta(days=-1 if expired else 1),
                              ranking=[{'name':'Ada','score':250}]))
            db.commit()

        def authenticate(header):
            if header not in ('Bearer owner', 'Bearer other', 'Bearer deleted'):
                raise HTTPException(401, detail='invalid_authentication_credentials')
            return header.split()[1] + '@example.com'

        app = FastAPI()
        app.include_router(create_quiz_reports_router(factory, User, Report, authenticate))
        owner = {'Authorization':'Bearer owner'}
        other = {'Authorization':'Bearer other'}
        path = '/host/quiz-reports'
        # Exercise the real ASGI routing/validation path without an extra
        # HTTP client dependency in the pinned production image.
        from types import SimpleNamespace
        from urllib.parse import urlsplit

        async def request(method, url, headers=None):
            parsed = urlsplit(url)
            messages = []
            received = False

            async def receive():
                nonlocal received
                if not received:
                    received = True
                    return {'type': 'http.request', 'body': b'', 'more_body': False}
                return {'type': 'http.disconnect'}

            async def send(message):
                messages.append(message)

            await app({
                'type': 'http', 'asgi': {'version': '3.0', 'spec_version': '2.4'},
                'http_version': '1.1', 'method': method, 'scheme': 'http',
                'path': parsed.path, 'raw_path': parsed.path.encode(),
                'query_string': parsed.query.encode(), 'root_path': '',
                'headers': [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()],
                'client': ('127.0.0.1', 12345), 'server': ('testserver', 80),
            }, receive, send)
            response = next(m for m in messages if m['type'] == 'http.response.start')
            body = b''.join(m.get('body', b'') for m in messages if m['type'] == 'http.response.body')
            return SimpleNamespace(status_code=response['status'],
                                   headers={k.decode().lower(): v.decode() for k, v in response['headers']},
                                   json=lambda: json.loads(body))

        client = SimpleNamespace(
            get=lambda url, headers=None: asyncio.run(request('GET', url, headers)),
            post=lambda url, headers=None: asyncio.run(request('POST', url, headers)),
        )
        self.assertEqual(client.get(path).status_code, 401)
        self.assertEqual(client.get(path, headers={'Authorization':'Bearer deleted'}).status_code, 401)
        first = client.get(path+'?limit=1', headers=owner)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.headers['cache-control'], 'no-store')
        self.assertEqual([x['id'] for x in first.json()['items']], ['a'*32])
        self.assertEqual(first.json()['next_offset'], 1)
        self.assertNotIn('ranking', first.json()['items'][0])
        self.assertNotIn('host_email', first.json()['items'][0])
        second = client.get(path+'?limit=1&offset=1', headers=owner).json()
        self.assertEqual([x['id'] for x in second['items']], ['b'*32])
        self.assertIsNone(second['next_offset'])
        self.assertEqual(client.get(path+'?instance_id='+'f'*32, headers=owner).json()['items'], [])
        self.assertEqual(client.get(path+'?limit=101', headers=owner).status_code, 422)
        detail = client.get(path+'/'+'a'*32, headers=owner)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.headers['cache-control'], 'no-store')
        self.assertEqual(detail.json()['ranking'], [{'name':'Ada','score':250}])
        self.assertEqual(detail.json()['participant_count'], 1)
        for ident in ('c'*32, 'd'*32, 'f'*32):
            response = client.get(path+'/'+ident, headers=owner)
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json()['detail'], 'quiz_report_not_found')
        self.assertEqual(client.get(path+'/'+'a'*32, headers=other).status_code, 404)
        self.assertEqual(client.get(path+'/'+'a'*32).status_code, 401)
        self.assertEqual(client.post(path+'/'+'a'*32, headers=owner).status_code, 405)

    def test_standalone_report_cleanup_keeps_unexpired_snapshots(self):
        from datetime import datetime, timezone, timedelta
        from app import main as m
        now = datetime.now(timezone.utc)
        owner = f'report-cleanup-{uuid.uuid4().hex}@example.com'
        expired, retained = uuid.uuid4().hex, uuid.uuid4().hex
        try:
            with m.db_session() as db:
                for ident, expiry in ((expired, now-timedelta(seconds=2)),
                                      (retained, now+timedelta(days=1))):
                    db.add(m.QuizReport(id=ident, instance_id=uuid.uuid4().hex,
                        pin='123456', host_email=owner, quiz_id=7, quiz_title='Cleanup',
                        completed_at=expiry-timedelta(days=15), expires_at=expiry,
                        ranking=[{'name':'Ada','score':100}]))
                db.commit()
            m.purge_closed_room_batches()
            with m.db_session() as db:
                self.assertIsNone(db.get(m.QuizReport, expired))
                self.assertEqual(db.get(m.QuizReport, retained).ranking,
                                 [{'name':'Ada','score':100}])
        finally:
            with m.db_session() as db:
                db.query(m.QuizReport).filter_by(host_email=owner).delete()
                db.commit()

    def test_transition_restores_score_and_answer_in_new_session(self):
        engine = create_engine('sqlite://')
        RecoveryBase.metadata.create_all(engine)
        with Session(engine) as db:
            db.add(GameRoom(pin='100100', quiz_id=7, host_email='h@example.com',
                            players=[GamePlayer(name='Ada', token_hash='a' * 64)]))
            db.commit()
            persist_game_state(db, '100100', phase='result', index=1,
                               scores={'Ada': 260}, answered={'Ada'}, stats=[1, 0, 0, 0])
        with Session(engine) as db:
            snapshot = room_state(db.get(GameRoom, '100100'))
            self.assertEqual(snapshot['scores'], {'Ada': 260})
            self.assertEqual(snapshot['answered'], {'Ada'})
            self.assertEqual(snapshot['phase'], 'result')
            self.assertEqual(snapshot['stats'], [1, 0, 0, 0])



class GameLoopOutageTests(unittest.IsolatedAsyncioTestCase):
    async def test_read_checkpoint_and_result_failure_retry_without_false_publication(self):
        from contextlib import ExitStack, contextmanager
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, patch
        from sqlalchemy.exc import OperationalError
        from app import main as m

        pin = '987654'
        failure = OperationalError(None, None, Exception('injected outage'))
        question = {'question': 'Q', 'options': ['A','B','C','D'], 'correct': 0, 'time': 15}
        states = [(m.game_phase, 'question'), (m.current_question_index, 0),
                  (m.question_start_time, 85), (m.question_deadline, 100),
                  (m.remaining_seconds, 15), (m.waiting_next_question, False),
                  (m.answer_stats_map, [1,0,0,0]), (m.scores, {'Ada': 100})]
        commits = []
        saves = []
        sleeps = []
        clock = [90]

        @contextmanager
        def fake_db():
            def commit():
                commits.append(1)
                if len(commits) == 1:
                    raise failure
            yield SimpleNamespace(get=lambda *args: SimpleNamespace(remaining_seconds=9),
                                  commit=commit)

        def save(_):
            saves.append(1)
            if len(saves) == 1:
                raise failure

        async def sleep(seconds):
            sleeps.append(seconds)
            if len(saves) == 1:
                self.assertEqual(m.game_phase[pin], 'question')
                self.assertEqual(m.question_deadline[pin], 100)
                self.assertFalse(m.waiting_next_question[pin])
                self.assertEqual(broadcast.await_count, 0)
            if commits and len(commits) == 1:
                self.assertEqual(m.remaining_seconds[pin], 15)
            if len(commits) == 2:
                clock[0] = 101
            if m.game_phase[pin] == 'result':
                m.game_phase[pin] = 'completed'

        with ExitStack() as stack:
            for state, value in states:
                stack.enter_context(patch.dict(state, {pin: value}))
            stack.enter_context(patch.object(m, 'get_room_questions',
                side_effect=[failure, [question], [question], [question], [question]]))
            stack.enter_context(patch.object(m, 'db_session', fake_db))
            stack.enter_context(patch.object(m, 'checkpoint_question'))
            stack.enter_context(patch.object(m, 'save_game', side_effect=save))
            stack.enter_context(patch.object(m.time, 'time', side_effect=lambda: clock[0]))
            stack.enter_context(patch.object(m.asyncio, 'sleep', side_effect=sleep))
            broadcast = stack.enter_context(patch.object(m, 'safe_broadcast_json', new_callable=AsyncMock))
            await m.game_loop(pin)
            self.assertEqual(len(commits), 2)
            self.assertEqual(len(saves), 2)
            self.assertEqual(sleeps.count(1), 3)
            self.assertEqual([call.args[1]['type'] for call in broadcast.await_args_list],
                             ['question_result', 'leaderboard', 'game_stage'])

    async def test_question_start_failure_restores_state_without_broadcast(self):
        from contextlib import ExitStack
        from unittest.mock import AsyncMock, patch
        from sqlalchemy.exc import OperationalError
        from app import main as m

        pin = '987654'
        states = [(m.current_question_index, 0), (m.question_start_time, None),
                  (m.question_deadline, None), (m.remaining_seconds, None),
                  (m.answered_players, {'Ada'}), (m.answer_stats_map, [1,0,0,0])]
        question = {'question': 'Q', 'options': ['A','B','C','D'], 'correct': 0, 'time': 15}
        with ExitStack() as stack:
            for state, value in states:
                stack.enter_context(patch.dict(state, {pin: value}))
            stack.enter_context(patch.object(m, 'get_room_questions', return_value=[question]))
            stack.enter_context(patch.object(m, 'save_game',
                side_effect=OperationalError(None, None, Exception('injected outage'))))
            broadcast = stack.enter_context(patch.object(m, 'safe_broadcast_json', new_callable=AsyncMock))
            with self.assertRaises(OperationalError):
                await m.send_question(pin)
            for state, value in states:
                self.assertEqual(state[pin], value)
            broadcast.assert_not_awaited()



class PendingAnswerTests(unittest.TestCase):
    def test_uncertain_commit_replays_same_absolute_state(self):
        from contextlib import ExitStack
        from unittest.mock import patch
        from sqlalchemy.exc import OperationalError
        from app import main as m

        pin = '987654'
        states = [(m.game_phase, 'question'), (m.current_question_index, 2),
                  (m.scores, {'Ada': 100}), (m.answered_players, set()),
                  (m.answer_stats_map, [0,0,0,0]),
                  (m.pending_answers, {'name':'Ada','index':2,'answer':0,'points':130})]
        persisted = []

        def save(_):
            persisted.append((dict(m.scores[pin]), set(m.answered_players[pin]),
                              list(m.answer_stats_map[pin])))
            if len(persisted) == 1:
                # Simulate successful commit whose acknowledgement is lost.
                raise OperationalError(None, None, Exception('injected acknowledgement loss'))

        with ExitStack() as stack:
            for state, value in states:
                stack.enter_context(patch.dict(state, {pin:value}))
            stack.enter_context(patch.object(m, 'save_game', side_effect=save))
            with self.assertRaises(OperationalError):
                m.commit_pending_answer(pin)
            self.assertEqual(m.scores[pin], {'Ada':100})
            self.assertEqual(m.answered_players[pin], set())
            self.assertEqual(m.answer_stats_map[pin], [0,0,0,0])
            self.assertIn(pin, m.pending_answers)
            m.commit_pending_answer(pin)
            self.assertEqual(persisted[0], persisted[1])
            self.assertEqual(m.scores[pin], {'Ada':230})
            self.assertEqual(m.answered_players[pin], {'Ada'})
            self.assertEqual(m.answer_stats_map[pin], [1,0,0,0])
            self.assertNotIn(pin, m.pending_answers)



class RoomCapacityTests(unittest.TestCase):
    def test_durable_capacity_concurrent_boundary_and_token_rejoin(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from unittest.mock import patch
        from app import main as m

        pin = str(100000 + uuid.uuid4().int % 900000)
        instance = uuid.uuid4().hex
        token, digest = new_player_token()
        with m.db_session() as db:
            self.assertIsNone(db.get(GameRoom, pin))
            db.add(GameRoom(pin=pin, quiz_id=7, host_email='capacity@example.com',
                            identity=RoomIdentity(instance_id=instance),
                            players=[GamePlayer(name=f'Player{i}', token_hash=digest)
                                     for i in range(119)]))
            db.commit()
        try:
            barrier = Barrier(2)
            def join(name):
                barrier.wait(timeout=5)
                return m.admit_quiz_player(pin, name, None, instance)
            with patch.object(m, 'QUIZ_ROOM_MAX_PLAYERS', 120):
                with ThreadPoolExecutor(max_workers=2) as pool:
                    results = list(pool.map(join, ['NewA', 'NewB']))
                self.assertEqual(sum(result[3] is None for result in results), 1)
                self.assertEqual(sum(result[3] == 'room_full' for result in results), 1)
                self.assertEqual(m.admit_quiz_player(pin, 'Overflow', None, instance)[3], 'room_full')
                self.assertEqual(m.admit_quiz_player(pin, 'player0', token, instance),
                                 ('Player0', None, True, None))
                self.assertEqual(m.admit_quiz_player(pin, 'Player0', 'wrong', instance)[3],
                                 'player_unauthorized')
                self.assertEqual(m.admit_quiz_player(pin, 'Other', None, 'wrong')[3],
                                 'room_instance_mismatch')
                with m.db_session() as db:
                    self.assertEqual(len(db.get(GameRoom, pin).players), 120)
            with patch.object(m, 'QUIZ_ROOM_MAX_PLAYERS', 1):
                self.assertEqual(m.admit_quiz_player(pin, 'Player0', token, instance)[3], None)
                self.assertEqual(m.admit_quiz_player(pin, 'Another', None, instance)[3], 'room_full')
        finally:
            with m.db_session() as db:
                db.delete(db.get(GameRoom, pin))
                db.commit()



class QuizNicknameTests(unittest.TestCase):
    def test_new_name_policy(self):
        from app.services.quiz_nickname import nickname_key, valid_new_nickname
        for name in ('İlkay', 'Çağrı', 'Özge Şahin', 'Işık', 'A'*24, 'Cafe\u0301'):
            with self.subTest(name=name):
                self.assertTrue(valid_new_nickname(name))
        for name in ('', '   ', 'A'*25, 'A\u200bda', 'A\u202eda', 'Ada\n',
                     'Ada\x00', '\u034f', '\u3164', 'A\ufe0f',
                     'ＨＯＳＴ', 'ＤＩＳＰＬＡＹ', 'host', 'display'):
            with self.subTest(name=repr(name)):
                self.assertFalse(valid_new_nickname(name))
        self.assertEqual(nickname_key('Café'), nickname_key('Cafe\u0301'))
        self.assertNotEqual(nickname_key('Işık'), nickname_key('Isik'))

    def test_legacy_token_rejoin_and_new_collision_rejection(self):
        from app import main as m
        pin = str(100000 + uuid.uuid4().int % 900000)
        instance = uuid.uuid4().hex
        token, digest = new_player_token()
        legacy = 'Old\u200bName'
        with m.db_session() as db:
            self.assertIsNone(db.get(GameRoom, pin))
            db.add(GameRoom(pin=pin, quiz_id=7, host_email='names@example.com',
                            identity=RoomIdentity(instance_id=instance),
                            players=[GamePlayer(name=legacy, token_hash=digest),
                                     GamePlayer(name='Café', token_hash=digest)]))
            db.commit()
        try:
            self.assertEqual(m.admit_quiz_player(pin, legacy, token, instance),
                             (legacy, None, True, None))
            self.assertEqual(m.admit_quiz_player(pin, legacy, None, instance)[3], 'player_unauthorized')
            self.assertEqual(m.admit_quiz_player(pin, 'Cafe\u0301', None, instance)[3], 'duplicate_name')
            self.assertEqual(m.admit_quiz_player(pin, 'Ada', None, instance, raw_name='Ada\n')[3], 'invalid_name')
            self.assertEqual(m.admit_quiz_player(pin, 'ＨＯＳＴ', None, instance)[3], 'invalid_name')
            self.assertEqual(m.admit_quiz_player(pin, 'Çağrı', None, instance)[3], None)
            with m.db_session() as db:
                self.assertEqual({p.name for p in db.get(GameRoom, pin).players},
                                 {legacy, 'Café', 'Çağrı'})
        finally:
            with m.db_session() as db:
                db.delete(db.get(GameRoom, pin))
                db.commit()



class PoolRecoveryIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_postgres_pool_timeout_recovers_result_and_next_question(self):
        """Force an actual QueuePool timeout on a disposable test engine."""
        import asyncio
        import time
        from contextlib import ExitStack
        from unittest.mock import AsyncMock, patch
        from sqlalchemy.orm import sessionmaker
        from app import main as m

        self.assertEqual(m.engine.dialect.name, 'postgresql')
        engine = create_engine(m.DATABASE_URL, pool_size=1, max_overflow=0,
                               pool_timeout=0.2, pool_pre_ping=True)
        pin = str(100000 + uuid.uuid4().int % 900000)
        quiz_id = None
        held = None
        task = None
        try:
            with Session(engine) as db:
                self.assertIsNone(db.get(GameRoom, pin))
                quiz = m.Quiz(title='SR05 isolated pool recovery', owner_email='pool@example.com')
                db.add(quiz)
                db.flush()
                quiz_id = quiz.id
                for number in (1, 2):
                    db.add(m.Question(quiz_id=quiz_id, question=f'Q{number}',
                                      option1='A', option2='B', option3='C', option4='D',
                                      correct=0, time=10))
                db.add(GameRoom(pin=pin, quiz_id=quiz_id, host_email='pool@example.com',
                                phase='question', question_index=0,
                                identity=RoomIdentity(instance_id=uuid.uuid4().hex)))
                db.commit()
            now = time.time()
            states = [(m.game_phase, 'question'), (m.current_question_index, 0),
                      (m.question_start_time, now-10), (m.question_deadline, now-1),
                      (m.remaining_seconds, 1), (m.waiting_next_question, False),
                      (m.answer_stats_map, [0,0,0,0]), (m.scores, {}),
                      (m.answered_players, set()), (m.rooms, []),
                      (m.room_quiz_map, quiz_id)]
            with ExitStack() as stack:
                for state, value in states:
                    stack.enter_context(patch.dict(state, {pin: value}))
                stack.enter_context(patch.object(m, 'SessionLocal', sessionmaker(
                    bind=engine, autoflush=False, autocommit=False)))
                broadcast = stack.enter_context(patch.object(m, 'safe_broadcast_json', new_callable=AsyncMock))
                held = engine.connect()
                with self.assertLogs('quizblast.game', level='WARNING') as logs:
                    task = asyncio.create_task(m.game_loop(pin))
                    await asyncio.sleep(0.4)
                    self.assertFalse(task.done(), 'Pool timeout killed game loop')
                    self.assertEqual(m.game_phase[pin], 'question')
                    broadcast.assert_not_awaited()
                    held.close()
                    held = None
                    async with asyncio.timeout(5):
                        while not any(call.args[1]['type']=='question_result'
                                      for call in broadcast.await_args_list):
                            await asyncio.sleep(0.05)
                    self.assertFalse(task.done())
                    self.assertTrue(any('retrying' in msg for msg in logs.output))
                    with Session(engine) as db:
                        self.assertEqual(db.get(GameRoom, pin).phase, 'result')
                    m.current_question_index[pin] = 1
                    m.game_phase[pin] = 'question'
                    await m.send_question(pin)
                    self.assertTrue(any(call.args[1].get('question')=='Q2'
                                        for call in broadcast.await_args_list))
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                task = None
        finally:
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            if held is not None:
                held.close()
            if quiz_id is not None:
                with Session(engine) as db:
                    room = db.get(GameRoom, pin)
                    if room is not None:
                        db.delete(room)
                    quiz = db.get(m.Quiz, quiz_id)
                    if quiz is not None:
                        db.delete(quiz)
                    db.commit()
            engine.dispose()

    async def test_unexpected_failure_is_logged_and_not_retried(self):
        from unittest.mock import AsyncMock, patch
        from sqlalchemy.exc import ProgrammingError
        from app import main as m
        pin = '987654'
        failure = ProgrammingError('sensitive SQL', {}, Exception('secret'))
        with patch.dict(m.game_phase, {pin: 'question'}), \
             patch.object(m, 'game_loop_step', new_callable=AsyncMock) as step:
            step.side_effect = failure
            with self.assertLogs('quizblast.game', level='ERROR') as logs:
                with self.assertRaises(ProgrammingError):
                    await m.game_loop(pin)
            step.assert_awaited_once()
            self.assertNotIn('secret', '\n'.join(logs.output))
            self.assertNotIn('sensitive SQL', '\n'.join(logs.output))



class DatabaseTimeoutIntegrationTests(unittest.TestCase):
    def test_effective_postgres_statement_and_transport_settings(self):
        from app import main as m
        from sqlalchemy import text
        self.assertEqual(m.engine.dialect.name, 'postgresql')
        self.assertEqual(m.engine.pool.timeout(), 2)
        with m.engine.connect() as connection:
            self.assertEqual(connection.execute(text('SHOW statement_timeout')).scalar_one(), '5s')
            # Inspect selected non-secret libpq parameters only.
            parameters = connection.connection.driver_connection.get_dsn_parameters()
            for name, value in {
                'connect_timeout': '5', 'keepalives': '1',
                'keepalives_idle': '2', 'keepalives_interval': '1',
                'keepalives_count': '2', 'tcp_user_timeout': '4000',
            }.items():
                self.assertEqual(parameters.get(name), value, name)

    def test_real_postgres_slow_statement_is_cancelled_and_session_recovers(self):
        import time
        from sqlalchemy import text
        from sqlalchemy.exc import OperationalError
        from app import main as m
        started = time.monotonic()
        with m.engine.connect() as connection:
            with self.assertRaises(OperationalError) as raised:
                connection.execute(text('SELECT pg_sleep(15)'))
            elapsed = time.monotonic() - started
            self.assertEqual(raised.exception.orig.pgcode, '57014')
            self.assertGreaterEqual(elapsed, 4)
            self.assertLess(elapsed, 8)
            connection.rollback()
            self.assertEqual(connection.execute(text('SELECT 1')).scalar_one(), 1)
        with m.engine.connect() as connection:
            self.assertEqual(connection.execute(text('SELECT 1')).scalar_one(), 1)
        print(f'PASS: PostgreSQL statement cancelled after {elapsed:.3f}s; connection recovered')



class HostTransitionIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_postgres_lock_failure_and_retry_for_both_host_transitions(self):
        import asyncio
        import time
        from contextlib import ExitStack
        from unittest.mock import AsyncMock, patch
        from sqlalchemy import text
        from fastapi import HTTPException
        from app import main as m

        for target, initial in [('completed', 'question'), ('leaderboard', 'result')]:
            with self.subTest(target=target):
                pin = str(100000 + uuid.uuid4().int % 900000)
                instance = uuid.uuid4().hex
                email = 'sr05-host@example.com'
                auth = 'Bearer ' + m.create_access_token({'sub': email})
                with m.db_session() as db:
                    self.assertIsNone(db.get(GameRoom, pin))
                    db.add(GameRoom(pin=pin, quiz_id=7, host_email=email, phase=initial,
                                    question_index=0, identity=RoomIdentity(instance_id=instance),
                                    players=[GamePlayer(name='Ada', token_hash='a'*64, score=100)]))
                    db.commit()
                task = asyncio.create_task(asyncio.sleep(60))
                now = time.time()
                states = [(m.game_phase, initial), (m.current_question_index, 0),
                          (m.question_start_time, now), (m.question_deadline, now+15),
                          (m.remaining_seconds, 15), (m.waiting_next_question, initial=='result'),
                          (m.scores, {'Ada':100}), (m.answered_players, {'Ada'}),
                          (m.answer_stats_map, [1,0,0,0]), (m.rooms, []),
                          (m.room_host_map, email), (m.room_instance_map, instance),
                          (m.game_tasks, task)]
                try:
                    with ExitStack() as stack:
                        for state, value in states:
                            stack.enter_context(patch.dict(state, {pin:value}))
                        stack.enter_context(patch.dict(m.pending_host_transitions, {}))
                        broadcast = stack.enter_context(patch.object(
                            m, 'safe_broadcast_json', new_callable=AsyncMock))
                        endpoint = m.end_game if target=='completed' else m.reveal_leaderboard
                        kwargs = {'authorization': auth}
                        if target=='leaderboard':
                            kwargs['expected_index'] = 0
                        with m.engine.connect() as blocker:
                            lock = blocker.begin()
                            blocker.execute(text('SELECT pin FROM game_rooms WHERE pin=:pin FOR UPDATE'), {'pin':pin})
                            try:
                                with self.assertRaises(HTTPException) as raised:
                                    await endpoint(pin, **kwargs)
                                self.assertEqual((raised.exception.status_code, raised.exception.detail),
                                                 (503, 'host_transition_pending'))
                                for state, value in states:
                                    self.assertEqual(state[pin], value)
                                self.assertEqual(m.pending_host_transitions[pin], target)
                                self.assertFalse(task.done())
                                broadcast.assert_not_awaited()
                            finally:
                                lock.rollback()
                        with m.db_session() as db:
                            self.assertEqual(db.get(GameRoom, pin).phase, initial)
                        # The same host request retries the exact pending intent.
                        await endpoint(pin, **kwargs)
                        self.assertEqual(m.game_phase[pin], target)
                        self.assertNotIn(pin, m.pending_host_transitions)
                        with m.db_session() as db:
                            room = db.get(GameRoom, pin)
                            self.assertEqual(room.phase, target)
                            self.assertEqual(room.players[0].score, 100)
                            reports = db.query(m.QuizReport).filter_by(instance_id=instance).all()
                            self.assertEqual(len(reports), int(target == 'completed'))
                            if reports:
                                self.assertEqual(reports[0].ranking, [{'name':'Ada','score':100}])
                        expected = ['leaderboard','game_over'] if target=='completed' else ['game_stage']
                        self.assertEqual([call.args[1]['type'] for call in broadcast.await_args_list], expected)
                        if target=='completed':
                            with self.assertRaises(asyncio.CancelledError):
                                await task
                        else:
                            self.assertFalse(task.done())
                finally:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    with m.db_session() as db:
                        db.query(m.QuizReport).filter_by(instance_id=instance).delete()
                        db.delete(db.get(GameRoom, pin))
                        db.commit()

    async def test_next_question_real_lock_and_lost_ack_preserve_reports(self):
        import asyncio
        from contextlib import ExitStack
        from unittest.mock import AsyncMock, patch
        from sqlalchemy import text
        from sqlalchemy.exc import OperationalError
        from fastapi import HTTPException
        from app import main as m

        for final in (False, True):
            for lost_ack in (False, True):
                with self.subTest(final=final, lost_ack=lost_ack):
                    pin = str(100000 + uuid.uuid4().int % 900000)
                    instance = uuid.uuid4().hex
                    email = 'sr06-host@example.com'
                    auth = 'Bearer ' + m.create_access_token({'sub': email})
                    target = 'completed' if final else 'question'
                    with m.db_session() as db:
                        self.assertIsNone(db.get(GameRoom, pin))
                        db.add(GameRoom(pin=pin, quiz_id=7, host_email=email,
                                        phase='leaderboard', question_index=0,
                                        identity=RoomIdentity(instance_id=instance),
                                        players=[GamePlayer(name='Ada', token_hash='a'*64, score=100)]))
                        db.commit()
                    task = asyncio.create_task(asyncio.sleep(60))
                    states = [(m.game_phase, 'leaderboard'), (m.current_question_index, 0),
                              (m.question_start_time, None), (m.question_deadline, None),
                              (m.remaining_seconds, 0), (m.waiting_next_question, True),
                              (m.scores, {'Ada':100}), (m.answered_players, {'Ada'}),
                              (m.answer_stats_map, [1,0,0,0]), (m.rooms, []),
                              (m.room_host_map, email), (m.room_instance_map, instance),
                              (m.game_tasks, task)]
                    try:
                        with ExitStack() as stack:
                            for state, value in states:
                                stack.enter_context(patch.dict(state, {pin:value}))
                            stack.enter_context(patch.dict(m.pending_host_transitions, {}))
                            stack.enter_context(patch.object(m, 'get_room_questions',
                                                           return_value=[{}] * (1 if final else 2)))
                            broadcast = stack.enter_context(patch.object(
                                m, 'safe_broadcast_json', new_callable=AsyncMock))
                            async def attempt():
                                return await m.next_question(pin, expected_index=0, authorization=auth)

                            if lost_ack:
                                # Real transaction commits; inject an exception at
                                # the acknowledgement boundary, not before writing.
                                real_save = m.save_game
                                def save_then_lose_ack(room_pin):
                                    real_save(room_pin)
                                    raise OperationalError(None, None, Exception('ack lost'))
                                with patch.object(m, 'save_game', side_effect=save_then_lose_ack):
                                    with self.assertRaises(HTTPException) as raised:
                                        await attempt()
                            else:
                                with m.engine.connect() as blocker:
                                    lock = blocker.begin()
                                    blocker.execute(text('SELECT pin FROM game_rooms WHERE pin=:pin FOR UPDATE'), {'pin':pin})
                                    try:
                                        with self.assertRaises(HTTPException) as raised:
                                            await attempt()
                                    finally:
                                        lock.rollback()
                            self.assertEqual((raised.exception.status_code, raised.exception.detail),
                                             (503, 'host_transition_pending'))
                            for state, value in states:
                                self.assertEqual(state[pin], value)
                            self.assertEqual(m.pending_host_transitions[pin], ('next', 1, target))
                            self.assertFalse(task.done())
                            broadcast.assert_not_awaited()
                            with m.db_session() as db:
                                self.assertEqual(db.get(GameRoom, pin).phase,
                                                 target if lost_ack else 'leaderboard')
                                self.assertEqual(db.query(m.QuizReport).filter_by(instance_id=instance).count(),
                                                 int(final and lost_ack))
                            # Conflicting Host operations cannot consume the intent.
                            with self.assertRaises(HTTPException) as blocked:
                                await m.end_game(pin, authorization=auth)
                            self.assertEqual(blocked.exception.status_code, 503)
                            # Exercise automatic recovery and explicit retry paths.
                            if lost_ack:
                                self.assertEqual(await m.game_loop_step(pin), not final)
                            result = await attempt()
                            self.assertEqual(result['status'], 'game_over' if final else 'ok')
                            self.assertNotIn(pin, m.pending_host_transitions)
                            self.assertEqual(m.current_question_index[pin], 1)
                            self.assertEqual(m.game_phase[pin], target)
                            self.assertFalse(m.waiting_next_question[pin])
                            with m.db_session() as db:
                                room = db.get(GameRoom, pin)
                                self.assertEqual((room.phase, room.question_index), (target, 1))
                                self.assertEqual(room.players[0].score, 100)
                                reports = db.query(m.QuizReport).filter_by(instance_id=instance).all()
                                self.assertEqual(len(reports), int(final))
                                if final:
                                    self.assertEqual(reports[0].ranking, [{'name':'Ada','score':100}])
                            self.assertEqual([call.args[1]['type'] for call in broadcast.await_args_list],
                                             ['leaderboard','game_over'] if final else [])
                            repeated = await attempt()
                            self.assertTrue(repeated['already_advanced'])
                            self.assertEqual(broadcast.await_count, 2 if final else 0)
                            with m.db_session() as db:
                                self.assertEqual(db.query(m.QuizReport).filter_by(instance_id=instance).count(),
                                                 int(final))
                    finally:
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
                        with m.db_session() as db:
                            db.query(m.QuizReport).filter_by(instance_id=instance).delete()
                            db.delete(db.get(GameRoom, pin))
                            db.commit()

    async def test_lost_commit_ack_replayed_by_loop_before_other_transition(self):
        from contextlib import ExitStack
        from unittest.mock import AsyncMock, patch
        from sqlalchemy.exc import OperationalError
        from fastapi import HTTPException
        from app import main as m
        pin = '987654'
        states = [(m.game_phase, 'result'), (m.current_question_index, 0)]
        committed = []
        def save(_):
            committed.append(m.game_phase[pin])
            if len(committed)==1:
                raise OperationalError(None, None, Exception('ack lost'))
        with ExitStack() as stack:
            for state, value in states:
                stack.enter_context(patch.dict(state, {pin:value}))
            stack.enter_context(patch.dict(m.pending_host_transitions, {}))
            stack.enter_context(patch.object(m, 'save_game', side_effect=save))
            broadcast = stack.enter_context(patch.object(m, 'safe_broadcast_json', new_callable=AsyncMock))
            with self.assertRaises(HTTPException):
                await m.request_host_transition(pin, 'leaderboard')
            self.assertEqual(m.game_phase[pin], 'result')
            self.assertEqual(m.pending_host_transitions[pin], 'leaderboard')
            broadcast.assert_not_awaited()
            self.assertTrue(await m.game_loop_step(pin))
            self.assertEqual(committed, ['leaderboard','leaderboard'])
            self.assertNotIn(pin, m.pending_host_transitions)
            broadcast.assert_awaited_once()


class AnswerPublicationTargetingTests(unittest.IsolatedAsyncioTestCase):
    async def test_answer_keeps_counter_global_and_ranking_private_to_answerer(self):
        import json
        from contextlib import ExitStack
        from unittest.mock import patch
        from app import main as m

        pin = '987654'
        class Socket:
            def __init__(self):
                self.messages = []

            async def send_json(self, payload):
                self.messages.append(json.loads(json.dumps(payload)))

            async def send_text(self, payload):
                self.messages.append(json.loads(payload))

        sockets = {name: Socket() for name in ('HOST', 'DISPLAY', 'Ada', 'Can')}
        states = [
            (m.rooms, [{'name': name, 'socket': socket}
                       for name, socket in sockets.items()]),
            (m.answered_players, {'Ada'}),
            (m.scores, {'Ada': 130, 'Can': 0}),
            (m.game_phase, 'question'),
            (m.current_question_index, 0),
        ]
        with ExitStack() as stack:
            for state, value in states:
                stack.enter_context(patch.dict(state, {pin: value}))
            await m.publish_answer(pin, 'Ada', 0)
            counter = {'type': 'answer_count', 'count': 1, 'total': 2}
            ranking = {'type': 'leaderboard', 'scores': [['Ada', 130], ['Can', 0]]}
            self.assertEqual(sockets['Ada'].messages, [
                {'type': 'answer_status', 'index': 0, 'status': 'accepted'},
                counter, ranking,
            ])
            for name in ('HOST', 'DISPLAY', 'Can'):
                self.assertEqual(sockets[name].messages, [counter], name)


    async def test_answer_ranking_is_not_sent_after_question_phase_changes(self):
        from contextlib import ExitStack
        from unittest.mock import AsyncMock, patch
        from app import main as m

        pin = '987654'
        socket = AsyncMock()
        states = [
            (m.rooms, [{'name': 'Ada', 'socket': socket}]),
            (m.answered_players, {'Ada'}),
            (m.scores, {'Ada': 130}),
            (m.game_phase, 'question'),
            (m.current_question_index, 0),
        ]

        async def broadcast(room_pin, payload):
            self.assertEqual(payload['type'], 'answer_count')
            m.game_phase[room_pin] = 'result'

        with ExitStack() as stack:
            for state, value in states:
                stack.enter_context(patch.dict(state, {pin: value}))
            stack.enter_context(patch.object(m, 'safe_broadcast_json', side_effect=broadcast))
            await m.publish_answer(pin, 'Ada', 0)
            socket.send_json.assert_awaited_once_with({
                'type': 'answer_status', 'index': 0, 'status': 'accepted',
            })


class AnswerPublicationFairnessTests(unittest.IsolatedAsyncioTestCase):
    async def test_answer_publication_yields_after_complete_ordered_batch(self):
        import asyncio
        from unittest.mock import AsyncMock, Mock, patch
        from app import main as m

        pin, instance, player = '987654', 'test-instance', 'Ada'
        observed = []
        ready_task = None

        async def record_ready_work():
            observed.append('ready-work')

        async def receive():
            nonlocal ready_task
            if ready_task is None:
                ready_task = asyncio.create_task(record_ready_work())
                return {'type': 'answer', 'index': 0, 'answer': 0}
            observed.append('next-receive')
            raise m.WebSocketDisconnect()

        async def send(payload):
            observed.append(payload)

        async def broadcast(room_pin, payload):
            self.assertEqual(room_pin, pin)
            observed.append(payload)

        def commit(room_pin):
            self.assertEqual(room_pin, pin)
            pending = m.pending_answers.pop(room_pin)
            m.answered_players[room_pin].add(player)
            m.scores[room_pin][player] = pending['points']
            observed.append('committed')

        socket = Mock(headers={}, query_params={'instance': instance})
        socket.application_state = m.WebSocketState.CONNECTED
        socket.accept = AsyncMock()
        socket.receive_json = AsyncMock(side_effect=receive)
        socket.send_json = AsyncMock(side_effect=send)

        with patch.multiple(
            m,
            rooms={pin: []},
            room_instance_map={pin: instance},
            scores={pin: {}},
            answered_players={pin: set()},
            game_phase={pin: 'question'},
            current_question_index={pin: 0},
            question_start_time={pin: 100},
            question_deadline={pin: 115},
            pending_answers={},
            pending_host_transitions={},
            admit_quiz_player=Mock(return_value=(player, None, False, None)),
            get_room_questions=Mock(return_value=[{'time': 15, 'correct': 0}]),
            send_current_state=AsyncMock(),
            broadcast_players=AsyncMock(),
            safe_broadcast_json=AsyncMock(side_effect=broadcast),
            commit_pending_answer=Mock(side_effect=commit),
        ), patch.object(m.time, 'time', return_value=112):
            try:
                await m.websocket_endpoint(socket, pin, player)
                self.assertEqual(observed, [
                    'committed',
                    {'type': 'answer_status', 'index': 0, 'status': 'accepted'},
                    {'type': 'answer_count', 'count': 1, 'total': 1},
                    {'type': 'leaderboard', 'scores': [(player, 130)]},
                    'ready-work',
                    'next-receive',
                ])
            finally:
                if ready_task is not None:
                    await ready_task


class WebSocketCloseStateTests(unittest.IsolatedAsyncioTestCase):
    async def test_closed_socket_skips_receive_and_is_removed_from_room(self):
        from unittest.mock import AsyncMock, Mock, patch
        from starlette.websockets import WebSocket
        from app import main as m

        pin, instance, player = '987654', 'test-instance', 'Ada'
        receive = AsyncMock(return_value={'type': 'websocket.connect'})
        send = AsyncMock()
        scope = {
            'type': 'websocket',
            'headers': [],
            'query_string': b'instance=test-instance',
        }
        socket = WebSocket(scope, receive, send)
        players_by_room = {pin: []}

        async def close_during_snapshot(websocket, room_pin, player_name):
            await websocket.close()

        with patch.multiple(
            m,
            rooms=players_by_room,
            room_instance_map={pin: instance},
            scores={pin: {}},
            admit_quiz_player=Mock(return_value=(player, None, False, None)),
            send_current_state=close_during_snapshot,
            broadcast_players=AsyncMock(),
        ):
            await m.websocket_endpoint(socket, pin, player)

        receive.assert_awaited_once()
        self.assertEqual(players_by_room[pin], [])


class StartGameRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_start_failure_preserves_state_and_allows_same_room_retry(self):
        import asyncio
        from contextlib import ExitStack
        from unittest.mock import AsyncMock, patch
        from sqlalchemy import text
        from sqlalchemy.exc import OperationalError
        from fastapi import HTTPException
        from app import main as m

        for lost_ack in (False, True):
            with self.subTest(lost_ack=lost_ack):
                pin = str(100000 + uuid.uuid4().int % 900000)
                instance = uuid.uuid4().hex
                email = 'sr07-start@example.test'
                auth = 'Bearer ' + m.create_access_token({'sub': email})
                with m.db_session() as db:
                    self.assertIsNone(db.get(GameRoom, pin))
                    db.add(GameRoom(pin=pin, quiz_id=7, host_email=email,
                                    phase='lobby', question_index=0,
                                    identity=RoomIdentity(instance_id=instance),
                                    players=[GamePlayer(name='Ada', token_hash='a'*64, score=0)]))
                    db.commit()
                states = [(m.game_phase, 'lobby'), (m.current_question_index, 0),
                          (m.question_start_time, None), (m.question_deadline, None),
                          (m.remaining_seconds, None), (m.waiting_next_question, False),
                          (m.scores, {'Ada':0}), (m.answered_players, set()),
                          (m.answer_stats_map, [0,0,0,0]), (m.rooms, [{'name':'HOST'}, {'name':'Ada'}]),
                          (m.room_host_map, email), (m.room_instance_map, instance),
                          (m.room_quiz_map, 7)]
                try:
                    with ExitStack() as stack:
                        for state, value in states:
                            stack.enter_context(patch.dict(state, {pin:value}))
                        for state in (m.pending_answers, m.pending_host_transitions, m.game_tasks):
                            stack.enter_context(patch.dict(state))
                            state.pop(pin, None)
                        stack.enter_context(patch.object(m, 'get_room_questions', return_value=[{'time':15}]))
                        loop = stack.enter_context(patch.object(m, 'game_loop', new_callable=AsyncMock))
                        broadcast = stack.enter_context(patch.object(m, 'safe_broadcast_json', new_callable=AsyncMock))
                        try:
                            if lost_ack:
                                real_save = m.save_game
                                def commit_then_lose_ack(room_pin):
                                    real_save(room_pin)
                                    raise OperationalError(None, None, Exception('injected lost acknowledgement'))
                                with patch.object(m, 'save_game', side_effect=commit_then_lose_ack):
                                    with self.assertRaises((HTTPException, OperationalError)) as raised:
                                        await m.start_game(pin, authorization=auth)
                            else:
                                with m.engine.connect() as blocker:
                                    lock = blocker.begin()
                                    blocker.execute(text('SELECT pin FROM game_rooms WHERE pin=:pin FOR UPDATE'), {'pin':pin})
                                    try:
                                        with self.assertRaises((HTTPException, OperationalError)) as raised:
                                            await m.start_game(pin, authorization=auth)
                                    finally:
                                        lock.rollback()
                            # These assertions intentionally fail on the reviewed baseline
                            # if an unsuccessful start leaves the in-memory phase ahead.
                            with m.db_session() as db:
                                record = db.get(GameRoom, pin)
                                self.assertEqual(record.phase, 'question' if lost_ack else 'lobby')
                                self.assertEqual(record.identity.instance_id, instance)
                                self.assertEqual(record.players[0].score, 0)
                            self.assertEqual(m.game_phase[pin], 'lobby', 'failed start must restore lobby memory')
                            for state, value in states:
                                self.assertEqual(state[pin], value)
                            self.assertNotIn(pin, m.game_tasks)
                            broadcast.assert_not_awaited()
                            loop.assert_not_called()
                            self.assertIsInstance(raised.exception, HTTPException)
                            self.assertEqual(raised.exception.status_code, 503)
                            self.assertEqual(await m.start_game(pin, authorization=auth), {'status':'started'})
                            task = m.game_tasks[pin]
                            self.assertEqual(m.game_phase[pin], 'question')
                            with self.assertRaises(HTTPException) as duplicate:
                                await m.start_game(pin, authorization=auth)
                            self.assertEqual(duplicate.exception.status_code, 409)
                            self.assertIs(m.game_tasks[pin], task)
                            await task
                            loop.assert_awaited_once_with(pin)
                            with m.db_session() as db:
                                record = db.get(GameRoom, pin)
                                self.assertEqual(record.phase, 'question')
                                self.assertEqual(record.identity.instance_id, instance)
                                self.assertEqual(record.players[0].score, 0)
                        finally:
                            task = m.game_tasks.get(pin)
                            if task:
                                task.cancel()
                                await asyncio.gather(task, return_exceptions=True)
                finally:
                    with m.db_session() as db:
                        db.delete(db.get(GameRoom, pin))
                        db.commit()


if __name__ == '__main__':
    unittest.main()
