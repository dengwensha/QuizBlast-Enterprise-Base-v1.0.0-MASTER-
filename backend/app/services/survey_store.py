"""Independent Survey Form persistence. Never mutate single-question Poll tables."""
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import Column, DateTime, ForeignKey, Integer, JSON, String, UniqueConstraint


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

    class SurveyParticipant(base):
        __tablename__ = 'survey_participants'
        __table_args__ = (UniqueConstraint('session_id', 'join_key_digest',
                                           name='uq_survey_participant_join'),)
        id = Column(String(32), primary_key=True, default=lambda: uuid4().hex)
        session_id = Column(String(32), ForeignKey('survey_sessions.id'), nullable=False, index=True)
        join_key_digest = Column(String(64), nullable=False)
        token_digest = Column(String(64), nullable=False)
        joined_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
        completed_at = Column(DateTime(timezone=True), nullable=True)

    class SurveyAnswer(base):
        __tablename__ = 'survey_answers'
        __table_args__ = (UniqueConstraint('session_id', 'participant_id', 'question_id',
                                           name='uq_survey_answer_once'),)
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
            SurveyParticipant, SurveyAnswer, SurveyImportBatch)
