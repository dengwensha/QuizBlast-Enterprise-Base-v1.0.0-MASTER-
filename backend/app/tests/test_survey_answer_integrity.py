"""SR03 F-04 — DB-enforced Survey answer integrity, PostgreSQL gates."""
import unittest
from uuid import uuid4

from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

import app.main as main
from app.services.survey_integrity import ensure_survey_answer_integrity


class SurveyAnswerIntegrity(unittest.TestCase):
    def setUp(self):
        self.user_id = None
        self.forms = []
        self.sessions = []
        self.participants = []
        with main.db_session() as db:
            u = main.User(email=f'sr03-f04-{uuid4().hex}@test', password_hash='unused')
            db.add(u)
            db.flush()
            self.user_id = u.id
            for n in range(2):
                form = main.SurveyForm(owner_id=u.id, title=f'Form {n}')
                db.add(form)
                db.flush()
                q = main.SurveyQuestion(form_id=form.id, position=1,
                                        question='Question?', options=['Yes', 'No'])
                db.add(q)
                db.flush()
                session = main.SurveySession(
                    form_id=form.id, form_revision=1,
                    snapshot=dict(title=form.title, questions=[dict(
                        id=q.id, position=1, question=q.question, options=q.options)]),
                    invite_digest=uuid4().hex + uuid4().hex,
                    display_digest=uuid4().hex + uuid4().hex)
                db.add(session)
                db.flush()
                membership = main.SurveySessionQuestion(session_id=session.id,
                                                         question_id=q.id, option_count=2)
                participant = main.SurveyParticipant(
                    session_id=session.id,
                    join_key_digest=uuid4().hex + uuid4().hex,
                    token_digest=uuid4().hex + uuid4().hex)
                db.add_all([membership, participant])
                db.flush()
                self.forms.append(form.id)
                self.sessions.append((session.id, q.id))
                self.participants.append(participant.id)
            db.commit()

    def tearDown(self):
        with main.db_session() as db:
            session_ids = [s for s, q in self.sessions]
            db.query(main.SurveyAnswer).filter(
                main.SurveyAnswer.session_id.in_(session_ids)).delete(synchronize_session=False)
            db.query(main.SurveyParticipant).filter(
                main.SurveyParticipant.session_id.in_(session_ids)).delete(synchronize_session=False)
            db.query(main.SurveySessionQuestion).filter(
                main.SurveySessionQuestion.session_id.in_(session_ids)).delete(synchronize_session=False)
            db.query(main.SurveySession).filter(
                main.SurveySession.id.in_(session_ids)).delete(synchronize_session=False)
            db.query(main.SurveyQuestion).filter(
                main.SurveyQuestion.form_id.in_(self.forms)).delete(synchronize_session=False)
            db.query(main.SurveyForm).filter(
                main.SurveyForm.id.in_(self.forms)).delete(synchronize_session=False)
            db.query(main.User).filter_by(id=self.user_id).delete()
            db.commit()

    def insert(self, session_id, participant_id, question_id, option_index):
        with main.db_session() as db:
            db.add(main.SurveyAnswer(session_id=session_id,
                                     participant_id=participant_id,
                                     question_id=question_id,
                                     option_index=option_index))
            db.commit()

    def test_reject_foreign_participant_and_question(self):
        (session_a, question_a), (session_b, question_b) = self.sessions
        with self.assertRaises(IntegrityError):
            self.insert(session_a, self.participants[1], question_a, 0)
        with self.assertRaises(IntegrityError):
            self.insert(session_a, self.participants[0], question_b, 0)
        with self.assertRaises(IntegrityError):
            self.insert(session_a, self.participants[0], uuid4().hex, 0)
        with main.db_session() as db:
            self.assertEqual(db.query(main.SurveyAnswer).count(), 0)

    def test_option_bound_and_duplicate_answer(self):
        session, question = self.sessions[0]
        with self.assertRaises(IntegrityError):
            self.insert(session, self.participants[0], question, -1)
        with self.assertRaises(IntegrityError):
            self.insert(session, self.participants[0], question, 6)
        self.insert(session, self.participants[0], question, 0)
        with self.assertRaises(IntegrityError):
            self.insert(session, self.participants[0], question, 1)
        with main.db_session() as db:
            self.assertEqual(db.query(main.SurveyAnswer).filter_by(
                session_id=session).count(), 1)

    def test_backfill_guard_is_repeatable_and_constraints_present(self):
        # This upgrade can be run repeatedly on existing Survey sessions.
        # Existing accepted answers are forbidden by the migration policy;
        # test the guard before inserting any answer rows.
        ensure_survey_answer_integrity(main.engine)
        ensure_survey_answer_integrity(main.engine)
        inspector = inspect(main.engine)
        names = {item['name'] for item in inspector.get_foreign_keys('survey_answers')}
        self.assertIn('fk_survey_answer_participant_session', names)
        self.assertIn('fk_survey_answer_session_question', names)
        checks = {item['name'] for item in inspector.get_check_constraints('survey_answers')}
        self.assertIn('ck_survey_answer_option_index', checks)
        with main.db_session() as db:
            self.assertEqual(db.query(main.SurveySessionQuestion).filter(
                main.SurveySessionQuestion.session_id.in_(
                    [s for s, _ in self.sessions])).count(), 2)


if __name__ == '__main__':
    unittest.main()
