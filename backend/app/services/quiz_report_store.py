"""Immutable, owner-scoped snapshots of completed standalone quiz runs."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import Column, DateTime, Integer, JSON, String


def register_quiz_report_model(base):
    class QuizReport(base):
        __tablename__ = 'quiz_reports'
        id = Column(String(32), primary_key=True, default=lambda: uuid4().hex)
        # Historical identifiers deliberately survive room/quiz removal.
        instance_id = Column(String(32), nullable=False, index=True)
        pin = Column(String(6), nullable=False)
        host_email = Column(String, nullable=False, index=True)
        quiz_id = Column(Integer, nullable=False)
        quiz_title = Column(String, nullable=False)
        completed_at = Column(DateTime(timezone=True), nullable=False)
        expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
        ranking = Column(JSON, nullable=False)
    return QuizReport


def stage_quiz_report(db, Report, room, quiz_title, scores, now=None):
    """Stage once per durable completion transition, in the caller's transaction.

    The caller locks the room row before reading phase. A retry after an
    acknowledged or ambiguous successful commit sees completed and creates no
    duplicate. A later run in the same room moves phase out of completed first.
    """
    if room.phase == 'completed':
        return None
    completed = datetime.now(timezone.utc) if now is None else now
    ranking = sorted(((name, score) for name, score in scores.items()
                      if name not in {'HOST', 'DISPLAY'}),
                     key=lambda pair: (-pair[1], pair[0]))
    report = Report(instance_id=room.identity.instance_id, pin=room.pin,
                    host_email=room.host_email, quiz_id=room.quiz_id,
                    quiz_title=quiz_title, completed_at=completed,
                    expires_at=completed + timedelta(days=15),
                    ranking=[dict(name=name, score=score) for name, score in ranking])
    db.add(report)
    return report
