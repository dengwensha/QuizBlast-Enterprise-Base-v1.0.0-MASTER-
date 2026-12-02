"""Independent Survey Form persistence. Never mutate single-question Poll tables."""
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (CheckConstraint, Column, DateTime, ForeignKey, ForeignKeyConstraint,
                        Integer, JSON, String, UniqueConstraint)


def utc_now():
    return datetime.now(timezone.utc)


def register_survey_models(base):
    class SurveyForm(base):
        __tablename__ = 'survey_forms'
        id = Column(String(32), primary_key=True, default=lambda: uuid4().hex)
        owner_id = Column(Integer, ForeignKey('users.id'), nullable=False, index=True)
        title = Column(String(160), nullable=False)
        revision = Column(Integer, nullable=False, default=1)
        status = Column(String(16), nullable=False, default='draft')
        created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)

    class SurveyQuestion(base):
        __tablename__ = 'survey_questions'
        __table_args__ = (UniqueConstraint('form_id', 'position',
                                           name='uq_survey_question_position'),)
        id = Column(String(32), primary_key=True, default=lambda: uuid4().hex)
        form_id = Column(String(32), ForeignKey('survey_forms.id'), nullable=False, index=True)
        position = Column(Integer, nullable=False)
        question = Column(String(500), nullable=False)
        options = Column(JSON, nullable=False)

    class SurveySession(base):
        __tablename__ = 'survey_sessions'
        id = Column(String(32), primary_key=True, default=lambda: uuid4().hex)
        form_id = Column(String(32), ForeignKey('survey_forms.id'), nullable=False, index=True)
        form_revision = Column(Integer, nullable=False)
        snapshot = Column(JSON, nullable=False)
        invite_digest = Column(String(64), nullable=False, unique=True)
        display_digest = Column(String(64), nullable=False, unique=True)
        status = Column(String(16), nullable=False, default='open')
        opened_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
        closed_at = Column(DateTime(timezone=True), nullable=True)

    class SurveySessionQuestion(base):
        """Immutable question membership for a particular opened Survey session."""
        __tablename__ = 'survey_session_questions'
        __table_args__ = (UniqueConstraint('session_id', 'question_id',
                                           name='uq_survey_session_question'),)
        id = Column(String(32), primary_key=True, default=lambda: uuid4().hex)
        session_id = Column(String(32), ForeignKey('survey_sessions.id', ondelete='CASCADE'),
                            nullable=False, index=True)
        question_id = Column(String(32), nullable=False)
        option_count = Column(Integer, nullable=False)
        __table_args__ = (
            UniqueConstraint('session_id', 'question_id', name='uq_survey_session_question'),
            CheckConstraint('option_count BETWEEN 2 AND 6',
                            name='ck_survey_session_question_option_count'),
        )

    class SurveyParticipant(base):
        __tablename__ = 'survey_participants'
        __table_args__ = (
            UniqueConstraint('session_id', 'join_key_digest',
                             name='uq_survey_participant_join'),
            UniqueConstraint('id', 'session_id', name='uq_survey_participant_id_session'),
        )
        id = Column(String(32), primary_key=True, default=lambda: uuid4().hex)
        session_id = Column(String(32), ForeignKey('survey_sessions.id'), nullable=False, index=True)
        join_key_digest = Column(String(64), nullable=False)
        token_digest = Column(String(64), nullable=False)
        joined_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
        completed_at = Column(DateTime(timezone=True), nullable=True)

    class SurveyAnswer(base):
        __tablename__ = 'survey_answers'
        __table_args__ = (
            UniqueConstraint('session_id', 'participant_id', 'question_id',
                             name='uq_survey_answer_once'),
            ForeignKeyConstraint(
                ['participant_id', 'session_id'],
                ['survey_participants.id', 'survey_participants.session_id'],
                name='fk_survey_answer_participant_session', ondelete='CASCADE'),
            ForeignKeyConstraint(
                ['session_id', 'question_id'],
                ['survey_session_questions.session_id', 'survey_session_questions.question_id'],
                name='fk_survey_answer_session_question', ondelete='CASCADE'),
            CheckConstraint('option_index BETWEEN 0 AND 5', name='ck_survey_answer_option_index'),
        )
        id = Column(String(32), primary_key=True, default=lambda: uuid4().hex)
        session_id = Column(String(32), ForeignKey('survey_sessions.id'), nullable=False, index=True)
        participant_id = Column(String(32), ForeignKey('survey_participants.id'), nullable=False)
        question_id = Column(String(32), nullable=False)
        option_index = Column(Integer, nullable=False)
        accepted_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)

    class SurveyImportBatch(base):
        __tablename__ = 'survey_import_batches'
        __table_args__ = (UniqueConstraint('owner_id', 'file_sha256', 'mode',
                                           name='uq_survey_import_owner_file_mode'),)
        id = Column(String(32), primary_key=True, default=lambda: uuid4().hex)
        owner_id = Column(Integer, ForeignKey('users.id'), nullable=False, index=True)
        file_sha256 = Column(String(64), nullable=False)
        mode = Column(String(16), nullable=False, default='form')
        result_form_id = Column(String(32), ForeignKey('survey_forms.id'), nullable=False)
        created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)

    return (SurveyForm, SurveyQuestion, SurveySession,
            SurveyParticipant, SurveyAnswer, SurveyImportBatch, SurveySessionQuestion)
